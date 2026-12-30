"""Data update coordinator for the AI Energy Forecast Engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import math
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
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    EnergyConverter,
    PowerConverter,
    TemperatureConverter,
)

from .battery import (
    BatteryForecast,
    BatterySettings,
    is_released,
    learn_battery,
    learn_direct_share,
    learn_idle_loss,
    learn_release,
    simulate,
    simulate_scenarios,
)
from .const import (
    CANDIDATE_MIN_DAYS,
    CONF_AC_LIMIT,
    CONF_AC_LIMIT_ENTITY,
    CONF_BATTERY_CAPACITY,
    CONF_BATTERY_CAPACITY_ENTITY,
    CONF_BATTERY_CHARGE_ENTITY,
    CONF_BATTERY_DISCHARGE_ENTITY,
    CONF_BATTERY_EFFICIENCY,
    CONF_BATTERY_MAX_SOC_ENTITY,
    CONF_BATTERY_MIN_SOC_ENTITY,
    CONF_BATTERY_POWER,
    CONF_BATTERY_RELEASE_ENTITY,
    CONF_BATTERY_RELEASE_SOC,
    CONF_BATTERY_SOC_ENTITY,
    CONF_CONSUMPTION_ENTITY,
    CONF_EXCLUDED_ENTITIES,
    CONF_GRID_EXPORT_ENTITY,
    CONF_GRID_IMPORT_ENTITY,
    CONF_OPEN_METEO,
    CONF_PV_ENTITY,
    CONF_PV_LIMIT,
    CONF_PV_LIMIT_ENTITY,
    CONF_WEATHER_ENTITY,
    CONF_WORKDAY_ENTITY,
    DAY_AHEAD_KEEP_DAYS,
    DEFAULT_BATTERY_EFFICIENCY,
    DOMAIN,
    HISTORY_DAYS,
    ISSUE_NO_HISTORY,
    ISSUE_PV_LIMIT_EXCEEDED,
    LEARNED_CAPACITY_RANGE,
    LEARNED_PEAK_MARGIN,
    LOGGER,
    MAX_LEARNED_IDLE_LOSS,
    MIN_LEARNED_EFFICIENCY,
    RELEASE_LOOKBACK_DAYS,
    RETRAIN_INTERVAL,
    STORAGE_MINOR_VERSION,
    STORAGE_VERSION,
    TARGET_CONSUMPTION,
    TARGET_PV,
    TRAINING_VERSION,
    UPDATE_INTERVAL,
    WEATHER_HISTORY_DAYS,
    WEATHER_LOG_DAYS,
)
from .model import (
    ForecastRange,
    HourInput,
    Location,
    clear_sky_index,
    has_radiation,
    intraday_factor,
    mean_absolute_error,
    past_scenarios,
    predict,
    train,
    weighted_absolute_percentage_error,
)
from .open_meteo import OpenMeteoError, Weather, async_get_hourly

type ForecastConfigEntry = ConfigEntry[ForecastCoordinator]
# All temperatures are normalized to Celsius on input, so models and stored data
# do not depend on the unit system.
NO_WEATHER = Weather()
# Forecasts recorded for comparison, stored next to the delivered one.
VARIANT_PROFILE = "profile"
VARIANT_STANDARD = "standard"
VARIANT_RADIATION = "radiation"

ONE_HOUR = timedelta(hours=1)
BATTERY_CACHE_TIME = timedelta(minutes=1)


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
    weather_source: str | None = None
    actual: dict[str, dict[datetime, float]] = field(default_factory=dict)
    # Evaluated day-ahead forecasts of the last days, oldest first.
    accuracy_history: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # Measured state of charge (%) at the end of today's finished hours.
    battery_actual: dict[datetime, float] = field(default_factory=dict)
    # How much better than the baseline the recorded forecasts were.
    skill: dict[str, dict[str, Any] | None] = field(default_factory=dict)
    # Correction of today's remaining PV forecast by today's measurements.
    intraday_factor: float | None = None
    # How far the PV forecast can be off, None until enough days are known.
    pv_range: ForecastRange | None = None
    pv_limit_wh: float | None = None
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


def variant_key(target: str, variant: str) -> str:
    """Return the storage key of a forecast recorded for comparison."""
    return f"{target}:{variant}"


def hour_input(hour: datetime, weather: Weather, day_off: bool | None) -> HourInput:
    """Combine the conditions of one hour for the models."""
    return HourInput(
        hour,
        weather.cloud,
        weather.temperature,
        day_off=day_off,
        direct=weather.direct,
        diffuse=weather.diffuse,
    )


def compare_errors(
    history: list[dict[str, Any]], reference: list[dict[str, Any]]
) -> tuple[int, float, float]:
    """Return the common days and the summed errors of two forecasts on them."""
    errors = {day["date"]: day["mae_wh"] for day in reference}
    common = [day for day in history if day["date"] in errors]
    return (
        len(common),
        sum(day["mae_wh"] for day in common),
        sum(errors[day["date"]] for day in common),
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


def power_in_watts(state: State | None) -> float | None:
    """Return a power state in W, or None if it is unknown or not a power."""
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return None
    if (value := _float(state.state)) is None:
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) or UnitOfPower.WATT
    if unit not in PowerConverter.VALID_UNITS:
        return None
    return PowerConverter.convert(value, unit, UnitOfPower.WATT)


def state_value(state: State | None) -> float | None:
    """Return the finite numeric value of a state, or None."""
    value = None if state is None else _float(state.state)
    return value if value is not None and math.isfinite(value) else None


def energy_in_wh(state: State | None) -> float | None:
    """Return an energy state in Wh; a missing unit means kWh."""
    if (value := state_value(state)) is None:
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) or UnitOfEnergy.KILO_WATT_HOUR
    if unit not in EnergyConverter.VALID_UNITS:
        return None
    return EnergyConverter.convert(value, unit, UnitOfEnergy.WATT_HOUR)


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


class ForecastStore(Store[dict[str, Any]]):
    """Persisted models, logs and day-ahead forecasts of one config entry."""

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Migrate stored data from older versions."""
        if old_major_version > STORAGE_VERSION:
            raise NotImplementedError
        data = dict(old_data)
        if old_minor_version < 3:
            # Up to 0.4, "accuracy" held only yesterday's result per target;
            # it now holds one result per day and is rebuilt from the stored
            # day-ahead forecasts. Before 0.2, models also lack
            # "trained_config" and are retrained automatically.
            data.pop("accuracy", None)
        return data


