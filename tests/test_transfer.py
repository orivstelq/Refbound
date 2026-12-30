from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def probes_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "probes"))


def test_excluding_one_library_excludes_every_correlated_row() -> None:
    from transfer import Outputs, Review, leave_library_out

    target = tuple(Review(Outputs(str(i), "one", "full", "full"), True, False) for i in range(8))
    others = tuple(
        Review(Outputs(str(i + 8), "two", "full", "full"), False, True) for i in range(6)
    )
    result = leave_library_out(target + others, selective=True)
    reversed_target = tuple(replace(r, plan_correct=True, baseline_correct=False) for r in target)
    assert leave_library_out(reversed_target + others, selective=True)[:8] == result[:8]
    assert all(x.chosen == "plan" and x.estimate == Fraction(7, 8) for x in result[:8])
    assert all(x.chosen == "baseline" and x.estimate == Fraction(9, 10) for x in result[8:])
    with pytest.raises(ValueError):
        leave_library_out(target, selective=True)
    with pytest.raises(ValueError):
        leave_library_out(target + others + target, selective=False)


def test_no_empirical_reliability_for_unseen_bucket_or_zero_expected_gain() -> None:
    from transfer import Outputs, Review, fit, route

    row = Outputs("one", "sample", "full", "empty")
    estimates = fit(Review(replace(row, key=str(i)), True, False) for i in range(3))
    selected = route(row, estimates, selective=True)
    assert selected.state == "empty" and selected.estimate == Fraction(4, 5)
    assert route(row, estimates, selective=False).chosen == "baseline"
    for other in [replace(row, baseline="partial"), replace(row, plan="full")]:
        assert route(other, estimates, selective=True).estimate == Fraction(1, 2)
        assert route(other, estimates, selective=False).chosen == "baseline"


def test_do_not_hide_errors_or_override_conflicts() -> None:
    from transfer import Outputs, route

    for selective in (False, True):
        assert route(Outputs("a", "lib", "full", "error"), {}, selective=selective).state == "error"
        assert (
            route(Outputs("b", "lib", "conflict", "full"), {}, selective=selective).state
            == "conflict"
        )
        assert (
            route(Outputs("c", "lib", "empty", "empty"), {}, selective=selective).state == "empty"
        )
