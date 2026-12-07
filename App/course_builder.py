from __future__ import annotations

import ast
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
import unicodedata


MAX_SOURCE_FILES = None
MAX_SOURCE_CHARS = None
GENERATOR_VERSION = 2
TASK_MANIFEST_NAMES = ("learning_tasks.json", "tasks.json")
IGNORED_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
    "dist", "build", "target", "bin", "obj", ".idea", ".vscode", "lerninhalte",
}
SOURCE_PRIORITIES = {
    ".pde": 0, ".py": 1, ".js": 2, ".jsx": 2, ".mjs": 2, ".cjs": 2,
    ".ts": 2, ".tsx": 2, ".java": 3, ".cpp": 3, ".c": 3, ".h": 3,
    ".hpp": 3, ".cs": 3, ".go": 3, ".rs": 3, ".php": 3, ".rb": 3,
    ".sh": 3, ".md": 4, ".markdown": 4, ".txt": 4,
}
CODE_EXTENSIONS = frozenset(SOURCE_PRIORITIES) - {".md", ".markdown", ".txt"}
STATEMENT_EXTENSIONS = {".md", ".markdown", ".txt"}
TASK_MARKER = re.compile(r"^(?:aufgabe|task|challenge)(?:[\s_-]*\w.*)?$", re.IGNORECASE)
TASK_FILE_MARKER = re.compile(
    r"^(?:aufgabe|task|challenge)[\s_-]*[\w.-]+$", re.IGNORECASE
)
NO_STATEMENT_TEXT = "Für diese Aufgabe wurde keine separate Aufgabenstellung gefunden."
LANGUAGE_BY_EXTENSION = {
    ".pde": "processing", ".py": "python", ".js": "javascript", ".jsx": "javascript",
    ".mjs": "javascript", ".cjs": "javascript", ".ts": "typescript", ".tsx": "typescript",
    ".java": "java", ".cpp": "cpp", ".c": "c", ".h": "c", ".hpp": "cpp", ".cs": "csharp",
    ".go": "go", ".rs": "rust", ".php": "php", ".rb": "ruby", ".sh": "shell",
}


@dataclass(frozen=True)
class SourceFile:
    path: str
    extension: str
    content: str


@dataclass(frozen=True)
class LearningTask:
    task_id: str
    title: str
    relative_path: str
    statement: str
    statement_path: str
    source_files: tuple[SourceFile, ...]
    practice_count: int = 2
    custom_knowledge_test: tuple[dict[str, Any], ...] = ()
    custom_programming_tasks: tuple[dict[str, Any], ...] = ()


class TaskDiscoveryError(ValueError):
    pass


class CourseValidationError(ValueError):
    """Eine Lektion ist unvollständig (ID, Reihenfolge, Aufgabe, Code oder Prüfung fehlt)."""


CONCEPT_PATTERNS = {
    "variables": re.compile(
        r"\b(?:int|float|double|boolean|char|byte|color|String|PVector)\s+"
        r"[A-Za-z_]\w*\s*(?:=\s*[^;\n]+|;|,)"
    ),
    "setup": re.compile(r"\bvoid\s+setup\s*\("),
    "draw": re.compile(r"\bvoid\s+draw\s*\("),
    "functions": re.compile(
        r"(?m)^[ \t]*(?:(?:public|private|protected|static|final)\s+)*"
        r"(?:void|int|float|double|boolean|char|String|color|PVector|[A-Z]\w*)"
        r"\s+([A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{"
    ),
    "conditions": re.compile(r"\bif\s*\(|\belse\b"),
    "for_loops": re.compile(r"\bfor\s*\([^;{}]*;[^;{}]*;[^;{}]*\)"),
    "for_each_loops": re.compile(r"\bfor\s*\([^;{}]*:\s*[^;{}]*\)"),
    "while_loops": re.compile(r"\bwhile\s*\("),
    "arrays": re.compile(
        r"\b(?:int|float|double|boolean|char|byte|color|String)\s*\[\s*\]\s*[A-Za-z_]\w*"
        r"|\b(?:int|float|double|boolean|char|byte|color|String)\s+[A-Za-z_]\w*\s*\[\s*\]"
    ),
    "classes": re.compile(r"\bclass\s+[A-Za-z_]\w*"),
}

TEMPLATES = {
    "variables": {
        "title": "Processing: Variablen und Datentypen",
        "summary": "Eine erkannte Variablendeklaration zeigt einen Namen und seinen Datentyp.",
        "content": "Der Datentyp beschreibt, welche Art von Wert eine Variable speichern kann. Der Name wird im Code verwendet, um auf diesen Wert zuzugreifen.",
        "exercise": "Ergänze in einer eigenen Skizze eine Variable mit passendem Datentyp und verwende sie.",
        "quiz": "Wofür steht der Datentyp einer Variable?",
    },
    "setup": {
        "title": "Processing: setup()",
        "summary": "In den Quelldateien wurde eine Definition von setup() erkannt.",
        "content": "Processing ruft setup() einmal zu Beginn des Programms auf. Dort werden häufig Anfangswerte und die Zeichenfläche eingerichtet.",
        "exercise": "Ergänze in einer eigenen Skizze eine setup()-Funktion, die eine Zeichenfläche vorbereitet.",
        "quiz": "Wann wird setup() von Processing aufgerufen?",
    },
    "draw": {
        "title": "Processing: draw()",
        "summary": "In den Quelldateien wurde eine Definition von draw() erkannt.",
        "content": "Processing ruft draw() wiederholt auf. Befehle in dieser Funktion können dadurch eine fortlaufende Darstellung erzeugen.",
        "exercise": "Füge in einer eigenen Skizze eine einfache Zeichenanweisung in draw() ein.",
        "quiz": "Wodurch unterscheidet sich draw() vom einmaligen setup()-Aufruf?",
    },
    "functions": {
        "title": "Processing: Eigene Funktionen",
        "summary": "Mindestens eine Funktionsdefinition wurde im Quelltext erkannt.",
        "content": "Eine Funktion bündelt Anweisungen unter einem Namen. Sie kann an mehreren Stellen aufgerufen werden und bei Bedarf Werte entgegennehmen oder zurückgeben.",
        "exercise": "Schreibe eine eigene Funktion mit einem passenden Namen und rufe sie auf.",
        "quiz": "Welchen Vorteil hat es, wiederkehrende Anweisungen in eine Funktion auszulagern?",
    },
    "conditions": {
        "title": "Processing: Bedingungen",
        "summary": "Im Quelltext wurde mindestens eine if- oder else-Bedingung erkannt.",
        "content": "Eine if-Bedingung führt Anweisungen abhängig davon aus, ob ein Ausdruck wahr ist. Ein erkanntes else kennzeichnet einen alternativen Zweig.",
        "exercise": "Ergänze in einer eigenen Skizze eine if-Bedingung und prüfe einen Wert.",
        "quiz": "Wann wird der Anweisungsblock einer if-Bedingung ausgeführt?",
    },
    "for_loops": {
        "title": "Processing: for-Schleifen",
        "summary": "Im Quelltext wurde eine for-Schleife erkannt.",
        "content": "Eine klassische for-Schleife wiederholt einen Anweisungsblock. Ihre Kopfzeile enthält typischerweise einen Startwert, eine Fortsetzungsbedingung und eine Aktualisierung.",
        "exercise": "Verwende eine klassische for-Schleife mit Laufvariable, um mehrere Formen zu zeichnen.",
        "quiz": "Welche drei Teile enthält typischerweise der Kopf einer klassischen for-Schleife?",
    },
    "for_each_loops": {
        "title": "Processing: for-each-Schleifen",
        "summary": "Im Quelltext wurde eine Processing-for-each-Schleife erkannt.",
        "content": "Eine for-each-Schleife verarbeitet nacheinander die Elemente einer Sammlung. Die Schleifenvariable erhält dabei jeweils das aktuelle Element.",
        "exercise": "Verwende eine for-each-Schleife, um jedes Element einer Sammlung einzeln zu verarbeiten.",
        "quiz": "Welchen Wert enthält die Schleifenvariable bei einem Durchlauf einer for-each-Schleife?",
    },
    "while_loops": {
        "title": "Processing: while-Schleifen",
        "summary": "Im Quelltext wurde eine while-Schleife erkannt.",
        "content": "Eine while-Schleife wiederholt ihren Block, solange ihre Bedingung wahr ist. Damit die Schleife enden kann, muss sich der relevante Zustand ändern.",
        "exercise": "Schreibe eine while-Schleife mit einer Bedingung, die nach endlich vielen Wiederholungen falsch wird.",
        "quiz": "Was muss geschehen, damit eine while-Schleife beendet werden kann?",
    },
    "arrays": {
        "title": "Processing: Arrays",
        "summary": "Im Quelltext wurde eine Array-Deklaration erkannt.",
        "content": "Ein Array speichert mehrere Werte desselben deklarierten Typs unter einem Namen. Einzelne Elemente werden über ihren Index angesprochen.",
        "exercise": "Lege in einer eigenen Skizze ein kleines Array an und lies ein Element über seinen Index aus.",
        "quiz": "Wie greifst du in Java auf ein einzelnes Array-Element zu?",
    },
    "classes": {
        "title": "Processing: Klassen",
        "summary": "Im Quelltext wurde eine Klassendeklaration erkannt.",
        "content": "Eine Klasse beschreibt einen eigenen Typ und kann Daten sowie dazugehörige Funktionen zusammenfassen. Objekte werden auf Grundlage einer Klasse erzeugt.",
        "exercise": "Entwirf eine kleine eigene Klasse mit einem Feld und einer passenden Funktion.",
        "quiz": "Was beschreibt eine Klassendeklaration?",
    },
}

