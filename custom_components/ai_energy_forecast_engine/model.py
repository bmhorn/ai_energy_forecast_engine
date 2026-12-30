"""Forecast models for the AI Energy Forecast Engine.

This module is deliberately free of Home Assistant imports and third-party
dependencies (no NumPy), so it runs on every Home Assistant installation and
can be unit tested in isolation.

These models exist per target (``pv`` and ``consumption``):

* ``profile``: a baseline that averages recent hours with the same hour of day
  (and, for consumption, the same day type: working day or day off).
* ``ridge``: a ridge regression on calendar, sun position and weather features.
* ``radiation`` (PV only): a ridge regression on direct and diffuse radiation.

``train`` fits all of them, compares the first two on the most recent days and
keeps the ridge model only if it beats the baseline there. The radiation model
is a candidate: the coordinator records its day-ahead forecasts and switches
to it once they have proven better. Models are plain dicts so they can be
stored as JSON.

PV production can be capped (inverter or feed-in limit, possibly changing
over time). With per-hour ``limits`` the capped hours are left out of
training, because they do not show what the weather would have allowed, and
forecasts are clipped to the limit of each hour. A limit that the measured
production exceeds regularly does not limit the PV system (typically it is the
AC output limit of a hybrid inverter, while the surplus charges the battery on
the DC side) and is ignored.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC as _UTC, date, datetime, timedelta, tzinfo
import math
from typing import Any, Literal

Target = Literal["pv", "consumption"]
# Forecast and measured energy (Wh) of the 24 hours of past days, by ISO date.
type PastDays = Mapping[str, Sequence[Sequence[float]]]

# Ridge penalty relative to each feature's scale (diagonal of X'X), so features
# with large values (temperature) are not favored over small ones (sun index).
RIDGE_LAMBDA = 0.01
VALIDATION_DAYS = 7
# Weeks at the end of the history on which the PV models are compared.
BACKTEST_WEEKS = 4
MIN_BACKTEST_WEEKS = 2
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
# A limit is ignored if at least this many hours, and this share of the hours
# at the limit, exceed it by the margin. Single hours can exceed a changing
# limit, because only one value per hour is known.
EXCEEDED_MARGIN = 1.05
EXCEEDED_MIN_HOURS = 3
EXCEEDED_MIN_SHARE = 0.25
# Recent days count more in the radiation model, because the shading changes
# with the height of the sun.
RADIATION_HALF_LIFE_DAYS = 14
# Weight of the forecast against today's measurements, as share of the peak.
INTRADAY_PRIOR_SHARE = 0.2
# The range of the PV forecast leaves out this share of the past days (and
# hours) at each end. About 3 of 4 real forecasts lie inside, not 8 of 10: the
# past is known with corrected weather, so its errors are a little smaller.
RANGE_TAIL = 0.1
# Added to forecast and measurement before they are compared, as share of the
# peak: a few Wh more or less on a dark day say little about other days.
RANGE_DAY_OFFSET = 0.2
RANGE_HOUR_OFFSET = 0.03
MIN_RANGE_DAYS = 14


@dataclass(frozen=True, slots=True)
class HourInput:
    """Conditions of one hour; ``start`` is the timezone-aware hour start."""

    start: datetime
    cloud: float | None = None  # cloud coverage as fraction 0..1
    temperature: float | None = None  # always °C, see coordinator.to_celsius
    day_off: bool | None = None  # weekend or holiday; None: derive from weekday
    direct: float | None = None  # direct normal irradiance in W/m², hourly mean
    diffuse: float | None = None  # diffuse radiation in W/m², hourly mean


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
    # Models that run alongside the selected one for comparison, by kind.
    candidates: dict[str, dict[str, Any]] = field(default_factory=dict)
    # How the last weeks would have been forecast, by "standard" and "radiation".
    past: dict[str, PastDays] = field(default_factory=dict)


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


def _ridge(
    rows: Sequence[Sequence[float]],
    targets: Sequence[float],
    weights: Sequence[float] | None = None,
) -> list[float]:
    size = len(rows[0])
    if weights is None:
        weights = [1.0] * len(rows)
    xtx = [[0.0] * size for _ in range(size)]
    xty = [0.0] * size
    for row, target, weight in zip(rows, targets, weights, strict=True):
        nonzero = [(i, v) for i, v in enumerate(row) if v]
        for i, value in nonzero:
            vi = value * weight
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


def _radiation_features(hour: HourInput) -> list[float]:
    # Direct radiation per UTC hour captures orientation and shading; diffuse
    # radiation comes from the whole sky and works the same at any hour.
    row = [0.0] * 24
    row[hour.start.astimezone(_UTC).hour] = hour.direct or 0.0
    return [*row, hour.diffuse or 0.0]


def has_radiation(hour: HourInput) -> bool:
    """Return whether the radiation of an hour is known."""
    return hour.direct is not None and hour.diffuse is not None


def _fit_radiation(
    hours: Sequence[HourInput], values: Sequence[float]
) -> dict[str, Any]:
    newest = hours[-1].start
    return {
        "kind": "radiation",
        "target": "pv",
        "coef": _ridge(
            [_radiation_features(hour) for hour in hours],
            values,
            [
                0.5
                ** ((newest - hour.start) / timedelta(days=RADIATION_HALF_LIFE_DAYS))
                for hour in hours
            ],
        ),
    }


def limit_exceeded(values: Sequence[float], limits: Sequence[float | None]) -> bool:
    """Return whether the measured energy shows that the limit does not apply."""
    shares = [
        value / limit for value, limit in zip(values, limits, strict=True) if limit
    ]
    above = sum(share > EXCEEDED_MARGIN for share in shares)
    at_limit = sum(share >= CAPPED_SHARE for share in shares)
    return above >= EXCEEDED_MIN_HOURS and above >= EXCEEDED_MIN_SHARE * at_limit


def learned_peak(values: Sequence[float]) -> float | None:
    """Return the highest hourly energy seen, ignoring two possible glitches."""
    ordered = sorted(values, reverse=True)
    return ordered[2] if len(ordered) > 2 and ordered[2] > 0 else None


def intraday_factor(
    predicted: Sequence[float], actual: Sequence[float], peak: float
) -> float:
    """Return how much more or less PV energy today brings than forecast.

    Compares the finished hours of today. The prior keeps the factor close to
    one early in the day, when little energy has been measured.
    """
    prior = INTRADAY_PRIOR_SHARE * peak
    return (sum(actual) + prior) / (sum(predicted) + prior)


def quantile(values: Sequence[float], share: float) -> float:
    """Return the value below which ``share`` of the distribution lies."""
    ordered = sorted(values)
    position = min(max(share * (len(ordered) + 1) - 1, 0), len(ordered) - 1)
    index = int(position)
    following = ordered[min(index + 1, len(ordered) - 1)]
    return ordered[index] + (following - ordered[index]) * (position - index)


def _range_factors(
    pairs: Sequence[tuple[float, float]], offset: float
) -> tuple[float, float]:
    """Return how far measurements fell below and rose above the forecast.

    The range always includes the forecast itself.
    """
    ratios = [(actual + offset) / (forecast + offset) for forecast, actual in pairs]
    return (
        min(1.0, quantile(ratios, RANGE_TAIL)),
        max(1.0, quantile(ratios, 1 - RANGE_TAIL)),
    )


@dataclass(frozen=True, slots=True)
class ForecastRange:
    """Range around a PV forecast, learned from the errors of past forecasts.

    Whole days have their own factors: the errors of single hours partly
    cancel each other out, so the ranges of the hours must not be added up.
    """

    day: tuple[float, float]
    hour: tuple[float, float]
    peak: float

    @classmethod
    def learn(
        cls, days: Sequence[Sequence[tuple[float, float]]], peak: float | None
    ) -> ForecastRange | None:
        """Learn from (forecast, measured) pairs of the hours of whole days."""
        hours = [pair for day in days for pair in day if pair[0] > 0]
        if not peak or len(days) < MIN_RANGE_DAYS or not hours:
            return None
        totals = [(sum(p for p, _ in day), sum(a for _, a in day)) for day in days]
        return cls(
            _range_factors(totals, RANGE_DAY_OFFSET * peak),
            _range_factors(hours, RANGE_HOUR_OFFSET * peak),
            peak,
        )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ForecastRange:
        """Restore a stored range."""
        return cls(tuple(data["day"]), tuple(data["hour"]), data["peak"])

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON serializable representation."""
        return {
            "day": [round(factor, 3) for factor in self.day],
            "hour": [round(factor, 3) for factor in self.hour],
            "peak": round(self.peak),
        }

    def of_hour(self, value: float, limit: float | None = None) -> tuple[float, float]:
        """Return the range of one hour's energy in Wh."""
        if value <= 0:
            return 0.0, 0.0
        low, high = _scale(value, self.hour, RANGE_HOUR_OFFSET * self.peak)
        return low, high if limit is None else max(value, min(high, limit))

    def of_total(
        self, values: Sequence[float], limit: float | None = None
    ) -> tuple[float, float]:
        """Return the range of the energy of several hours of one day in Wh."""
        low, high = _scale(sum(values), self.day, RANGE_DAY_OFFSET * self.peak)
        # Late in the day, the offset would promise more than the hours allow.
        return low, min(high, sum(self.of_hour(value, limit)[1] for value in values))


