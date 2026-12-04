# Lokale Code-Lernplattform

Eine kostenlose Lernumgebung für lokale Code-Projekte und Theoriethemen. Konfiguriere den Quellordner, das Thema und die Lernart in `start.json` oder in der Startseite. Einmal generierte Lektionen werden im Projektordner unter `lerninhaltGen/<Ordner>_<Thema>_<Datum>/` archiviert und wiederverwendet; der Lernfortschritt wird unter `Result/<Thema>/` gespeichert.

## Start

1. Öffne `app_lern_code` in Visual Studio Code.
2. Installiere Python 3.10 oder neuer.
3. Installiere die Backend-Abhängigkeiten im VS-Code-Terminal:

   ```powershell
   py -m pip install -r App/requirements.txt
   ```

4. Bearbeite `start.json` oder öffne zuerst die Startseite, um `source_path`, `topic` und `learning_mode` festzulegen. In der Startseite wählst du im Dropdown einen direkten Unterordner von `Code/`. `learning_mode` ist `code` oder `theory`.
5. Generiere und starte das gespeicherte Thema:

   ```powershell
   py start.py generate
   ```

   Oder öffne ein bestimmtes Thema:

   ```powershell
   py start.py run lerninhalt "Python Grundlagen"
   ```

   Der Befehl startet den lokalen Server, generiert das Thema nur beim ersten Aufruf und öffnet es im Browser. Alternativ kannst du den Server direkt mit `uvicorn App.main:app --reload` starten und `http://127.0.0.1:8000` im VS Code Simple Browser öffnen. Die Lernoberfläche bietet außerdem einen Datei-Explorer.

Für KI-Funktionen nutzt die App standardmäßig ausschließlich erreichbare lokale Anbieter: Ollama (Modell in `App/config.json`), LM Studio (`127.0.0.1:1234`), Jan (`127.0.0.1:1337`) oder llama.cpp (`127.0.0.1:8080`). Für LM Studio, Jan und llama.cpp muss der lokale OpenAI-kompatible API-Server laufen und ein Modell geladen sein. Diese Optionen sind lokal und ohne API-Gebühren; ein Modell-Download und Stromverbrauch können anfallen. Theorie-Animationen laufen lokal im Browser.

Optional kann Gemini Free Tier genutzt werden. Dafür ist ein eigener API-Schlüssel erforderlich; er wird nur aus der Umgebungsvariable `GEMINI_API_KEY` gelesen und nie in Projektdateien gespeichert. Zum bewussten Aktivieren müssen beide Variablen in dem Terminal gesetzt sein, in dem du die App startest:

```powershell
$env:GEMINI_API_KEY = "DEIN_API_SCHLÜSSEL"
$env:GEMINI_FREE_TIER_CONFIRMED = "yes"
py start.py run lerninhalt Creative
```

Die optionale Integration verwendet ausschließlich das Modell `gemini-3.5-flash-lite`, sendet höchstens **5 Anfragen pro lokalem Kalendertag** an Gemini und fällt danach nur auf lokale Anbieter zurück. Die App wählt kein kostenpflichtiges Modell und aktiviert keine kostenpflichtigen Tools. Das lokale Tageslimit ist aber keine Google-Abrechnungssperre: Damit garantiert keine API-Kosten entstehen, darf das Google-Projekt **keine aktive Cloud-Abrechnung** haben. Google selbst setzt zusätzliche, veränderliche Free-Tier-Quoten durch; bei deren Erreichen wird Gemini übersprungen und die App versucht einen lokalen Anbieter. Der API-Schlüssel wird von Google für API-Zugriffe verlangt.

Gemini ist ein Online-Dienst: Der für die Anfrage ausgewählte Quellcode und Prompt werden an Google übertragen. Laut Googles Bedingungen können Inhalte im unbezahlten Tarif zur Verbesserung der Dienste verwendet und von Prüfern verarbeitet werden. Sende keine vertraulichen, persönlichen oder geheimen Daten über Gemini. Die App verwendet Gemini erst, wenn sowohl der Schlüssel als auch die ausdrückliche Bestätigung gesetzt sind.

## Daten und lokale Ausführung

- `start.json` speichert Quellordner, aktuelles Thema und Lernart lokal.
- `lerninhaltGen/<Ordner>_<Thema>_<Datum>/learning_content.json` enthält die einmalig generierten Lektionen; `Result/<Thema>/progress.json` speichert Antworten und Lernfortschritt.
- Eine Kopie in `Result/<Thema>/learning_content.json` hält ältere App-Funktionen und bestehende Kurse kompatibel.
- Bereits vorhandene Kursarchive in `Code/<Ordner>/lerninhalte/` bleiben lesbar; neue Archive werden in `lerninhaltGen/` angelegt.
- Datei-, Tutor- und Challenge-Ergebnisse werden ebenfalls pro Thema in `Result/<Thema>/` gespeichert.
- `Markiert/` speichert kommentierte Codeauszüge mit Zeitstempel in Markdown.
- `Result/gemini_usage.json` zählt die optionalen Gemini-Anfragen für das lokale Limit von fünf pro Tag.
- Python- und JavaScript-Challenges werden lokal mit einem 5-Sekunden-Zeitlimit ausgeführt. Diese Prozessausführung ist **keine Sicherheits-Sandbox**: Führe nur Code aus, dem du vertraust, und stelle den Server nicht öffentlich bereit.
- HTML-Vorschauen laufen in einem sandboxed iframe mit eingeschränkter Content Security Policy.

Passe den Quellordner, das Thema und die Lernart in `start.json` oder auf der Startseite an. Das lokale Modell wird in `App/config.json` gewählt.
