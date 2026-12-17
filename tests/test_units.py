"""Tests of the temperature normalization."""

import pytest

from custom_components.ai_energy_forecast_engine.coordinator import to_celsius


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        (20, "°C", 20.0),
        (68, "°F", 20.0),
        (32, "°F", 0.0),
        (293.15, "K", 20.0),
        ("12.5", None, 12.5),  # no unit: already Celsius
        (None, "°F", None),
        ("n/a", "°C", None),
        (20, "parsec", None),
    ],
)
def test_to_celsius(value, unit, expected) -> None:
    result = to_celsius(value, unit)
    if expected is None:
        assert result is None
    else:
        assert result == pytest.approx(expected)
