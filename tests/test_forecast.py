import pandas as pd
import pytest
from custom_components.solar_forecast_3d.geo import Site, Horizon
from custom_components.solar_forecast_3d.forecast import Array, compute_forecast

SITE = Site(51.2, 6.69)
ARRAY = Array(1000, 30, 180)
AZ = tuple(range(0, 360, 10))

def profile(height):
    return Horizon(AZ, (height,) * len(AZ), 50, 300, 1)

def weather(hour):
    return pd.DataFrame({
        "direct_normal_irradiance": [700], "diffuse_radiation": [100],
        "shortwave_radiation": [650], "temperature_2m": [25],
    }, index=pd.DatetimeIndex([f"2026-06-21T{hour}:00:00Z"]))

def test_unshaded_and_shaded_are_physical():
    clear = compute_forecast(SITE, ARRAY, profile(0), weather("12"))
    blocked = compute_forecast(SITE, ARRAY, profile(90), weather("12"))
    assert clear.iloc[0].wh == pytest.approx(clear.iloc[0].unshaded_wh)
    assert 0 < blocked.iloc[0].wh < clear.iloc[0].wh
    assert blocked.iloc[0].shading_loss_wh > 0
    assert clear.index[0] == pd.Timestamp("2026-06-21T11:00:00Z")

def test_night_zero_even_with_inconsistent_weather():
    result = compute_forecast(SITE, ARRAY, profile(0), weather("01"))
    assert result.iloc[0].wh == 0

def test_inverter_clip():
    result = compute_forecast(SITE, Array(1000, 30, 180, 300), profile(0), weather("12"))
    assert 0 < result.iloc[0].wh <= 300

def test_missing_weather_rejected():
    w = weather("12")
    w["temperature_2m"] = float("nan")
    with pytest.raises(ValueError):
        compute_forecast(SITE, ARRAY, profile(0), w)


def test_clouds_optional_and_no_double_attenuation():
    from custom_components.solar_forecast_3d.forecast import dashboard_weather
    w = weather("12")
    base = compute_forecast(SITE, ARRAY, profile(0), w)
    for value, expected in [(None,None),(101,None),(0,0),(100,100)]:
        w["cloud_cover"] = value
        assert dashboard_weather(w)[0]["cloud"] == expected
        pd.testing.assert_frame_equal(compute_forecast(SITE, ARRAY, profile(0), w), base)
