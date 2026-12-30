"""Config flow for the AI Energy Forecast Engine."""

from __future__ import annotations

import logging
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
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    PERCENTAGE,
    UnitOfEnergy,
    UnitOfPower,
)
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
from homeassistant.util.unit_conversion import EnergyConverter, PowerConverter

from .const import (
    CONF_AC_LIMIT,
    CONF_AC_LIMIT_ENTITY,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_CAPACITY_ENTITY,
    CONF_BATTERY_CHARGE_ENTITY,
    CONF_BATTERY_DISCHARGE_ENTITY,
    CONF_BATTERY_EFFICIENCY,
    CONF_BATTERY_MAX_SOC_ENTITY,
    CONF_BATTERY_MIN_SOC_ENTITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_RELEASE_ENTITY,
    CONF_BATTERY_RELEASE_SOC,
    CONF_BATTERY_SOC_ENTITY,
    CONF_CONSUMPTION_ENTITY,
    CONF_EXCLUDED_ENTITIES,
    CONF_GRID_EXPORT_ENTITY,
    CONF_GRID_IMPORT_ENTITY,
    CONF_OPEN_METEO,
    CONF_PV_ENTITY,
    CONF_PV_LIMIT,
    CONF_PV_LIMIT_ENTITY,
    CONF_WEATHER_ENTITY,
    CONF_WORKDAY_ENTITY,
    DOMAIN,
)
from .open_meteo import OpenMeteoError, async_get_hourly

_LOGGER = logging.getLogger(__name__)

DEFAULT_TITLE = "AI Energy Forecast"
SECTION_GRID = "grid"
SECTION_BATTERY = "battery"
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
_GRID_KEYS = (
    CONF_GRID_IMPORT_ENTITY,
    CONF_GRID_EXPORT_ENTITY,
    CONF_BATTERY_CHARGE_ENTITY,
    CONF_BATTERY_DISCHARGE_ENTITY,
)
_GRID = tuple((key, _ENERGY_SELECTOR) for key in _GRID_KEYS)
_VALUE_ENTITY = EntitySelector(
    EntitySelectorConfig(domain=["sensor", "number", "input_number"])
)


