import warnings

import numpy as np

from pivoteye.node.indices import cwsi, ndvi, plant_mask, vpd_kpa


def test_vpd_30c_40pct():
    assert abs(vpd_kpa(30, 40) - 2.546) < 0.01


def test_ndvi_values():
    assert np.allclose(ndvi(np.array([200., 0.]), np.array([50., 0.])), [0.6, 0.0])


def test_ndvi_zero_denominator_no_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        out = ndvi(np.array([0, 10]), np.array([0, 10]))
    assert out.dtype.kind == "f"
    assert np.allclose(out, [0.0, 0.0])


def test_ndvi_uint8_no_overflow():
    out = ndvi(np.array([200], dtype=np.uint8), np.array([100], dtype=np.uint8))
    assert out.dtype.kind == "f"
    assert np.allclose(out, [100 / 300])


def test_ndvi_uint16_no_overflow():
    out = ndvi(np.array([60000], dtype=np.uint16), np.array([10000], dtype=np.uint16))
    assert np.allclose(out, [50000 / 70000])


def test_ndvi_red_greater_than_nir_unsigned():
    out = ndvi(np.array([10], dtype=np.uint8), np.array([50], dtype=np.uint8))
    assert np.allclose(out, [-40 / 60])


def test_plant_mask_threshold():
    m = plant_mask(np.array([0.1, 0.3, 0.5]))
    assert m.dtype == bool
    assert m.tolist() == [False, True, True]
    assert plant_mask(np.array([0.1, 0.3, 0.5]), threshold=0.4).tolist() == [False, False, True]


def test_cwsi_unstressed_is_low():
    assert cwsi(canopy_c=27.0, air_c=30.0, rh_pct=40) < 0.2


def test_cwsi_stressed_is_high():
    assert cwsi(canopy_c=34.5, air_c=30.0, rh_pct=40) > 0.8


def test_cwsi_clipped_0_to_1():
    assert cwsi(canopy_c=23.0, air_c=30.0, rh_pct=40) == 0.0
    assert cwsi(canopy_c=40.0, air_c=30.0, rh_pct=40) == 1.0


def test_wet_canopy_is_invalid():
    assert cwsi(canopy_c=20.0, air_c=30.0, rh_pct=40) is None


def test_wet_boundary_is_valid_and_just_beyond_invalid():
    assert cwsi(canopy_c=22.0, air_c=30.0, rh_pct=40) is not None
    assert cwsi(canopy_c=21.9, air_c=30.0, rh_pct=40) is None


def test_dew_is_invalid():
    assert cwsi(canopy_c=30.0, air_c=30.0, rh_pct=91) is None
    assert cwsi(canopy_c=30.0, air_c=30.0, rh_pct=90) is not None


def test_nonfinite_inputs_are_invalid():
    nan, inf = float("nan"), float("inf")
    assert cwsi(canopy_c=nan, air_c=30.0, rh_pct=40) is None
    assert cwsi(canopy_c=30.0, air_c=nan, rh_pct=40) is None
    assert cwsi(canopy_c=30.0, air_c=30.0, rh_pct=nan) is None
    for bad in (inf, -inf):
        assert cwsi(canopy_c=bad, air_c=30.0, rh_pct=40) is None
        assert cwsi(canopy_c=30.0, air_c=bad, rh_pct=40) is None
        assert cwsi(canopy_c=30.0, air_c=30.0, rh_pct=bad) is None


def test_negative_rh_is_invalid():
    assert cwsi(canopy_c=30.0, air_c=30.0, rh_pct=-1) is None


def test_degenerate_upper_limit_is_invalid():
    assert cwsi(30, 30, 40, upper=-10) is None
