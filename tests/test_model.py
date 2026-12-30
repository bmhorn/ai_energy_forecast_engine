"""Tests of the pure forecast models."""

from datetime import UTC, datetime, timedelta
import json
import random
from zoneinfo import ZoneInfo

import pytest

from custom_components.ai_energy_forecast_engine.model import (
    MIN_DAYS_FOR_ML,
    ForecastRange,
    HourInput,
    Location,
    clear_sky_index,
    intraday_factor,
    learned_peak,
    limit_exceeded,
    mean_absolute_error,
    past_scenarios,
    predict,
    solar_elevation,
    train,
    weighted_absolute_percentage_error,
)

BERLIN = Location(52.5, 13.4, ZoneInfo("Europe/Berlin"))
START = datetime(2026, 4, 1, tzinfo=UTC)


def _data(days: int, seed: int = 1):
    rng = random.Random(seed)
    hours, pv, consumption = [], [], []
    for i in range(days * 24):
        start = START + timedelta(hours=i)
        cloud, temperature = rng.random(), rng.uniform(0, 20)
        hours.append(HourInput(start, cloud, temperature))
        pv.append(
            5000 * clear_sky_index(BERLIN, start) * (1 - 0.75 * cloud**2)
            + rng.gauss(0, 50)
        )
        local = start.astimezone(BERLIN.time_zone)
        consumption.append(
            300
            + (400 if 17 <= local.hour <= 21 else 0)
            + (200 if local.weekday() >= 5 else 0)
            + 30 * max(0.0, 15 - temperature)
        )
    return hours, pv, consumption


def test_solar_elevation_matches_reference() -> None:
    # Berlin, summer solstice, solar noon: 90 - 52.5 + 23.44 = 60.9 degrees.
    noon = datetime(2026, 6, 21, 11, 13, tzinfo=UTC)
    assert solar_elevation(52.5, 13.4, noon) == pytest.approx(60.9, abs=0.5)
    assert solar_elevation(52.5, 13.4, datetime(2026, 6, 21, 23, tzinfo=UTC)) < 0


@pytest.mark.parametrize("target", ["pv", "consumption"])
def test_ridge_beats_baseline_with_weather(target: str) -> None:
    hours, pv, consumption = _data(45)
    values = pv if target == "pv" else consumption
    result = train(target, hours, values, BERLIN)
    assert result.metrics["selected"] == "ridge"
    assert (
        result.metrics["validation_mae_ridge_wh"]
        < result.metrics["validation_mae_profile_wh"]
    )


def test_short_history_uses_profile() -> None:
    hours, pv, _ = _data(MIN_DAYS_FOR_ML - 2)
    result = train("pv", hours, pv, BERLIN)
    assert result.model is not None
    assert result.model["kind"] == "profile"
    assert result.metrics["selected"] == "profile"


def test_no_history() -> None:
    result = train("consumption", [], [], BERLIN)
    assert result.model is None


def test_pv_is_zero_at_night_and_never_negative() -> None:
    hours, pv, _ = _data(30)
    model = train("pv", hours, pv, BERLIN).model
    night = HourInput(datetime(2026, 6, 1, 0, tzinfo=UTC), 0.2, 10)
    day = HourInput(datetime(2026, 6, 1, 11, tzinfo=UTC), 0.0, 20)
    night_value, day_value = predict(model, [night, day], BERLIN)
    assert night_value == 0
    assert day_value > 3000


def test_missing_weather_is_imputed() -> None:
    hours, _, consumption = _data(30)
    model = train("consumption", hours, consumption, BERLIN).model
    (value,) = predict(model, [HourInput(START + timedelta(days=31))], BERLIN)
    assert value > 0


def test_model_is_json_serializable() -> None:
    hours, pv, _ = _data(30)
    model = train("pv", hours, pv, BERLIN).model
    assert predict(json.loads(json.dumps(model)), hours[:24], BERLIN) == predict(
        model, hours[:24], BERLIN
    )


def test_mean_absolute_error() -> None:
    assert mean_absolute_error([1, 2, 3], [2, 2, 5]) == 1
    assert mean_absolute_error([], []) is None


def test_pv_limit_skips_capped_hours_and_clips_forecast() -> None:
    hours, pv, _ = _data(30)
    limit = 3000.0
    capped = [min(value, limit) for value in pv]
    result = train("pv", hours, capped, BERLIN, [limit] * len(hours))
    assert result.metrics["capped_hours"] > 0
    assert result.metrics["selected"] == "ridge"

    noon = HourInput(datetime(2026, 5, 1, 11, tzinfo=UTC), 0.0, 15)
    (clipped,) = predict(result.model, [noon], BERLIN, [limit])
    assert clipped == limit
    # Learned without the capped hours, the model is closer to the real
    # clear-sky potential than one trained on the flat top.
    true_potential = 5000 * clear_sky_index(BERLIN, noon.start)
    unlimited = train("pv", hours, capped, BERLIN).model
    (aware,) = predict(result.model, [noon], BERLIN)
    (naive,) = predict(unlimited, [noon], BERLIN)
    assert abs(aware - true_potential) < abs(naive - true_potential)


