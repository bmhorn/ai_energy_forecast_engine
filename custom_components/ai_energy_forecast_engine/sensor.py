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
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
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


def _day(data: ForecastData, target: str, now: datetime, offset: int) -> float | None:
    start, end = local_day_bounds(dt_util.as_local(now).date() + timedelta(offset))
    return _kwh(data.energy_wh(target, start, end))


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


def _hourly(data: ForecastData, target: str, now: datetime, offset: int) -> dict:
    start, end = local_day_bounds(dt_util.as_local(now).date() + timedelta(offset))
    attributes: dict[str, Any] = {
        ATTR_FORECAST: _series(data.hourly.get(target, {}), start, end)
    }
    if offset == 0:
        attributes[ATTR_ACTUAL] = _series(data.actual.get(target, {}), start, end)
    attributes["model"] = data.models.get(target)
    return attributes


def _accuracy(data: ForecastData, target: str, now: datetime) -> float | None:
    accuracy = data.accuracy.get(target)
    return None if accuracy is None else accuracy["mae_wh"]


def _accuracy_percent(data: ForecastData, target: str, now: datetime) -> float | None:
    accuracy = data.accuracy.get(target)
    return None if accuracy is None else accuracy.get("wape_percent")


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
        value_fn=lambda d, t, n: _day(d, t, n, 0),
        attributes_fn=lambda d, t, n: _hourly(d, t, n, 0),
        **_ENERGY,
    ),
    ForecastSensorDescription(
        key="remaining_today", value_fn=_remaining_today, **_ENERGY
    ),
    ForecastSensorDescription(
        key="tomorrow",
        value_fn=lambda d, t, n: _day(d, t, n, 1),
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
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ForecastConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the sensors for every configured target."""
    coordinator = entry.runtime_data
    async_add_entities(
        ForecastSensor(coordinator, target, description)
        for target in coordinator.targets
        for description in SENSORS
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
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )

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
