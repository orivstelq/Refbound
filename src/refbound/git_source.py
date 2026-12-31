"""Read local Git objects through an isolated, read-only Git view."""

import io
import os
import re
import selectors
import stat
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import new
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic

from refbound.inputs import InputError, Limits, RefboundError
from refbound.markdown import Document, parse_document

_GIT_PATH = "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"
_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_REF = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,239}")
_TREE_BYTES = 8 * 1024 * 1024
_REF_BYTES = 2 * 1024 * 1024
_OBJECT_ENTRIES = 200_000


@dataclass(frozen=True)
class Snapshot:
    commit: str
    source_ref: str
    documents: tuple[Document, ...]


@dataclass(frozen=True)
class GitBlob:
    path: str
    oid: str
    raw: bytes


@dataclass(frozen=True)
class GitSnapshot:
    commit: str
    source_ref: str
    blobs: tuple[GitBlob, ...]


def _run_git(
    executable: str,
    git_dir: Path,
    args: tuple[str, ...],
    timeout: float,
    limit: int,
    *,
    object_dir: Path | None = None,
    missing_ok: bool = False,
    input_fd: int | None = None,
) -> bytes:
    if timeout <= 0:
        raise RefboundError("Git snapshot preparation deadline exceeded")
    env = {
        "PATH": _GIT_PATH,
        "LC_ALL": "C",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_TERMINAL_PROMPT": "0",
    }
    if object_dir is not None:
        env["GIT_OBJECT_DIRECTORY"] = str(object_dir)
    command = [
        executable,
        "--no-pager",
        "--git-dir",
        str(git_dir),
        "-c",
        "protocol.allow=never",
        "-c",
        "core.hooksPath=/dev/null",
        "-c",
        "core.deltaBaseCacheLimit=16m",
        *args,
    ]
    end = monotonic() + timeout
    with (
        subprocess.Popen(
            command,
            cwd=git_dir,
            env=env,
            stdin=input_fd if input_fd is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process,
        selectors.DefaultSelector() as selector,
    ):
        assert process.stdout is not None and process.stderr is not None
        output, diagnostics = bytearray(), bytearray()
        selector.register(process.stdout, selectors.EVENT_READ, (output, limit))
        selector.register(process.stderr, selectors.EVENT_READ, (diagnostics, 8 * 1024))
        try:
            while selector.get_map():
                remaining = end - monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                for key, _ in selector.select(remaining):
                    buffer, cap = key.data
                    block = os.read(key.fd, min(64 * 1024, cap - len(buffer) + 1))
                    if not block:
                        selector.unregister(key.fileobj)
                        continue
                    if len(buffer) + len(block) > cap:
                        raise RefboundError(f"Git {args[0]} exceeded its output limit")
                    buffer.extend(block)
            result = process.wait(timeout=max(0, end - monotonic()))
        except subprocess.TimeoutExpired as error:
            raise RefboundError(f"Git {args[0]} timed out") from error
        finally:
            if process.poll() is None:
                process.kill()
    if result != 0 and not (missing_ok and result == 1):
        detail = diagnostics.decode("utf-8", "replace").strip()
        raise RefboundError(f"Git {args[0]} failed (exit {result}): {detail[:400]!r}")
    return bytes(output)


def _kind(path: Path) -> int:
    try:
        return stat.S_IFMT(path.lstat().st_mode)
    except FileNotFoundError:
        return 0


def _metadata(root: Path, relative: str, limit: int) -> bytes | None:
    # Validate every component before opening any metadata file.
    parts = relative.split("/")
    path = root
    for part in parts[:-1]:
        path /= part
        kind = _kind(path)
        if kind == 0:
            return None
        if kind != stat.S_IFDIR:
            raise RefboundError(f"unsafe Git metadata directory {relative!r}")
    path /= parts[-1]
    kind = _kind(path)
    if kind == 0:
        return None
    if kind != stat.S_IFREG:
        raise RefboundError(f"unsafe Git metadata file {relative!r}")
    with path.open("rb") as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        raise RefboundError(f"Git metadata {relative!r} exceeds its byte limit")
    return data


def _check_objects(objects: Path, deadline: float) -> None:
    if _kind(objects) != stat.S_IFDIR:
        raise RefboundError("Git objects must be in a local, non-symlink directory")
    count = 0
    with os.scandir(objects) as roots:
        for root in roots:
            if not re.fullmatch(r"[0-9a-f]{2}|info|pack", root.name):
                raise RefboundError("unsupported Git object directory layout")
            if not root.is_dir(follow_symlinks=False):
                raise RefboundError("unsafe Git object directory")
            with os.scandir(root.path) as entries:
                for entry in entries:
                    count += 1
                    if count > _OBJECT_ENTRIES or monotonic() >= deadline:
                        raise RefboundError("Git object directory exceeds preparation limits")
                    if not entry.is_file(follow_symlinks=False):
                        raise RefboundError("unsafe Git object-store entry")
                    if entry.name in {"alternates", "http-alternates"} or entry.name.endswith(
                        ".promisor"
                    ):
                        raise RefboundError("Git alternates and promisor packs are unsupported")


def _check_ref(ref: str) -> None:
    if (
        not _REF.fullmatch(ref)
        or ".." in ref
        or any(
            not part or part.startswith(".") or part.endswith((".", ".lock"))
            for part in ref.split("/")
        )
    ):
        raise InputError("use HEAD, an unambiguous branch/tag name, or a full commit ID")


def _packed_refs(root: Path, wanted: set[str]) -> dict[str, bytes]:
    packed = _metadata(root, "packed-refs", _REF_BYTES) or b""
    result: dict[str, bytes] = {}
    names = {name.encode("ascii"): name for name in wanted}
    for line in packed.splitlines():
        if line.startswith((b"#", b"^")):
            continue
        oid, separator, name = line.partition(b" ")
        if not separator:
            raise RefboundError("malformed packed Git ref")
        if name in names:
            if names[name] in result:
                raise RefboundError("duplicate packed Git ref")
            result[names[name]] = oid
    return result


def _resolve_ref(root: Path, ref: str, oid_length: int) -> tuple[str, str]:
    if _OID.fullmatch(ref):
        if len(ref) != oid_length:
            raise InputError("commit ID length does not match the repository object format")
        return ref, ref

    _check_ref(ref)
    if ref == "HEAD":
        head = _metadata(root, "HEAD", 256)
        if head is None:
            raise RefboundError("selected Git repository has no HEAD")
        if not head.startswith(b"ref: "):
            return ref, _read_oid(head, oid_length)
        target = head[5:].rstrip(b"\n").decode("ascii", "replace")
        _check_ref(target)
        if not target.startswith("refs/heads/"):
            raise RefboundError("Git HEAD must point to a local branch")
        candidates = [target]
    elif ref.startswith("refs/"):
        if not ref.startswith(("refs/heads/", "refs/tags/", "refs/remotes/")):
            raise InputError("use a fully qualified branch, tag, or remote-tracking ref")
        candidates = [ref]
    else:
        candidates = [f"refs/heads/{ref}", f"refs/tags/{ref}"]

    packed = _packed_refs(root, set(candidates))
    resolved: list[tuple[str, bytes]] = []
    for name in candidates:
        loose = _metadata(root, name, 256)
        value = loose if loose is not None else packed.get(name)
        if value is not None:
            resolved.append((name, value))
    if len(resolved) != 1:
        message = "ambiguous; use refs/heads/... or refs/tags/..." if resolved else "not found"
        raise RefboundError(f"Git ref {ref!r} is {message}")
    name, value = resolved[0]
    return name, _read_oid(value, oid_length)


def _read_oid(value: bytes, length: int) -> str:
    oid = value.rstrip(b"\n").decode("ascii", "replace")
    if len(oid) != length or not _OID.fullmatch(oid):
        raise RefboundError("malformed Git object ID or unsupported symbolic Git ref")
    return oid


def git_object_digest(algorithm: str, kind: str, raw: bytes) -> str:
    digest = new(algorithm)
    digest.update(f"{kind} {len(raw)}\0".encode("ascii"))
    digest.update(raw)
    return digest.hexdigest()


def safe_source_path(path: str) -> bool:
    return bool(
        1 <= len(path.encode("utf-8")) <= 1024
        and not any(part.casefold() in {"", ".", "..", ".git"} for part in path.split("/"))
        and not any(ord(c) < 32 or 127 <= ord(c) <= 159 or c in "\\:" for c in path)
    )


def _tree_files(
    tree: bytes, oid_length: int, *, skip_links: bool
) -> tuple[list[tuple[str, str, int]], set[str]]:
    if tree and not tree.endswith(b"\0"):
        raise RefboundError("malformed Git tree listing")
    files: list[tuple[str, str, int]] = []
    paths: set[str] = set()
    trees: set[str] = set()
    for index, row in enumerate(tree[:-1].split(b"\0") if tree else []):
        if index >= 25_000:
            raise RefboundError("Git tree exceeds the 25000-entry inspection limit")
        metadata, separator, raw_path = row.partition(b"\t")
        fields = metadata.split()
        if not separator or len(fields) != 4 or not 1 <= len(raw_path) <= 1024:
            raise RefboundError("malformed or oversized Git tree entry")
        mode, kind, raw_oid, raw_size = fields
        oid = _read_oid(raw_oid, oid_length)
        try:
            path = raw_path.decode("utf-8")
        except UnicodeDecodeError as error:
            raise RefboundError("Git tree has a path that is not UTF-8") from error
        if not safe_source_path(path) or path in paths:
            raise RefboundError(f"unsafe or duplicate Git path {path!r}")
        paths.add(path)
        if (mode, kind, raw_size) == (b"040000", b"tree", b"-"):
            trees.add(oid)
            continue
        if skip_links and (
            (mode == b"120000" and kind == b"blob" and raw_size.isdigit())
            or (mode, kind, raw_size) == (b"160000", b"commit", b"-")
        ):
            # A scoped import never selects these objects or opens their targets.
            continue
        if mode not in {b"100644", b"100755"} or kind != b"blob" or not raw_size.isdigit():
            raise RefboundError(f"unsupported Git tree entry at {path!r}; use regular files")
        files.append((path, oid, int(raw_size)))
    return sorted(files), trees


def _validate_raw_tree(tree: bytes, oid_width: int, *, skip_links: bool) -> None:
    offset = 0
    names: set[bytes] = set()
    while offset < len(tree):
        end = tree.find(b"\0", offset)
        if end < 0 or end + 1 + oid_width > len(tree):
            raise RefboundError("malformed raw Git tree")
        mode, _, name = tree[offset:end].partition(b" ")
        if (
            (
                mode not in {b"40000", b"100644", b"100755"}
                and not (skip_links and mode in {b"120000", b"160000"})
            )
            or not name
            or b"/" in name
            or name in names
        ):
            raise RefboundError("unsupported mode or unsafe name in raw Git tree")
        names.add(name)
        offset = end + 1 + oid_width


def _check_trees(raw: bytes, oids: list[str], algorithm: str, skip_links: bool) -> None:
    """Consume exact batch frames, separately enforcing the original total tree limit."""
    stream = io.BytesIO(raw)
    budget = _TREE_BYTES
    for oid in oids:
        header = stream.readline(96)
        fields = header.split()
        if (
            len(fields) != 3
            or fields[:2] != [oid.encode(), b"tree"]
            or not fields[2].isdigit()
            or not header.endswith(b"\n")
        ):
            raise RefboundError("invalid Git tree batch header")
        size = int(fields[2])
        if size > budget:
            raise RefboundError("Git tree objects exceeded their output limit")
        tree = stream.read(size)
        if (
            len(tree) != size
            or stream.read(1) != b"\n"
            or git_object_digest(algorithm, "tree", tree) != oid
        ):
            raise RefboundError("invalid Git tree object digest")
        _validate_raw_tree(tree, len(oid) // 2, skip_links=skip_links)
        budget -= size
    if stream.read(1):
        raise RefboundError("unexpected trailing Git tree object")


def read_snapshot(
    repo: Path,
    ref: str,
    limits: Limits,
    select: Callable[[tuple[str, ...]], set[str]],
    *,
    skip_links: bool = False,
) -> GitSnapshot:
    """Select regular paths from a verified Git tree, then verify and bound their blobs."""

    _check_ref(ref)
    deadline = monotonic() + limits.prepare_seconds
    executable = which("git", path=_GIT_PATH)
    if executable is None:
        raise RefboundError("Git executable not found in a standard system location")
    if _kind(repo) != stat.S_IFDIR:
        raise RefboundError("select a local Git repository directory")
    repo = repo.resolve()
    dotgit = _kind(repo / ".git")
    if dotgit not in {0, stat.S_IFDIR}:
        raise RefboundError("linked worktrees and symlinked .git paths are unsupported")
    root = repo / ".git" if dotgit else repo
    if _metadata(root, "HEAD", 256) is None:
        raise RefboundError("select the root of a local Git repository")
    objects = root / "objects"
    _check_objects(objects, deadline)
    raw_config = _metadata(root, "config", 64 * 1024) or b""

    with TemporaryDirectory(prefix="refbound-git-") as directory:
        isolated = Path(directory)
        (isolated / "objects").mkdir()
        (isolated / "refs").mkdir()
        (isolated / "HEAD").write_bytes(b"ref: refs/heads/unused\n")
        (isolated / "source-config").write_bytes(raw_config)

        def git(
            *args: str, limit: int = 1024, source_objects: bool = True, missing_ok: bool = False
        ) -> bytes:
            return _run_git(
                executable,
                isolated,
                args,
                min(limits.git_seconds, deadline - monotonic()),
                limit,
                object_dir=objects if source_objects else None,
                missing_ok=missing_ok,
            )

        # Read only the format declaration in isolation. Includes and repository settings
        # such as filters, aliases, hooks, remote helpers and fsmonitor never take effect.
        extensions = git(
            "config",
            "--file",
            "source-config",
            "--no-includes",
            "--get-regexp",
            "^extensions\\.",
            source_objects=False,
            missing_ok=True,
        )
        if extensions not in {
            b"",
            b"extensions.objectformat sha1\n",
            b"extensions.objectformat sha256\n",
        }:
            raise RefboundError("unsupported Git repository extensions")
        algorithm = "sha256" if extensions.endswith(b" sha256\n") else "sha1"
        length = 64 if algorithm == "sha256" else 40
        if algorithm == "sha256":
            (isolated / "config").write_bytes(
                b"[core]\nrepositoryformatversion = 1\n[extensions]\nobjectformat = sha256\n"
            )
        source_ref, oid = _resolve_ref(root, ref, length)
        commit = _read_oid(
            git("rev-parse", "--verify", "--end-of-options", oid + "^{commit}"), length
        )
        if source_ref == oid and oid != commit:
            raise InputError(
                "a full object ID must identify a commit; use a ref for an annotated tag"
            )
        # Verify the tagged object chain and the commit that supplies the root tree.
        for _ in range(8):
            if oid == commit:
                break
            tag = git("cat-file", "tag", oid, limit=256 * 1024)
            target, _, _ = tag.partition(b"\n")
            if not target.startswith(b"object ") or git_object_digest(algorithm, "tag", tag) != oid:
                raise RefboundError("invalid Git tag object digest or target")
            oid = _read_oid(target[7:], length)
        if oid != commit:
            raise RefboundError("Git annotated tag chain exceeds eight objects")
        commit_bytes = git("cat-file", "commit", commit, limit=1024 * 1024)
        header, _, _ = commit_bytes.partition(b"\n")
        if (
            not header.startswith(b"tree ")
            or git_object_digest(algorithm, "commit", commit_bytes) != commit
        ):
            raise RefboundError("invalid Git commit object digest or root tree")
        root_tree = _read_oid(header[5:], length)
        tree = git("ls-tree", "-r", "-t", "-l", "-z", "--full-tree", commit, limit=_TREE_BYTES)
        files, tree_oids = _tree_files(tree, length, skip_links=skip_links)
        # Thousands of subprocess launches dominated large snapshots. Feed only validated
        # full IDs via a private file so stdin cannot block bounded stdout/stderr draining.
        ordered = sorted(tree_oids | {root_tree})
        with TemporaryFile(dir=isolated) as ids:
            ids.write("".join(oid + "\n" for oid in ordered).encode("ascii"))
            ids.seek(0)
            raw = _run_git(
                executable,
                isolated,
                ("cat-file", "--batch"),
                min(limits.git_seconds, deadline - monotonic()),
                _TREE_BYTES + 96 * len(ordered),
                object_dir=objects,
                input_fd=ids.fileno(),
            )
        _check_trees(raw, ordered, algorithm, skip_links)
        wanted = select(tuple(path for path, _, _ in files))
        selected = [(path, oid, size) for path, oid, size in files if path in wanted]
        if len(selected) != len(wanted):
            raise RefboundError("selection requested a path outside the verified Git tree")
        if len(selected) > limits.files:
            raise RefboundError(f"snapshot exceeds the {limits.files}-file limit")
        if sum(size for _, _, size in selected) > limits.snapshot_bytes:
            raise RefboundError(f"snapshot exceeds the {limits.snapshot_bytes}-byte source limit")
        blobs = []
        for path, blob_oid, size in selected:
            if size > limits.file_bytes:
                raise RefboundError(f"{path!r} exceeds the {limits.file_bytes}-byte file limit")
            raw = git("cat-file", "blob", blob_oid, limit=size)
            if len(raw) != size or git_object_digest(algorithm, "blob", raw) != blob_oid:
                raise RefboundError(f"Git blob size or object digest mismatch for {path!r}")
            blobs.append(GitBlob(path, blob_oid, raw))
        if monotonic() >= deadline:
            raise RefboundError("Git snapshot preparation deadline exceeded")
    return GitSnapshot(commit, source_ref, tuple(blobs))


def prepare_snapshot(
    repo: Path, ref: str, limits: Limits, sources: tuple[str, ...] = ()
) -> Snapshot:
    deadline = monotonic() + limits.prepare_seconds
    if len(sources) > 64 or any(not safe_source_path(path.removesuffix("/")) for path in sources):
        raise InputError("provide up to 64 safe documentation paths or directory prefixes")

    def select(paths: tuple[str, ...]) -> set[str]:
        if not sources:
            return {path for path in paths if path.lower().endswith((".md", ".markdown"))}
        eligible = [
            path
            for path in paths
            if path.lower().endswith((".md", ".markdown", ".rst", ".txt", ".mdx"))
        ]
        selected: set[str] = set()
        for source in sources:
            matches = (
                {
                    path
                    for path in eligible
                    if path.startswith(source) and not path.lower().endswith(".txt")
                }
                if source.endswith("/")
                else {path for path in eligible if path == source}
            )
            if not matches:
                raise RefboundError(f"no supported regular documentation files at {source!r}")
            selected.update(matches)
        return selected

    snapshot = read_snapshot(repo, ref, limits, select, skip_links=bool(sources))
    documents = []
    remaining = limits.chunks
    for blob in snapshot.blobs:
        document = parse_document(blob.path, blob.oid, blob.raw, limits, remaining)
        documents.append(document)
        remaining -= len(document.chunks)
        if monotonic() >= deadline:
            raise RefboundError("Git snapshot preparation deadline exceeded")
    return Snapshot(snapshot.commit, snapshot.source_ref, tuple(documents))
