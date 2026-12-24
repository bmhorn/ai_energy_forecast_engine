"""Tests of setup, sensors, energy platform, services and diagnostics."""

from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
)

from custom_components.ai_energy_forecast_engine.const import (
    CARD_URL,
    CONF_PV_ENTITY,
    CONF_WEATHER_ENTITY,
    DOMAIN,
    SERVICE_RETRAIN,
)
from custom_components.ai_energy_forecast_engine.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.ai_energy_forecast_engine.energy import (
    async_get_solar_forecast,
)
from custom_components.ai_energy_forecast_engine.model import predict
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_integration
from homeassistant.setup import async_setup_component
from homeassistant.util.unit_system import (
    METRIC_SYSTEM,
    US_CUSTOMARY_SYSTEM,
    UnitSystem,
)

from .conftest import NOW, PV_ENTITY

pytestmark = pytest.mark.usefixtures("berlin", "mock_energy_history")


def _state(hass: HomeAssistant, entry: MockConfigEntry, key: str):
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{key}"
    )
    assert entity_id is not None, key
    return hass.states.get(entity_id)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_setup_creates_sensors(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    entities = er.async_entries_for_config_entry(entity_registry, config_entry.entry_id)
    assert len(entities) == 18

    today = _state(hass, config_entry, "pv_today")
    assert float(today.state) > 10
    # Measured until now, forecast for the rest of the day.
    measured = {h["start"]: h["energy_wh"] for h in today.attributes["actual"]}
    assert float(today.state) == pytest.approx(
        sum(
            measured.get(h["start"], h["energy_wh"])
            for h in today.attributes["forecast"]
        )
        / 1000,
        abs=0.002,
    )
    assert today.attributes["unit_of_measurement"] == "kWh"
    assert len(today.attributes["forecast"]) == 24
    # Measured values of the finished hours of today (00:00-12:00 local).
    actual = today.attributes["actual"]
    assert len(actual) == 12
    assert actual[0]["start"] == "2026-06-15T00:00:00+02:00"
    assert actual[-1]["start"] == "2026-06-15T11:00:00+02:00"
    assert "actual" not in _state(hass, config_entry, "pv_tomorrow").attributes
    # The synthetic history has 60 clean days, so the ridge model wins.
    assert today.attributes["model"] == "ridge"

    for entity in entities:
        state = hass.states.get(entity.entity_id)
        if entity.unique_id.endswith(
            ("error_yesterday", "error_yesterday_percent", "deviation_yesterday")
        ) or entity.unique_id.endswith("_skill"):
            # No day-ahead forecast was stored yet.
            assert state.state == "unknown"
        else:
            assert state.state not in ("unknown", "unavailable"), entity.entity_id

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_energy_dashboard_forecast(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, config_entry: MockConfigEntry
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, config_entry)

    forecast = await async_get_solar_forecast(hass, config_entry.entry_id)
    assert forecast is not None
    assert len(forecast["wh_hours"]) == 48
    assert max(forecast["wh_hours"].values()) > 1000
    assert await async_get_solar_forecast(hass, "unknown") is None


async def test_accuracy_after_a_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, config_entry: MockConfigEntry
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data
    assert coordinator.data.accuracy == {"pv": None, "consumption": None}

    # Two days later the forecast issued for "tomorrow" can be evaluated.
    for _ in range(2 * 24):
        freezer.tick(timedelta(hours=1))
        await coordinator.async_refresh()

    for target in ("pv", "consumption"):
        accuracy = coordinator.data.accuracy[target]
        assert accuracy is not None, target
        assert accuracy["date"] == "2026-06-16"
        assert accuracy["mae_wh"] >= 0
        assert accuracy["actual_kwh"] > 0
        assert accuracy["wape_percent"] is not None

    state = _state(hass, config_entry, "pv_error_yesterday")
    assert float(state.state) == coordinator.data.accuracy["pv"]["mae_wh"]
    assert state.attributes["history"] == [coordinator.data.accuracy["pv"]]
    state = _state(hass, config_entry, "pv_error_yesterday_percent")
    assert float(state.state) == coordinator.data.accuracy["pv"]["wape_percent"]
    state = _state(hass, config_entry, "pv_deviation_yesterday")
    assert float(state.state) == coordinator.data.accuracy["pv"]["deviation_percent"]
    # Regression and baseline were recorded for the same day.
    state = _state(hass, config_entry, "pv_skill")
    assert state.attributes["days"] == 1
    assert float(state.state) > 0


async def test_accuracy_history_from_stored_forecasts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, config_entry: MockConfigEntry
) -> None:
    """Days with a stored day-ahead forecast are evaluated at once."""
    freezer.move_to(NOW)
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data
    tomorrow = coordinator.stored["day_ahead"]["2026-06-16"]
    # Pretend the same forecast was issued for the last four days.
    for day in ("2026-06-11", "2026-06-12", "2026-06-13", "2026-06-14"):
        shift = timedelta(days=(date(2026, 6, 16) - date.fromisoformat(day)).days)
        coordinator.stored["day_ahead"][day] = {
            target: {
                (datetime.fromisoformat(hour) - shift).isoformat(): value
                for hour, value in values.items()
            }
            for target, values in tomorrow.items()
        }
    # A day already found to lack measurements is not evaluated again.
    coordinator.stored["accuracy"]["pv"]["2026-06-11"] = None
    await coordinator.async_refresh()

    history = coordinator.data.accuracy_history["pv"]
    assert [r["date"] for r in history] == ["2026-06-12", "2026-06-13", "2026-06-14"]
    assert coordinator.data.accuracy["pv"] == history[-1]
    state = _state(hass, config_entry, "pv_error_yesterday")
    assert state.attributes["history"] == history
    # Evaluated days are kept, not recomputed.
    with patch.object(coordinator, "_async_target_history", side_effect=AssertionError):
        await coordinator.async_refresh()
    assert coordinator.data.accuracy_history["pv"] == history

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    assert diagnostics["accuracy_days"] == {"pv": 3, "consumption": 4}

    # A month later all of them are dropped.
    freezer.tick(timedelta(days=40))
    coordinator.stored["day_ahead"].clear()
    await coordinator.async_refresh()
    assert coordinator.data.accuracy_history["pv"] == []
    assert coordinator.stored["accuracy"]["pv"] == {}


