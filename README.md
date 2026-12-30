# AI Energy Forecast Engine

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories/)
[![Validate](https://github.com/bmhorn/ai_energy_forecast_engine/actions/workflows/validate.yaml/badge.svg)](https://github.com/bmhorn/ai_energy_forecast_engine/actions/workflows/validate.yaml)
[![Release](https://img.shields.io/github/v/release/bmhorn/ai_energy_forecast_engine)](https://github.com/bmhorn/ai_energy_forecast_engine/releases)

Eine Home-Assistant-Integration, die **PV-Ertrag** und **Stromverbrauch** für
heute und morgen stundengenau vorhersagt. Sie lernt aus den Daten deiner
eigenen Energiesensoren und berücksichtigt das Wetter. Du brauchst dafür weder
Cloud-Konto noch API-Schlüssel oder Angaben zur Anlage wie Ausrichtung,
Neigung oder Modulleistung.

> [!NOTE]
> Das Projekt ist noch jung. Die Integration ist funktionsfähig und getestet,
> aber noch nicht lange im Alltag erprobt. Rückmeldungen und Fehlerberichte
> sind willkommen.

## Funktionen

- **Stündliche Prognose** für PV-Erzeugung und Hausverbrauch, für heute und
  morgen.
- **Lernt von selbst** aus den Langzeitstatistiken der letzten 60 Tage.
  Ausrichtung, Verschattung und Verbrauchsgewohnheiten ergeben sich aus den
  Messwerten.
- **Verbrauch aus der Netzbilanz:** Wer nur einen Zähler am Netzanschluss
  hat, etwa einen Shelly Pro 3EM, bekommt den Hausverbrauch aus Netzbezug,
  Einspeisung, PV und optional Batterie berechnet.
- **Akku-Prognose:** Aus PV- und Verbrauchsprognose wird der Akkustand für
  heute und morgen simuliert, mit Zeitpunkt „voll“ bzw. „leer“ und dem
  erwarteten Netzbezug.
- **Wetter von Open-Meteo** (kostenlos, ohne Konto) oder von einer
  vorhandenen Wetter-Entität.
- **Energie-Dashboard:** Die PV-Prognose lässt sich dort direkt als
  Solarprognose einbinden.
- **Erfolgskontrolle:** Sensoren zeigen, wie genau die Prognose für gestern
  war, mit Verlauf der letzten 31 Tage.
- **Dashboard-Karte:** Eine mitgelieferte Karte zeigt die Stundenprognose
  neben den Messwerten und wie gut die Prognose der letzten Tage war.
- **Optionale Verfeinerungen:** PV-Leistungsgrenze (fest oder dynamisch),
  Herausrechnen von Großverbrauchern wie Wallbox oder Wärmepumpe sowie
  Feiertage über die Workday-Integration.
- **Läuft überall:** reines Python ohne zusätzliche Pakete, auch auf einem
  Raspberry Pi.

## Voraussetzungen

- Home Assistant **2026.10** oder neuer.
- Mindestens ein zählender Energiesensor (kWh) für PV-Erzeugung oder
  Hausverbrauch mit `state_class: total_increasing` oder `total`. Sensoren,
  die du im Energie-Dashboard nutzen kannst, erfüllen das bereits. Statt
  eines Verbrauchssensors gehen auch Zähler für Netzbezug und Einspeisung,
  siehe [Netzbilanz](#verbrauch-aus-der-netzbilanz).
- Am besten einige Wochen Messhistorie. Die erste Prognose gibt es schon nach
  einer Stunde. Wie die Genauigkeit mit der Zeit steigt, steht unter
  [Funktionsweise](#funktionsweise).

## Installation

### Über HACS (empfohlen)

[![Repository in HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=bmhorn&repository=ai_energy_forecast_engine&category=integration)

1. In HACS oben rechts im Menü **Benutzerdefinierte Repositories** öffnen.
2. `https://github.com/bmhorn/ai_energy_forecast_engine` mit dem Typ
   **Integration** hinzufügen.
3. **AI Energy Forecast Engine** suchen und herunterladen.
4. Home Assistant neu starten.

### Manuell

1. Die neueste Version von der
   [Release-Seite](https://github.com/bmhorn/ai_energy_forecast_engine/releases)
   herunterladen.
2. Den Ordner `custom_components/ai_energy_forecast_engine` in das Verzeichnis
   `custom_components` deiner Home-Assistant-Konfiguration kopieren.
3. Home Assistant neu starten.

## Einrichtung

[![Integration hinzufügen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=ai_energy_forecast_engine)

Unter *Einstellungen → Geräte & Dienste → Integration hinzufügen* nach
**AI Energy Forecast Engine** suchen und diese Felder ausfüllen:

| Feld | Beschreibung |
| --- | --- |
| PV-Energiesensor | Zählender Energiesensor der PV-Erzeugung, z. B. vom Wechselrichter. |
| Verbrauchs-Energiesensor | Zählender Energiesensor des Hausverbrauchs. Misst dein Zähler nur am Netzanschluss, nimm stattdessen die [Netzbilanz](#verbrauch-aus-der-netzbilanz). |
| Open-Meteo verwenden | Lädt Wetterhistorie und -vorhersage von Open-Meteo. **Empfohlen**, siehe [Datenschutz](#datenschutz). |
| Wetter-Entität | Eine Wetter-Entität mit Stundenvorhersage. Zusammen mit Open-Meteo dient sie als Ersatz, falls Open-Meteo ausfällt. |

Nötig ist mindestens einer der beiden Energiesensoren oder die Netzbilanz.
Ohne Wetterdaten arbeitet die Integration mit reinen Durchschnittswerten.

### Verbrauch aus der Netzbilanz

Viele Zähler sitzen am Netzanschluss, etwa ein **Shelly Pro 3EM**, und messen
nur, was ins Haus fließt und was eingespeist wird. Daraus allein lässt sich der
Hausverbrauch nicht ablesen: Scheint die Sonne, sinkt der Netzbezug, obwohl
das Haus genauso viel verbraucht. Im Abschnitt **Verbrauch aus Netzbilanz**
berechnet die Integration den Verbrauch deshalb je Stunde selbst:

> Hausverbrauch = Netzbezug + PV-Erzeugung + Batterie-Entladung
> − Netzeinspeisung − Batterie-Ladung

| Feld | Beschreibung |
| --- | --- |
| Netzbezug | Zähler für den Strom aus dem Netz, beim Shelly Pro 3EM z. B. *Total active energy*. Pflicht für die Netzbilanz. |
| Netzeinspeisung | Zähler für den eingespeisten Strom, beim Shelly Pro 3EM z. B. *Total active returned energy*. |
| Batterie-Ladung / -Entladung | Optional, falls ein Speicher vorhanden ist. |

Die Netzbilanz ersetzt den Verbrauchssensor und braucht den PV-Sensor. Die
Integration rechnet mit den Stundenwerten der Langzeitstatistik. Dadurch
entstehen keine Sprünge, wie sie ein Template-Sensor durch zeitlich versetzte
Zählerstände hätte. Stunden, in denen ein Zähler keinen Wert hat, lässt sie
aus.

### Akku-Prognose

Im Abschnitt **Akku-Prognose** trägst du deinen Speicher ein. Die Prognose
braucht den PV-Sensor und einen Verbrauch (Sensor oder Netzbilanz).

| Feld | Beschreibung |
| --- | --- |
| Akkustand | Sensor mit dem aktuellen Ladestand in %. Pflicht. |
| Kapazität (Entität) | Entität mit der nutzbaren Gesamtkapazität in Wh oder kWh (ohne Einheit gilt kWh). |
| Kapazität (fest) | Nutzbare Kapazität in kWh, falls es keine Entität gibt oder sie keinen gültigen Wert hat. Eine der beiden Kapazitäten ist Pflicht. |
| Minimaler Ladestand | Optional: Entität mit der Entladegrenze bzw. Reserve in %. Ohne Angabe 0 %. |
| Maximaler Ladestand | Optional: Entität mit der Ladegrenze in %. Ohne Angabe 100 %. |
| Maximale Lade-/Entladeleistung | Optional: in W. Ohne Angabe unbegrenzt. |
| Wirkungsgrad | Optional: Wirkungsgrad für Laden und Entladen zusammen, Standard 90 %. |
| AC-Ausgangsleistung (fest / Entität) | Optional, für Hybridwechselrichter: höchste Leistung, die PV und Akku zusammen ins Hausnetz abgeben. PV-Leistung darüber lädt trotzdem den Akku. |
| Entladefreigabe | Optional: Entität (`binary_sensor`, `switch` oder `input_boolean`), die an ist, solange die Regelung das Entladen erlaubt. |
| Entladefreigabe über Ladestand | Optional: Ladestand in %, über dem die Regelung das Entladen freigibt (40 = Freigabe ab 41 %). Braucht die Entität oder die Sensoren für Batterie-Ladung und -Entladung. |

**Kapazität und Wirkungsgrad** sind Startwerte. Sind in der
[Netzbilanz](#verbrauch-aus-der-netzbilanz) Sensoren für Batterie-Ladung und
-Entladung eingetragen und hat der Akkustand eine Langzeitstatistik, lernt die
Integration beide Werte täglich aus den Messdaten. Weicht die gelernte
Kapazität um mehr als die Hälfte von der eingetragenen ab, gelten weiter die
Startwerte.

Aus denselben Daten lernt die Integration weitere Werte:

- **Verlust im Stillstand:** Selbstentladung und Eigenverbrauch der Elektronik,
  solange der Akku weder lädt noch entlädt.
- **Direktverbrauch:** welcher Teil des PV-Stroms wirklich sofort im Haus
  verbraucht wird. Das ist weniger, als Stundenwerte vermuten lassen, weil
  Wolken und Geräte innerhalb der Stunde wechseln. Der Rest lädt den Akku.
- **Entladefreigabe:** ab welchem Ladestand eine Regelung das Entladen erlaubt.

Die gelernten Werte stehen in der Diagnosedatei unter `learned_battery`.

**Entladefreigabe:** Manche Regelungen zur Nulleinspeisung entladen den Akku
in Zyklen: Er wird erst ab einem bestimmten Ladestand freigegeben und danach
bis zum minimalen Ladestand entladen. Ohne Freigabe nimmt die Simulation
an, dass der Akku jederzeit entladen wird.

Mit den Sensoren für Batterie-Ladung und -Entladung erkennt die Integration
das selbst: Hat der Akku nach dem Leerwerden mehrfach trotz Strombedarf nicht
entladen, lernt sie den Ladestand, ab dem er es wieder tut. Ob er gerade
freigegeben ist, leitet sie stündlich aus Ladestand und Entladung ab. Die
Felder *Entladefreigabe* brauchst du dann nicht; sind sie ausgefüllt, haben sie
Vorrang. Du kannst auch nur den Ladestand eintragen, und zwar denselben Wert wie
in der Regelung. Bei der
[Solakon ONE Nulleinspeisung](https://github.com/D4nte85/Solakon-One-Nulleinspeisung-integration)
ist die passende Entität der Sensor *Zyklus aktiv*.

Der Akkustand wird simuliert: Stunde für Stunde lädt der
PV-Überschuss ihn auf, der Fehlbetrag entlädt ihn, jeweils innerhalb von
minimalem und maximalem Ladestand. Startwert ist der aktuelle Akkustand, die
Simulation läuft alle 5 Minuten neu. Angenommen wird der übliche
Eigenverbrauchsbetrieb. Lädt dein Speicher zusätzlich aus dem Netz (etwa bei
dynamischem Stromtarif) oder sind Großverbraucher aus der
Verbrauchsprognose herausgerechnet, weicht die Prognose entsprechend ab.

### Erweiterte Einstellungen

Im Abschnitt **Erweitert** stehen diese optionalen Felder:

| Feld | Beschreibung |
| --- | --- |
| PV-Leistung (Startwert) | Maximale PV-Leistung in W. Zeigen die Messwerte, dass die Anlage mehr leistet, gilt stattdessen die gemessene Spitzenleistung mit etwas Reserve. |
| PV-Leistungsgrenze (Entität) | Eine Entität (`sensor`, `number` oder `input_number` in W oder kW) mit einer Grenze, die die PV-Erzeugung selbst drosselt, z. B. eine dynamische Einspeisebegrenzung. Liefert sie keinen gültigen Wert, gilt der Startwert. |
| Großverbraucher | Energiesensoren von Verbrauchern wie Wallbox oder Wärmepumpe. Sie werden vom Verbrauch abgezogen, die Prognose gilt dann für den übrigen Haushalt. |
| Arbeitstag-Sensor | Ein Sensor der [Workday-Integration](https://www.home-assistant.io/integrations/workday/). Feiertage gelten dann wie Wochenenden. |

Stunden, in denen die PV-Anlage an ihrer Grenze lief, lernt das Modell
nicht. Die Prognose wird auf die Grenze gekappt. Beim Lernen nimmt die
Integration für jede Stunde die Grenze, die damals galt, für die Prognose den
aktuellen Wert.

Liegt die gemessene PV-Leistung regelmäßig über der Grenze, begrenzt sie die
PV-Anlage offenbar nicht und wird ignoriert. Kommt sie aus einer Entität, zeigt
Home Assistant dazu einen Reparaturhinweis. Häufigste Ursache ist die
AC-Ausgangsleistung eines Hybridwechselrichters. Sie gehört in den Abschnitt
[Akku-Prognose](#akku-prognose).

Alle Einstellungen lassen sich später unter **Konfigurieren** ändern. Danach
trainiert die Integration sofort neu.

## Sensoren

Für PV und Verbrauch gibt es jeweils diese Sensoren:

| Sensor | Einheit | Bedeutung |
| --- | --- | --- |
| Prognose heute | kWh | Erwartete Energie für den ganzen heutigen Tag: Messwerte der abgeschlossenen Stunden plus Prognose für den Rest. |
| Prognose Rest heute | kWh | Erwartete Energie von jetzt bis Mitternacht. |
| Prognose morgen | kWh | Erwartete Energie für morgen. |
| Prognose aktuelle Stunde | kWh | Erwartete Energie in der laufenden Stunde. |
| Prognose nächste Stunde | kWh | Erwartete Energie in der nächsten Stunde. |
| Prognosefehler gestern | Wh | Mittlere Abweichung pro Stunde zwischen Prognose und Messung für gestern (Diagnose). |
| Prognosefehler gestern (Prozent) | % | Summe der stündlichen Abweichungen im Verhältnis zur gemessenen Energie (Diagnose). |
| Abweichung Tagessumme gestern | % | Um wie viel die Prognose für den ganzen Tag zu hoch (+) oder zu niedrig (−) war (Diagnose). |
| Vorteil gegenüber Baseline | % | Um wie viel der stündliche Fehler kleiner ist als bei einer Prognose aus reinen Durchschnittswerten, über die letzten bis zu 31 Tage. Negative Werte bedeuten, dass die Baseline besser war (Diagnose). |

Die Sensoren *Prognose heute* und *Prognose morgen* liefern die Stundenwerte
im Attribut `forecast`. *Prognose heute* enthält zusätzlich im Attribut
`actual` die gemessenen Werte der bereits abgeschlossenen Stunden von heute,
berechnet wie die Lerndaten (also mit Netzbilanz und ohne Großverbraucher).
Home Assistant erstellt die Stundenstatistik einige Minuten nach jeder vollen
Stunde, daher kann die letzte Stunde bis zur nächsten Aktualisierung fehlen.
Beide Attribute werden nicht in der Datenbank gespeichert:

```yaml
forecast:
  - start: "2026-12-17T10:00:00+01:00"
    energy_wh: 412.5
  - start: "2026-12-17T11:00:00+01:00"
    energy_wh: 598.0
actual:
  - start: "2026-12-17T10:00:00+01:00"
    energy_wh: 388.0
model: ridge
```

Das Attribut `model` zeigt, welches Modell gerade aktiv ist: `profile` für die
Baseline, `ridge` für die Regression, `radiation` für das Strahlungsmodell
(siehe [Funktionsweise](#funktionsweise)). *PV Prognose heute* zeigt im Attribut
`intraday_factor`, mit welchem Faktor der Rest des Tages anhand der heutigen
Messwerte korrigiert wurde.

*PV Prognose heute* und *PV Prognose morgen* zeigen zusätzlich, wie unsicher
die Prognose ist: `low_kwh` und `high_kwh` geben die Spanne für den ganzen Tag
an, `low_wh` und `high_wh` in `forecast` die für jede Stunde. Etwa 3 von 4
Tagen liegen darin, die übrigen darüber oder darunter. Die Spanne
stammt aus den Fehlern des aktiven Modells in den letzten vier Wochen. Sie
braucht Strahlungsdaten von Open-Meteo und etwa vier Wochen Messwerte, vorher
fehlen die Attribute. Die Stundenspannen ergeben zusammengezählt nicht die
Tagesspanne, weil sich die Fehler einzelner Stunden teilweise ausgleichen.
Für heute steht der bereits gemessene Teil fest, daher wird die Spanne im
Lauf des Tages kleiner.

*Prognosefehler gestern* liefert im Attribut `history` die Auswertung der
Vortagesprognosen der letzten 31 Tage, ältester Tag zuerst. Auch dieses
Attribut wird nicht in der Datenbank gespeichert. Tage ohne vollständige
Messwerte fehlen darin:

```yaml
history:
  - date: "2026-12-15"
    mae_wh: 112.4
    wape_percent: 14.2
    forecast_kwh: 9.8
    actual_kwh: 10.4
    deviation_percent: -5.8
```

### Akku-Sensoren

Mit eingerichteter Akku-Prognose kommen diese Sensoren hinzu:

| Sensor | Einheit | Bedeutung |
| --- | --- | --- |
| Akkustand Prognose nächste Stunde | % | Erwarteter Akkustand am Ende der nächsten Stunde. |
| Akkustand Prognose Mitternacht | % | Erwarteter Akkustand heute um 24 Uhr. |
| Akku voll um | Zeitpunkt | Wann der Akku voraussichtlich den maximalen Ladestand erreicht (heute oder morgen), sonst unbekannt. |
| Akku leer um | Zeitpunkt | Wann der Akku voraussichtlich den minimalen Ladestand erreicht, sonst unbekannt. |
| Netzbezug Prognose morgen | kWh | Erwarteter Strombezug aus dem Netz morgen, nach Abzug dessen, was der Akku liefert. |
| Einspeisung Prognose morgen | kWh | Erwartete Einspeisung morgen, nach dem Laden des Akkus. |

*Akkustand Prognose nächste Stunde* enthält im Attribut `forecast` die
Simulation pro Stunde (Akkustand am Ende der Stunde, Laden, Entladen,
Netzbezug, Einspeisung) und im Attribut `actual` den gemessenen Akkustand am
Ende der bereits vergangenen Stunden von heute:

```yaml
forecast:
  - start: "2026-12-18T12:00:00+01:00"
    soc: 64.5
    charge_wh: 310.0
    discharge_wh: 0.0
    grid_import_wh: 0.0
    grid_export_wh: 0.0
actual:
  - start: "2026-12-18T11:00:00+01:00"
    soc: 61.0
```

### Dashboard-Karte

Die Integration bringt eine eigene Karte mit. Sie ist nach dem Neustart
sofort verfügbar, eine zusätzliche Installation ist nicht nötig. Im Dashboard
unter *Karte hinzufügen* nach **AI Energy Forecast** suchen oder per YAML
einfügen:

```yaml
type: custom:ai-energy-forecast-card
target: both          # pv, consumption oder both
period: both          # today, tomorrow oder both
battery: true         # optional: Akkuprognose anzeigen
```

Die Karte zeigt:

- **Kennzahlen:** Prognose für heute, bisher gemessene Energie im Vergleich
  zur Prognose für dieselben Stunden, Rest des Tages und morgen. Bei PV und
  Verbrauch zusammen steht jede Größe in einer eigenen Zeile.
- **Stundenwerte:** die Prognose als Linie, die gemessenen Stunden von heute
  als halbtransparente Balken. PV ist orange, Verbrauch blau. So ist auf
  einen Blick zu sehen, wann die PV-Anlage den Verbrauch deckt. Die helle
  Fläche zeigt die wahrscheinliche Spanne der PV-Prognose; für den ganzen
  Tag steht sie unter den Kennzahlen für heute und morgen. Beim
  Darüberfahren erscheinen die genauen Werte.
- **Akku** (optional): erwarteter Akkustand nach der nächsten Stunde und
  um Mitternacht, wann der Akku voll bzw. leer ist und, wenn morgen
  angezeigt wird, Netzbezug und Einspeisung für morgen. Darunter der
  Akkustand in % über dieselben Stunden wie das Energiediagramm: die
  Simulation als Linie, die gemessenen Werte von heute als Balken. Der
  Akkustand hat ein eigenes Diagramm, weil er in % gemessen wird und nicht
  in kWh.
- **Genauigkeit:** den Fehler der Vortagesprognose für jeden Tag (siehe
  *Prognosefehler gestern (Prozent)*) und den Mittelwert über den Zeitraum.
- **Modell und Training:** das aktive Modell und den Zeitpunkt des letzten
  Trainings.

| Option | Standard | Beschreibung |
| --- | --- | --- |
| `target` | `pv` | `pv`, `consumption` oder `both` für PV und Verbrauch zusammen. |
| `period` | `both` | `today`, `tomorrow` oder `both` für heute und morgen. Bestimmt die Kennzahlen und den Zeitraum des Stundendiagramms. |
| `battery` | `false` | `true` zeigt die [Akku-Prognose](#akku-prognose), wenn sie eingerichtet ist. Neu hinzugefügte Karten schalten sie automatisch ein, sobald es Akku-Sensoren gibt. |
| `device_id` | | Nur bei mehreren Einträgen der Integration: das Gerät des gewünschten Eintrags. |
| `title` | *PV-Prognose*, *Verbrauchsprognose* bzw. *Energieprognose* | Eigener Titel. |
| `days` | `30` | Tage im Genauigkeitsdiagramm (7 bis 31). |

Die Karte findet ihre Sensoren selbst, auch wenn du die Entitäten umbenannt
hast. Nach einem Update der Integration lädt der Browser die neue Version
automatisch. Zeigt er trotzdem die alte Karte, hilft ein Neuladen der Seite
ohne Cache.

### Energie-Dashboard

Unter *Einstellungen → Dashboards → Energie* bei der Solarproduktion
**Prognose** wählen und diesen Eintrag der Integration aktivieren.

### Beispiel: sonnigste Stunde von morgen

Dieses Template findet die Stunde mit dem höchsten erwarteten PV-Ertrag
morgen, etwa um dann ein Gerät laufen zu lassen. Die Entitäts-ID musst du
an deine Installation anpassen:

```jinja
{% set f = state_attr('sensor.ai_energy_forecast_pv_prognose_morgen', 'forecast') or [] %}
{% set best = f | sort(attribute='energy_wh', reverse=true) | first %}
{{ (best.start | as_datetime | as_local).strftime('%H:%M') if best else 'unbekannt' }}
```

## Aktionen

| Aktion | Beschreibung |
| --- | --- |
| `ai_energy_forecast_engine.retrain` | Trainiert die Modelle aller Einträge sofort neu, statt auf das tägliche Training zu warten. |

## Funktionsweise

1. **Daten:** Die Integration liest die stündliche Energie der letzten
   60 Tage aus den Langzeitstatistiken von Home Assistant. Dazu kommen
   Bewölkung, Temperatur und (nur mit Open-Meteo) Sonnenstrahlung. Diese
   Daten stammen von Open-Meteo, aus einem eigenen
   Wetterprotokoll der Integration oder aus dem Verlauf der Wetter-Entität.
2. **Modelle:**
   - *Baseline:* der Mittelwert gleicher Stunden aus den letzten Tagen, beim
     Verbrauch getrennt nach Arbeitstag und freiem Tag.
   - *Regression:* Für PV werden Sonnenstand, Bewölkung und Temperatur
     ausgewertet. Für den Verbrauch zählen Uhrzeit, Tagtyp sowie Heiz- und
     Kühlbedarf anhand der Temperatur.
   - *Strahlungsmodell* (nur PV, nur mit Open-Meteo): lernt aus direkter und
     diffuser Sonnenstrahlung, wobei jüngere Tage stärker zählen. In Europa
     kommt die Strahlung aus dem Wettermodell ICON-EU.
3. **Modellwahl:** Ab 14 Tagen Historie treten beide Modelle gegeneinander an.
   Gewertet wird, welches die jeweils letzten 7 Tage besser getroffen hätte.
   Nur wenn die Regression gewinnt, wird sie verwendet. Vorher gilt die
   Baseline. Das Strahlungsmodell wird verwendet, wenn es die letzten bis zu
   vier Wochen besser getroffen hätte. Sobald die echten Vortagesprognosen von
   mindestens 14 Tagen ausgewertet sind, entscheidet stattdessen, welches
   Modell dort im Schnitt besser war. Beide Vergleiche enthält die
   Diagnosedatei.
4. **Aktualisierung:** Die Prognose wird stündlich erneuert, das Training
   läuft einmal täglich im Hintergrund. Bei PV passt die Integration den Rest
   des Tages an die bisherigen Messwerte an: War der Vormittag trüber als
   vorhergesagt, sinkt auch die Prognose für den Nachmittag.
5. **Erfolgskontrolle:** Die am Vortag erstellte Prognose wird am nächsten Tag
   mit den Messwerten verglichen. Die Integration hebt die Vortagesprognosen
   31 Tage lang auf. Deshalb ist der Verlauf auch nach einem Update sofort
   gefüllt.

Details zum Training (Modelltyp, Trainings- und Validierungsfehler) liefert
*Diagnose herunterladen* auf der Seite der Integration. Standort und Rohdaten
sind darin nicht enthalten.

## Fehlerbehebung

**Die Sensoren sind „nicht verfügbar“.**
Es gibt noch keine Statistikdaten. Nach der ersten vollen Stunde mit Daten
erscheint eine Prognose. Fehlt die Statistik dauerhaft, zeigt Home Assistant
unter *Einstellungen → System → Reparaturen* einen Hinweis. Prüfe dann, ob der
Sensor `state_class: total_increasing` oder `total` hat und vom Recorder
aufgezeichnet wird.

**Die Prognose ist ungenau.**
In den ersten zwei Wochen gilt nur die Baseline. Mit Open-Meteo lernt das
Modell schneller, weil die Wetterhistorie sofort vollständig ist. Mit
Großverbrauchern und Arbeitstag-Sensor wird es meist
genauer.

**Open-Meteo ist nicht erreichbar.**
Ist eine Wetter-Entität eingetragen, springt sie automatisch ein. Im Log
steht dazu eine Warnung.

Fehler und Vorschläge bitte als
[Issue](https://github.com/bmhorn/ai_energy_forecast_engine/issues) melden.
Eine Diagnosedatei im Anhang hilft bei der Analyse.

## Datenschutz

Ohne Open-Meteo arbeitet die Integration vollständig lokal.

Mit Open-Meteo fragt sie stündlich und beim täglichen Training
`api.open-meteo.com` ab. Dabei wird nur der Standort aus den
Home-Assistant-Einstellungen übertragen, auf etwa 1 km gerundet. Energiedaten
werden nicht übertragen. Open-Meteo ist für nicht-kommerzielle Nutzung
kostenlos und braucht kein Konto, siehe die
[Nutzungsbedingungen](https://open-meteo.com/en/terms). Die Wetterdaten
stehen unter CC BY 4.0 (Quelle: [Open-Meteo.com](https://open-meteo.com/)).

## Mitwirken

Hinweise zur Entwicklungsumgebung, zu den Tests und zu Releases stehen in
[CONTRIBUTING.md](CONTRIBUTING.md).

## Lizenz

[MIT](LICENSE)