def _scale(
    value: float, factors: tuple[float, float], offset: float
) -> tuple[float, float]:
    return (
        max(0.0, (value + offset) * factors[0] - offset),
        (value + offset) * factors[1] - offset,
    )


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
            features = (
                _radiation_features(hour)
                if model["kind"] == "radiation"
                else _features(target, hour, location, model["means"])
            )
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

    exceeded = limits is not None and limit_exceeded(values, limits)
    if limits is None or exceeded:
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
    if target == "pv":
        metrics["limit_exceeded"] = exceeded
        if (peak := learned_peak(values)) is not None:
            metrics["learned_peak_w"] = round(peak)

    def fit(kind: str, end: int) -> dict[str, Any] | None:
        fit_hours = [h for h, ok in zip(hours[:end], usable, strict=False) if ok]
        fit_values = [v for v, ok in zip(values[:end], usable, strict=False) if ok]
        if not fit_hours:
            return None
        fitter = _fit_profile if kind == "profile" else _fit_ridge
        return fitter(target, fit_hours, fit_values, location)

    # The baseline is always kept to show how much the forecast adds to it.
    candidates = {}
    if (profile := fit("profile", len(hours))) is not None:
        candidates["profile"] = profile

    if span_days < MIN_DAYS_FOR_ML:
        metrics["selected"] = "profile"
        metrics["reason"] = f"less than {MIN_DAYS_FOR_ML} days of history"
        return TrainResult(profile, metrics, candidates)

    if target == "pv" and (radiation := _radiation_candidate(hours, values, usable)):
        candidates["radiation"] = radiation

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
    ridge_won = mae_ridge is not None and (
        mae_profile is None or mae_ridge < mae_profile
    )
    backtest, past = _backtest_metrics(
        target,
        "ridge" if ridge_won else "profile",
        hours,
        values,
        radiation="radiation" in candidates,
        limits=limits,
        usable=usable,
        location=location,
    )
    metrics.update(backtest)
    metrics["validation_mae_ridge_wh"] = _round(mae_ridge)

    if ridge_won:
        try:
            metrics["selected"] = "ridge"
            return TrainResult(fit("ridge", len(hours)), metrics, candidates, past)
        except ValueError:
            pass

    metrics["selected"] = "profile"
    metrics["reason"] = "ridge model did not beat the baseline"
    return TrainResult(profile, metrics, candidates, past)


