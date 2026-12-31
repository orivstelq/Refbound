"""Compare a locally frozen text and pair population with pre-migration arrays."""

import argparse
import json
from pathlib import Path

import numpy as np

from refbound.embeddings import ModelSettings, embedding_runtime
from refbound.reranker import RerankSettings, reranking_runtime


def compare(root: Path, fixtures: Path, reference: Path) -> None:
    data = json.loads(fixtures.read_text())
    texts, pairs = data["texts"], data["pairs"]
    if len(texts) < 200 or len(pairs) < 100:
        raise ValueError("incomplete reference population")
    with (
        np.load(reference, allow_pickle=False) as expected,
        embedding_runtime(ModelSettings(root=root)) as encoder,
        reranking_runtime(
            root, RerankSettings(profile="minilm-v1", time_budget_seconds=60)
        ) as ranker,
    ):
        for size in (1, 8):
            for query in (False, True):
                key = f"e{size}-{query}"
                vectors = [
                    item
                    for i in range(0, len(texts), size)
                    for item in encoder.embed(
                        [t.encode() for t in texts[i : i + size]], query=query
                    )
                ]
                actual = np.stack([np.frombuffer(v.vector, dtype=np.float32) for v in vectors])
                np.testing.assert_array_equal([v.truncated for v in vectors], expected[key + "t"])
                assert (
                    actual.shape == expected[key].shape
                    and actual.tobytes() == expected[key].tobytes()
                )
                print(key, len(vectors), "byte-identical")
        for width in (1, 4):
            key = f"r{width}"
            scores = []
            for i in range(0, len(pairs), width):
                group = pairs[i : i + width]
                assert all(q == group[0][0] for q, _ in group)
                scores.extend(ranker.score(group[0][0], [p for _, p in group]))
            logits = np.asarray([s.score for s in scores])
            np.testing.assert_array_equal(
                [(s.query_truncated, s.passage_truncated) for s in scores], expected[key + "t"]
            )
            np.testing.assert_allclose(logits, expected[key], atol=1e-6, rtol=0)
            np.testing.assert_array_equal(
                np.argsort(-logits, kind="stable"), np.argsort(-expected[key], kind="stable")
            )
            print(key, len(logits), "rank and truncation preserved")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "fixtures", "reference"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    compare(args.root, args.fixtures, args.reference)
