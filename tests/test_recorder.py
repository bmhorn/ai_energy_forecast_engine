"""Tests against the real recorder (no mocked history)."""

from datetime import UTC, datetime, timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.ai_energy_forecast_engine.const import (
    CONF_PV_ENTITY,
    CONF_WEATHER_ENTITY,
    DOMAIN,
)
from custom_components.ai_energy_forecast_engine.coordinator import (
    ForecastCoordinator,
)
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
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
    assert weather[START] == (pytest.approx(0.1), pytest.approx(20.0))
    assert weather[START + timedelta(hours=1)] == (
        pytest.approx(0.1),
        pytest.approx(20.0),
    )
    # The change at 02:10 counts for the hour 02:00 (middle of the hour).
    assert weather[START + timedelta(hours=2)] == (
        pytest.approx(0.8),
        pytest.approx(15.0),
    )
    assert weather[START + timedelta(hours=3)] == (
        pytest.approx(0.8),
        pytest.approx(15.0),
    )
