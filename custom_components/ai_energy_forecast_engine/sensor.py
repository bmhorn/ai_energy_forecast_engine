"""Sensors of the AI Energy Forecast Engine."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .battery import BatteryForecast, BatteryHour
from .const import BATTERY_REFRESH_INTERVAL, DOMAIN, TARGET_PV
from .coordinator import (
    ONE_HOUR,
    ForecastConfigEntry,
    ForecastCoordinator,
    ForecastData,
    floor_hour,
    local_day_bounds,
)

ATTR_FORECAST = "forecast"
ATTR_ACTUAL = "actual"
ATTR_HISTORY = "history"


@dataclass(frozen=True, kw_only=True)
class ForecastSensorDescription(SensorEntityDescription):
    """Describes a forecast sensor."""

    value_fn: Callable[[ForecastData, str, datetime], float | None]
    attributes_fn: Callable[[ForecastData, str, datetime], dict[str, Any]] | None = None


def _kwh(value: float | None) -> float | None:
    return None if value is None else round(value / 1000, 3)


def _tomorrow(data: ForecastData, target: str, now: datetime) -> float | None:
    start, end = local_day_bounds(dt_util.as_local(now).date() + timedelta(1))
    return _kwh(data.energy_wh(target, start, end))


def _today(data: ForecastData, target: str, now: datetime) -> float | None:
    """Return the measured energy of finished hours plus the rest of the forecast."""
    if (hourly := data.hourly.get(target)) is None:
        return None
    start, end = local_day_bounds(dt_util.as_local(now).date())
    actual = data.actual.get(target, {})
    return _kwh(
        sum(
            actual.get(hour, value)
            for hour, value in hourly.items()
            if start <= hour < end
        )
    )


def _remaining_today(data: ForecastData, target: str, now: datetime) -> float | None:
    _, end = local_day_bounds(dt_util.as_local(now).date())
    return _kwh(data.energy_wh(target, now, end))


def _hour(data: ForecastData, target: str, now: datetime, offset: int) -> float | None:
    start = floor_hour(now) + offset * ONE_HOUR
    return _kwh(data.energy_wh(target, start, start + ONE_HOUR))


def _series(hourly: dict[datetime, float], start: datetime, end: datetime) -> list:
    return [
        {"start": dt_util.as_local(hour).isoformat(), "energy_wh": round(wh, 1)}
        for hour, wh in sorted(hourly.items())
        if start <= hour < end
    ]


def _add_range(
    attributes: dict[str, Any], data: ForecastData, start: datetime, end: datetime
) -> None:
    """Add the range of the day and of its hours to a PV forecast."""
    if (learned := data.pv_range) is None:
        return
    limit = data.pv_limit_wh
    hourly = {
        hour: value
        for hour, value in sorted(data.hourly.get(TARGET_PV, {}).items())
        if start <= hour < end
    }
    for entry, value in zip(attributes[ATTR_FORECAST], hourly.values(), strict=True):
        low, high = learned.of_hour(value, limit)
        entry["low_wh"], entry["high_wh"] = round(low, 1), round(high, 1)
    # What has been measured is certain; only the rest of the day can vary.
    actual = data.actual.get(TARGET_PV, {})
    measured = sum(actual[hour] for hour in hourly if hour in actual)
    low, high = learned.of_total(
        [value for hour, value in hourly.items() if hour not in actual], limit
    )
    attributes["low_kwh"] = _kwh(measured + low)
    attributes["high_kwh"] = _kwh(measured + high)


def _hourly(data: ForecastData, target: str, now: datetime, offset: int) -> dict:
    start, end = local_day_bounds(dt_util.as_local(now).date() + timedelta(offset))
    attributes: dict[str, Any] = {
        ATTR_FORECAST: _series(data.hourly.get(target, {}), start, end)
    }
    if target == TARGET_PV:
        _add_range(attributes, data, start, end)
    if offset == 0:
        attributes[ATTR_ACTUAL] = _series(data.actual.get(target, {}), start, end)
        if target == TARGET_PV:
            attributes["intraday_factor"] = data.intraday_factor
    attributes["model"] = data.models.get(target)
    return attributes


def _accuracy(data: ForecastData, target: str, now: datetime) -> float | None:
    accuracy = data.accuracy.get(target)
    return None if accuracy is None else accuracy["mae_wh"]


def _accuracy_percent(data: ForecastData, target: str, now: datetime) -> float | None:
    accuracy = data.accuracy.get(target)
    return None if accuracy is None else accuracy.get("wape_percent")


def _deviation(data: ForecastData, target: str, now: datetime) -> float | None:
    if (accuracy := data.accuracy.get(target)) is None:
        return None
    # Days evaluated by older versions lack the value until they expire.
    return accuracy.get("deviation_percent")


def _skill(data: ForecastData, target: str, now: datetime) -> float | None:
    skill = data.skill.get(target)
    return None if skill is None else skill["percent"]


def _skill_attributes(data: ForecastData, target: str, now: datetime) -> dict[str, Any]:
    return {"days": (data.skill.get(target) or {}).get("days", 0)}


def _accuracy_attributes(
    data: ForecastData, target: str, now: datetime
) -> dict[str, Any]:
    return {
        **(data.accuracy.get(target) or {}),
        ATTR_HISTORY: data.accuracy_history.get(target, []),
        "trained_at": data.trained_at.isoformat() if data.trained_at else None,
        **{f"training_{k}": v for k, v in data.metrics.get(target, {}).items()},
    }


_ENERGY = {
    "device_class": SensorDeviceClass.ENERGY,
    "native_unit_of_measurement": UnitOfEnergy.KILO_WATT_HOUR,
    "suggested_display_precision": 2,
}

SENSORS: tuple[ForecastSensorDescription, ...] = (
    ForecastSensorDescription(
        key="today",
        value_fn=_today,
        attributes_fn=lambda d, t, n: _hourly(d, t, n, 0),
        **_ENERGY,
    ),
    ForecastSensorDescription(
        key="remaining_today", value_fn=_remaining_today, **_ENERGY
    ),
    ForecastSensorDescription(
        key="tomorrow",
        value_fn=_tomorrow,
        attributes_fn=lambda d, t, n: _hourly(d, t, n, 1),
        **_ENERGY,
    ),
    ForecastSensorDescription(
        key="current_hour", value_fn=lambda d, t, n: _hour(d, t, n, 0), **_ENERGY
    ),
    ForecastSensorDescription(
        key="next_hour", value_fn=lambda d, t, n: _hour(d, t, n, 1), **_ENERGY
    ),
    ForecastSensorDescription(
        key="error_yesterday",
        value_fn=_accuracy,
        attributes_fn=_accuracy_attributes,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
    ),
    ForecastSensorDescription(
        key="error_yesterday_percent",
        value_fn=_accuracy_percent,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
    ),
    ForecastSensorDescription(
        key="deviation_yesterday",
        value_fn=_deviation,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
    ),
    ForecastSensorDescription(
        key="skill",
        value_fn=_skill,
        attributes_fn=_skill_attributes,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ForecastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors for every configured target."""
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [
        ForecastSensor(coordinator, target, description)
        for target in coordinator.targets
        for description in SENSORS
    ]
    if coordinator.battery_soc_entity:
        entities.extend(
            BatterySensor(coordinator, description) for description in BATTERY_SENSORS
        )
    async_add_entities(entities)