def forecast_store(hass: HomeAssistant, entry_id: str) -> ForecastStore:
    """Return the store of a config entry."""
    return ForecastStore(
        hass,
        STORAGE_VERSION,
        f"{DOMAIN}.{entry_id}",
        minor_version=STORAGE_MINOR_VERSION,
    )


def issue_id(entry_id: str, target: str) -> str:
    """Return the repair issue id for a target without history."""
    return f"{ISSUE_NO_HISTORY}_{entry_id}_{target}"


def pv_limit_issue_id(entry_id: str) -> str:
    """Return the repair issue id for a PV limit refuted by measurements."""
    return f"{ISSUE_PV_LIMIT_EXCEEDED}_{entry_id}"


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
        self.store = forecast_store(hass, entry.entry_id)
        self.stored: dict[str, Any] = {}
        self._force_retrain = False
        self._day_off_cache: dict[date, bool] = {}
        self._weather_source: str | None = None
        self._open_meteo_failed = False
        # State of charge and discharge of the last days, for the release.
        self._battery_cache: tuple[Any, datetime, BatteryForecast] | None = None
        self._release_history: tuple[
            dict[datetime, tuple[float, float]], dict[datetime, float]
        ] = ({}, {})

    # ------------------------------------------------------------------ #
    # Configuration
    # ------------------------------------------------------------------ #

    @property
    def config(self) -> dict[str, Any]:
        """Return the active configuration (options override setup data)."""
        return dict(self.config_entry.options or self.config_entry.data)

    @property
    def targets(self) -> dict[str, str]:
        """Return the configured targets mapped to their main energy entity.

        With the grid balance, consumption is represented by the grid import.
        """
        config = self.config
        result = {}
        if pv := config.get(CONF_PV_ENTITY):
            result[TARGET_PV] = pv
        if consumption := (
            config.get(CONF_CONSUMPTION_ENTITY) or config.get(CONF_GRID_IMPORT_ENTITY)
        ):
            result[TARGET_CONSUMPTION] = consumption
        return result

    @property
    def grid_balance(self) -> dict[str, list[str]] | None:
        """Return the meters that add up to the consumption, or None.

        Consumption = grid import + PV + battery discharge
                      - grid export - battery charge.
        """
        config = self.config
        if config.get(CONF_CONSUMPTION_ENTITY) or not (
            config.get(CONF_GRID_IMPORT_ENTITY) and config.get(CONF_PV_ENTITY)
        ):
            return None
        return {
            "add": [
                config[key]
                for key in (
                    CONF_GRID_IMPORT_ENTITY,
                    CONF_PV_ENTITY,
                    CONF_BATTERY_DISCHARGE_ENTITY,
                )
                if config.get(key)
            ],
            "subtract": [
                config[key]
                for key in (CONF_GRID_EXPORT_ENTITY, CONF_BATTERY_CHARGE_ENTITY)
                if config.get(key)
            ],
        }

    @property
    def weather_entity(self) -> str | None:
        """Return the configured weather entity."""
        return self.config.get(CONF_WEATHER_ENTITY) or None

    @property
    def use_open_meteo(self) -> bool:
        """Return whether weather comes from Open-Meteo."""
        return bool(self.config.get(CONF_OPEN_METEO))

    @property
    def pv_limit_wh(self) -> float | None:
        """Return the fixed PV limit as energy per hour (W for one hour)."""
        limit = self.config.get(CONF_PV_LIMIT)
        return float(limit) if limit else None

    @property
    def pv_limit_entity(self) -> str | None:
        """Return the entity that holds the current PV power limit."""
        return self.config.get(CONF_PV_LIMIT_ENTITY) or None

    def current_pv_limit_wh(self) -> float | None:
        """Return the PV limit to apply to the forecast.

        The future limit is unknown, so the entity's current value is used;
        the fixed value is the fallback while the entity has no valid state.
        Once measurements have refuted the limit, the learned peak replaces it.
        """
        metrics = self.stored.get("metrics", {}).get(TARGET_PV) or {}
        if metrics.get("limit_exceeded") and (peak := metrics.get("learned_peak_w")):
            return max(self.pv_limit_wh or 0.0, peak * LEARNED_PEAK_MARGIN)
        if entity_id := self.pv_limit_entity:
            limit = power_in_watts(self.hass.states.get(entity_id))
            if limit is not None:
                return limit
        return self.pv_limit_wh

    @property
    def excluded_entities(self) -> list[str]:
        """Return the large consumers subtracted from the consumption."""
        return sorted(self.config.get(CONF_EXCLUDED_ENTITIES) or [])

    @property
    def workday_entity(self) -> str | None:
        """Return the workday sensor that marks holidays."""
        return self.config.get(CONF_WORKDAY_ENTITY) or None

    @property
    def battery_soc_entity(self) -> str | None:
        """Return the state-of-charge entity; set when the battery is forecast."""
        if TARGET_PV not in self.targets or TARGET_CONSUMPTION not in self.targets:
            return None
        return self.config.get(CONF_BATTERY_SOC_ENTITY) or None

    def _known_min_soc(self) -> float | None:
        """Return the minimum state of charge (%), None while it is unavailable.

        At startup, the entity may not be available yet. Taking 0 % instead
        would teach a wrong discharge release.
        """
        entity_id = self.config.get(CONF_BATTERY_MIN_SOC_ENTITY)
        if entity_id and state_value(self.hass.states.get(entity_id)) is None:
            return None
        return self._battery_soc_limits()[0]

    def _battery_soc_limits(self) -> tuple[float, float]:
        """Return the minimum and maximum state of charge (%)."""
        limits = []
        for key, default in (
            (CONF_BATTERY_MIN_SOC_ENTITY, 0.0),
            (CONF_BATTERY_MAX_SOC_ENTITY, 100.0),
        ):
            value = None
            if entity_id := self.config.get(key):
                value = state_value(self.hass.states.get(entity_id))
            limits.append(default if value is None else min(max(value, 0.0), 100.0))
        min_soc, max_soc = limits
        return (min_soc, max_soc) if min_soc < max_soc else (0.0, 100.0)

    def _release_soc(self) -> float | None:
        """Return the state of charge (%) that releases the discharge.

        Controllers release above the configured value, and the state of charge
        is reported in whole percent: above 40 % means from 41 % on. The learned
        value is the state of charge at which the release was observed.
        """
        if configured := self.config.get(CONF_BATTERY_RELEASE_SOC):
            return min(float(configured) + 1, 100.0)
        return (self.stored.get("battery") or {}).get("release_soc")

    def battery_release(self) -> tuple[float | None, bool]:
        """Return the threshold of the discharge release and the current state.

        A configured entity knows the state best; without a valid one, it is
        derived from the measurements.
        """
        threshold = self._release_soc()
        if entity_id := self.config.get(CONF_BATTERY_RELEASE_ENTITY):
            state = self.hass.states.get(entity_id)
            if state is not None and state.state in (STATE_ON, STATE_OFF):
                return threshold, state.state == STATE_ON
        min_soc = self._known_min_soc()
        if threshold and self.battery_meters and min_soc is not None:
            soc, discharged = self._release_history
            return threshold, is_released(soc, discharged, threshold, min_soc)
        # The usual discharge on demand.
        return None, True

    def battery_settings(self) -> BatterySettings | None:
        """Return the current battery limits, or None while they are unknown."""
        config = self.config
        capacity = None
        if entity_id := config.get(CONF_BATTERY_CAPACITY_ENTITY):
            capacity = energy_in_wh(self.hass.states.get(entity_id))
        if not capacity and config.get(CONF_BATTERY_CAPACITY):
            capacity = float(config[CONF_BATTERY_CAPACITY]) * 1000
        if not capacity or capacity <= 0:
            return None
        min_soc, max_soc = self._battery_soc_limits()
        power = config.get(CONF_BATTERY_POWER)
        efficiency = (
            float(config.get(CONF_BATTERY_EFFICIENCY, DEFAULT_BATTERY_EFFICIENCY)) / 100
        )
        # The configured values are the starting point until enough has been
        # measured; implausible results (e.g. wrong sensors) are ignored.
        direct_share = 1.0
        idle_loss = 0.0
        if learned := self.stored.get("battery"):
            low, high = LEARNED_CAPACITY_RANGE
            if (
                low * capacity <= learned["capacity_wh"] <= high * capacity
                and learned["efficiency"] >= MIN_LEARNED_EFFICIENCY
            ):
                capacity = learned["capacity_wh"]
                efficiency = learned["efficiency"]
                # Only used together: without the direct share, too little is
                # charged, which the missing loss partly makes up for.
                share = learned.get("direct_share")
                loss = learned.get("idle_loss_percent_per_hour")
                if share is not None:
                    direct_share = share
                    if loss is not None and loss <= MAX_LEARNED_IDLE_LOSS:
                        idle_loss = loss / 100 * capacity
        release_soc, released = self.battery_release()
        return BatterySettings(
            capacity_wh=capacity,
            min_soc=min_soc,
            max_soc=max_soc,
            max_power_w=float(power) if power else None,
            efficiency=efficiency,
            ac_limit_w=self._ac_limit_w(),
            release_soc=release_soc,
            released=released,
            direct_share=direct_share,
            idle_loss_w=idle_loss,
        )

    def _ac_limit_w(self) -> float | None:
        """Return the AC output limit of the inverter, or None."""
        config = self.config
        limit = None
        if entity_id := config.get(CONF_AC_LIMIT_ENTITY):
            limit = power_in_watts(self.hass.states.get(entity_id))
        if limit is None and config.get(CONF_AC_LIMIT):
            limit = float(config[CONF_AC_LIMIT])
        return limit

    def battery_forecast(self, now: datetime) -> BatteryForecast | None:
        """Simulate the battery from its current state of charge.

        Cheap enough to run whenever a sensor writes its state, so the
        forecast follows the real state of charge between model updates.
        """
        if (
            not (entity_id := self.battery_soc_entity)
            or self.data is None
            or (soc := state_value(self.hass.states.get(entity_id))) is None
            or (settings := self.battery_settings()) is None
        ):
            return None
        forecasts = self.data.forecasts
        if TARGET_PV not in forecasts or TARGET_CONSUMPTION not in forecasts:
            return None
        # All battery sensors ask at about the same time.
        key = (self.data, soc, settings)
        if (cache := self._battery_cache) is not None:
            (data, *inputs), cached_at, cached = cache
            if (
                data is self.data
                and inputs == [soc, settings]
                and abs(now - cached_at) < BATTERY_CACHE_TIME
            ):
                return cached
        soc = min(max(soc, 0.0), 100.0)
        result = simulate_scenarios(
            now,
            soc,
            hours=self.data.hours,
            scenarios=self._battery_scenarios(now),
            settings=settings,
        ) or simulate(
            now,
            soc,
            hours=self.data.hours,
            pv_wh=forecasts[TARGET_PV],
            consumption_wh=forecasts[TARGET_CONSUMPTION],
            settings=settings,
        )
        self._battery_cache = (key, now, result)
        return result

    def _battery_scenarios(
        self, now: datetime
    ) -> list[tuple[list[float], list[float]]]:
        """Return how the energy forecasts may turn out, judging by past days."""
        data = self.data
        past = self.stored["past_days"]
        kind = (
            VARIANT_RADIATION
            if data.models.get(TARGET_PV) == VARIANT_RADIATION
            else VARIANT_STANDARD
        )
        past_pv = (past.get(TARGET_PV) or {}).get(kind)
        past_consumption = (past.get(TARGET_CONSUMPTION) or {}).get(VARIANT_STANDARD)
        peak = (self.stored["metrics"].get(TARGET_PV) or {}).get("learned_peak_w")
        if not past_pv or not past_consumption or not peak:
            return []
        return past_scenarios(
            now,
            data.hours,
            data.forecasts[TARGET_PV],
            data.forecasts[TARGET_CONSUMPTION],
            past_pv=past_pv,
            past_consumption=past_consumption,
            time_zone=self.location.time_zone,
            peak=peak,
            pv_limit=data.pv_limit_wh,
        )

    @property
    def training_config(self) -> dict[str, Any]:
        """Return everything a trained model depends on."""
        return {
            "version": TRAINING_VERSION,
            "targets": self.targets,
            "weather": self.weather_entity,
            "open_meteo": self.use_open_meteo,
            "pv_limit_wh": self.pv_limit_wh,
            "pv_limit_entity": self.pv_limit_entity,
            "excluded": self.excluded_entities,
            "grid_balance": self.grid_balance,
            "workday": self.workday_entity,
            "battery": self.battery_meters,
        }

    @property
    def battery_meters(self) -> list[str] | None:
        """Return the entities the battery is learned from, or None."""
        config = self.config
        meters = [
            self.battery_soc_entity,
            config.get(CONF_BATTERY_CHARGE_ENTITY),
            config.get(CONF_BATTERY_DISCHARGE_ENTITY),
        ]
        return [meter for meter in meters if meter] if all(meters) else None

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
        for key in (
            "models",
            "candidates",
            "metrics",
            "past_days",
            "weather",
            "day_ahead",
            "accuracy",
        ):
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
        days_off = await self._async_days_off(horizon)
        inputs = [
            hour_input(
                hour,
                forecast_weather.get(hour)
                or Weather(*logged.get(hour.isoformat(), NO_WEATHER)),
                days_off.get(dt_util.as_local(hour).date()),
            )
            for hour in horizon
        ]

        forecasts, variants, kinds = await self._async_predict(inputs)
        self._remember_day_ahead(
            today + timedelta(days=1), horizon, {**forecasts, **variants}
        )
        # Measured energy of today's finished hours, computed like the
        # training data (grid balance, large consumers subtracted).
        actual = {
            target: await self._async_target_history(
                target, entity_id, start, floor_hour(now)
            )
            for target, entity_id in self.targets.items()
        }
        factor = self._correct_today(
            now, horizon, forecasts, actual.get(TARGET_PV, {}), today
        )
        battery_actual = (
            await self._async_soc_history(entity_id, start, floor_hour(now))
            if (entity_id := self.battery_soc_entity)
            else {}
        )
        await self._async_update_release(now)
        accuracy_history = {
            target: await self._async_accuracy(target, entity_id, today)
            for target, entity_id in self.targets.items()
        }
        skill = {}
        for target in self.targets:
            days, error, reference = compare_errors(
                accuracy_history[target],
                self._evaluated(variant_key(target, VARIANT_PROFILE)),
            )
            skill[target] = (
                {"percent": round((1 - error / reference) * 100, 1), "days": days}
                if reference > 0
                else None
            )
        yesterday = (today - timedelta(days=1)).isoformat()
        accuracy = {
            target: next((r for r in history if r["date"] == yesterday), None)
            for target, history in accuracy_history.items()
        }
        self.store.async_delay_save(lambda: self.stored, 10)

        trained_at = self.stored.get("trained_at")
        return ForecastData(
            hours=horizon,
            forecasts=forecasts,
            models={target: kinds.get(target) for target in self.targets},
            metrics={t: self.stored["metrics"].get(t, {}) for t in self.targets},
            accuracy=accuracy,
            accuracy_history=accuracy_history,
            battery_actual=battery_actual,
            actual=actual,
            skill=skill,
            intraday_factor=factor,
            pv_range=self._pv_range(kinds.get(TARGET_PV)),
            pv_limit_wh=self.current_pv_limit_wh(),
            trained_at=dt_util.parse_datetime(trained_at) if trained_at else None,
            weather_available=bool(forecast_weather),
            weather_source=self._weather_source if forecast_weather else None,
        )

    async def _async_predict(
        self, inputs: list[HourInput]
    ) -> tuple[dict[str, list[float]], dict[str, list[float]], dict[str, str]]:
        """Return the forecasts, their variants for comparison and model kinds."""
        forecasts: dict[str, list[float]] = {}
        variants: dict[str, list[float]] = {}
        kinds: dict[str, str] = {}
        location = self.location
        for target in self.targets:
            if not (model := self.stored["models"].get(target)):
                continue
            limit = self.current_pv_limit_wh() if target == TARGET_PV else None
            candidates = dict(self.stored["candidates"].get(target) or {})
            if any(
                not has_radiation(hour) and clear_sky_index(location, hour.start) > 0
                for hour in inputs
            ):
                # The fallback weather has no radiation.
                candidates.pop(VARIANT_RADIATION, None)
            for variant, candidate in (
                (VARIANT_STANDARD, model),
                *candidates.items(),
            ):
                variants[
                    variant_key(target, variant)
                ] = await self.hass.async_add_executor_job(
                    predict, candidate, inputs, location, [limit] * len(inputs)
                )
            use_radiation = (
                VARIANT_RADIATION in candidates and self.radiation_is_better()
            )
            selected = VARIANT_RADIATION if use_radiation else VARIANT_STANDARD
            forecasts[target] = list(variants[variant_key(target, selected)])
            kinds[target] = VARIANT_RADIATION if use_radiation else model["kind"]
        return forecasts, variants, kinds

    def _pv_range(self, kind: str | None) -> ForecastRange | None:
        """Return the learned range of the active PV model."""
        ranges = (self.stored["metrics"].get(TARGET_PV) or {}).get("ranges") or {}
        learned = ranges.get(
            VARIANT_RADIATION if kind == VARIANT_RADIATION else VARIANT_STANDARD
        )
        return ForecastRange.from_dict(learned) if learned else None

    def radiation_comparison(self) -> tuple[int, float, float]:
        """Compare radiation and cloud model: days, and the error of each."""
        return compare_errors(
            self._evaluated(variant_key(TARGET_PV, VARIANT_RADIATION)),
            self._evaluated(variant_key(TARGET_PV, VARIANT_STANDARD)),
        )

    def radiation_is_better(self) -> bool:
        """Return whether the radiation model forecasts better.

        Real forecasts decide once there are enough of them, until then the
        backtest on the history.
        """
        days, radiation, standard = self.radiation_comparison()
        if days >= CANDIDATE_MIN_DAYS:
            return radiation < standard
        metrics = self.stored["metrics"].get(TARGET_PV) or {}
        backtest = metrics.get("backtest_mae_radiation_wh")
        return backtest is not None and backtest < metrics["backtest_mae_standard_wh"]

    def _correct_today(
        self,
        now: datetime,
        horizon: list[datetime],
        forecasts: dict[str, list[float]],
        actual: dict[datetime, float],
        today: date,
    ) -> float | None:
        """Scale the rest of today's PV forecast by what was measured so far.

        Clouds that are thicker or thinner than forecast tend to stay so for
        the day. For consumption, the same correction makes it worse.
        """
        peak = (self.stored["metrics"].get(TARGET_PV) or {}).get("learned_peak_w")
        if not peak or not actual or not (values := forecasts.get(TARGET_PV)):
            return None
        finished = [i for i, hour in enumerate(horizon) if hour in actual]
        factor = intraday_factor(
            [values[i] for i in finished], [actual[horizon[i]] for i in finished], peak
        )
        current = floor_hour(now)
        _, end = local_day_bounds(today)
        limit = self.current_pv_limit_wh()
        for index, hour in enumerate(horizon):
            if current <= hour < end:
                value = values[index] * factor
                values[index] = value if limit is None else min(value, limit)
        return round(factor, 2)

    def _needs_training(self, now: datetime) -> bool:
        if self._force_retrain:
            return True
        models = self.stored["models"]
        if any(not models.get(target) for target in self.targets):
            return True
        if self.stored.get("trained_config") != self.training_config:
            return True
        battery = self.stored.get("battery") or {}
        if battery.get("release_pending") and self._known_min_soc() is not None:
            return True
        trained_at = dt_util.parse_datetime(self.stored.get("trained_at") or "")
        return trained_at is None or now - trained_at >= RETRAIN_INTERVAL

    async def _async_train(self, now: datetime) -> None:
        end = floor_hour(now)
        start = end - timedelta(days=HISTORY_DAYS)
        weather = await self._async_weather_history(start, end)
        days_off = await self._async_days_off(hours_between(start, end))
        models: dict[str, Any] = {}
        candidates: dict[str, Any] = {}
        metrics: dict[str, Any] = {}
        past_days: dict[str, Any] = {}
        energies: dict[str, dict[datetime, float]] = {}
        for target, entity_id in self.targets.items():
            energy = await self._async_target_history(target, entity_id, start, end)
            energies[target] = energy
            hours = sorted(energy)
            inputs = [
                hour_input(
                    h,
                    weather.get(h, NO_WEATHER),
                    days_off.get(dt_util.as_local(h).date()),
                )
                for h in hours
            ]
            result = await self.hass.async_add_executor_job(
                train,
                target,
                inputs,
                [energy[h] for h in hours],
                self.location,
                await self._async_pv_limits(hours) if target == TARGET_PV else None,
            )
            models[target] = result.model
            candidates[target] = result.candidates
            metrics[target] = result.metrics
            past_days[target] = result.past
            self._update_history_issue(target, entity_id, has_history=bool(hours))
            LOGGER.debug("Trained %s model for %s: %s", target, entity_id, metrics)
        self.stored["models"] = models
        self.stored["candidates"] = candidates
        self.stored["metrics"] = metrics
        self.stored["past_days"] = past_days
        self.stored["trained_at"] = now.isoformat()
        self.stored["trained_config"] = self.training_config
        self.stored["battery"] = await self._async_learn_battery(start, end, energies)
        self._update_limit_issue()
        for target in (TARGET_PV, TARGET_CONSUMPTION):
            if target not in self.targets:
                ir.async_delete_issue(
                    self.hass, DOMAIN, issue_id(self.config_entry.entry_id, target)
                )

    async def _async_learn_battery(
        self,
        start: datetime,
        end: datetime,
        energies: dict[str, dict[datetime, float]],
    ) -> dict[str, Any] | None:
        """Learn the battery's real properties and use, None without data."""
        if not (meters := self.battery_meters):
            return None
        soc_entity, charge, discharge = meters
        soc = await self._async_soc_statistics(soc_entity, start, end)
        mean_soc = {hour: mean for hour, (mean, _) in soc.items()}
        export = self.config.get(CONF_GRID_EXPORT_ENTITY)
        energy = await self._async_energy_histories(
            [charge, discharge, *([export] if export else [])], start, end
        )
        learned = await self.hass.async_add_executor_job(
            learn_battery, mean_soc, energy[charge], energy[discharge]
        )
        if learned is None:
            return None
        idle_loss = learn_idle_loss(mean_soc, energy[charge], energy[discharge])
        direct_share = learn_direct_share(
            mean_soc,
            energy[charge],
            energy[discharge],
            pv=energies.get(TARGET_PV, {}),
            consumption=energies.get(TARGET_CONSUMPTION, {}),
            exported=energy[export] if export else {},
        )
        pv = energies.get(TARGET_PV, {})
        min_soc = self._known_min_soc()
        release_soc = None
        if min_soc is not None:
            release_soc = learn_release(
                soc,
                energy[discharge],
                {
                    hour: value - pv[hour]
                    for hour, value in energies.get(TARGET_CONSUMPTION, {}).items()
                    if hour in pv
                },
                min_soc,
            )
        return {
            # Train again as soon as the minimum state of charge is known.
            "release_pending": min_soc is None,
            "release_soc": None if release_soc is None else round(release_soc),
            "capacity_wh": round(learned.capacity_wh),
            "efficiency": round(learned.efficiency, 3),
            "windows": learned.windows,
            "idle_loss_percent_per_hour": (
                None if idle_loss is None else round(idle_loss, 3)
            ),
            "direct_share": None if direct_share is None else round(direct_share, 2),
        }

    async def _async_soc_statistics(
        self, entity_id: str, start: datetime, end: datetime
    ) -> dict[datetime, tuple[float, float]]:
        """Return mean and maximum state of charge (%) of each hour."""
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start,
            end,
            {entity_id},
            "hour",
            None,
            {"mean", "max"},
        )
        return {
            dt_util.utc_from_timestamp(row["start"]): (row["mean"], row["max"])
            for row in stats.get(entity_id, [])
            if row.get("mean") is not None and row.get("max") is not None
        }

    async def _async_update_release(self, now: datetime) -> None:
        """Fetch the last days, which show whether the discharge is released."""
        if not self._release_soc() or not (meters := self.battery_meters):
            return
        soc_entity, _, discharge = meters
        start = floor_hour(now) - timedelta(days=RELEASE_LOOKBACK_DAYS)
        self._release_history = (
            await self._async_soc_statistics(soc_entity, start, now),
            await self._async_energy_history(discharge, start, now),
        )

    def _update_limit_issue(self) -> None:
        """Show a repair issue if the limit entity does not limit the PV system.

        A fixed value is only a starting point and is replaced silently.
        """
        issue = pv_limit_issue_id(self.config_entry.entry_id)
        metrics = self.stored["metrics"].get(TARGET_PV) or {}
        if not self.pv_limit_entity or not metrics.get("limit_exceeded"):
            ir.async_delete_issue(self.hass, DOMAIN, issue)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_PV_LIMIT_EXCEEDED,
            translation_placeholders={
                "entity_id": self.pv_limit_entity,
                "peak": str(metrics.get("learned_peak_w")),
                "title": self.config_entry.title,
            },
        )

    def _update_history_issue(
        self, target: str, entity_id: str, *, has_history: bool
    ) -> None:
        """Show a repair issue while a sensor has no long-term statistics."""
        issue = issue_id(self.config_entry.entry_id, target)
        if has_history:
            ir.async_delete_issue(self.hass, DOMAIN, issue)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_NO_HISTORY,
            translation_placeholders={
                "entity_id": entity_id,
                "title": self.config_entry.title,
            },
        )

    # ------------------------------------------------------------------ #
    # Energy history
    # ------------------------------------------------------------------ #

    async def _async_pv_limits(self, hours: list[datetime]) -> list[float | None]:
        """Return the PV limit (Wh) that applied in each hour."""
        fixed = self.pv_limit_wh
        if not hours or not (entity_id := self.pv_limit_entity):
            return [fixed] * len(hours)
        history = await self._async_power_history(
            entity_id, hours[0], hours[-1] + ONE_HOUR
        )
        return [history.get(hour, fixed) for hour in hours]

    async def _async_power_history(
        self, entity_id: str, start: datetime, end: datetime
    ) -> dict[datetime, float]:
        """Return the hourly mean power (W) of an entity.

        Long-term statistics (time-weighted means, kept for years) are used
        where the entity has them; otherwise the recorder state history fills
        in with the value valid in the middle of each hour.
        """
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start,
            end,
            {entity_id},
            "hour",
            {"power": UnitOfPower.WATT},
            {"mean"},
        )
        result: dict[datetime, float] = {
            dt_util.utc_from_timestamp(row["start"]): row["mean"]
            for row in stats.get(entity_id, [])
            if row.get("mean") is not None
        }
        states = await get_instance(self.hass).async_add_executor_job(
            history.state_changes_during_period,
            self.hass,
            start - ONE_HOUR,
            end,
            entity_id,
        )
        ordered = sorted(states.get(entity_id, []), key=lambda s: s.last_updated)
        index = 0
        current: float | None = None
        for hour in hours_between(start, end):
            middle = hour + timedelta(minutes=30)
            while index < len(ordered) and ordered[index].last_updated <= middle:
                current = power_in_watts(ordered[index])
                index += 1
            if current is not None:
                result.setdefault(hour, current)
        return result

    async def _async_soc_history(
        self, entity_id: str, start: datetime, end: datetime
    ) -> dict[datetime, float]:
        """Return the state of charge (%) at the end of each finished hour."""
        states = await get_instance(self.hass).async_add_executor_job(
            history.state_changes_during_period,
            self.hass,
            start - ONE_HOUR,
            end,
            entity_id,
        )
        ordered = sorted(states.get(entity_id, []), key=lambda s: s.last_updated)
        result: dict[datetime, float] = {}
        index = 0
        current: float | None = None
        for hour in hours_between(start, end):
            while index < len(ordered) and ordered[index].last_updated <= (
                hour + ONE_HOUR
            ):
                current = state_value(ordered[index])
                index += 1
            if current is not None:
                result[hour] = current
        return result

    async def _async_target_history(
        self, target: str, entity_id: str, start: datetime, end: datetime
    ) -> dict[datetime, float]:
        """Return the hourly energy (Wh) the model learns for a target.

        For consumption, the configured large consumers (wallbox, heat pump,
        ...) are subtracted: their usage is driven by decisions, not by time
        and weather, and would spoil the forecast of the base load.
        """
        if target == TARGET_CONSUMPTION and (balance := self.grid_balance):
            energy = await self._async_balance_history(balance, start, end)
        else:
            energy = await self._async_energy_history(entity_id, start, end)
        if target != TARGET_CONSUMPTION:
            return energy
        for excluded in self.excluded_entities:
            used = await self._async_energy_history(excluded, start, end)
            for hour, value in energy.items():
                energy[hour] = max(0.0, value - used.get(hour, 0.0))
        return energy

    async def _async_balance_history(
        self, balance: dict[str, list[str]], start: datetime, end: datetime
    ) -> dict[datetime, float]:
        """Return the household consumption from the grid balance (Wh).

        Hourly statistics of all meters cover the same hours, so the balance
        is free of the timing offsets a template sensor would have. Hours in
        which a meter has no value are skipped rather than guessed.
        """
        meters = [*balance["add"], *balance["subtract"]]
        series = await self._async_energy_histories(meters, start, end)
        hours = set.intersection(*(set(series[meter]) for meter in meters))
        result: dict[datetime, float] = {}
        for hour in hours:
            value = sum(series[m][hour] for m in balance["add"]) - sum(
                series[m][hour] for m in balance["subtract"]
            )
            result[hour] = max(0.0, value)
        return result

    async def _async_days_off(self, hours: list[datetime]) -> dict[date, bool]:
        """Return which local days are days off according to the workday sensor."""
        if not (entity_id := self.workday_entity):
            return {}
        days = {dt_util.as_local(hour).date() for hour in hours}
        for day in sorted(days - self._day_off_cache.keys()):
            try:
                response = await self.hass.services.async_call(
                    "workday",
                    "check_date",
                    {"entity_id": entity_id, "check_date": day},
                    blocking=True,
                    return_response=True,
                )
            except HomeAssistantError as err:
                LOGGER.warning("Could not check %s with %s: %s", day, entity_id, err)
                return {d: v for d, v in self._day_off_cache.items() if d in days}
            workday = (response or {}).get(entity_id, {}).get("workday")
            if isinstance(workday, bool):
                self._day_off_cache[day] = not workday
        return {d: v for d, v in self._day_off_cache.items() if d in days}

    async def _async_energy_history(
        self, entity_id: str, start: datetime, end: datetime
    ) -> dict[datetime, float]:
        """Return the hourly energy (Wh) of an entity from long-term statistics."""
        return (await self._async_energy_histories([entity_id], start, end))[entity_id]

    async def _async_energy_histories(
        self, entity_ids: list[str], start: datetime, end: datetime
    ) -> dict[str, dict[datetime, float]]:
        """Return the hourly energy (Wh) of several entities in one query."""
        stats = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            start,
            end,
            set(entity_ids),
            "hour",
            {"energy": UnitOfEnergy.WATT_HOUR},
            {"change"},
        )
        result: dict[str, dict[datetime, float]] = {}
        for entity_id in entity_ids:
            hourly: dict[datetime, float] = {}
            for row in stats.get(entity_id, []):
                change = row.get("change")
                # Negative changes are meter glitches, not real energy flows.
                if change is not None and change >= 0:
                    hourly[dt_util.utc_from_timestamp(row["start"])] = change
            result[entity_id] = hourly
        return result

    # ------------------------------------------------------------------ #
    # Weather
    # ------------------------------------------------------------------ #

    async def _async_open_meteo(
        self, start: date, end: date
    ) -> dict[datetime, Weather] | None:
        """Fetch Open-Meteo weather; None if disabled or unavailable."""
        if not self.use_open_meteo:
            return None
        try:
            weather = await async_get_hourly(
                async_get_clientsession(self.hass),
                self.hass.config.latitude,
                self.hass.config.longitude,
                start,
                end,
            )
        except OpenMeteoError as err:
            # Warn once per outage, not every hour.
            if not self._open_meteo_failed:
                LOGGER.warning(
                    "Open-Meteo is not available, using fallback weather: %s", err
                )
            self._open_meteo_failed = True
            return None
        if self._open_meteo_failed:
            LOGGER.info("Open-Meteo is available again")
        self._open_meteo_failed = False
        return weather

    async def _async_weather_forecast(self) -> dict[datetime, Weather]:
        """Return the hourly weather forecast keyed by UTC hour start.

        Open-Meteo comes first because the model is trained with its history;
        the weather entity is the fallback.
        """
        today = dt_util.utcnow().date()
        weather = await self._async_open_meteo(
            today - timedelta(days=1), today + timedelta(days=2)
        )
        if weather:
            self._weather_source = "open_meteo"
            return weather
        self._weather_source = "weather_entity"
        return await self._async_entity_forecast()

    async def _async_entity_forecast(self) -> dict[datetime, Weather]:
        """Return the hourly forecast of the weather entity."""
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
            result[floor_hour(dt_util.as_utc(when))] = Weather(
                _cloud_fraction(item.get(ATTR_FORECAST_CLOUD_COVERAGE)),
                to_celsius(item.get(ATTR_FORECAST_TEMP), unit),
            )
        return result

    def _log_current_weather(
        self, now: datetime, forecast: dict[datetime, Weather]
    ) -> None:
        """Keep the conditions of the current hour for later training.

        The log bridges gaps when Open-Meteo is unavailable during training
        and extends the history beyond what the recorder keeps.
        """
        if not self.weather_entity and not self.use_open_meteo:
            return
        hour = floor_hour(now)
        weather = NO_WEATHER
        # Log the source the model is trained with: Open-Meteo if it answered.
        if (entity_id := self.weather_entity) and self._weather_source != "open_meteo":
            weather = _weather_from_state(
                self.hass.states.get(entity_id),
                self.hass.config.units.temperature_unit,
            )
        if weather == NO_WEATHER:
            weather = forecast.get(hour, NO_WEATHER)
        log: dict[str, Any] = self.stored["weather"]
        if weather != NO_WEATHER:
            # Only Open-Meteo provides the radiation.
            log[hour.isoformat()] = list(
                weather if weather.direct is not None else weather[:2]
            )
        cutoff = (hour - timedelta(days=WEATHER_LOG_DAYS)).isoformat()
        for key in [key for key in log if key < cutoff]:
            del log[key]

    async def _async_weather_history(
        self, start: datetime, end: datetime
    ) -> dict[datetime, Weather]:
        """Return hourly weather for training.

        Sources by priority: Open-Meteo, the integration's own log, the
        recorder history of the weather entity.
        """
        result: dict[datetime, Weather] = dict(
            await self._async_open_meteo(start.date(), end.date()) or {}
        )
        for key, value in self.stored["weather"].items():
            if (when := dt_util.parse_datetime(key)) is not None:
                result.setdefault(when, Weather(*value))
        if not (entity_id := self.weather_entity):
            return result

        recorder_start = max(start, end - timedelta(days=WEATHER_HISTORY_DAYS))
        # Query from one hour earlier: a state written exactly at the start
        # would otherwise be neither the start state nor a later change.
        states = await get_instance(self.hass).async_add_executor_job(
            history.state_changes_during_period,
            self.hass,
            recorder_start - ONE_HOUR,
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
    ) -> list[dict[str, Any]]:
        """Compare the day-ahead forecasts of past days with the measured energy.

        Every day with a stored day-ahead forecast is evaluated once, so the
        history is complete right after an update as well. The variants
        recorded for comparison are evaluated along with the forecast itself.
        Returns the evaluations of the kept days, oldest first.
        """
        accuracy: dict[str, dict[str, dict[str, Any] | None]] = self.stored["accuracy"]
        keys = [
            target,
            *(
                variant_key(target, variant)
                for variant in (VARIANT_STANDARD, VARIANT_PROFILE, VARIANT_RADIATION)
            ),
        ]
        for key in keys:
            accuracy.setdefault(key, {})
        yesterday = (today - timedelta(days=1)).isoformat()
        pending = sorted(
            (day, key)
            for day, forecasts in self.stored["day_ahead"].items()
            for key in keys
            if day <= yesterday and forecasts.get(key) and day not in accuracy[key]
        )
        if pending:
            start, _ = local_day_bounds(date.fromisoformat(pending[0][0]))
            _, end = local_day_bounds(today - timedelta(days=1))
            actual = await self._async_target_history(target, entity_id, start, end)
            for day, key in pending:
                result = _evaluate_day(day, self.stored["day_ahead"][day][key], actual)
                if result is None and day == yesterday:
                    # Statistics of the last hour are compiled a few minutes
                    # late; try again with the next update.
                    continue
                # Older days without complete measurements stay unevaluated.
                accuracy[key][day] = result

        cutoff = (today - timedelta(days=DAY_AHEAD_KEEP_DAYS)).isoformat()
        for key in keys:
            for day in [day for day in accuracy[key] if day < cutoff]:
                del accuracy[key][day]
        return self._evaluated(target)

    def _evaluated(self, key: str) -> list[dict[str, Any]]:
        """Return the evaluated days of a forecast or variant, oldest first."""
        evaluated = self.stored["accuracy"].get(key) or {}
        return [result for _, result in sorted(evaluated.items()) if result]