def _number(minimum: float, maximum: float, step: float, unit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


_BATTERY_KEYS = (
    CONF_BATTERY_SOC_ENTITY,
    CONF_BATTERY_CAPACITY_ENTITY,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_MIN_SOC_ENTITY,
    CONF_BATTERY_MAX_SOC_ENTITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_EFFICIENCY,
    CONF_AC_LIMIT,
    CONF_AC_LIMIT_ENTITY,
    CONF_BATTERY_RELEASE_ENTITY,
    CONF_BATTERY_RELEASE_SOC,
)
_BATTERY = (
    (CONF_BATTERY_SOC_ENTITY, EntitySelector(EntitySelectorConfig(domain="sensor"))),
    (CONF_BATTERY_CAPACITY_ENTITY, _VALUE_ENTITY),
    (CONF_BATTERY_CAPACITY, _number(0.1, 1000, 0.1, UnitOfEnergy.KILO_WATT_HOUR)),
    (CONF_BATTERY_MIN_SOC_ENTITY, _VALUE_ENTITY),
    (CONF_BATTERY_MAX_SOC_ENTITY, _VALUE_ENTITY),
    (CONF_BATTERY_POWER, _number(0, 1_000_000, 1, UnitOfPower.WATT)),
    (CONF_BATTERY_EFFICIENCY, _number(50, 100, 1, PERCENTAGE)),
    (CONF_AC_LIMIT, _number(0, 1_000_000, 1, UnitOfPower.WATT)),
    (CONF_AC_LIMIT_ENTITY, _VALUE_ENTITY),
    (
        CONF_BATTERY_RELEASE_ENTITY,
        EntitySelector(
            EntitySelectorConfig(domain=["binary_sensor", "switch", "input_boolean"])
        ),
    ),
    (CONF_BATTERY_RELEASE_SOC, _number(1, 100, 1, PERCENTAGE)),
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
        CONF_PV_LIMIT_ENTITY,
        EntitySelector(
            EntitySelectorConfig(domain=["sensor", "number", "input_number"])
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


_SECTIONS = (
    (SECTION_GRID, _GRID),
    (SECTION_BATTERY, _BATTERY),
    (SECTION_ADVANCED, _ADVANCED),
)


def _schema(values: dict[str, Any]) -> vol.Schema:
    """Build the form; optional settings sit in collapsed sections.

    A section opens by itself when one of its settings is in use.
    """
    return vol.Schema(
        {
            **_fields(_BASIC, values),
            **{
                vol.Required(name): section(
                    vol.Schema(_fields(fields, values)),
                    {"collapsed": not any(values.get(key) for key, _ in fields)},
                )
                for name, fields in _SECTIONS
            },
        }
    )


def _flatten(user_input: dict[str, Any]) -> dict[str, Any]:
    """Store all settings on one level and drop empty values."""
    names = {name for name, _ in _SECTIONS}
    merged = {key: value for key, value in user_input.items() if key not in names}
    for name in names:
        merged.update(user_input.get(name) or {})
    return {key: value for key, value in merged.items() if value not in (None, "", [])}


def _check_energy_entity(hass: HomeAssistant, entity_id: str) -> str | None:
    """Return an error key if the entity cannot provide long-term statistics."""
    if (state := hass.states.get(entity_id)) is None:
        return "entity_not_found"
    if state.attributes.get(ATTR_STATE_CLASS) not in STATISTIC_STATE_CLASSES:
        return "no_statistics"
    return None


async def _async_check_open_meteo(hass: HomeAssistant) -> str | None:
    """Return why Open-Meteo does not answer for this location, or None."""
    today = dt_util.utcnow().date()
    try:
        await async_get_hourly(
            async_get_clientsession(hass),
            hass.config.latitude,
            hass.config.longitude,
            today,
            today,
        )
    except OpenMeteoError as err:
        _LOGGER.warning("Open-Meteo check failed: %s", err)
        return str(err)
    return None


async def _async_validate(
    hass: HomeAssistant, data: dict[str, Any], placeholders: dict[str, str]
) -> dict[str, str]:
    """Check the settings; fills placeholders for the error message."""
    errors = _validate(hass, data)
    if (
        not errors
        and data.get(CONF_OPEN_METEO)
        and (reason := await _async_check_open_meteo(hass))
    ):
        errors["base"] = "open_meteo_unreachable"
        placeholders["reason"] = reason
    return errors


def _validate(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    grid = [key for key in _GRID_KEYS if data.get(key)]
    has_consumption = bool(
        data.get(CONF_CONSUMPTION_ENTITY) or data.get(CONF_GRID_IMPORT_ENTITY)
    )
    if not data.get(CONF_PV_ENTITY) and not has_consumption:
        return {"base": "no_target"}
    for key in (CONF_PV_ENTITY, CONF_CONSUMPTION_ENTITY):
        if data.get(key) and (error := _check_energy_entity(hass, data[key])):
            errors[key] = error
    if error := _validate_grid(hass, data, grid):
        errors["base"] = error
    excluded = data.get(CONF_EXCLUDED_ENTITIES) or []
    if excluded and not has_consumption:
        errors["base"] = "excluded_without_consumption"
    elif any(_check_energy_entity(hass, entity) for entity in excluded):
        errors["base"] = "excluded_no_statistics"
    if error := _validate_battery(hass, data, has_consumption):
        errors["base"] = error
    limit_entity = data.get(CONF_PV_LIMIT_ENTITY)
    if (data.get(CONF_PV_LIMIT) or limit_entity) and not data.get(CONF_PV_ENTITY):
        errors["base"] = "limit_without_pv"
    elif limit_entity and (error := _check_power_entity(hass, limit_entity)):
        errors["base"] = error
    return errors


def _validate_grid(
    hass: HomeAssistant, data: dict[str, Any], grid: list[str]
) -> str | None:
    """Return an error key for the grid balance settings, or None."""
    if not grid:
        return None
    if data.get(CONF_CONSUMPTION_ENTITY):
        return "consumption_twice"
    if not data.get(CONF_GRID_IMPORT_ENTITY):
        return "grid_without_import"
    if not data.get(CONF_PV_ENTITY):
        return "grid_without_pv"
    if any(_check_energy_entity(hass, data[key]) for key in grid):
        return "grid_no_statistics"
    return None


def _validate_battery(
    hass: HomeAssistant, data: dict[str, Any], has_consumption: bool
) -> str | None:
    """Return an error key for the battery settings, or None."""
    if not (soc := data.get(CONF_BATTERY_SOC_ENTITY)):
        if any(data.get(key) for key in _BATTERY_KEYS):
            return "battery_without_soc"
        return None
    if not data.get(CONF_PV_ENTITY) or not has_consumption:
        return "battery_needs_forecasts"
    if _check_unit(hass, soc, (PERCENTAGE,), allow_none=False):
        return "battery_soc_invalid"
    capacity_entity = data.get(CONF_BATTERY_CAPACITY_ENTITY)
    if not capacity_entity and not data.get(CONF_BATTERY_CAPACITY):
        return "battery_without_capacity"
    if capacity_entity and _check_unit(
        hass, capacity_entity, EnergyConverter.VALID_UNITS
    ):
        return "battery_capacity_invalid"
    for key in (CONF_BATTERY_MIN_SOC_ENTITY, CONF_BATTERY_MAX_SOC_ENTITY):
        if (entity_id := data.get(key)) and _check_unit(hass, entity_id, (PERCENTAGE,)):
            return "battery_limit_invalid"
    if (entity_id := data.get(CONF_AC_LIMIT_ENTITY)) and _check_power_entity(
        hass, entity_id
    ):
        return "ac_limit_invalid"
    release = data.get(CONF_BATTERY_RELEASE_ENTITY)
    release_soc = data.get(CONF_BATTERY_RELEASE_SOC)
    if release and not release_soc:
        return "battery_release_incomplete"
    # Without the entity, the state is derived from charge and discharge.
    if (
        release_soc
        and not release
        and not (
            data.get(CONF_BATTERY_CHARGE_ENTITY)
            and data.get(CONF_BATTERY_DISCHARGE_ENTITY)
        )
    ):
        return "battery_release_incomplete"
    if release and hass.states.get(release) is None:
        return "battery_release_invalid"
    return None


def _check_unit(
    hass: HomeAssistant,
    entity_id: str,
    units: Any,
    *,
    allow_none: bool = True,
) -> bool:
    """Return True if the entity is missing or reports a unit not in units."""
    if (state := hass.states.get(entity_id)) is None:
        return True
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit is None:
        return not allow_none
    return unit not in units


def _check_power_entity(hass: HomeAssistant, entity_id: str) -> str | None:
    """Return an error key unless the entity reports a power (W, kW, ...).

    Entities without a unit (e.g. a plain input_number) count as watts.
    """
    if (state := hass.states.get(entity_id)) is None:
        return "limit_entity_not_found"
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit is not None and unit not in PowerConverter.VALID_UNITS:
        return "limit_entity_unit"
    return None


class AiEnergyForecastConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the energy sensors and the weather entity."""
        errors: dict[str, str] = {}
        placeholders = {"reason": ""}
        values: dict[str, Any] = {}
        if user_input is not None:
            values = _flatten(user_input)
            if not (errors := await _async_validate(self.hass, values, placeholders)):
                return self.async_create_entry(title=DEFAULT_TITLE, data=values)
        return self.async_show_form(
            step_id="user",
            data_schema=_schema(values),
            errors=errors,
            description_placeholders=placeholders,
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
        placeholders = {"reason": ""}
        values = dict(self.config_entry.options or self.config_entry.data)
        if user_input is not None:
            values = _flatten(user_input)
            if not (errors := await _async_validate(self.hass, values, placeholders)):
                return self.async_create_entry(data=values)
        return self.async_show_form(
            step_id="init",
            data_schema=_schema(values),
            errors=errors,
            description_placeholders=placeholders,
        )
