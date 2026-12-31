"""Local index, model, and retrieval commands."""

import argparse
import asyncio
import json
import os
import sqlite3
import stat
import sys
import tomllib
from dataclasses import asdict, dataclass, replace
from importlib.metadata import version
from pathlib import Path

from refbound.answer import ask_index, render
from refbound.api_store import ApiLimits, build_api
from refbound.application import (
    Reference,
    citation_input,
    compare_index,
    decode_json,
    query_index,
    verify_index,
)
from refbound.audit import MAX_SYMBOLS, audit_index
from refbound.call_gate import check_calls
from refbound.caller import MAX_CALLER_BYTES
from refbound.database import connection, initialize, schema_version
from refbound.embeddings import REPRESENTATION, ModelSettings, embedding_runtime
from refbound.generator import GeneratorSettings
from refbound.inputs import InputError, Limits, RefboundError
from refbound.materialize import materialize
from refbound.model_artifacts import MODELS, model_plan, provision
from refbound.policy import DEFAULT_POLICY, MINILM_ANSWER_POLICY
from refbound.ranking import RetrievalSettings, symbol_score
from refbound.registry import add_snapshot, catalogue, get_release
from refbound.reranker import RerankSettings, reranking_runtime
from refbound.resolution import resolve_version
from refbound.retrieval import TrustRun, query
from refbound.store import ingest, inspect, list_versions

_CONFIG_BYTES = 64 * 1024


@dataclass(frozen=True)
class Settings:
    database: Path
    limits: Limits
    model: ModelSettings
    retrieval: RetrievalSettings
    reranker: RerankSettings
    policy: Path
    api: ApiLimits
    api_root: str | None
    generator: GeneratorSettings | None


