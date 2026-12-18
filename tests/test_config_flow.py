"""Tests of the config and options flow."""

from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ai_energy_forecast_engine.const import (
    CONF_CONSUMPTION_ENTITY,
    CONF_EXCLUDED_ENTITIES,
    CONF_PV_ENTITY,
    CONF_PV_LIMIT,
    CONF_PV_LIMIT_ENTITY,
    CONF_WEATHER_ENTITY,
    CONF_WORKDAY_ENTITY,
    DOMAIN,
)
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import (
    CONSUMPTION_ENTITY,
    PV_ENTITY,
    WALLBOX_ENTITY,
    WORKDAY_ENTITY,
    add_energy_states,
)

SETUP = "custom_components.ai_energy_forecast_engine.async_setup_entry"


@pytest.fixture(autouse=True)
def energy_states(hass: HomeAssistant) -> None:
    add_energy_states(hass, PV_ENTITY, CONSUMPTION_ENTITY, WALLBOX_ENTITY)
    hass.states.async_set("sensor.power_no_statistics", "5", {"device_class": "energy"})
    hass.states.async_set("number.limit_percent", "70", {"unit_of_measurement": "%"})
    hass.states.async_set("number.limit_kw", "5", {"unit_of_measurement": "kW"})


async def _start(hass: HomeAssistant) -> str:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return result["flow_id"]


async def test_user_flow(hass: HomeAssistant) -> None:
    flow_id = await _start(hass)
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            flow_id,
            {
                CONF_PV_ENTITY: PV_ENTITY,
                CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY,
                CONF_WEATHER_ENTITY: "weather.home",
                "grid": {},
                "battery": {},
                "advanced": {
                    CONF_PV_LIMIT: 7000,
                    CONF_PV_LIMIT_ENTITY: "number.limit_kw",
                    CONF_EXCLUDED_ENTITIES: [WALLBOX_ENTITY],
                    CONF_WORKDAY_ENTITY: WORKDAY_ENTITY,
                },
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Advanced settings are stored on the same level as the basic ones.
    assert result["data"] == {
        CONF_PV_ENTITY: PV_ENTITY,
        CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY,
        CONF_WEATHER_ENTITY: "weather.home",
        CONF_PV_LIMIT: 7000,
        CONF_PV_LIMIT_ENTITY: "number.limit_kw",
        CONF_EXCLUDED_ENTITIES: [WALLBOX_ENTITY],
        CONF_WORKDAY_ENTITY: WORKDAY_ENTITY,
    }


@pytest.mark.parametrize(
    ("user_input", "errors"),
    [
        ({}, {"base": "no_target"}),
        ({CONF_PV_ENTITY: "sensor.missing"}, {CONF_PV_ENTITY: "entity_not_found"}),
        (
            {CONF_CONSUMPTION_ENTITY: "sensor.power_no_statistics"},
            {CONF_CONSUMPTION_ENTITY: "no_statistics"},
        ),
        (
            {
                CONF_PV_ENTITY: PV_ENTITY,
                "advanced": {CONF_EXCLUDED_ENTITIES: [WALLBOX_ENTITY]},
            },
            {"base": "excluded_without_consumption"},
        ),
        (
            {
                CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY,
                "advanced": {CONF_EXCLUDED_ENTITIES: ["sensor.power_no_statistics"]},
            },
            {"base": "excluded_no_statistics"},
        ),
        (
            {
                CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY,
                "advanced": {CONF_PV_LIMIT: 5000},
            },
            {"base": "limit_without_pv"},
        ),
        (
            {
                CONF_PV_ENTITY: PV_ENTITY,
                "advanced": {CONF_PV_LIMIT_ENTITY: "number.missing"},
            },
            {"base": "limit_entity_not_found"},
        ),
        (
            {
                CONF_PV_ENTITY: PV_ENTITY,
                "advanced": {CONF_PV_LIMIT_ENTITY: "number.limit_percent"},
            },
            {"base": "limit_entity_unit"},
        ),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant, user_input: dict, errors: dict
) -> None:
    flow_id = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {"grid": {}, "battery": {}, "advanced": {}, **user_input}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors


async def test_options_flow_replaces_configuration(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_PV_ENTITY: PV_ENTITY, CONF_PV_LIMIT: 7000}
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"grid": {}, "battery": {}, "advanced": {}}
    )
    assert result["errors"] == {"base": "no_target"}

    with patch(SETUP, return_value=True):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY,
                "grid": {},
                "battery": {},
                "advanced": {CONF_WORKDAY_ENTITY: WORKDAY_ENTITY},
            },
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Options replace the data completely, so removing settings works.
    assert entry.options == {
        CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY,
        CONF_WORKDAY_ENTITY: WORKDAY_ENTITY,
    }