async def test_retrain_service(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, config_entry: MockConfigEntry
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, config_entry)
    first = config_entry.runtime_data.data.trained_at

    freezer.tick(timedelta(minutes=5))
    await hass.services.async_call(DOMAIN, SERVICE_RETRAIN, blocking=True)
    assert config_entry.runtime_data.data.trained_at > first


@pytest.mark.parametrize(
    ("unit_system", "unit_attribute", "forecast_temp", "current_temp"),
    [
        (METRIC_SYSTEM, "°C", 12.0, 11.0),
        (METRIC_SYSTEM, "°F", 53.6, 51.8),  # entity overrides the unit
        (US_CUSTOMARY_SYSTEM, "°F", 53.6, 51.8),
        (US_CUSTOMARY_SYSTEM, None, 53.6, 51.8),  # unit from the unit system
    ],
)
async def test_weather_forecast_is_used(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    unit_system: UnitSystem,
    unit_attribute: str | None,
    forecast_temp: float,
    current_temp: float,
) -> None:
    """Temperatures in any unit end up as °C (12 °C forecast, 11 °C now)."""
    freezer.move_to(NOW)
    hass.config.units = unit_system
    calls: list[ServiceCall] = []

    async def get_forecasts(call: ServiceCall) -> dict:
        calls.append(call)
        start = NOW.replace(minute=0)
        return {
            "weather.home": {
                "forecast": [
                    {
                        "datetime": (start + timedelta(hours=i)).isoformat(),
                        "cloud_coverage": 100,
                        "temperature": forecast_temp,
                    }
                    for i in range(48)
                ]
            }
        }

    hass.services.async_register(
        "weather",
        "get_forecasts",
        get_forecasts,
        supports_response=SupportsResponse.ONLY,
    )
    attributes = {"cloud_coverage": 90, "temperature": current_temp}
    if unit_attribute:
        attributes["temperature_unit"] = unit_attribute
    hass.states.async_set("weather.home", "cloudy", attributes)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_PV_ENTITY: PV_ENTITY, CONF_WEATHER_ENTITY: "weather.home"},
    )
    with patch(
        "custom_components.ai_energy_forecast_engine.coordinator.predict",
        wraps=predict,
    ) as mock_predict:
        await _setup(hass, entry)

    assert calls
    assert calls[0].data["type"] == "hourly"
    coordinator = entry.runtime_data
    assert coordinator.data.weather_available
    # The current conditions were logged in °C for future training.
    logged = coordinator.stored["weather"][NOW.replace(minute=0).isoformat()]
    assert logged == [0.9, pytest.approx(11.0)]
    # The model received the forecast in °C.
    inputs = mock_predict.call_args.args[1]
    assert {round(h.temperature, 6) for h in inputs if h.temperature is not None} == {
        12.0
    }


async def test_diagnostics(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, config_entry: MockConfigEntry
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, config_entry)
    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    assert diagnostics["models"]["pv"]["kind"] == "ridge"
    assert diagnostics["forecast_hours"] == 48
    assert "latitude" not in str(diagnostics)


async def test_no_history_marks_sensors_unavailable(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, config_entry: MockConfigEntry
) -> None:
    freezer.move_to(NOW)

    async def _empty(self, entity_id, start, end):
        return {}

    with patch(
        "custom_components.ai_energy_forecast_engine.coordinator."
        "ForecastCoordinator._async_energy_history",
        _empty,
    ):
        await _setup(hass, config_entry)

    states = hass.states.async_all("sensor")
    assert states
    assert all(state.state == "unavailable" for state in states)


async def test_dashboard_card_is_served(hass: HomeAssistant) -> None:
    """With the frontend loaded, the card is served and loaded in browsers."""
    hass.config.components.add("frontend")
    hass.http = Mock(async_register_static_paths=AsyncMock())
    with patch(
        "homeassistant.components.frontend.add_extra_js_url"
    ) as add_extra_js_url:
        assert await async_setup_component(hass, DOMAIN, {})

    (config,) = hass.http.async_register_static_paths.call_args.args[0]
    assert config.url_path == CARD_URL
    assert await hass.async_add_executor_job(Path(config.path).is_file)
    version = (await async_get_integration(hass, DOMAIN)).version
    add_extra_js_url.assert_called_once_with(hass, f"{CARD_URL}?v={version}")


async def test_dashboard_card_needs_frontend(hass: HomeAssistant) -> None:
    hass.http = Mock(async_register_static_paths=AsyncMock())
    assert await async_setup_component(hass, DOMAIN, {})
    hass.http.async_register_static_paths.assert_not_called()
