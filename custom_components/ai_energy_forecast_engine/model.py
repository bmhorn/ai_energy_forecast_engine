"""Forecast models for the AI Energy Forecast Engine.

This module is deliberately free of Home Assistant imports and third-party
dependencies (no NumPy), so it runs on every Home Assistant installation and
can be unit tested in isolation.

Two model families exist per target (``pv`` and ``consumption``):

* ``profile``: a baseline that averages recent hours with the same hour of day
  (and, for consumption, the same day type: working day or day off).
* ``ridge``: a ridge regression on calendar, sun position and weather features.

``train`` fits both, compares them on the most recent days and keeps the ridge
model only if it beats the baseline there. Models are plain dicts so they can
be stored as JSON.

PV production can be capped (inverter or feed-in limit, possibly changing
over time). With per-hour ``limits`` the capped hours are left out of
training, because they do not show what the weather would have allowed, and
forecasts are clipped to the limit of each hour.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC as _UTC, datetime, timedelta, tzinfo
import math
from typing import Any, Literal

Target = Literal["pv", "consumption"]

# Ridge penalty relative to each feature's scale (diagonal of X'X), so features
# with large values (temperature) are not favored over small ones (sun index).
RIDGE_LAMBDA = 0.01
VALIDATION_DAYS = 7
MIN_DAYS_FOR_ML = 14
PV_BASELINE_DAYS = 14
CONSUMPTION_BASELINE_DAYS = 28
DEFAULT_CLOUD = 0.5
# Temperatures in °C; inputs are converted before they reach the model.
DEFAULT_TEMPERATURE = 15.0
HEATING_BASE_TEMPERATURE = 15.0
COOLING_BASE_TEMPERATURE = 22.0
# Hours at or above this share of the PV limit count as capped.
CAPPED_SHARE = 0.97


@dataclass(frozen=True, slots=True)
class HourInput:
    """Conditions of one hour; ``start`` is the timezone-aware hour start."""

    start: datetime
    cloud: float | None = None  # cloud coverage as fraction 0..1
    temperature: float | None = None  # always °C, see coordinator.to_celsius
    day_off: bool | None = None  # weekend or holiday; None: derive from weekday


@dataclass(frozen=True, slots=True)
class Location:
    """Where and in which time zone the forecast is made."""

    latitude: float
    longitude: float
    time_zone: tzinfo


@dataclass(frozen=True, slots=True)
class TrainResult:
    """Outcome of a training run."""

    model: dict[str, Any] | None
    metrics: dict[str, Any]


# --------------------------------------------------------------------------- #
# Sun position
# --------------------------------------------------------------------------- #


def solar_elevation(latitude: float, longitude: float, when: datetime) -> float:
    """Return the solar elevation in degrees (NOAA approximation, ~0.5° accuracy)."""
    utc = when.astimezone(_UTC)
    day_of_year = utc.timetuple().tm_yday
    hour = utc.hour + utc.minute / 60 + utc.second / 3600
    gamma = 2 * math.pi / 365 * (day_of_year - 1 + (hour - 12) / 24)
    eq_time = 229.18 * (
        0.000075
        + 0.001868 * math.cos(gamma)
        - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma)
        - 0.040849 * math.sin(2 * gamma)
    )
    declination = (
        0.006918
        - 0.399912 * math.cos(gamma)
        + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma)
        + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma)
        + 0.00148 * math.sin(3 * gamma)
    )
    true_solar_minutes = hour * 60 + eq_time + 4 * longitude
    hour_angle = math.radians(true_solar_minutes / 4 - 180)
    lat = math.radians(latitude)
    cos_zenith = math.sin(lat) * math.sin(declination) + math.cos(lat) * math.cos(
        declination
    ) * math.cos(hour_angle)
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    return 90.0 - math.degrees(math.acos(cos_zenith))


def clear_sky_index(location: Location, hour_start: datetime) -> float:
    """Return sin(elevation) at the middle of the hour, clipped at zero."""
    elevation = solar_elevation(
        location.latitude, location.longitude, hour_start + timedelta(minutes=30)
    )
    return max(0.0, math.sin(math.radians(elevation)))


# --------------------------------------------------------------------------- #
# Features
# --------------------------------------------------------------------------- #


def _weather(hour: HourInput, means: Mapping[str, float]) -> tuple[float, float]:
    cloud = hour.cloud if hour.cloud is not None else means["cloud"]
    temperature = (
        hour.temperature if hour.temperature is not None else means["temperature"]
    )
    return cloud, temperature


def _is_day_off(hour: HourInput, location: Location) -> bool:
    if hour.day_off is not None:
        return hour.day_off
    return hour.start.astimezone(location.time_zone).weekday() >= 5


def _features(
    target: Target,
    hour: HourInput,
    location: Location,
    means: Mapping[str, float],
) -> list[float]:
    cloud, temperature = _weather(hour, means)
    if target == "pv":
        # Per-UTC-hour clear-sky terms capture panel orientation and shading,
        # the shared terms capture the effect of clouds and temperature.
        sky = clear_sky_index(location, hour.start)
        row = [0.0] * 24
        row[hour.start.astimezone(_UTC).hour] = sky
        # Temperature enters as deviation from the mean, otherwise it would be
        # nearly collinear with the clear-sky terms.
        deviation = temperature - means["temperature"]
        return [*row, sky * cloud, sky * cloud * cloud, sky * deviation]

    local = hour.start.astimezone(location.time_zone)
    row = [0.0] * 48
    row[local.hour + (24 if _is_day_off(hour, location) else 0)] = 1.0
    heating = max(0.0, HEATING_BASE_TEMPERATURE - temperature)
    cooling = max(0.0, temperature - COOLING_BASE_TEMPERATURE)
    return [*row, heating, cooling]


def _weather_means(hours: Sequence[HourInput]) -> dict[str, float]:
    clouds = [h.cloud for h in hours if h.cloud is not None]
    temps = [h.temperature for h in hours if h.temperature is not None]
    return {
        "cloud": sum(clouds) / len(clouds) if clouds else DEFAULT_CLOUD,
        "temperature": sum(temps) / len(temps) if temps else DEFAULT_TEMPERATURE,
    }


# --------------------------------------------------------------------------- #
# Linear algebra
# --------------------------------------------------------------------------- #


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Solve ``matrix @ x = vector`` with Gaussian elimination and pivoting."""
    size = len(vector)
    aug = [[*matrix[i], vector[i]] for i in range(size)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot][col]) < 1e-12:
            raise ValueError("Singular matrix")
        aug[col], aug[pivot] = aug[pivot], aug[col]
        pivot_row = aug[col]
        for row in range(col + 1, size):
            factor = aug[row][col] / pivot_row[col]
            if factor:
                current = aug[row]
                for k in range(col, size + 1):
                    current[k] -= factor * pivot_row[k]
    solution = [0.0] * size
    for row in range(size - 1, -1, -1):
        acc = aug[row][size] - sum(
            aug[row][k] * solution[k] for k in range(row + 1, size)
        )
        solution[row] = acc / aug[row][row]
    return solution


