# AI Energy Forecast Engine

Benutzerdefinierte Home-Assistant-Integration, die PV-Ertrag und Stromverbrauch
für heute und morgen stundengenau prognostiziert. Die Modelle lernen aus den
Langzeitstatistiken der eigenen Energiesensoren und optional aus einer
Wettervorhersage.

**Status: 0.1.0, erste funktionsfähige Version, noch nicht im Alltag erprobt.**

## Funktionen

- Einrichtung über die Oberfläche: PV-Energiesensor und/oder
  Verbrauchs-Energiesensor, optional eine Wetter-Entität mit Stundenvorhersage.
  Änderungen später über **Optionen**.
- Je Ziel (PV, Verbrauch) die Sensoren *Prognose heute*, *Rest heute*, *morgen*,
  *aktuelle Stunde*, *nächste Stunde* (kWh) sowie *Prognosefehler gestern*
  (mittlerer stündlicher Fehler in Wh). Die Tagessensoren enthalten die
  Stundenwerte im Attribut `forecast`; es wird nicht in der Datenbank gespeichert.
- Die PV-Prognose erscheint im **Energie-Dashboard**: unter
  *Einstellungen → Dashboards → Energie → Solarproduktion → Prognose* den
  Eintrag dieser Integration auswählen.
- Aktion `ai_energy_forecast_engine.retrain` trainiert sofort neu.
- Diagnosedaten (Modelltyp, Trainings- und Validierungsfehler) über
  *Diagnose herunterladen*. Standort und Rohdaten sind nicht enthalten.

## Funktionsweise

1. **Daten:** Stündliche Energie der letzten 60 Tage aus den
   Recorder-Langzeitstatistiken. Die Energiesensoren brauchen deshalb
   `state_class: total_increasing` bzw. `total`, wie es das Energie-Dashboard
   ohnehin verlangt. Wetterdaten stammen aus dem Recorder-Verlauf der
   Wetter-Entität (Standard: 10 Tage) und aus einem eigenen stündlichen
   Wetterprotokoll, das mit der Zeit bis auf 60 Tage anwächst.
2. **Modelle** (reines Python, keine zusätzlichen Pakete, läuft auf jedem
   System inklusive Raspberry Pi):
   - *Baseline:* Mittelwert gleicher Stunden (PV: letzte 14 Tage;
     Verbrauch: letzte 28 Tage, getrennt nach Werktag und Wochenende).
   - *Ridge-Regression:* PV über berechneten Sonnenstand je Stunde (erfasst
     Ausrichtung und Verschattung), Bewölkung und Temperatur; Verbrauch über
     Stunde × Tagtyp sowie Heiz- und Kühlgradstunden.
   - Temperaturen werden beim Einlesen nach °C umgerechnet. Die Einheit kommt
     aus dem Attribut `temperature_unit` der Wetter-Entität, sonst aus dem
     Einheitensystem von Home Assistant. Celsius, Fahrenheit und Kelvin
     funktionieren daher gleichermaßen.
3. **Modellwahl:** Ab 14 Tagen Historie werden beide Modelle auf allen Daten
   außer den letzten 7 Tagen trainiert und auf diesen 7 Tagen verglichen. Nur
   wenn die Regression die Baseline schlägt, wird sie verwendet. Darunter gilt
   immer die Baseline. Das Training läuft täglich im Hintergrund-Thread.
4. **Prognose:** stündlich für heute und morgen. Fehlende Wetterwerte werden
   durch Mittelwerte ersetzt.
5. **Erfolgskontrolle:** Die zuletzt am Vortag erstellte Prognose eines Tages
   wird gespeichert und am Folgetag mit den Messwerten verglichen
   (Sensor *Prognosefehler gestern*).

Ohne Historie sind die Sensoren *nicht verfügbar*; nach der ersten Stunde mit
Statistikdaten erscheint die Baseline-Prognose.

## Projektstruktur

```text
.
├── .github/workflows/validate.yaml  # hassfest, HACS, Ruff und Pytest
├── custom_components/
│   └── ai_energy_forecast_engine/
│       ├── __init__.py              # Setup, Entladen, Aktion retrain
│       ├── config_flow.py           # Einrichtung und Optionen
│       ├── coordinator.py           # Daten, Training, Prognose, Genauigkeit
│       ├── model.py                 # Modelle (ohne Home-Assistant-Bezug)
│       ├── sensor.py                # Sensoren
│       ├── energy.py                # Anbindung Energie-Dashboard
│       ├── diagnostics.py           # Diagnosedaten
│       ├── const.py, manifest.json, services.yaml, icons.json
│       ├── brand/                   # Integrations-Icon
│       └── translations/            # en, de
├── assets/icon.svg                  # Vorlage des Icons
├── tests/                           # Pytest-Tests
├── hacs.json
├── pyproject.toml                   # Ruff- und Pytest-Konfiguration
└── requirements-dev.txt             # Entwicklungswerkzeuge
```

