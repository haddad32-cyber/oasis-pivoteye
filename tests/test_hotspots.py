from pivoteye.geo import sectors_in_ring
from pivoteye.hub.hotspots import find_hotspots


def field(rings, value=0.2):
    return {(r, s): value for r in rings for s in range(sectors_in_ring(r))}


def test_single_bad_patch_found():
    cur = field(range(10, 20))
    block = [(r, s) for r in (14, 15, 16) for s in (30, 31, 32)]
    for c in block:
        cur[c] = 0.8
    hs = find_hotspots(cur, None, higher_is_worse=True)
    assert len(hs) == 1
    assert hs[0].kind == "patch"
    assert hs[0].trend == "new"
    assert set(hs[0].cells) == set(block)
    assert abs(hs[0].severity - 0.6) < 1e-9


def test_uniform_field_no_hotspots():
    assert find_hotspots(field(range(10, 20)), None, higher_is_worse=True) == []


def test_dry_ring_is_sprinkler_fault():
    cur = field(range(20, 30))
    for s in range(sectors_in_ring(25)):
        cur[(25, s)] = 0.8
    hs = find_hotspots(cur, None, higher_is_worse=True, metric="cwsi")
    assert len(hs) == 1
    assert hs[0].kind == "ring"
    assert hs[0].metric == "cwsi"
    assert len(hs[0].cells) == sectors_in_ring(25)


def test_lower_is_worse_direction():
    cur = field(range(10, 20), 0.7)
    cur[(12, 5)] = 0.2
    hs = find_hotspots(cur, None, higher_is_worse=False)
    assert [h.cells for h in hs] == [[(12, 5)]]
    cur[(12, 5)] = 0.95  # better than the field: not a hot spot
    assert find_hotspots(cur, None, higher_is_worse=False) == []


def test_worse_than_last_pass_flagged():
    # noisy field (MAD 0.1) so the median rule needs a deviation > 0.2
    cur = {c: (0.1, 0.2, 0.3)[c[1] % 3] for c in field(range(10, 14))}
    prev = dict(cur)
    cur[(11, 4)] = 0.35  # deviates 0.15 from the median: not flagged on its own
    prev[(11, 4)] = 0.1  # but jumped 0.25 since last pass
    assert find_hotspots(cur, None, higher_is_worse=True) == []
    hs = find_hotspots(cur, prev, higher_is_worse=True)
    assert len(hs) == 1 and hs[0].cells == [(11, 4)]


def test_patch_across_sector_wrap_is_one_group():
    cur = field(range(10, 20))
    n = sectors_in_ring(15)
    bad = [(15, n - 1), (15, 0), (15, 1)]
    for c in bad:
        cur[c] = 0.8
    hs = find_hotspots(cur, None, higher_is_worse=True)
    assert len(hs) == 1 and set(hs[0].cells) == set(bad) and hs[0].kind == "patch"


def test_two_adjacent_rings_form_a_ring_fault():
    cur = field(range(20, 30))
    for r in (24, 25):
        for s in range(sectors_in_ring(r)):
            cur[(r, s)] = 0.8
    hs = find_hotspots(cur, None, higher_is_worse=True)
    assert len(hs) == 1 and hs[0].kind == "ring"


def test_cross_ring_touch_groups_diagonal_cells():
    cur = field(range(10, 20))
    cur[(15, 20)] = 0.8
    cur[(16, 21)] = 0.8  # angular spans overlap
    cur[(18, 40)] = 0.8  # far away: its own group
    hs = find_hotspots(cur, None, higher_is_worse=True)
    assert sorted(len(h.cells) for h in hs) == [1, 2]


def test_trend_growing_stable_shrinking_new():
    base = field(range(10, 20))

    def with_block(cells):
        d = dict(base)
        for c in cells:
            d[c] = 0.8
        return d

    small = [(14, s) for s in range(30, 35)]
    big = [(14, s) for s in range(30, 40)]
    assert find_hotspots(with_block(big), with_block(small), True)[0].trend == "growing"
    assert find_hotspots(with_block(small), with_block(big), True)[0].trend == "shrinking"
    assert find_hotspots(with_block(small), with_block(small), True)[0].trend == "stable"
    assert find_hotspots(with_block(small), base, True)[0].trend == "new"


def test_sorted_by_severity_desc():
    cur = field(range(10, 20))
    cur[(12, 3)] = 0.5
    cur[(17, 40)] = 0.9
    hs = find_hotspots(cur, None, higher_is_worse=True)
    assert [h.cells for h in hs] == [[(17, 40)], [(12, 3)]]


def test_empty_input():
    assert find_hotspots({}, None, higher_is_worse=True) == []
