"""Tests of the Open-Meteo weather source."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import aiohttp
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
)

from custom_components.ai_energy_forecast_engine.const import (
    CONF_OPEN_METEO,
    CONF_PV_ENTITY,
    CONF_WEATHER_ENTITY,
    DOMAIN,
)
from custom_components.ai_energy_forecast_engine.open_meteo import (
    OPEN_METEO_URL,
    parse_hourly,
    request_params,
)
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.data_entry_flow import FlowResultType

from .conftest import NOW, PV_ENTITY, add_energy_states


def payload(start: datetime, hours: int, cloud: float = 50, temp: float = 10) -> dict:
    """Return an Open-Meteo response with constant weather."""
    return {
        "hourly": {
            "time": [
                int((start + timedelta(hours=i)).timestamp()) for i in range(hours)
            ],
            "cloud_cover": [cloud] * hours,
            "temperature_2m": [temp] * hours,
        }
    }


def test_request_rounds_coordinates() -> None:
    params = request_params(52.51234, 13.40567, date(2026, 6, 1), date(2026, 6, 2))
    assert params["latitude"] == "52.51"
    assert params["longitude"] == "13.41"
    assert params["start_date"] == "2026-06-01"
    # One extra day for averaging the last hour.
    assert params["end_date"] == "2026-06-03"
    assert params["timezone"] == "UTC"


def test_parse_averages_start_and_end_of_hour() -> None:
    start = datetime(2026, 6, 1, 10, tzinfo=UTC)
    data = {
        "hourly": {
            "time": [
                int(start.timestamp()),
                int((start + timedelta(hours=1)).timestamp()),
            ],
            "cloud_cover": [20, 60],
            "temperature_2m": [10.0, None],
        }
    }
    weather = parse_hourly(data)
    assert weather[start][:2] == (pytest.approx(0.4), 10.0)
    # The last hour has no successor and keeps its own values.
    assert weather[start + timedelta(hours=1)][:2] == (pytest.approx(0.6), None)


def test_parse_radiation_of_several_models() -> None:
    start = datetime(2026, 6, 1, 10, tzinfo=UTC)
    data = {
        "hourly": {
            "time": [int((start + timedelta(hours=i)).timestamp()) for i in range(3)],
            "cloud_cover_best_match": [20, 60, 60],
            "cloud_cover_icon_eu": [100, 100, 100],
            "temperature_2m_best_match": [10, 10, 10],
            "direct_normal_irradiance_best_match": [1, 2, 3],
            "diffuse_radiation_best_match": [4, 5, 6],
            "direct_normal_irradiance_icon_eu": [100, 200, None],
            "diffuse_radiation_icon_eu": [40, 50, 60],
        }
    }
    weather = parse_hourly(data)
    # Radiation is the mean of the preceding hour: the value at 11 is for 10.
    assert weather[start] == (pytest.approx(0.4), 10, 200, 50)
    # A gap in one model is filled with both values of the other one.
    assert weather[start + timedelta(hours=1)][2:] == (3, 6)
    assert weather[start + timedelta(hours=2)][2:] == (None, None)


def test_parse_empty_payload() -> None:
    assert parse_hourly({}) == {}


@pytest.mark.usefixtures("berlin", "mock_energy_history")
async def test_open_meteo_feeds_training_and_forecast(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    freezer.move_to(NOW)
    start = NOW.replace(hour=0, minute=0) - timedelta(days=61)
    aioclient_mock.get(OPEN_METEO_URL, json=payload(start, 65 * 24))

    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_PV_ENTITY: PV_ENTITY, CONF_OPEN_METEO: True}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = entry.runtime_data
    assert coordinator.data.weather_source == "open_meteo"
    # Without a weather entity the training still has weather for every hour.
    assert coordinator.data.metrics["pv"]["weather_coverage"] == 1.0
    # The forecast and the training history were requested; coordinates are
    # rounded to about 1 km.
    assert aioclient_mock.call_count == 2
    for _, url, _, _ in aioclient_mock.mock_calls:
        assert url.query["latitude"] == "52.50"
        assert url.query["longitude"] == "13.40"
    # The current hour was logged from Open-Meteo for later use.
    logged = coordinator.stored["weather"][NOW.replace(minute=0).isoformat()]
    assert logged == [pytest.approx(0.5), pytest.approx(10.0)]


@pytest.mark.usefixtures("berlin", "mock_energy_history")
async def test_fallback_to_weather_entity(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to(NOW)
    aioclient_mock.get(OPEN_METEO_URL, exc=aiohttp.ClientError("offline"))

    async def get_forecasts(call: ServiceCall) -> dict:
        start = NOW.replace(minute=0)
        return {
            "weather.home": {
                "forecast": [
                    {
                        "datetime": (start + timedelta(hours=i)).isoformat(),
                        "cloud_coverage": 20,
                        "temperature": 18,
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
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_PV_ENTITY: PV_ENTITY,
            CONF_OPEN_METEO: True,
            CONF_WEATHER_ENTITY: "weather.home",
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = entry.runtime_data
    assert coordinator.data.weather_source == "weather_entity"
    assert coordinator.data.weather_available
    # One warning per outage, even though forecast and training both failed.
    warnings = [r for r in caplog.records if "Open-Meteo is not available" in r.message]
    assert len(warnings) == 1

    # Once Open-Meteo answers again, it is used.
    aioclient_mock.clear_requests()
    aioclient_mock.get(OPEN_METEO_URL, json=payload(NOW.replace(hour=0, minute=0), 72))
    freezer.tick(timedelta(hours=1))
    await coordinator.async_refresh()
    assert coordinator.data.weather_source == "open_meteo"
    assert "Open-Meteo is available again" in caplog.text


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        ({"json": {"hourly": {"time": []}}}, None),
        ({"exc": aiohttp.ClientError("offline")}, "ClientError: offline"),
        ({"exc": TimeoutError()}, "no answer within 30 seconds"),
        ({"status": 400, "json": {"error": True, "reason": "bad"}}, "HTTP 400: bad"),
        ({"status": 503, "text": "<html>down</html>"}, "HTTP 503"),
        ({"text": "<html>proxy</html>"}, "the answer is not valid JSON"),
    ],
)
async def test_config_flow_checks_open_meteo(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    response: dict,
    reason: str | None,
) -> None:
    add_energy_states(hass, PV_ENTITY)
    aioclient_mock.get(OPEN_METEO_URL, **response)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    with patch(
        "custom_components.ai_energy_forecast_engine.async_setup_entry",
        return_value=True,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_PV_ENTITY: PV_ENTITY,
                CONF_OPEN_METEO: True,
                "grid": {},
                "battery": {},
                "advanced": {},
            },
        )
    if reason is None:
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"][CONF_OPEN_METEO] is True
    else:
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "open_meteo_unreachable"}
        assert result["description_placeholders"]["reason"] == reason
