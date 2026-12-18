"""Tests of the battery forecast."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.ai_energy_forecast_engine.battery import (
    BatterySettings,
    simulate,
)
from custom_components.ai_energy_forecast_engine.const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_CAPACITY_ENTITY,
    CONF_BATTERY_EFFICIENCY,
    CONF_BATTERY_MAX_SOC_ENTITY,
    CONF_BATTERY_MIN_SOC_ENTITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC_ENTITY,
    CONF_CONSUMPTION_ENTITY,
    CONF_PV_ENTITY,
    DOMAIN,
)
from custom_components.ai_energy_forecast_engine.coordinator import (
    ForecastCoordinator,
    energy_in_wh,
)
from homeassistant import config_entries
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from .conftest import CONSUMPTION_ENTITY, NOW, PV_ENTITY, add_energy_states

SOC = "sensor.battery_soc"
CAPACITY = "sensor.battery_capacity"
MIN_SOC = "number.battery_min_soc"
MAX_SOC = "number.battery_max_soc"
START = datetime(2026, 6, 15, 8, tzinfo=UTC)
HOURS = [START + timedelta(hours=i) for i in range(3)]


# ---------------------------------------------------------------------- #
# Simulation
# ---------------------------------------------------------------------- #


def test_charges_until_full() -> None:
    forecast = simulate(
        START,
        60,
        hours=HOURS,
        pv_wh=[3000] * 3,
        consumption_wh=[500] * 3,
        settings=BatterySettings(capacity_wh=10000, efficiency=1.0),
    )
    assert [round(h.soc, 1) for h in forecast.hours] == [85.0, 100.0, 100.0]
    # 1500 Wh of headroom are left after the first hour; 2500 Wh come per hour.
    assert forecast.full_at == START + timedelta(hours=1, minutes=36)
    assert forecast.hours[1].charge_wh == pytest.approx(1500)
    assert forecast.hours[1].grid_export_wh == pytest.approx(1000)
    assert forecast.hours[2].grid_export_wh == pytest.approx(2500)
    assert forecast.empty_at is None


def test_discharge_respects_reserve_power_and_efficiency() -> None:
    forecast = simulate(
        START,
        30,
        hours=HOURS[:1],
        pv_wh=[0],
        consumption_wh=[2000],
        settings=BatterySettings(
            capacity_wh=10000, min_soc=20, max_power_w=1000, efficiency=0.81
        ),
    )
    hour = forecast.hours[0]
    # 1000 Wh are stored above the reserve; 90 % of them reach the house.
    assert hour.discharge_wh == pytest.approx(900)
    assert hour.grid_import_wh == pytest.approx(1100)
    assert hour.soc == pytest.approx(20)
    assert forecast.empty_at == START + timedelta(minutes=54)


def test_starts_with_the_rest_of_the_current_hour() -> None:
    now = START + timedelta(minutes=30)
    forecast = simulate(
        now + timedelta(hours=1),
        50,
        hours=HOURS,
        pv_wh=[2000] * 3,
        consumption_wh=[0] * 3,
        settings=BatterySettings(capacity_wh=10000, efficiency=1.0),
    )
    # The first hour is over; only half of the second one is left.
    assert [h.start for h in forecast.hours] == HOURS[1:]
    assert forecast.hours[0].soc == pytest.approx(60)
    assert forecast.soc_at(HOURS[2] + timedelta(hours=1)) == pytest.approx(80)
    assert forecast.soc_at(START) is None


def test_full_and_empty_now() -> None:
    settings = BatterySettings(capacity_wh=10000, min_soc=10, max_soc=90)
    full = simulate(
        START, 95, hours=HOURS, pv_wh=[0] * 3, consumption_wh=[0] * 3, settings=settings
    )
    empty = simulate(
        START, 5, hours=HOURS, pv_wh=[0] * 3, consumption_wh=[0] * 3, settings=settings
    )
    assert full.full_at == START
    assert empty.empty_at == START


# ---------------------------------------------------------------------- #
# Configuration
# ---------------------------------------------------------------------- #


@pytest.fixture
def battery_states(hass: HomeAssistant) -> None:
    add_energy_states(hass, PV_ENTITY, CONSUMPTION_ENTITY)
    hass.states.async_set(SOC, "50", {"unit_of_measurement": "%"})
    hass.states.async_set(CAPACITY, "10", {"unit_of_measurement": "kWh"})
    hass.states.async_set(MIN_SOC, "10", {"unit_of_measurement": "%"})
    hass.states.async_set(MAX_SOC, "90", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.power", "5", {"unit_of_measurement": "W"})


BOTH = {CONF_PV_ENTITY: PV_ENTITY, CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY}


@pytest.mark.usefixtures("battery_states")
@pytest.mark.parametrize(
    ("basic", "battery", "error"),
    [
        (BOTH, {CONF_BATTERY_SOC_ENTITY: SOC, CONF_BATTERY_CAPACITY: 10}, None),
        (
            BOTH,
            {CONF_BATTERY_SOC_ENTITY: SOC, CONF_BATTERY_CAPACITY_ENTITY: CAPACITY},
            None,
        ),
        (BOTH, {CONF_BATTERY_CAPACITY: 10}, "battery_without_soc"),
        (
            {CONF_PV_ENTITY: PV_ENTITY},
            {CONF_BATTERY_SOC_ENTITY: SOC, CONF_BATTERY_CAPACITY: 10},
            "battery_needs_forecasts",
        ),
        (
            BOTH,
            {CONF_BATTERY_SOC_ENTITY: "sensor.power", CONF_BATTERY_CAPACITY: 10},
            "battery_soc_invalid",
        ),
        (BOTH, {CONF_BATTERY_SOC_ENTITY: SOC}, "battery_without_capacity"),
        (
            BOTH,
            {
                CONF_BATTERY_SOC_ENTITY: SOC,
                CONF_BATTERY_CAPACITY_ENTITY: "sensor.power",
            },
            "battery_capacity_invalid",
        ),
        (
            BOTH,
            {
                CONF_BATTERY_SOC_ENTITY: SOC,
                CONF_BATTERY_CAPACITY: 10,
                CONF_BATTERY_MAX_SOC_ENTITY: "sensor.power",
            },
            "battery_limit_invalid",
        ),
    ],
)
async def test_config_flow_battery(
    hass: HomeAssistant, basic: dict, battery: dict, error: str | None
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.ai_energy_forecast_engine.async_setup_entry",
        return_value=True,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {**basic, "grid": {}, "battery": battery, "advanced": {}},
        )
    if error is None:
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"] == {**basic, **battery}
    else:
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": error}


@pytest.mark.usefixtures("battery_states")
async def test_battery_settings_from_entities(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **BOTH,
            CONF_BATTERY_SOC_ENTITY: SOC,
            CONF_BATTERY_CAPACITY_ENTITY: CAPACITY,
            CONF_BATTERY_CAPACITY: 5,
            CONF_BATTERY_MIN_SOC_ENTITY: MIN_SOC,
            CONF_BATTERY_MAX_SOC_ENTITY: MAX_SOC,
            CONF_BATTERY_POWER: 3000,
            CONF_BATTERY_EFFICIENCY: 81,
        },
    )
    entry.add_to_hass(hass)
    coordinator = ForecastCoordinator(hass, entry)
    assert coordinator.battery_settings() == BatterySettings(
        capacity_wh=10000, min_soc=10, max_soc=90, max_power_w=3000, efficiency=0.81
    )

    # Fallbacks: fixed capacity, full range when the limits contradict.
    hass.states.async_set(CAPACITY, STATE_UNAVAILABLE)
    hass.states.async_set(MIN_SOC, "95", {"unit_of_measurement": "%"})
    settings = coordinator.battery_settings()
    assert settings is not None
    assert (settings.capacity_wh, settings.min_soc, settings.max_soc) == (5000, 0, 100)

    hass.config_entries.async_update_entry(
        entry, data={**BOTH, CONF_BATTERY_SOC_ENTITY: SOC}
    )
    assert coordinator.battery_settings() is None
    # Without the consumption there is nothing to simulate.
    hass.config_entries.async_update_entry(
        entry, data={CONF_PV_ENTITY: PV_ENTITY, CONF_BATTERY_SOC_ENTITY: SOC}
    )
    assert coordinator.battery_soc_entity is None


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [("2", "kWh", 2000), ("500", "Wh", 500), ("3", None, 3000), ("3", "%", None)],
)
def test_energy_in_wh(value: str, unit: str | None, expected: float | None) -> None:
    attributes = {"unit_of_measurement": unit} if unit else {}
    assert energy_in_wh(State("sensor.x", value, attributes)) == expected
    assert energy_in_wh(State("sensor.x", "nan", attributes)) is None


# ---------------------------------------------------------------------- #
# Sensors
# ---------------------------------------------------------------------- #


def _state(hass: HomeAssistant, entry: MockConfigEntry, key: str):
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_battery_{key}"
    )
    assert entity_id is not None, key
    return hass.states.get(entity_id)


@pytest.mark.usefixtures("berlin", "mock_energy_history", "battery_states")
async def test_battery_sensors(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    # A state of charge recorded before now gives today's measured values.
    freezer.move_to(NOW - timedelta(hours=3))
    hass.states.async_set(SOC, "40", {"unit_of_measurement": "%"})
    await async_wait_recording_done(hass)
    freezer.move_to(NOW)
    hass.states.async_set(SOC, "50", {"unit_of_measurement": "%"})

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **BOTH,
            CONF_BATTERY_SOC_ENTITY: SOC,
            CONF_BATTERY_CAPACITY_ENTITY: CAPACITY,
            CONF_BATTERY_MIN_SOC_ENTITY: MIN_SOC,
            CONF_BATTERY_MAX_SOC_ENTITY: MAX_SOC,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    main = _state(hass, entry, "soc_next_hour")
    assert 10 <= float(main.state) <= 90
    forecast = main.attributes["forecast"]
    # From the current hour (12:00 local) to the end of tomorrow.
    assert forecast[0]["start"] == "2026-06-15T12:00:00+02:00"
    assert len(forecast) == 36
    assert set(forecast[0]) == {
        "start",
        "soc",
        "charge_wh",
        "discharge_wh",
        "grid_import_wh",
        "grid_export_wh",
    }
    # The state 40 % was recorded at 09:20 local: hours 09, 10 and 11.
    assert main.attributes["actual"] == [
        {"start": f"2026-06-15T{h:02}:00:00+02:00", "soc": 40.0} for h in (9, 10, 11)
    ]
    # A sunny June day with a 10 kWh battery: full at noon, empty at night.
    assert _state(hass, entry, "full_at").state.startswith("2026-06-15")
    assert _state(hass, entry, "empty_at").state not in ("unknown", "unavailable")
    assert float(_state(hass, entry, "soc_end_of_day").state) >= 10
    assert float(_state(hass, entry, "grid_import_tomorrow").state) > 0
    assert float(_state(hass, entry, "grid_export_tomorrow").state) > 0
    for key in ("full_at", "empty_at", "soc_end_of_day", "grid_import_tomorrow"):
        assert "forecast" not in _state(hass, entry, key).attributes

    # The simulation follows the state of charge every few minutes.
    hass.states.async_set(SOC, STATE_UNAVAILABLE)
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _state(hass, entry, "soc_next_hour").state == STATE_UNAVAILABLE

    hass.states.async_set(SOC, "90", {"unit_of_measurement": "%"})
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert _state(hass, entry, "full_at").state == "2026-06-15T10:30:00+00:00"

    # A model update simulates again as well.
    hass.states.async_set(SOC, "10", {"unit_of_measurement": "%"})
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _state(hass, entry, "empty_at").state == "2026-06-15T10:30:00+00:00"


@pytest.mark.usefixtures("berlin", "mock_energy_history", "battery_states")
async def test_no_battery_sensors_without_soc(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    entry = MockConfigEntry(domain=DOMAIN, data=BOTH)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert not [e for e in entities if "_battery_" in e.unique_id]
