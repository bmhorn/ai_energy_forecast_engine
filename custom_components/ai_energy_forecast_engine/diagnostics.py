"""Diagnostics for the AI Energy Forecast Engine."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import ForecastConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ForecastConfigEntry
) -> dict[str, Any]:
    """Return model and data details for troubleshooting.

    Location and raw history are left out on purpose.
    """
    coordinator = entry.runtime_data
    data = coordinator.data
    stored = coordinator.stored
    days, radiation, standard = coordinator.radiation_comparison()
    return {
        "config": coordinator.config,
        "trained_at": stored.get("trained_at"),
        "models": {
            target: {
                "kind": model.get("kind"),
                "parameters": len(model.get("coef") or model.get("values") or []),
            }
            for target, model in stored.get("models", {}).items()
            if model
        },
        "training_metrics": stored.get("metrics"),
        "accuracy": data.accuracy if data else None,
        "accuracy_days": {
            target: len(history) for target, history in data.accuracy_history.items()
        }
        if data
        else None,
        "skill": data.skill if data else None,
        "active_models": data.models if data else None,
        # Mean hourly error in Wh of both PV models on the same days.
        "radiation_comparison": {
            "days": days,
            "radiation_mae_wh": round(radiation / days, 1) if days else None,
            "standard_mae_wh": round(standard / days, 1) if days else None,
        },
        "learned_battery": stored.get("battery"),
        "battery_release": coordinator.battery_release(),
        # Days from which the ranges are derived.
        "past_days": {
            target: {kind: len(days) for kind, days in kinds.items()}
            for target, kinds in stored.get("past_days", {}).items()
        },
        "intraday_factor": data.intraday_factor if data else None,
        "weather_log_hours": len(stored.get("weather", {})),
        "weather_forecast_available": data.weather_available if data else None,
        "weather_source": data.weather_source if data else None,
        "forecast_hours": len(data.hours) if data else 0,
    }
