# Mitwirken

Beiträge sind willkommen. Größere Änderungen bitte vorher in einem
[Issue](https://github.com/bmhorn/ai_energy_forecast_engine/issues) besprechen.

## Entwicklungsumgebung

Entwickelt und getestet wird gegen **Home Assistant Core 2026.10.4**. Diese
Version setzt `pytest-homeassistant-custom-component` 0.13.375 voraus. Beide
Versionen stehen in `requirements-dev.txt` und werden nur gemeinsam
aktualisiert. Benötigt wird Python 3.14.2 oder neuer.

```bash
python3.14 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

## Tests und Linting

```bash
python -m pytest --cov
ruff check .
ruff format --check .
```

Die Testabdeckung muss mindestens 90 % betragen. Statistik- und
Wetterabfragen werden zusätzlich gegen einen echten Recorder getestet.

Der Workflow `.github/workflows/validate.yaml` führt bei Pushes auf `main`
und bei Pull Requests diese Prüfungen aus:

- **hassfest:** prüft die Metadaten der Integration.
- **HACS:** prüft das Repository als HACS-Integration.
- **Lint and tests:** Ruff und Pytest.

## Projektstruktur

```text
custom_components/ai_energy_forecast_engine/
├── __init__.py        # Setup, Entladen, Aktion retrain
├── config_flow.py     # Einrichtung und Optionen
├── coordinator.py     # Daten, Training, Prognose, Genauigkeit
├── model.py           # Modelle (ohne Home-Assistant-Bezug)
├── sensor.py          # Sensoren
├── energy.py          # Anbindung an das Energie-Dashboard
├── open_meteo.py      # Wetterhistorie und -vorhersage von Open-Meteo
├── diagnostics.py     # Diagnosedaten
├── card/              # Dashboard-Karte (JavaScript ohne Abhängigkeiten)
├── brand/             # Integrations-Icon
└── translations/      # en, de
assets/icon.svg        # Vorlage des Icons
scripts/release.py     # Release-Skript
tests/                 # Pytest-Tests
```

## Icon

Das Icon liegt nach den
[Branding-Vorgaben von Home Assistant](https://developers.home-assistant.io/docs/creating_integration_file_structure/#brand-images-in-custom-integrations)
in `custom_components/ai_energy_forecast_engine/brand/`. Die Vorlage ist
`assets/icon.svg`. Nach Änderungen die PNG-Dateien neu erzeugen:

```bash
B=custom_components/ai_energy_forecast_engine/brand
rsvg-convert -w 256 -h 256 assets/icon.svg -o $B/icon.png
rsvg-convert -w 512 -h 512 assets/icon.svg -o $B/icon@2x.png
```

## Release

Releases werden auf `main` erstellt. Das Arbeitsverzeichnis muss dabei
sauber sein:

```bash
python scripts/release.py patch --push   # oder minor, major, current, X.Y.Z
```

Das Skript erhöht die Version in `manifest.json`, committet
`Release vX.Y.Z`, setzt den Tag `vX.Y.Z` und pusht beides. Der Tag-Push
startet `.github/workflows/release.yaml`. Der Workflow prüft, ob Tag und
Manifest-Version übereinstimmen, und erstellt das GitHub-Release mit
automatisch generierten Release Notes. Ohne `--push` passiert alles nur
lokal.

Die Mindestversion von Home Assistant in `hacs.json` (2026.10.0) ist die
älteste getestete Version.