PYTHON_TEMPLATES = {
    "variables": {
        "title": "Python: Variablen",
        "summary": "Im Python-Quelltext wurde eine Zuweisung oder Variablendeklaration erkannt.",
        "content": "Eine Zuweisung bindet einen Namen an einen Wert. Python leitet den Typ häufig aus dem zugewiesenen Wert ab.",
        "exercise": "Lege eine Variable an, weise ihr einen passenden Wert zu und verwende sie in einer Ausgabe.",
        "quiz": "Was passiert, wenn in Python einem Namen ein Wert zugewiesen wird?",
    },
    "functions": {
        "title": "Python: Funktionen",
        "summary": "Im Python-Quelltext wurde eine Funktionsdefinition erkannt.",
        "content": "Eine Funktion bündelt Anweisungen unter einem Namen. Parameter geben Eingabewerte weiter; return kann ein Ergebnis zurückgeben.",
        "exercise": "Schreibe eine Funktion mit einem Parameter und gib ein berechnetes Ergebnis zurück.",
        "quiz": "Wie kann eine Funktion einen Wert an ihren Aufrufer zurückgeben?",
    },
    "conditions": {
        "title": "Python: Bedingungen",
        "summary": "Im Python-Quelltext wurde eine if-Bedingung mit möglichen elif- oder else-Zweigen erkannt.",
        "content": "if prüft einen Ausdruck. elif prüft eine weitere Bedingung, wenn vorherige Bedingungen nicht zutrafen; else führt den alternativen Zweig aus.",
        "exercise": "Ergänze eine if/else-Abfrage, die abhängig von einem Wert zwei verschiedene Ergebnisse ausgibt.",
        "quiz": "Wann wird der else-Zweig einer if-Abfrage ausgeführt?",
    },
    "for_loops": {
        "title": "Python: for-Schleifen",
        "summary": "Im Python-Quelltext wurde eine for-Schleife erkannt.",
        "content": "Eine for-Schleife verarbeitet nacheinander die Elemente eines Iterables, zum Beispiel einer Liste oder eines Bereichs.",
        "exercise": "Verwende eine for-Schleife, um jedes Element einer kurzen Liste auszugeben.",
        "quiz": "Worüber iteriert eine Python-for-Schleife?",
    },
    "while_loops": {
        "title": "Python: while-Schleifen",
        "summary": "Im Python-Quelltext wurde eine while-Schleife erkannt.",
        "content": "Eine while-Schleife wiederholt ihren Block, solange ihre Bedingung wahr ist. Der Zustand muss sich so ändern können, dass die Schleife endet.",
        "exercise": "Schreibe eine while-Schleife, die einen Zähler erhöht und nach wenigen Wiederholungen endet.",
        "quiz": "Welche Bedingung steuert, ob eine while-Schleife weiterläuft?",
    },
    "classes": {
        "title": "Python: Klassen",
        "summary": "Im Python-Quelltext wurde eine Klassendefinition erkannt.",
        "content": "Eine Klasse beschreibt einen eigenen Typ. Methoden und Attribute bündeln Verhalten und Daten, die zu diesem Typ gehören.",
        "exercise": "Entwirf eine Klasse mit einem Attribut und einer Methode, die dieses Attribut verwendet.",
        "quiz": "Welche Arten von Bestandteilen kann eine Klasse zusammenfassen?",
    },
    "lists": {
        "title": "Python: Listen",
        "summary": "Im Python-Quelltext wurde ein Listenausdruck oder eine Listenannotation erkannt.",
        "content": "Eine Liste hält mehrere Elemente in einer geordneten Sammlung. Auf Elemente kann unter anderem über ihren Index zugegriffen werden.",
        "exercise": "Erstelle eine Liste mit mehreren Werten und gib ein Element über seinen Index aus.",
        "quiz": "Wie greifst du in Python auf ein Element an einer bestimmten Listenposition zu?",
    },
}

JAVASCRIPT_TEMPLATES = {
    "variables": {
        "title": "JavaScript: Variablen",
        "summary": "Im JavaScript-Quelltext wurde eine let-, const- oder var-Deklaration erkannt.",
        "content": "Variablen binden Namen an Werte. const verhindert eine erneute Zuweisung an den Namen; let erlaubt sie. var hat eine ältere Gültigkeitsbereichsregel.",
        "exercise": "Deklariere mit const oder let einen Wert und verwende ihn in einer Funktion.",
        "quiz": "Worin unterscheiden sich const und let bei einer erneuten Zuweisung?",
    },
    "functions": {
        "title": "JavaScript: Funktionen",
        "summary": "Im JavaScript-Quelltext wurde eine Funktions- oder Pfeilfunktionsdefinition erkannt.",
        "content": "Funktionen bündeln Anweisungen und können Parameter entgegennehmen. Mit return kann ein Ergebnis zurückgegeben werden.",
        "exercise": "Schreibe eine Funktion mit einem Parameter und gib ein Ergebnis zurück.",
        "quiz": "Wofür können Funktionsparameter verwendet werden?",
    },
    "conditions": {
        "title": "JavaScript: Bedingungen",
        "summary": "Im JavaScript-Quelltext wurde eine if-, else-if- oder else-Verzweigung erkannt.",
        "content": "if prüft eine Bedingung. else if ermöglicht weitere Prüfungen; else enthält den alternativen Zweig.",
        "exercise": "Ergänze eine if/else-Abfrage, die abhängig von einem Wert zwei Ergebnisse ausgibt.",
        "quiz": "Wann wird der else-Zweig einer if-Abfrage ausgeführt?",
    },
    "for_loops": {
        "title": "JavaScript: for-Schleifen",
        "summary": "Im JavaScript-Quelltext wurde eine for-Schleife erkannt.",
        "content": "Eine klassische JavaScript-for-Schleife wiederholt Anweisungen anhand einer Initialisierung, einer Fortsetzungsbedingung und eines Aktualisierungsausdrucks.",
        "exercise": "Verwende eine klassische for-Schleife mit Laufvariable und Index, um ein kurzes Array auszugeben.",
        "quiz": "Welche Teile steuern bei einer klassischen for-Schleife Start, Fortsetzung und Schritt?",
    },
    "for_each_loops": {
        "title": "JavaScript: for...of-Schleifen",
        "summary": "Im JavaScript-Quelltext wurde eine for...of-Schleife erkannt.",
        "content": "Eine for...of-Schleife durchläuft die Werte eines Iterables nacheinander. Bei jedem Durchlauf erhält die Schleifenvariable den nächsten Wert.",
        "exercise": "Verwende for...of, um alle Werte eines Arrays nacheinander auszugeben.",
        "quiz": "Was erhält die Schleifenvariable bei jedem Durchlauf einer for...of-Schleife?",
    },
    "while_loops": {
        "title": "JavaScript: while-Schleifen",
        "summary": "Im JavaScript-Quelltext wurde eine while-Schleife erkannt.",
        "content": "Eine while-Schleife wiederholt ihren Block, solange ihre Bedingung wahr ist. Der Zustand muss sich so ändern können, dass die Schleife endet.",
        "exercise": "Schreibe eine while-Schleife, die einen Zähler erhöht und nach wenigen Wiederholungen endet.",
        "quiz": "Welche Bedingung steuert, ob eine while-Schleife weiterläuft?",
    },
    "classes": {
        "title": "JavaScript: Klassen",
        "summary": "Im JavaScript-Quelltext wurde eine Klassendeklaration erkannt.",
        "content": "Eine Klasse beschreibt die Struktur und das Verhalten von Objekten. Konstruktoren initialisieren üblicherweise Eigenschaften eines neuen Objekts.",
        "exercise": "Entwirf eine Klasse mit einer Eigenschaft und einer Methode.",
        "quiz": "Welche Aufgabe kann ein Konstruktor in einer Klasse übernehmen?",
    },
    "arrays": {
        "title": "JavaScript: Arrays",
        "summary": "Im JavaScript-Quelltext wurde ein Array-Literal oder ein Array-Typ erkannt.",
        "content": "Ein Array speichert geordnete Werte. Auf einzelne Elemente wird über einen Index zugegriffen, der bei null beginnt.",
        "exercise": "Erstelle ein Array mit mehreren Werten und gib das erste Element aus.",
        "quiz": "Welchen Index hat das erste Element eines JavaScript-Arrays?",
    },
}

GENERAL_TEMPLATE = {
    "title": "Allgemeiner Einstieg: Code lesen",
    "summary": "Allgemeine Erklärung; in den eingelesenen Programmdateien wurde kein unterstütztes Konzept erkannt.",
    "content": "Diese Einstiegslektion erklärt allgemein, wie Quellcode schrittweise gelesen werden kann. Sie behauptet nicht, dass die beschriebenen Konzepte im Projektcode vorkommen.",
    "example": "",
    "exercise": "Wähle eine Zeile aus einer eingelesenen Programmdatei und beschreibe in eigenen Worten, was du darin erkennst.",
    "quiz": "Welche Frage hilft dir, den Zweck einer Codezeile zu verstehen?",
    "animation_steps": [],
}

_COMMENT_OR_STRING = re.compile(
    r"/\*[\s\S]*?\*/|//[^\r\n]*|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`"
)

