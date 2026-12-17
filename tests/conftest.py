"""Shared fixtures."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ai_energy_forecast_engine.const import (
    CONF_CONSUMPTION_ENTITY,
    CONF_PV_ENTITY,
    DOMAIN,
)
from custom_components.ai_energy_forecast_engine.model import Location, clear_sky_index
from homeassistant.components.recorder import Recorder
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

NOW = datetime(2026, 6, 15, 10, 20, tzinfo=UTC)
PV_ENTITY = "sensor.pv_energy"
CONSUMPTION_ENTITY = "sensor.house_energy"
WALLBOX_ENTITY = "sensor.wallbox_energy"
WORKDAY_ENTITY = "binary_sensor.workday"
BERLIN = Location(52.5, 13.4, ZoneInfo("Europe/Berlin"))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: Recorder, enable_custom_integrations: None
) -> None:
    """Load custom integrations with a recorder (it must start before hass)."""


@pytest.fixture
async def berlin(hass: HomeAssistant) -> HomeAssistant:
    """Run Home Assistant in Berlin."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    hass.config.latitude = 52.5
    hass.config.longitude = 13.4
    return hass


def wallbox_wh(hour: datetime) -> float:
    """Charge an electric car every evening from 19 to 20 local time."""
    return 11000.0 if hour.astimezone(BERLIN.time_zone).hour == 19 else 0.0


def synthetic_energy(entity_id: str, start: datetime, end: datetime) -> dict:
    """Return plausible hourly energy values in Wh."""
    result = {}
    hour = start.replace(minute=0, second=0, microsecond=0)
    while hour < end:
        if entity_id == PV_ENTITY:
            # Clear-sky production; it changes with the season, so the
            # sun-position model must beat a plain hourly average.
            value = 5000 * clear_sky_index(BERLIN, hour)
        elif entity_id == WALLBOX_ENTITY:
            value = wallbox_wh(hour)
        else:
            # Household with evening peak and higher use on days off; the
            # wallbox is part of the measured consumption.
            local = hour.astimezone(BERLIN.time_zone)
            value = 800.0 if 18 <= local.hour <= 22 else 300.0
            value += 200.0 if local.weekday() >= 5 else 0.0
            value += wallbox_wh(hour)
        result[hour] = value
        hour += timedelta(hours=1)
    return result


@pytest.fixture
def mock_energy_history() -> Generator[None]:
    """Replace the recorder statistics query with synthetic data."""

    async def _history(self, entity_id, start, end):
        return synthetic_energy(entity_id, start, min(end, dt_util.utcnow()))

    with patch(
        "custom_components.ai_energy_forecast_engine.coordinator."
        "ForecastCoordinator._async_energy_history",
        _history,
    ):
        yield


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return a config entry with both targets."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="AI Energy Forecast",
        data={CONF_PV_ENTITY: PV_ENTITY, CONF_CONSUMPTION_ENTITY: CONSUMPTION_ENTITY},
    )


def add_energy_states(hass: HomeAssistant, *entity_ids: str) -> None:
    """Create energy sensor states that qualify for long-term statistics."""
    for entity_id in entity_ids:
        hass.states.async_set(
            entity_id,
            "100",
            {
                "device_class": "energy",
                "state_class": "total_increasing",
                "unit_of_measurement": "kWh",
            },
        )
