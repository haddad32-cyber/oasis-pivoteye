"""Find hot spots (patches and sprinkler rings) in a polar field grid."""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Literal

from pivoteye.geo import sectors_in_ring

Cell = tuple[int, int]
MIN_THRESHOLD = 0.05   # a perfectly uniform field must flag nothing
RING_FRACTION = 0.6
MAD_TO_SIGMA = 1.4826  # MAD x this = standard deviation for normal noise
MIN_GROUP_CELLS = 2    # a lone flagged cell is noise, not a hot spot
MIN_RING_CELLS = 6     # a "ring" (sprinkler fault) needs at least this many cells


@dataclass
class Hotspot:
    cells: list[Cell]
    metric: str
    severity: float
    kind: Literal["patch", "ring"]
    trend: Literal["new", "growing", "stable", "shrinking"]


def _worse(value: float, ref: float, higher_is_worse: bool) -> float:
    return value - ref if higher_is_worse else ref - value


def _flag_by_field(values: dict[Cell, float], higher_is_worse: bool, z: float) -> set[Cell]:
    if not values:
        return set()
    med = statistics.median(values.values())
    mad = statistics.median(abs(v - med) for v in values.values())
    limit = max(z * MAD_TO_SIGMA * mad, MIN_THRESHOLD)
    return {c for c, v in values.items() if _worse(v, med, higher_is_worse) > limit}


def _neighbours(cell: Cell, flagged_by_ring: dict[int, set[int]]):
    """Flagged cells touching `cell`: ring within 1, angular spans overlap or touch."""
    ring, s = cell
    n1 = sectors_in_ring(ring)
    for r2 in (ring - 1, ring, ring + 1):
        pool = flagged_by_ring.get(r2)
        if not pool:
            continue
        n2 = sectors_in_ring(r2)
        # span of s is [s/n1, (s+1)/n1); sector t touches it iff
        # t/n2 <= (s+1)/n1 and (t+1)/n2 >= s/n1  (integer arithmetic, wraps mod n2)
        lo = -((-s * n2) // n1) - 1
        hi = ((s + 1) * n2) // n1
        for t in {x % n2 for x in range(lo, hi + 1)}:
            if t in pool and (r2, t) != cell:
                yield (r2, t)


def _group(flagged: set[Cell]) -> list[list[Cell]]:
    by_ring: dict[int, set[int]] = {}
    for r, s in flagged:
        by_ring.setdefault(r, set()).add(s)
    left = set(flagged)
    groups = []
    while left:
        start = left.pop()
        comp, stack = [start], [start]
        while stack:
            for nb in _neighbours(stack.pop(), by_ring):
                if nb in left:
                    left.discard(nb)
                    comp.append(nb)
                    stack.append(nb)
        groups.append(sorted(comp))
    return groups


def _is_ring(group: list[Cell]) -> bool:
    """>= MIN_RING_CELLS cells and >= 60% of the sectors of one ring."""
    if len(group) < MIN_RING_CELLS:
        return False
    count: dict[int, int] = {}
    for r, _ in group:
        count[r] = count.get(r, 0) + 1
    return any(c >= RING_FRACTION * sectors_in_ring(r) for r, c in count.items())


def find_hotspots(
    current: dict[Cell, float],
    previous: dict[Cell, float] | None,
    higher_is_worse: bool,
    z: float = 3.0,
    jump: float = 0.15,
    metric: str = "",
    max_spots: int = 10,
) -> list[Hotspot]:
    """Hot spots in a field grid, worst first, at most `max_spots`.

    A cell is flagged when it is worse than the field median by more than
    max(z * 1.4826 * MAD, 0.05) (z robust sigmas), or worse than the same cell in
    `previous` by more than `jump`. Touching flagged cells form one hot spot;
    groups of fewer than MIN_GROUP_CELLS cells are dropped. A group of at least
    MIN_RING_CELLS that fills most of a ring is a "ring" (sprinkler fault), else
    a "patch".
    """
    if not current:
        return []
    med = statistics.median(current.values())
    flagged = _flag_by_field(current, higher_is_worse, z)
    if previous:
        flagged |= {c for c, v in current.items()
                    if c in previous and _worse(v, previous[c], higher_is_worse) > jump}

    prev_groups: list[list[Cell]] = []
    prev_index: dict[Cell, int] = {}
    if previous:
        prev_groups = _group(_flag_by_field(previous, higher_is_worse, z))
        prev_index = {c: i for i, g in enumerate(prev_groups) for c in g}

    spots = []
    for g in _group(flagged):
        if len(g) < MIN_GROUP_CELLS:
            continue
        hit = {prev_index[c] for c in g if c in prev_index}
        if not hit:
            trend = "new"
        else:
            ratio = len(g) / sum(len(prev_groups[i]) for i in hit)
            trend = "growing" if ratio > 1.2 else "shrinking" if ratio < 0.8 else "stable"
        sev = sum(abs(current[c] - med) for c in g) / len(g)
        spots.append(Hotspot(g, metric, sev, "ring" if _is_ring(g) else "patch", trend))
    spots.sort(key=lambda h: h.severity, reverse=True)
    return spots[:max_spots]
