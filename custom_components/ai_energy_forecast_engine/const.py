"""Constants for the AI Energy Forecast Engine integration."""

from datetime import timedelta
import logging

DOMAIN = "ai_energy_forecast_engine"
LOGGER = logging.getLogger(__package__)

CONF_PV_ENTITY = "pv_entity"
CONF_CONSUMPTION_ENTITY = "consumption_entity"
CONF_WEATHER_ENTITY = "weather_entity"

UPDATE_INTERVAL = timedelta(hours=1)
RETRAIN_INTERVAL = timedelta(hours=24)
HISTORY_DAYS = 60
# The recorder keeps detailed state history only for a few days by default;
# older weather conditions come from the integration's own log.
WEATHER_HISTORY_DAYS = 10
WEATHER_LOG_DAYS = HISTORY_DAYS
DAY_AHEAD_KEEP_DAYS = 31

STORAGE_VERSION = 1

SERVICE_RETRAIN = "retrain"

TARGET_PV = "pv"
TARGET_CONSUMPTION = "consumption"