def _settings(args: argparse.Namespace) -> Settings:
    database = Path("refbound.sqlite3")
    limits = Limits()
    model = ModelSettings()
    retrieval = RetrievalSettings()
    reranker = RerankSettings()
    policy = DEFAULT_POLICY
    api = ApiLimits()
    api_root = None
    generator = None
    if args.config is not None:
        try:
            with args.config.open("rb") as file:
                raw = file.read(_CONFIG_BYTES + 1)
            if len(raw) > _CONFIG_BYTES:
                raise InputError("configuration exceeds the 64 KiB limit")
            data = tomllib.loads(raw.decode("utf-8"))
        except (OSError, ValueError) as error:
            raise InputError(f"cannot read configuration: {error}") from error
        if data.keys() - {
            "index",
            "limits",
            "model",
            "retrieval",
            "reranker",
            "evidence",
            "api",
            "generator",
        }:
            raise InputError(
                "use [index], [limits], [model], [retrieval], [reranker], "
                "[evidence], [generator], or [api]"
            )
        index = data.get("index", {})
        if not isinstance(index, dict) or index.keys() - {"path"}:
            raise InputError("[index] accepts only path")
        if "path" in index:
            value = index["path"]
            if not isinstance(value, str) or not value or "\x00" in value:
                raise InputError("index.path must be a nonempty path string")
            database = args.config.parent / Path(value)
        overrides = data.get("limits", {})
        if not isinstance(overrides, dict):
            raise InputError("[limits] must be a TOML table")
        model_options = data.get("model", {})
        retrieval_options = data.get("retrieval", {})
        rerank_options = data.get("reranker", {})
        evidence = data.get("evidence", {})
        api_options = data.get("api", {})
        if not isinstance(api_options, dict):
            raise InputError("[api] must be a TOML table")
        if "source_root" in api_options:
            api_root = api_options.pop("source_root")
            if not isinstance(api_root, str):
                raise InputError("api.source_root must be a repository-relative string")
        if not all(
            isinstance(item, dict)
            for item in (
                model_options,
                retrieval_options,
                rerank_options,
                evidence,
            )
        ):
            raise InputError("[model], [retrieval], [reranker], and [evidence] must be TOML tables")
        if evidence.keys() - {"policy"}:
            raise InputError("[evidence] accepts only policy")
        if "policy" in evidence:
            selected = evidence["policy"]
            if not isinstance(selected, str) or not selected or "\x00" in selected:
                raise InputError("evidence.policy must be a nonempty path string")
            policy = args.config.parent / Path(selected)
        if "root" in model_options:
            root = model_options["root"]
            if not isinstance(root, str) or not root or "\x00" in root:
                raise InputError("model.root must be a nonempty path string")
            model_options["root"] = args.config.parent / Path(root)
        try:
            if "generator" in data:
                if not isinstance(data["generator"], dict):
                    raise InputError("[generator] must be a TOML table")
                generator = GeneratorSettings(**data["generator"])
            limits = Limits(**overrides)
            model = ModelSettings(**model_options)
            retrieval = RetrievalSettings(**retrieval_options)
            reranker = RerankSettings(**rerank_options)
            if "policy" not in evidence:
                policy = (
                    MINILM_ANSWER_POLICY
                    if reranker.profile == "minilm-v1"
                    else DEFAULT_POLICY.with_name(f"{reranker.profile}.json")
                )
            api = ApiLimits(**api_options)
        except TypeError as error:
            raise InputError(f"invalid configuration setting: {error}") from error
    if args.model_root is not None:
        model = ModelSettings(args.model_root, model.batch_size, model.threads)
    return Settings(
        args.db if args.db is not None else database,
        limits,
        model,
        retrieval,
        reranker,
        policy,
        api,
        api_root,
        generator,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="refbound",
        description="Run refbound for the workspace. See refbound help for quick commands.",
    )
    parser.add_argument("--version", action="version", version=f"refbound {version('refbound')}")
    parser.add_argument("--config", type=Path, help="local TOML configuration")
    parser.add_argument(
        "--model-root", type=Path, help="local directory for provisioned model files"
    )
    parser.add_argument(
        "--db", type=Path, help="SQLite file (overrides config; default refbound.sqlite3)"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run a verified offline first query without models")
    init = commands.add_parser("init", help="initialize or migrate a database")
    init.add_argument("--api", action="store_true", help="enable static API storage")
    index = commands.add_parser("ingest", help="publish a committed local Git snapshot")
    index.add_argument("--repo", type=Path, required=True, help="local Git repository root")
    index.add_argument("--repository", required=True, help="repository identity as namespace/name")
    index.add_argument("--ref", required=True, help="local ref or full commit ID")
    index.add_argument("--package", required=True, help="package distribution name")
    index.add_argument("--version", required=True, help="exact PEP 440 version")
    index.add_argument(
        "--docs",
        action="append",
        default=[],
        metavar="PATH",
        help="select a source file or directory prefix ending in / (repeatable)",
    )
    libraries = commands.add_parser("libraries", help="list curated exact upstream snapshots")
    libraries.add_argument("package", nargs="?")
    add = commands.add_parser(
        "add", help="index a curated exact version from a local Git object store"
    )
    add.add_argument("package")
    add.add_argument("--version", required=True)
    add.add_argument(
        "--repo", type=Path, required=True, help="local Git repository or shallow bare clone"
    )
    add.add_argument(
        "--api", action="store_true", help="also build a supported static API inventory"
    )
    commands.add_parser("list", help="list exact package bindings and commits")
    commands.add_parser("inspect", help="verify integrity and show snapshot statistics")
    commands.add_parser("doctor", help="report offline index, model, policy and MCP readiness")
    mcp = commands.add_parser("mcp", help="serve read-only evidence and API tools over stdio")
    mcp.add_argument(
        "--project-root", type=Path, help="inspect pins only in this trusted local directory"
    )
    mcp.add_argument(
        "--lexical-default",
        action="store_true",
        help="use BM25 for search_documentation when no mode is requested",
    )
    models = commands.add_parser("provision-model", help="download and verify a pinned local model")
    models.add_argument("kind", nargs="?", choices=tuple(MODELS), default="embedding")
    models.add_argument("--plan", action="store_true", help="report resource needs without writes")
    vectors = commands.add_parser(
        "build-vectors", help="activate vectors for one exact indexed version"
    )
    vectors.add_argument("package")
    vectors.add_argument("--version", required=True)
    ask = commands.add_parser("ask", help="experimental local answers, scientifically unqualified")
    ask.add_argument("package")
    ask.add_argument("question")
    ask.add_argument("--version", required=True)
    ask.add_argument("--json", action="store_true", help="emit a replayable JSON answer")
    ranked = commands.add_parser("search", help="inspect ranked passages without answer judgments")
    search = commands.add_parser("query", help="legacy query with experimental hybrid sufficiency")
    for command in (ranked, search):
        command.add_argument("package")
        command.add_argument("question")
        command.add_argument("--version")
        command.add_argument("--lockfile", type=Path)
        command.add_argument("--symbol")
        command.add_argument(
            "--mode", choices=("bm25", "bm25-scoped", "dense", "hybrid"), default="hybrid"
        )
        command.add_argument("--limit", type=int)
    ranked.add_argument(
        "--rerank", action="store_true", help="rerank hybrid results with local MiniLM"
    )
    ranked.set_defaults(
        retrieval_only=False, policy=None, diagnostic_candidates=False, focused=False
    )
    search.set_defaults(rerank=False)
    search.add_argument(
        "--retrieval-only", action="store_true", help="return the M2 candidate ranking"
    )
    search.add_argument(
        "--policy", type=Path, help="select a compatible calibrated evidence policy"
    )
    search.add_argument(
        "--focused",
        action="store_true",
        help="experimental MiniLM two-pass hybrid ranking without evidence decisions (limit 10)",
    )
    search.add_argument("--diagnostic-candidates", action="store_true")
    api = commands.add_parser("build-api", help="build a static API snapshot from committed Python")
    api.add_argument("package")
    api.add_argument("--version", required=True)
    api.add_argument("--repo", type=Path, required=True)
    api.add_argument("--import-package", required=True)
    api.add_argument("--source-root")
    api.add_argument("--repository")
    comparison = commands.add_parser(
        "compare", help="compare a public symbol at two exact versions"
    )
    comparison.add_argument("package")
    comparison.add_argument("from_version")
    comparison.add_argument("to_version")
    comparison.add_argument("symbol")
    comparison.add_argument(
        "--migration-docs",
        action="store_true",
        help="also find version-scoped migration and release references",
    )
    calls = commands.add_parser(
        "check-calls", help="check direct written calls against two versions"
    )
    calls.add_argument("package")
    calls.add_argument("from_version")
    calls.add_argument("to_version")
    calls.add_argument("--import-package", required=True)
    calls.add_argument("--from-commit")
    calls.add_argument("--to-commit")
    calls.add_argument("source", help="regular UTF-8 Python file or - for stdin")
    audit = commands.add_parser("audit", help="review public symbols across two exact versions")
    audit.add_argument("package")
    audit.add_argument("from_version")
    audit.add_argument("to_version")
    audit.add_argument(
        "symbols", nargs="+", metavar="SYMBOL", help=f"1 to {MAX_SYMBOLS} distinct public names"
    )
    deps = commands.add_parser(
        "dependencies", help="inspect declared, locked and installed Python metadata"
    )
    deps.add_argument("root", type=Path)
    deps.add_argument("--package")
    deps.add_argument("--site-packages", type=Path)
    repo_audit = commands.add_parser(
        "audit-repo", help="audit direct Python calls across a repository"
    )
    repo_audit.add_argument("package")
    repo_audit.add_argument("to_version")
    repo_audit.add_argument("root", type=Path)
    repo_audit.add_argument("--from-version")
    repo_audit.add_argument("--import-package", required=True)
    repo_audit.add_argument("--site-packages", type=Path)
    repo_audit.add_argument("--json", action="store_true")
    verify = commands.add_parser("verify-citation", help="verify one exported citation")
    verify.add_argument("package")
    verify.add_argument("--version", required=True)
    verify.add_argument("citation", help="citation JSON file or - for stdin")
    return parser


def _citation_input(name: str) -> tuple[Reference, str, dict[str, object]]:
    try:
        if name == "-":
            raw = sys.stdin.buffer.read(524289)
        else:
            path = Path(name)
            if not path.is_file():
                raise InputError("citation input must be a regular JSON file or stdin")
            with path.open("rb") as source:
                raw = source.read(524289)
        if len(raw) > 524288:
            raise InputError("citation input exceeds 512 KiB")
        supplied = decode_json(raw.decode("utf-8"))
        ref, quote = citation_input(supplied["reference"], supplied["quote"])
        return ref, quote, supplied
    except (OSError, TypeError, ValueError, KeyError, AttributeError, RecursionError) as error:
        raise InputError(
            "provide an exported citation object with its reference and quote"
        ) from error


def _call_source(name: str) -> bytes:
    maximum = MAX_CALLER_BYTES
    if name == "-":
        raw = sys.stdin.buffer.read(maximum + 1)
    else:
        fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise InputError("caller input must be a regular file or stdin")
            raw = source.read(maximum + 1)
    if len(raw) > maximum:
        raise InputError("caller input exceeds 128 KiB")
    return raw


def _migration_documentation(
    db_path: Path,
    package: str,
    version: str,
    identifiers: frozenset[str],
    settings: RetrievalSettings,
) -> dict[str, object]:
    result = query(
        db_path,
        package,
        " ".join(sorted(identifiers)),
        pin=version,
        mode="bm25",
        result_limit=30,
        settings=settings,
        migration_docs=True,
    )
    selected = []
    for evidence in result.evidence:
        # The lexical channel's preferred occurrence was matched inside a migration path.
        item = evidence.occurrences[0]
        if score := symbol_score(item.quote, identifiers):
            selected.append((score, item))
    selected.sort(key=lambda match: -match[0])
    return {
        "requested_version": version,
        "scope": {
            "package": result.scope.package,
            "version": result.scope.version,
            "repository": result.scope.repository,
            "commit": result.scope.commit,
        }
        if result.scope is not None
        else None,
        "references": [asdict(item) for _, item in selected[:3]],
        "diagnostics": [asdict(diagnostic) for diagnostic in result.diagnostics],
        "sufficiency": "not_assessed",
    }


def main(argv: list[str] | None = None) -> int:
    from refbound import terminal

    values = sys.argv[1:] if argv is None else argv
    if terminal.handles(values) or values[:1] == ["models"]:
        return terminal.run(values)
    args = _parser().parse_args(values)
    exit_code = 0
    try:
        settings = _settings(args)
        db_path = settings.database
        if args.command == "mcp":
            os.environ["OTEL_SDK_DISABLED"] = "true"
            for signal_type in ("TRACES", "METRICS", "LOGS"):
                os.environ[f"OTEL_{signal_type}_EXPORTER"] = "none"
            try:
                from refbound.mcp_server import serve
            except ImportError as error:
                raise RefboundError("MCP SDK unavailable; run uv sync --locked") from error

            try:
                asyncio.run(
                    serve(
                        db_path.resolve(),
                        replace(settings.model, root=settings.model.root.resolve()),
                        settings.policy.resolve(),
                        settings.retrieval,
                        settings.reranker,
                        lexical_default=args.lexical_default,
                        project_root=args.project_root,
                    )
                )
            except asyncio.CancelledError:
                pass  # SIGTERM requested an orderly stdio shutdown.
            return 0
        if args.command == "doctor":
            from refbound.doctor import doctor

            result = doctor(
                db_path,
                settings.model,
                settings.policy,
                settings.retrieval,
                settings.reranker,
                check_generator=settings.generator is not None,
            )
            if result["database"]["status"] != "ready":
                exit_code = 1
        elif args.command == "demo":
            from refbound.demo import first_query

            result = first_query()
        elif args.command == "libraries":
            result = catalogue(args.package)
        elif args.command == "add":
            library, release = get_release(args.package, args.version)
            if args.api and library.api_import is None:
                raise InputError("this curated library has documentation coverage only")
            binding = add_snapshot(db_path, args.repo, library, release, settings.limits)
            result = {"binding": asdict(binding)}
            if args.api and library.api_import is not None:
                result["api"] = asdict(
                    build_api(
                        db_path,
                        binding.package,
                        binding.version,
                        args.repo,
                        library.api_import,
                        repository=binding.repository,
                        limits=settings.limits,
                        settings=settings.api,
                    )
                )
        elif args.command == "init":
            mode = initialize(db_path, api=args.api)
            with connection(db_path) as db:
                result = {"schema_version": schema_version(db), "journal_mode": mode}
        elif args.command == "ingest":
            binding = ingest(
                db_path,
                args.repo,
                args.repository,
                args.ref,
                args.package,
                args.version,
                settings.limits,
                sources=tuple(args.docs),
            )
            result = asdict(binding)
        elif args.command == "provision-model":
            manifest = MODELS[args.kind]
            result = model_plan(args.kind)
            if not args.plan:
                print(json.dumps(result, indent=2), file=sys.stderr, flush=True)
                provision(manifest, settings.model.root.resolve() / args.kind)
            if args.kind == "embedding":
                result["representation_fingerprint"] = REPRESENTATION.fingerprint()
            else:
                result["artifact"] = manifest.repository
        elif args.command == "build-vectors":
            with embedding_runtime(settings.model) as embedder:
                result = asdict(
                    materialize(
                        db_path,
                        args.package,
                        args.version,
                        settings.model.batch_size,
                        embedder.embed,
                    )
                )
        elif args.command == "ask":
            answer = ask_index(
                db_path,
                args.package,
                args.question,
                args.version,
                settings.model,
                settings.retrieval,
                settings.reranker,
                settings.policy,
                settings.generator,
            )
            failed = answer.verdict in {"RETRIEVAL_UNAVAILABLE", "GENERATION_UNAVAILABLE"}
            if not args.json:
                print(render(answer), file=sys.stderr if failed else sys.stdout)
                return int(failed)
            result = asdict(answer)
            exit_code = int(failed)
        elif args.command in ("search", "query"):
            ranked_only = args.command == "search"
            if args.rerank and args.mode != "hybrid":
                raise InputError("--rerank requires hybrid search")
            retrieval_only = (
                (ranked_only and not args.rerank) or args.retrieval_only or args.mode != "hybrid"
            )
            if retrieval_only and (args.policy is not None or args.diagnostic_candidates):
                raise InputError(
                    "select hybrid evidence mode for a policy or diagnostic candidates"
                )
            if args.focused and (
                retrieval_only or args.policy is not None or args.diagnostic_candidates
            ):
                raise InputError("--focused requires hybrid ranking without policy or diagnostics")
            rank_settings = (
                replace(settings.reranker, profile="minilm-v1")
                if args.focused or args.rerank
                else settings.reranker
            )
            with (
                embedding_runtime(settings.model) as embedder,
                reranking_runtime(settings.model.root, rank_settings) as reranker,
            ):
                trust = (
                    None
                    if retrieval_only
                    else TrustRun(
                        reranker.score,
                        rank_settings,
                        None if ranked_only or args.focused else args.policy or settings.policy,
                        args.diagnostic_candidates,
                        focused=args.focused,
                    )
                )
                response = query_index(
                    db_path,
                    args.package,
                    args.question,
                    lambda raw: embedder.embed([raw], query=True)[0],
                    settings.retrieval,
                    trust,
                    version=args.version,
                    lockfile=args.lockfile,
                    symbol=args.symbol,
                    mode=args.mode,
                    limit=args.limit,
                )
            result = asdict(response)
            if response.verdict == "RETRIEVAL_UNAVAILABLE":
                exit_code = 1
        elif args.command == "build-api":
            result = asdict(
                build_api(
                    db_path,
                    args.package,
                    args.version,
                    args.repo,
                    args.import_package,
                    source_root=args.source_root
                    if args.source_root is not None
                    else settings.api_root,
                    repository=args.repository,
                    limits=settings.limits,
                    settings=settings.api,
                )
            )
        elif args.command == "audit":
            result = audit_index(
                db_path, args.package, args.from_version, args.to_version, tuple(args.symbols)
            )
            if result["summary"]["invalid_symbols"]:
                exit_code = 1
        elif args.command == "dependencies":
            from refbound.repository import dependencies

            result = dependencies(args.root, args.package, args.site_packages)
        elif args.command == "audit-repo":
            from refbound.repository import audit_repository, format_report

            result = audit_repository(
                db_path,
                args.root,
                args.package,
                args.to_version,
                args.import_package,
                old=args.from_version,
                site_packages=args.site_packages,
            )
            exit_code = {"breaking": 3, "inconclusive": 4, "binds-both": 0}[result["verdict"]]
            if not args.json:
                print(format_report(result))
                return exit_code
        elif args.command == "compare":
            report, result = compare_index(
                db_path, args.package, args.from_version, args.to_version, args.symbol
            )
            if args.migration_docs:
                names = [report.symbol.rsplit(".", 1)[-1]]
                names.extend(
                    change.subject.rsplit(".", 1)[-1]
                    for change in report.changes
                    if change.label.startswith("PARAMETER_") or change.label == "DEFAULT_CHANGED"
                )
                identifiers = frozenset(list(dict.fromkeys(names))[:8])
                result["migration_documentation"] = [
                    _migration_documentation(
                        db_path,
                        args.package,
                        endpoint.requested_version,
                        identifiers,
                        settings.retrieval,
                    )
                    for endpoint in (report.before, report.after)
                ]
            if any(
                endpoint.completeness == "invalid" for endpoint in (report.before, report.after)
            ):
                exit_code = 1
        elif args.command == "check-calls":
            call_report = check_calls(
                db_path,
                args.package,
                args.from_version,
                args.to_version,
                args.import_package,
                _call_source(args.source),
                old_commit=args.from_commit,
                new_commit=args.to_commit,
            )
            result = asdict(call_report)
            exit_code = {"breaking": 3, "inconclusive": 4, "binds-both": 0}[call_report.verdict]
        elif args.command == "verify-citation":
            try:
                ref, quote, supplied = _citation_input(args.citation)
                # Replay the same exact pin spellings as query, ask and MCP.
                target = resolve_version(args.package, args.version, None).target
                if target is None:
                    raise InputError("provide a valid package name and an exact PEP 440 version")
                result = verify_index(db_path, target.package, target.version, ref, quote)
                verified = result["citation"]
                for name, value in supplied.items():
                    # Compare JSON types, including booleans vs integers and arrays vs tuples.
                    if name not in verified or json.dumps(value, sort_keys=True) != json.dumps(
                        verified[name], sort_keys=True
                    ):
                        raise RefboundError("supplied citation fields differ from verified source")
            except InputError as error:
                result = {
                    "citation_status": "invalid",
                    "diagnostics": [
                        {"code": "CITATION_INPUT_INVALID", "message": str(error)[:500]}
                    ],
                }
                exit_code = 2
            except (RefboundError, OSError, UnicodeError, sqlite3.Error) as error:
                result = {
                    "citation_status": "invalid",
                    "diagnostics": [{"code": "CITATION_INVALID", "message": str(error)[:500]}],
                }
                exit_code = 1
        else:
            with connection(db_path) as db:
                if args.command == "list":
                    result = {"bindings": [asdict(binding) for binding in list_versions(db)]}
                else:
                    result = {"integrity": "ok", **asdict(inspect(db))}
    except InputError as error:
        print(f"refbound: {str(error)[:500]!r}", file=sys.stderr)
        return 2
    except (RefboundError, OSError, sqlite3.Error) as error:
        detail = str(error)[:500]
        if isinstance(error, sqlite3.OperationalError) and "locked" in detail:
            detail += "; retry when the other database writer finishes"
        print(f"refbound: {detail!r}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("refbound: interrupted", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return exit_code