def _device_info(coordinator: ForecastCoordinator) -> DeviceInfo:
    entry = coordinator.config_entry
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        entry_type=DeviceEntryType.SERVICE,
    )


class ForecastSensor(CoordinatorEntity[ForecastCoordinator], SensorEntity):
    """A forecast value of one target (PV or consumption)."""

    entity_description: ForecastSensorDescription
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({ATTR_FORECAST, ATTR_ACTUAL, ATTR_HISTORY})

    def __init__(
        self,
        coordinator: ForecastCoordinator,
        target: str,
        description: ForecastSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._target = target
        entry = coordinator.config_entry
        self._attr_translation_key = f"{target}_{description.key}"
        self._attr_unique_id = f"{entry.entry_id}_{target}_{description.key}"
        self._attr_device_info = _device_info(coordinator)

    @property
    def available(self) -> bool:
        """Unavailable while no model exists for the target."""
        return super().available and self._target in self.coordinator.data.forecasts

    @property
    def native_value(self) -> float | None:
        """Return the forecast value."""
        return self.entity_description.value_fn(
            self.coordinator.data, self._target, dt_util.utcnow()
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the hourly forecast or model details."""
        if (fn := self.entity_description.attributes_fn) is None:
            return None
        return fn(self.coordinator.data, self._target, dt_util.utcnow())


# ---------------------------------------------------------------------- #
# Battery
# ---------------------------------------------------------------------- #


@dataclass(frozen=True, kw_only=True)
class BatterySensorDescription(SensorEntityDescription):
    """Describes a sensor of the simulated battery."""

    value_fn: Callable[[BatteryForecast, datetime], Any]
    attributes_fn: Callable[[BatteryForecast, datetime], dict[str, Any]] | None = None


def _next_hour_end(now: datetime) -> datetime:
    return floor_hour(now) + 2 * ONE_HOUR


def _day_end(now: datetime) -> datetime:
    return local_day_bounds(dt_util.as_local(now).date())[1]


def _soc_range(hour: BatteryHour | None) -> dict[str, float]:
    """Return the likely range, nothing while it is unknown."""
    if hour is None or hour.low_soc is None or hour.high_soc is None:
        return {}
    return {
        "low_soc": round(hour.low_soc, 1),
        "high_soc": round(hour.high_soc, 1),
    }


def _probability(value: float | None) -> dict[str, int]:
    return {} if value is None else {"probability": round(value * 100)}


def _soc_after(forecast: BatteryForecast, when: datetime) -> float | None:
    value = forecast.soc_at(when)
    return None if value is None else round(value, 1)


def _grid_tomorrow(field_name: str) -> Callable[[BatteryForecast, datetime], Any]:
    def value(forecast: BatteryForecast, now: datetime) -> float:
        start, end = local_day_bounds(dt_util.as_local(now).date() + timedelta(1))
        total = sum(
            getattr(hour, field_name)
            for hour in forecast.hours
            if start <= hour.start < end
        )
        return round(total / 1000, 3)

    return value


BATTERY_SENSORS: tuple[BatterySensorDescription, ...] = (
    BatterySensorDescription(
        key="soc_next_hour",
        value_fn=lambda f, n: _soc_after(f, _next_hour_end(n)),
        attributes_fn=lambda f, n: _soc_range(f.hour_until(_next_hour_end(n))),
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
    ),
    BatterySensorDescription(
        key="soc_end_of_day",
        value_fn=lambda f, n: _soc_after(f, _day_end(n)),
        attributes_fn=lambda f, n: _soc_range(f.hour_until(_day_end(n))),
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
    ),
    BatterySensorDescription(
        key="full_at",
        value_fn=lambda f, n: f.full_at,
        attributes_fn=lambda f, n: _probability(f.full_probability),
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    BatterySensorDescription(
        key="empty_at",
        value_fn=lambda f, n: f.empty_at,
        attributes_fn=lambda f, n: _probability(f.empty_probability),
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
    BatterySensorDescription(
        key="grid_import_tomorrow",
        value_fn=_grid_tomorrow("grid_import_wh"),
        **_ENERGY,
    ),
    BatterySensorDescription(
        key="grid_export_tomorrow",
        value_fn=_grid_tomorrow("grid_export_wh"),
        **_ENERGY,
    ),
)


class BatterySensor(CoordinatorEntity[ForecastCoordinator], SensorEntity):
    """A value of the simulated battery.

    The simulation starts from the current state of charge, so it is
    repeated every few minutes, not only when the forecast is updated.
    """

    entity_description: BatterySensorDescription
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({ATTR_FORECAST, ATTR_ACTUAL})

    def __init__(
        self, coordinator: ForecastCoordinator, description: BatterySensorDescription
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_translation_key = f"battery_{description.key}"
        self._attr_unique_id = f"{entry.entry_id}_battery_{description.key}"
        self._attr_device_info = _device_info(coordinator)
        self._forecast: BatteryForecast | None = None

    async def async_added_to_hass(self) -> None:
        """Simulate now and then periodically."""
        await super().async_added_to_hass()
        self._simulate()
        self.async_on_remove(
            async_track_time_interval(
                self.hass, self._async_refresh, BATTERY_REFRESH_INTERVAL
            )
        )

    @callback
    def _async_refresh(self, _now: datetime) -> None:
        self._simulate()
        self.async_write_ha_state()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._simulate()
        super()._handle_coordinator_update()

    def _simulate(self) -> None:
        self._forecast = self.coordinator.battery_forecast(dt_util.utcnow())

    @property
    def available(self) -> bool:
        """Unavailable while the state of charge or the capacity is unknown."""
        return super().available and self._forecast is not None

    @property
    def native_value(self) -> Any:
        """Return the simulated value."""
        if self._forecast is None:
            return None
        return self.entity_description.value_fn(self._forecast, dt_util.utcnow())

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return range or probability, on the main sensor also every hour."""
        if (
            self._forecast is None
            or (fn := self.entity_description.attributes_fn) is None
        ):
            return None
        attributes = fn(self._forecast, dt_util.utcnow())
        if self.entity_description.key != "soc_next_hour":
            return attributes
        return {
            **attributes,
            ATTR_FORECAST: [
                {
                    "start": dt_util.as_local(hour.start).isoformat(),
                    "soc": round(hour.soc, 1),
                    "charge_wh": round(hour.charge_wh, 1),
                    "discharge_wh": round(hour.discharge_wh, 1),
                    "grid_import_wh": round(hour.grid_import_wh, 1),
                    "grid_export_wh": round(hour.grid_export_wh, 1),
                    **_soc_range(hour),
                }
                for hour in self._forecast.hours
            ],
            ATTR_ACTUAL: [
                {"start": dt_util.as_local(hour).isoformat(), "soc": round(soc, 1)}
                for hour, soc in sorted(self.coordinator.data.battery_actual.items())
            ],
        }
