"""The AI Energy Forecast Engine integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, SERVICE_RETRAIN, TARGET_CONSUMPTION, TARGET_PV
from .coordinator import (
    ForecastConfigEntry,
    ForecastCoordinator,
    forecast_store,
    issue_id,
)

PLATFORMS: list[Platform] = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's services."""

    async def _async_retrain(call: ServiceCall) -> None:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                await entry.runtime_data.async_retrain()

    hass.services.async_register(DOMAIN, SERVICE_RETRAIN, _async_retrain)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ForecastConfigEntry) -> bool:
    """Set up a forecast from a config entry."""
    coordinator = ForecastCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ForecastConfigEntry) -> bool:
    """Unload a config entry and persist pending data right away.

    Otherwise a reload (for example after changing options) could read the
    store before the delayed save has written it.
    """
    coordinator = entry.runtime_data
    await coordinator.store.async_save(coordinator.stored)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ForecastConfigEntry) -> None:
    """Delete stored models when the entry is removed."""
    await forecast_store(hass, entry.entry_id).async_remove()
    for target in (TARGET_PV, TARGET_CONSUMPTION):
        ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id, target))
