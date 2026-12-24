"""Hourly weather from Open-Meteo (https://open-meteo.com).

One endpoint serves both the recent past (about three months) and the
forecast, so the model is trained and fed with weather from the same source.
Cloud cover and temperature come from Open-Meteo's best match. The radiation
comes from ICON-EU, which matched measured PV production best; outside Europe,
where that model has no data, the best match is used as well.
No API key is needed. Coordinates are rounded to two decimals (about 1 km),
which is finer than the weather models' grid, so no precision is lost.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any, NamedTuple

import aiohttp

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = aiohttp.ClientTimeout(total=30)

RADIATION_MODEL = "icon_eu"
DEFAULT_MODEL = "best_match"


class Weather(NamedTuple):
    """Weather of one hour."""

    cloud: float | None = None  # fraction 0..1
    temperature: float | None = None  # °C
    direct: float | None = None  # direct normal irradiance in W/m²
    diffuse: float | None = None  # diffuse radiation in W/m²


class OpenMeteoError(Exception):
    """Open-Meteo could not be reached or returned an error."""


def request_params(
    latitude: float, longitude: float, start: date, end: date
) -> dict[str, str]:
    """Return the query parameters for an hourly request (UTC dates, inclusive)."""
    return {
        "latitude": f"{latitude:.2f}",
        "longitude": f"{longitude:.2f}",
        "hourly": (
            "cloud_cover,temperature_2m,direct_normal_irradiance,diffuse_radiation"
        ),
        "models": f"{DEFAULT_MODEL},{RADIATION_MODEL}",
        "start_date": start.isoformat(),
        # One extra day so the last hour can be averaged with the next one.
        "end_date": (end + timedelta(days=1)).isoformat(),
        "timezone": "UTC",
        "timeformat": "unixtime",
    }


def parse_hourly(payload: dict[str, Any]) -> dict[datetime, Weather]:
    """Turn the response into weather per hour (hour start, UTC).

    Open-Meteo reports cloud cover and temperature as instantaneous values at
    full hours. The energy of an hour depends on the whole hour, so each hour
    gets the mean of its start and end value. Radiation is already the mean of
    the preceding hour.
    """
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    clouds = _values(hourly, "cloud_cover", DEFAULT_MODEL)
    temps = _values(hourly, "temperature_2m", DEFAULT_MODEL)
    radiation = _radiation(hourly, len(times))
    points: dict[datetime, tuple[float | None, float | None]] = {}
    preceding: dict[datetime, tuple[float | None, float | None]] = {}
    for index, timestamp in enumerate(times):
        cloud = clouds[index] if index < len(clouds) else None
        temp = temps[index] if index < len(temps) else None
        when = datetime.fromtimestamp(timestamp, UTC)
        preceding[when - timedelta(hours=1)] = radiation[index]
        points[when] = (
            None if cloud is None else min(1.0, max(0.0, cloud / 100)),
            None if temp is None else float(temp),
        )
    result: dict[datetime, Weather] = {}
    for start, (cloud, temp) in points.items():
        end_cloud, end_temp = points.get(start + timedelta(hours=1), (None, None))
        result[start] = Weather(
            _mean(cloud, end_cloud),
            _mean(temp, end_temp),
            *preceding.get(start, (None, None)),
        )
    return result


def _values(hourly: dict[str, Any], name: str, model: str) -> list[Any]:
    """Return the series of one model.

    The model is part of the name only if several models have data.
    """
    return hourly.get(f"{name}_{model}") or hourly.get(name) or []


def _radiation(
    hourly: dict[str, Any], length: int
) -> list[tuple[float | None, float | None]]:
    """Return direct and diffuse radiation, both from the same model."""
    result: list[tuple[float | None, float | None]] = [(None, None)] * length
    for model in (DEFAULT_MODEL, RADIATION_MODEL):
        direct = _values(hourly, "direct_normal_irradiance", model)
        diffuse = _values(hourly, "diffuse_radiation", model)
        for index, pair in enumerate(zip(direct, diffuse, strict=False)):
            if index < length and None not in pair:
                result[index] = (float(pair[0]), float(pair[1]))
    return result


def _mean(first: float | None, second: float | None) -> float | None:
    if first is None:
        return second
    if second is None:
        return first
    return (first + second) / 2


async def async_get_hourly(
    session: aiohttp.ClientSession,
    latitude: float,
    longitude: float,
    start: date,
    end: date,
) -> dict[datetime, Weather]:
    """Fetch hourly cloud cover and temperature between two UTC dates."""
    try:
        async with session.get(
            OPEN_METEO_URL,
            params=request_params(latitude, longitude, start, end),
            timeout=TIMEOUT,
        ) as response:
            status = response.status
            try:
                payload = await response.json(content_type=None)
            except ValueError:
                payload = None
    except TimeoutError as err:
        raise OpenMeteoError("no answer within 30 seconds") from err
    except aiohttp.ClientError as err:
        raise OpenMeteoError(f"{type(err).__name__}: {err}") from err
    if isinstance(payload, dict) and payload.get("error"):
        raise OpenMeteoError(f"HTTP {status}: {payload.get('reason', 'unknown error')}")
    if status >= 400:
        raise OpenMeteoError(f"HTTP {status}")
    if not isinstance(payload, dict):
        raise OpenMeteoError("the answer is not valid JSON")
    return parse_hourly(payload)
