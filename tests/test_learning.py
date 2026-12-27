"""Tests of what the integration learns: limits, corrections, model choice."""

from collections.abc import Callable
from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.ai_energy_forecast_engine.const import (
    CONF_OPEN_METEO,
    CONF_PV_ENTITY,
    CONF_PV_LIMIT,
    CONF_PV_LIMIT_ENTITY,
    DOMAIN,
)
from custom_components.ai_energy_forecast_engine.coordinator import pv_limit_issue_id
from custom_components.ai_energy_forecast_engine.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.ai_energy_forecast_engine.open_meteo import OPEN_METEO_URL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir

from .conftest import NOW, PV_ENTITY, pv_wh

pytestmark = pytest.mark.usefixtures("berlin", "mock_energy_history")

LIMIT = "number.ac_output_limit"


async def _setup(hass: HomeAssistant, data: dict) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="Forecast", data={CONF_PV_ENTITY: PV_ENTITY, **data}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_refuted_starting_value_is_replaced(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
) -> None:
    freezer.move_to(NOW)
    entry = await _setup(hass, {CONF_PV_LIMIT: 1200})
    coordinator = entry.runtime_data
    metrics = coordinator.data.metrics["pv"]
    assert metrics["limit_exceeded"] is True
    assert coordinator.current_pv_limit_wh() == pytest.approx(
        metrics["learned_peak_w"] * 1.15
    )
    assert max(coordinator.data.hourly["pv"].values()) > 4000
    # A starting value may be wrong; there is nothing to repair.
    issue = pv_limit_issue_id(entry.entry_id)
    assert issue_registry.async_get_issue(DOMAIN, issue) is None


async def test_refuted_limit_entity_raises_an_issue(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
    cap_pv: Callable[[float], None],
) -> None:
    freezer.move_to(NOW)
    hass.states.async_set(LIMIT, "1200", {"unit_of_measurement": "W"})
    # The recorder has no history of the entity; the fixed value fills in.
    entry = await _setup(hass, {CONF_PV_LIMIT: 1200, CONF_PV_LIMIT_ENTITY: LIMIT})
    issue = pv_limit_issue_id(entry.entry_id)
    found = issue_registry.async_get_issue(DOMAIN, issue)
    assert found is not None
    assert found.translation_placeholders["entity_id"] == LIMIT

    # Once the production stays below the limit, the issue disappears.
    cap_pv(1200)
    await entry.runtime_data.async_retrain()
    assert issue_registry.async_get_issue(DOMAIN, issue) is None
    assert entry.runtime_data.current_pv_limit_wh() == 1200


async def test_today_uses_measured_energy(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    freezer.move_to(NOW)
    entry = await _setup(hass, {})
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_pv_today"
    )
    monkeypatch.setattr("tests.conftest.pv_wh", lambda hour: pv_wh(hour) / 2)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    data = entry.runtime_data.data
    current = NOW.replace(minute=0)
    rest = sum(
        value
        for hour, value in data.hourly["pv"].items()
        if current <= hour < current + timedelta(hours=12)
    )
    measured = sum(data.actual["pv"].values())
    assert float(state.state) == pytest.approx((measured + rest) / 1000, abs=0.01)


