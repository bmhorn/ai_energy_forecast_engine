"""Tests of the battery forecast."""

from dataclasses import replace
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

from custom_components.ai_energy_forecast_engine import (
    coordinator as coordinator_module,
)
from custom_components.ai_energy_forecast_engine.battery import (
    BatterySettings,
    is_released,
    learn_battery,
    learn_direct_share,
    learn_idle_loss,
    learn_release,
    simulate,
    simulate_scenarios,
)
from custom_components.ai_energy_forecast_engine.const import (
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
    CONF_PV_ENTITY,
    DOMAIN,
)
from custom_components.ai_energy_forecast_engine.coordinator import (
    ForecastCoordinator,
    energy_in_wh,
)
from homeassistant import config_entries
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, STATE_UNAVAILABLE
from homeassistant.core import CoreState, HomeAssistant, State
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


def test_ac_limit_is_shared_by_pv_and_battery() -> None:
    settings = BatterySettings(capacity_wh=10000, efficiency=1.0, ac_limit_w=1200)
    forecast = simulate(
        START,
        50,
        hours=HOURS,
        pv_wh=[2000, 500, 5000],
        consumption_wh=[1500, 2000, 200],
        settings=settings,
    )
    first, second, third = forecast.hours
    # PV beyond the AC limit charges the battery while the house still imports.
    assert (first.charge_wh, first.grid_import_wh) == (800, 300)
    # PV already uses 500 W of the output, 700 W are left for the battery.
    assert (second.discharge_wh, second.grid_import_wh) == (700, 800)
    assert third.charge_wh == 4800

    full = simulate(
        START,
        100,
        hours=HOURS[:1],
        pv_wh=[2000],
        consumption_wh=[200],
        settings=settings,
    )
    # Only the free output can be exported, the rest is curtailed.
    assert full.hours[0].grid_export_wh == 1000


def test_discharge_waits_for_the_release() -> None:
    def run(soc: float, released: bool, pv: list[float]):
        return simulate(
            START,
            soc,
            hours=HOURS,
            pv_wh=pv,
            consumption_wh=[1000] * 3,
            settings=BatterySettings(
                capacity_wh=10000,
                min_soc=10,
                efficiency=1.0,
                release_soc=41,
                released=released,
            ),
        )

    # Locked below the threshold: everything comes from the grid.
    locked = run(26, False, [0, 0, 0])
    assert [h.soc for h in locked.hours] == [26, 26, 26]
    assert sum(h.grid_import_wh for h in locked.hours) == 3000
    assert locked.empty_at is None
    # Charged beyond the threshold, the battery is released.
    charged = run(26, False, [3000, 0, 0])
    assert [round(h.soc) for h in charged.hours] == [46, 36, 26]
    # A running cycle goes on below the threshold and ends at the minimum, ...
    running = run(26, True, [0, 0, 2000])
    assert [round(h.soc) for h in running.hours] == [16, 10, 20]
    assert running.empty_at is not None
    # ... after which the battery is locked again.
    ended = run(16, True, [0, 1500, 0])
    assert [round(h.soc) for h in ended.hours] == [10, 15, 15]


def test_simulate_scenarios() -> None:
    settings = BatterySettings(capacity_wh=10_000, min_soc=10, efficiency=1)
    hours = [START + timedelta(hours=i) for i in range(4)]

    def run(consumption: list[float], soc: float = 50):
        return simulate_scenarios(
            START,
            soc,
            hours=hours,
            scenarios=[([0] * 4, [wh] * 4) for wh in consumption],
            settings=settings,
        )

    # Too few past days to say anything about the range.
    assert run([1000] * 13) is None

    # 0, 100, ... 2000 Wh per hour: 11 of 21 use up the 4000 Wh in four hours.
    forecast = run([100.0 * i for i in range(21)])
    assert [hour.soc for hour in forecast.hours] == pytest.approx([40, 30, 20, 10])
    first, last = forecast.hours[0], forecast.hours[-1]
    assert first.low_soc < 35 < 45 < first.high_soc
    assert last.low_soc == pytest.approx(9)
    assert last.high_soc > 40
    assert forecast.empty_probability == pytest.approx(12 / 23)
    assert forecast.empty_at is None  # not likely enough for a time
    # Never full, but a few days are no proof that it cannot happen.
    assert forecast.full_at is None
    assert forecast.full_probability == pytest.approx(1 / 23)

    # Unlikely: a probability, but no time.
    unlikely = run([2000.0] * 5 + [100.0] * 15)
    assert unlikely.empty_at is None
    assert unlikely.empty_probability == pytest.approx(6 / 22)

    # 17 of 20 are empty after two hours.
    likely = run([2000.0] * 17 + [100.0] * 3)
    assert likely.empty_at == START + timedelta(hours=2)
    assert likely.empty_probability == pytest.approx(18 / 22)

    # Empty right now is certain.
    empty = run([500.0] * 20, soc=10)
    assert (empty.empty_at, empty.empty_probability) == (START, 1)