def _ridge(rows: Sequence[Sequence[float]], targets: Sequence[float]) -> list[float]:
    size = len(rows[0])
    xtx = [[0.0] * size for _ in range(size)]
    xty = [0.0] * size
    for row, target in zip(rows, targets, strict=True):
        nonzero = [(i, v) for i, v in enumerate(row) if v]
        for i, vi in nonzero:
            xty[i] += vi * target
            line = xtx[i]
            for j, vj in nonzero:
                line[j] += vi * vj
    for i in range(size):
        # Columns that are always zero (night hours) get a tiny penalty so the
        # system stays solvable; their coefficient is then zero.
        xtx[i][i] += RIDGE_LAMBDA * xtx[i][i] or 1e-6
    return _solve(xtx, xty)


# --------------------------------------------------------------------------- #
# Models
# --------------------------------------------------------------------------- #


def _profile_key(target: Target, hour: HourInput, location: Location) -> str:
    if target == "pv":
        return str(hour.start.astimezone(_UTC).hour)
    local = hour.start.astimezone(location.time_zone)
    return f"{local.hour}:{'we' if _is_day_off(hour, location) else 'wd'}"


def _fit_profile(
    target: Target,
    hours: Sequence[HourInput],
    values: Sequence[float],
    location: Location,
) -> dict[str, Any]:
    days = PV_BASELINE_DAYS if target == "pv" else CONSUMPTION_BASELINE_DAYS
    cutoff = hours[-1].start - timedelta(days=days)
    sums: dict[str, float] = defaultdict(float)
    counts: dict[str, int] = defaultdict(int)
    for hour, value in zip(hours, values, strict=True):
        if hour.start > cutoff:
            key = _profile_key(target, hour, location)
            sums[key] += value
            counts[key] += 1
    overall = sum(sums.values()) / max(1, sum(counts.values()))
    return {
        "kind": "profile",
        "target": target,
        "values": {key: sums[key] / counts[key] for key in sums},
        "fallback": overall,
    }


def _fit_ridge(
    target: Target,
    hours: Sequence[HourInput],
    values: Sequence[float],
    location: Location,
) -> dict[str, Any]:
    means = _weather_means(hours)
    rows = [_features(target, hour, location, means) for hour in hours]
    return {
        "kind": "ridge",
        "target": target,
        "coef": _ridge(rows, values),
        "means": means,
    }


