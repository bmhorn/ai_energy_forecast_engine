"""Hourly weather from Open-Meteo (https://open-meteo.com).

One endpoint serves both the recent past (about three months) and the
forecast, so the model is trained and fed with weather from the same source.
No API key is needed. Coordinates are rounded to two decimals (about 1 km),
which is finer than the weather models' grid, so no precision is lost.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import aiohttp

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT = aiohttp.ClientTimeout(total=30)

type Weather = tuple[float | None, float | None]  # (cloud fraction, °C)


class OpenMeteoError(Exception):
    """Open-Meteo could not be reached or returned an error."""


def request_params(
    latitude: float, longitude: float, start: date, end: date
) -> dict[str, str]:
    """Return the query parameters for an hourly request (UTC dates, inclusive)."""
    return {
        "latitude": f"{latitude:.2f}",
        "longitude": f"{longitude:.2f}",
        "hourly": "cloud_cover,temperature_2m",
        "start_date": start.isoformat(),
        # One extra day so the last hour can be averaged with the next one.
        "end_date": (end + timedelta(days=1)).isoformat(),
        "timezone": "UTC",
        "timeformat": "unixtime",
    }


def parse_hourly(payload: dict[str, Any]) -> dict[datetime, Weather]:
    """Turn the response into weather per hour (hour start, UTC).

    Open-Meteo reports instantaneous values at full hours. The energy of an
    hour depends on the whole hour, so each hour gets the mean of its start
    and end value.
    """
    hourly = payload.get("hourly") or {}
    times = hourly.get("time") or []
    clouds = hourly.get("cloud_cover") or []
    temps = hourly.get("temperature_2m") or []
    points: dict[datetime, Weather] = {}
    for index, timestamp in enumerate(times):
        cloud = clouds[index] if index < len(clouds) else None
        temp = temps[index] if index < len(temps) else None
        points[datetime.fromtimestamp(timestamp, UTC)] = (
            None if cloud is None else min(1.0, max(0.0, cloud / 100)),
            None if temp is None else float(temp),
        )
    result: dict[datetime, Weather] = {}
    for start, (cloud, temp) in points.items():
        end_cloud, end_temp = points.get(start + timedelta(hours=1), (None, None))
        result[start] = (_mean(cloud, end_cloud), _mean(temp, end_temp))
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