def _battery_history(cycles: int, capacity: float, loss: float):
    """Return hourly mean state of charge, charged and discharged energy."""
    mean_soc, charged, discharged = {}, {}, {}
    soc = 20.0
    for i in range(cycles * 24):
        hour = START + timedelta(hours=i)
        change = 10.0 if i % 24 < 6 else (-10.0 if 12 <= i % 24 < 18 else 0.0)
        mean_soc[hour] = soc + change / 2
        soc += change
        charged[hour] = max(0.0, change) / 100 * capacity / loss
        discharged[hour] = max(0.0, -change) / 100 * capacity * loss
    return mean_soc, charged, discharged


def test_learn_battery() -> None:
    learned = learn_battery(*_battery_history(12, 3600, 0.92))
    assert learned is not None
    assert learned.capacity_wh == pytest.approx(3600, rel=0.02)
    assert learned.efficiency == pytest.approx(0.92**2, rel=0.02)
    # Too few cycles, or meters without data.
    assert learn_battery(*_battery_history(2, 3600, 0.92)) is None
    assert learn_battery(_battery_history(12, 3600, 0.92)[0], {}, {}) is None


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
    hass.states.async_set("binary_sensor.discharge_cycle", "off")


RELEASE = "binary_sensor.discharge_cycle"
BASE = {CONF_BATTERY_SOC_ENTITY: SOC, CONF_BATTERY_CAPACITY: 10}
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
        (
            BOTH,
            {
                **BASE,
                CONF_AC_LIMIT_ENTITY: "sensor.power",
                CONF_BATTERY_RELEASE_ENTITY: RELEASE,
                CONF_BATTERY_RELEASE_SOC: 41,
            },
            None,
        ),
        (BOTH, {**BASE, CONF_AC_LIMIT_ENTITY: SOC}, "ac_limit_invalid"),
        (BOTH, {**BASE, CONF_BATTERY_RELEASE_SOC: 41}, "battery_release_incomplete"),
        (
            BOTH,
            {**BASE, CONF_BATTERY_RELEASE_ENTITY: RELEASE},
            "battery_release_incomplete",
        ),
        (
            BOTH,
            {
                **BASE,
                CONF_BATTERY_RELEASE_ENTITY: "binary_sensor.missing",
                CONF_BATTERY_RELEASE_SOC: 41,
            },
            "battery_release_invalid",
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
async def test_config_flow_release_soc_without_entity(hass: HomeAssistant) -> None:
    """The threshold alone is enough if charge and discharge are measured."""
    grid = {
        "grid_import_entity": "sensor.import",
        CONF_BATTERY_CHARGE_ENTITY: "sensor.charge",
        CONF_BATTERY_DISCHARGE_ENTITY: "sensor.discharge",
    }
    add_energy_states(hass, *grid.values())
    battery = {**BASE, CONF_BATTERY_RELEASE_SOC: 40}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.ai_energy_forecast_engine.async_setup_entry",
        return_value=True,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_PV_ENTITY: PV_ENTITY, "grid": grid, "battery": battery}
            | {"advanced": {}},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_BATTERY_RELEASE_SOC] == 40


def test_direct_share_and_idle_loss() -> None:
    """Part of the PV energy charges although the house could use it."""
    settings = BatterySettings(
        capacity_wh=10000, efficiency=1.0, direct_share=0.6, idle_loss_w=100
    )
    result = simulate(
        START,
        50,
        hours=[START + timedelta(hours=i) for i in range(2)],
        pv_wh=[1000, 0],
        consumption_wh=[1000, 0],
        settings=settings,
    )
    first, second = result.hours
    # 600 Wh directly, 400 Wh through the battery, nothing from the grid.
    assert (first.charge_wh, first.discharge_wh) == (400, 400)
    assert (first.grid_import_wh, first.grid_export_wh) == (0, 0)
    assert first.soc == pytest.approx(50)
    # The loss counts only at rest.
    assert second.soc == pytest.approx(49)

    # While the discharge is locked, the grid supplies the difference.
    locked = simulate(
        START,
        50,
        hours=[START],
        pv_wh=[1000],
        consumption_wh=[1000],
        settings=replace(settings, release_soc=60, released=False),
    ).hours[0]
    assert (locked.charge_wh, locked.grid_import_wh) == (400, 400)
    assert locked.soc == pytest.approx(54)


