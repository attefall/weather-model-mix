"""Weather entity for Weather Model Mix."""

from __future__ import annotations

from datetime import datetime

from astral import Observer
from astral.sun import elevation

from homeassistant.components.weather import (
    Forecast,
    WeatherEntity,
    WeatherEntityFeature,
)
from homeassistant.const import (
    UnitOfPrecipitationDepth,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import blend
from .coordinator import WeatherModelMixConfigEntry, WeatherModelMixCoordinator
from .entity import WeatherModelMixEntity

# Sun below this many degrees counts as night (sunset/sunrise incl. refraction).
NIGHT_ELEVATION = -0.833


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WeatherModelMixConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the weather entity."""
    async_add_entities([WeatherModelMixWeather(entry.runtime_data)])


class WeatherModelMixWeather(WeatherModelMixEntity, WeatherEntity):
    """The blended forecast as a weather entity."""

    _attr_name = None
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_native_precipitation_unit = UnitOfPrecipitationDepth.MILLIMETERS
    _attr_native_wind_speed_unit = UnitOfSpeed.METERS_PER_SECOND
    _attr_supported_features = (
        WeatherEntityFeature.FORECAST_HOURLY | WeatherEntityFeature.FORECAST_DAILY
    )

    def __init__(self, coordinator: WeatherModelMixCoordinator) -> None:
        super().__init__(coordinator, "weather")
        self._observer = Observer(coordinator.latitude, coordinator.longitude)

    def _is_night(self, when: datetime) -> bool:
        try:
            return elevation(self._observer, when) < NIGHT_ELEVATION
        except ValueError:
            return False

    @property
    def _now(self) -> blend.Hour | None:
        return self.coordinator.now_values()

    @property
    def condition(self) -> str | None:
        h = self._now
        if h is None:
            return None
        return blend.Look.hour(h, night=self._is_night(dt_util.utcnow())).ha_condition()

    @property
    def native_temperature(self) -> float | None:
        h = self._now
        return None if h is None else round(h.temperature, 1)

    @property
    def native_apparent_temperature(self) -> float | None:
        h = self._now
        if h is None:
            return None
        return round(blend.feels_like(h.temperature, h.wind, h.humidity), 1)

    @property
    def humidity(self) -> float | None:
        h = self._now
        return None if h is None or h.humidity is None else round(h.humidity)

    @property
    def native_dew_point(self) -> float | None:
        h = self._now
        return None if h is None or h.dew_point is None else round(h.dew_point, 1)

    @property
    def cloud_coverage(self) -> float | None:
        h = self._now
        return None if h is None else round(h.cloud)

    @property
    def native_wind_speed(self) -> float | None:
        h = self._now
        return None if h is None else round(h.wind, 1)

    @property
    def native_wind_gust_speed(self) -> float | None:
        h = self._now
        return None if h is None else round(h.gusts, 1)

    @property
    def wind_bearing(self) -> float | None:
        h = self._now
        return None if h is None or h.wind_from is None else round(h.wind_from)

    async def async_forecast_hourly(self) -> list[Forecast] | None:
        data = self.coordinator.data
        if data is None:
            return None
        out: list[Forecast] = []
        for h in data.upcoming_hours(dt_util.utcnow()):
            night = self._is_night(h.time)
            item: Forecast = {
                "datetime": h.time.isoformat(),
                "condition": blend.Look.hour(h, night=night).ha_condition(),
                "native_temperature": round(h.temperature, 1),
                "native_apparent_temperature": round(
                    blend.feels_like(h.temperature, h.wind, h.humidity), 1
                ),
                "native_precipitation": round(h.precipitation, 1),
                "precipitation_probability": blend.rain_percent(h.rain_chance),
                "native_wind_speed": round(h.wind, 1),
                "native_wind_gust_speed": round(h.gusts, 1),
                "cloud_coverage": round(h.cloud),
                "is_daytime": not night,
            }
            if h.wind_from is not None:
                item["wind_bearing"] = round(h.wind_from)
            if h.humidity is not None:
                item["humidity"] = round(h.humidity)
            if h.dew_point is not None:
                item["native_dew_point"] = round(h.dew_point, 1)
            out.append(item)
        return out

    async def async_forecast_daily(self) -> list[Forecast] | None:
        data = self.coordinator.data
        if data is None:
            return None
        return [
            {
                "datetime": d.start.isoformat(),
                "condition": blend.Look.day(d).ha_condition(),
                "native_temperature": round(d.high, 1),
                "native_templow": round(d.low, 1),
                "native_precipitation": round(d.precipitation, 1),
                "precipitation_probability": blend.rain_percent(d.rain_chance),
                "native_wind_speed": round(d.wind, 1),
                "native_wind_gust_speed": round(d.gusts, 1),
                "cloud_coverage": round(d.cloud),
            }
            for d in data.upcoming_days(dt_util.utcnow())
        ]

    @callback
    def _handle_coordinator_update(self) -> None:
        super()._handle_coordinator_update()
        self.coordinator.config_entry.async_create_task(
            self.hass, self.async_update_listeners(None)
        )
