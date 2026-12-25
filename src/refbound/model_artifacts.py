"""Pinned model manifests and explicit, verified artifact provisioning."""

import hashlib
import tempfile
from dataclasses import dataclass
from pathlib import Path
from shutil import disk_usage
from time import monotonic
from urllib.request import urlopen

from refbound.inputs import RefboundError


@dataclass(frozen=True)
class Artifact:
    path: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Model:
    name: str
    repository: str
    revision: str
    files: tuple[Artifact, ...]


TOKENIZER = Artifact(
    "tokenizer.json", 711396, "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"
)
TOKENIZER_CONFIG = Artifact(
    "tokenizer_config.json",
    1242,
    "0b29c7bfc889e53b36d9dd3e686dd4300f6525110eaa98c76a5dafceb2029f53",
)
EMBEDDING = Model(
    "BAAI/bge-small-en-v1.5",
    "Qdrant/bge-small-en-v1.5-onnx-Q",
    "aa8f8b060edb00e03bfdd08813a2949946c8ba55",
    (
        Artifact(
            "model_optimized.onnx",
            66465124,
            "51f1bd0addd6e859e42c2c8021a5e5461385bb676a649f4b269aa445449f2431",
        ),
        Artifact(
            "config.json",
            706,
            "13582bcf2effc85b7bf3d3f5532e686bc1c9ce86bb009d10f0ec33cbe92299dd",
        ),
        Artifact(
            "special_tokens_map.json",
            695,
            "5d5b662e421ea9fac075174bb0688ee0d9431699900b90662acd44b2a350503a",
        ),
        TOKENIZER,
        TOKENIZER_CONFIG,
    ),
)


RERANKER = Model(
    "Xenova/ms-marco-MiniLM-L-6-v2",
    "Xenova/ms-marco-MiniLM-L-6-v2",
    "a09144355adeed5f58c8ed011d209bf8ee5a1fec",
    (
        Artifact(
            "onnx/model.onnx",
            90992115,
            "c623d0bcb99f4622beb413eaef00cfbe5db20df9f1dd982da4b4f26022881870",
        ),
        Artifact(
            "config.json",
            824,
            "d827779a72d27ae68cf878a6fc2e954542663fe21ca515d9f4783fc96be2d37e",
        ),
        Artifact(
            "special_tokens_map.json",
            125,
            "b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3",
        ),
        TOKENIZER,
        TOKENIZER_CONFIG,
    ),
)

MINILM = Model(
    "cross-encoder/ms-marco-MiniLM-L6-v2",
    "cross-encoder/ms-marco-MiniLM-L6-v2",
    "233902d25c440f23af6f7d6e94d2946bac0bee0a",
    (
        Artifact(
            "onnx/model.onnx",
            91011230,
            "5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a",
        ),
        Artifact(
            "config.json",
            794,
            "380e02c93f431831be65d99a4e7e5f67c133985bf2e77d9d4eba46847190bacc",
        ),
        Artifact(
            "special_tokens_map.json",
            132,
            "3c3507f36dff57bce437223db3b3081d1e2b52ec3e56ee55438193ecb2c94dd6",
        ),
        TOKENIZER,
        Artifact(
            "tokenizer_config.json",
            1330,
            "a5c2e5a7b1a29a0702cd28c08a399b5ecc110c263009d17f7e3b415f25905fd8",
        ),
    ),
)

GENERATOR = Model(
    "smollm2-1.7b-q4",
    "HuggingFaceTB/SmolLM2-1.7B-Instruct",
    "31b70e2e869a7173562077fd711b654946d38674",
    (
        Artifact(
            "onnx/model_q4.onnx",
            1411969607,
            "467b7b8f62d99f184d3628d24b8d65c151e331695f6e9ea997616c4e279e9a51",
        ),
        Artifact(
            "tokenizer.json",
            2104556,
            "9ca9acddb6525a194ec8ac7a87f24fbba7232a9a15ffa1af0c1224fcd888e47c",
        ),
    ),
)

MODELS = {
    "embedding": EMBEDDING,
    "reranker": RERANKER,
    "minilm-v1": MINILM,
    "generator": GENERATOR,
}

_LOCAL_RERANKER = (
    "provision-model reranker is disabled. Supply the exact pinned artifacts you are "
    "entitled to use under the configured model root's reranker directory"
)


