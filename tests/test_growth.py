from pivoteye.hub.growth import Stage, growth_stage


def test_pre_emergence():
    assert growth_stage(10, 1.0, 0.0, False) == Stage.PRE_EMERGENCE


def test_emergence():
    assert growth_stage(25, 10.0, 5.0, False) == Stage.EMERGENCE


def test_canopy_development():
    assert growth_stage(40, 50.0, 10.0, False) == Stage.CANOPY_DEVELOPMENT


def test_flowering_beats_rising_canopy():
    assert growth_stage(50, 60.0, 5.0, True) == Stage.FLOWERING


def test_tuber_bulking():
    assert growth_stage(60, 85.0, 0.0, False) == Stage.TUBER_BULKING


def test_senescence():
    assert growth_stage(90, 60.0, -8.0, True) == Stage.SENESCENCE


def test_falling_before_day_70_is_not_senescence():
    assert growth_stage(60, 85.0, -8.0, False) == Stage.TUBER_BULKING
