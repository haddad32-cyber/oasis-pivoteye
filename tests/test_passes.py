from datetime import datetime, timedelta, UTC

from pivoteye.hub.passes import PassState, assign_pass

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)


def _walk(angles, step=timedelta(minutes=30)):
    state = None
    out = []
    for i, a in enumerate(angles):
        state = assign_pass(state, a, T0 + step * i)
        out.append(state)
    return out


def test_first_photo_starts_pass_one():
    s = assign_pass(None, 10.0, T0)
    assert s == PassState(1, 10.0, 0.0, 10.0, T0)


def test_new_pass_after_full_turn():
    states = _walk(list(range(0, 361, 45)) + [10.0])
    assert states[7].pass_id == 1
    assert states[8].pass_id == 2      # 360 deg reached
    assert states[8].travelled_deg == 0.0
    assert states[-1].pass_id == 2


def test_new_pass_after_full_turn_counter_clockwise():
    states = _walk([0, 315, 270, 225, 180, 135, 90, 45, 0])
    assert states[-2].pass_id == 1
    assert states[-1].pass_id == 2


def test_new_pass_after_long_gap():
    s1 = assign_pass(None, 10.0, T0)
    s2 = assign_pass(s1, 12.0, T0 + timedelta(hours=36, minutes=1))
    assert s2.pass_id == 2
    assert s2.start_angle == 12.0
    s3 = assign_pass(s1, 12.0, T0 + timedelta(hours=35))
    assert s3.pass_id == 1


def test_night_break_does_not_split_rotation():
    # R13: the pivot stops being photographed overnight (14 h): same pass
    states = _walk([0, 90, 180])
    night = assign_pass(states[-1], 200.0, states[-1].last_ts + timedelta(hours=14))
    assert night.pass_id == 1 and night.travelled_deg == 200.0


def test_reverse_direction_same_pass():
    states = _walk([0, 90, 180, 270, 180, 90, 0, 90, 180, 270, 350])
    assert {s.pass_id for s in states} == {1}
    assert states[6].travelled_deg == 0.0
    assert states[-1].travelled_deg == 350.0


def test_null_angle_keeps_pass():
    s1 = assign_pass(None, 10.0, T0)
    s2 = assign_pass(s1, None, T0 + timedelta(minutes=10))
    assert s2.pass_id == 1 and s2.last_angle == 10.0
    assert s2.last_ts == T0 + timedelta(minutes=10)
