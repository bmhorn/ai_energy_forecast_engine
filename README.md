# AI Energy Forecast Engine

Grundgerüst einer benutzerdefinierten Home-Assistant-Integration zur späteren
Prognose von PV-Ertrag und Stromverbrauch mit Machine Learning.

**Status: Projektstruktur, noch keine funktionsfähige Integration.**
Es gibt noch keine Prognosen, Modelle, Sensoren, Datenquellen oder Einrichtung
über die Benutzeroberfläche. Eine Installation stellt noch keine Funktionen bereit.

## Projektstruktur

```text
.
├── .github/
│   └── workflows/
│       └── validate.yaml       # Home-Assistant- und HACS-Prüfungen
├── custom_components/
│   └── ai_energy_forecast_engine/
│       ├── __init__.py         # Python-Paket der Integration
│       ├── const.py            # Technische Kennung (DOMAIN)
│       └── manifest.json       # Home-Assistant-Metadaten
├── .gitignore
├── hacs.json                   # HACS-Metadaten
├── LICENSE                     # MIT-Lizenz
└── README.md
```

Die technische Kennung lautet `ai_energy_forecast_engine`, der Anzeigename
**AI Energy Forecast Engine**. Der Name des lokalen Projektordners ist davon unabhängig.
Alle später für den Betrieb benötigten Dateien gehören in
`custom_components/ai_energy_forecast_engine/`.

## GitHub vorbereiten

1. In `custom_components/ai_energy_forecast_engine/manifest.json` alle Vorkommen von
   `YOUR_GITHUB_USERNAME` durch den eigenen GitHub-Benutzernamen ersetzen.
2. Ein öffentliches Repository anlegen, beispielsweise `ai_energy_forecast_engine`.
   Bei einem anderen Namen auch die URLs im Manifest anpassen.
3. Eine Repository-Beschreibung hinterlegen, Issues aktivieren und passende
   Topics setzen, beispielsweise `home-assistant`, `hacs`, `solar` und
   `machine-learning`.
4. Die beiliegende MIT-Lizenz und die Copyright-Angabe vor Veröffentlichung
   prüfen und bei Bedarf anpassen.
5. Die Dateien in das GitHub-Repository hochladen.

## Validierung

`.github/workflows/validate.yaml` führt bei Pushes und Pull Requests sowie
auf manuelle Anforderung zwei unabhängige Prüfungen aus:

- **hassfest:** Validierung der Home-Assistant-Integrationsmetadaten.
- **HACS:** Validierung des Repositorys als Integration.

Die vollständigen Prüfungen laufen auf GitHub. Platzhalter im Manifest und
fehlende Repository-Metadaten müssen vorher ersetzt bzw. ergänzt werden.
Die Prüfungen sind kein Funktionstest und bestätigen keine Kompatibilität
mit einer bestimmten Home-Assistant-Version.

### Branding vor Veröffentlichung ergänzen

HACS verlangt ein Integrations-Icon. Vor Veröffentlichung mindestens
`custom_components/ai_energy_forecast_engine/brand/icon.png` nach den aktuellen
[Home-Assistant-Branding-Vorgaben](https://developers.home-assistant.io/docs/creating_integration_file_structure/#brand-images-in-custom-integrations)
ergänzen. Ein Icon ist in diesem rein technischen Grundgerüst noch nicht enthalten.

Anschließend `ignore: brands` und den zugehörigen Kommentar aus
`.github/workflows/validate.yaml` entfernen. Nur diese Prüfung ist während der
Grundgerüst-Phase ausdrücklich ausgenommen.

## Spätere Verteilung über HACS

Nach Ergänzung der eigentlichen Integration und erfolgreicher Validierung:

1. Die Version im Manifest setzen, zum Beispiel auf `0.1.0`.
2. Auf GitHub ein Release mit passendem Tag, zum Beispiel `v0.1.0`, erstellen.
   Ein ZIP-Anhang ist bei dieser Struktur nicht notwendig. HACS kann auch den
   Standardbranch verwenden; Releases sind für nachvollziehbare Versionen empfohlen.
3. Das öffentliche Repository in HACS als benutzerdefiniertes Repository
   der Kategorie **Integration** hinzufügen und herunterladen.
4. Home Assistant neu starten. Die spätere Einrichtung hängt vom dann
   implementierten Konfigurationsweg ab; aktuell ist keine Einrichtung möglich.

Das Hochladen auf GitHub führt nicht automatisch zu einer Aufnahme in den
HACS-Standardkatalog. Dafür ist später eine gesonderte Aufnahme nach den
[HACS-Vorgaben](https://www.hacs.xyz/docs/publish/include/) erforderlich.

Eine Mindestversion von Home Assistant und zusätzliche Python-Abhängigkeiten
sind noch nicht festgelegt. Diese Angaben werden ergänzt, sobald die tatsächlich
benötigten APIs und Bibliotheken feststehen.

## Dokumentation

- [Home Assistant: Integrationsmanifest](https://developers.home-assistant.io/docs/creating_integration_manifest/)
- [HACS: Allgemeine Anforderungen](https://www.hacs.xyz/docs/publish/start/)
- [HACS: Integrationen](https://www.hacs.xyz/docs/publish/integration/)

## Lizenz

MIT, siehe [LICENSE](LICENSE).
