"""Exact design probabilities for paired task outcomes under stated iid assumptions."""

import math
from functools import cache


def mass(n: int, k: int, p: float) -> float:
    return float(math.comb(n, k) * p**k * (1 - p) ** (n - k))


@cache
def lower(n: int, x: int) -> float:
    """One endpoint of a 97.5% two-sided marginal Clopper-Pearson interval."""
    if x == 0:
        return 0.0
    a, b = 0.0, 1.0
    for _ in range(48):
        mid = (a + b) / 2
        if math.fsum(mass(n, i, mid) for i in range(x)) > 0.9875:
            a = mid
        else:
            b = mid
    return a


def bounds(n: int, wins: int, losses: int) -> tuple[float, float]:
    return (lower(n, wins) + lower(n, n - losses) - 1, 1 - lower(n, n - wins) - lower(n, losses))


def exact(wins: int, losses: int) -> float:
    n = wins + losses
    return min(1.0, 2 * math.fsum(mass(n, i, 0.5) for i in range(min(wins, losses) + 1)))


@cache
def minimum(n: int, losses: int) -> int:
    for w in range(losses + math.ceil(n / 10), n - losses + 1):
        if exact(w, losses) <= 0.05 and lower(n, w) + lower(n, n - losses) > 1:
            return w
    return n + 1


def probability(n: int, gain: float, loss: float) -> float:
    """Condition on the number of regressions. No normal approximation or simulation."""
    return math.fsum(
        mass(n, count, loss)
        * math.fsum(
            mass(n - count, w, gain / (1 - loss)) for w in range(minimum(n, count), n - count + 1)
        )
        for count in range(5)
    )


if __name__ == "__main__":
    for size in (48, 64, 80, 96, 112, 128, 144, 160, 192, 224):
        print(
            size,
            [minimum(size, count) for count in range(5)],
            *[
                round(probability(size, g, count), 4)
                for g, count in ((0.18, 0.015), (0.15, 0.03), (0.2, 0.01))
            ],
        )