JAVASCRIPT_PATTERNS = {
    "variables": re.compile(r"\b(?:let|const|var)\s+[A-Za-z_$][\w$]*"),
    "functions": re.compile(
        r"(?m)\bfunction(?:\s+[A-Za-z_$][\w$]*)?\s*\(|"
        r"\b(?:const|let|var)\s+[A-Za-z_$][\w$]*\s*=\s*(?:async\s*)?(?:"
        r"[A-Za-z_$][\w$]*|\([^()\n]*\))\s*=>|"
        r"^[ \t]*(?:async\s+)?(?!(?:if|for|while|switch|catch)\b)"
        r"[A-Za-z_$][\w$]*\s*\([^()\n]*\)\s*\{"
    ),
    "conditions": re.compile(r"\bif\s*\(|\belse\s+if\s*\(|\belse\b"),
    "for_loops": re.compile(r"\bfor\s*\([^;{}]*;[^;{}]*;[^;{}]*\)"),
    "for_each_loops": re.compile(r"\bfor\s*\([^;{}]*\bof\b[^;{}]*\)"),
    "while_loops": re.compile(r"\bwhile\s*\("),
    "classes": re.compile(r"\bclass\s+[A-Za-z_$][\w$]*"),
    "arrays": re.compile(
        r"\b(?:const|let|var)\s+[A-Za-z_$][\w$]*\s*=\s*\[|"
        r"(?:=|return|=>|,|:|\()\s*\[[^\]\r\n]*\]|"
        r"\b[A-Za-z_$][\w$]*\s*:\s*[^;\r\n=]+\[\]"
    ),
}


def _raise_walk_error(error: OSError) -> None:
    raise error


def _source_candidates(project_root: Path) -> list[tuple[int, str, Path]]:
    if not project_root.is_dir():
        raise FileNotFoundError(f"Projektordner nicht gefunden: {project_root}")

    candidates = []
    for current, directories, filenames in os.walk(
        project_root,
        topdown=True,
        onerror=_raise_walk_error,
        followlinks=False,
    ):
        current_path = Path(current)
        directories[:] = sorted(
            name for name in directories
            if name.lower() not in IGNORED_DIRS
            and not name.startswith(".")
            and not (current_path / name).is_symlink()
        )
        for filename in filenames:
            path = current_path / filename
            extension = path.suffix.lower()
            if extension not in SOURCE_PRIORITIES or path.is_symlink():
                continue
            candidates.append((
                SOURCE_PRIORITIES[extension],
                path.relative_to(project_root).as_posix(),
                path,
            ))
    return sorted(candidates, key=lambda item: (item[0], item[1].casefold()))


def select_source_files(
    project_root: Path,
    max_files: int | None = MAX_SOURCE_FILES,
    max_chars: int | None = MAX_SOURCE_CHARS,
) -> list[SourceFile]:
    if max_files is not None and max_files <= 0 or max_chars is not None and max_chars <= 0:
        return []

    selected = []
    for _, relative_path, path in _source_candidates(project_root):
        if max_files is not None and len(selected) >= max_files:
            break
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if not content.strip():
            continue
        selected.append(SourceFile(relative_path, path.suffix.lower(), content))
        if max_chars is not None and sum(len(item.content) for item in selected) >= max_chars:
            selected[-1] = SourceFile(
                selected[-1].path,
                selected[-1].extension,
                selected[-1].content[:max(0, max_chars - sum(len(item.content) for item in selected[:-1]))],
            )
            break
    return selected


def _normalized_task_path(path: str) -> str:
    normalized = unicodedata.normalize("NFC", Path(path).as_posix())
    return normalized.casefold().strip("/")


def _task_id(identity: str) -> str:
    normalized = _normalized_task_path(identity) or "."
    return f"path-v1:{hashlib.sha256(normalized.encode('utf-8')).hexdigest()}"


def _read_manifest_file(project_root: Path, relative_path: str) -> SourceFile:
    path = Path(relative_path)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise TaskDiscoveryError(f"Ungültiger Manifestpfad: {relative_path}")
    candidate = project_root / path
    try:
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(project_root.resolve()) or candidate.is_symlink():
            raise TaskDiscoveryError(f"Manifestpfad liegt außerhalb des Projektordners: {relative_path}")
        if not resolved.is_file():
            raise TaskDiscoveryError(f"Manifestpfad ist keine Datei: {relative_path}")
        content = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise TaskDiscoveryError(f"Manifestdatei kann nicht gelesen werden: {relative_path}") from exc
    if "\x00" in content:
        raise TaskDiscoveryError(f"Binärdatei darf nicht als Aufgabe verwendet werden: {relative_path}")
    return SourceFile(Path(relative_path).as_posix(), resolved.suffix.lower(), content)


def _manifest_tasks(project_root: Path) -> list[LearningTask] | None:
    manifests = [project_root / name for name in TASK_MANIFEST_NAMES if (project_root / name).is_file()]
    if len(manifests) > 1:
        raise TaskDiscoveryError(
            "Mehrere Aufgabenmanifeste gefunden: " + ", ".join(path.name for path in manifests)
        )
    if not manifests:
        return None

    manifest_path = manifests[0]
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TaskDiscoveryError(f"Aufgabenmanifest ist ungültig: {manifest_path.name}") from exc
    entries = manifest.get("tasks") if isinstance(manifest, dict) else None
    if not isinstance(entries, list) or not entries:
        raise TaskDiscoveryError("Das Aufgabenmanifest muss eine nichtleere 'tasks'-Liste enthalten.")

    tasks = []
    seen_ids = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise TaskDiscoveryError(f"Aufgabe {index + 1} im Manifest muss ein Objekt sein.")
        title = entry.get("title")
        statement_path = entry.get("statement", "")
        file_paths = entry.get("files", [])
        task_id = entry.get("id")
        practice_count = entry.get("practice_count", 2)
        if not isinstance(title, str) or not title.strip():
            raise TaskDiscoveryError(f"Aufgabe {index + 1} benötigt einen Titel.")
        if not isinstance(statement_path, str) or not isinstance(file_paths, list):
            raise TaskDiscoveryError(f"Ungültige Beschreibungs- oder Dateiliste für {title}.")
        if not all(isinstance(item, str) for item in file_paths):
            raise TaskDiscoveryError(f"Dateipfade von {title} müssen Zeichenketten sein.")
        if isinstance(practice_count, bool) or not isinstance(practice_count, int) or not 1 <= practice_count <= 3:
            raise TaskDiscoveryError(f"practice_count für {title} muss zwischen 1 und 3 liegen.")
        if task_id is not None and (not isinstance(task_id, str) or not task_id.strip()):
            raise TaskDiscoveryError(f"Ungültige Aufgaben-ID für {title}.")
        custom_knowledge_test = entry.get("knowledge_test", [])
        custom_programming_tasks = entry.get("programming_tasks", [])
        if not isinstance(custom_knowledge_test, list) or not isinstance(custom_programming_tasks, list):
            raise TaskDiscoveryError(f"Prüfungsdefinitionen für {title} müssen Listen sein.")
        if custom_programming_tasks and not 1 <= len(custom_programming_tasks) <= 3:
            raise TaskDiscoveryError(f"Eine Aufgabe muss 1 bis 3 Programmieraufgaben enthalten: {title}")
        if custom_knowledge_test:
            required_categories = {"theory", "code_understanding", "programming_logic"}
            categories = {
                item.get("category") for item in custom_knowledge_test
                if isinstance(item, dict)
            }
            if not required_categories <= categories:
                raise TaskDiscoveryError(
                    f"Der Wissenstest für {title} benötigt Theorie, Codeverständnis und Programmierlogik."
                )

        statement_file = _read_manifest_file(project_root, statement_path) if statement_path else None
        if statement_file and statement_file.extension not in STATEMENT_EXTENSIONS:
            raise TaskDiscoveryError(f"Aufgabenbeschreibung muss Markdown oder TXT sein: {statement_path}")
        source_files = []
        for file_path in file_paths:
            source = _read_manifest_file(project_root, file_path)
            if source.extension not in CODE_EXTENSIONS:
                raise TaskDiscoveryError(f"Keine unterstützte Programmdatei: {file_path}")
            source_files.append(source)
        if len({item.path.casefold() for item in source_files}) != len(source_files):
            raise TaskDiscoveryError(f"Doppelte Quelldatei in Aufgabe {title}.")
        identity = task_id.strip() if task_id else (
            statement_path or (source_files[0].path if source_files else title)
        )
        stable_id = task_id.strip() if task_id else _task_id(identity)
        if stable_id in seen_ids:
            raise TaskDiscoveryError(f"Doppelte Aufgaben-ID im Manifest: {stable_id}")
        seen_ids.add(stable_id)
        rel_path = Path(identity).parent.as_posix() if identity != title else "."
        tasks.append(LearningTask(
            task_id=stable_id,
            title=title.strip(),
            relative_path=rel_path,
            statement=statement_file.content.strip() if statement_file else str(entry.get("statement_text", "")).strip(),
            statement_path=statement_file.path if statement_file else "",
            source_files=tuple(source_files),
            practice_count=practice_count,
            custom_knowledge_test=tuple(custom_knowledge_test),
            custom_programming_tasks=tuple(custom_programming_tasks),
        ))
    return tasks


def _is_task_directory(path: Path) -> bool:
    return bool(TASK_MARKER.fullmatch(path.name))


def _is_task_statement(source_file: SourceFile) -> bool:
    stem = Path(source_file.path).stem
    return source_file.extension in STATEMENT_EXTENSIONS and bool(TASK_FILE_MARKER.fullmatch(stem))


def _nearest_task_directory(relative_path: str) -> Path | None:
    return next((parent for parent in Path(relative_path).parents if _is_task_directory(parent)), None)