def test_learn_idle_loss() -> None:
    hours = [START + timedelta(hours=i) for i in range(20 * 24)]
    # 18 hours of rest a day at 0.25 % per hour, then charging.
    soc = {h: 50 - 0.25 * (i % 24) for i, h in enumerate(hours)}
    charged = {h: 0.0 if i % 24 < 18 else 100.0 for i, h in enumerate(hours)}
    idle = dict.fromkeys(hours, 0.0)
    assert learn_idle_loss(soc, charged, idle) == pytest.approx(0.25)
    # Too little rest, or hours without meter values.
    few = dict(list(soc.items())[:48])
    assert learn_idle_loss(few, charged, idle) is None
    assert learn_idle_loss(soc, {}, {}) is None
    # Gaps end a rest.
    gaps = {h: v for i, (h, v) in enumerate(soc.items()) if i % 4}
    assert learn_idle_loss(gaps, charged, idle) is None


def _release_history(threshold: float, days: int = 30):
    """Battery that charges by day, more on some days than on others."""
    soc, discharged = {}, {}
    level, released = 10.0, False
    for i in range(days * 24):
        hour = START + timedelta(hours=i)
        before = level
        if i % 24 < 8:
            level += 1 + (i // 24) % 4
        elif released:
            level = max(10.0, level - 5)
        released = level > 10 and (released or level >= threshold)
        soc[hour] = ((before + level) / 2, max(before, level))
        discharged[hour] = max(0.0, before - level) * 40
    # While the battery charges, PV covers the consumption.
    demand = {h: 0.0 if i % 24 < 8 else 200.0 for i, h in enumerate(soc)}
    return soc, discharged, demand


def test_learn_release() -> None:
    soc, discharged, demand = _release_history(41)
    assert learn_release(soc, discharged, demand, 10) == pytest.approx(41, abs=4)
    # Without demand, a battery at rest is not locked.
    assert learn_release(soc, discharged, {}, 10) is None
    assert learn_release({}, {}, {}, 10) is None
    # Discharges whenever there is demand.
    assert learn_release(*_release_history(0), 10) is None


def test_is_released() -> None:
    def run(*levels: tuple[float, float]) -> bool:
        hours = [START + timedelta(hours=i) for i in range(len(levels))]
        return is_released(
            {h: (soc, soc) for h, (soc, _) in zip(hours, levels, strict=True)},
            {h: wh for h, (_, wh) in zip(hours, levels, strict=True)},
            41,
            10,
        )

    assert run() is True
    assert run((30, 0)) is True  # nothing known, the usual discharge on demand
    assert run((10, 0), (30, 0)) is False
    assert run((10, 0), (41, 0), (30, 0)) is True
    assert run((10, 0), (30, 100), (25, 0)) is True
    assert run((10, 0), (41, 0), (30, 300), (10, 300)) is False


def test_learn_direct_share() -> None:
    hours = [START + timedelta(hours=i) for i in range(200)]
    soc = dict.fromkeys(hours, 50.0)
    idle = dict.fromkeys(hours, 0.0)
    meters = {
        "pv": dict.fromkeys(hours, 500.0),
        "consumption": dict.fromkeys(hours, 400.0),
        "exported": dict.fromkeys(hours, 20.0),
    }
    charged = dict.fromkeys(hours, 240.0)
    assert learn_direct_share(soc, charged, idle, **meters) == pytest.approx(0.6)
    # A full battery and hours with discharge tell nothing.
    assert learn_direct_share(charged, charged, idle, **meters) is None
    assert learn_direct_share(soc, charged, charged, **meters) is None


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


@pytest.mark.usefixtures("battery_states")
async def test_battery_settings_release_limit_and_learning(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **BOTH,
            **BASE,
            CONF_AC_LIMIT: 1200,
            CONF_AC_LIMIT_ENTITY: "number.ac_limit",
            CONF_BATTERY_RELEASE_ENTITY: RELEASE,
            CONF_BATTERY_RELEASE_SOC: 40,
        },
    )
    entry.add_to_hass(hass)
    coordinator = ForecastCoordinator(hass, entry)
    settings = coordinator.battery_settings()
    # The limit entity does not exist: the fixed value applies.
    assert settings.ac_limit_w == 1200
    assert (settings.release_soc, settings.released) == (41, False)
    hass.states.async_set("number.ac_limit", "0.8", {"unit_of_measurement": "kW"})
    hass.states.async_set(RELEASE, "on")
    settings = coordinator.battery_settings()
    assert settings.ac_limit_w == 800
    assert settings.released is True
    # An unavailable controller means the usual discharge on demand.
    hass.states.async_set(RELEASE, STATE_UNAVAILABLE)
    settings = coordinator.battery_settings()
    assert (settings.release_soc, settings.released) == (None, True)

    assert (settings.capacity_wh, settings.efficiency) == (10000, 0.9)
    coordinator.stored["battery"] = {"capacity_wh": 8000, "efficiency": 0.85}
    settings = coordinator.battery_settings()
    assert (settings.capacity_wh, settings.efficiency) == (8000, 0.85)
    assert (settings.direct_share, settings.idle_loss_w) == (1.0, 0.0)
    learned = {
        "capacity_wh": 8000,
        "efficiency": 0.85,
        "direct_share": 0.7,
        "idle_loss_percent_per_hour": 0.25,
    }
    for changes, expected in (
        ({}, (0.7, 20)),
        ({"direct_share": None}, (1.0, 0.0)),  # the loss alone makes it worse
        ({"idle_loss_percent_per_hour": 5}, (0.7, 0.0)),
    ):
        coordinator.stored["battery"] = learned | changes
        settings = coordinator.battery_settings()
        assert (settings.direct_share, settings.idle_loss_w) == expected
    # Without a valid entity, the state is derived from the battery meters.
    coordinator.stored["battery"] = learned | {"release_soc": 45}
    await coordinator._async_update_release(NOW)
    assert coordinator.battery_release() == (None, True)  # no meters
    hass.states.async_set(RELEASE, "off")
    assert coordinator.battery_release() == (41, False)
    # Implausible results are ignored.
    coordinator.stored["battery"] = {"capacity_wh": 800, "efficiency": 0.85}
    assert coordinator.battery_settings().capacity_wh == 10000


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
async def test_battery_range(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **BOTH,
            CONF_BATTERY_SOC_ENTITY: SOC,
            CONF_BATTERY_CAPACITY: 20,
            CONF_BATTERY_MIN_SOC_ENTITY: MIN_SOC,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    # Without enough past days there is only the single simulation.
    assert "low_soc" not in _state(hass, entry, "soc_next_hour").attributes
    assert "probability" not in _state(hass, entry, "empty_at").attributes

    coordinator: ForecastCoordinator = entry.runtime_data
    days = [f"2026-05-{day:02}" for day in range(1, 31)]
    coordinator.stored["metrics"]["pv"]["learned_peak_w"] = 1000
    coordinator.stored["past_days"] = {
        "pv": {"standard": {day: [[100, 100]] * 24 for day in days}},
        "consumption": {
            "standard": {
                day: [[300, 200 + 200 * (i % 2)]] * 24 for i, day in enumerate(days)
            }
        },
    }
    with patch.object(
        coordinator_module, "simulate_scenarios", wraps=simulate_scenarios
    ) as simulated:
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    # All battery sensors share one simulation.
    assert simulated.call_count == 1
    assert len(simulated.call_args.kwargs["scenarios"]) == 29

    main = _state(hass, entry, "soc_next_hour")
    assert main.attributes["low_soc"] < float(main.state) < main.attributes["high_soc"]
    assert {"low_soc", "high_soc"} <= set(main.attributes["forecast"][0])
    midnight = _state(hass, entry, "soc_end_of_day").attributes
    assert midnight["low_soc"] <= midnight["high_soc"]
    assert "forecast" not in midnight
    for key in ("full_at", "empty_at"):
        assert 0 < _state(hass, entry, key).attributes["probability"] <= 100


@pytest.mark.usefixtures("berlin", "mock_energy_history", "battery_states")
async def test_updates_once_the_battery_is_available_after_startup(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """At startup, the battery's integration may be ready after this one."""
    freezer.move_to(NOW)
    for entity_id in (SOC, CAPACITY, MIN_SOC, MAX_SOC):
        hass.states.async_set(entity_id, STATE_UNAVAILABLE)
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
    hass.set_state(CoreState.not_running)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, entry, "soc_next_hour").state == STATE_UNAVAILABLE
    entry.runtime_data.stored["battery"] = {"release_pending": True}

    hass.states.async_set(SOC, "50", {"unit_of_measurement": "%"})
    hass.states.async_set(CAPACITY, "10", {"unit_of_measurement": "kWh"})
    hass.states.async_set(MIN_SOC, "10", {"unit_of_measurement": "%"})
    hass.states.async_set(MAX_SOC, "90", {"unit_of_measurement": "%"})
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    assert 10 <= float(_state(hass, entry, "soc_next_hour").state) <= 90
    # Trained again with the minimum state of charge; there are no meters.
    assert entry.runtime_data.stored["battery"] is None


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
