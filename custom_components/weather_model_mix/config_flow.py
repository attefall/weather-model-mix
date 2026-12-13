"""Config flow for Weather Model Mix."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_LATITUDE, CONF_LOCATION, CONF_LONGITUDE, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import LocationSelector

from .blend import coarse
from .const import CONF_STATION_CORRECTION, DOMAIN


class WeatherModelMixConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a place to blend the models for."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            loc = user_input[CONF_LOCATION]
            lat, lon = coarse(loc[CONF_LATITUDE]), coarse(loc[CONF_LONGITUDE])
            await self.async_set_unique_id(f"{lat}_{lon}")
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=user_input[CONF_NAME],
                data={CONF_LATITUDE: lat, CONF_LONGITUDE: lon},
                options={
                    CONF_STATION_CORRECTION: user_input[CONF_STATION_CORRECTION]
                },
            )

        is_first = not self._async_current_entries()
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_NAME,
                    default="Weather Model Mix" if is_first else "",
                ): str,
                vol.Required(
                    CONF_LOCATION,
                    default={
                        CONF_LATITUDE: self.hass.config.latitude,
                        CONF_LONGITUDE: self.hass.config.longitude,
                    },
                ): LocationSelector(),
                vol.Required(CONF_STATION_CORRECTION, default=True): bool,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return WeatherModelMixOptionsFlow()


class WeatherModelMixOptionsFlow(OptionsFlow):
    """Change whether SMHI stations correct the values right now."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options.get(CONF_STATION_CORRECTION, True)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {vol.Required(CONF_STATION_CORRECTION, default=current): bool}
            ),
        )
