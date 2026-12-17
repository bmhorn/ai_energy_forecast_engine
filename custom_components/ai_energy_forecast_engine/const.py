"""Constants for the AI Energy Forecast Engine integration."""

from datetime import timedelta
import logging

DOMAIN = "ai_energy_forecast_engine"
LOGGER = logging.getLogger(__package__)

CONF_PV_ENTITY = "pv_entity"
CONF_CONSUMPTION_ENTITY = "consumption_entity"
# Consumption from the grid balance (meter at the grid connection):
# import + PV + battery discharge - export - battery charge.
CONF_GRID_IMPORT_ENTITY = "grid_import_entity"
CONF_GRID_EXPORT_ENTITY = "grid_export_entity"
CONF_BATTERY_CHARGE_ENTITY = "battery_charge_entity"
CONF_BATTERY_DISCHARGE_ENTITY = "battery_discharge_entity"
CONF_WEATHER_ENTITY = "weather_entity"
CONF_OPEN_METEO = "open_meteo"
CONF_PV_LIMIT = "pv_limit_w"
CONF_PV_LIMIT_ENTITY = "pv_limit_entity"
CONF_EXCLUDED_ENTITIES = "excluded_entities"
CONF_WORKDAY_ENTITY = "workday_entity"

UPDATE_INTERVAL = timedelta(hours=1)
RETRAIN_INTERVAL = timedelta(hours=24)
HISTORY_DAYS = 60
# The recorder keeps detailed state history only for a few days by default;
# older weather conditions come from the integration's own log.
WEATHER_HISTORY_DAYS = 10
WEATHER_LOG_DAYS = HISTORY_DAYS
DAY_AHEAD_KEEP_DAYS = 31

STORAGE_VERSION = 1
# 1.2: accuracy entries gained "wape_percent"; models record their config.
# 1.3: accuracy keeps one entry per evaluated day.
STORAGE_MINOR_VERSION = 3

SERVICE_RETRAIN = "retrain"

# Dashboard card shipped with the integration (card/ folder).
CARD_FILE = "ai-energy-forecast-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILE}"

TARGET_PV = "pv"
TARGET_CONSUMPTION = "consumption"

ISSUE_NO_HISTORY = "no_history"
