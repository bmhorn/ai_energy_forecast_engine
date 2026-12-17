"""Data update coordinator for the AI Energy Forecast Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.components.recorder import get_instance, history
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.components.weather import (
    ATTR_FORECAST_CLOUD_COVERAGE,
    ATTR_FORECAST_TEMP,
    ATTR_FORECAST_TIME,
    ATTR_WEATHER_CLOUD_COVERAGE,
    ATTR_WEATHER_TEMPERATURE,
    ATTR_WEATHER_TEMPERATURE_UNIT,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy, UnitOfTemperature
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    CONF_CONSUMPTION_ENTITY,
    CONF_PV_ENTITY,
    CONF_WEATHER_ENTITY,
    DAY_AHEAD_KEEP_DAYS,
    DOMAIN,
    HISTORY_DAYS,
    LOGGER,
    RETRAIN_INTERVAL,
    STORAGE_VERSION,
    TARGET_CONSUMPTION,
    TARGET_PV,
    UPDATE_INTERVAL,
    WEATHER_HISTORY_DAYS,
    WEATHER_LOG_DAYS,
)
from .model import HourInput, Location, mean_absolute_error, predict, train

type ForecastConfigEntry = ConfigEntry[ForecastCoordinator]
# (cloud fraction 0..1, temperature in °C). All temperatures are normalized to
# Celsius on input, so models and stored data do not depend on the unit system.
type Weather = tuple[float | None, float | None]

ONE_HOUR = timedelta(hours=1)


@dataclass(slots=True)
class ForecastData:
    """Result of one coordinator update."""

    hours: list[datetime]
    forecasts: dict[str, list[float]]
    models: dict[str, str | None]
    metrics: dict[str, dict[str, Any]]
    accuracy: dict[str, dict[str, Any] | None]
    trained_at: datetime | None
    weather_available: bool = False
    hourly: dict[str, dict[datetime, float]] = field(init=False)

    def __post_init__(self) -> None:
        """Index the forecasts by hour."""
        self.hourly = {
            target: dict(zip(self.hours, values, strict=True))
            for target, values in self.forecasts.items()
        }

    def energy_wh(self, target: str, start: datetime, end: datetime) -> float | None:
        """Return the forecast energy in Wh between start and end.

        Hours that are only partly inside the range count proportionally.
        """
        if (hourly := self.hourly.get(target)) is None:
            return None
        total = 0.0
        for hour_start, value in hourly.items():
            overlap = min(end, hour_start + ONE_HOUR) - max(start, hour_start)
            if overlap > timedelta(0):
                total += value * (overlap / ONE_HOUR)
        return total


def floor_hour(value: datetime) -> datetime:
    """Round a datetime down to the full hour."""
    return value.replace(minute=0, second=0, microsecond=0)


def hours_between(start: datetime, end: datetime) -> list[datetime]:
    """Return the UTC hour starts in [start, end)."""
    current = floor_hour(dt_util.as_utc(start))
    end = dt_util.as_utc(end)
    result = []
    while current < end:
        result.append(current)
        current += ONE_HOUR
    return result


def local_day_bounds(day: date) -> tuple[datetime, datetime]:
    """Return start and end of a local calendar day (DST-aware)."""
    return (
        dt_util.start_of_local_day(day),
        dt_util.start_of_local_day(day + timedelta(days=1)),
    )


def _cloud_fraction(value: Any) -> float | None:
    try:
        return min(1.0, max(0.0, float(value) / 100))
    except TypeError, ValueError:
        return None


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def to_celsius(value: Any, unit: str | None) -> float | None:
    """Convert a temperature in ``unit`` (°C, °F or K) to °C."""
    if (number := _float(value)) is None:
        return None
    if unit in (None, UnitOfTemperature.CELSIUS):
        return number
    try:
        return TemperatureConverter.convert(number, unit, UnitOfTemperature.CELSIUS)
    except HomeAssistantError:
        LOGGER.debug("Ignoring temperature with unknown unit %s", unit)
        return None


class ForecastCoordinator(DataUpdateCoordinator[ForecastData]):
    """Fetch history, train models and produce forecasts."""

    config_entry: ForecastConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ForecastConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.stored: dict[str, Any] = {}
        self._force_retrain = False

    # ------------------------------------------------------------------ #
    # Configuration
    # ------------------------------------------------------------------ #

    @property
    def config(self) -> dict[str, Any]:
        """Return the active configuration (options override setup data)."""
        return dict(self.config_entry.options or self.config_entry.data)

    @property
    def targets(self) -> dict[str, str]:
        """Return the configured targets mapped to their energy entity."""
        config = self.config
        return {
            target: config[key]
            for target, key in (
                (TARGET_PV, CONF_PV_ENTITY),
                (TARGET_CONSUMPTION, CONF_CONSUMPTION_ENTITY),
            )
            if config.get(key)
        }

    @property
    def weather_entity(self) -> str | None:
        """Return the configured weather entity."""
        return self.config.get(CONF_WEATHER_ENTITY) or None

    def weather_temperature_unit(self) -> str:
        """Return the unit the weather entity reports temperatures in.

        Weather entities convert their values to their ``temperature_unit``
        attribute, which follows the unit system unless the user overrides it.
        """
        state = self.hass.states.get(self.weather_entity or "")
        unit = state.attributes.get(ATTR_WEATHER_TEMPERATURE_UNIT) if state else None
        return unit or self.hass.config.units.temperature_unit

    @property
    def location(self) -> Location:
        """Return the location of this Home Assistant instance."""
        return Location(
            self.hass.config.latitude,
            self.hass.config.longitude,
            dt_util.get_default_time_zone(),
        )

    # ------------------------------------------------------------------ #
    # Update cycle
    # ------------------------------------------------------------------ #

    async def _async_setup(self) -> None:
        """Load persisted models and logs."""
        self.stored = await self.store.async_load() or {}
        for key in ("models", "metrics", "weather", "day_ahead", "accuracy"):
            self.stored.setdefault(key, {})

    async def async_retrain(self) -> None:
        """Retrain all models now."""
        self._force_retrain = True
        await self.async_refresh()

    async def _async_update_data(self) -> ForecastData:
        now = dt_util.utcnow()
        forecast_weather = await self._async_weather_forecast()
        self._log_current_weather(now, forecast_weather)

        if self._needs_training(now):
            await self._async_train(now)
            self._force_retrain = False

        today = dt_util.as_local(now).date()
        start, _ = local_day_bounds(today)
        _, end = local_day_bounds(today + timedelta(days=1))
        horizon = hours_between(start, end)
        logged = self.stored["weather"]
        inputs = [
            HourInput(
                hour,
                *forecast_weather.get(hour, logged.get(hour.isoformat(), (None, None))),
            )
            for hour in horizon
        ]

        forecasts: dict[str, list[float]] = {}
        for target in self.targets:
            if model := self.stored["models"].get(target):
                forecasts[target] = await self.hass.async_add_executor_job(
                    predict, model, inputs, self.location
                )

        self._remember_day_ahead(today + timedelta(days=1), horizon, forecasts)
        accuracy = {
            target: await self._async_accuracy(target, entity_id, today)
            for target, entity_id in self.targets.items()
        }
        self.store.async_delay_save(lambda: self.stored, 10)

        trained_at = self.stored.get("trained_at")
        return ForecastData(
            hours=horizon,
            forecasts=forecasts,
            models={
                target: (self.stored["models"].get(target) or {}).get("kind")
                for target in self.targets
            },
            metrics={t: self.stored["metrics"].get(t, {}) for t in self.targets},
            accuracy=accuracy,
            trained_at=dt_util.parse_datetime(trained_at) if trained_at else None,
            weather_available=bool(forecast_weather),
        )

    def _needs_training(self, now: datetime) -> bool:
        if self._force_retrain:
            return True
        models = self.stored["models"]
        if any(not models.get(target) for target in self.targets):
            return True
        trained_at = dt_util.parse_datetime(self.stored.get("trained_at") or "")
        return trained_at is None or now - trained_at >= RETRAIN_INTERVAL

    async def _async_train(self, now: datetime) -> None:
        end = floor_hour(now)
        start = end - timedelta(days=HISTORY_DAYS)
        weather = await self._async_weather_history(start, end)
        models: dict[str, Any] = {}
        metrics: dict[str, Any] = {}
        for target, entity_id in self.targets.items():
            energy = await self._async_energy_history(entity_id, start, end)
            hours = sorted(energy)
            inputs = [HourInput(h, *weather.get(h, (None, None))) for h in hours]
            result = await self.hass.async_add_executor_job(
                train, target, inputs, [energy[h] for h in hours], self.location
            )
            models[target] = result.model
            metrics[target] = result.metrics
            LOGGER.debug("Trained %s model for %s: %s", target, entity_id, metrics)
        self.stored["models"] = models
        self.stored["metrics"] = metrics
        self.stored["trained_at"] = now.isoformat()

    # ------------------------------------------------------------------ #
    # Energy history
    # ------------------------------------------------------------------ #

    async def _async_energy_history(
        self, entity_id: str, start: datetime, end: datetime
    ) -> dict[datetime, float]:
        """Return the hourly energy (Wh) of an entity from long-term statistics."""
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start,
            end,
            {entity_id},
            "hour",
            {"energy": UnitOfEnergy.WATT_HOUR},
            {"change"},
        )
        result: dict[datetime, float] = {}
        for row in stats.get(entity_id, []):
            change = row.get("change")
            # Negative changes are meter glitches, not real energy flows.
            if change is not None and change >= 0:
                result[dt_util.utc_from_timestamp(row["start"])] = change
        return result

    # ------------------------------------------------------------------ #
    # Weather
    # ------------------------------------------------------------------ #

    async def _async_weather_forecast(self) -> dict[datetime, Weather]:
        """Return the hourly weather forecast keyed by UTC hour start."""
        if not (entity_id := self.weather_entity):
            return {}
        try:
            response = await self.hass.services.async_call(
                "weather",
                "get_forecasts",
                {"entity_id": entity_id, "type": "hourly"},
                blocking=True,
                return_response=True,
            )
        except HomeAssistantError as err:
            LOGGER.warning("Could not get hourly forecast of %s: %s", entity_id, err)
            return {}
        unit = self.weather_temperature_unit()
        result: dict[datetime, Weather] = {}
        for item in (response or {}).get(entity_id, {}).get("forecast", []):
            when = dt_util.parse_datetime(str(item.get(ATTR_FORECAST_TIME)))
            if when is None:
                continue
            result[floor_hour(dt_util.as_utc(when))] = (
                _cloud_fraction(item.get(ATTR_FORECAST_CLOUD_COVERAGE)),
                to_celsius(item.get(ATTR_FORECAST_TEMP), unit),
            )
        return result

    def _log_current_weather(
        self, now: datetime, forecast: dict[datetime, Weather]
    ) -> None:
        """Keep the conditions of the current hour for later training."""
        if not (entity_id := self.weather_entity):
            return
        hour = floor_hour(now)
        weather = _weather_from_state(
            self.hass.states.get(entity_id), self.hass.config.units.temperature_unit
        )
        if weather == (None, None):
            weather = forecast.get(hour, (None, None))
        log: dict[str, Any] = self.stored["weather"]
        if weather != (None, None):
            log[hour.isoformat()] = list(weather)
        cutoff = (hour - timedelta(days=WEATHER_LOG_DAYS)).isoformat()
        for key in [key for key in log if key < cutoff]:
            del log[key]

    async def _async_weather_history(
        self, start: datetime, end: datetime
    ) -> dict[datetime, Weather]:
        """Return hourly weather from the integration's log and the recorder."""
        result: dict[datetime, Weather] = {}
        for key, value in self.stored["weather"].items():
            if (when := dt_util.parse_datetime(key)) is not None:
                result[when] = (value[0], value[1])
        if not (entity_id := self.weather_entity):
            return result

        recorder_start = max(start, end - timedelta(days=WEATHER_HISTORY_DAYS))
        states = await get_instance(self.hass).async_add_executor_job(
            history.state_changes_during_period,
            self.hass,
            recorder_start,
            end,
            entity_id,
        )
        for hour, weather in _hourly_weather_from_states(
            states.get(entity_id, []),
            recorder_start,
            end,
            self.hass.config.units.temperature_unit,
        ).items():
            result.setdefault(hour, weather)
        return result

    # ------------------------------------------------------------------ #
    # Day-ahead forecasts and accuracy
    # ------------------------------------------------------------------ #

    def _remember_day_ahead(
        self, day: date, horizon: list[datetime], forecasts: dict[str, list[float]]
    ) -> None:
        """Keep the latest forecast for ``day`` until that day begins.

        The value stored when the day starts is therefore the forecast issued
        on the previous day, which is what the accuracy sensors evaluate.
        """
        start, end = local_day_bounds(day)
        day_ahead: dict[str, Any] = self.stored["day_ahead"]
        day_ahead[day.isoformat()] = {
            target: {
                hour.isoformat(): round(value, 1)
                for hour, value in zip(horizon, values, strict=True)
                if start <= hour < end
            }
            for target, values in forecasts.items()
        }
        cutoff = (day - timedelta(days=DAY_AHEAD_KEEP_DAYS)).isoformat()
        for key in [key for key in day_ahead if key < cutoff]:
            del day_ahead[key]

    async def _async_accuracy(
        self, target: str, entity_id: str, today: date
    ) -> dict[str, Any] | None:
        """Compare yesterday's day-ahead forecast with the measured energy."""
        yesterday = (today - timedelta(days=1)).isoformat()
        cached = self.stored["accuracy"].get(target)
        if cached and cached.get("date") == yesterday:
            return cached
        forecast = self.stored["day_ahead"].get(yesterday, {}).get(target)
        if not forecast:
            return None

        start, end = local_day_bounds(today - timedelta(days=1))
        actual = await self._async_energy_history(entity_id, start, end)
        hours = [h for h in hours_between(start, end) if h.isoformat() in forecast]
        if not hours or any(h not in actual for h in hours):
            # Statistics of the last hour are compiled a few minutes late.
            return None

        predicted = [forecast[h.isoformat()] for h in hours]
        measured = [actual[h] for h in hours]
        result = {
            "date": yesterday,
            "mae_wh": round(mean_absolute_error(predicted, measured) or 0.0, 1),
            "forecast_kwh": round(sum(predicted) / 1000, 3),
            "actual_kwh": round(sum(measured) / 1000, 3),
        }
        self.stored["accuracy"][target] = result
        return result


def _weather_from_state(state: State | None, default_unit: str) -> Weather:
    if state is None:
        return (None, None)
    attributes = state.attributes
    return (
        _cloud_fraction(attributes.get(ATTR_WEATHER_CLOUD_COVERAGE)),
        to_celsius(
            attributes.get(ATTR_WEATHER_TEMPERATURE),
            attributes.get(ATTR_WEATHER_TEMPERATURE_UNIT) or default_unit,
        ),
    )


def _hourly_weather_from_states(
    states: list[State], start: datetime, end: datetime, default_unit: str
) -> dict[datetime, Weather]:
    """Carry the last known weather state forward into each hour."""
    result: dict[datetime, Weather] = {}
    ordered = sorted(states, key=lambda state: state.last_updated)
    index = 0
    current: Weather = (None, None)
    for hour in hours_between(start, end):
        middle = hour + timedelta(minutes=30)
        while index < len(ordered) and ordered[index].last_updated <= middle:
            current = _weather_from_state(ordered[index], default_unit)
            index += 1
        if current != (None, None):
            result[hour] = current
    return result