def test_pv_limit_can_change_per_hour() -> None:
    hours, pv, _ = _data(30)
    # Feed-in limit of 2000 Wh only in the second half of the period.
    limits = [None if i < len(hours) // 2 else 2000.0 for i in range(len(hours))]
    capped = [
        value if limit is None else min(value, limit)
        for value, limit in zip(pv, limits, strict=True)
    ]
    result = train("pv", hours, capped, BERLIN, limits)
    assert result.metrics["capped_hours"] > 0
    assert result.metrics["selected"] == "ridge"
    noon = HourInput(datetime(2026, 5, 1, 11, tzinfo=UTC), 0.0, 15)
    assert predict(result.model, [noon], BERLIN)[0] > 3000
    assert predict(result.model, [noon], BERLIN, [None])[0] > 3000


def test_day_off_uses_weekend_profile() -> None:
    hours, _, consumption = _data(10)
    model = train("consumption", hours, consumption, BERLIN).model
    # Wednesday 2026-04-01 18:00 local; as day off it gets the weekend level.
    wednesday = datetime(2026, 4, 1, 16, tzinfo=UTC)
    (workday,) = predict(model, [HourInput(wednesday, 0.5, 15)], BERLIN)
    (holiday,) = predict(model, [HourInput(wednesday, 0.5, 15, day_off=True)], BERLIN)
    assert holiday > workday + 100


def test_weighted_absolute_percentage_error() -> None:
    assert weighted_absolute_percentage_error([110, 90], [100, 100]) == 10
    assert weighted_absolute_percentage_error([1], [0]) is None


def test_limit_below_the_production_is_ignored() -> None:
    """An AC output limit does not cap PV that charges a battery directly."""
    hours, pv, _ = _data(30)
    limits = [2000.0] * len(hours)
    result = train("pv", hours, pv, BERLIN, limits)
    assert result.metrics["limit_exceeded"] is True
    assert "capped_hours" not in result.metrics
    assert result.metrics["learned_peak_w"] > 3000
    assert result.model == train("pv", hours, pv, BERLIN).model


def test_limit_exceeded_tolerates_single_hours() -> None:
    limits = [1000.0] * 20
    assert not limit_exceeded([1000.0] * 18 + [1500.0] * 2, limits)
    assert not limit_exceeded([1000.0] * 17 + [1500.0] * 3, limits)  # 15 %
    assert limit_exceeded([1000.0] * 9 + [1500.0] * 3 + [0.0] * 8, limits)
    assert not limit_exceeded([5000.0] * 20, [None] * 20)


def test_learned_peak_ignores_glitches() -> None:
    assert learned_peak([99999, 88888, 1500, 1400]) == 1500
    assert learned_peak([1, 2]) is None
    assert learned_peak([0, 0, 0]) is None


def test_intraday_factor() -> None:
    assert intraday_factor([], [], 1000) == 1
    assert intraday_factor([800], [1800], 1000) == pytest.approx(2)
    assert 0 < intraday_factor([1000], [0], 1000) < 0.2


def _radiation_data(days: int) -> tuple[list[HourInput], list[float]]:
    rng = random.Random(3)
    hours, pv = [], []
    for i in range(days * 24):
        start = START + timedelta(hours=i)
        sky = clear_sky_index(BERLIN, start)
        direct, diffuse = 800 * rng.random() * (sky > 0), 300 * sky
        # The reported cloud cover says nothing about the radiation.
        hours.append(HourInput(start, 1.0, 10, direct=direct, diffuse=diffuse))
        pv.append(2 * direct + 3 * diffuse)
    return hours, pv


def test_radiation_model_is_trained_as_candidate() -> None:
    hours, pv = _radiation_data(30)
    result = train("pv", hours, pv, BERLIN)
    # Never selected here: the coordinator decides, first by the backtest.
    assert result.model["kind"] in ("profile", "ridge")
    assert set(result.candidates) == {"profile", "radiation"}
    metrics = result.metrics
    assert metrics["backtest_weeks"] == 2
    assert set(metrics["ranges"]) <= {"radiation", "standard"}
    longer = train("pv", *_radiation_data(45), BERLIN).metrics["ranges"]
    assert set(longer) == {"radiation", "standard"}
    # The worse model gets the wider range.
    widths = {kind: r["day"][1] - r["day"][0] for kind, r in longer.items()}
    assert widths["radiation"] < widths["standard"]
    assert (
        metrics["backtest_mae_radiation_wh"] < 0.5 * metrics["backtest_mae_standard_wh"]
    )
    # One week to compare is not enough.
    short = train("pv", hours[: 22 * 24], pv[: 22 * 24], BERLIN)
    assert "radiation" in short.candidates
    assert "backtest_weeks" not in short.metrics
    model = json.loads(json.dumps(result.candidates["radiation"]))
    predicted = predict(model, hours, BERLIN)
    assert mean_absolute_error(predicted, pv) < 30
    assert mean_absolute_error(predicted, pv) < 0.2 * mean_absolute_error(
        predict(result.model, hours, BERLIN), pv
    )


def test_range_covers_most_days() -> None:
    rng = random.Random(5)
    # Ten hours a day; the whole day is brighter or darker than forecast.
    days = [
        [(300.0, 300.0 * factor * rng.uniform(0.7, 1.3)) for _ in range(10)]
        for factor in (rng.uniform(0.2, 2) for _ in range(200))
    ]
    learned = ForecastRange.learn(days, 1000)
    low, high = learned.of_total([300.0] * 10)
    assert 0 < low < 3000 < high
    inside = sum(low <= sum(a for _, a in day) <= high for day in days)
    assert inside / len(days) == pytest.approx(0.8, abs=0.02)
    low, high = learned.of_hour(300)
    inside = sum(low <= a <= high for day in days for _, a in day)
    assert inside / 2000 == pytest.approx(0.8, abs=0.02)
    assert ForecastRange.from_dict(json.loads(json.dumps(learned.as_dict())))


def test_range_limits() -> None:
    learned = ForecastRange((0.5, 2.0), (0.5, 2.0), 1000)
    assert learned.of_hour(0) == (0, 0)
    assert learned.of_hour(300, limit=400) == (135, 400)
    # A forecast above the limit still lies inside its range.
    assert learned.of_hour(500, limit=400)[1] == 500
    assert learned.of_total([0, 0]) == (0, 0)
    assert learned.of_total([10])[1] == learned.of_hour(10)[1]
    # Always contains the forecast, even if the past was always darker.
    darker = ForecastRange.learn([[(100.0, 50.0)]] * 14, 1000)
    assert darker.of_hour(100) == (pytest.approx(50, abs=1), pytest.approx(100))
    # Too little to learn from.
    assert ForecastRange.learn([[(100.0, 50.0)]] * 13, 1000) is None
    assert ForecastRange.learn([[(100.0, 50.0)]] * 14, None) is None
    assert ForecastRange.learn([[(0.0, 0.0)]] * 14, 1000) is None


def test_radiation_model_needs_radiation() -> None:
    hours, pv, consumption = _data(30)
    assert set(train("pv", hours, pv, BERLIN).candidates) == {"profile"}
    assert set(train("consumption", hours, consumption, BERLIN).candidates) == {
        "profile"
    }


def test_training_keeps_past_days() -> None:
    hours, pv = _radiation_data(30)
    past = train("pv", hours, pv, BERLIN).past
    assert set(past) == {"radiation", "standard"}
    # Two weeks of whole local days; the first and the last one are incomplete.
    assert len(past["radiation"]) == 13
    assert all(len(day) == 24 for day in past["radiation"].values())
    assert json.loads(json.dumps(past)) == past

    measured = {h.start: v for h, v in zip(hours, pv, strict=True)}
    day = max(past["radiation"])
    noon = datetime.fromisoformat(f"{day}T12:00:00+02:00").astimezone(UTC)
    assert past["radiation"][day][12][1] == round(measured[noon])

    hours, pv, consumption = _data(30)
    assert set(train("consumption", hours, consumption, BERLIN).past) == {"standard"}
    # Without radiation there is no range for PV either.
    assert train("pv", hours, pv, BERLIN).past == {}


def test_past_scenarios() -> None:
    midnight = datetime(2026, 4, 30, 22, tzinfo=UTC)  # 1 May, 00:00 local
    hours = [midnight + timedelta(hours=i) for i in range(48)]
    pv = [1000.0 if 8 <= i % 24 < 16 else 0.0 for i in range(48)]

    def past_day(factor: float):
        return [[value, value * factor] for value in pv[:24]]

    def used(measured: float):
        return [[300, measured]] * 24

    def scenarios(now: datetime, **kwargs):
        return past_scenarios(
            now,
            hours,
            pv,
            [300.0] * 48,
            past_pv={
                "2026-04-01": past_day(1),
                "2026-04-02": past_day(0.5),
                "2026-04-03": past_day(2),
                "2026-04-05": past_day(1),  # the 4th is missing
            },
            past_consumption={
                f"2026-04-0{day}": used(measured)
                for day, measured in ((1, 300), (2, 500), (3, 0), (5, 300))
            },
            time_zone=BERLIN.time_zone,
            peak=1000,
            **kwargs,
        )

    # Pairs of consecutive days: 1st and 2nd, 2nd and 3rd.
    first, second = scenarios(midnight)
    assert first[0][10] == pytest.approx(1000)
    assert first[0][34] == pytest.approx(500)
    assert first[1] == [300.0] * 24 + [500.0] * 24
    assert second[0][10] == pytest.approx(500)
    assert second[0][34] == pytest.approx(2000)
    assert second[1] == [500.0] * 24 + [0.0] * 24
    assert first[0][0] == second[0][0] == 0
    assert scenarios(midnight, pv_limit=1500)[1][0][34] == 1500

    # At noon, today's measurements have already corrected most of the error.
    _, second = scenarios(midnight + timedelta(hours=12))
    assert 800 < second[0][13] < 1200
    assert second[0][34] == pytest.approx(2000)
