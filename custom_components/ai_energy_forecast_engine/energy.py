"""Solar forecast for the Home Assistant energy dashboard."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from .const import DOMAIN, TARGET_PV
from .coordinator import ForecastCoordinator


async def async_get_solar_forecast(
    hass: HomeAssistant, config_entry_id: str
) -> dict[str, dict[str, float | int]] | None:
    """Return the PV forecast of a config entry in Wh per hour."""
    entry = hass.config_entries.async_get_entry(config_entry_id)
    if (
        entry is None
        or entry.domain != DOMAIN
        or not isinstance(getattr(entry, "runtime_data", None), ForecastCoordinator)
        or (data := entry.runtime_data.data) is None
        or (hourly := data.hourly.get(TARGET_PV)) is None
    ):
        return None
    return {"wh_hours": {hour.isoformat(): round(wh, 1) for hour, wh in hourly.items()}}