def model_plan(kind: str) -> dict[str, int | str | bool]:
    manifest = MODELS[kind]
    size = sum(artifact.size for artifact in manifest.files)
    return {
        "profile": kind,
        "repository": manifest.repository,
        "artifact_revision": manifest.revision,
        "files": len(manifest.files),
        "download_bytes_upper_bound": size if kind != "reranker" else 0,
        "artifact_disk_bytes": size,
        "download_enabled": kind != "reranker",
        "runtime": "Python 3.12, CPU (macOS arm64 or Linux x86-64); GPU not required",
        "memory_guidance": (
            "8 GiB system RAM tested for generation (about 2.4 GB peak RSS in the release probe)"
            if kind == "generator"
            else "Allow hundreds of MiB of process RAM; runtime use depends on batch size"
        ),
    }


def verify_file(path: Path, artifact: Artifact) -> None:
    try:
        if path.resolve() != path or not path.is_file() or path.stat().st_size != artifact.size:
            raise RefboundError(f"missing, unsafe, or wrong-size artifact {artifact.path!r}")
        with path.open("rb") as source:
            digest = hashlib.sha256()
            remaining = artifact.size
            while remaining:
                block = source.read(min(remaining, 1024 * 1024))
                if not block:
                    break
                digest.update(block)
                remaining -= len(block)
            if remaining or source.read(1) or digest.hexdigest() != artifact.sha256:
                raise RefboundError(f"SHA-256 mismatch for {artifact.path!r}")
    except OSError as error:
        raise RefboundError(f"cannot read model artifact {artifact.path!r}: {error}") from error


def verify_model(model: Model, directory: Path) -> None:
    try:
        if directory.resolve() != directory:
            raise RefboundError("model directory must not be a symlink")
        # Limit checks to the known parent directories, including nested ONNX weights.
        allowed: dict[Path, set[str]] = {}
        for artifact in model.files:
            path = Path(artifact.path)
            for part in (path, *path.parents):
                if part != Path("."):
                    allowed.setdefault(directory / part.parent, set()).add(part.name)
        for parent, names in allowed.items():
            if parent.resolve() != parent:
                raise RefboundError("model asset directory must not be a symlink")
            if parent.is_dir() and any(item.name not in names for item in parent.iterdir()):
                raise RefboundError("unexpected file in the pinned model directory")
        for artifact in model.files:
            verify_file(directory / artifact.path, artifact)
    except (RefboundError, OSError) as error:
        hint = (
            _LOCAL_RERANKER
            if model.repository == RERANKER.repository
            else f"Run provision-model {directory.name} in a clean model directory"
        )
        raise RefboundError(f"{error}. {hint}") from error


def provision(model: Model, directory: Path) -> None:
    if model.repository == RERANKER.repository:
        raise RefboundError(_LOCAL_RERANKER)
    directory = directory.absolute()
    if directory.resolve() != directory:
        raise RefboundError("model directory must not be a symlink")
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix="refbound-model-") as staging:
        for artifact in model.files:
            destination = directory / artifact.path
            if destination.exists() or destination.is_symlink():
                verify_file(destination, artifact)
                continue
            if disk_usage(directory).free < artifact.size:
                raise RefboundError(
                    f"not enough free disk space for {artifact.path!r} ({artifact.size} bytes); "
                    "free space or choose another --model-root"
                )
            url = (
                f"https://huggingface.co/{model.repository}/resolve/{model.revision}/"
                f"{artifact.path}?download=true"
            )
            temporary = Path(staging) / "artifact"
            # Allow slower connections to provision the 1.4 GB decoder explicitly.
            seconds = 1800 if model == GENERATOR else 180
            deadline = monotonic() + seconds
            try:
                with urlopen(url, timeout=20) as response, temporary.open("wb") as output:
                    if not response.geturl().startswith("https://"):
                        raise RefboundError("model download requires HTTPS")
                    remaining = artifact.size + 1
                    while remaining and (data := response.read1(min(remaining, 1024 * 1024))):
                        if monotonic() >= deadline:
                            raise RefboundError(
                                f"model artifact transfer exceeded {seconds} seconds"
                            )
                        output.write(data)
                        remaining -= len(data)
                verify_file(temporary, artifact)
                destination.parent.mkdir(parents=True, exist_ok=True)
                if destination.parent.resolve() != destination.parent:
                    raise RefboundError("model artifact parent must not be a symlink")
                temporary.replace(destination)
            except OSError as error:
                raise RefboundError(
                    f"could not download pinned artifact {artifact.path!r}: {error}"
                ) from error
    verify_model(model, directory)
