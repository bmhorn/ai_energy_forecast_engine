"""Tests of the consumption from the grid balance (meter at the grid connection)."""

from datetime import timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ai_energy_forecast_engine.const import (
    CONF_BATTERY_CHARGE_ENTITY,
    CONF_BATTERY_DISCHARGE_ENTITY,
    CONF_CONSUMPTION_ENTITY,
    CONF_GRID_EXPORT_ENTITY,
    CONF_GRID_IMPORT_ENTITY,
    CONF_PV_ENTITY,
    DOMAIN,
)
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

from .conftest import (
    BATTERY_CHARGE_ENTITY,
    BATTERY_DISCHARGE_ENTITY,
    CONSUMPTION_ENTITY,
    GRID_EXPORT_ENTITY,
    GRID_IMPORT_ENTITY,
    NOW,
    PV_ENTITY,
    add_energy_states,
    household_wh,
    synthetic_energy,
)

GRID = {
    CONF_PV_ENTITY: PV_ENTITY,
    CONF_GRID_IMPORT_ENTITY: GRID_IMPORT_ENTITY,
    CONF_GRID_EXPORT_ENTITY: GRID_EXPORT_ENTITY,
    CONF_BATTERY_CHARGE_ENTITY: BATTERY_CHARGE_ENTITY,
    CONF_BATTERY_DISCHARGE_ENTITY: BATTERY_DISCHARGE_ENTITY,
}
HISTORIES = (
    "custom_components.ai_energy_forecast_engine.coordinator."
    "ForecastCoordinator._async_energy_histories"
)


async def _setup(hass: HomeAssistant, data: dict) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Forecast", data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


@pytest.mark.usefixtures("berlin", "mock_energy_history")
async def test_balance_recovers_household_consumption(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    entry = await _setup(hass, GRID)
    coordinator = entry.runtime_data
    end = NOW.replace(minute=0)
    history = await coordinator._async_balance_history(
        coordinator.grid_balance, end - timedelta(days=3), end
    )
    assert len(history) == 3 * 24
    for hour, value in history.items():
        assert value == pytest.approx(household_wh(hour)), hour


@pytest.mark.usefixtures("berlin", "mock_energy_history")
async def test_grid_balance_forecast_matches_direct_meter(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    grid = await _setup(hass, GRID)
    direct = await _setup(
        hass,
        {CONF_PV_ENTITY: PV_ENTITY, CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY},
    )
    grid_data = grid.runtime_data.data
    direct_data = direct.runtime_data.data
    assert grid.runtime_data.targets["consumption"] == GRID_IMPORT_ENTITY
    assert grid_data.models["consumption"] == direct_data.models["consumption"]
    for hour, value in direct_data.hourly["consumption"].items():
        assert grid_data.hourly["consumption"][hour] == pytest.approx(value, abs=1)


@pytest.mark.usefixtures("berlin")
async def test_hours_with_missing_meter_are_skipped(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    gap = NOW.replace(minute=0) - timedelta(hours=5)

    async def _histories(self, entity_ids, start, end):
        end = min(end, dt_util.utcnow())
        result = {e: synthetic_energy(e, start, end) for e in entity_ids}
        if GRID_EXPORT_ENTITY in result:
            result[GRID_EXPORT_ENTITY].pop(gap, None)
        return result

    with patch(HISTORIES, _histories):
        entry = await _setup(hass, GRID)
        coordinator = entry.runtime_data
        history = await coordinator._async_balance_history(
            coordinator.grid_balance, gap - timedelta(hours=2), gap + timedelta(hours=2)
        )
    assert gap not in history
    assert len(history) == 3


@pytest.fixture
def energy_states(hass: HomeAssistant) -> None:
    add_energy_states(
        hass,
        PV_ENTITY,
        CONSUMPTION_ENTITY,
        GRID_IMPORT_ENTITY,
        GRID_EXPORT_ENTITY,
        BATTERY_CHARGE_ENTITY,
        BATTERY_DISCHARGE_ENTITY,
    )
    hass.states.async_set("sensor.no_statistics", "5", {"device_class": "energy"})


async def _configure(hass: HomeAssistant, basic: dict, grid: dict) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.ai_energy_forecast_engine.async_setup_entry",
        return_value=True,
    ):
        return await hass.config_entries.flow.async_configure(
            result["flow_id"], {**basic, "grid": grid, "battery": {}, "advanced": {}}
        )


@pytest.mark.usefixtures("energy_states")
async def test_config_flow_grid_balance(hass: HomeAssistant) -> None:
    grid = {key: value for key, value in GRID.items() if key != CONF_PV_ENTITY}
    result = await _configure(hass, {CONF_PV_ENTITY: PV_ENTITY}, grid)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == GRID


@pytest.mark.usefixtures("energy_states")
@pytest.mark.parametrize(
    ("basic", "grid", "error"),
    [
        (
            {CONF_PV_ENTITY: PV_ENTITY, CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY},
            {CONF_GRID_IMPORT_ENTITY: GRID_IMPORT_ENTITY},
            "consumption_twice",
        ),
        (
            {CONF_PV_ENTITY: PV_ENTITY},
            {CONF_GRID_EXPORT_ENTITY: GRID_EXPORT_ENTITY},
            "grid_without_import",
        ),
        ({}, {CONF_GRID_IMPORT_ENTITY: GRID_IMPORT_ENTITY}, "grid_without_pv"),
        (
            {CONF_PV_ENTITY: PV_ENTITY},
            {
                CONF_GRID_IMPORT_ENTITY: GRID_IMPORT_ENTITY,
                CONF_GRID_EXPORT_ENTITY: "sensor.no_statistics",
            },
            "grid_no_statistics",
        ),
    ],
)
async def test_config_flow_grid_errors(
    hass: HomeAssistant, basic: dict, grid: dict, error: str
) -> None:
    result = await _configure(hass, basic, grid)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
