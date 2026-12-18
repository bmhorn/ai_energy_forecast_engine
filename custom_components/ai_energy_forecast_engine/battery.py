"""Battery state-of-charge forecast.

The battery is not learned but simulated: hour by hour, the PV forecast
minus the consumption forecast charges or discharges it, starting from the
current state of charge. This assumes the usual self-consumption mode
(charge from surplus, discharge on demand); a battery that is charged from
the grid, e.g. on a dynamic tariff, will deviate.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
import math

ONE_HOUR = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class BatterySettings:
    """Usable range and limits of the battery."""

    capacity_wh: float
    min_soc: float = 0.0  # %
    max_soc: float = 100.0  # %
    max_power_w: float | None = None  # charge and discharge
    efficiency: float = 0.9  # round trip


@dataclass(frozen=True, slots=True)
class BatteryHour:
    """Simulated battery and grid flows of one hour (energy in Wh)."""

    start: datetime
    soc: float  # % at the end of the hour
    charge_wh: float  # taken from the PV surplus
    discharge_wh: float  # delivered to the house
    grid_import_wh: float
    grid_export_wh: float


@dataclass(frozen=True, slots=True)
class BatteryForecast:
    """Result of a simulation run."""

    hours: list[BatteryHour]
    full_at: datetime | None  # first time the maximum is reached
    empty_at: datetime | None  # first time the minimum is reached

    def soc_at(self, when: datetime) -> float | None:
        """Return the simulated state of charge at the end of the hour before when."""
        for hour in self.hours:
            if hour.start + ONE_HOUR == when:
                return hour.soc
        return None


def simulate(
    now: datetime,
    soc: float,
    *,
    hours: Sequence[datetime],
    pv_wh: Sequence[float],
    consumption_wh: Sequence[float],
    settings: BatterySettings,
) -> BatteryForecast:
    """Run the battery through the forecast hours from now on.

    The current hour counts with its remaining share. Charging and
    discharging are spread evenly over an hour, so the times at which the
    battery becomes full or empty are interpolated within the hour.
    """
    capacity = settings.capacity_wh
    low = capacity * settings.min_soc / 100
    high = capacity * settings.max_soc / 100
    eta = math.sqrt(min(max(settings.efficiency, 0.01), 1.0))
    stored = capacity * soc / 100
    full_at = now if stored >= high else None
    empty_at = now if stored <= low else None

    result: list[BatteryHour] = []
    for start, pv, consumption in zip(hours, pv_wh, consumption_wh, strict=True):
        end = start + ONE_HOUR
        if end <= now:
            continue
        segment_start = max(start, now)
        share = (end - segment_start) / ONE_HOUR
        limit = math.inf if settings.max_power_w is None else settings.max_power_w
        limit *= share
        net = (pv - consumption) * share
        charge = discharge = grid_import = grid_export = 0.0
        if net >= 0:
            possible = min(net, limit)  # AC energy the battery could take
            charge = min(possible, max(0.0, high - stored) / eta)
            if full_at is None and possible > 0 and possible * eta >= high - stored:
                full_at = segment_start + (end - segment_start) * (
                    (high - stored) / (possible * eta)
                )
            stored += charge * eta
            grid_export = net - charge
        else:
            demand = -net
            possible = min(demand, limit)  # AC energy the battery could deliver
            discharge = min(possible, max(0.0, stored - low) * eta)
            if empty_at is None and possible > 0 and possible / eta >= stored - low:
                empty_at = segment_start + (end - segment_start) * (
                    (stored - low) * eta / possible
                )
            stored -= discharge / eta
            grid_import = demand - discharge
        result.append(
            BatteryHour(
                start=start,
                soc=stored / capacity * 100,
                charge_wh=charge,
                discharge_wh=discharge,
                grid_import_wh=grid_import,
                grid_export_wh=grid_export,
            )
        )
    return BatteryForecast(result, full_at, empty_at)
