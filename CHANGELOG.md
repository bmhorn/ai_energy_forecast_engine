# Changelog

All notable changes to this integration. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow
[Semantic Versioning](https://semver.org/).

This file is generated from the commit messages by `scripts/changelog.py`
when a release is made. Each version's section becomes the release text on
GitHub, which HACS shows in Home Assistant.

## [Unreleased]

## [0.8.1] - 2026-12-30

### Changed

- Improve when the battery is forecast to become full or empty

## [0.8.0] - 2026-12-30

### Added

- Add a likely range and probabilities to the battery forecast
- Add the consumption forecast to the battery chart of the card

## [0.7.5] - 2026-12-30

### Changed

- Improve the card width: fill the whole section by default

## [0.7.4] - 2026-12-30

### Fixed

- Fix the discharge release after a restart

## [0.7.3] - 2026-12-30

### Changed

- Improve the battery forecast by detecting the discharge release
- Improve the release threshold: enter it as in the controller

## [0.7.2] - 2026-12-27

### Added

- Add a likely range to the PV forecast

## [0.7.1] - 2026-12-24

### Changed

- Improve the PV model choice, today's total and the battery simulation
  - The radiation model for PV is used right away if it would have been better over the last weeks. From 14 evaluated days on, the real forecasts decide
  - The forecast for today now consists of the measured energy of the finished hours and the forecast for the rest of the day
  - The battery simulation learns the loss at rest and how much PV energy the house really uses directly; the rest charges the battery
  - Models are retrained once after the update

## [0.7.0] - 2026-12-24

### Added

- Add self-learning PV peak and battery values and a radiation model
  - The PV power limit is now a start value. When measurements regularly exceed it, the learned peak is used instead; a refuted limit entity also raises a repair issue
  - New battery options: AC output power shared by PV and battery, and a discharge release for controllers that lock the battery until a certain state of charge
  - Battery capacity and efficiency are learned from the measured values
  - The PV forecast for the rest of today is corrected with the energy measured so far
  - A second PV model based on solar radiation runs in the background and takes over once it was better over at least 14 evaluated days
  - New diagnostic sensors: deviation of yesterday's daily total and skill compared to the baseline
  - Models are retrained once after the update. Hybrid inverters: enter the AC output limit in the battery section, not as PV power limit

## [0.6.0] - 2026-12-18

### Added

- Add battery state-of-charge forecast

### Changed

- Let the dashboard card show PV, consumption or both, today or tomorrow
- Show the battery forecast in the dashboard card

## [0.5.0] - 2026-12-17

### Added

- Add dashboard card and accuracy history

## [0.4.0] - 2026-12-17

### Added

- Add measured hourly values of today as actual attribute

## [0.3.1] - 2026-12-17

### Changed

- Show why Open-Meteo cannot be reached during setup

## [0.3.0] - 2026-12-17

### Added

- Add grid balance consumption and PV limit entity
  - Consumption from the grid balance for meters at the grid connection (e.g. Shelly Pro 3EM): grid import + PV + battery discharge - grid export - battery charge, computed per hour from long-term statistics of all meters in one query; hours with a missing meter are skipped.
  - PV power limit from an entity (sensor, number, input_number; W or kW). Training uses the limit valid in each hour (long-term means, gaps from the state history); the forecast uses the current value, the fixed limit is the fallback. The model now takes per-hour limits.
  - Config flow: new collapsed "grid balance" section, validation for conflicting or incomplete settings and non-power limit entities.
  - README restructured for users, CONTRIBUTING.md for developers.

## [0.2.0] - 2026-12-17

### Added

- Add integration categories to manifest

## [0.1.0] - 2026-12-17

### Added

- Implement AI energy forecast integration 0.1.0
  - Config and options flow for PV/consumption energy sensors and an optional weather entity
  - Coordinator: hourly energy from recorder long-term statistics, hourly weather forecast, own weather log, daily training in the executor
  - Pure-Python models: hourly profile baseline and ridge regression; ridge is only used when it beats the baseline on the last 7 days
  - Sensors for today, remaining today, tomorrow, current and next hour, and yesterday's day-ahead forecast error
  - Energy dashboard solar forecast, retrain action, diagnostics
  - Temperatures normalized to Celsius (Celsius, Fahrenheit and Kelvin input)
  - Integration icon, translations (en, de)
  - Dev setup pinned to HA 2026.10.4 with pytest-homeassistant-custom-component, Ruff config, lint and test job in CI
- Add Open-Meteo weather, PV limit, large consumers and holidays
  - Open-Meteo as opt-in weather source for both training history (60 days) and forecast; weather entity is the fallback. Coordinates are rounded to two decimals. iot_class is now cloud_polling.
  - Advanced options: PV power limit (capped hours are not learned, forecast is clipped), large consumers subtracted from consumption, workday sensor for holidays.
  - Config flow checks that energy sensors have long-term statistics and that Open-Meteo is reachable; repair issue while a sensor has no history.
  - Percentage forecast error sensor (WAPE).
  - Ridge penalty is now relative to each feature's scale and temperature is centered; the absolute penalty let the temperature term absorb the base level (synthetic PV MAE 290 Wh -> 51 Wh).
  - With a PV limit, model selection validates against all hours with the clipped forecast instead of skipping capped hours.
  - Changed options now trigger retraining; pending data is saved on unload.
  - Weather state written exactly at the query start is no longer dropped.
  - Storage version 1.2 with migration from 1.1.
  - Tests against the real recorder, coverage gate (90 %) in CI.

[Unreleased]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.8.1...HEAD
[0.8.1]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.7.5...v0.8.0
[0.7.5]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.7.4...v0.7.5
[0.7.4]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.7.3...v0.7.4
[0.7.3]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.7.2...v0.7.3
[0.7.2]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/bmhorn/ai_energy_forecast_engine/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/bmhorn/ai_energy_forecast_engine/releases/tag/v0.1.0
