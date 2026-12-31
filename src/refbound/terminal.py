"""The terminal workspace and the short command forms share the same actions."""

import argparse
import json
import os
import shlex
import shutil
import sqlite3
import sys
import time
from dataclasses import asdict, dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any

from refbound import display as ui
from refbound import workspace as ws
from refbound.discover import details, inspect_api, search
from refbound.inputs import InputError, RefboundError
from refbound.project import audit, baseline, preview, project
from refbound.registry import CATALOGUE
from refbound.retrieval import QueryResult

COMMANDS = (
    "setup",
    "catalog",
    "add",
    "use",
    "pins",
    "project",
    "search",
    "source",
    "api",
    "audit",
    "rebuild",
    "remove",
    "settings",
    "connect",
    "doctor",
    "help",
    "exit",
)
CLIENTS = ("codex", "opencode", "claude", "cursor")
HELP = """Type a search or enter a command. Use Tab to complete and ↑ for history.
 /catalog            Browse exact versions
 /add httpx@0.28.1   Fetch a pinned snapshot and select it
 /project            Check declared and installed packages
 /pins               List local snapshots
 /use httpx@0.27.2   Switch the active pin
 /search timeout     Find evidence in the active pin
 /source 1           Replay a quote and view surrounding lines
 /api httpx.Client   Inspect a declaration, optionally with --parameter timeout
 /audit httpx@0.28.1 Check this project against an indexed target
 /connect codex      Preview read-only MCP setup
 /settings           Storage and optional model commands
 /doctor             Check the managed index
 /remove PIN --yes   Drop a local snapshot
 /rebuild PIN        Fetch again and replace that pin
 /exit               Leave the workspace"""
ERRORS = (RefboundError, ValueError, OSError, sqlite3.Error)


@dataclass
class Session:
    last: QueryResult | None = None


def handles(args: list[str]) -> bool:
    if not args or args == ["--plain"]:
        return True
    name = args[0]
    if name == "doctor":
        return "--workspace" in args or (
            sys.stdout.isatty() and "--json" not in args and not Path("refbound.sqlite3").exists()
        )
    if (
        name == "add"
        and len(args) > 1
        and not args[1].startswith("-")
        and not any(x.split("=")[0] in ("--version", "--repo") for x in args)
    ):
        return True
    if name in ("add", "audit"):
        return len(args) > 1 and "@" in args[1]
    if name == "search":
        return (
            len(args) > 1
            and not args[1].startswith("-")
            and (len(args) == 2 or args[2].startswith("--"))
            and not any(x.split("=")[0] in ("--version", "--lockfile") for x in args)
        )
    return name in COMMANDS


def welcome() -> None:
    print()
    ui.line("▰  refbound    /    " + version("refbound"), "1;38;5;208")
    ui.line("Evidence, bound to version.", "2")
    try:
        data = project(Path.cwd())
        ui.project_view(data)
        pins = ws.inventory()
        if pins:
            ui.title(
                ws.selected() or "Choose a pin with /use",
                f"{len(pins)} indexed   ·   /pins   /audit   /source 1",
            )
        else:
            ui.title(
                "Start with an exact version",
                "No account or model needed. Only /add fetches a new library.",
            )
            ui.line("1   /catalog")
            ui.line("2   /add httpx@0.28.1")
            ui.line("3   Type a question, e.g. Connection pooling")
    except ERRORS as exc:
        ui.line(f"Check /doctor or /project   {exc}")
    ui.line("/help   ·   Tab complete   ·   ↑ history   ·   Ctrl-C cancel   ·   /exit", "2")
    print()


