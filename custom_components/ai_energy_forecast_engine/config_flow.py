"""Config flow for the AI Energy Forecast Engine."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import EntitySelector, EntitySelectorConfig

from .const import CONF_CONSUMPTION_ENTITY, CONF_PV_ENTITY, CONF_WEATHER_ENTITY, DOMAIN

DEFAULT_TITLE = "AI Energy Forecast"

_ENERGY_SELECTOR = EntitySelector(
    EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.ENERGY)
)
_WEATHER_SELECTOR = EntitySelector(EntitySelectorConfig(domain="weather"))


def _schema(values: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(
                key, description={"suggested_value": values.get(key)}
            ): selector
            for key, selector in (
                (CONF_PV_ENTITY, _ENERGY_SELECTOR),
                (CONF_CONSUMPTION_ENTITY, _ENERGY_SELECTOR),
                (CONF_WEATHER_ENTITY, _WEATHER_SELECTOR),
            )
        }
    )


def _validate(user_input: dict[str, Any]) -> dict[str, str]:
    if not user_input.get(CONF_PV_ENTITY) and not user_input.get(
        CONF_CONSUMPTION_ENTITY
    ):
        return {"base": "no_target"}
    return {}


class AiEnergyForecastConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the energy sensors and the weather entity."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _validate(user_input)):
            return self.async_create_entry(title=DEFAULT_TITLE, data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_schema(user_input or {}), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowHandler:
        """Return the options flow."""
        return OptionsFlowHandler()


class OptionsFlowHandler(OptionsFlowWithReload):
    """Change the sensors after setup; the entry reloads afterwards."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the same form as during setup."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _validate(user_input)):
            return self.async_create_entry(data=user_input)
        current = user_input or dict(
            self.config_entry.options or self.config_entry.data
        )
        return self.async_show_form(
            step_id="init", data_schema=_schema(current), errors=errors
        )