def _evaluate_day(
    day: str, forecast: dict[str, float], actual: dict[datetime, float]
) -> dict[str, Any] | None:
    """Return the errors of one day's forecast, None without complete data."""
    start, end = local_day_bounds(date.fromisoformat(day))
    hours = [h for h in hours_between(start, end) if h.isoformat() in forecast]
    if not hours or any(h not in actual for h in hours):
        return None
    predicted = [forecast[h.isoformat()] for h in hours]
    measured = [actual[h] for h in hours]
    return {
        "date": day,
        "mae_wh": round(mean_absolute_error(predicted, measured) or 0.0, 1),
        "wape_percent": _round_or_none(
            weighted_absolute_percentage_error(predicted, measured)
        ),
        "forecast_kwh": round(sum(predicted) / 1000, 3),
        "actual_kwh": round(sum(measured) / 1000, 3),
        "deviation_percent": _round_or_none(
            (sum(predicted) / sum(measured) - 1) * 100 if sum(measured) > 0 else None
        ),
    }


def _round_or_none(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def _weather_from_state(state: State | None, default_unit: str) -> Weather:
    if state is None:
        return NO_WEATHER
    attributes = state.attributes
    return Weather(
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
    current = NO_WEATHER
    for hour in hours_between(start, end):
        middle = hour + timedelta(minutes=30)
        while index < len(ordered) and ordered[index].last_updated <= middle:
            current = _weather_from_state(ordered[index], default_unit)
            index += 1
        if current != NO_WEATHER:
            result[hour] = current
    return result
