from datetime import datetime, UTC

from pivoteye.node.trigger import is_daylight, should_capture


def test_no_capture_when_stationary():
    assert not should_capture(100.0, 100.0, 400)


def test_capture_after_8m_outer():
    assert should_capture(100.0, 101.2, 400)      # ~8.4 m


def test_inner_unit_needs_more_angle():
    assert not should_capture(100.0, 101.2, 50)   # ~1 m


def test_capture_when_reversing():
    assert should_capture(101.2, 100.0, 400)


def test_daylight_cairo_noon_and_midnight():
    assert is_daylight(datetime(2026, 6, 1, 10, 0, tzinfo=UTC), 30.0, 31.0)
    assert not is_daylight(datetime(2026, 6, 1, 22, 0, tzinfo=UTC), 30.0, 31.0)
