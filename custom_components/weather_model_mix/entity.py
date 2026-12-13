"""Base entity for Weather Model Mix."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTRIBUTION, DOMAIN
from .coordinator import WeatherModelMixCoordinator


class WeatherModelMixEntity(CoordinatorEntity[WeatherModelMixCoordinator]):
    """Common device info and attribution."""

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True

    def __init__(self, coordinator: WeatherModelMixCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Weather Model Mix",
            model="13-model blend (Open-Meteo)",
            entry_type=DeviceEntryType.SERVICE,
        )
