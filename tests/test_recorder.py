"""Tests against the real recorder (no mocked history)."""

from datetime import UTC, datetime, timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.ai_energy_forecast_engine.const import (
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_CHARGE_ENTITY,
    CONF_BATTERY_DISCHARGE_ENTITY,
    CONF_BATTERY_MIN_SOC_ENTITY,
    CONF_BATTERY_RELEASE_SOC,
    CONF_BATTERY_SOC_ENTITY,
    CONF_CONSUMPTION_ENTITY,
    CONF_PV_ENTITY,
    CONF_PV_LIMIT_ENTITY,
    CONF_WEATHER_ENTITY,
    DOMAIN,
)
from custom_components.ai_energy_forecast_engine.coordinator import (
    ForecastCoordinator,
)
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from .conftest import PV_ENTITY

pytestmark = pytest.mark.usefixtures("berlin")

START = datetime(2026, 6, 10, 0, tzinfo=UTC)


def _coordinator(hass: HomeAssistant, data: dict) -> ForecastCoordinator:
    entry = MockConfigEntry(domain=DOMAIN, data=data)
    entry.add_to_hass(hass)
    return ForecastCoordinator(hass, entry)


async def test_energy_history_from_long_term_statistics(hass: HomeAssistant) -> None:
    kwh = [0.0, 0.5, 1.5, 1.5, 0.0, 2.0]  # hourly energy; 0.0 at index 4 is fine
    total = 0.0
    rows = []
    for index, value in enumerate(kwh):
        total += value
        rows.append(
            {"start": START + timedelta(hours=index), "state": total, "sum": total}
        )
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.NONE,
            "has_sum": True,
            "name": None,
            "source": "recorder",
            "statistic_id": PV_ENTITY,
            "unit_class": "energy",
            "unit_of_measurement": "kWh",
        },
        rows,
    )
    await async_wait_recording_done(hass)

    coordinator = _coordinator(hass, {CONF_PV_ENTITY: PV_ENTITY})
    history = await coordinator._async_energy_history(
        PV_ENTITY, START, START + timedelta(hours=len(kwh))
    )
    # Values come in Wh, keyed by UTC hour start. The first hour has no
    # predecessor in the range, so its change equals its own sum.
    assert history == {
        START + timedelta(hours=i): value * 1000 for i, value in enumerate(kwh)
    }


