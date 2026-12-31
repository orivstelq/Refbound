"""Scrollback-friendly views. Never interpret terminal escapes from documents."""

import os
import shutil
import sys
import textwrap
from typing import Any

from refbound.retrieval import QueryResult


def color() -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ and os.getenv("TERM") != "dumb"


def clean(value: object) -> str:
    return "".join(c if c.isprintable() or c == "\n" else " " for c in str(value))


def width() -> int:
    return max(24, min(94, shutil.get_terminal_size().columns - 3))


def paint(value: object, code: str = "1;38;5;208") -> str:
    text = clean(value)
    return f"\033[{code}m{text}\033[0m" if color() else text


def line(value: object, code: str = "", indent: str = "  ") -> None:
    for part in clean(value).split("\n"):
        for chunk in textwrap.wrap(part, width() - len(indent), replace_whitespace=False) or [""]:
            print(indent + (paint(chunk, code) if code else chunk))


def compact(value: object, span: int = 1) -> str:
    return textwrap.shorten(
        " ".join(clean(value).split()), width=max(15, width() - 6) * span, placeholder="…"
    )


def title(label: str, detail: str = "") -> None:
    print()
    line(label, "1;38;5;208")
    if detail:
        line(detail, "2")


def cards(result: QueryResult, ms: float) -> None:
    assert result.scope
    mode = "MiniLM" if result.reranker_fingerprint else result.mode
    title(
        f"{result.scope.package} {result.scope.version}   /   {mode}   /   {ms:.1f} ms",
        f"{result.scope.commit[:12]}   ·   {len(result.evidence)} passages   ·   ranked evidence",
    )
    if not result.evidence:
        line("No matching text. Try a symbol or fewer terms. Absence is inconclusive.")
    for n, hit in enumerate(result.evidence, 1):
        c = hit.occurrences[0]
        heading = " / ".join(h.title for h in c.headings[-2:]) or c.source_path
        print()
        line(f"{n:02}   {compact(heading)}", "1")
        if hit.reranker:
            score = f"MiniLM {hit.reranker.score:.3f}"
        elif result.mode == "hybrid":
            score = f"RRF {hit.fusion_score:.4f}"
        else:
            score = "  ".join(f"{key} {v.score:.3f}" for key, v in hit.components.items())
        line(f"{c.source_path}  L{c.start_line}–{c.end_line}   ·   {score}", "38;5;208", "     ")
        preview = compact(c.quote, 2)
        line(preview, "", "     ")
        if len(c.quote.strip()) < 65:
            line("Short excerpt   ·   expand for surrounding lines", "2", "     ")
    print()


def declaration(data: dict[str, Any]) -> None:
    side = data["endpoint"]
    scope = side["scope"]
    title(
        f"{data['symbol']}   /   {scope['package']} {scope['version']}",
        f"Static declaration   ·   {scope['commit'][:12]}",
    )
    if p := data["declaration"]:
        if p["default"] is not None:
            label = f"default expression = {p['default']}"
        else:
            label = "required" if p["required"] else "no declared default"
        line(f"{p['name']}   {p['kind']}   {label}")
    elif data["status"] == "PRESENT":
        symbol = side["symbol"]
        line(symbol["kind"])
        if symbol["parameters"] is not None:
            names = [p["name"] for p in symbol["parameters"]]
            line("Parameters   " + (", ".join(names) or "none"))
            if names:
                line("Use --parameter NAME to inspect a declared default.", "2")
    elif data["status"] == "NOT_DECLARED":
        line(f"No explicit parameter named {data['parameter']}. Use check-calls for binding.")
    elif data["status"] == "ABSENT":
        line("No public declaration found in this static inventory.")
    else:
        line("Declaration or signature unresolved. Check catalog for API coverage.")
    for issue in side["diagnostics"][:3]:
        line(issue["code"], "2")
    for citation in side["evidence"]:
        r = citation["reference"]
        line(f"{r['role']}   {r['source_path']}  L{r['start_line']}–{r['end_line']}", "2")
    line("Runtime behavior is unverified. Use --json for full references.", "2")


def source(data: dict[str, Any]) -> None:
    c = data["citation"]
    title(
        f"Verified   /   {c['source_path']}   L{c['start_line']}–{c['end_line']}",
        f"UTF-8 bytes [{c['start_byte']}, {c['end_byte']})   ·   provenance only",
    )
    if data["before"]:
        line("Nearby lines above", "2")
        line(data["before"], "2")
    line("Quoted span", "1;38;5;208")
    inside = False
    for part in clean(c["quote"]).splitlines():
        if part.lstrip().startswith("```"):
            inside = not inside
        if color() and (inside or part.strip().startswith((">>>", "import ", "from "))):
            from pygments import highlight  # type: ignore[import-untyped]
            from pygments.formatters import Terminal256Formatter  # type: ignore[import-untyped]
            from pygments.lexers import PythonLexer  # type: ignore[import-untyped]

            print(
                "  "
                + highlight(part, PythonLexer(), Terminal256Formatter(style="native")).rstrip("\n")
            )
        else:
            line(part)
    if data["after"]:
        line("Nearby lines below", "2")
        line(data["after"], "2")
    print("  " + paint(data["url"], "4"))


def migration(report: dict[str, Any]) -> None:
    title(
        f"Upgrade review   /   {report['verdict']}",
        f"{report['files_considered']} Python files   ·   static call shapes only",
    )
    if report["baseline_metadata_conflict"]:
        line("Selected baseline differs from local metadata.", "1")
    for row in report["findings"][:20]:
        call = row["call"]
        line(f"{row['path']}:{call['line']}   {call['symbol']}   {row['verdict']}", "1")
        line(row["reason"])
    for skipped in report["skipped_files"][:5]:
        line(f"Skipped {skipped['path']} ({skipped['reason']})")
    if not report["findings"]:
        line("No supported direct calls found. Runtime compatibility remains unknown.")
    for decl, delta in list(zip(report["declarations"], report["structural_changes"], strict=True))[
        :4
    ]:
        title(decl["symbol"])
        for side in ("before", "after"):
            endpoint = decl[side]
            if not endpoint["symbol"] or not endpoint["evidence"]:
                line(f"{side}   {endpoint['status']}")
                continue
            params = endpoint["symbol"]["parameters"] or []
            sig = ", ".join(p["name"] for p in params)
            ref = endpoint["evidence"][-1]["reference"]
            line(f"{ref['version']}   ({sig})")
            line(f"{ref['source_path']}:{ref['start_line']}   {ref['commit'][:12]}", "2")
        for change in [c for c in delta["changes"] if c["label"] != "UNCHANGED"][:8]:
            line(f"{change['label'].lower().replace('_', ' ')}   {change['subject']}", "38;5;208")
    line("Showing up to 20 calls, 5 skips and 4 declarations. Use --json for full evidence.")
    line("Review dynamic arguments and behavior separately. No files changed.")


def project_view(data: dict[str, Any]) -> None:
    line(f"{data['directory']}   /   {len(data['declarations'])} declarations", "1")
    for row in data["curated"]:
        specs = ", ".join(d["specifier"] or "*" for d in row["declarations"])
        lock = row["uv_lock"]["version"] or "—"
        installed = ", ".join(row["installed_versions"] or []) or "—"
        line(f"{row['package']}{specs}   lock {lock}   installed {installed}")
    if data["diagnostics"]:
        line("Some dependency metadata was skipped. Check project --json.")
