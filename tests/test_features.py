"""Tests of the 0.2 features: large consumers, holidays, limits, repairs, storage."""

from collections.abc import Callable
from datetime import date, timedelta
from unittest.mock import patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ai_energy_forecast_engine.const import (
    CONF_CONSUMPTION_ENTITY,
    CONF_EXCLUDED_ENTITIES,
    CONF_PV_ENTITY,
    CONF_PV_LIMIT,
    CONF_PV_LIMIT_ENTITY,
    CONF_WORKDAY_ENTITY,
    DOMAIN,
)
from custom_components.ai_energy_forecast_engine.coordinator import (
    ForecastData,
    issue_id,
    local_day_bounds,
)
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from .conftest import (
    CONSUMPTION_ENTITY,
    NOW,
    PV_ENTITY,
    WALLBOX_ENTITY,
    WORKDAY_ENTITY,
    synthetic_energy,
)

HISTORY = (
    "custom_components.ai_energy_forecast_engine.coordinator."
    "ForecastCoordinator._async_energy_history"
)

pytestmark = pytest.mark.usefixtures("berlin", "mock_energy_history")

HOLIDAY = date(2026, 6, 16)  # a Tuesday, tomorrow from NOW


async def _setup(hass: HomeAssistant, data: dict) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Forecast", data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _local_hour_value(data: ForecastData, target: str, day: date, hour: int) -> float:
    start, _ = local_day_bounds(day)
    return data.hourly[target][dt_util.as_utc(start + timedelta(hours=hour))]


def _day_total(data: ForecastData, target: str, day: date) -> float:
    start, end = local_day_bounds(day)
    return data.energy_wh(target, start, end) or 0.0