async def test_weather_history_from_recorder(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(START)
    hass.states.async_set(
        "weather.home",
        "sunny",
        {"cloud_coverage": 10, "temperature": 68, "temperature_unit": "°F"},
    )
    await async_wait_recording_done(hass)
    freezer.move_to(START + timedelta(hours=2, minutes=10))
    hass.states.async_set(
        "weather.home",
        "cloudy",
        {"cloud_coverage": 80, "temperature": 59, "temperature_unit": "°F"},
    )
    await async_wait_recording_done(hass)
    freezer.move_to(START + timedelta(hours=5))

    coordinator = _coordinator(
        hass, {CONF_PV_ENTITY: PV_ENTITY, CONF_WEATHER_ENTITY: "weather.home"}
    )
    await coordinator._async_setup()
    weather = await coordinator._async_weather_history(
        START, START + timedelta(hours=4)
    )
    assert weather[START][:2] == (pytest.approx(0.1), pytest.approx(20.0))
    assert weather[START + timedelta(hours=1)][:2] == (
        pytest.approx(0.1),
        pytest.approx(20.0),
    )
    # The change at 02:10 counts for the hour 02:00 (middle of the hour).
    assert weather[START + timedelta(hours=2)][:2] == (
        pytest.approx(0.8),
        pytest.approx(15.0),
    )
    assert weather[START + timedelta(hours=3)][:2] == (
        pytest.approx(0.8),
        pytest.approx(15.0),
    )


async def test_power_history_from_statistics_and_states(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Hourly limits come from long-term means, gaps from the state history."""
    async_import_statistics(
        hass,
        {
            "mean_type": StatisticMeanType.ARITHMETIC,
            "has_sum": False,
            "name": None,
            "source": "recorder",
            "statistic_id": "sensor.feed_in_limit",
            "unit_class": "power",
            "unit_of_measurement": "kW",
        },
        [
            {"start": START, "mean": 3.0, "min": 3.0, "max": 3.0},
            {"start": START + timedelta(hours=1), "mean": 2.5, "min": 2.0, "max": 3.0},
        ],
    )
    freezer.move_to(START + timedelta(hours=2, minutes=5))
    hass.states.async_set("sensor.feed_in_limit", "1200", {"unit_of_measurement": "W"})
    await async_wait_recording_done(hass)
    freezer.move_to(START + timedelta(hours=5))

    coordinator = _coordinator(
        hass,
        {CONF_PV_ENTITY: PV_ENTITY, CONF_PV_LIMIT_ENTITY: "sensor.feed_in_limit"},
    )
    history = await coordinator._async_power_history(
        "sensor.feed_in_limit", START, START + timedelta(hours=4)
    )
    assert history[START] == pytest.approx(3000)
    assert history[START + timedelta(hours=1)] == pytest.approx(2500)
    assert history[START + timedelta(hours=2)] == pytest.approx(1200)
    assert history[START + timedelta(hours=3)] == pytest.approx(1200)


async def test_battery_is_learned_from_statistics(hass: HomeAssistant) -> None:
    """Capacity and efficiency come from the recorded state of charge."""
    soc_rows, charge_rows, discharge_rows = [], [], []
    soc, charged, discharged = 20.0, 0.0, 0.0
    for i in range(12 * 24):
        change = 10.0 if i % 24 < 6 else (-10.0 if 12 <= i % 24 < 18 else 0.0)
        start = START + timedelta(hours=i)
        mean = soc + change / 2
        soc_rows.append({"start": start, "mean": mean, "min": mean, "max": mean})
        soc += change
        charged += max(0.0, change) * 0.04
        discharged += max(0.0, -change) * 0.034
        charge_rows.append({"start": start, "state": charged, "sum": charged})
        discharge_rows.append({"start": start, "state": discharged, "sum": discharged})
    for entity_id, rows, unit in (
        ("sensor.soc", soc_rows, "%"),
        ("sensor.charge", charge_rows, "kWh"),
        ("sensor.discharge", discharge_rows, "kWh"),
    ):
        is_soc = unit == "%"
        async_import_statistics(
            hass,
            {
                "mean_type": StatisticMeanType.ARITHMETIC
                if is_soc
                else StatisticMeanType.NONE,
                "has_sum": not is_soc,
                "name": None,
                "source": "recorder",
                "statistic_id": entity_id,
                "unit_class": "unitless" if is_soc else "energy",
                "unit_of_measurement": unit,
            },
            rows,
        )
    await async_wait_recording_done(hass)

    data = {
        CONF_PV_ENTITY: PV_ENTITY,
        CONF_CONSUMPTION_ENTITY: "sensor.house",
        CONF_BATTERY_SOC_ENTITY: "sensor.soc",
        CONF_BATTERY_CAPACITY: 4,
    }
    end = START + timedelta(days=12)
    assert await _coordinator(hass, data)._async_learn_battery(START, end, {}) is None
    data |= {
        CONF_BATTERY_CHARGE_ENTITY: "sensor.charge",
        CONF_BATTERY_DISCHARGE_ENTITY: "sensor.discharge",
    }
    learned = await _coordinator(hass, data)._async_learn_battery(START, end, {})
    assert learned["capacity_wh"] == pytest.approx(3688, rel=0.02)
    assert learned["efficiency"] == pytest.approx(0.85, abs=0.02)
    # A rest of six hours a day is not long enough in total; no PV data at all.
    assert learned["idle_loss_percent_per_hour"] == pytest.approx(0, abs=0.01)
    assert learned["direct_share"] is None
    # Always discharged on demand.
    assert learned["release_soc"] is None

    # Charged to 80 % in the morning, empty at the minimum in the evening.
    data[CONF_BATTERY_MIN_SOC_ENTITY] = "number.min_soc"
    hass.states.async_set("number.min_soc", "20")
    coordinator = _coordinator(hass, data)
    coordinator.stored["battery"] = learned | {"release_soc": 60}
    for hour, released in ((10, True), (23, False)):
        await coordinator._async_update_release(end - timedelta(hours=24 - hour))
        assert coordinator.battery_release() == (60, released), hour
    # A configured threshold needs no entity and takes precedence: above 64 %.
    data[CONF_BATTERY_RELEASE_SOC] = 64
    coordinator = _coordinator(hass, data)
    coordinator.stored["battery"] = learned | {"release_soc": 60}
    for hour, released in ((10, True), (23, False)):
        await coordinator._async_update_release(end - timedelta(hours=24 - hour))
        assert coordinator.battery_release() == (65, released), hour

    # At startup the minimum may not be available yet: nothing is learned from
    # a wrong one, and the training is repeated once it is known.
    hass.states.async_set("number.min_soc", STATE_UNAVAILABLE)
    assert coordinator.battery_release() == (None, True)
    learned = await coordinator._async_learn_battery(START, end, {})
    assert (learned["release_soc"], learned["release_pending"]) == (None, True)
    coordinator.stored |= {
        "battery": learned,
        "models": {key: {"kind": "profile"} for key in coordinator.targets},
        "trained_config": coordinator.training_config,
        "trained_at": end.isoformat(),
    }
    assert not coordinator._needs_training(end)
    hass.states.async_set("number.min_soc", "20")
    assert coordinator.battery_release() == (65, False)
    assert coordinator._needs_training(end)
    learned = await coordinator._async_learn_battery(START, end, {})
    assert learned["release_pending"] is False