def _radiation_candidate(
    hours: Sequence[HourInput], values: Sequence[float], usable: Sequence[bool]
) -> dict[str, Any] | None:
    """Fit the radiation model if the radiation of enough hours is known."""
    known = [
        (hour, value)
        for hour, value, ok in zip(hours, values, usable, strict=True)
        if ok and has_radiation(hour)
    ]
    if len(known) < MIN_DAYS_FOR_ML * 24:
        return None
    return _fit_radiation([hour for hour, _ in known], [value for _, value in known])


def _backtest(
    target: Target,
    kinds: Sequence[str],
    hours: Sequence[HourInput],
    values: Sequence[float],
    *,
    limits: Sequence[float | None],
    usable: Sequence[bool],
    location: Location,
) -> tuple[int, dict[str, dict[datetime, tuple[float, float]]]]:
    """Forecast the last weeks with models that only know the time before.

    Returns the number of weeks and, for each model kind, the (forecast,
    measured) pair of every hour. If the radiation model takes part, hours
    without known radiation are left out for all models.
    """
    known = [
        index
        for index, hour in enumerate(hours)
        if "radiation" not in kinds or has_radiation(hour)
    ]
    end = hours[-1].start
    pairs: dict[str, dict[datetime, tuple[float, float]]] = {k: {} for k in kinds}
    weeks = 0
    for week in range(BACKTEST_WEEKS):
        week_end = end - timedelta(days=7 * week)
        week_start = week_end - timedelta(days=7)
        past = [i for i in known if hours[i].start <= week_start and usable[i]]
        test = [i for i in known if week_start < hours[i].start <= week_end]
        if len(past) < MIN_DAYS_FOR_ML * 24 or not test:
            continue
        past_hours = [hours[i] for i in past]
        past_values = [values[i] for i in past]
        try:
            models = {
                kind: _fit_radiation(past_hours, past_values)
                if kind == "radiation"
                else (_fit_ridge if kind == "ridge" else _fit_profile)(
                    target, past_hours, past_values, location
                )
                for kind in kinds
            }
        except ValueError:
            continue
        for kind, model in models.items():
            predicted = predict(
                model, [hours[i] for i in test], location, [limits[i] for i in test]
            )
            for p, i in zip(predicted, test, strict=True):
                pairs[kind][hours[i].start] = (p, values[i])
        weeks += 1
    return weeks, pairs


