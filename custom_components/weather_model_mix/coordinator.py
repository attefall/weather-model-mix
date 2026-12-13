"""Data coordinator for Weather Model Mix."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from datetime import datetime, tzinfo
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from . import blend
from .const import (
    CONF_STATION_CORRECTION,
    DOMAIN,
    FORECAST_MAX_AGE,
    LOGGER,
    OPEN_METEO_URL,
    SMHI_LATEST_URL,
    STATION_MODEL_MAX_AGE,
    UPDATE_INTERVAL,
)

TIMEOUT = aiohttp.ClientTimeout(total=30)

type WeatherModelMixConfigEntry = ConfigEntry[WeatherModelMixCoordinator]


@dataclass
class MixData:
    """What the entities read."""

    tz: tzinfo
    hours: list[blend.Hour]
    days: list[blend.Day]
    forecast_fetched: datetime
    temperature_correction: float | None = None
    cloud_station: blend.Station | None = None

    def current_hour(self, now: datetime) -> blend.Hour | None:
        start = now.astimezone(self.tz).replace(minute=0, second=0, microsecond=0)
        for h in self.hours:
            if h.time >= start:
                return h
        return self.hours[-1] if self.hours else None

    def upcoming_hours(self, now: datetime) -> list[blend.Hour]:
        start = now.astimezone(self.tz).replace(minute=0, second=0, microsecond=0)
        return [h for h in self.hours if h.time >= start]

    def upcoming_days(self, now: datetime) -> list[blend.Day]:
        today = now.astimezone(self.tz).date()
        out = []
        for d in self.days:
            if d.date < today:
                continue
            out.append(d.rest(now.astimezone(self.tz)) if d.date == today else d)
        return out


class WeatherModelMixCoordinator(DataUpdateCoordinator[MixData]):
    """Fetches the models from Open-Meteo and blends them."""

    config_entry: WeatherModelMixConfigEntry

    def __init__(self, hass: HomeAssistant, entry: WeatherModelMixConfigEntry) -> None:
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.latitude: float = entry.data[CONF_LATITUDE]
        self.longitude: float = entry.data[CONF_LONGITUDE]
        self._session = async_get_clientsession(hass)
        self._forecast: blend.ModelForecast | None = None
        self._forecast_at: datetime | None = None
        self._station_models: dict[str, dict[datetime, float]] = {}
        self._station_models_ids: list[str] = []
        self._station_models_at: datetime | None = None

    @property
    def station_correction(self) -> bool:
        return self.config_entry.options.get(CONF_STATION_CORRECTION, True)

    async def _get_json(self, url: str, params: dict[str, str] | None = None) -> Any:
        async with self._session.get(url, params=params, timeout=TIMEOUT) as resp:
            if resp.status == 429:
                raise UpdateFailed("Open-Meteo rate limit reached (HTTP 429)")
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _async_update_data(self) -> MixData:
        now = dt_util.utcnow()
        if (
            self._forecast is None
            or self._forecast_at is None
            or now - self._forecast_at >= FORECAST_MAX_AGE
        ):
            try:
                data = await self._get_json(
                    OPEN_METEO_URL,
                    blend.forecast_params(self.latitude, self.longitude),
                )
            except (aiohttp.ClientError, TimeoutError) as err:
                if self._forecast is None:
                    raise UpdateFailed(f"Could not fetch forecast: {err}") from err
                LOGGER.debug("Keeping previous forecast: %s", err)
            else:
                if not isinstance(data, dict) or data.get("hourly") is None:
                    reason = data.get("reason") if isinstance(data, dict) else None
                    raise UpdateFailed(f"Bad answer from Open-Meteo: {reason}")
                self._forecast = blend.ModelForecast.from_json(data)
                self._forecast_at = now

        forecast = self._forecast
        tz = self._timezone(forecast.timezone_name)
        hours = await self.hass.async_add_executor_job(blend.blend_hours, forecast, tz)
        if not hours:
            raise UpdateFailed("No hour had at least two models")
        days = await self.hass.async_add_executor_job(
            blend.blend_days, forecast, hours, tz
        )
        result = MixData(tz=tz, hours=hours, days=days, forecast_fetched=self._forecast_at)

        if self.station_correction:
            result.temperature_correction, result.cloud_station = await self._now(now)
        return result

    def _timezone(self, name: str | None) -> tzinfo:
        if name and name not in ("GMT", "UTC"):
            try:
                return ZoneInfo(name)
            except (KeyError, ValueError):
                pass
        return dt_util.get_default_time_zone()

    async def _now(self, now: datetime) -> tuple[float | None, blend.Station | None]:
        """Temperature correction and cloud station from SMHI (Sweden)."""
        try:
            temps, clouds = await asyncio.gather(
                self._get_json(SMHI_LATEST_URL.format(parameter=blend.SMHI_TEMPERATURE)),
                self._get_json(SMHI_LATEST_URL.format(parameter=blend.SMHI_CLOUD)),
            )
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            LOGGER.debug("SMHI observations unavailable: %s", err)
            return None, None

        lat, lon = self.latitude, self.longitude
        near_clouds = blend.nearby_stations(blend.parse_smhi_latest(clouds), lat, lon, now)
        cloud_station = near_clouds[0][0] if near_clouds else None

        near = blend.nearby_stations(blend.parse_smhi_latest(temps), lat, lon, now)
        if not near:
            return None, cloud_station
        ids = [s.id for s, _ in near]
        if (
            ids != self._station_models_ids
            or self._station_models_at is None
            or now - self._station_models_at >= STATION_MODEL_MAX_AGE
        ):
            try:
                data = await self._get_json(
                    OPEN_METEO_URL, blend.station_model_params([s for s, _ in near])
                )
                self._station_models = blend.parse_station_models(data, ids)
                self._station_models_ids = ids
                self._station_models_at = now
            except (aiohttp.ClientError, TimeoutError, KeyError, ValueError, UpdateFailed) as err:
                LOGGER.debug("Model values at stations unavailable: %s", err)
                return None, cloud_station
        return blend.temperature_correction(near, self._station_models), cloud_station

    def now_values(self, now: datetime | None = None) -> blend.Hour | None:
        """The current hour with the SMHI corrections applied."""
        data = self.data
        if data is None:
            return None
        now = now or dt_util.utcnow()
        h = data.current_hour(now)
        if h is None:
            return None
        if data.temperature_correction is not None:
            h = replace(h, temperature=h.temperature + data.temperature_correction)
        if data.cloud_station is not None:
            h = replace(h, cloud=blend.cloud_now(h.cloud, data.cloud_station, now))
        return h

