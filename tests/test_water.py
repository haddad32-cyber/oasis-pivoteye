from pivoteye.hub.stages import Stage
from pivoteye.hub.water import et0_fao56, irrigation_advice, kc_potato, pivot_percent


def test_et0_fao56_example18():  # FAO-56 Example 18, Uccle 6 July
    assert abs(et0_fao56(21.5, 12.3, 84, 63, 2.078, 22.07, 100, 50.8, 187) - 3.9) < 0.15


def test_kc_potato_mapping():
    assert kc_potato(Stage.PRE_EMERGENCE) == 0.50
    assert kc_potato(Stage.EMERGENCE) == 0.50
    assert kc_potato(Stage.CANOPY_DEVELOPMENT) == 0.825
    assert kc_potato(Stage.TUBER_BULKING) == 1.15
    assert kc_potato(Stage.FLOWERING) == 1.15
    assert kc_potato(Stage.SENESCENCE) == 0.95


def test_advice_wet_soil_is_zero():
    a = irrigation_advice(5.0, 1.15, 23.0, mm_at_100pct=4.0)
    assert a.mm == 0.0 and a.pivot_percent is None
    assert "soil wet" in a.reason


def test_advice_no_soil_data_is_et_based():
    a = irrigation_advice(5.0, 1.0, None, mm_at_100pct=10.0)
    assert a.mm == 5.9  # 5.0 / 0.85
    assert a.pivot_percent == 100  # 10/5.9 -> 170, clipped
    assert "efficiency" in a.reason
    # R14: one pass at 100% already gives 10 mm > 5.9 mm need -> say so
    assert "a full pass at 100% applies 10 mm" in a.reason
    assert "consider skipping a day" in a.reason


def test_advice_below_refill_adds_20_percent():
    base = irrigation_advice(5.0, 1.0, 19.0)
    dry = irrigation_advice(5.0, 1.0, 15.0)
    assert base.mm == 5.9
    assert dry.mm == round(5.0 / 0.85 * 1.2, 1) == 7.1
    assert "+20%" in dry.reason
    assert dry.pivot_percent is None


def test_advice_pivot_percent_filled():
    a = irrigation_advice(4.25, 1.0, None, mm_at_100pct=2.5)
    assert a.mm == 5.0 and a.pivot_percent == 50


def test_pivot_percent_more_water_slower():
    assert pivot_percent(10.0, 4.0) == 40


def test_pivot_percent_clipped():
    assert pivot_percent(1.0, 4.0) == 100
    assert pivot_percent(1000.0, 4.0) == 5


def test_pivot_percent_zero_mm_is_none():
    assert pivot_percent(0.0, 4.0) is None


def test_run_hours_from_rotation_time():
    a = irrigation_advice(4.25, 1.0, None, mm_at_100pct=2.5, rotation_hours_at_100pct=20)
    assert a.pivot_percent == 50 and a.run_hours == 40.0
    full = irrigation_advice(5.0, 1.0, None, mm_at_100pct=10.0, rotation_hours_at_100pct=20)
    assert full.pivot_percent == 100 and full.run_hours == 20.0
    assert irrigation_advice(5.0, 1.0, 23.0, mm_at_100pct=4.0,
                             rotation_hours_at_100pct=20).run_hours is None
    assert irrigation_advice(5.0, 1.0, None, mm_at_100pct=4.0).run_hours is None


def test_no_skip_note_when_need_exceeds_full_pass():
    a = irrigation_advice(4.25, 1.0, None, mm_at_100pct=2.5)
    assert "skipping" not in a.reason


def test_reason_in_arabic():
    from pivoteye.hub.i18n import t
    wet = irrigation_advice(5.0, 1.15, 23.0, mm_at_100pct=4.0, lang="ar")
    assert wet.reason == t("water_reason_wet", "ar")
    a = irrigation_advice(5.0, 1.0, 15.0, mm_at_100pct=10.0, lang="ar")
    assert a.reason.startswith(t("water_reason_crop", "ar", mm="5.0"))
    assert t("water_reason_refill", "ar") in a.reason
    assert t("water_reason_skip", "ar", m="10") in a.reason
    assert all(ord(ch) < 0x600 or ord(ch) > 0x6FF for ch in
               irrigation_advice(5.0, 1.0, 15.0, mm_at_100pct=10.0).reason)   # en default
