# AI Energy Forecast Engine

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
- **Wahrscheinliche Spanne:** Zur PV-Prognose siehst du, wie weit der Ertrag
  je nach Wetter darüber oder darunter liegen kann, zur Akku-Prognose, wie
  weit der Akkustand abweichen kann.
- **Akku-Prognose:** zeigt, wie sich der Akkustand heute und morgen
  entwickelt, wann der Akku voll oder leer ist und wie viel Strom du morgen
  aus dem Netz brauchst. Kapazität und Verluste lernt sie aus den Messwerten.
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

### Ab Home Assistant 2026.11: Marketplace (empfohlen)

1. *Einstellungen → Marketplace* öffnen und oben rechts das Hinzufügen per
   Link wählen (englisch *Add from link*).
2. `https://github.com/bmhorn/ai_energy_forecast_engine` eintragen und
   hinzufügen. Beim ersten Mal fragt Home Assistant nach einer Verbindung mit
   deinem GitHub-Konto. Sie ist für alle Projekte nötig, die nicht im Katalog
   stehen.
3. **AI Energy Forecast Engine** in der Liste auswählen und installieren.
4. Home Assistant neu starten.

Hattest du die Integration schon über HACS installiert, übernimmt Home
Assistant sie beim Update auf 2026.11 automatisch.

