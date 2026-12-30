# RoomFlow Guard

Raumbasierte Alarmanlage für Home Assistant, gemacht für Einfamilienhäuser und Wohnungen: Räume und Gruppen statt
langer Sensorlisten, frei benennbare Hausmodi, ein Code pro Person, mehrstufige Alarmketten und Zugänge für Lieferungen.

> **Wichtig:** RoomFlow Guard ist keine zertifizierte Alarm- oder Brandmeldeanlage. Rauchmelder müssen auch ohne Home
> Assistant selbst laut warnen. Die Integration startet im **Probelauf** und führt darin nichts aus, auch nicht bei Rauch.

## Installation über HACS

1. HACS → Menü oben rechts → **Benutzerdefinierte Repositories**.
2. `https://github.com/Nero8Eye/roomflow-guard` eintragen, Kategorie **Integration**.
3. **RoomFlow Guard** installieren und Home Assistant neu starten.
4. Einstellungen → Geräte & Dienste → Integration hinzufügen → **RoomFlow Guard**.
5. Im Seitenmenü **RoomFlow Guard** öffnen (nur für Administratoren sichtbar).

Manuell: Ordner `custom_components/roomflow_guard` nach `/config/custom_components/` kopieren und ab Schritt 4 weiterfahren.

## Einrichten

Räume, Sensoren, Lichter, Kameras und Sirenen werden aus Home Assistant vorgeschlagen, dazu eine Gruppe pro Stockwerk.

1. **Räume:** Rollen der Sensoren prüfen. Festlegen, wo Sirenen erlaubt sind und was als Aussenbereich gilt.
2. **Gruppen & Regeln:** Pro Gruppe und Modus wählen, was bei Türen/Fenstern und bei Bewegung geschieht. Nicht gesetzte
   Werte erbt die Gruppe vom Modus und der Raum von der Gruppe. Bei mehreren Gruppen gilt die strengere Regel.
3. **Personen & Codes:** Personen anlegen, Handy oder anderen Dienst wählen, Rechte vergeben, speichern, Code setzen.
4. **Alarmketten:** Schritte, Zeiten und Empfänger anpassen und jeden Schritt mit «Testen» prüfen.
5. **Einstellungen:** Sprachausgabe wählen, dazu Adresse und Rückrufnummer für Nachbarn.
6. **Simulation:** Nachsehen, was ein Sensor in einem Modus auslösen würde.
7. Einige Tage im Probelauf den Verlauf beobachten, dann in der Übersicht **Probelauf beenden**.

## Reaktionen

| Reaktion | Bedeutung |
| --- | --- |
| Aus | Nichts passiert |
| Licht | Licht im Raum einschalten |
| Hinweis | Kette «Hinweis», zum Beispiel eine Nachricht mit Bild |
| Alarm verzögert | Voralarm mit Zeit für den Code, danach Alarm |
| Alarm sofort | Alarm ohne Voralarm |

Rauch, Gas, CO, Wasser und Notruftasten sind immer aktiv. Rauch- und Wasseralarm lassen sich ohne Code stumm schalten.

## Alarmketten

Mögliche Schritte: Nachricht, Licht ein, Licht blinken, Sirene ein/aus, Ansage, Automation/Skript/Szene starten, Ereignis
auslösen und Tür öffnen. Jeder Schritt kann an Modi gebunden sein, nur laufen, solange sich niemand kümmert, oder auf einen
zweiten Sensor warten.

**Empfänger** sind Personengruppen (z.B. Nachbarn), einzelne Personen oder jeder Benachrichtigungsdienst von Home Assistant,
also Companion-App, Signal, SMS oder WhatsApp. Für alles andere gibt es den Schritt «Automation oder Skript starten» und das
Ereignis unten.

## Eigene Automationen

Die Entität **Ereignis** (`event.roomflow_guard_event`) meldet alles, was passiert. Beispiel für einen eigenen Schritt mit
dem Namen `nachbar`:

```yaml
triggers:
  - trigger: event
    event_type: roomflow_guard_event
    event_data:
      type: step
      name: nachbar
actions:
  - action: notify.signal
    data:
      message: "Alarm: {{ trigger.event.data.kind }}"
```

| Aktion | Zweck |
| --- | --- |
| `roomflow_guard.set_mode` | Haus, Gruppe oder Raum in einen Modus schalten |
| `roomflow_guard.disarm` | Entschärfen |
| `roomflow_guard.enter_code` | Code eines Codefelds verarbeiten: Tür öffnen, entschärfen oder Alarm übernehmen |
| `roomflow_guard.acknowledge` | Eskalation stoppen |
| `roomflow_guard.panic` | Notruf auslösen |
| `roomflow_guard.skip_delay` | Sofort scharf |
| `roomflow_guard.open_door` | Zugang öffnen |

`scope` ist `house`, `group:<ID>` oder `room:<Bereichs-ID>`. Automationen dürfen schärfen, aber nur dann ohne Code
entschärfen, wenn das in den Einstellungen erlaubt ist. So muss kein Code im Klartext in einer Automation stehen.

`binary_sensor.roomflow_guard_alarm_active` eignet sich, um andere Licht-Automationen während eines Alarms anzuhalten.
Der Status der Alarm-Entitäten ändert sich auch im Probelauf; das Attribut `trial` zeigt es an.

## Dashboard-Karte

```yaml
type: custom:roomflow-guard-card
scope: house        # oder group:<ID>, room:<Bereichs-ID>
keypad: auto        # auto = nur wenn ein Code nötig ist, always = immer
show_groups: true
show_doors: true
show_panic: false
```

## Codes und Sicherheit

- Codes haben 4 bis 10 Ziffern und werden nur als bcrypt-Hash gespeichert. Kurze Codes lassen sich trotzdem durchprobieren,
  wenn jemand die Dateien von Home Assistant besitzt. Schütze deshalb auch die Backups.
- Nach mehreren Fehlversuchen wird die Eingabe kurz gesperrt.
- Der **Notlagecode** entschärft scheinbar normal und alarmiert still die anderen. Er erscheint nicht im Verlauf.
- Einstellungen und Codes lassen sich nur im entschärften Zustand ändern.
- Wer Administratorzugriff auf Home Assistant hat, kann die Alarmanlage umgehen. Verwende für Wandtablets einen Benutzer
  ohne Administratorrechte.
- Alarmbilder liegen unter `media/roomflow_guard` und werden nach 24 Stunden gelöscht (einstellbar). In der Schweiz dürfen
  private Kameras nur das eigene Grundstück erfassen, siehe
  [EDÖB](https://www.edoeb.admin.ch/en/video-surveillance-by-private-individuals).

## Stand

Das ganze Konzept steht in [docs/KONZEPT.md](docs/KONZEPT.md), inklusive der Funktionen, die noch fehlen.

## Entwicklung

```bash
pip install pytest bcrypt && pytest -q tests
pip install pytest-homeassistant-custom-component
python -m pytest -q -c tests_ha/pytest.ini --rootdir . tests_ha
```

Die beiden Testreihen brauchen getrennte Umgebungen.
