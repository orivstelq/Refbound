import runpy
from pathlib import Path

import pytest


def test_pair_tails_and_intervals() -> None:
    probe = runpy.run_path(str(Path(__file__).parents[1] / "probes/paired_power.py"))
    exact = probe["exact"]
    probability = probe["probability"]
    assert exact(0, 0) == 1
    assert exact(6, 0) == exact(0, 6) == 0.03125
    lo, hi = probe["bounds"](48, 0, 0)
    assert lo < 0 < hi and -lo == pytest.approx(hi)
    assert probability(128, 0, 0) == 0
    assert probability(128, 0.18, 0.015) == pytest.approx(0.9047, abs=0.00005)