### Home Assistant 2026.10: HACS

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
| Maximale Lade-/Entladeleistung | Optional: höchste Leistung in W, mit der der Speicher lädt und entlädt. Ohne Angabe unbegrenzt. |
| Wirkungsgrad | Optional: Wirkungsgrad für Laden und Entladen zusammen, Standard 90 %. |
| AC-Ausgangsleistung (fest / Entität) | Optional, für Hybridwechselrichter: höchste Leistung, die PV und Akku zusammen ins Hausnetz abgeben. PV-Leistung darüber lädt trotzdem den Akku. |
| Entladefreigabe | Optional, meist nicht nötig: Entität, die an ist, solange die Regelung das Entladen erlaubt. Siehe [Entladefreigabe](#entladefreigabe). |
| Entladefreigabe über Ladestand | Optional, meist nicht nötig: Ladestand in %, über dem die Regelung das Entladen freigibt. Siehe [Entladefreigabe](#entladefreigabe). |

Die Prognose geht vom aktuellen Akkustand aus und wird alle 5 Minuten neu
berechnet: PV-Überschuss lädt den Akku, fehlender Strom entlädt ihn. Lädt dein
Speicher zusätzlich aus dem Netz (etwa bei dynamischem Stromtarif) oder hast du
Großverbraucher aus der Verbrauchsprognose herausgerechnet, weicht die
Prognose entsprechend ab.

#### Spanne und Wahrscheinlichkeit

Schon kleine Abweichungen bei Wetter oder Verbrauch entscheiden manchmal, ob
der Akku noch voll wird oder nachts leer ist. Deshalb spielt die Integration
durch, wie sich der Akku entwickelt, wenn die Prognosen so weit danebenliegen
wie an den vergangenen Tagen. Daraus ergeben sich:

- **Akkustand:** der mittlere Verlauf und die wahrscheinliche Spanne. Etwa 8 von
  10 Fällen sollen darin liegen.
- **Voll um und leer um:** die Uhrzeit und wie wahrscheinlich es heute oder
  morgen dazu kommt. Unter 50 % bleibt die Uhrzeit unbekannt.

Dafür braucht die Integration etwa vier Wochen Messwerte und Open-Meteo. Bis
dahin zeigt sie den Verlauf ohne Spanne und Wahrscheinlichkeit.

#### Was die Integration selbst lernt

Trage in der [Netzbilanz](#verbrauch-aus-der-netzbilanz) auch die Sensoren für
Batterie-Ladung und -Entladung ein. Nach einigen Lade- und Entladevorgängen
passt sich die Akku-Prognose dann deinem Speicher an. Der Akkustand-Sensor
braucht dafür eine Langzeitstatistik. Gelernt werden:

- **Kapazität und Wirkungsgrad.** Deine Angaben sind nur Startwerte. Weicht die
  gelernte Kapazität um mehr als die Hälfte davon ab, gelten weiter die
  Startwerte. Prüfe dann, ob die Sensoren stimmen.
- **Verlust im Stillstand:** was der Akku verliert, während er weder lädt noch
  entlädt.
- **Direktverbrauch:** wie viel PV-Strom wirklich sofort im Haus verbraucht
  wird und wie viel den Umweg über den Akku nimmt.
- **Entladefreigabe:** ab welchem Ladestand deine Regelung das Entladen
  erlaubt.

#### Entladefreigabe

Manche Regelungen zur Nulleinspeisung geben den Akku erst ab einem bestimmten
Ladestand frei und entladen ihn dann bis zum minimalen Ladestand. Mit den
Sensoren für Batterie-Ladung und -Entladung erkennt die Integration das nach
mindestens fünf solchen Zyklen von selbst. Du musst dann nichts eintragen.

Soll die Grenze sofort und fest gelten, trage bei *Entladefreigabe über
Ladestand* denselben Wert ein wie in deiner Regelung. 40 bedeutet: Der Akku
wird freigegeben, sobald er 41 % erreicht.

Ohne Sensoren für Batterie-Ladung und -Entladung braucht die Integration beide
Felder: den Ladestand und eine Entität (`binary_sensor`, `switch` oder
`input_boolean`), die an ist, solange der Akku entladen werden darf.

### Erweiterte Einstellungen

Im Abschnitt **Erweitert** stehen diese optionalen Felder:

| Feld | Beschreibung |
| --- | --- |
| PV-Leistung (Startwert) | Maximale PV-Leistung in W. Zeigen die Messwerte, dass die Anlage mehr leistet, gilt stattdessen die gemessene Spitzenleistung mit etwas Reserve. |
| PV-Leistungsgrenze (Entität) | Eine Entität (`sensor`, `number` oder `input_number` in W oder kW) mit einer Grenze, die die PV-Erzeugung selbst drosselt, z. B. eine dynamische Einspeisebegrenzung. Liefert sie keinen gültigen Wert, gilt der Startwert. |
| Großverbraucher | Energiesensoren von Verbrauchern wie Wallbox oder Wärmepumpe. Sie werden vom Verbrauch abgezogen, die Prognose gilt dann für den übrigen Haushalt. |
| Arbeitstag-Sensor | Ein Sensor der [Workday-Integration](https://www.home-assistant.io/integrations/workday/). Feiertage gelten dann wie Wochenenden. |

Die Prognose geht nie über die PV-Leistungsgrenze hinaus. Stunden, in denen
die Anlage gedrosselt war, verfälschen das Lernen nicht, weil die Integration
sie auslässt.

Liegt die gemessene PV-Leistung regelmäßig über der Grenze, begrenzt sie die
PV-Anlage offenbar nicht und wird ignoriert. Kommt sie aus einer Entität, zeigt
Home Assistant dazu einen Reparaturhinweis. Häufigste Ursache ist die
AC-Ausgangsleistung eines Hybridwechselrichters. Sie gehört in den Abschnitt
[Akku-Prognose](#akku-prognose).

Alle Einstellungen lassen sich später unter **Konfigurieren** ändern. Die
Prognose wird danach sofort neu berechnet.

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
| Vorteil gegenüber Baseline | % | Um wie viel besser die Prognose war als ein einfacher Durchschnitt der letzten Tage (die Baseline), gemessen über bis zu 31 Tage. Bei negativen Werten war der Durchschnitt besser (Diagnose). |

An Tagen mit wenig Sonne sind hohe Prozentwerte beim Prognosefehler normal:
Werden 2 kWh erwartet und nur 0,5 kWh erzeugt, sind das schon 300 %.
Aussagekräftiger ist dann der Fehler in Wh.

### Akku-Sensoren

Mit eingerichteter Akku-Prognose kommen diese Sensoren hinzu:

| Sensor | Einheit | Bedeutung |
| --- | --- | --- |
| Akkustand Prognose nächste Stunde | % | Erwarteter Akkustand am Ende der nächsten Stunde. |
| Akkustand Prognose Mitternacht | % | Erwarteter Akkustand heute um 24 Uhr. |
| Akku voll um | Zeitpunkt | Wann der Akku voraussichtlich den maximalen Ladestand erreicht (heute oder morgen), sonst unbekannt. Siehe [Spanne und Wahrscheinlichkeit](#spanne-und-wahrscheinlichkeit). |
| Akku leer um | Zeitpunkt | Wann der Akku voraussichtlich den minimalen Ladestand erreicht (heute oder morgen), sonst unbekannt. |
| Netzbezug Prognose morgen | kWh | Erwarteter Strombezug aus dem Netz morgen, nach Abzug dessen, was der Akku liefert. |
| Einspeisung Prognose morgen | kWh | Erwartete Einspeisung morgen, nach dem Laden des Akkus. |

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
battery_load: true    # optional: Verbrauchsprognose im Akku-Diagramm
```

Die Karte zeigt:

- **Kennzahlen:** Prognose für heute, bisher gemessene Energie im Vergleich
  zur Prognose für dieselben Stunden, Rest des Tages und morgen. Bei PV und
  Verbrauch zusammen steht jede Größe in einer eigenen Zeile.
- **Stundenwerte:** die Prognose als Linie, die gemessenen Stunden von heute
  als halbtransparente Balken. PV ist orange, Verbrauch blau. So ist auf
  einen Blick zu sehen, wann die PV-Anlage den Verbrauch deckt. Beim
  Darüberfahren erscheinen die genauen Werte.
- **Spanne der PV-Prognose:** als helle Fläche im Diagramm und für den ganzen
  Tag unter den Kennzahlen. Etwa 3 von 4 Tagen liegen darin. Sie erscheint,
  sobald etwa vier Wochen Messwerte vorliegen, und braucht Open-Meteo.
- **Akku** (optional): erwarteter Akkustand nach der nächsten Stunde und
  um Mitternacht, wann der Akku voll bzw. leer ist und, wenn morgen
  angezeigt wird, Netzbezug und Einspeisung für morgen. Ein eigenes Diagramm
  zeigt den Akkustand in %: die Prognose als Linie, die wahrscheinliche Spanne
  als helle Fläche und die gemessenen Werte von heute als Balken. Auf Wunsch
  steht darin auch die Verbrauchsprognose, mit eigener Achse rechts.
- **Genauigkeit:** den Fehler der Vortagesprognose für jeden Tag (siehe
  *Prognosefehler gestern (Prozent)*) und den Mittelwert über den Zeitraum.
- **Modell und Training:** das aktive Modell und den Zeitpunkt des letzten
  Trainings.

| Option | Standard | Beschreibung |
| --- | --- | --- |
| `target` | `pv` | `pv`, `consumption` oder `both` für PV und Verbrauch zusammen. |
| `period` | `both` | `today`, `tomorrow` oder `both` für heute und morgen. Bestimmt die Kennzahlen und den Zeitraum des Stundendiagramms. |
| `battery` | `false` | `true` zeigt die [Akku-Prognose](#akku-prognose), wenn sie eingerichtet ist. Neu hinzugefügte Karten schalten sie automatisch ein, sobald es Akku-Sensoren gibt. |
| `battery_load` | `false` | `true` zeigt im Akku-Diagramm zusätzlich die Verbrauchsprognose je Stunde. Funktioniert auch mit `target: pv`. |
| `device_id` | | Nur bei mehreren Einträgen der Integration: das Gerät des gewünschten Eintrags. |
| `title` | *PV-Prognose*, *Verbrauchsprognose* bzw. *Energieprognose* | Eigener Titel. |
| `days` | `30` | Tage im Genauigkeitsdiagramm (7 bis 31). |

Die Karte füllt die ganze Breite ihres Abschnitts. Schmaler machst du sie im
Karteneditor unter *Layout*. Ihre Sensoren findet sie selbst, auch wenn du die
Entitäten umbenannt hast. Nach einem Update der Integration lädt der Browser
die neue Version automatisch. Zeigt er trotzdem die alte Karte, hilft ein
Neuladen der Seite ohne Cache.

### Energie-Dashboard

Unter *Einstellungen → Dashboards → Energie* bei der Solarproduktion
**Prognose** wählen und diesen Eintrag der Integration aktivieren.

### Stundenwerte für eigene Karten und Automationen

Diesen Abschnitt brauchst du nur, wenn du die Prognose in Vorlagen
weiterverwenden willst. Die Stundenwerte stehen in Attributen der Sensoren:

| Sensor | Attribut | Inhalt |
| --- | --- | --- |
| Prognose heute / morgen | `forecast` | Prognose je Stunde in Wh, bei PV mit Spanne (`low_wh`, `high_wh`). |
| Prognose heute | `actual` | Gemessene Energie der abgeschlossenen Stunden von heute. |
| PV Prognose heute / morgen | `low_kwh`, `high_kwh` | Wahrscheinliche Spanne für den ganzen Tag. |
| PV Prognose heute | `intraday_factor` | Faktor, mit dem der Rest des Tages an die heutigen Messwerte angepasst wurde. |
| Prognose heute / morgen | `model` | Aktives Modell, siehe [Funktionsweise](#funktionsweise): `profile` (Durchschnitt), `ridge` (Regression) oder `radiation` (Strahlungsmodell). |
| Prognosefehler gestern | `history` | Auswertung der letzten bis zu 31 Tage. |
| Akkustand Prognose nächste Stunde | `forecast` | Akkustand am Ende jeder Stunde, dazu Laden, Entladen, Netzbezug und Einspeisung, mit Spanne (`low_soc`, `high_soc`). |
| Akkustand Prognose nächste Stunde | `actual` | Gemessener Akkustand am Ende der vergangenen Stunden von heute. |
| Akkustand Prognose nächste Stunde / Mitternacht | `low_soc`, `high_soc` | Wahrscheinliche Spanne des Akkustands in %. |
| Akku voll um / leer um | `probability` | Wahrscheinlichkeit in %, dass es heute oder morgen dazu kommt. |

So sieht *PV Prognose heute* aus:

```yaml
forecast:
  - start: "2026-12-17T10:00:00+01:00"
    energy_wh: 412.5
    low_wh: 146.7
    high_wh: 813.5
actual:
  - start: "2026-12-17T10:00:00+01:00"
    energy_wh: 388.0
low_kwh: 1.3
high_kwh: 5.3
model: radiation
```

Die Stundenspannen ergeben zusammengezählt nicht die Tagesspanne, weil sich
die Fehler einzelner Stunden teilweise ausgleichen. Die letzte gemessene Stunde
erscheint manchmal erst mit der nächsten stündlichen Aktualisierung. Die
Stundenwerte und `history` speichert Home Assistant nicht in der Datenbank.

**Beispiel: sonnigste Stunde von morgen.**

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

1. **Lernen:** Einmal täglich wertet die Integration die Messwerte der letzten
   60 Tage zusammen mit dem Wetter dieser Zeit aus. So lernt sie, wie viel
   deine Anlage bei welchem Sonnenstand und Wetter liefert und wann im Haus
   wie viel Strom gebraucht wird.
2. **Vorhersagen:** Jede Stunde berechnet sie die Prognose mit der neuesten
   Wettervorhersage. Die Sonnenstrahlung kommt in Europa aus dem Modell ICON-EU
   des Deutschen Wetterdienstes, abgerufen über Open-Meteo.
3. **Anpassen:** War der Vormittag trüber als vorhergesagt, sinkt auch die
   PV-Prognose für den Nachmittag, und umgekehrt.
4. **Prüfen:** Die Prognose vom Vortag wird mit den Messwerten verglichen. Das
   Ergebnis zeigen die Diagnosesensoren und die Karte.

Die Genauigkeit wächst mit der Messhistorie. Dabei verwendet die Integration
jeweils das Modell, das zuletzt besser getroffen hat:

| Messhistorie | Was die Prognose nutzt |
| --- | --- |
| ab 1 Stunde | *Baseline:* Durchschnitt gleicher Stunden, beim Verbrauch getrennt nach Arbeitstag und freiem Tag. |
| ab 2 Wochen | *Regression*, wenn sie besser ist: PV nach Sonnenstand, Bewölkung und Temperatur, Verbrauch nach Uhrzeit, Tagtyp und Temperatur. |
| ab 4 Wochen | *Strahlungsmodell* (nur PV, nur mit Open-Meteo), wenn es besser ist: rechnet mit der vorhergesagten Sonnenstrahlung. Außerdem erscheinen die Spannen von PV- und Akku-Prognose. |

Schon vorhandene Messwerte in Home Assistant zählen mit. Läuft dein
Energiesensor seit Monaten, startet die Integration gleich mit der letzten
Stufe.

## Fehlerbehebung

**Die Sensoren sind „nicht verfügbar“.**
Es gibt noch keine Statistikdaten. Nach der ersten vollen Stunde mit Daten
erscheint eine Prognose. Fehlt die Statistik dauerhaft, zeigt Home Assistant
unter *Einstellungen → System → Reparaturen* einen Hinweis. Prüfe dann, ob der
Sensor `state_class: total_increasing` oder `total` hat und vom Recorder
aufgezeichnet wird.

**Die PV-Prognose liegt an einzelnen Tagen weit daneben.**
Meist war dann die Wettervorhersage falsch, vor allem bei Nebel und
Hochnebel im Winter. Die Spanne zeigt, mit welchen Abweichungen du rechnen
solltest.

**Die Prognose ist dauerhaft ungenau.**
In den ersten zwei Wochen mit Messwerten rechnet die Integration nur mit
Durchschnittswerten. Danach helfen Open-Meteo für die PV-Prognose und für den
Verbrauch der Arbeitstag-Sensor und das Herausrechnen von Großverbrauchern.

**Die Akku-Prognose passt nicht.**
Prüfe, ob in der Netzbilanz die Sensoren für Batterie-Ladung und -Entladung
eingetragen sind. Was die Integration gelernt hat, steht in der Diagnosedatei
unter `learned_battery`.

**Open-Meteo ist nicht erreichbar.**
Ist eine Wetter-Entität eingetragen, springt sie automatisch ein. Im Log
steht dazu eine Warnung.

Fehler und Vorschläge bitte als
[Issue](https://github.com/bmhorn/ai_energy_forecast_engine/issues) melden.
Hänge am besten die Diagnosedatei an (*Diagnose herunterladen* auf der Seite der
Integration). Standort und Rohdaten sind darin nicht enthalten.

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
