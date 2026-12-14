"""Largest-remainder tip split.

Ported from Omar Jackson's TipOut project (web/src/lib/split.ts, MIT):
https://github.com/omarjackson950-byte/tipout . Same algorithm and the same shared
test vectors (fixtures/splits.json). Money here is integer cents; the on-chain
project used token base units. Points are weight x hours-in-hundredths, so there
are no floats anywhere in the split.
"""

from __future__ import annotations

from typing import Sequence


def split_pool(pool: int, points: Sequence[int]) -> list[int]:
    """Split `pool` (integer units) by `points`. Shares always sum to `pool`.

    The units left over after flooring go, one each, to the largest remainders.
    A tie goes to the earlier index. Zero-point people get nothing.
    """
    if len(points) == 0:
        raise ValueError("Nobody to split between.")
    if pool < 0:
        raise ValueError("A pool cannot be negative.")
    if any(p < 0 for p in points):
        raise ValueError("Points cannot be negative.")
    shares = [0] * len(points)
    if pool == 0:
        return shares
    total = sum(points)
    if total == 0:
        raise ValueError("Nobody on this shift has points.")
    remainders: list[tuple[int, int]] = []  # (remainder, index)
    allocated = 0
    for i, p in enumerate(points):
        if p == 0:
            continue
        product = pool * p
        shares[i] = product // total
        allocated += shares[i]
        remainders.append((product % total, i))
    remainders.sort(key=lambda t: (-t[0], t[1]))
    leftover = pool - allocated
    for _, i in remainders[:leftover]:
        shares[i] += 1
    if sum(shares) != pool:  # pragma: no cover - defensive
        raise AssertionError("split did not conserve the pool")
    return shares


def floor_shares(pool: int, points: Sequence[int]) -> list[int]:
    total = sum(points)
    return [(pool * p) // total if total else 0 for p in points]