## GitHub vorbereiten

1. In `custom_components/ai_energy_forecast_engine/manifest.json` prüfen, ob
   `bmhorn` der richtige GitHub-Benutzername ist.
2. Ein öffentliches Repository anlegen, beispielsweise `ai_energy_forecast_engine`.
   Bei einem anderen Namen auch die URLs im Manifest anpassen.
3. Eine Repository-Beschreibung hinterlegen, Issues aktivieren und passende
   Topics setzen, beispielsweise `home-assistant`, `hacs`, `solar` und
   `machine-learning`.
4. Die beiliegende MIT-Lizenz und die Copyright-Angabe vor Veröffentlichung
   prüfen und bei Bedarf anpassen.
5. Die Dateien in das GitHub-Repository hochladen.

## Lokale Entwicklungsumgebung

Entwickelt und getestet wird gegen **Home Assistant Core 2026.10.4**, die
Version, die `pytest-homeassistant-custom-component` 0.13.375 voraussetzt.
Beide Versionen stehen in `requirements-dev.txt` und werden nur gemeinsam
aktualisiert. Benötigt wird Python 3.14 ab 3.14.2.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Unter Windows wird die Umgebung in PowerShell mit `.venv\Scripts\Activate.ps1`
aktiviert.

```bash
python -m pytest
ruff check .
ruff format --check .
```

Die Tests prüfen Modelle, Einrichtung, Optionen, Sensoren, Energie-Dashboard,
Aktion, Genauigkeitsmessung und Diagnosedaten. Die Recorder-Statistiken werden
dabei durch synthetische Daten ersetzt.

## Validierung

`.github/workflows/validate.yaml` führt bei Pushes auf `main`, Pull Requests
sowie auf manuelle Anforderung drei Prüfungen aus:

- **hassfest:** Validierung der Home-Assistant-Integrationsmetadaten.
- **HACS:** Validierung des Repositorys als Integration.
- **Lint and tests:** Ruff und Pytest.

hassfest und HACS laufen nur auf GitHub; fehlende Repository-Metadaten
(Beschreibung, Topics) müssen dort ergänzt werden.

### Icon

Das Integrations-Icon liegt nach den
[Home-Assistant-Branding-Vorgaben](https://developers.home-assistant.io/docs/creating_integration_file_structure/#brand-images-in-custom-integrations)
in `custom_components/ai_energy_forecast_engine/brand/` (`icon.png` 256×256,
`icon@2x.png` 512×512). Die Vorlage ist `assets/icon.svg`; nach Änderungen neu
rendern:

```bash
B=custom_components/ai_energy_forecast_engine/brand
rsvg-convert -w 256 -h 256 assets/icon.svg -o $B/icon.png
rsvg-convert -w 512 -h 512 assets/icon.svg -o $B/icon@2x.png
```

## Verteilung über HACS

Nach erfolgreicher Validierung:

1. Release erstellen, auf `main` mit sauberem Arbeitsverzeichnis:
   ```bash
   python scripts/release.py patch --push   # oder minor, major, current, X.Y.Z
   ```
   Das Skript erhöht die Version in `manifest.json`, committet `Release vX.Y.Z`,
   setzt den Tag `vX.Y.Z` und pusht beides. Der Tag-Push startet den Workflow
   `.github/workflows/release.yaml`. Er prüft, ob Tag und Manifest-Version
   übereinstimmen, und erstellt das GitHub-Release mit generierten Release Notes.
   Ohne `--push` passiert alles nur lokal. Ein ZIP-Anhang ist bei dieser
   Struktur nicht notwendig.
3. Das öffentliche Repository in HACS als benutzerdefiniertes Repository
   der Kategorie **Integration** hinzufügen und herunterladen.
4. Home Assistant neu starten und die Integration unter
   *Einstellungen → Geräte & Dienste → Integration hinzufügen* einrichten.

Das Hochladen auf GitHub führt nicht automatisch zu einer Aufnahme in den
HACS-Standardkatalog. Dafür ist später eine gesonderte Aufnahme nach den
[HACS-Vorgaben](https://www.hacs.xyz/docs/publish/include/) erforderlich.

Als Mindestversion ist in `hacs.json` Home Assistant 2026.10.0 eingetragen,
die älteste getestete Version. Laufzeitabhängigkeiten gibt es keine.

## Dokumentation

- [Home Assistant: Integrationsmanifest](https://developers.home-assistant.io/docs/creating_integration_manifest/)
- [HACS: Allgemeine Anforderungen](https://www.hacs.xyz/docs/publish/start/)
- [HACS: Integrationen](https://www.hacs.xyz/docs/publish/integration/)

## Lizenz

MIT, siehe [LICENSE](LICENSE).
