"""Local readiness checks. No network calls or index mutations."""

import platform
import sqlite3
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from refbound.application import configured_policy
from refbound.database import SCHEMA_VERSION, connection, schema_version, transaction
from refbound.embeddings import REPRESENTATION, ModelSettings
from refbound.inputs import RefboundError
from refbound.model_artifacts import EMBEDDING, GENERATOR, verify_model
from refbound.ranking import RetrievalSettings
from refbound.reranker import RerankSettings
from refbound.vectors import find_representation

MCP_SDK_VERSION = "2.3.0"


def doctor(
    database: Path,
    model: ModelSettings,
    policy_path: Path,
    retrieval: RetrievalSettings,
    reranker: RerankSettings,
    *,
    check_generator: bool = False,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "response_schema_version": 1,
        "python": platform.python_version(),
        "refbound": version("refbound"),
        "sqlite": sqlite3.sqlite_version,
        "database": {"status": "unavailable", "max_schema_version": SCHEMA_VERSION},
        "fts5": {"status": "unchecked"},
        "sqlite_vec": {"status": "unchecked"},
        "models": {},
        "diagnostics": [],
    }

    def failure(code: str, reason: str) -> None:
        report["diagnostics"].append({"code": code, "message": reason[:500]})

    try:
        sdk = version("mcp")
        report["mcp_sdk"] = {
            "version": sdk,
            "status": "ready" if sdk == MCP_SDK_VERSION else "incompatible",
        }
        if sdk != MCP_SDK_VERSION:
            failure("MCP_SDK_INCOMPATIBLE", "run uv sync --locked for the supported SDK")
    except PackageNotFoundError:
        report["mcp_sdk"] = {"status": "missing"}
        failure("MCP_SDK_MISSING", "run uv sync --locked to install the official SDK")

    try:
        with connection(database) as db, transaction(db):
            db.set_progress_handler(lambda: 1, 2_000_000)
            current = schema_version(db)
            report["database"] = {
                "status": "ready",
                "schema_version": current,
                "max_schema_version": SCHEMA_VERSION,
                "query_only": db.execute("PRAGMA query_only").fetchone() == (1,),
            }
            try:
                db.execute(
                    "SELECT rowid FROM occurrence_fts WHERE occurrence_fts MATCH ? LIMIT 1",
                    ('"refbound_doctor_probe"',),
                ).fetchone()
                report["fts5"] = {"status": "ready"}
            except sqlite3.Error:
                report["fts5"] = {"status": "unavailable"}
                failure("FTS5_UNAVAILABLE", "check the local index with refbound inspect")
            report["sqlite_vec"] = {
                "status": "ready",
                "version": db.execute("SELECT vec_version()").fetchone()[0],
            }
            packages, bindings = db.execute(
                "SELECT count(DISTINCT package), count(*) FROM version_bindings"
            ).fetchone()
            rep_id = find_representation(db, REPRESENTATION)
            (vectors,) = db.execute(
                """SELECT count(*) FROM version_bindings b JOIN vector_coverage v
                   ON v.snapshot_id = b.snapshot_id WHERE v.representation_id = ?""",
                (rep_id,),
            ).fetchone()
            api = 0
            if current >= 2:
                (api,) = db.execute(
                    """SELECT count(*) FROM version_bindings b JOIN api_snapshots a
                       ON a.snapshot_id = b.snapshot_id AND a.package = b.package"""
                ).fetchone()
            report["inventory"] = {
                "packages": packages,
                "versions": bindings,
                "published_vector_versions": vectors,
                "published_api_versions": api,
            }
            if not bindings:
                failure("NO_INDEXED_VERSIONS", "ingest a local documentation snapshot")
            if vectors < bindings:
                failure(
                    "VECTOR_COVERAGE_MISSING",
                    "run build-vectors for exact versions that need hybrid queries",
                )
            if api < bindings:
                failure(
                    "API_SNAPSHOT_MISSING",
                    "run build-api for exact versions that need static comparison",
                )
    except (RefboundError, OSError, sqlite3.Error) as error:
        report["database"]["status"] = "unavailable"
        failure("DATABASE_UNAVAILABLE", str(error))
        if "sqlite-vec" in str(error):
            report["sqlite_vec"] = {"status": "unavailable"}

    manifests = {"embedding": EMBEDDING, "reranker": reranker.manifest}
    if check_generator:
        manifests["generator"] = GENERATOR
    for label, manifest in manifests.items():
        directory = model.root.resolve() / (reranker.directory if label == "reranker" else label)
        try:
            verify_model(manifest, directory)
            report["models"][label] = {"status": "verified", "revision": manifest.revision}
        except (RefboundError, OSError) as error:
            report["models"][label] = {
                "status": "invalid" if directory.is_dir() else "missing",
                "revision": manifest.revision,
            }
            failure(f"{label.upper()}_ARTIFACTS_UNAVAILABLE", str(error))
    try:
        policy = configured_policy(policy_path, retrieval, reranker)
        report["policy"] = {
            "status": "compatible",
            "scope": "development",
            "fingerprint": policy.fingerprint(),
        }
    except (RefboundError, OSError) as error:
        report["policy"] = {"status": "incompatible"}
        failure("POLICY_INCOMPATIBLE", str(error))
    return report
