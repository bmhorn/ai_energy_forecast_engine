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

Four things are learned from measurements: how much energy the battery really
takes and delivers per percent of its state of charge (``learn_battery``), how
much charge it loses at rest (``learn_idle_loss``), from which state of charge
on a controller releases the discharge (``learn_release``) and how much of the
PV energy that could cover the consumption really does
(``learn_direct_share``). The latter is less than hourly means suggest, because clouds and appliances
change within the hour: a kettle draws from the grid or the battery, and the
rest of the time the PV surplus charges the battery.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
import math
from statistics import fmean, median, quantiles

ONE_HOUR = timedelta(hours=1)
# Learning: windows of pure charging or discharging with a clear change.
WINDOW_HOURS = 4
MIN_SOC_CHANGE = 10.0
MAX_OPPOSITE_SHARE = 0.03
MAX_LEARN_SOC = 97.0  # near full, batteries balance and the reading saturates
MIN_WINDOWS = 10
# Learning the loss at rest: hours in a row without charge and discharge.
MIN_IDLE_RUN_HOURS = 5
MIN_IDLE_HOURS = 100
# Learning the direct use: hours with PV production and room in the battery.
MIN_DIRECT_PV_WH = 20.0
MAX_DIRECT_SOC = 95.0
MIN_DIRECT_HOURS = 100
# Learning the discharge release: a battery counts as empty up to this many
# percent above the minimum. It is only locked if it kept its charge although
# the house needed energy, and only if that happened often enough.
EMPTY_MARGIN = 1.0
MIN_DISCHARGE_WH = 20.0
MIN_LOCKED_DEMAND_WH = 50.0
MIN_LOCKED_SOC_ABOVE_EMPTY = 4.0
MIN_LOCKED_HOURS = 20
MIN_RELEASES = 5
# The range needs this many scenarios. Batteries report whole percents, so it
# is at least this much wider than the simulations on each side.
MIN_SCENARIOS = 14
RANGE_MARGIN = 1.0
# Below this probability, no time is given for becoming full or empty: in
# tests with real data, only about half of the less likely cases came true.
MIN_PROBABILITY = 0.8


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
    # Share of min(PV, consumption) of an hour that the house uses directly
    direct_share: float = 1.0
    idle_loss_w: float = 0.0  # lost while neither charging nor discharging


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
    # Likely range of the state of charge (%), None until it is known.
    low_soc: float | None = None
    high_soc: float | None = None


@dataclass(frozen=True, slots=True)
class BatteryForecast:
    """Result of a simulation run."""

    hours: list[BatteryHour]
    full_at: datetime | None  # first time the maximum is reached
    empty_at: datetime | None  # first time the minimum is reached
    # How likely that is until the end of the forecast (0..1), None if unknown
    full_probability: float | None = None
    empty_probability: float | None = None

    def hour_until(self, when: datetime) -> BatteryHour | None:
        """Return the simulated hour that ends at when."""
        for hour in self.hours:
            if hour.start + ONE_HOUR == when:
                return hour
        return None

    def soc_at(self, when: datetime) -> float | None:
        """Return the simulated state of charge at the end of the hour before when."""
        return None if (hour := self.hour_until(when)) is None else hour.soc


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


def learn_idle_loss(
    mean_soc: Mapping[datetime, float],
    charged: Mapping[datetime, float],
    discharged: Mapping[datetime, float],
) -> float | None:
    """Return the charge (% per hour) the battery loses at rest.

    This is self-discharge plus what the battery electronics and the inverter
    draw. Only longer rests count, because the reading has whole percents.
    """
    lost = 0.0
    total = 0
    run: list[datetime] = []

    def finish() -> None:
        nonlocal lost, total
        if len(run) >= MIN_IDLE_RUN_HOURS:
            lost += mean_soc[run[0]] - mean_soc[run[-1]]
            total += len(run) - 1
        run.clear()

    for hour in sorted(mean_soc):
        if run and hour - run[-1] != ONE_HOUR:
            finish()
        if charged.get(hour, 1.0) <= 0 and discharged.get(hour, 1.0) <= 0:
            run.append(hour)
        else:
            finish()
    finish()
    return max(0.0, lost / total) if total >= MIN_IDLE_HOURS else None


def _empty_soc(soc: Mapping[datetime, tuple[float, float]], min_soc: float) -> float:
    """Return up to which state of charge (%) the battery counts as empty."""
    return max(min_soc, min(mean for mean, _ in soc.values())) + EMPTY_MARGIN


def learn_release(
    soc: Mapping[datetime, tuple[float, float]],
    discharged: Mapping[datetime, float],
    demand: Mapping[datetime, float],
    min_soc: float,
) -> float | None:
    """Return the state of charge (%) from which on the discharge is released.

    ``soc`` holds mean and maximum of each hour, ``demand`` the consumption
    (Wh) that PV did not cover. After it was empty, the battery discharges
    again once it has reached the threshold and the house needs energy, so the
    lowest of these peaks is the threshold. The second lowest is used, because
    a single discharge may have other reasons.
    None if the battery always discharges on demand.
    """
    if not soc:
        return None
    empty = _empty_soc(soc, min_soc)
    peaks: list[float] = []
    locked = 0
    peak: float | None = None
    for hour, (mean, highest) in sorted(soc.items()):
        if hour not in discharged:
            continue
        if mean <= empty:
            peak = 0.0
        elif peak is not None:
            peak = max(peak, highest)
            if discharged[hour] >= MIN_DISCHARGE_WH:
                peaks.append(peak)
                peak = None
            elif (
                demand.get(hour, 0.0) >= MIN_LOCKED_DEMAND_WH
                and mean >= empty + MIN_LOCKED_SOC_ABOVE_EMPTY
            ):
                locked += 1
    if len(peaks) < MIN_RELEASES or locked < MIN_LOCKED_HOURS:
        return None
    return sorted(peaks)[1]