def _statement_for_code(code: SourceFile, statements: list[SourceFile]) -> SourceFile | None:
    """Ordnet z. B. "Aufgabe01_loesung.py" der Beschreibung "Aufgabe01.md" zu.

    Der Name muss mit dem Beschreibungsnamen beginnen und danach enden oder mit
    einem Trennzeichen weitergehen, damit "Aufgabe11.py" nicht zu "Aufgabe1.md" passt.
    Bei mehreren Treffern gewinnt der längste Beschreibungsname.
    """
    code_stem = Path(code.path).stem.casefold()
    best = None
    for statement in statements:
        stem = Path(statement.path).stem.casefold()
        if code_stem != stem and not (
            code_stem.startswith(stem) and not code_stem[len(stem)].isalnum()
        ):
            continue
        if best is None or len(stem) > len(Path(best.path).stem):
            best = statement
    return best


def _assignment_headings(source_file: SourceFile) -> list[str]:
    return [
        match.group(1).strip().rstrip("#").strip()
        for match in re.finditer(
            r"(?im)^\s{0,3}#{1,6}\s*((?:Aufgabe|Task|Challenge)\b[^\r\n]*)",
            source_file.content,
        )
    ]


def _make_auto_task(
    title: str,
    identity: str,
    statement_file: SourceFile | None,
    source_files: list[SourceFile],
    practice_count: int = 2,
) -> LearningTask:
    source_files.sort(key=lambda item: item.path.casefold())
    return LearningTask(
        task_id=_task_id(identity),
        title=title,
        relative_path=Path(identity).parent.as_posix(),
        statement=statement_file.content.strip() if statement_file else "",
        statement_path=statement_file.path if statement_file else "",
        source_files=tuple(source_files),
        practice_count=practice_count,
    )


def discover_tasks(project_root: Path) -> list[LearningTask]:
    project_root = project_root.resolve()
    files = select_source_files(project_root)
    manifest_tasks = _manifest_tasks(project_root)
    if manifest_tasks is not None:
        return manifest_tasks

    by_path = {item.path: item for item in files}
    code_files = {path: item for path, item in by_path.items() if item.extension in CODE_EXTENSIONS}
    statement_files = {path: item for path, item in by_path.items() if item.extension in STATEMENT_EXTENSIONS}
    # Jede Datei gehört zum nächstgelegenen Aufgabenordner. Auch leere oder nicht
    # lesbare Dateien zählen, damit eine vorhandene Aufgabe nie still verschwindet.
    owners = {
        relative_path: _nearest_task_directory(relative_path)
        for _, relative_path, _ in _source_candidates(project_root)
    }
    marked_directories = {owner for owner in owners.values() if owner is not None}
    directories_with_code = {
        owner for path, owner in owners.items()
        if owner is not None and Path(path).suffix.lower() in CODE_EXTENSIONS
    }
    # Ein Ordner, der nur weitere Aufgabenordner enthält (z. B. "Aufgaben/"),
    # ist ein Sammelordner und keine eigene Aufgabe.
    task_roots = sorted(
        (
            directory for directory in marked_directories
            if directory in directories_with_code
            or not any(other != directory and other.is_relative_to(directory) for other in marked_directories)
        ),
        key=lambda item: (len(item.parts), item.as_posix().casefold()),
    )

    tasks = []
    claimed_code: set[str] = set()
    claimed_statements: set[str] = set()
    for task_root in task_roots:
        grouped_code = [item for path, item in code_files.items() if owners.get(path) == task_root]
        grouped_statements = [
            item for path, item in statement_files.items() if owners.get(path) == task_root
        ]
        task_statements = [
            item for item in grouped_statements
            if _is_task_statement(item) or _assignment_headings(item)
        ]
        named_task_statements = [
            item for item in task_statements if _is_task_statement(item)
        ]
        if len(named_task_statements) > 1 and len(named_task_statements) == len(task_statements):
            continue
        if len(task_statements) > 1:
            raise TaskDiscoveryError(
                f"Mehrere Aufgabenstellungen im Aufgabenordner '{task_root.as_posix()}': "
                + ", ".join(item.path for item in task_statements)
                + ". Bitte ordne sie in learning_tasks.json zu."
            )
        statement = task_statements[0] if task_statements else None
        if statement is None:
            readmes = [
                item for item in grouped_statements
                if Path(item.path).name.casefold() == "readme.md"
            ]
            if len(readmes) > 1:
                raise TaskDiscoveryError(
                    f"Mehrere README-Aufgabenstellungen im Aufgabenordner '{task_root.as_posix()}'. "
                    "Bitte ordne sie in learning_tasks.json zu."
                )
            statement = readmes[0] if readmes else (
                grouped_statements[0] if len(grouped_statements) == 1 else None
            )
            if len(grouped_statements) > 1 and statement is None:
                raise TaskDiscoveryError(
                    f"Mehrere mögliche Aufgabenstellungen im Aufgabenordner '{task_root.as_posix()}': "
                    + ", ".join(item.path for item in grouped_statements)
                    + ". Bitte ordne sie in learning_tasks.json zu."
                )
        tasks.append(_make_auto_task(
            task_root.name,
            task_root.as_posix(),
            statement,
            grouped_code,
        ))
        claimed_code.update(item.path for item in grouped_code)
        if statement:
            claimed_statements.add(statement.path)

    marker_statements = [
        item for path, item in statement_files.items()
        if _is_task_statement(item) and path not in claimed_statements
    ]
    statements_by_parent: dict[str, list[SourceFile]] = {}
    for statement in marker_statements:
        statements_by_parent.setdefault(Path(statement.path).parent.as_posix(), []).append(statement)

    for parent, statements in sorted(statements_by_parent.items()):
        sibling_code = [
            item for path, item in code_files.items()
            if (
                (
                    parent == "."
                    or Path(path).parent.as_posix() == parent
                    or Path(path).parent.as_posix().startswith(parent.rstrip("/") + "/")
                )
                and path not in claimed_code
            )
        ]
        if len(statements) > 1:
            assignment = {item.path: _statement_for_code(item, statements) for item in sibling_code}
            unmatched = [item for item in sibling_code if assignment[item.path] is None]
            if unmatched:
                raise TaskDiscoveryError(
                    f"Mehrere Aufgabenbeschreibungen und nicht zugeordneter Code in '{parent}': "
                    + ", ".join(item.path for item in unmatched)
                    + ". Bitte ordne die Dateien in learning_tasks.json zu."
                )
        if len(statements) == 1:
            assignments = [(statements[0], sibling_code)]
        else:
            assignments = [
                (
                    statement,
                    [item for item in sibling_code if assignment[item.path] is statement],
                )
                for statement in statements
            ]
        for statement, matched in assignments:
            tasks.append(_make_auto_task(
                Path(statement.path).stem,
                statement.path,
                statement,
                matched,
            ))
            claimed_statements.add(statement.path)
            claimed_code.update(item.path for item in matched)

    remaining_statements = [
        item for path, item in statement_files.items()
        if path not in claimed_statements and not _is_task_statement(item)
    ]
    assignment_docs = [
        (item, _assignment_headings(item))
        for item in remaining_statements
        if _assignment_headings(item)
    ]
    if any(len(headings) != 1 for _, headings in assignment_docs):
        raise TaskDiscoveryError(
            "Ein Dokument enthält mehrere mögliche Aufgabenstellungen. "
            "Bitte ordne sie in learning_tasks.json zu."
        )
    if assignment_docs:
        if len(assignment_docs) > 1 or tasks:
            raise TaskDiscoveryError(
                "Aufgabenstellungen in allgemeinen Dokumenten lassen sich nicht eindeutig "
                "den übrigen Dateien zuordnen. Bitte ordne sie in learning_tasks.json zu."
            )
        statement, headings = assignment_docs[0]
        tasks.append(_make_auto_task(
            headings[0],
            statement.path,
            statement,
            [item for path, item in code_files.items() if path not in claimed_code],
        ))
        claimed_statements.add(statement.path)
        claimed_code.update(
            path for path in code_files if path not in claimed_code
        )

    remaining_code = [item for path, item in code_files.items() if path not in claimed_code]
    if remaining_code:
        if tasks:
            raise TaskDiscoveryError(
                "Nicht zugeordnete Programmdateien bleiben übrig: "
                + ", ".join(item.path for item in remaining_code)
                + ". Bitte ordne sie in learning_tasks.json einer Aufgabe zu."
            )
        tasks.append(_make_auto_task(
            project_root.name,
            ".",
            None,
            remaining_code,
        ))

    if not tasks and code_files:
        tasks.append(_make_auto_task(project_root.name, ".", None, list(code_files.values())))
    if not tasks:
        tasks.append(_make_auto_task(project_root.name, ".", None, []))

    ids = [task.task_id for task in tasks]
    if len(ids) != len(set(ids)):
        raise TaskDiscoveryError("Die automatische Aufgabenerkennung hat doppelte IDs erzeugt.")
    return sorted(tasks, key=lambda task: (task.relative_path.casefold(), task.title.casefold(), task.task_id))


def _strip_comments_and_strings(source: str) -> str:
    return _COMMENT_OR_STRING.sub(
        lambda match: "".join("\n" if char == "\n" else " " for char in match.group()),
        source,
    )


def _example_lines(source: str, matches: list[re.Match[str]], limit: int = 3) -> list[str]:
    return _example_lines_at(source, (
        source.count("\n", 0, match.start()) for match in matches
    ), limit)


def _example_lines_at(
    source: str,
    line_numbers: Iterable[int],
    limit: int = 3,
) -> list[str]:
    lines = source.splitlines()
    examples = []
    seen = set()
    for line_number in sorted(set(line_numbers)):
        if line_number >= len(lines):
            continue
        line = lines[line_number].strip()
        if line and line not in seen:
            examples.append(line)
            seen.add(line)
        if len(examples) >= limit:
            break
    return examples


