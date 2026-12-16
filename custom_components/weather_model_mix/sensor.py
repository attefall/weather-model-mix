"""Sensors for Weather Model Mix."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfPrecipitationDepth,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import blend
from .coordinator import (
    WeatherModelMixConfigEntry,
    WeatherModelMixCoordinator,
)
from .entity import WeatherModelMixEntity


def _now(c: WeatherModelMixCoordinator) -> blend.Hour | None:
    return c.now_values()


def _today(c: WeatherModelMixCoordinator) -> blend.Day | None:
    days = c.data.upcoming_days(dt_util.utcnow()) if c.data else []
    return days[0] if days else None


def _rain_next_hour(c: WeatherModelMixCoordinator) -> int | None:
    h = _now(c)
    return None if h is None else blend.rain_percent(h.rain_chance)


def _rain_today(c: WeatherModelMixCoordinator) -> int | None:
    d = _today(c)
    return None if d is None else blend.rain_percent(d.rain_chance)


def _precip_today(c: WeatherModelMixCoordinator) -> float | None:
    d = _today(c)
    return None if d is None else round(d.precipitation, 1)


def _spread(c: WeatherModelMixCoordinator) -> float | None:
    h = _now(c)
    return None if h is None else round(h.temp_high - h.temp_low, 1)


def _spread_attrs(c: WeatherModelMixCoordinator) -> dict[str, Any]:
    h = _now(c)
    if h is None:
        return {}
    return {"p10": round(h.temp_low, 1), "p90": round(h.temp_high, 1)}


def _outlook_hour(c: WeatherModelMixCoordinator) -> str | None:
    h = _now(c)
    return None if h is None else blend.outlook(h.rain_chance, h.snow_share)


def _outlook_hour_attrs(c: WeatherModelMixCoordinator) -> dict[str, Any]:
    h = _now(c)
    if h is None:
        return {}
    percent = blend.rain_percent(h.rain_chance)
    return {
        "chance": percent,
        "precipitation": round(h.precipitation, 1),
        "level": blend.outlook_level(percent),
        "precipitation_type": blend.precip_type(h.snow_share),
        "hours": _next_hours(c),
    }


HOURS_AHEAD = 12


def _next_hours(c: WeatherModelMixCoordinator) -> list[dict[str, Any]]:
    """The rain chance hour by hour, from the current hour, for a bar chart."""
    if c.data is None:
        return []
    return [
        {
            "time": h.time.isoformat(),
            "chance": blend.rain_percent(h.rain_chance),
            "precipitation": round(h.precipitation, 1),
            "precipitation_type": blend.precip_type(h.snow_share),
        }
        for h in c.data.upcoming_hours(dt_util.utcnow())[:HOURS_AHEAD]
    ]


def _outlook_today(c: WeatherModelMixCoordinator) -> str | None:
    d = _today(c)
    if d is None:
        return None
    now = dt_util.utcnow().astimezone(c.data.tz)
    return blend.outlook(d.rain_chance, blend.day_snow_share(d, now))


def _outlook_today_attrs(c: WeatherModelMixCoordinator) -> dict[str, Any]:
    d = _today(c)
    if d is None:
        return {}
    now = dt_util.utcnow().astimezone(c.data.tz)
    percent = blend.rain_percent(d.rain_chance)
    return {
        "chance": percent,
        "chance_1mm": blend.rain_percent(d.wet_chance),
        "precipitation": round(d.precipitation, 1),
        "level": blend.outlook_level(percent),
        "precipitation_type": blend.precip_type(blend.day_snow_share(d, now)),
    }


def _models(c: WeatherModelMixCoordinator) -> int | None:
    h = _now(c)
    return None if h is None else h.models


def _correction(c: WeatherModelMixCoordinator) -> float | None:
    if c.data is None or c.data.temperature_correction is None:
        return None
    return round(c.data.temperature_correction, 2)


@dataclass(frozen=True, kw_only=True)
class MixSensorDescription(SensorEntityDescription):
    value_fn: Callable[[WeatherModelMixCoordinator], Any]
    attrs_fn: Callable[[WeatherModelMixCoordinator], dict[str, Any]] | None = None


SENSORS: tuple[MixSensorDescription, ...] = (
    MixSensorDescription(
        key="precipitation_outlook_hour",
        translation_key="precipitation_outlook_hour",
        device_class=SensorDeviceClass.ENUM,
        options=list(blend.OUTLOOK_OPTIONS),
        value_fn=_outlook_hour,
        attrs_fn=_outlook_hour_attrs,
    ),
    MixSensorDescription(
        key="precipitation_outlook_today",
        translation_key="precipitation_outlook_today",
        device_class=SensorDeviceClass.ENUM,
        options=list(blend.OUTLOOK_OPTIONS),
        value_fn=_outlook_today,
        attrs_fn=_outlook_today_attrs,
    ),
    MixSensorDescription(
        key="rain_chance_hour",
        translation_key="rain_chance_hour",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_rain_next_hour,
    ),
    MixSensorDescription(
        key="rain_chance_today",
        translation_key="rain_chance_today",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_rain_today,
    ),
    MixSensorDescription(
        key="precipitation_today",
        translation_key="precipitation_today",
        native_unit_of_measurement=UnitOfPrecipitationDepth.MILLIMETERS,
        device_class=SensorDeviceClass.PRECIPITATION,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_precip_today,
    ),
    MixSensorDescription(
        key="temperature_spread",
        translation_key="temperature_spread",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_spread,
        attrs_fn=_spread_attrs,
    ),
    MixSensorDescription(
        key="models",
        translation_key="models",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_models,
    ),
    MixSensorDescription(
        key="temperature_correction",
        translation_key="temperature_correction",
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        device_class=SensorDeviceClass.TEMPERATURE,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_correction,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WeatherModelMixConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(MixSensor(coordinator, d) for d in SENSORS)


class MixSensor(WeatherModelMixEntity, SensorEntity):
    """A value from the blend."""

    entity_description: MixSensorDescription
    # The hour list changes every hour; it is for cards, not for history.
    _unrecorded_attributes = frozenset({"hours"})

    def __init__(
        self, coordinator: WeatherModelMixCoordinator, description: MixSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs_fn
        return fn(self.coordinator) if fn else None
