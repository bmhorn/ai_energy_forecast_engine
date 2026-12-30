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
# Battery forecast: simulated from the PV and consumption forecasts.
CONF_BATTERY_SOC_ENTITY = "battery_soc_entity"
CONF_BATTERY_CAPACITY = "battery_capacity_kwh"
CONF_BATTERY_CAPACITY_ENTITY = "battery_capacity_entity"
CONF_BATTERY_MIN_SOC_ENTITY = "battery_min_soc_entity"
CONF_BATTERY_MAX_SOC_ENTITY = "battery_max_soc_entity"
CONF_BATTERY_POWER = "battery_power_w"
CONF_BATTERY_EFFICIENCY = "battery_efficiency"
DEFAULT_BATTERY_EFFICIENCY = 90
# AC output limit of a hybrid inverter, shared by PV and battery.
CONF_AC_LIMIT = "ac_limit_w"
CONF_AC_LIMIT_ENTITY = "ac_limit_entity"
# Controllers that release the discharge only above a state of charge.
CONF_BATTERY_RELEASE_ENTITY = "battery_release_entity"
CONF_BATTERY_RELEASE_SOC = "battery_release_soc"

UPDATE_INTERVAL = timedelta(hours=1)
# The battery forecast starts from the current state of charge.
BATTERY_REFRESH_INTERVAL = timedelta(minutes=5)
RETRAIN_INTERVAL = timedelta(hours=24)
HISTORY_DAYS = 60
# The recorder keeps detailed state history only for a few days by default;
# older weather conditions come from the integration's own log.
WEATHER_HISTORY_DAYS = 10
WEATHER_LOG_DAYS = HISTORY_DAYS
DAY_AHEAD_KEEP_DAYS = 31
# From this many evaluated days on, real forecasts decide between the radiation
# and the cloud model; before that, the backtest on the history decides.
CANDIDATE_MIN_DAYS = 14
# Room above the highest production seen, once a configured limit is refuted.
LEARNED_PEAK_MARGIN = 1.15
# Learned battery values must be within this range of the configured capacity.
LEARNED_CAPACITY_RANGE = (0.5, 1.5)
MIN_LEARNED_EFFICIENCY = 0.5
# How far to look back for the last time the battery was empty.
RELEASE_LOOKBACK_DAYS = 14
# More than this is not a loss at rest but a wrong sensor (% per hour).
MAX_LEARNED_IDLE_LOSS = 1.0
# Raise to retrain stored models after an update that changes the training.
TRAINING_VERSION = 7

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
ISSUE_PV_LIMIT_EXCEEDED = "pv_limit_exceeded"
