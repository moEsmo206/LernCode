# Lokale Daten

Die folgenden Ordner enthalten lokale Quelldaten, Markierungen oder von der
Anwendung erzeugte Dateien. Ihre Inhalte werden grundsätzlich nicht in Git
aufgenommen und nicht mit dem Repository gepusht. Die README-Platzhalter in
den Ordnern sind versioniert. Die Ordner können nach dem Klonen lokal befüllt
werden.

| Ordner | Lokaler Inhalt |
| --- | --- |
| `Code/` | Quellcode-Projekte, aus denen Lerninhalte erstellt werden. Hier können eigene Projekte oder Beispiele abgelegt werden. |
| `Result/` | Lernergebnisse und Fortschritt pro Thema (`<Thema>/`): `learning_content.json` (Kurs), `progress.json` (aktueller Stand und jeweils letztes Prüfungsergebnis) und `attempts.json` (Versuchshistorie, siehe unten). |
| `Markiert/` | Vom Nutzer markierte Codeauszüge und zugehörige Notizen. |
| `lerninhaltGen/` | Generierte Lerninhalte. Beim Erzeugen eines Kurses legt die Anwendung hier ein Archiv mit Quellordner, Thema und Erstellungsdatum an. Nur `creative-coding-master_Creative_2026-12-04_09-21-40/learning_content.json` ist zusätzlich vom Ignorieren ausgenommen. |
| `Musterloesungen/` | Musterlösungen zu Wissenstests und Programmieraufgaben pro Thema (`<Thema>/assessment_specs.json`). Bleiben lokal und werden nie an die Oberfläche ausgeliefert. |

## Versuchshistorie (`Result/<Thema>/attempts.json`)

Jede Abgabe wird als neuer Versuch angehängt; frühere Versuche werden nie
überschrieben. Das gilt für die gemeinsame Lektionsabgabe (Wissenstest und alle
Programmieraufgaben zusammen) und für einzelne Auswertungen. Ein Versuch enthält:

| Feld | Bedeutung |
| --- | --- |
| `attempt` | Laufende Nummer des Versuchs für diese Lektion |
| `kind` | `lesson` (gemeinsame Abgabe), `knowledge_test` oder `programming_task` (Teilabgabe) |
| `submitted_at` | Zeitstempel der Abgabe |
| `lesson_index`, `task_id`, `lesson_title` | Zu welcher Lektion bzw. Aufgabe der Versuch gehört |
| `task_inventory_hash` | Kursversion, zu der der Versuch gehört |
| `knowledge_test` | Gewählte Antworten, Punktzahl und Ergebnis je Frage (bei Teilabgaben ohne Wissenstest `null`) |
| `programming_tasks` | Je Programmieraufgabe: eingereichter Code, Punktzahl und Ergebnis je Kriterium |
| `score`, `max_score` | Punkte dieses Versuchs |
| `status` | `passed`/`failed` bei gemeinsamer Abgabe (bestanden ab 60 % der Punkte), sonst `partial` |
| `lesson_status` | Gesamtstatus der Lektion nach diesem Versuch: `passed`, `failed` oder `incomplete` |

Die Inhalte bleiben auf dem jeweiligen Rechner. Die Ordner können leer sein,
bis eigene Daten hinzugefügt oder Lerninhalte generiert werden.
