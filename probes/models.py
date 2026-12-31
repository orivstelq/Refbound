"""Provision or measure one pinned M0 model using synthetic inputs."""

import argparse
import json
import os
import platform
import resource
import statistics
from collections.abc import Sequence
from math import isfinite
from pathlib import Path
from time import perf_counter

from refbound.model_artifacts import (
    EMBEDDING,
    MINILM,
    RERANKER,
    Model,
    provision,
    verify_file,
)

PROCESS_START = perf_counter()
SAMPLES = 20


MODELS = {
    "embedding": EMBEDDING,
    "reranker": RERANKER,
    "minilm-v1": MINILM,
}


def measure(kind: str, model: Model, directory: Path) -> dict[str, object]:
    for artifact in model.files:
        verify_file(directory / artifact.path, artifact)

    # ONNX Runtime initializes telemetry during import, before its Python opt-out API is usable.
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_OFFLINE"] = "1"

    start = perf_counter()
    from refbound.embeddings import configure_offline_runtime

    configure_offline_runtime()
    import onnxruntime

    from refbound.onnx_text import TextGraph

    provider = "CPUExecutionProvider"
    documents = ["The configure function accepts a timeout.", "The fixture paints a rectangle."]
    graph = TextGraph(directory, model, 1)

    def infer() -> Sequence[object]:
        if kind == "embedding":
            return [vector.tolist() for vector in graph.embed(documents, batch_size=2)]
        return list(graph.rerank("How do I set a timeout?", documents, batch_size=2))

    loaded = perf_counter()
    if kind == "embedding":
        embeddings = [v.tolist() for v in graph.embed(documents, batch_size=2)]
        if len(embeddings) != len(documents) or any(
            len(vector) != 384 or not all(map(isfinite, vector)) for vector in embeddings
        ):
            raise ValueError("Expected two finite 384-dimensional embeddings")
        output: dict[str, object] = {"shape": [2, 384], "finite": True}
    else:
        scores = list(graph.rerank("How do I set a timeout?", documents, batch_size=2))
        if len(scores) != len(documents) or not all(map(isfinite, scores)):
            raise ValueError("Expected two finite reranker scores")
        if scores[0] <= scores[1]:
            raise ValueError("Expected the timeout document to rank first")
        output = {"scores": scores, "finite": True}

    first = perf_counter()
    latencies = []
    for _ in range(SAMPLES):
        warm_start = perf_counter()
        infer()
        latencies.append((perf_counter() - warm_start) * 1000)

    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rss_scale = {"Darwin": 1, "Linux": 1024}.get(platform.system())
    return {
        "model": model.name,
        "revision": model.revision,
        "architecture": platform.machine(),
        "onnxruntime": onnxruntime.__version__,
        "provider": provider,
        "files_bytes": sum(file.size for file in model.files),
        "cold_to_first_ms": (first - PROCESS_START) * 1000,
        "import_and_load_ms": (loaded - start) * 1000,
        "first_inference_ms": (first - loaded) * 1000,
        "warm_samples": SAMPLES,
        "warm_median_ms": statistics.median(latencies),
        "warm_min_ms": min(latencies),
        "warm_max_ms": max(latencies),
        "peak_rss_bytes": peak_rss * rss_scale if rss_scale else None,
        **output,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=tuple(MODELS))
    parser.add_argument("model_root", type=Path)
    parser.add_argument("--provision", action="store_true", help="Download pinned artifacts only")
    args = parser.parse_args()
    model = MODELS[args.kind]
    directory = args.model_root.resolve() / args.kind
    if args.provision:
        provision(model, directory)
    else:
        print(json.dumps(measure(args.kind, model, directory), indent=2))


if __name__ == "__main__":
    main()