def detect_processing_concepts(files: list[SourceFile]) -> dict[str, list[str]]:
    concepts: dict[str, list[str]] = {name: [] for name in CONCEPT_PATTERNS}
    for source_file in files:
        if source_file.extension != ".pde":
            continue
        searchable = _strip_comments_and_strings(source_file.content)
        for name, pattern in CONCEPT_PATTERNS.items():
            matches = list(pattern.finditer(searchable))
            if name == "functions":
                matches = [match for match in matches if match.group(1) not in {"setup", "draw"}]
            elif name == "conditions":
                matches = pattern.finditer(searchable)
                matches = list(matches)
            for example in _example_lines(source_file.content, matches):
                if example not in concepts[name]:
                    concepts[name].append(example)
    return {name: examples for name, examples in concepts.items() if examples}


def detect_python_concepts(files: list[SourceFile]) -> dict[str, list[str]]:
    concepts: dict[str, list[str]] = {
        "variables": [],
        "functions": [],
        "conditions": [],
        "for_loops": [],
        "while_loops": [],
        "classes": [],
        "lists": [],
    }
    node_concepts = (
        (("variables",), (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)),
        (("functions",), (ast.FunctionDef, ast.AsyncFunctionDef)),
        (("conditions",), (ast.If,)),
        (("for_loops",), (ast.For, ast.AsyncFor)),
        (("while_loops",), (ast.While,)),
        (("classes",), (ast.ClassDef,)),
        (("lists",), (ast.List, ast.ListComp)),
    )

    for source_file in files:
        if source_file.extension != ".py":
            continue
        try:
            tree = ast.parse(source_file.content)
        except SyntaxError:
            continue
        line_numbers = {name: set() for name in concepts}
        for node in ast.walk(tree):
            for names, node_types in node_concepts:
                if isinstance(node, node_types):
                    line_numbers[names[0]].add(node.lineno - 1)
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name):
                if node.value.id == "list":
                    line_numbers["lists"].add(node.lineno - 1)
        for name, lines in line_numbers.items():
            for example in _example_lines_at(source_file.content, lines):
                if example not in concepts[name]:
                    concepts[name].append(example)

    return {name: examples for name, examples in concepts.items() if examples}


_REGEX_PREFIX_KEYWORDS = {
    "await", "case", "delete", "do", "else", "in", "instanceof", "new", "of",
    "return", "throw", "typeof", "void", "yield",
}
_REGEX_PREFIX_TOKENS = {
    "(", "[", "{", ":", ",", ";", "=", "==", "===", "!", "!=", "!==", "?",
    "=>", "+", "-", "*", "%", "&", "&&", "|", "||", "^", "~", "<", ">", "/",
    "control-close",
}
_CONTROL_PAREN_KEYWORDS = {"catch", "for", "if", "switch", "while", "with"}


def _javascript_regex_end(source: str, start: int) -> int:
    index = start + 1
    in_character_class = False
    while index < len(source):
        char = source[index]
        if char in "\r\n":
            return start + 1
        if char == "\\":
            index += 2
            continue
        if char == "[" and not in_character_class:
            in_character_class = True
        elif char == "]" and in_character_class:
            in_character_class = False
        elif char == "/" and not in_character_class:
            index += 1
            while index < len(source) and (source[index].isalpha() or source[index] in "_$"):
                index += 1
            return index
        index += 1
    return start + 1


def _mask_javascript_non_code(source: str) -> str:
    masked = list(source)
    index = 0
    previous_token: str | None = None
    parenthesis_context: list[bool] = []
    while index < len(source):
        char = source[index]
        if char.isspace():
            index += 1
            continue
        if source.startswith("//", index):
            end = index + 2
            while end < len(source) and source[end] not in "\r\n":
                end += 1
        elif source.startswith("/*", index):
            closing = source.find("*/", index + 2)
            end = len(source) if closing == -1 else closing + 2
        elif char in {"'", '"', "`"}:
            quote = char
            end = index + 1
            while end < len(source):
                if source[end] == "\\":
                    end += 2
                    continue
                if source[end] == quote:
                    end += 1
                    break
                end += 1
            previous_token = "value"
        elif char == "/" and (
            previous_token is None
            or previous_token in _REGEX_PREFIX_TOKENS
            or previous_token in _REGEX_PREFIX_KEYWORDS
        ):
            end = _javascript_regex_end(source, index)
            if end == index + 1:
                previous_token = "/"
                index += 1
                continue
            for position in range(index, end):
                if source[position] not in "\r\n":
                    masked[position] = " "
            previous_token = "value"
            index = end
            continue
        else:
            identifier_end = index + 1
            if char.isalpha() or char in "_$":
                while identifier_end < len(source) and (
                    source[identifier_end].isalnum() or source[identifier_end] in "_$"
                ):
                    identifier_end += 1
                previous_token = source[index:identifier_end]
                index = identifier_end
                continue
            if char == "(":
                parenthesis_context.append(previous_token in _CONTROL_PAREN_KEYWORDS)
                previous_token = "("
            elif char == ")":
                is_control_paren = parenthesis_context.pop() if parenthesis_context else False
                previous_token = "control-close" if is_control_paren else ")"
            elif source.startswith(("++", "--"), index):
                previous_token = "value"
                index += 2
                continue
            elif source.startswith(("=>", "===", "!==", "==", "!=", "&&", "||"), index):
                previous_token = next(
                    token for token in ("===", "!==", "=>", "==", "!=", "&&", "||")
                    if source.startswith(token, index)
                )
                index += len(previous_token)
                continue
            else:
                previous_token = char
            index += 1
            continue
        for position in range(index, min(end, len(source))):
            if source[position] not in "\r\n":
                masked[position] = " "
        index = max(index + 1, end)
    return "".join(masked)

def detect_javascript_concepts(files: list[SourceFile]) -> dict[str, list[str]]:
    concepts: dict[str, list[str]] = {name: [] for name in JAVASCRIPT_PATTERNS}
    for source_file in files:
        if source_file.extension not in {".js", ".jsx", ".mjs", ".cjs"}:
            continue
        searchable = _mask_javascript_non_code(source_file.content)
        for name, pattern in JAVASCRIPT_PATTERNS.items():
            for example in _example_lines(source_file.content, list(pattern.finditer(searchable))):
                if example not in concepts[name]:
                    concepts[name].append(example)
    return {name: examples for name, examples in concepts.items() if examples}


def _lesson_for_concept(
    name: str,
    examples: list[str],
    templates: dict[str, dict[str, str]],
) -> dict[str, Any]:
    template = templates[name]
    return {
        "title": template["title"],
        "summary": template["summary"],
        "content": template["content"],
        "example": "\n".join(examples),
        "exercise": template["exercise"],
        "quiz": template["quiz"],
        "animation_steps": [],
    }


def _task_concepts(task: LearningTask) -> list[dict[str, str]]:
    concepts: list[dict[str, str]] = []
    for language, detector, templates in (
        ("Processing", detect_processing_concepts, TEMPLATES),
        ("Python", detect_python_concepts, PYTHON_TEMPLATES),
        ("JavaScript", detect_javascript_concepts, JAVASCRIPT_TEMPLATES),
    ):
        for name, examples in detector(list(task.source_files)).items():
            template = templates[name]
            source_example = examples[0]
            source_file = next(
                (item for item in task.source_files if source_example in item.content.splitlines()),
                task.source_files[0] if task.source_files else None,
            )
            concepts.append({
                "language": language,
                "name": name,
                "label": template["title"],
                "explanation": template["content"],
                "example": source_example,
                "source": source_file.path if source_file else task.statement_path,
            })
    return concepts


def _learning_sections(task: LearningTask, concepts: list[dict[str, str]]) -> list[dict[str, str]]:
    code_examples = [
        f"{source.path}:\n{source.content.strip()}"
        for source in task.source_files
        if source.extension in CODE_EXTENSIONS and source.content.strip()
    ]
    concept_summary = "\n".join(
        f"{concept['label']} — erkannt in {concept['source']}: {concept['example']}"
        for concept in concepts
    ) or "Im Quellcode wurde kein unterstütztes Sprachkonzept automatisch erkannt."
    statement = task.statement.strip() or NO_STATEMENT_TEXT
    files = "\n".join(
        f"- {source.path}" for source in task.source_files
    ) or (f"- {task.statement_path}" if task.statement_path else "- Keine Quelldatei zugeordnet.")
    walkthrough = code_examples[0] if code_examples else statement
    return [
        {"title": "Aufgabenstellung", "content": statement, "example": task.statement_path},
        {"title": "Zugeordnete Dateien", "content": files, "example": ""},
        {"title": "Originalcode", "content": "Der folgende Ausschnitt stammt unverändert aus einer zugeordneten Quelldatei.", "example": walkthrough},
        {"title": "Erkannte Konzepte", "content": concept_summary, "example": "\n".join(item["example"] for item in concepts)},
        {"title": "Ablauf nachvollziehen", "content": "Gehe die Originaldateien in ihrer vorhandenen Reihenfolge durch und notiere, welche Eingaben verarbeitet und welche Ausgaben erzeugt werden. Aussagen zu nicht erkannten Abläufen werden bewusst offengelassen.", "example": walkthrough},
        {"title": "Prüfen und reflektieren", "content": "Vergleiche deine Beobachtungen mit der ursprünglichen Aufgabenstellung. Prüfe insbesondere Randfälle, die dort ausdrücklich genannt sind.", "example": statement},
    ]


