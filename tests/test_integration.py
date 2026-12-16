"""Set up the integration in a real Home Assistant test instance."""

from __future__ import annotations

import json
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant import config_entries
from homeassistant.components.weather import (
    DOMAIN as WEATHER_DOMAIN,
    SERVICE_GET_FORECASTS,
)
from homeassistant.const import CONF_LATITUDE, CONF_LOCATION, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.weather_model_mix.const import (
    CONF_STATION_CORRECTION,
    DOMAIN,
    OPEN_METEO_URL,
    SMHI_LATEST_URL,
)

FIXTURES = Path(__file__).parent / "fixtures"
NOW = "2026-10-26 16:40:00+00:00"  # 40 min after the SMHI fixture's hour


def _load(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def mock_sources(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    forecast = _load("eskilstuna.json")
    stations = _load("stationer_modell.json")

    async def open_meteo(method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        body = stations if "past_hours" in str(url) else forecast
        return AiohttpClientMockResponse(method, url, json=body)

    aioclient_mock.get(OPEN_METEO_URL, side_effect=open_meteo)
    smhi = _load("smhi_temp.json")
    aioclient_mock.get(SMHI_LATEST_URL.format(parameter=1), json=smhi)
    # Use the same file for cloud cover (parameter 16): values are just numbers.
    aioclient_mock.get(SMHI_LATEST_URL.format(parameter=16), json=smhi)
    return aioclient_mock


async def _setup(hass: HomeAssistant) -> MockConfigEntry:
    await hass.config.async_set_time_zone("Europe/Stockholm")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Weather Model Mix",
        unique_id="59.37_16.51",
        data={CONF_LATITUDE: 59.37, CONF_LONGITUDE: 16.51},
        options={CONF_STATION_CORRECTION: True},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.mark.freeze_time(NOW)
async def test_setup_creates_entities(
    hass: HomeAssistant, mock_sources, freezer: FrozenDateTimeFactory
) -> None:
    entry = await _setup(hass)
    assert entry.state is config_entries.ConfigEntryState.LOADED

    state = hass.states.get("weather.weather_model_mix")
    assert state is not None, hass.states.async_entity_ids()
    assert state.state in {
        "sunny", "clear-night", "partlycloudy", "cloudy", "rainy",
        "snowy", "snowy-rainy", "fog", "lightning", "lightning-rainy",
    }
    print("STATE", state.state, dict(state.attributes))
    assert isinstance(state.attributes["temperature"], float)
    assert "Open-Meteo" in state.attributes["attribution"]

    corr = hass.states.get("sensor.weather_model_mix_smhi_temperature_correction")
    assert corr is not None
    print("CORR", corr.state)
    assert corr.state not in ("unknown", "unavailable")

    for eid in (
        "sensor.weather_model_mix_rain_chance_this_hour",
        "sensor.weather_model_mix_rain_chance_today",
        "sensor.weather_model_mix_precipitation_today",
        "sensor.weather_model_mix_temperature_spread",
        "sensor.weather_model_mix_models_in_use",
        "sensor.weather_model_mix_precipitation_this_hour",
        "sensor.weather_model_mix_precipitation_expected_today",
    ):
        s = hass.states.get(eid)
        assert s is not None, (eid, hass.states.async_entity_ids("sensor"))
        print(eid, s.state, dict(s.attributes))
        assert s.state not in ("unknown", "unavailable")

    hours = hass.states.get(
        "sensor.weather_model_mix_precipitation_this_hour"
    ).attributes["hours"]
    assert len(hours) == 12
    assert all(0 <= h["chance"] <= 100 and h["chance"] % 10 == 0 for h in hours)
    assert [h["time"] for h in hours] == sorted(h["time"] for h in hours)

    for kind in ("hourly", "daily"):
        resp = await hass.services.async_call(
            WEATHER_DOMAIN,
            SERVICE_GET_FORECASTS,
            {"entity_id": "weather.weather_model_mix", "type": kind},
            blocking=True,
            return_response=True,
        )
        fc = resp["weather.weather_model_mix"]["forecast"]
        print(kind, len(fc), fc[0])
        assert len(fc) > 5
    assert len(fc) >= 7  # daily

    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.freeze_time(NOW)
async def test_config_flow(hass: HomeAssistant, mock_sources) -> None:
    await hass.config.async_set_time_zone("Europe/Stockholm")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Hemma",
            CONF_LOCATION: {CONF_LATITUDE: 59.3712, CONF_LONGITUDE: 16.5098},
            CONF_STATION_CORRECTION: False,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_LATITUDE: 59.37, CONF_LONGITUDE: 16.51}
    assert result["options"] == {CONF_STATION_CORRECTION: False}

    # Same place again is refused.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Igen",
            CONF_LOCATION: {CONF_LATITUDE: 59.37, CONF_LONGITUDE: 16.51},
            CONF_STATION_CORRECTION: True,
        },
    )
    assert result["type"] is FlowResultType.ABORT