def execute(args: list[str], session: Session, interactive: bool = False) -> int:
    name, *tokens = args
    if name not in COMMANDS:
        raise InputError("unknown command. Try /help")
    parser = argparse.ArgumentParser(prog=f"refbound {name}", allow_abbrev=False)
    parser.add_argument("--json", action="store_true")
    if name in ("add", "use", "audit", "rebuild", "remove"):
        parser.add_argument("pin")
    if name == "audit":
        parser.add_argument("--from-version")
    if name == "remove":
        parser.add_argument("--yes", action="store_true")
    if name == "doctor":
        parser.add_argument("--workspace", action="store_true")
    if name == "connect":
        parser.add_argument("client", choices=CLIENTS)
        parser.add_argument("--project-root", type=Path)
    if name == "api":
        parser.add_argument("symbol")
        parser.add_argument("--pin")
        parser.add_argument("--parameter")
    if name == "search":
        parser.add_argument("query", nargs="+")
        parser.add_argument("--pin")
        parser.add_argument("--mode", choices=["hybrid", "bm25", "dense", "bm25-scoped"])
        parser.add_argument("--limit", type=int, default=4)
        parser.add_argument("--open", type=int)
        parser.add_argument("--rerank", action="store_true")
        parser.add_argument(
            "--focused", action="store_true", help="experimental MiniLM second pass"
        )
    if name == "source":
        parser.add_argument("rank", type=int)
    opts = parser.parse_args(tokens)
    status = 0
    human = not opts.json
    data: Any = {}
    root = Path.cwd()
    path = ws.database()

    def progress(msg: str) -> None:
        if human and sys.stderr.isatty():
            print(
                "  " + ui.paint(msg + "   ·   Ctrl-C to cancel", "2"), file=sys.stderr, flush=True
            )

    if name == "search":
        session.last = None
        start = time.perf_counter()
        progress("Ranking local passages")
        result = search(
            " ".join(opts.query), opts.pin, opts.mode, opts.limit, opts.rerank, focused=opts.focused
        )
        session.last = result
        elapsed = (time.perf_counter() - start) * 1000
        if opts.open is not None:
            data = details(result, opts.open)
            if human:
                ui.source(data)
        elif human:
            ui.cards(result, elapsed)
            if result.evidence:
                ui.line(
                    "/source 1   Replay and expand"
                    if interactive
                    else "Repeat with --open 1 to replay and expand."
                )
        else:
            data = asdict(result)
    elif name == "api":
        data = inspect_api(opts.symbol, opts.pin, opts.parameter)
        if human:
            ui.declaration(data)
        status = 0 if data["status"] in {"PRESENT", "DECLARED"} else 4
    elif name == "source":
        if session.last is None:
            raise InputError("search in this session first or use search 'terms' --open 1")
        data = details(session.last, opts.rank)
        if human:
            ui.source(data)
    elif name == "audit":
        progress("Comparing project calls against pinned declarations")
        data = audit(root, opts.pin, opts.from_version)
        status = {"breaking": 3, "inconclusive": 4, "binds-both": 0}[data["verdict"]]
        if human:
            ui.migration(data)
    elif name == "project":
        data = project(root)
        if human:
            ui.project_view(data)
    elif name == "catalog":
        data = [
            {
                "name": lib.package,
                "versions": [r.version for r in lib.releases],
                "license": lib.license,
                "repository": lib.repository,
                "api": bool(lib.api_import),
            }
            for lib in CATALOGUE
        ]
        if human:
            ui.title("Library catalog", "Choose an exact version with add NAME@VERSION")
            for row in data:
                ui.line(
                    f"{row['name']:<14} {'  '.join(row['versions'])}   "
                    f"{'docs + API' if row['api'] else 'docs'}"
                )
    elif name == "pins":
        data = {"selected": ws.selected(), "pins": [asdict(b) for b in ws.inventory()]}
        if human:
            ui.title(
                "Local snapshots",
                f"{path.stat().st_size / 1e6 if path.exists() else 0:.1f} MB"
                "   ·   select with use NAME@VERSION",
            )
            for b in data["pins"]:
                pin = f"{b['package']}@{b['version']}"
                ui.line(f"{'*' if pin == data['selected'] else ' '} {pin}   {b['commit'][:12]}")
    elif name in ("add", "remove", "rebuild", "use"):
        value = opts.pin
        if name == "add" and "@" not in value:
            value += f"@{baseline(root, value)}"
        lib, rel = ws.parse_pin(value)
        if name == "remove" and not opts.yes:
            raise InputError(f"removes {value} and its vectors. Repeat with --yes to confirm")
        if name == "use":
            ws.select(value)
            action = "selected"
        else:
            progress(f"{name}   {lib.repository}   {rel.commit[:12]}   {lib.license}")
            action = ws.change(value, name)
        session.last = None
        data = {
            "pin": value,
            "commit": rel.commit,
            "status": action,
            "active": ws.selected(),
            "bytes": path.stat().st_size,
        }
        if human:
            ui.title(
                f"{value}   /   {action}",
                f"{lib.repository}   {rel.commit[:12]}   {lib.license}"
                f"   ·   {data['bytes'] / 1e6:.1f} MB total",
            )
            if name != "remove":
                ui.line(
                    "Search now   "
                    + (rel.smoke_query if interactive else f'refbound search "{rel.smoke_query}"')
                )
    elif name == "connect":
        data = preview(opts.client, opts.project_root)
        if human:
            ui.title(
                "Connection preview",
                "No changes made. Skip if refbound already exists. Keep other servers.",
            )
            if not data["ready"]:
                ui.line("Add a snapshot before starting the server.")
            cfg = data["preview"]
            print(ui.clean(cfg if isinstance(cfg, str) else json.dumps(cfg, indent=2)))
            ui.line("Search defaults to bm25. Your client may forward retrieved text.")
            if opts.client == "codex":
                if not opts.project_root:
                    ui.line("To enable exact project pins, preview again with --project-root .")
                ui.line("Optional AGENTS.md guidance")
                ui.line(data["guidance"])
    elif name in ("setup", "settings", "doctor"):
        from refbound.model_artifacts import model_plan

        if name == "setup":
            with ws.writer():
                pass
        data = {
            "home": str(ws.home()),
            "database": str(path),
            "git": shutil.which("git") is not None,
            "index_bytes": path.stat().st_size if path.exists() else 0,
            "models": [model_plan(k) for k in ("embedding", "minilm-v1")],
        }
        if name == "doctor" and path.exists():
            from refbound.database import connection
            from refbound.store import inspect

            with connection(path) as db:
                data["index"] = asdict(inspect(db))
            data["integrity"] = "ok"
        if human:
            ui.title("Workspace", data["home"])
            ui.line(
                f"Git {'ready' if data['git'] else 'missing'}"
                f"   ·   index {data.get('integrity', 'local') if path.exists() else 'empty'}"
                f"   ·   {data['index_bytes'] / 1e6:.1f} MB"
            )
            ui.line("Start with refbound add httpx@0.28.1")
            ui.line("Optional local models   /   explicit downloads only", "1")
            for m, license_name in zip(data["models"], ("MIT", "Apache-2.0"), strict=True):
                ui.line(
                    f"{m['profile']}   {m['artifact_disk_bytes'] / 1e6:.1f} MB   {license_name}"
                )
            ui.line("Use refbound models --help for provisioning and vector builds.")
    else:
        data = {"help": HELP}
        if human:
            print(HELP)
    if opts.json:
        print(json.dumps(data, sort_keys=True))
    return status


