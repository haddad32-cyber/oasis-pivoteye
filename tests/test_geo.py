from pivoteye.geo import angle_delta, bearing_deg, cell_of, polar_to_latlon


def test_angle_delta_wraps():
    assert angle_delta(359, 1) == 2
    assert angle_delta(1, 359) == -2


def test_angle_delta_half_turn_is_positive():
    assert angle_delta(0, 180) == 180
    assert angle_delta(180, 0) == 180


def test_bearing_east():
    assert abs(bearing_deg(30.0, 31.0, 30.0, 31.01) - 90) < 0.5


def test_polar_roundtrip():
    lat, lon = polar_to_latlon(30.0, 31.0, 45, 300)
    assert abs(bearing_deg(30.0, 31.0, lat, lon) - 45) < 0.5


def test_cell_of_inner_and_outer():
    assert cell_of(0, 5, 10) == (0, 0)
    ring, sector = cell_of(180, 405, 10)
    assert ring == 40 and 0 <= sector < round(2 * 3.14159 * 405 / 10)