async def test_large_consumers_are_excluded(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    plain = await _setup(hass, {CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY})
    excluded = await _setup(
        hass,
        {
            CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY,
            CONF_EXCLUDED_ENTITIES: [WALLBOX_ENTITY],
        },
    )
    today = NOW.date()
    # 19:00 local is the charging hour of the synthetic wallbox.
    with_car = _local_hour_value(plain.runtime_data.data, "consumption", today, 19)
    without_car = _local_hour_value(
        excluded.runtime_data.data, "consumption", today, 19
    )
    assert with_car > 10000
    assert without_car == pytest.approx(800, abs=50)


async def test_workday_sensor_marks_holidays(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    checked: list[date] = []

    async def check_date(call: ServiceCall) -> dict:
        day = call.data["check_date"]
        checked.append(day)
        return {WORKDAY_ENTITY: {"workday": day.weekday() < 5 and day != HOLIDAY}}

    hass.services.async_register(
        "workday", "check_date", check_date, supports_response=SupportsResponse.ONLY
    )
    plain = await _setup(hass, {CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY})
    holiday = await _setup(
        hass,
        {
            CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY,
            CONF_WORKDAY_ENTITY: WORKDAY_ENTITY,
        },
    )
    assert HOLIDAY in checked
    # Each day is checked once, the results are cached.
    assert len(checked) == len(set(checked))

    difference = _day_total(
        holiday.runtime_data.data, "consumption", HOLIDAY
    ) - _day_total(plain.runtime_data.data, "consumption", HOLIDAY)
    # Days off use 200 Wh more per hour in the synthetic data.
    assert difference == pytest.approx(24 * 200, rel=0.1)


async def test_pv_limit_caps_forecast(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    cap_pv: Callable[[float], None],
) -> None:
    freezer.move_to(NOW)
    cap_pv(2500)
    entry = await _setup(hass, {CONF_PV_ENTITY: PV_ENTITY, CONF_PV_LIMIT: 2500})
    data = entry.runtime_data.data
    assert max(data.hourly["pv"].values()) == pytest.approx(2500)
    assert data.metrics["pv"]["capped_hours"] > 0


async def test_changed_options_trigger_retraining(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    cap_pv: Callable[[float], None],
) -> None:
    freezer.move_to(NOW)
    cap_pv(2500)
    entry = await _setup(hass, {CONF_PV_ENTITY: PV_ENTITY})
    first = entry.runtime_data.data.trained_at

    freezer.tick(timedelta(minutes=5))
    hass.config_entries.async_update_entry(
        entry, options={CONF_PV_ENTITY: PV_ENTITY, CONF_PV_LIMIT: 2500}
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = entry.runtime_data
    assert coordinator.data.trained_at > first
    assert coordinator.stored["trained_config"]["pv_limit_wh"] == 2500
    assert max(coordinator.data.hourly["pv"].values()) == pytest.approx(2500)

    # A plain reload without changes keeps the trained model.
    freezer.tick(timedelta(minutes=5))
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.data.trained_at == coordinator.data.trained_at


async def test_repair_issue_without_history(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
) -> None:
    freezer.move_to(NOW)
    has_statistics = False

    async def _history(self, entity_id, start, end):
        if not has_statistics:
            return {}
        return synthetic_energy(entity_id, start, min(end, dt_util.utcnow()))

    with patch(HISTORY, _history):
        entry = await _setup(hass, {CONF_PV_ENTITY: PV_ENTITY})
        key = issue_id(entry.entry_id, "pv")
        issue = issue_registry.async_get_issue(DOMAIN, key)
        assert issue is not None
        assert issue.translation_placeholders["entity_id"] == PV_ENTITY

        # Once statistics exist, the next training removes the issue.
        has_statistics = True
        freezer.tick(timedelta(hours=1))
        await entry.runtime_data.async_refresh()
        assert issue_registry.async_get_issue(DOMAIN, key) is None

        # Removing the entry also removes any issue.
        has_statistics = False
        await entry.runtime_data.async_retrain()
        assert issue_registry.async_get_issue(DOMAIN, key) is not None
        await hass.config_entries.async_remove(entry.entry_id)
        assert issue_registry.async_get_issue(DOMAIN, key) is None


async def test_storage_migration_from_0_1(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict
) -> None:
    freezer.move_to(NOW)
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_PV_ENTITY: PV_ENTITY})
    old_trained = (NOW - timedelta(hours=1)).isoformat()
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}",
        "data": {
            "models": {
                "pv": {"kind": "profile", "target": "pv", "values": {}, "fallback": 1.0}
            },
            "metrics": {},
            "weather": {},
            "day_ahead": {},
            "accuracy": {"pv": {"date": "2026-06-14", "mae_wh": 1.0}},
            "trained_at": old_trained,
        },
    }
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = entry.runtime_data
    # The old accuracy cache is gone, and the model was retrained because it
    # does not record the configuration it was trained with.
    assert not coordinator.stored["accuracy"].get("pv")
    assert coordinator.stored["trained_at"] != old_trained
    assert coordinator.stored["trained_config"] == coordinator.training_config

    await hass.config_entries.async_unload(entry.entry_id)
    assert hass_storage[f"{DOMAIN}.{entry.entry_id}"]["minor_version"] == 3


async def test_pv_limit_entity(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    cap_pv: Callable[[float], None],
) -> None:
    """The entity's current value caps the forecast; kW is converted to W."""
    freezer.move_to(NOW)
    cap_pv(4000)
    hass.states.async_set("number.feed_in_limit", "1.5", {"unit_of_measurement": "kW"})
    entry = await _setup(
        hass,
        {
            CONF_PV_ENTITY: PV_ENTITY,
            CONF_PV_LIMIT: 4000,
            CONF_PV_LIMIT_ENTITY: "number.feed_in_limit",
        },
    )
    coordinator = entry.runtime_data
    assert max(coordinator.data.hourly["pv"].values()) == pytest.approx(1500)

    # Unavailable entity: the fixed limit is the fallback.
    hass.states.async_set("number.feed_in_limit", "unavailable")
    freezer.tick(timedelta(minutes=5))
    await coordinator.async_refresh()
    assert max(coordinator.data.hourly["pv"].values()) == pytest.approx(4000)
