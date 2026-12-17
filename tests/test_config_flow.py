"""Tests of the config and options flow."""

from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ai_energy_forecast_engine.const import (
    CONF_CONSUMPTION_ENTITY,
    CONF_PV_ENTITY,
    CONF_WEATHER_ENTITY,
    DOMAIN,
)
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from .conftest import CONSUMPTION_ENTITY, PV_ENTITY

SETUP = "custom_components.ai_energy_forecast_engine.async_setup_entry"


async def test_user_flow(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "no_target"}

    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PV_ENTITY: PV_ENTITY, CONF_WEATHER_ENTITY: "weather.home"},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_PV_ENTITY: PV_ENTITY,
        CONF_WEATHER_ENTITY: "weather.home",
    }


async def test_options_flow_replaces_configuration(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_PV_ENTITY: PV_ENTITY})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "no_target"}

    with patch(SETUP, return_value=True):
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Options replace the data completely, so removing the PV sensor works.
    assert entry.options == {CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY}
