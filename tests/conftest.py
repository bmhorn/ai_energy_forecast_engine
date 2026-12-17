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


def synthetic_energy(entity_id: str, start: datetime, end: datetime) -> dict:
    """Return plausible hourly energy values in Wh."""
    result = {}
    hour = start.replace(minute=0, second=0, microsecond=0)
    while hour < end:
        if entity_id == PV_ENTITY:
            # Clear-sky production; it changes with the season, so the
            # sun-position model must beat a plain hourly average.
            value = 5000 * clear_sky_index(BERLIN, hour)
        else:
            value = 800.0 if 16 <= hour.hour <= 20 else 300.0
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
