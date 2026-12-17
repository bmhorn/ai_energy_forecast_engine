"""Config flow for the AI Energy Forecast Engine."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.sensor import (
    ATTR_STATE_CLASS,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CONSUMPTION_ENTITY,
    CONF_EXCLUDED_ENTITIES,
    CONF_OPEN_METEO,
    CONF_PV_ENTITY,
    CONF_PV_LIMIT,
    CONF_WEATHER_ENTITY,
    CONF_WORKDAY_ENTITY,
    DOMAIN,
)
from .open_meteo import OpenMeteoError, async_get_hourly

DEFAULT_TITLE = "AI Energy Forecast"
SECTION_ADVANCED = "advanced"
STATISTIC_STATE_CLASSES = (SensorStateClass.TOTAL, SensorStateClass.TOTAL_INCREASING)

_ENERGY_SELECTOR = EntitySelector(
    EntitySelectorConfig(domain="sensor", device_class=SensorDeviceClass.ENERGY)
)
_BASIC = (
    (CONF_PV_ENTITY, _ENERGY_SELECTOR),
    (CONF_CONSUMPTION_ENTITY, _ENERGY_SELECTOR),
    (CONF_OPEN_METEO, BooleanSelector()),
    (CONF_WEATHER_ENTITY, EntitySelector(EntitySelectorConfig(domain="weather"))),
)
_ADVANCED = (
    (
        CONF_PV_LIMIT,
        NumberSelector(
            NumberSelectorConfig(
                min=0,
                max=1_000_000,
                step=1,
                unit_of_measurement=UnitOfPower.WATT,
                mode=NumberSelectorMode.BOX,
            )
        ),
    ),
    (
        CONF_EXCLUDED_ENTITIES,
        EntitySelector(
            EntitySelectorConfig(
                domain="sensor", device_class=SensorDeviceClass.ENERGY, multiple=True
            )
        ),
    ),
    (
        CONF_WORKDAY_ENTITY,
        EntitySelector(
            EntitySelectorConfig(domain="binary_sensor", integration="workday")
        ),
    ),
)


def _fields(fields: tuple, values: dict[str, Any]) -> dict:
    return {
        vol.Optional(key, description={"suggested_value": values.get(key)}): selector
        for key, selector in fields
    }


def _schema(values: dict[str, Any]) -> vol.Schema:
    """Build the form; advanced settings sit in a collapsed section."""
    has_advanced = any(values.get(key) for key, _ in _ADVANCED)
    return vol.Schema(
        {
            **_fields(_BASIC, values),
            vol.Required(SECTION_ADVANCED): section(
                vol.Schema(_fields(_ADVANCED, values)),
                {"collapsed": not has_advanced},
            ),
        }
    )


def _flatten(user_input: dict[str, Any]) -> dict[str, Any]:
    """Store all settings on one level and drop empty values."""
    advanced = user_input.get(SECTION_ADVANCED) or {}
    data = {
        key: value
        for key, value in user_input.items()
        if key != SECTION_ADVANCED and value not in (None, "", [])
    }
    data.update(
        {key: value for key, value in advanced.items() if value not in (None, "", [])}
    )
    return data


def _check_energy_entity(hass: HomeAssistant, entity_id: str) -> str | None:
    """Return an error key if the entity cannot provide long-term statistics."""
    if (state := hass.states.get(entity_id)) is None:
        return "entity_not_found"
    if state.attributes.get(ATTR_STATE_CLASS) not in STATISTIC_STATE_CLASSES:
        return "no_statistics"
    return None


async def _async_check_open_meteo(hass: HomeAssistant) -> bool:
    """Return whether Open-Meteo answers for this location."""
    today = dt_util.utcnow().date()
    try:
        await async_get_hourly(
            async_get_clientsession(hass),
            hass.config.latitude,
            hass.config.longitude,
            today,
            today,
        )
    except OpenMeteoError:
        return False
    return True


async def _async_validate(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, str]:
    errors = _validate(hass, data)
    if (
        not errors
        and data.get(CONF_OPEN_METEO)
        and not await _async_check_open_meteo(hass)
    ):
        errors["base"] = "open_meteo_unreachable"
    return errors


def _validate(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    if not data.get(CONF_PV_ENTITY) and not data.get(CONF_CONSUMPTION_ENTITY):
        return {"base": "no_target"}
    for key in (CONF_PV_ENTITY, CONF_CONSUMPTION_ENTITY):
        if data.get(key) and (error := _check_energy_entity(hass, data[key])):
            errors[key] = error
    excluded = data.get(CONF_EXCLUDED_ENTITIES) or []
    if excluded and not data.get(CONF_CONSUMPTION_ENTITY):
        errors["base"] = "excluded_without_consumption"
    elif any(_check_energy_entity(hass, entity) for entity in excluded):
        errors["base"] = "excluded_no_statistics"
    if data.get(CONF_PV_LIMIT) and not data.get(CONF_PV_ENTITY):
        errors["base"] = "limit_without_pv"
    return errors


class AiEnergyForecastConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the energy sensors and the weather entity."""
        errors: dict[str, str] = {}
        values: dict[str, Any] = {}
        if user_input is not None:
            values = _flatten(user_input)
            if not (errors := await _async_validate(self.hass, values)):
                return self.async_create_entry(title=DEFAULT_TITLE, data=values)
        return self.async_show_form(
            step_id="user", data_schema=_schema(values), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowHandler:
        """Return the options flow."""
        return OptionsFlowHandler()


class OptionsFlowHandler(OptionsFlowWithReload):
    """Change the settings after setup; the entry reloads afterwards."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the same form as during setup."""
        errors: dict[str, str] = {}
        values = dict(self.config_entry.options or self.config_entry.data)
        if user_input is not None:
            values = _flatten(user_input)
            if not (errors := await _async_validate(self.hass, values)):
                return self.async_create_entry(data=values)
        return self.async_show_form(
            step_id="init", data_schema=_schema(values), errors=errors
        )