def models(args: list[str]) -> int:
    from refbound.embeddings import ModelSettings, embedding_runtime
    from refbound.materialize import materialize
    from refbound.model_artifacts import MODELS, model_plan, provision

    parser = argparse.ArgumentParser(
        prog="refbound models",
        description="Model setup. Build vectors with models build NAME@VERSION.",
    )
    parser.add_argument("action", choices=["install", "build", "plan"])
    parser.add_argument(
        "name", help="embedding or minilm-v1 for plan/install, exact library pin for build"
    )
    opts = parser.parse_args(args)
    model = ModelSettings(ws.home() / "models")
    if opts.action == "build":
        with ws.writer(), embedding_runtime(model) as runtime:
            b = ws.require(opts.name)
            print(
                json.dumps(
                    asdict(
                        materialize(
                            ws.database(), b.package, b.version, model.batch_size, runtime.embed
                        )
                    )
                )
            )
    else:
        if opts.name not in ("embedding", "minilm-v1"):
            raise InputError("choose embedding or minilm-v1")
        print(json.dumps(model_plan(opts.name), indent=2), flush=True)
        if opts.action == "install":
            with ws.writer():
                provision(MODELS[opts.name], model.root / opts.name)
    return 0


def interactive(plain: bool) -> int:
    welcome()
    state = Session()
    prompt = None
    if (
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and not plain
        and os.environ.get("TERM") != "dumb"
    ):
        from prompt_toolkit import PromptSession
        from prompt_toolkit.completion import WordCompleter
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.key_binding.bindings.completion import display_completions_like_readline
        from prompt_toolkit.styles import Style

        keys = KeyBindings()
        keys.add("tab")(display_completions_like_readline)

        pins = [f"{lib.package}@{r.version}" for lib in CATALOGUE for r in lib.releases]
        choices = [f"/{key}" for key in COMMANDS]
        for key in ("add", "use", "audit", "remove", "rebuild"):
            choices.extend(f"/{key} {pin}" for pin in pins)
        choices.extend(f"/connect {client}" for client in CLIENTS)
        prompt = PromptSession[str](
            key_bindings=keys,
            completer=WordCompleter(choices, sentence=True),
            complete_while_typing=False,
            enable_history_search=True,
            style=Style.from_dict({"prompt": "bold #ff701a"}) if ui.color() else None,
        )
    while True:
        try:
            try:
                label = "  " + ui.clean(ws.selected() or "refbound")[:32] + " › "
            except ERRORS:
                label = "  refbound › "
            if prompt:
                text = prompt.prompt([("class:prompt", label)])
            else:
                text = input(label if sys.stdin.isatty() else "")
            text = text.strip()
            if not text:
                continue
            if text in ("/exit", "/quit"):
                return 0
            if text.startswith("/"):
                args = shlex.split(text[1:])
                if not args:
                    args = ["help"]
            else:
                args = ["search", text]
            execute(args, state, True)
        except EOFError:
            return 0
        except SystemExit:
            continue
        except KeyboardInterrupt:
            ui.line("Cancelled. Ready for a new command.")
        except ERRORS as exc:
            ui.line(f"{str(exc)[:320]}   ·   /help", "1")


def run(args: list[str]) -> int:
    try:
        if not args or args == ["--plain"]:
            if not args and not sys.stdin.isatty():
                welcome()
                return 0
            return interactive(bool(args))
        if args[0] == "models":
            return models(args[1:])
        return execute(args, Session())
    except ERRORS as exc:
        msg = ui.clean(str(exc)[:500])
        print(
            json.dumps({"error": msg}) if "--json" in args else f"refbound   {msg}", file=sys.stderr
        )
        return 2 if isinstance(exc, (ValueError, InputError)) else 1
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        return 130
