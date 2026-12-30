# Konzept RoomFlow Guard

RoomFlow Guard geht vom Raum aus, nicht vom einzelnen Sensor. Räume gehören zu Gruppen, ein Hausmodus bestimmt die Reaktion.

## Grundsätze

1. **Alles ist einstellbar.** Personen, Empfänger, Kanäle, Zugänge und Sirenen sind nirgends fest vorgegeben, damit die
   Integration in jedem Haushalt passt.
2. **Vererbung:** Modus → Gruppe → Raum. Nur Abweichungen werden gespeichert.
3. **Stufen:** Licht, Hinweis, Voralarm, Alarm. Das senkt Fehlalarme.
4. **Getrennte Gefahren:** Rauch, Gas, CO und Wasser sind immer aktiv.
5. **Bestätigung:** Sirenen können auf einen zweiten Sensor oder eine Personenerkennung warten.
6. **Keine Codes im Klartext:** weder in der Konfiguration noch in Automationen oder im Verlauf.
7. **Probelauf zuerst:** Eine neue Installation protokolliert nur.

## Entscheide

| Frage | Entscheid |
| --- | --- |
| Wer darf entschärfen? | Pro Person einstellbar, auch nur für einzelne Gruppen |
| Nachbarn | Eigener Code, der auf Wunsch nur bei Alarm die Tür öffnet und nur die erlaubten Gruppen entschärft |
| Kanäle | Jeder Benachrichtigungsdienst von Home Assistant, dazu eigene Automationen über Schritt oder Ereignis |
| Lieferungen | Paketbox oder Haustür mit Einmalcode, Zeitfenster und Ansage |
| Sirenen | Pro Raum erlaubt oder gesperrt, zusätzlich pro Schritt auf Modi beschränkbar |

## Ablauf

```mermaid
flowchart TD
    S[Sensor meldet] --> R{Regel des Raums}
    R -->|Licht oder Hinweis| H[Licht, Nachricht]
    R -->|verzögert| V[Voralarm mit Countdown]
    R -->|sofort| A[Alarm]
    V -->|Zeit abgelaufen| A
    V -->|Code| E[Entschärft]
    A -->|niemand reagiert| K[Eskalation: weitere Kontakte, Nachbarn]
    A -->|Code| E
    K -->|Code| E
    E --> W[Entwarnung an alle Benachrichtigten]
```

«Ich kümmere mich» stoppt die Eskalation, entschärft aber nicht. Am Dashboard braucht es dafür bei Einbruch einen Code,
damit ein Eindringling die Kette nicht selbst anhalten kann.

## Zugang

Beim Öffnen ruhen nur die gewählten Gruppen, und zwar für das ganze Zeitfenster, weil die Person noch im Raum sein kann.
Danach wird verriegelt. Steht die Tür laut Kontakt noch offen, gibt es zuerst einen Hinweis, und verriegelt wird nach dem
Schliessen. Garagentore schliesst die Integration nicht selbst, weil niemand prüft, ob etwas im Weg steht.

## Stand der Umsetzung

| Bereich | Version 0.1.0 | Noch offen |
| --- | --- | --- |
| Räume, Gruppen, Modi, Sensoroptionen | Ja | Empfindlichkeit pro Modus |
| Voralarm, Alarm, Eskalation, Entwarnung | Ja | |
| Nachricht mit Bild und Knöpfen | Ja | |
| Personen, Rechte, Zeitfenster, Notlagecode | Ja | NFC, Fingerabdruck |
| Zugänge und Lieferungen | Ja, ohne echtes Schloss getestet | Ablauf mit Klingel |
| Aussenbereich | Mindestdauer, Personenerkennung, Licht | Mehrere Stufen je Verweildauer |
| Panel, Karte, Simulation, Verlauf | Ja | Bilder im Verlauf |
| Übernahme aus Alarmo | | Import von Bereichen und Sensoren |
| MQTT | | Ja |
| Wegerkennung über den Raumgraph von RoomFlow Light | | Ja |
| Anwesenheitssimulation in den Ferien | | Ja |
| Wächter bei Ausfall von Home Assistant | | Externer Dienst |