async def test_intraday_correction(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    freezer.move_to(NOW)
    entry = await _setup(hass, {})
    coordinator = entry.runtime_data
    before = dict(coordinator.data.hourly["pv"])
    assert coordinator.data.intraday_factor == pytest.approx(1, abs=0.1)

    # Today turns out to be dull: only half of the usual energy.
    monkeypatch.setattr("tests.conftest.pv_wh", lambda hour: pv_wh(hour) / 2)
    await coordinator.async_refresh()
    data = coordinator.data
    assert 0.5 < data.intraday_factor < 0.65
    current = NOW.replace(minute=0)
    # Only the rest of today is scaled, neither the past nor tomorrow.
    ratios = {
        hour: data.hourly["pv"][hour] / value for hour, value in before.items() if value
    }
    assert ratios[current - timedelta(hours=1)] == pytest.approx(1)
    assert ratios[current + timedelta(hours=1)] < 0.65
    assert ratios[current + timedelta(days=1)] == pytest.approx(1)


async def test_radiation_model_takes_over_after_proving_itself(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    freezer.move_to(NOW)
    start = NOW.replace(hour=0, minute=0) - timedelta(days=61)
    hours = [start + timedelta(hours=i) for i in range(65 * 24)]
    production = [pv_wh(hour - timedelta(hours=1)) for hour in hours]
    aioclient_mock.get(
        OPEN_METEO_URL,
        json={
            "hourly": {
                "time": [int(hour.timestamp()) for hour in hours],
                "cloud_cover": [50] * len(hours),
                "temperature_2m": [10] * len(hours),
                "direct_normal_irradiance": [value / 10 for value in production],
                "diffuse_radiation": [value / 20 for value in production],
            }
        },
    )
    entry = await _setup(hass, {CONF_OPEN_METEO: True})
    coordinator = entry.runtime_data
    assert coordinator.data.models["pv"] == "ridge"
    assert set(coordinator.stored["day_ahead"]["2026-06-16"]) == {
        "pv",
        "pv:standard",
        "pv:profile",
        "pv:radiation",
    }

    def evaluated(days: int, mae: float) -> dict:
        return {
            (NOW.date() - timedelta(days=i)).isoformat(): {
                "date": (NOW.date() - timedelta(days=i)).isoformat(),
                "mae_wh": mae,
            }
            for i in range(1, days + 1)
        }

    accuracy = coordinator.stored["accuracy"]
    backtest = coordinator.stored["metrics"]["pv"]
    backtest["backtest_mae_standard_wh"] = 100
    for backtest_mae, expected in ((90, "radiation"), (110, "ridge")):
        backtest["backtest_mae_radiation_wh"] = backtest_mae
        await coordinator.async_refresh()
        assert coordinator.data.models["pv"] == expected
    # Enough real forecasts outweigh the backtest.
    for days, radiation_mae, expected in (
        (13, 50, "ridge"),  # better, but not for long enough
        (14, 150, "ridge"),  # long enough, but worse
        (14, 50, "radiation"),
    ):
        accuracy["pv:standard"] = evaluated(days, 100)
        accuracy["pv:radiation"] = evaluated(days, radiation_mae)
        await coordinator.async_refresh()
        assert coordinator.data.models["pv"] == expected, (days, radiation_mae)

    # The forecast comes with the learned range of the active model.
    metrics = coordinator.stored["metrics"]["pv"]
    assert set(metrics["ranges"]) == {"radiation", "standard"}
    metrics["ranges"]["radiation"] = {"day": [0.5, 2], "hour": [0.4, 3], "peak": 5000}
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    for key in ("today", "tomorrow"):
        state = hass.states.get(
            registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_pv_{key}")
        )
        attributes = state.attributes
        assert attributes["low_kwh"] < float(state.state) < attributes["high_kwh"]
        assert all(
            h["low_wh"] <= h["energy_wh"] <= h["high_wh"]
            for h in attributes["forecast"]
        )
        measured = sum(h["energy_wh"] for h in attributes.get("actual", [])) / 1000
        assert attributes["low_kwh"] > measured
    metrics["ranges"].clear()
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert "low_kwh" not in hass.states.get(state.entity_id).attributes

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["radiation_comparison"] == {
        "days": 14,
        "radiation_mae_wh": 50,
        "standard_mae_wh": 100,
    }
    assert diagnostics["active_models"] == {"pv": "radiation"}

    # Without radiation in the weather, the cloud model steps in.
    aioclient_mock.clear_requests()
    aioclient_mock.get(OPEN_METEO_URL, status=503)
    coordinator.stored["weather"].clear()
    await coordinator.async_refresh()
    assert coordinator.data.models["pv"] == "ridge"