def is_released(
    soc: Mapping[datetime, tuple[float, float]],
    discharged: Mapping[datetime, float],
    release_soc: float,
    min_soc: float,
) -> bool:
    """Return whether the discharge is released after the given hours.

    Released from the threshold (or the first discharge) on until empty.
    """
    released = True
    if not soc:
        return released
    # Not the observed minimum: a locked battery may never have been empty.
    empty = min_soc + EMPTY_MARGIN
    for hour, (mean, highest) in sorted(soc.items()):
        if mean <= empty:
            released = False
        elif highest >= release_soc or discharged.get(hour, 0.0) >= MIN_DISCHARGE_WH:
            released = True
    return released


def learn_direct_share(
    mean_soc: Mapping[datetime, float],
    charged: Mapping[datetime, float],
    discharged: Mapping[datetime, float],
    *,
    pv: Mapping[datetime, float],
    consumption: Mapping[datetime, float],
    exported: Mapping[datetime, float],
) -> float | None:
    """Return the share of min(PV, consumption) that is used directly.

    Hours with a nearly full battery are left out (the PV may be throttled),
    as are hours with discharge, whose energy cannot be told from PV energy.
    """
    used = possible = 0.0
    hours = 0
    for hour, soc in mean_soc.items():
        if (
            soc >= MAX_DIRECT_SOC
            or hour not in consumption
            or pv.get(hour, 0.0) < MIN_DIRECT_PV_WH
            or discharged.get(hour, 1.0) > 0
            or hour not in charged
        ):
            continue
        used += pv[hour] - charged[hour] - exported.get(hour, 0.0)
        possible += min(pv[hour], consumption[hour])
        hours += 1
    if hours < MIN_DIRECT_HOURS or possible <= 0:
        return None
    return min(1.0, max(0.0, used / possible))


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
        direct = min(min(pv, consumption) * share * settings.direct_share, ac_left)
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
        # With a direct share below one, both can happen within the hour.
        if released and demand > 0:
            # AC energy the battery could deliver
            possible = min(demand, limit, ac_left)
            discharge = min(possible, max(0.0, stored - low) * eta)
            if empty_at is None and possible > 0 and possible / eta >= stored - low:
                empty_at = segment_start + (end - segment_start) * (
                    (stored - low) * eta / possible
                )
            stored -= discharge / eta
            ac_left -= discharge
        # What neither the battery nor the AC output can take is lost.
        grid_export = min(surplus - charge, ac_left)
        if charge <= 0 and discharge <= 0:
            stored = max(0.0, stored - settings.idle_loss_w * share)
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


def simulate_scenarios(
    now: datetime,
    soc: float,
    *,
    hours: Sequence[datetime],
    scenarios: Sequence[tuple[Sequence[float], Sequence[float]]],
    settings: BatterySettings,
) -> BatteryForecast | None:
    """Combine the simulations of several (PV, consumption) scenarios.

    Small errors of the forecasts can decide whether the battery reaches the
    release or becomes empty. The median of the scenarios is therefore closer
    to the measurements than one simulation of the most likely values. Becoming
    full or empty is only forecast if it happens in most of them.
    None if there are too few scenarios.
    """
    if len(scenarios) < MIN_SCENARIOS:
        return None
    runs = [
        simulate(
            now, soc, hours=hours, pv_wh=pv, consumption_wh=used, settings=settings
        )
        for pv, used in scenarios
    ]
    combined = []
    for same_hour in zip(*(run.hours for run in runs), strict=True):
        socs = [hour.soc for hour in same_hour]
        middle = median(socs)
        deciles = quantiles(socs, n=10)
        combined.append(
            BatteryHour(
                start=same_hour[0].start,
                soc=middle,
                charge_wh=fmean(hour.charge_wh for hour in same_hour),
                discharge_wh=fmean(hour.discharge_wh for hour in same_hour),
                grid_import_wh=fmean(hour.grid_import_wh for hour in same_hour),
                grid_export_wh=fmean(hour.grid_export_wh for hour in same_hour),
                low_soc=max(0.0, min(deciles[0], middle) - RANGE_MARGIN),
                high_soc=min(100.0, max(deciles[-1], middle) + RANGE_MARGIN),
            )
        )
    full_at, full_probability = _likely_time(now, [run.full_at for run in runs])
    empty_at, empty_probability = _likely_time(now, [run.empty_at for run in runs])
    return BatteryForecast(
        combined, full_at, empty_at, full_probability, empty_probability
    )


def _likely_time(
    now: datetime, times: Sequence[datetime | None]
) -> tuple[datetime | None, float]:
    """Return the median time, None if it is unlikely, and the probability.

    A few dozen past days cannot prove that something is certain or impossible,
    so the probability keeps a small distance from 0 and 1.
    """
    known = sorted(time for time in times if time is not None)
    if known and known[0] <= now:  # already the case, in all scenarios
        return now, 1.0
    probability = (len(known) + 1) / (len(times) + 2)
    likely = round(probability, 2) >= MIN_PROBABILITY  # as it is shown
    return (known[len(known) // 2] if likely else None), probability