def _by_day(
    pairs: Mapping[datetime, tuple[float, float]], location: Location
) -> dict[date, list[tuple[float, float]]]:
    """Group the pairs by local day, in the order of the hours."""
    days: dict[date, list[tuple[float, float]]] = defaultdict(list)
    for start, pair in sorted(pairs.items()):
        days[start.astimezone(location.time_zone).date()].append(pair)
    return days


def _whole_days(days: Mapping[date, list[tuple[float, float]]]) -> PastDays:
    """Return the complete days of 24 hours in a JSON serializable form."""
    return {
        day.isoformat(): [[round(p), round(a)] for p, a in pairs]
        for day, pairs in days.items()
        if len(pairs) == 24
    }


def _backtest_metrics(
    target: Target,
    standard: str,
    hours: Sequence[HourInput],
    values: Sequence[float],
    *,
    radiation: bool,
    limits: Sequence[float | None],
    usable: Sequence[bool],
    location: Location,
) -> tuple[dict[str, Any], dict[str, PastDays]]:
    """Forecast the last weeks in hindsight; returns metrics and past days.

    For PV, this compares the radiation model with the standard one, and the
    errors of the single days show how far the forecasts can be off.
    """
    if target == "pv" and not radiation:
        return {}, {}
    weeks, pairs = _backtest(
        target,
        ("radiation", standard) if radiation else (standard,),
        hours,
        values,
        limits=limits,
        usable=usable,
        location=location,
    )
    if weeks < MIN_BACKTEST_WEEKS:
        return {}, {}
    if target == "consumption":
        return {}, {"standard": _whole_days(_by_day(pairs[standard], location))}
    peak = learned_peak(values)
    ranges = {}
    past = {}
    errors = {}
    for kind, by_hour in pairs.items():
        name = "radiation" if kind == "radiation" else "standard"
        errors[name] = sum(abs(p - a) for p, a in by_hour.values()) / len(by_hour)
        days = _by_day(by_hour, location)
        past[name] = _whole_days(days)
        # Days with a change to or from summer time have 23 hours or more.
        if learned := ForecastRange.learn(
            [day for day in days.values() if len(day) >= 23], peak
        ):
            ranges[name] = learned.as_dict()
    metrics = {
        "ranges": ranges,
        "backtest_weeks": weeks,
        "backtest_mae_standard_wh": _round(errors["standard"]),
        "backtest_mae_radiation_wh": _round(errors["radiation"]),
    }
    return metrics, past


def past_scenarios(
    now: datetime,
    hours: Sequence[datetime],
    pv: Sequence[float],
    consumption: Sequence[float],
    *,
    past_pv: PastDays,
    past_consumption: PastDays,
    time_zone: tzinfo,
    peak: float,
    pv_limit: float | None = None,
) -> list[tuple[list[float], list[float]]]:
    """Return how PV and consumption may turn out, one scenario per past day.

    Each scenario assumes that today and tomorrow the forecasts will be as far
    off as on two consecutive past days. PV is scaled as a whole, because it is
    the clouds of the day that differ; consumption changes hour by hour.
    ``hours`` covers today and tomorrow, ``pv`` includes the correction by
    today's measurements, so only what is left after it counts for today.
    """
    today = now.astimezone(time_zone).date()
    current = now.astimezone(time_zone).hour
    offset = RANGE_DAY_OFFSET * peak
    local = [hour.astimezone(time_zone) for hour in hours]
    # Hours of today that are over play no role in the simulation.
    rest = [i for i, h in enumerate(local) if h.date() == today and h.hour >= current]
    following = [i for i, h in enumerate(local) if h.date() > today]
    totals = [sum(pv[i] for i in part) for part in (rest, following)]

    def ratio(day: Sequence[Sequence[float]], first: int) -> float:
        done, left = day[:first], day[first:]
        factor = intraday_factor([p for p, _ in done], [a for _, a in done], peak)
        return (sum(a for _, a in left) + offset) / (
            factor * sum(p for p, _ in left) + offset
        )

    scenarios = []
    for key in sorted(past_pv.keys() & past_consumption.keys()):
        after = (date.fromisoformat(key) + timedelta(days=1)).isoformat()
        if after not in past_pv or after not in past_consumption:
            continue
        scenario_pv = list(pv)
        scenario_consumption = list(consumption)
        for part, total, day, first in (
            (rest, totals[0], key, current),
            (following, totals[1], after, 0),
        ):
            if total > 0:
                expected = max(
                    0.0, (total + offset) * ratio(past_pv[day], first) - offset
                )
                for i in part:
                    value = pv[i] * expected / total
                    scenario_pv[i] = value if pv_limit is None else min(value, pv_limit)
            for i in part:
                forecast, measured = past_consumption[day][local[i].hour]
                scenario_consumption[i] = max(0.0, consumption[i] + measured - forecast)
        scenarios.append((scenario_pv, scenario_consumption))
    return scenarios


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)
