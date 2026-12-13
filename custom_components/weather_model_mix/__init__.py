"""Weather Model Mix: a forecast blended from 13 weather models.

The blend is ported from Himla Weather by Mikael Sjösten
(https://github.com/mickes66/himla-weather), LGPL-3.0.
"""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import WeatherModelMixConfigEntry, WeatherModelMixCoordinator

PLATFORMS: list[Platform] = [Platform.WEATHER, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: WeatherModelMixConfigEntry) -> bool:
    """Set up Weather Model Mix from a config entry."""
    coordinator = WeatherModelMixCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: WeatherModelMixConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_options_updated(
    hass: HomeAssistant, entry: WeatherModelMixConfigEntry
) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
