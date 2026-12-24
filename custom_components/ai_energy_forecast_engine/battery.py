"""Battery state-of-charge forecast.

The battery is not learned but simulated: hour by hour, the PV forecast
minus the consumption forecast charges or discharges it, starting from the
current state of charge. This assumes the usual self-consumption mode
(charge from surplus, discharge on demand); a battery that is charged from
the grid, e.g. on a dynamic tariff, will deviate.

Two peculiarities of hybrid inverters and their controllers are modelled:
an AC output limit shared by PV and battery (PV beyond it can still charge the
battery), and a discharge cycle that starts only above a certain state of
charge and ends at the minimum.

What can be learned is how much energy the battery really takes and delivers
per percent of its state of charge, see ``learn_battery``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
import math
from statistics import median

ONE_HOUR = timedelta(hours=1)
# Learning: windows of pure charging or discharging with a clear change.
WINDOW_HOURS = 4
MIN_SOC_CHANGE = 10.0
MAX_OPPOSITE_SHARE = 0.03
MAX_LEARN_SOC = 97.0  # near full, batteries balance and the reading saturates
MIN_WINDOWS = 10


@dataclass(frozen=True, slots=True)
class BatterySettings:
    """Usable range and limits of the battery."""

    capacity_wh: float
    min_soc: float = 0.0  # %
    max_soc: float = 100.0  # %
    max_power_w: float | None = None  # charge and discharge
    efficiency: float = 0.9  # round trip
    # AC output shared by PV and battery (hybrid inverter); None: no limit
    ac_limit_w: float | None = None
    # Discharge starts at this state of charge and stops at the minimum;
    # None: the battery discharges whenever there is demand.
    release_soc: float | None = None
    released: bool = True  # whether the discharge is released right now


@dataclass(frozen=True, slots=True)
class LearnedBattery:
    """Battery properties derived from measurements."""

    capacity_wh: float
    efficiency: float  # round trip
    windows: int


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


def learn_battery(
    mean_soc: Mapping[datetime, float],
    charged: Mapping[datetime, float],
    discharged: Mapping[datetime, float],
) -> LearnedBattery | None:
    """Derive capacity and efficiency from hourly statistics.

    ``mean_soc`` holds the mean state of charge (%) of each hour, the others
    the energy (Wh). Charging needs more energy per percent than discharging
    delivers: their ratio is the efficiency, their geometric mean the capacity
    (losses are split evenly between both directions, as in ``simulate``).
    """

    def soc_after(hour: datetime) -> float | None:
        following = mean_soc.get(hour + ONE_HOUR)
        if following is None or hour not in mean_soc:
            return None
        return (mean_soc[hour] + following) / 2

    charge: list[float] = []
    discharge: list[float] = []
    free_from: datetime | None = None
    for hour in sorted(mean_soc):
        if free_from is not None and hour < free_from:
            continue
        window = [hour + ONE_HOUR * i for i in range(WINDOW_HOURS)]
        before, after = soc_after(hour - ONE_HOUR), soc_after(window[-1])
        if (
            before is None
            or after is None
            or any(h not in charged or h not in discharged for h in window)
        ):
            continue
        change = after - before
        energy_in = sum(charged[h] for h in window)
        energy_out = sum(discharged[h] for h in window)
        if (
            change >= MIN_SOC_CHANGE
            and after <= MAX_LEARN_SOC
            and energy_out <= MAX_OPPOSITE_SHARE * energy_in
        ):
            charge.append(energy_in / change * 100)
        elif (
            change <= -MIN_SOC_CHANGE
            and before <= MAX_LEARN_SOC
            and energy_in <= MAX_OPPOSITE_SHARE * energy_out
        ):
            discharge.append(energy_out / -change * 100)
        else:
            continue
        free_from = window[-1] + ONE_HOUR
    if min(len(charge), len(discharge)) < MIN_WINDOWS:
        return None
    per_charge, per_discharge = median(charge), median(discharge)
    if per_charge <= 0 or per_discharge <= 0:
        return None
    return LearnedBattery(
        capacity_wh=math.sqrt(per_charge * per_discharge),
        efficiency=min(1.0, per_discharge / per_charge),
        windows=len(charge) + len(discharge),
    )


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
    release = (
        None if settings.release_soc is None else capacity * settings.release_soc / 100
    )
    released = settings.released

    result: list[BatteryHour] = []
    for start, pv, consumption in zip(hours, pv_wh, consumption_wh, strict=True):
        end = start + ONE_HOUR
        if end <= now:
            continue
        segment_start = max(start, now)
        share = (end - segment_start) / ONE_HOUR
        limit = math.inf if settings.max_power_w is None else settings.max_power_w
        limit *= share
        ac_left = math.inf if settings.ac_limit_w is None else settings.ac_limit_w
        ac_left *= share
        if release is not None:
            if stored >= release:
                released = True
            elif stored <= low:
                released = False
        direct = min(pv * share, consumption * share, ac_left)
        ac_left -= direct
        surplus = pv * share - direct
        demand = consumption * share - direct
        charge = discharge = grid_export = 0.0
        if surplus > 0:
            possible = min(surplus, limit)  # energy the battery could take
            charge = min(possible, max(0.0, high - stored) / eta)
            if full_at is None and possible > 0 and possible * eta >= high - stored:
                full_at = segment_start + (end - segment_start) * (
                    (high - stored) / (possible * eta)
                )
            stored += charge * eta
            # What neither the battery nor the AC output can take is lost.
            grid_export = min(surplus - charge, ac_left)
        elif released:
            # AC energy the battery could deliver
            possible = min(demand, limit, ac_left)
            discharge = min(possible, max(0.0, stored - low) * eta)
            if empty_at is None and possible > 0 and possible / eta >= stored - low:
                empty_at = segment_start + (end - segment_start) * (
                    (stored - low) * eta / possible
                )
            stored -= discharge / eta
        result.append(
            BatteryHour(
                start=start,
                soc=stored / capacity * 100,
                charge_wh=charge,
                discharge_wh=discharge,
                grid_import_wh=demand - discharge,
                grid_export_wh=grid_export,
            )
        )
    return BatteryForecast(result, full_at, empty_at)
