"""Tests for the blend port, mirroring Himla Weather's own tests
(app/test/blend_test.dart and app/test/observed_test.dart, v2.0.6).

The golden values in fixtures/expected.json come from upstream's
scripts/app_reference.py on a real Open-Meteo response.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).parent / "fixtures"

# Import blend.py directly so the tests don't need Home Assistant.
_spec = importlib.util.spec_from_file_location(
    "wmm_blend", ROOT / "custom_components/weather_model_mix/blend.py"
)
blend = importlib.util.module_from_spec(_spec)
sys.modules["wmm_blend"] = blend
_spec.loader.exec_module(blend)

STOCKHOLM = ZoneInfo("Europe/Stockholm")


def load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def forecast():
    return blend.ModelForecast.from_json(load("eskilstuna.json"))


@pytest.fixture(scope="module")
def hours(forecast):
    return blend.blend_hours(forecast, STOCKHOLM)


@pytest.fixture(scope="module")
def days(forecast, hours):
    return blend.blend_days(forecast, hours, STOCKHOLM)


def test_hours_match_reference(forecast, hours):
    expected = load("expected.json")
    for e in expected["hours"]:
        t = forecast.times[e["index"]].astimezone(STOCKHOLM)
        h = next(h for h in hours if h.time == t)
        assert h.models == e["models"]
        for name, value in [
            ("temperature", h.temperature),
            ("tempLow", h.temp_low),
            ("tempHigh", h.temp_high),
            ("precipitation", h.precipitation),
            ("rainChance", h.rain_chance),
            ("wind", h.wind),
        ]:
            assert value == pytest.approx(e[name], abs=1e-9), f"{name} {e['index']}"


def test_days_match_reference(days):
    want = load("expected.json")["days"]
    assert len(days) == len(want)
    for d, e in zip(days, want, strict=True):
        assert d.date.isoformat() == e["date"]
        assert d.models == e["models"]
        for name, value in [
            ("high", d.high),
            ("highLow", d.high_low),
            ("highHigh", d.high_high),
            ("low", d.low),
            ("precipitation", d.precipitation),
            ("rainChance", d.rain_chance),
        ]:
            assert value == pytest.approx(e[name], abs=1e-9), f"{name} {e['date']}"


def _two_models(start: datetime, values: dict[str, list]) -> dict:
    hourly = {
        "time": [int((start + timedelta(hours=i)).timestamp()) for i in range(4)]
    }
    for m in ("ecmwf_ifs025", "icon_eu"):
        for v in (*blend.VARIABLES, *blend.OPTIONAL_VARIABLES):
            hourly[f"{v}_{m}"] = values.get(v, [0, 0, 0, 0])
    return {"hourly": hourly}


def test_rain_in_the_hour_it_falls_fog_at_start():
    start = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
    f = blend.ModelForecast.from_json(
        _two_models(
            start,
            {
                "temperature_2m": [5, 6, 7, 8],
                "precipitation": [0, 0, 1.2, 0],
                "wind_gusts_10m": [3, 4, 15, 5],
                "weather_code": [45, 0, 95, 0],
            },
        )
    )
    hs = blend.blend_hours(f, STOCKHOLM)
    assert [h.precipitation for h in hs] == [0, 1.2, 0, 0]
    assert [h.gusts for h in hs] == [4, 15, 5, 5]
    assert [h.thunder_share for h in hs] == [0, 1, 0, 0]
    assert [h.fog_share for h in hs] == [1, 0, 0, 0]
    assert [h.temperature for h in hs] == [5, 6, 7, 8]


def test_rain_chance_is_calibrated():
    assert blend.hour_chance(0) < 0.01
    assert blend.hour_chance(0.5) == pytest.approx(0.21, abs=0.01)
    assert blend.hour_chance(1) == pytest.approx(0.77, abs=0.01)
    assert blend.day_chance(0.5) == pytest.approx(0.32, abs=0.01)
    assert blend.day_chance(1) == pytest.approx(0.86, abs=0.01)
    for n in (8, 12, 13):
        half = -(-n // 2)
        assert blend.hour_chance(half / n) >= blend.LIKELY_RAIN
        assert blend.hour_chance((half - 1) / n) < blend.LIKELY_RAIN
    for i in range(1, 101):
        assert blend.hour_chance(i / 100) >= blend.hour_chance((i - 1) / 100)
        assert blend.day_chance(i / 100) >= blend.day_chance((i - 1) / 100)


def test_today_only_waking_time_left_counts(days):
    d = next(d for d in days if d.precipitation > 0)

    def at(hour: int) -> datetime:
        return d.start + timedelta(hours=hour)

    assert d.rest(at(3)).precipitation == d.precipitation
    assert d.rest(at(6)).wet_chance == d.rain_chance
    assert d.rest(at(20)).precipitation == 0
    assert d.rest(at(20)).rain_chance == 0
    for h in range(7, 20):
        assert d.rest(at(h)).wet_chance <= d.rain_chance
        assert d.rest(at(h)).rain_chance <= d.rest(at(h - 1)).rain_chance


def test_today_never_lower_than_an_hour_left(days):
    for d in days:
        for hour in range(0, 21):
            now = d.start + timedelta(hours=hour)
            today = d.rest(now)
            assert today.rain_chance >= today.wet_chance
            for h in d.hours:
                if h.time >= now and blend.WAKE_FROM <= h.time.hour < blend.WAKE_TO:
                    assert today.rain_chance >= h.rain_chance


def test_ten_days_from_fetch_day(hours, days):
    first = hours[0].time
    fetch_day = (first + timedelta(days=1)).date()
    assert len([d for d in days if d.date >= fetch_day]) >= 10


def test_fewer_models_later_but_at_least_two(hours):
    assert hours[0].models >= 10
    assert hours[-1].models < hours[0].models
    assert all(h.models >= 2 for h in hours)


def test_mean_direction():
    assert blend.mean_direction([350, 10]) in (
        pytest.approx(0, abs=1e-9),
        pytest.approx(360, abs=1e-9),
    )
    assert blend.mean_direction([80, 100]) == pytest.approx(90, abs=1e-9)
    assert blend.mean_direction([]) is None


def test_percentile_and_median():
    assert blend.median([3, 1, 2]) == 2
    assert blend.median([1, 2, 3, 4]) == 2.5
    assert blend.percentile([0, 10], 0.1) == pytest.approx(1, abs=1e-9)


def test_rain_percent_rounds_to_tens():
    assert blend.rain_percent(0.44) == 40
    assert blend.rain_percent(0.86) == 90
    assert blend.rain_percent(0.35) == 40
    assert blend.rain_percent(0.02) == 0


def test_coarse_rounds_like_dart():
    assert blend.coarse(58.4108) == 58.41
    assert blend.coarse(15.625) == 15.63


# --- observed.dart ----------------------------------------------------------

OBS_TIME = datetime(2026, 10, 26, 16, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def smhi():
    return blend.parse_smhi_latest(load("smhi_temp.json"))


def test_smhi_stations_with_values(smhi):
    assert len(smhi) == 5
    hoksta = next(s for s in smhi if s.id == "19025")
    assert hoksta.value == 10.5
    assert hoksta.time == OBS_TIME


def test_nearest_fresh_stations(smhi):
    near = blend.nearby_stations(smhi, 59.37, 16.51, OBS_TIME + timedelta(minutes=40))
    assert near[0][0].id == "96190"
    assert near[0][1] == pytest.approx(3.6, abs=0.3)
    assert len(near) <= 4
    assert all(km <= 50 for _, km in near)
    assert blend.nearby_stations(smhi, 59.37, 16.51, OBS_TIME + timedelta(hours=3)) == []


def test_models_at_stations():
    models = blend.parse_station_models(load("stationer_modell.json"), ["96190", "19025"])
    assert list(models) == ["96190", "19025"]
    assert models["96190"][OBS_TIME] == pytest.approx(10.32, abs=0.01)
    assert models["19025"][OBS_TIME] == pytest.approx(10.32, abs=0.01)


def _st(sid: str, t: float):
    return blend.Station(sid, 0, 0, OBS_TIME, t)


def test_correction_half_near_less_far():
    model_at = {"a": {OBS_TIME: 10.0}, "b": {OBS_TIME: 10.0}}
    assert blend.temperature_correction([(_st("a", 12), 3)], model_at) == pytest.approx(1)
    assert blend.temperature_correction([(_st("a", 12), 30)], model_at) == pytest.approx(0.6)
    both = blend.temperature_correction([(_st("a", 12), 2), (_st("b", 8), 4)], model_at)
    assert both == pytest.approx(0.5 * (2 * 4 / 5 - 2 / 5))


def test_no_correction_without_model_value():
    assert blend.temperature_correction([(_st("a", 12), 3)], {}) is None
    assert blend.temperature_correction([], {}) is None


def test_cloud_now_weights():
    cloud = blend.Station("96190", 0, 0, OBS_TIME, 100)
    fresh = OBS_TIME + timedelta(minutes=85)
    older = OBS_TIME + timedelta(minutes=115)
    assert blend.cloud_now(62, cloud, fresh) == pytest.approx(0.1 * 62 + 90)
    assert blend.cloud_now(62, cloud, older) == pytest.approx(0.3 * 62 + 70)
    assert blend.cloud_now(62, None, fresh) == 62
    assert blend.cloud_now(20, cloud, fresh) == pytest.approx(60)
    assert blend.cloud_now(31, cloud, fresh) == pytest.approx(0.1 * 31 + 90)
    clear = blend.Station("96190", 0, 0, OBS_TIME, 0)
    assert blend.cloud_now(100, clear, fresh) == pytest.approx(10)


# --- condition mapping ------------------------------------------------------


def test_conditions():
    L = blend.Look
    assert L(blend.COVER_CLEAR, blend.FALL_NONE).ha_condition() == "sunny"
    assert L(blend.COVER_CLEAR, blend.FALL_NONE, night=True).ha_condition() == "clear-night"
    assert L(blend.COVER_PARTLY, blend.FALL_NONE).ha_condition() == "partlycloudy"
    assert L(blend.COVER_OVERCAST, blend.FALL_NONE).ha_condition() == "cloudy"
    assert L(blend.COVER_OVERCAST, blend.FALL_SNOW).ha_condition() == "snowy"
    assert L(blend.COVER_OVERCAST, blend.FALL_SLEET).ha_condition() == "snowy-rainy"
    assert L(blend.COVER_OVERCAST, blend.FALL_RAIN, thunder=True).ha_condition() == "lightning-rainy"
    assert L(blend.COVER_MOSTLY, blend.FALL_NONE, fog=True).ha_condition() == "fog"


# --- precipitation outlook --------------------------------------------------


def test_outlook_levels_follow_shown_percent():
    assert blend.outlook(0.14, 0) == "none"  # shows 10 %
    assert blend.outlook(0.15, 0) == "possible_rain"  # shows 20 %
    assert blend.outlook(0.44, 0) == "possible_rain"  # shows 40 %
    assert blend.outlook(0.45, 0) == "likely_rain"  # shows 50 %
    assert blend.outlook(0.8, 0.8) == "likely_snow"
    assert blend.outlook(0.3, 0.5) == "possible_sleet"
    assert blend.outlook(0.01, 1.0) == "none"


def test_outlook_options_cover_all_states():
    for chance in (0, 0.2, 0.6):
        for share in (0, 0.5, 1):
            assert blend.outlook(chance, share) in blend.OUTLOOK_OPTIONS


def test_half_the_models_is_about_one_in_five():
    # Why the median rule was not used for yes/no: half the models giving
    # rain is a calibrated chance of about 21 % for an hour, 32 % for a day.
    assert blend.hour_chance(0.5) == pytest.approx(0.207, abs=0.005)
    assert blend.day_chance(0.5) == pytest.approx(0.321, abs=0.005)


def test_day_snow_share_weighted(days):
    d = days[0]
    share = blend.day_snow_share(d)
    assert 0 <= share <= 1