def predict(
    model: Mapping[str, Any],
    hours: Sequence[HourInput],
    location: Location,
    limits: Sequence[float | None] | None = None,
) -> list[float]:
    """Predict the energy in Wh for each hour, clipped at ``limits`` (Wh)."""
    target: Target = model["target"]
    result: list[float] = []
    for index, hour in enumerate(hours):
        if model["kind"] == "profile":
            value = model["values"].get(
                _profile_key(target, hour, location), model["fallback"]
            )
        else:
            features = _features(target, hour, location, model["means"])
            value = sum(c * f for c, f in zip(model["coef"], features, strict=True))
        if target == "pv" and clear_sky_index(location, hour.start) == 0.0:
            value = 0.0
        if limits is not None and (limit := limits[index]) is not None:
            value = min(value, limit)
        result.append(max(0.0, value))
    return result


def mean_absolute_error(
    predicted: Sequence[float], actual: Sequence[float]
) -> float | None:
    """Return the mean absolute error, or None without data."""
    if not actual:
        return None
    return sum(abs(p - a) for p, a in zip(predicted, actual, strict=True)) / len(actual)


def weighted_absolute_percentage_error(
    predicted: Sequence[float], actual: Sequence[float]
) -> float | None:
    """Return sum(|error|) / sum(actual) in percent, or None if nothing was measured."""
    total = sum(actual)
    if total <= 0:
        return None
    errors = sum(abs(p - a) for p, a in zip(predicted, actual, strict=True))
    return errors / total * 100


def train(
    target: Target,
    hours: Sequence[HourInput],
    values: Sequence[float],
    location: Location,
    limits: Sequence[float | None] | None = None,
) -> TrainResult:
    """Fit baseline and ridge model and return the better one.

    ``hours`` must be sorted by start time and aligned with ``values`` (Wh).
    ``limits`` holds the maximum energy of each hour in Wh (PV only, None
    where unknown): capped hours are not used for fitting, but the validation
    includes them and compares the measured value with the forecast clipped
    at the limit, which is what the forecast will deliver.
    """
    if not hours:
        return TrainResult(None, {"samples": 0, "selected": None})

    if limits is None:
        limits = [None] * len(hours)
    usable = [
        limit is None or value < CAPPED_SHARE * limit
        for value, limit in zip(values, limits, strict=True)
    ]
    span_days = (hours[-1].start - hours[0].start).total_seconds() / 86400
    metrics: dict[str, Any] = {
        "samples": len(hours),
        "days": round(span_days, 1),
        "weather_coverage": round(
            sum(h.cloud is not None for h in hours) / len(hours), 3
        ),
    }
    if any(limit is not None for limit in limits):
        metrics["capped_hours"] = usable.count(False)

    def fit(kind: str, end: int) -> dict[str, Any] | None:
        fit_hours = [h for h, ok in zip(hours[:end], usable, strict=False) if ok]
        fit_values = [v for v, ok in zip(values[:end], usable, strict=False) if ok]
        if not fit_hours:
            return None
        fitter = _fit_profile if kind == "profile" else _fit_ridge
        return fitter(target, fit_hours, fit_values, location)

    if span_days < MIN_DAYS_FOR_ML:
        metrics["selected"] = "profile"
        metrics["reason"] = f"less than {MIN_DAYS_FOR_ML} days of history"
        return TrainResult(fit("profile", len(hours)), metrics)

    split = hours[-1].start - timedelta(days=VALIDATION_DAYS)
    idx = next(i for i, h in enumerate(hours) if h.start > split)
    val_hours, val_values = hours[idx:], values[idx:]

    def validate(kind: str) -> float | None:
        try:
            model = fit(kind, idx)
        except ValueError:
            return None
        if model is None:
            return None
        predicted = predict(model, val_hours, location, limits[idx:])
        return mean_absolute_error(predicted, val_values)

    mae_profile = validate("profile")
    mae_ridge = validate("ridge")
    metrics["validation_mae_profile_wh"] = _round(mae_profile)
    metrics["validation_mae_ridge_wh"] = _round(mae_ridge)

    if mae_ridge is not None and (mae_profile is None or mae_ridge < mae_profile):
        try:
            metrics["selected"] = "ridge"
            return TrainResult(fit("ridge", len(hours)), metrics)
        except ValueError:
            pass

    metrics["selected"] = "profile"
    metrics["reason"] = "ridge model did not beat the baseline"
    return TrainResult(fit("profile", len(hours)), metrics)


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)
