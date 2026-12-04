from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path


ROOT = Path(__file__).resolve().parent
BASE_URL = "http://127.0.0.1:8000"


def read_settings() -> dict[str, str]:
    try:
        return json.loads((ROOT / "start.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"start.json kann nicht gelesen werden: {exc}") from exc


def request_json(url: str, payload: dict[str, str] | None = None, timeout: int = 5) -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST" if data is not None else "GET",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def start_platform(topic: str, generate: bool) -> None:
    command = [
        sys.executable, "-m", "uvicorn", "App.main:app",
        "--host", "127.0.0.1", "--port", "8000",
    ]
    try:
        server = subprocess.Popen(command, cwd=ROOT)
    except OSError as exc:
        raise SystemExit(
            f"Uvicorn konnte nicht gestartet werden: {exc}\n"
            "Installiere zuerst die Abhängigkeiten: py -m pip install -r App/requirements.txt"
        ) from exc

    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if server.poll() is not None:
                raise SystemExit(
                    "Der lokale Server wurde nicht gestartet. Prüfe App/requirements.txt "
                    "und ob Port 8000 bereits belegt ist."
                )
            try:
                request_json(f"{BASE_URL}/api/session/status")
                break
            except (OSError, urllib.error.URLError, TimeoutError):
                time.sleep(0.5)
        else:
            raise SystemExit("Zeitüberschreitung beim Start der Lernplattform.")

        if generate:
            print(f"Lerninhalt für „{topic}“ wird geprüft …", flush=True)
            try:
                result = request_json(
                    f"{BASE_URL}/api/learning/generate",
                    {"topic": topic},
                    timeout=660,
                )
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                try:
                    detail = json.loads(body).get("detail", body)
                except json.JSONDecodeError:
                    detail = body
                print(f"Lerninhalt konnte nicht generiert werden (HTTP {exc.code}): {detail}", flush=True)
            else:
                state = "bereits vorhanden" if not result.get("created") else "generiert"
                print(f"Lerninhalt {state}.", flush=True)

        url = f"{BASE_URL}/?topic={urllib.parse.quote(topic)}"
        webbrowser.open(url)
        print(f"Plattform geöffnet: {url}", flush=True)
        print("Beende die Sitzung über „Sitzung beenden“ oder drücke Ctrl+C.", flush=True)

        while server.poll() is None:
            try:
                status = request_json(f"{BASE_URL}/api/session/status")
                if status.get("close_requested"):
                    break
            except (OSError, urllib.error.URLError, TimeoutError):
                if server.poll() is not None:
                    break
            time.sleep(0.75)
    except KeyboardInterrupt:
        print("\nLernplattform wird beendet.", flush=True)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"Anfrage an die Lernplattform fehlgeschlagen: {detail}") from exc
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()


def main() -> None:
    args = sys.argv[1:]
    settings = read_settings()
    generate = False
    topic = settings.get("topic", "").strip()

    if args and args[0] == "generate":
        generate = True
        if len(args) > 1:
            topic = " ".join(args[1:]).strip()
    elif args and args[0] == "run":
        if len(args) < 3 or args[1].lower() != "lerninhalt":
            raise SystemExit('Verwendung: python start.py run lerninhalt "Thema"')
        topic = " ".join(args[2:]).strip()
        generate = True
    elif args:
        raise SystemExit(
            'Verwendung: python start.py generate [Thema] '
            'oder python start.py run lerninhalt "Thema"'
        )

    if not topic:
        raise SystemExit("Bitte trage zuerst ein Thema in start.json ein.")
    start_platform(topic, generate)


if __name__ == "__main__":
    main()