def _automatic_knowledge_test(
    task: LearningTask,
    concepts: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    if task.custom_knowledge_test:
        public_questions = []
        private_answers = {}
        for index, item in enumerate(task.custom_knowledge_test, start=1):
            question_id = str(item.get("id") or f"question-{index}")
            category = item.get("category")
            prompt = item.get("question")
            raw_options = item.get("options")
            correct_option = item.get("correct_option")
            if (
                category not in {"theory", "code_understanding", "programming_logic"}
                or not isinstance(prompt, str) or not prompt.strip()
                or not isinstance(raw_options, list) or len(raw_options) < 2
            ):
                raise TaskDiscoveryError(f"Ungültige Wissenstestfrage in Aufgabe {task.title}.")
            options = []
            option_ids = set()
            for option_index, option in enumerate(raw_options):
                if isinstance(option, str):
                    option_id, option_text = f"option-{option_index + 1}", option
                elif isinstance(option, dict):
                    option_id = option.get("id")
                    option_text = option.get("text")
                else:
                    option_id, option_text = None, None
                if (
                    not isinstance(option_id, str) or not option_id
                    or not isinstance(option_text, str) or not option_text.strip()
                    or option_id in option_ids
                ):
                    raise TaskDiscoveryError(f"Ungültige Antwortoption in Aufgabe {task.title}.")
                option_ids.add(option_id)
                options.append({"id": option_id, "text": option_text.strip()})
            if correct_option not in option_ids:
                raise TaskDiscoveryError(f"Ungültige Musterantwort in Aufgabe {task.title}.")
            public_questions.append({
                "id": question_id,
                "category": category,
                "question": prompt.strip(),
                "options": options,
                "points": item.get("points", 1),
            })
            private_answers[question_id] = {
                "correct_option": correct_option,
                "feedback": str(item.get("feedback", "Prüfe deine Antwort anhand der Aufgabenstellung.")),
                "points": item.get("points", 1),
            }
        return public_questions, private_answers

    if not concepts:
        question = {
            "id": "theory",
            "category": "theory",
            "question": f"Welche Anforderung wird in der Aufgabenstellung „{task.title}“ ausdrücklich genannt?",
            "options": [
                {"id": "task-statement", "text": task.statement or task.title},
                {"id": "no-requirement", "text": "Die Aufgabenstellung enthält keine Anforderung."},
            ],
            "points": 1,
        }
        return [question], {
            "theory": {
                "correct_option": "task-statement",
                "feedback": "Die Aufgabenstellung ist die Grundlage für diese Lektion.",
                "points": 1,
            }
        }

    concept = concepts[0]
    other_concepts = [item for item in concepts[1:] if item["label"] != concept["label"]]
    theory_options = [
        {"id": "correct", "text": concept["explanation"]},
        {"id": "distractor-1", "text": "Dieser Baustein dient ausschließlich dazu, Kommentare im Quelltext zu markieren."},
        {"id": "distractor-2", "text": "Dieser Baustein wird vom Programm grundsätzlich ignoriert."},
    ]
    if other_concepts and other_concepts[0]["explanation"] not in {
        option["text"] for option in theory_options
    }:
        theory_options[2]["text"] = other_concepts[0]["explanation"]

    code_options = [
        {"id": "correct", "text": concept["label"]},
        {"id": "distractor-1", "text": "Ein Kommentar ohne Programmauswirkung"},
        {"id": "distractor-2", "text": "Eine Textzeichenfolge"},
    ]
    control_concept = next(
        (item for item in concepts if item["name"] in {
            "conditions", "for_loops", "for_each_loops", "while_loops"
        }),
        concept,
    )
    if control_concept["name"] in {"conditions"}:
        logic_answer = "Der zugehörige Zweig wird abhängig davon ausgeführt, ob die Bedingung wahr ist."
    elif control_concept["name"] == "for_each_loops":
        logic_answer = "Der Block wird für die Elemente der durchlaufenen Sammlung ausgeführt."
    elif control_concept["name"] == "for_loops":
        logic_answer = "Der Block wird wiederholt, solange die Schleifenbedingung erfüllt ist."
    elif control_concept["name"] == "while_loops":
        logic_answer = "Der Block wird wiederholt, solange die while-Bedingung wahr ist."
    else:
        logic_answer = "Der gezeigte Baustein wird wirksam, wenn das Programm ihn an der passenden Stelle verwendet."

    questions = [
        {
            "id": "theory",
            "category": "theory",
            "question": f"Welche Erklärung passt zum erkannten Konzept aus {concept['source']}?",
            "source_example": concept["example"],
            "options": theory_options,
            "points": 3,
        },
        {
            "id": "code-understanding",
            "category": "code_understanding",
            "question": f"Welcher erkannte Baustein ist in dieser Originalzeile aus {concept['source']} zu sehen?",
            "source_example": concept["example"],
            "options": code_options,
            "points": 3,
        },
        {
            "id": "programming-logic",
            "category": "programming_logic",
            "question": f"Welche Aussage beschreibt den Ablauf bei diesem Ausschnitt aus {control_concept['source']} korrekt?",
            "source_example": control_concept["example"],
            "options": [
                {"id": "correct", "text": logic_answer},
                {"id": "distractor-1", "text": "Der Code wird unabhängig von Eingaben und Bedingungen genau einmal ausgeführt."},
                {"id": "distractor-2", "text": "Der gezeigte Baustein ist nur Text und verändert keinen Programmablauf."},
            ],
            "points": 4,
        },
    ]
    return questions, {
        "theory": {
            "correct_option": "correct",
            "feedback": concept["explanation"],
            "points": 3,
        },
        "code-understanding": {
            "correct_option": "correct",
            "feedback": f"Die Originalzeile wurde als {concept['label']} erkannt.",
            "points": 3,
        },
        "programming-logic": {
            "correct_option": "correct",
            "feedback": logic_answer,
            "points": 4,
        },
    }


KNOWLEDGE_CATEGORIES = {
    "theory": "Konzept",
    "code_understanding": "Syntax",
    "programming_logic": "Ablauf",
}
CHECK_KINDS = {"not_empty", "min_lines", "syntax", "concept", "contains", "regex"}
MAX_SUBMISSION_CHARS = 100_000
_LANGUAGE_DETECTION = {
    "python": (".py", detect_python_concepts, PYTHON_TEMPLATES, "Python"),
    "processing": (".pde", detect_processing_concepts, TEMPLATES, "Processing"),
    "javascript": (".js", detect_javascript_concepts, JAVASCRIPT_TEMPLATES, "JavaScript"),
}
_CONTROL_CONCEPTS = ("conditions", "for_loops", "for_each_loops", "while_loops")


def _task_language(task: LearningTask) -> str:
    for source in task.source_files:
        language = LANGUAGE_BY_EXTENSION.get(source.extension, "")
        if language in _LANGUAGE_DETECTION:
            return language
    return ""


def _concept_check(language: str, concept: str, points: int = 2) -> dict[str, Any]:
    label = _LANGUAGE_DETECTION[language][2][concept]["title"].split(": ", 1)[-1]
    return {
        "id": f"concept-{concept}",
        "kind": "concept",
        "concept": concept,
        "description": f"Die Lösung verwendet {label}.",
        "points": points,
    }


def _default_checks(index: int, language: str, concept_names: list[str]) -> list[dict[str, Any]]:
    """Automatisch prüfbare Kriterien für eine generierte Programmieraufgabe."""
    checks: list[dict[str, Any]] = [{
        "id": "not-empty",
        "kind": "not_empty",
        "description": "Die Lösung enthält ausführbaren Code (nicht nur Kommentare).",
        "points": 1,
    }]
    if language:
        checks.append({
            "id": "syntax",
            "kind": "syntax",
            "description": "Der Code ist syntaktisch vollständig (Klammern bzw. Python-Syntax).",
            "points": 1,
        })
    # Lehrreiche Bausteine (Schleifen, Bedingungen, Funktionen …) zuerst, Rahmen wie setup()/draw() zuletzt.
    priority = (*_CONTROL_CONCEPTS, "functions", "classes", "arrays", "lists", "setup", "draw", "variables")
    ordered = sorted(dict.fromkeys(concept_names), key=lambda name: priority.index(name) if name in priority else len(priority))
    main_concepts = [name for name in ordered if name not in {"variables", "setup", "draw"}] or ordered
    if index == 1:
        required = main_concepts[:2]
    else:
        # Randfälle und zusätzliche Prüfungen brauchen eine Bedingung.
        required = ["conditions"] + [name for name in main_concepts if name != "conditions"][:1]
    if language and required:
        checks.extend(_concept_check(language, name) for name in dict.fromkeys(required))
    else:
        checks.append({
            "id": "min-lines",
            "kind": "min_lines",
            "value": 3,
            "description": "Die Lösung umfasst mindestens 3 Codezeilen.",
            "points": 2,
        })
    return checks


def _custom_checks(task: LearningTask, language: str, raw_checks: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_checks, list) or not raw_checks:
        raise TaskDiscoveryError(f"Programmieraufgabe in {task.title} benötigt eine nichtleere checks-Liste.")
    checks = []
    for index, item in enumerate(raw_checks, start=1):
        if not isinstance(item, dict):
            raise TaskDiscoveryError(f"Ungültiges Prüfkriterium in {task.title}.")
        kind = item.get("kind")
        points = item.get("points", 1)
        description = item.get("description")
        check = {
            "id": str(item.get("id") or f"check-{index}"),
            "kind": kind,
            "description": description.strip() if isinstance(description, str) else "",
            "points": points,
        }
        if kind not in CHECK_KINDS or isinstance(points, bool) or not isinstance(points, int) or points < 1:
            raise TaskDiscoveryError(f"Ungültiges Prüfkriterium {check['id']} in {task.title}.")
        if kind == "concept":
            concept = item.get("concept")
            if language not in _LANGUAGE_DETECTION or concept not in _LANGUAGE_DETECTION[language][2]:
                raise TaskDiscoveryError(f"Unbekanntes Konzept {concept!r} in {task.title}.")
            check = {**_concept_check(language, concept, points), **{k: v for k, v in check.items() if v}}
            check["concept"] = concept
        elif kind == "syntax" and language not in _LANGUAGE_DETECTION:
            raise TaskDiscoveryError(f"Syntaxprüfung braucht eine bekannte Sprache in {task.title}.")
        elif kind == "min_lines":
            value = item.get("value")
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise TaskDiscoveryError(f"min_lines braucht eine positive Zahl in {task.title}.")
            check["value"] = value
        elif kind in {"contains", "regex"}:
            value = item.get("value")
            if not isinstance(value, str) or not value or len(value) > 500:
                raise TaskDiscoveryError(f"{kind} braucht einen Text (max. 500 Zeichen) in {task.title}.")
            if kind == "regex":
                try:
                    re.compile(value)
                except re.error as exc:
                    raise TaskDiscoveryError(f"Ungültiger regulärer Ausdruck in {task.title}: {exc}") from exc
            check["value"] = value
        if not check["description"]:
            raise TaskDiscoveryError(f"Prüfkriterium {check['id']} in {task.title} braucht eine Beschreibung.")
        checks.append(check)
    if len({check["id"] for check in checks}) != len(checks):
        raise TaskDiscoveryError(f"Doppelte Prüfkriterien-ID in {task.title}.")
    return checks


def _public_programming_task(
    task_id: str, prompt: str, language: str, starter_code: str, checks: list[dict[str, Any]]
) -> dict[str, Any]:
    return {
        "id": task_id,
        "prompt": prompt,
        "language": language,
        "starter_code": starter_code,
        # Die Kriterien sind sichtbar (strukturierte Auswertung); wie sie geprüft
        # werden, steht nur in den privaten Prüfungsdaten.
        "criteria": [
            {"id": check["id"], "description": check["description"], "points": check["points"]}
            for check in checks
        ],
        "max_points": sum(check["points"] for check in checks),
    }


def _programming_tasks(
    task: LearningTask,
    concepts: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    source_language = _task_language(task)
    if task.custom_programming_tasks:
        public_tasks = []
        private_tasks = []
        for index, item in enumerate(task.custom_programming_tasks, start=1):
            if not isinstance(item, dict):
                raise TaskDiscoveryError(f"Ungültige Programmieraufgabe in {task.title}.")
            if "test_cases" in item or "rubric" in item:
                raise TaskDiscoveryError(
                    f"test_cases/rubric werden nicht unterstützt, bitte checks verwenden: {task.title}"
                )
            prompt = item.get("prompt")
            if not isinstance(prompt, str) or not prompt.strip():
                raise TaskDiscoveryError(f"Programmieraufgabe ohne Aufgabenbeschreibung in {task.title}.")
            task_id = str(item.get("id") or f"practice-{index}")
            language = str(item.get("language") or source_language)
            if "checks" in item:
                checks = _custom_checks(task, language, item["checks"])
            else:
                concept_names = [c["name"] for c in concepts if c["language"].lower() == language]
                checks = _default_checks(index, language if language in _LANGUAGE_DETECTION else "", concept_names)
            public_tasks.append(_public_programming_task(
                task_id, prompt.strip(), language, str(item.get("starter_code", "")), checks
            ))
            private_tasks.append({"id": task_id, "language": language, "checks": checks})
        return public_tasks, private_tasks

    statement = task.statement.strip() or task.title
    prompts = [
        f"Setze die ursprüngliche Anforderung um: {statement}",
        f"Ergänze einen nachvollziehbaren Randfall für die Anforderung: {statement}",
        f"Erweitere die Lösung um eine zusätzliche Prüfung, die direkt aus dieser Aufgabe folgt: {statement}",
    ]
    concept_names = [c["name"] for c in concepts if c["language"].lower() == source_language]
    public_tasks = []
    private_tasks = []
    for index in range(1, task.practice_count + 1):
        checks = _default_checks(index, source_language, concept_names)
        public_tasks.append(_public_programming_task(
            f"practice-{index}", prompts[index - 1], source_language, "", checks
        ))
        private_tasks.append({"id": f"practice-{index}", "language": source_language, "checks": checks})
    return public_tasks, private_tasks


def _code_lines(language: str, code: str) -> list[str]:
    """Nicht-leere Codezeilen ohne reine Kommentarzeilen."""
    if language == "python":
        return [line.strip() for line in code.splitlines() if line.strip() and not line.strip().startswith("#")]
    masked = _mask_javascript_non_code(code) if language == "javascript" else _strip_comments_and_strings(code)
    return [
        raw.strip()
        for raw, searchable in zip(code.splitlines(), masked.splitlines())
        if searchable.strip()
    ]


def _brackets_balanced(text: str) -> bool:
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: list[str] = []
    for char in text:
        if char in "([{":
            stack.append(char)
        elif char in pairs:
            if not stack or stack.pop() != pairs[char]:
                return False
    return not stack


def _syntax_ok(language: str, code: str) -> bool:
    if language == "python":
        try:
            ast.parse(code)
        except (SyntaxError, ValueError):
            return False
        return True
    if language == "javascript":
        return _brackets_balanced(_mask_javascript_non_code(code))
    return _brackets_balanced(_strip_comments_and_strings(code))


def grade_programming_submission(language: str, checks: list[dict[str, Any]], code: str) -> dict[str, Any]:
    """Bewertet eingereichten Code statisch anhand der Prüfkriterien.

    Der Code wird nie ausgeführt; geprüft werden Inhalt, Syntax und erkannte Konzepte.
    """
    if len(code) > MAX_SUBMISSION_CHARS:
        raise ValueError(f"Der Code ist zu lang (höchstens {MAX_SUBMISSION_CHARS} Zeichen).")
    lines = _code_lines(language, code)
    detected: set[str] = set()
    if language in _LANGUAGE_DETECTION and lines:
        extension, detector, _, _ = _LANGUAGE_DETECTION[language]
        detected = set(detector([SourceFile(f"loesung{extension}", extension, code)]))
    results = []
    for check in checks:
        kind = check.get("kind")
        if kind == "not_empty":
            passed = bool(lines)
        elif kind == "min_lines":
            passed = len(lines) >= int(check.get("value", 1))
        elif kind == "syntax":
            passed = bool(lines) and _syntax_ok(language, code)
        elif kind == "concept":
            passed = check.get("concept") in detected
        elif kind == "contains":
            passed = str(check.get("value", "")) in code
        elif kind == "regex":
            passed = re.search(str(check.get("value", "")), code, re.MULTILINE) is not None
        else:
            raise ValueError(f"Unbekannte Prüfart: {kind!r}")
        max_points = check.get("points", 1)
        results.append({
            "check_id": check.get("id"),
            "description": check.get("description", ""),
            "passed": passed,
            "points": max_points if passed else 0,
            "max_points": max_points,
        })
    return {
        "score": sum(item["points"] for item in results),
        "max_score": sum(item["max_points"] for item in results),
        "results": results,
    }


def _assessment_overview(
    knowledge_test: list[dict[str, Any]],
    programming_tasks: list[dict[str, Any]],
) -> dict[str, Any]:
    knowledge_points = sum(question.get("points", 1) for question in knowledge_test)
    programming_points = sum(item["max_points"] for item in programming_tasks)
    return {
        "knowledge_test": {"questions": len(knowledge_test), "max_points": knowledge_points},
        "programming_tasks": {"tasks": len(programming_tasks), "max_points": programming_points},
        "max_points": knowledge_points + programming_points,
    }


def build_course(
    project_root: Path,
    topic: str,
    mode: str = "code",
    *,
    source_path: str | None = None,
) -> dict[str, Any]:
    if not topic.strip():
        raise ValueError("Thema darf nicht leer sein.")
    if mode not in {"code", "theory"}:
        raise ValueError("Lernart muss code oder theory sein.")

    tasks = discover_tasks(project_root)
    lessons = []
    assessment_specs: dict[str, Any] = {}
    for order, task in enumerate(tasks, start=1):
        concepts = _task_concepts(task) if mode == "code" else []
        knowledge_test, private_answers = _automatic_knowledge_test(task, concepts)
        if not task.custom_knowledge_test:
            knowledge_test, private_answers = _neutral_option_ids(task.task_id, knowledge_test, private_answers)
        # Die Programmieraufgaben werden immer am erkannten Code geprüft, auch im Theorie-Modus.
        programming_tasks, private_programming_tasks = _programming_tasks(
            task, concepts if mode == "code" else _task_concepts(task)
        )
        sections = _learning_sections(task, concepts)
        code_examples = [
            f"{source.path}:\n{source.content.strip()}"
            for source in task.source_files
            if source.extension in CODE_EXTENSIONS and source.content.strip()
        ]
        summary = task.statement.strip() or (
            f"Dateien: {', '.join(source.path for source in task.source_files)}"
            or "Keine Aufgabenstellung oder Quelldatei zugeordnet."
        )
        lessons.append({
            "task_id": task.task_id,
            "order": order,
            "statement": {
                "text": task.statement.strip() or NO_STATEMENT_TEXT,
                "source": task.statement_path,
            },
            "code_context": [
                {
                    "path": source.path,
                    "language": LANGUAGE_BY_EXTENSION.get(source.extension, source.extension.lstrip(".")),
                    "content": source.content,
                }
                for source in task.source_files
            ],
            "title": task.title,
            "summary": summary,
            "content": "\n\n".join(f"{section['title']}\n{section['content']}" for section in sections),
            "example": "\n\n".join(code_examples),
            "exercise": programming_tasks[0]["prompt"] if programming_tasks else "",
            "quiz": knowledge_test[0]["question"] if knowledge_test else "",
            "animation_steps": [],
            "sections": sections,
            "knowledge_test": knowledge_test,
            "programming_tasks": programming_tasks,
            "assessment": _assessment_overview(knowledge_test, programming_tasks),
        })
        assessment_specs[task.task_id] = {
            "knowledge_test": private_answers,
            "programming_tasks": private_programming_tasks,
        }

    inventory = [
        {
            "task_id": task.task_id,
            "path": task.relative_path,
            "statement": task.statement,
            "files": [
                {"path": source.path, "content": source.content}
                for source in task.source_files
            ],
        }
        for task in tasks
    ]
    inventory_hash = hashlib.sha256(
        json.dumps(inventory, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    course = {
        "topic": topic.strip(),
        "mode": mode,
        "source_path": source_path or project_root.as_posix(),
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "generator_version": GENERATOR_VERSION,
        "task_inventory_hash": inventory_hash,
        "lessons": lessons,
        "_assessment_specs": assessment_specs,
    }
    validate_course(course)
    return course


def _neutral_option_ids(
    task_id: str,
    questions: list[dict[str, Any]],
    answers: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Gibt Antwortoptionen neutrale IDs (a, b, c …) in fester, gemischter Reihenfolge.

    Sonst wäre die richtige Antwort an ihrer ID ("correct") und an ihrer Position
    (immer zuerst) erkennbar. Die Reihenfolge hängt nur von Aufgabe und Frage ab,
    damit derselbe Kurs immer gleich aussieht.
    """
    public_questions = []
    private_answers = {}
    for question in questions:
        options = question["options"]
        seed = hashlib.sha256(f"{task_id}:{question['id']}".encode("utf-8")).digest()[0]
        shift = seed % len(options)
        shuffled = options[shift:] + options[:shift]
        renamed = {option["id"]: chr(ord("a") + index) for index, option in enumerate(shuffled)}
        public_questions.append({
            **question,
            "options": [{**option, "id": renamed[option["id"]]} for option in shuffled],
        })
        answer = answers[question["id"]]
        private_answers[question["id"]] = {**answer, "correct_option": renamed[answer["correct_option"]]}
    return public_questions, private_answers


def _non_empty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _programming_task_problems(task: dict[str, Any], spec: Any) -> list[str]:
    criteria = task.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        return ["hat keine Bewertungskriterien."]
    if not isinstance(spec, dict) or not isinstance(spec.get("checks"), list):
        return ["hat keine automatische Prüfung."]
    checks = {check.get("id"): check for check in spec["checks"] if isinstance(check, dict)}
    problems = []
    if [item.get("id") for item in criteria if isinstance(item, dict)] != list(checks) or len(checks) != len(criteria):
        problems.append("hat Kriterien, die nicht zu den Prüfungsdaten passen.")
    for check in checks.values():
        points = check.get("points")
        if check.get("kind") not in CHECK_KINDS or isinstance(points, bool) or not isinstance(points, int) or points < 1:
            problems.append(f"hat ein ungültiges Prüfkriterium {check.get('id')!r}.")
    if task.get("max_points") != sum(
        item.get("points", 0) for item in criteria if isinstance(item, dict)
    ):
        problems.append("hat eine falsche Höchstpunktzahl.")
    return problems


def validate_course(course: dict[str, Any]) -> None:
    """Prüft, dass jede Lektion vollständig ist; wirft CourseValidationError mit allen Mängeln."""
    problems: list[str] = []
    lessons = course.get("lessons")
    specs = course.get("_assessment_specs")
    if not isinstance(lessons, list) or not lessons:
        raise CourseValidationError("Der Kurs enthält keine Lektionen.")
    if not isinstance(specs, dict):
        raise CourseValidationError("Der Kurs enthält keine Prüfungsdaten (_assessment_specs).")

    seen_ids: set[str] = set()
    for position, lesson in enumerate(lessons, start=1):
        name = f"Lektion {position}"
        if not isinstance(lesson, dict):
            problems.append(f"{name}: ist kein Objekt.")
            continue
        if _non_empty_string(lesson.get("title")):
            name = f"Lektion {position} ({lesson['title']})"

        task_id = lesson.get("task_id")
        if not _non_empty_string(task_id):
            problems.append(f"{name}: keine ID.")
        elif task_id in seen_ids:
            problems.append(f"{name}: ID {task_id} ist nicht eindeutig.")
        else:
            seen_ids.add(task_id)

        if lesson.get("order") != position:
            problems.append(f"{name}: Reihenfolge ist {lesson.get('order')!r}, erwartet {position}.")

        statement = lesson.get("statement")
        if not isinstance(statement, dict) or not _non_empty_string(statement.get("text")):
            problems.append(f"{name}: keine Aufgabenstellung.")
        elif not isinstance(statement.get("source"), str):
            problems.append(f"{name}: Quelle der Aufgabenstellung fehlt.")

        code_context = lesson.get("code_context")
        if not isinstance(code_context, list):
            problems.append(f"{name}: kein Code-Kontext.")
        else:
            paths = [item.get("path") for item in code_context if isinstance(item, dict)]
            if len(paths) != len(code_context) or not all(
                _non_empty_string(item.get("path"))
                and isinstance(item.get("language"), str)
                and isinstance(item.get("content"), str)
                for item in code_context
            ):
                problems.append(f"{name}: Code-Kontext ist unvollständig (path, language, content).")
            elif len({path.casefold() for path in paths}) != len(paths):
                problems.append(f"{name}: Code-Kontext enthält eine Datei doppelt.")

        lesson_specs = specs.get(task_id) if isinstance(task_id, str) else None
        if not isinstance(lesson_specs, dict):
            problems.append(f"{name}: keine Prüfungsdaten.")
            lesson_specs = {}

        questions = lesson.get("knowledge_test")
        answers = lesson_specs.get("knowledge_test", {})
        if not isinstance(questions, list) or not questions:
            problems.append(f"{name}: kein Wissenstest.")
        else:
            question_ids = [question.get("id") for question in questions if isinstance(question, dict)]
            if len(question_ids) != len(questions) or len(set(question_ids)) != len(question_ids):
                problems.append(f"{name}: Wissenstest hat fehlende oder doppelte Frage-IDs.")
            for question in questions:
                if not isinstance(question, dict):
                    continue
                options = question.get("options")
                option_ids = {option.get("id") for option in options or [] if isinstance(option, dict)}
                answer = answers.get(question.get("id")) if isinstance(answers, dict) else None
                if question.get("category") not in KNOWLEDGE_CATEGORIES:
                    problems.append(
                        f"{name}: Frage {question.get('id')!r} gehört zu keiner Kategorie (Konzept, Ablauf, Syntax)."
                    )
                if not _non_empty_string(question.get("question")) or not isinstance(options, list) or len(options) < 2:
                    problems.append(f"{name}: Frage {question.get('id')!r} hat keinen Text oder zu wenige Antworten.")
                elif not isinstance(answer, dict) or answer.get("correct_option") not in option_ids:
                    problems.append(f"{name}: Frage {question.get('id')!r} hat keine gültige Musterlösung.")

        practice = lesson.get("programming_tasks")
        practice_specs = lesson_specs.get("programming_tasks", [])
        if not isinstance(practice, list) or not practice:
            problems.append(f"{name}: keine Programmieraufgabe.")
        else:
            practice_ids = [item.get("id") for item in practice if isinstance(item, dict)]
            spec_ids = {item.get("id") for item in practice_specs if isinstance(item, dict)}
            if len(practice_ids) != len(practice) or len(set(practice_ids)) != len(practice_ids):
                problems.append(f"{name}: Programmieraufgaben haben fehlende oder doppelte IDs.")
            if not all(_non_empty_string(item.get("prompt")) for item in practice if isinstance(item, dict)):
                problems.append(f"{name}: Programmieraufgabe ohne Aufgabentext.")
            if set(practice_ids) != spec_ids:
                problems.append(f"{name}: Programmieraufgaben und Prüfungsdaten passen nicht zusammen.")
            specs_by_id = {item.get("id"): item for item in practice_specs if isinstance(item, dict)}
            for item in practice:
                if not isinstance(item, dict):
                    continue
                problems.extend(
                    f"{name}: Programmieraufgabe {item.get('id')!r} {problem}"
                    for problem in _programming_task_problems(item, specs_by_id.get(item.get("id")))
                )

        assessment = lesson.get("assessment")
        if (
            isinstance(questions, list) and isinstance(practice, list)
            and all(isinstance(item, dict) for item in questions + practice)
        ):
            try:
                expected = _assessment_overview(questions, practice)
            except (KeyError, TypeError):
                expected = None
            if assessment != expected:
                problems.append(f"{name}: Prüfungsübersicht (assessment) fehlt oder passt nicht zu den Prüfungsteilen.")

    if set(specs) != seen_ids:
        problems.append("Prüfungsdaten gehören zu Aufgaben, die keine Lektion haben.")
    if problems:
        raise CourseValidationError("Der Kurs ist unvollständig:\n- " + "\n- ".join(problems))
