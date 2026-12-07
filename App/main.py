from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from App.course_builder import MAX_SUBMISSION_CHARS, build_course, grade_programming_submission

# Felder, die jede gespeicherte Lektion zusätzlich enthält. Musterlösungen
# (_assessment_specs) gehören bewusst nicht dazu.
LESSON_STRUCTURE_FIELDS = (
    "task_id", "order", "statement", "code_context", "knowledge_test", "programming_tasks", "assessment",
)


APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
CONFIG_PATH = APP_DIR / "config.json"
START_CONFIG_PATH = ROOT_DIR / "start.json"
RESULT_DIR = ROOT_DIR / "Result"
ASSESSMENT_DIR_NAME = "Musterloesungen"
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent"
GEMINI_DAILY_REQUEST_LIMIT = 5
GEMINI_USAGE_PATH = RESULT_DIR / "gemini_usage.json"
GEMINI_USAGE_LOCK = threading.Lock()
GEMINI_FREE_TIER_CONFIRMATION = "yes"
OLLAMA_URL = "http://127.0.0.1:11434"
LOCAL_OPENAI_PROVIDERS = (
    ("LM Studio", "http://127.0.0.1:1234/v1"),
    ("Jan", "http://127.0.0.1:1337/v1"),
    ("llama.cpp", "http://127.0.0.1:8080/v1"),
)
IGNORED_DIRS = {
    ".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
    "dist", "build", "target", "bin", "obj", ".idea", ".vscode", "lerninhalte",
}
TEXT_EXTENSIONS = {
    ".py", ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".html", ".htm",
    ".css", ".scss", ".sass", ".less", ".cpp", ".c", ".h", ".hpp", ".java",
    ".cs", ".go", ".rs", ".php", ".rb", ".pde", ".sh", ".bat", ".ps1", ".json",
    ".yaml", ".yml", ".toml", ".xml", ".sql", ".md", ".txt", ".vue",
    ".svelte", ".astro", ".ipynb", ".pseudo", ".pseudocode",
}
LOGO_PATH = APP_DIR / "logo_1" / "Gemini_Generated_Image_7tcb357tcb357tcb.jpeg"

app = FastAPI(title="Lokale Code-Lernplattform")
logger = logging.getLogger(__name__)
session_close_requested = False


class TutorRequest(BaseModel):
    project: str
    path: str
    mode: str
    message: str = ""
    code: str = ""
    terminal_output: str = ""
    topic: str | None = None


class RunRequest(BaseModel):
    language: str
    code: str = Field(max_length=100_000)


class StatusRequest(BaseModel):
    project: str
    path: str
    status: str
    topic: str | None = None


class NoteRequest(BaseModel):
    project: str
    path: str
    selected_code: str = ""
    comment: str = Field(min_length=1, max_length=20_000)


class StartSettings(BaseModel):
    source_path: str = Field(min_length=1, max_length=2000)
    topic: str = Field(min_length=1, max_length=120)
    learning_mode: str


class GenerateRequest(BaseModel):
    topic: str | None = Field(default=None, max_length=120)


class LearningProgressRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=120)
    current_lesson: int = Field(ge=0)
    completed_lessons: list[int] = Field(default_factory=list)
    answer: str = Field(default="", max_length=20_000)


class LearningAnswerRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=120)
    lesson_index: int = Field(ge=0)
    answer: str = Field(min_length=1, max_length=20_000)


class KnowledgeTestRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=120)
    lesson_index: int = Field(ge=0)
    answers: dict[str, str] = Field(default_factory=dict, max_length=50)


class LessonSubmissionRequest(BaseModel):
    """Gemeinsame Abgabe: alle Wissenstest-Antworten und der Code aller Programmieraufgaben."""
    topic: str = Field(min_length=1, max_length=120)
    lesson_index: int = Field(ge=0)
    answers: dict[str, str] = Field(default_factory=dict, max_length=50)
    programs: dict[str, Annotated[str, Field(max_length=MAX_SUBMISSION_CHARS)]] = Field(
        default_factory=dict, max_length=10
    )


class ProgrammingTaskRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=120)
    lesson_index: int = Field(ge=0)
    task_id: str = Field(min_length=1, max_length=120)
    code: str = Field(default="", max_length=MAX_SUBMISSION_CHARS)


class CloseRequest(BaseModel):
    save_progress: bool = True


def default_start_settings() -> dict[str, str]:
    return {
        "source_path": "Code/Beispiel_Projekt",
        "topic": "Beispiel_Projekt",
        "learning_mode": "code",
    }


def load_start_settings() -> dict[str, str]:
    if not START_CONFIG_PATH.exists():
        return default_start_settings()
    try:
        settings = json.loads(START_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"start.json kann nicht gelesen werden: {exc}") from exc
    defaults = default_start_settings()
    for key in defaults:
        if not isinstance(settings.get(key), str):
            raise HTTPException(status_code=500, detail=f"Ungültige Einstellung in start.json: {key}")
        defaults[key] = settings[key]
    return defaults


def save_start_settings(settings: StartSettings) -> dict[str, str]:
    if settings.learning_mode not in {"code", "theory"}:
        raise HTTPException(status_code=400, detail="Lernart muss code oder theory sein.")
    source = resolve_code_source(settings.source_path)
    saved = {
        "source_path": source.relative_to(ROOT_DIR).as_posix(),
        "topic": settings.topic.strip(),
        "learning_mode": settings.learning_mode,
    }
    if not saved["topic"]:
        raise HTTPException(status_code=400, detail="Bitte gib ein Thema an.")
    temporary = START_CONFIG_PATH.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(START_CONFIG_PATH)
    return saved


def load_config() -> dict[str, str]:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"App/config.json kann nicht gelesen werden: {exc}") from exc
    code_dir = data.get("code_dir", "../Code")
    model = data.get("ollama_model", "qwen2.5-coder:7b")
    if not isinstance(code_dir, str) or not isinstance(model, str):
        raise RuntimeError("config.json muss code_dir und ollama_model als Text enthalten.")
    return {"code_dir": code_dir, "ollama_model": model}


def code_root() -> Path:
    return resolve_code_source(load_start_settings()["source_path"])


def code_directory() -> Path:
    directory = (ROOT_DIR / "Code").resolve()
    if not directory.is_dir():
        raise HTTPException(status_code=500, detail=f"Code-Ordner nicht gefunden: {directory}")
    return directory


def resolve_code_source(source_path: str) -> Path:
    source = Path(source_path).expanduser()
    if not source.is_absolute():
        source = ROOT_DIR / source
    source = source.resolve()
    base = code_directory()
    if source == base or not source.is_relative_to(base):
        raise HTTPException(status_code=400, detail="Bitte wähle einen Unterordner innerhalb von Code/.")
    if not source.is_dir():
        raise HTTPException(status_code=400, detail=f"Quellordner nicht gefunden: {source}")
    return source


def available_source_folders() -> list[dict[str, str]]:
    base = code_directory()
    folders = []
    try:
        children = sorted(base.iterdir(), key=lambda item: item.name.lower())
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Ordner können nicht gelesen werden: {base}") from exc
    for child in children:
        if (
            not child.is_dir()
            or child.is_symlink()
            or child.name.startswith(".")
            or child.name.lower() in IGNORED_DIRS
        ):
            continue
        folders.append({
            "path": child.relative_to(ROOT_DIR).as_posix(),
            "label": child.name,
        })
    return folders


def project_roots(root: Path) -> list[Path]:
    direct_files = any(child.is_file() and is_text_file(child) for child in root.iterdir())
    projects = [root] if direct_files else []
    projects.extend(
        child for child in sorted(root.iterdir(), key=lambda item: item.name.lower())
        if child.is_dir() and not child.is_symlink() and not child.name.startswith(".")
    )
    return projects


def resolve_project(root: Path, project: str) -> Path:
    if not project or project in {".", ".."} or Path(project).name != project:
        raise HTTPException(status_code=400, detail="Ungültiger Projektname.")
    if root.name == project and any(child.is_file() and is_text_file(child) for child in root.iterdir()):
        return root
    candidate = (root / project).resolve()
    if not candidate.is_relative_to(root.resolve()) or candidate.is_symlink() or not candidate.is_dir():
        raise HTTPException(status_code=404, detail="Projekt nicht gefunden.")
    return candidate


def safe_path(root: Path, project: str, relative_path: str | None = None) -> Path:
    candidate = resolve_project(root, project)
    if relative_path is not None:
        relative = Path(relative_path)
        if relative.is_absolute() or any(part in {"..", ""} for part in relative.parts):
            raise HTTPException(status_code=400, detail="Ungültiger Dateipfad.")
        candidate = candidate / relative
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root.resolve()) or candidate.is_symlink():
        raise HTTPException(status_code=400, detail="Ungültiger Dateipfad.")
    return resolved


def topic_directory(topic: str) -> Path:
    if not topic.strip() or topic.strip() in {".", ".."}:
        raise HTTPException(status_code=400, detail="Ungültiges Thema.")
    topic_folder = safe_filename(topic.strip())
    candidate = RESULT_DIR / topic_folder
    if candidate.is_symlink():
        raise HTTPException(status_code=400, detail="Themenordner darf kein symbolischer Link sein.")
    directory = candidate.resolve()
    if not directory.is_relative_to(RESULT_DIR.resolve()):
        raise HTTPException(status_code=400, detail="Ungültiger Themenpfad.")
    return directory


def assessment_specs_path(topic: str) -> Path:
    """Private Musterlösungen eines Themas. Liegt bewusst außerhalb von Result/ und Code/,
    damit die Lösungen weder an die Oberfläche noch über /api/file ausgeliefert werden."""
    if not topic.strip() or topic.strip() in {".", ".."}:
        raise HTTPException(status_code=400, detail="Ungültiges Thema.")
    base = ROOT_DIR / ASSESSMENT_DIR_NAME
    if base.is_symlink():
        raise HTTPException(status_code=400, detail="Der Ordner Musterloesungen darf kein symbolischer Link sein.")
    candidate = base / safe_filename(topic.strip())
    if candidate.is_symlink():
        raise HTTPException(status_code=400, detail="Themenordner darf kein symbolischer Link sein.")
    if not candidate.resolve().is_relative_to(base.resolve()):
        raise HTTPException(status_code=400, detail="Ungültiger Themenpfad.")
    return candidate.resolve() / "assessment_specs.json"


def progress_path(project: str, topic: str | None = None) -> Path:
    filename = f"{safe_filename(project)}_progress.json"
    return (topic_directory(topic) / filename) if topic else (RESULT_DIR / filename)


def is_text_file(path: Path) -> bool:
    if path.suffix.lower() not in TEXT_EXTENSIONS:
        return False
    try:
        with path.open("rb") as file:
            return b"\x00" not in file.read(4096)
    except OSError:
        return False


def read_progress(project: str, topic: str | None = None) -> dict[str, Any]:
    path = progress_path(project, topic)
    if not path.exists():
        return {"project": project, "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"Lernstand kann nicht gelesen werden: {path.name}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise HTTPException(status_code=500, detail=f"Ungültiges Format in {path.name}.")
    return data


def write_progress(project: str, data: dict[str, Any], topic: str | None = None) -> None:
    directory = topic_directory(topic) if topic else RESULT_DIR
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{safe_filename(project)}_progress.json"
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(destination)


def safe_filename(value: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    return cleaned or "Projekt"


def get_file_entry(project: str, relative_path: str) -> dict[str, Any]:
    root = code_root()
    path = safe_path(root, project, relative_path)
    if not path.is_file() or not is_text_file(path):
        raise HTTPException(status_code=404, detail="Textdatei nicht gefunden oder Dateityp nicht unterstützt.")
    try:
        content = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        content = path.read_text(encoding="utf-8", errors="replace")
    return {"path": relative_path.replace("\\", "/"), "content": content, "extension": path.suffix.lower()}


def _tree(path: Path, root: Path) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    try:
        children = sorted(path.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower()))
    except OSError:
        return entries
    for child in children:
        if child.is_symlink() or child.name.startswith("."):
            continue
        if child.is_dir():
            if child.name.lower() in IGNORED_DIRS:
                continue
            entries.append({
                "name": child.name,
                "type": "directory",
                "children": _tree(child, root),
            })
        elif is_text_file(child):
            entries.append({
                "name": child.name,
                "type": "file",
                "path": child.relative_to(root).as_posix(),
            })
    return entries


@app.get("/api/projects")
def projects(topic: str | None = None) -> list[dict[str, Any]]:
    root = code_root()
    result = []
    topic = topic or load_start_settings()["topic"]
    for folder in project_roots(root):
        project_name = folder.name
        if folder.is_dir() and not folder.is_symlink() and not folder.name.startswith("."):
            tree = _tree(folder, folder)
            progress = read_progress(project_name, topic)
            files = progress.get("files", {})
            file_paths = [entry["path"] for entry in iter_tree_files(tree)]
            completed = sum(
                isinstance(files.get(path), dict) and files[path].get("status") == "abgeschlossen"
                for path in file_paths
            )
            result.append({
                "name": project_name,
                "tree": tree,
                "completed": completed,
                "total": len(file_paths),
            })
    return result


def iter_tree_files(entries: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for entry in entries:
        if entry["type"] == "file":
            yield entry
        else:
            yield from iter_tree_files(entry["children"])


def learning_content_path(topic: str) -> Path:
    return topic_directory(topic) / "learning_content.json"


def archived_learning_content_path(topic: str) -> Path | None:
    root = code_root()
    libraries = (ROOT_DIR / "lerninhaltGen", root / "lerninhalte")
    for library in libraries:
        if library.is_symlink() or not library.is_dir():
            continue
        for folder in sorted(library.iterdir(), key=lambda item: item.name, reverse=True):
            if folder.is_symlink() or not folder.is_dir():
                continue
            path = folder / "learning_content.json"
            if not path.is_file():
                continue
            try:
                content = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            source_path = content.get("source_path") if isinstance(content, dict) else None
            if not isinstance(source_path, str) or content.get("topic") != topic:
                continue
            source = Path(source_path)
            if not source.is_absolute():
                source = ROOT_DIR / source
            if source.resolve() == root.resolve():
                return path
    return None


def new_learning_archive_path(topic: str) -> Path:
    root = code_root()
    library = ROOT_DIR / "lerninhaltGen"
    if library.is_symlink():
        raise HTTPException(status_code=400, detail="Der Ordner lerninhaltGen darf kein symbolischer Link sein.")
    library.mkdir(parents=True, exist_ok=True)
    if not library.resolve().is_relative_to(ROOT_DIR.resolve()):
        raise HTTPException(status_code=400, detail="Ungültiger lerninhaltGen-Pfad.")
    timestamp = datetime.now().astimezone().strftime("%Y-%m-%d_%H-%M-%S")
    folder_name = safe_filename(f"{root.name}_{topic}_{timestamp}")
    return library / folder_name / "learning_content.json"


def learning_progress_path(topic: str) -> Path:
    return topic_directory(topic) / "progress.json"


def read_learning_progress(topic: str) -> dict[str, Any]:
    path = learning_progress_path(topic)
    if not path.exists():
        return {"current_lesson": 0, "completed_lessons": [], "answers": {}}
    try:
        progress_data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"Lernfortschritt kann nicht gelesen werden: {path}") from exc
    if not isinstance(progress_data, dict):
        raise HTTPException(status_code=500, detail=f"Ungültiges Fortschrittsformat in {path}.")
    return progress_data


def write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def learning_source(root: Path, mode: str) -> str:
    if mode == "theory":
        return "Dies ist ein Theoriethema. Erstelle anschauliche, interaktive Lernschritte ohne vorausgesetzte Quelldateien."
    preferred_extensions = {".pde", ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".cpp", ".c", ".h", ".hpp"}
    candidates = []
    for project_root in project_roots(root):
        tree = _tree(project_root, project_root)
        for item in iter_tree_files(tree):
            source = safe_path(root, project_root.name, item["path"])
            extension = source.suffix.lower()
            priority = 0 if extension == ".pde" else 1 if extension in preferred_extensions else 2 if extension not in {".md", ".txt"} else 3
            candidates.append((priority, f"{project_root.name}/{item['path']}", source))

    snippets = []
    remaining = 4_000
    for _, label, source in sorted(candidates, key=lambda candidate: (candidate[0], candidate[1].lower())):
        if remaining <= 0 or len(snippets) >= 4:
            break
        try:
            content = source.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        excerpt = content[:remaining]
        if not excerpt.strip():
            continue
        snippets.append(f"### {label}\n```\n{excerpt}\n```")
        remaining -= len(excerpt)
    return "\n\n".join(snippets) if snippets else "Im Quellordner wurden keine lesbaren Code-Dateien gefunden."


def parse_learning_response(
    response: str,
    topic: str,
    mode: str,
    source_path: str,
    *,
    expected_lesson_count: int | None = 2,
    source_label: str = "Das lokale Modell",
    structure_fields: tuple[str, ...] = (),
) -> dict[str, Any]:
    candidate = response.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE)
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"{source_label} lieferte kein gültiges Lerninhalt-JSON. Bitte erneut generieren.",
        ) from exc
    lessons = data.get("lessons") if isinstance(data, dict) else None
    if not isinstance(lessons, list) or not lessons:
        raise HTTPException(
            status_code=502,
            detail=f"{source_label} lieferte keine Lektionen. Bitte erneut generieren.",
        )
    normalized = []
    lesson_candidates = lessons if expected_lesson_count is None else lessons[:expected_lesson_count]
    for lesson in lesson_candidates:
        if not isinstance(lesson, dict):
            continue
        title = lesson.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        steps = lesson.get("animation_steps", [])
        if not isinstance(steps, list):
            steps = []
        normalized.append({
            "title": title.strip()[:160],
            "summary": str(lesson.get("summary", ""))[:1000],
            "content": str(lesson.get("content", ""))[:10_000],
            "example": str(lesson.get("example", ""))[:6_000],
            "exercise": str(lesson.get("exercise", ""))[:4_000],
            "quiz": str(lesson.get("quiz", ""))[:2_000],
            "animation_steps": [str(step)[:300] for step in steps[:3]] if mode == "theory" else [],
            # Strukturfelder werden unverändert übernommen (nicht gekürzt), damit nichts verloren geht.
            **{field: lesson[field] for field in structure_fields if field in lesson},
        })
    if expected_lesson_count is not None and len(normalized) != expected_lesson_count:
        raise HTTPException(
            status_code=502,
            detail=f"{source_label} lieferte keinen vollständigen Kurs mit {expected_lesson_count} Lektionen.",
        )
    if not normalized:
        raise HTTPException(status_code=502, detail=f"{source_label} lieferte keine gültigen Lektionen.")
    return {
        "topic": topic,
        "mode": mode,
        "source_path": source_path,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "lessons": normalized,
    }


@app.get("/api/start-config")
def start_config() -> dict[str, Any]:
    settings = load_start_settings()
    return {
        "settings": settings,
        "source_folders": available_source_folders(),
        "topics": list_topics(),
    }


@app.get("/api/source-folders")
def source_folders() -> list[dict[str, str]]:
    return available_source_folders()


@app.put("/api/start-config")
def update_start_config(settings: StartSettings) -> dict[str, str]:
    return save_start_settings(settings)


def list_topics() -> list[dict[str, Any]]:
    if not RESULT_DIR.is_dir():
        return []
    topics = []
    for folder in sorted(RESULT_DIR.iterdir(), key=lambda item: item.name.lower()):
        content_path = folder / "learning_content.json"
        if not folder.is_dir() or folder.is_symlink() or not content_path.is_file():
            continue
        try:
            content = json.loads(content_path.read_text(encoding="utf-8"))
            progress_data = read_learning_progress(folder.name)
        except (OSError, json.JSONDecodeError, HTTPException):
            continue
        lessons = content.get("lessons", []) if isinstance(content, dict) else []
        topics.append({
            "topic": content.get("topic", folder.name),
            "mode": content.get("mode", "code"),
            "lesson_count": len(lessons),
            "completed": len(progress_data.get("completed_lessons", [])),
        })
    return topics


@app.get("/api/learning")
def get_learning(topic: str) -> dict[str, Any]:
    path = archived_learning_content_path(topic) or learning_content_path(topic)
    if path.is_symlink() or not path.is_file():
        raise HTTPException(status_code=404, detail="Für dieses Thema wurde noch kein Lerninhalt generiert.")
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"Lerninhalt kann nicht gelesen werden: {path}") from exc
    content["progress"] = read_learning_progress(topic)
    return content


@app.post("/api/learning/generate")
async def generate_learning(request: GenerateRequest) -> dict[str, Any]:
    settings = load_start_settings()
    topic = (request.topic or settings["topic"]).strip()
    if not topic:
        raise HTTPException(status_code=400, detail="Bitte gib ein Thema an.")
    if archived_learning_content_path(topic):
        return {"created": False, "content": get_learning(topic)}
    destination = learning_content_path(topic)
    if destination.is_file():
        return {"created": False, "content": get_learning(topic)}
    root = code_root()
    mode = settings["learning_mode"]
    source_path = root.relative_to(ROOT_DIR).as_posix()
    try:
        built_course = build_course(root, topic, mode, source_path=source_path)
    except (OSError, ValueError) as exc:
        logger.exception("Rule-based course generation failed for topic %s", topic)
        raise HTTPException(
            status_code=500,
            detail=f"Regelbasierte Kurserstellung fehlgeschlagen: {exc}",
        ) from exc
    content = parse_learning_response(
        json.dumps(built_course, ensure_ascii=False),
        topic,
        mode,
        source_path,
        # Jede Aufgabe ist genau eine Lektion: nichts darf beim Speichern wegfallen.
        expected_lesson_count=len(built_course.get("lessons", [])),
        source_label="Der regelbasierte Builder",
        structure_fields=LESSON_STRUCTURE_FIELDS,
    )
    content["model"] = "Regelbasiert · offline"
    inventory_hash = built_course.get("task_inventory_hash", "")
    content["task_inventory_hash"] = inventory_hash
    # Musterlösungen zuerst und getrennt vom Kurs speichern: Sie dürfen nie in
    # learning_content.json oder an der Oberfläche landen.
    write_json_atomic(assessment_specs_path(topic), {
        "topic": topic,
        "generated_at": content["generated_at"],
        "task_inventory_hash": inventory_hash,
        "specs": built_course.get("_assessment_specs", {}),
    })
    write_json_atomic(new_learning_archive_path(topic), content)
    write_json_atomic(destination, content)
    return {"created": True, "content": {**content, "progress": read_learning_progress(topic)}}


@app.put("/api/learning/progress")
@app.post("/api/learning/progress")
def update_learning_progress(request: LearningProgressRequest) -> dict[str, Any]:
    content_path = archived_learning_content_path(request.topic) or learning_content_path(request.topic)
    if not content_path.is_file():
        raise HTTPException(status_code=404, detail="Lerninhalt für dieses Thema nicht gefunden.")
    content = json.loads(content_path.read_text(encoding="utf-8"))
    lesson_count = len(content.get("lessons", []))
    if request.current_lesson >= lesson_count:
        raise HTTPException(status_code=400, detail="Ungültige Lektion.")
    completed = sorted({index for index in request.completed_lessons if 0 <= index < lesson_count})
    progress_data = read_learning_progress(request.topic)
    answers = progress_data.setdefault("answers", {})
    if request.answer.strip():
        answers[str(request.current_lesson)] = request.answer
    progress_data["current_lesson"] = request.current_lesson
    progress_data["completed_lessons"] = completed
    progress_data["last_activity"] = datetime.now().astimezone().isoformat(timespec="seconds")
    write_json_atomic(learning_progress_path(request.topic), progress_data)
    return progress_data


@app.post("/api/learning/check")
async def check_learning_answer(request: LearningAnswerRequest) -> dict[str, str]:
    path = archived_learning_content_path(request.topic) or learning_content_path(request.topic)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Lerninhalt für dieses Thema nicht gefunden.")
    content = json.loads(path.read_text(encoding="utf-8"))
    lessons = content.get("lessons", [])
    if request.lesson_index >= len(lessons):
        raise HTTPException(status_code=400, detail="Ungültige Lektion.")
    lesson = lessons[request.lesson_index]
    prompt = (
        "Du bist ein freundlicher Tutor. Beurteile die folgende Antwort auf Deutsch konstruktiv. "
        "Nenne, was richtig verstanden wurde, korrigiere Missverständnisse und gib einen konkreten Hinweis. "
        "Verrate keine Musterlösung, wenn es nicht nötig ist.\n\n"
        f"Thema: {request.topic}\nLektion: {lesson['title']}\n"
        f"Aufgabe/Frage: {lesson['exercise'] or lesson['quiz']}\n"
        f"Lerninhalt: {lesson['content']}\n"
        f"Antwort der lernenden Person: {request.answer}"
    )
    feedback, _ = await ask_local_model(prompt)
    progress_data = read_learning_progress(request.topic)
    progress_data.setdefault("answers", {})[str(request.lesson_index)] = request.answer
    progress_data.setdefault("feedback", {})[str(request.lesson_index)] = feedback
    progress_data["last_activity"] = datetime.now().astimezone().isoformat(timespec="seconds")
    write_json_atomic(learning_progress_path(request.topic), progress_data)
    return {"feedback": feedback}


def load_assessment_specs(topic: str, content: dict[str, Any]) -> dict[str, Any]:
    """Lädt die privaten Musterlösungen und prüft, dass sie zu genau diesem Kurs gehören."""
    path = assessment_specs_path(topic)
    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Für diesen Kurs sind keine Musterlösungen gespeichert. Bitte den Kurs neu generieren.",
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"Musterlösungen können nicht gelesen werden: {path}") from exc
    course_hash = content.get("task_inventory_hash")
    if not isinstance(data, dict) or not course_hash or data.get("task_inventory_hash") != course_hash:
        raise HTTPException(
            status_code=409,
            detail="Die gespeicherten Musterlösungen passen nicht zu diesem Kurs. Bitte den Kurs neu generieren.",
        )
    specs = data.get("specs")
    if not isinstance(specs, dict):
        raise HTTPException(status_code=500, detail=f"Ungültiges Format der Musterlösungen in {path}.")
    return specs


def grade_knowledge_test(
    questions: list[dict[str, Any]],
    solutions: dict[str, Any],
    answers: dict[str, str],
) -> dict[str, Any]:
    question_ids = {question.get("id") for question in questions}
    unknown = sorted(set(answers) - question_ids)
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unbekannte Frage: {', '.join(unknown)}")
    results = []
    for question in questions:
        question_id = question.get("id")
        solution = solutions.get(question_id)
        if not isinstance(solution, dict):
            raise HTTPException(
                status_code=409,
                detail="Die gespeicherten Musterlösungen passen nicht zu diesem Kurs. Bitte den Kurs neu generieren.",
            )
        option_ids = {option.get("id") for option in question.get("options", [])}
        chosen = answers.get(question_id)
        if chosen is not None and chosen not in option_ids:
            raise HTTPException(status_code=400, detail=f"Ungültige Antwort für Frage {question_id}.")
        points = solution.get("points", 1)
        max_points = points if isinstance(points, (int, float)) and not isinstance(points, bool) else 1
        correct = chosen is not None and chosen == solution.get("correct_option")
        results.append({
            "question_id": question_id,
            "chosen_option": chosen,
            "answered": chosen is not None,
            "correct": correct,
            "correct_option": solution.get("correct_option"),
            "points": max_points if correct else 0,
            "max_points": max_points,
            "feedback": str(solution.get("feedback", "")),
        })
    return {
        "score": sum(item["points"] for item in results),
        "max_score": sum(item["max_points"] for item in results),
        "results": results,
    }


SPECS_MISMATCH = "Die gespeicherten Musterlösungen passen nicht zu diesem Kurs. Bitte den Kurs neu generieren."


def load_lesson(topic: str, lesson_index: int) -> tuple[dict[str, Any], dict[str, Any]]:
    path = archived_learning_content_path(topic) or learning_content_path(topic)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Lerninhalt für dieses Thema nicht gefunden.")
    content = json.loads(path.read_text(encoding="utf-8"))
    lessons = content.get("lessons", [])
    if lesson_index >= len(lessons):
        raise HTTPException(status_code=400, detail="Ungültige Lektion.")
    return content, lessons[lesson_index]


# Ab diesem Anteil der Höchstpunktzahl gilt eine Lektion als bestanden.
PASS_RATIO = 0.6


def assessment_status(score: float, max_score: float, complete: bool) -> str:
    if not complete:
        return "incomplete"
    return "passed" if max_score and score >= PASS_RATIO * max_score else "failed"


def lesson_assessment_result(lesson: dict[str, Any], lesson_index: int, progress_data: dict[str, Any]) -> dict[str, Any]:
    """Fasst die jeweils letzten Ergebnisse von Wissenstest und Programmieraufgaben zusammen."""
    key = str(lesson_index)
    overview = lesson.get("assessment") or {}
    knowledge = progress_data.get("knowledge_tests", {}).get(key)
    knowledge_max = overview.get("knowledge_test", {}).get("max_points", 0)
    tasks = [item for item in lesson.get("programming_tasks", []) if isinstance(item, dict)]
    submissions = progress_data.get("programming_tasks", {}).get(key, {})
    done = [item["id"] for item in tasks if item.get("id") in submissions]
    knowledge_score = knowledge.get("score", 0) if isinstance(knowledge, dict) else 0
    programming_score = sum(submissions[task_id].get("score", 0) for task_id in done)
    programming_max = overview.get("programming_tasks", {}).get(
        "max_points", sum(item.get("max_points", 0) for item in tasks)
    )
    complete = isinstance(knowledge, dict) and len(done) == len(tasks)
    score = knowledge_score + programming_score
    max_score = knowledge_max + programming_max
    return {
        "knowledge_test": {
            "score": knowledge_score,
            "max_score": knowledge_max,
            "done": isinstance(knowledge, dict),
        },
        "programming_tasks": {
            "score": programming_score,
            "max_score": programming_max,
            "done": len(done),
            "total": len(tasks),
        },
        "score": score,
        "max_score": max_score,
        "complete": complete,
        "status": assessment_status(score, max_score, complete),
    }


def lesson_specs(topic: str, content: dict[str, Any], lesson: dict[str, Any]) -> dict[str, Any]:
    specs = load_assessment_specs(topic, content)
    result = specs.get(lesson["task_id"])
    if not isinstance(result, dict):
        raise HTTPException(status_code=409, detail=SPECS_MISMATCH)
    return result


def knowledge_questions(lesson: dict[str, Any]) -> list[dict[str, Any]]:
    questions = lesson.get("knowledge_test")
    if not isinstance(questions, list) or not questions or not lesson.get("task_id"):
        raise HTTPException(status_code=400, detail="Diese Lektion hat keinen Wissenstest.")
    return questions


def gradable_programming_tasks(lesson: dict[str, Any]) -> list[dict[str, Any]]:
    tasks = lesson.get("programming_tasks")
    if not isinstance(tasks, list) or not lesson.get("task_id") or not tasks or not all(
        isinstance(item, dict) and item.get("criteria") for item in tasks
    ):
        raise HTTPException(
            status_code=400,
            detail="Diese Lektion hat keine automatisch auswertbaren Programmieraufgaben. Bitte den Kurs neu generieren.",
        )
    return tasks


def evaluate_knowledge_part(
    specs: dict[str, Any], questions: list[dict[str, Any]], answers: dict[str, str]
) -> dict[str, Any]:
    solutions = specs.get("knowledge_test")
    if not isinstance(solutions, dict):
        raise HTTPException(status_code=409, detail=SPECS_MISMATCH)
    return grade_knowledge_test(questions, solutions, answers)


def evaluate_programming_part(specs: dict[str, Any], task_id: str, code: str) -> dict[str, Any]:
    spec = next(
        (
            item for item in specs.get("programming_tasks") or []
            if isinstance(item, dict) and item.get("id") == task_id
        ),
        None,
    )
    if not isinstance(spec, dict) or not isinstance(spec.get("checks"), list):
        raise HTTPException(status_code=409, detail=SPECS_MISMATCH)
    try:
        return grade_programming_submission(str(spec.get("language", "")), spec["checks"], code)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=SPECS_MISMATCH) from exc


def attempts_path(topic: str) -> Path:
    return topic_directory(topic) / "attempts.json"


def read_attempts(topic: str) -> list[dict[str, Any]]:
    path = attempts_path(topic)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"Versuchshistorie kann nicht gelesen werden: {path}") from exc
    attempts = data.get("attempts") if isinstance(data, dict) else None
    if not isinstance(attempts, list):
        raise HTTPException(status_code=500, detail=f"Ungültiges Format der Versuchshistorie in {path}.")
    return attempts


def save_attempt(
    topic: str,
    content: dict[str, Any],
    lesson_index: int,
    lesson: dict[str, Any],
    *,
    kind: str,
    submitted_at: str,
    knowledge: dict[str, Any] | None,
    programs: dict[str, dict[str, Any]],
    lesson_result: dict[str, Any],
) -> dict[str, Any]:
    """Hängt einen Versuch an die Historie an. Frühere Versuche werden nie verändert."""
    attempts = read_attempts(topic)
    score = (knowledge["score"] if knowledge else 0) + sum(item["score"] for item in programs.values())
    max_score = (knowledge["max_score"] if knowledge else 0) + sum(item["max_score"] for item in programs.values())
    attempt = {
        "attempt": 1 + sum(
            1 for item in attempts
            if item.get("lesson_index") == lesson_index and item.get("task_id") == lesson.get("task_id")
        ),
        "kind": kind,
        "submitted_at": submitted_at,
        "lesson_index": lesson_index,
        "task_id": lesson.get("task_id"),
        "lesson_title": lesson.get("title", ""),
        "task_inventory_hash": content.get("task_inventory_hash", ""),
        "knowledge_test": knowledge,
        "programming_tasks": programs,
        "score": score,
        "max_score": max_score,
        # Eine gemeinsame Abgabe wird für sich bewertet; Einzelabgaben sind Teilabgaben.
        "status": assessment_status(score, max_score, True) if kind == "lesson" else "partial",
        "lesson_status": lesson_result["status"],
    }
    attempts.append(attempt)
    write_json_atomic(attempts_path(topic), {"topic": topic, "attempts": attempts})
    return attempt


def store_latest_results(
    progress_data: dict[str, Any],
    lesson_index: int,
    knowledge: dict[str, Any] | None,
    programs: dict[str, dict[str, Any]],
    checked_at: str,
) -> None:
    key = str(lesson_index)
    if knowledge is not None:
        progress_data.setdefault("knowledge_tests", {})[key] = {**knowledge, "checked_at": checked_at}
    for task_id, result in programs.items():
        progress_data.setdefault("programming_tasks", {}).setdefault(key, {})[task_id] = {
            **result, "checked_at": checked_at,
        }
    progress_data["last_activity"] = checked_at


def finish_submission(
    request_topic: str,
    content: dict[str, Any],
    lesson_index: int,
    lesson: dict[str, Any],
    *,
    kind: str,
    knowledge: dict[str, Any] | None,
    programs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
    progress_data = read_learning_progress(request_topic)
    store_latest_results(progress_data, lesson_index, knowledge, programs, checked_at)
    lesson_result = lesson_assessment_result(lesson, lesson_index, progress_data)
    attempt = save_attempt(
        request_topic, content, lesson_index, lesson,
        kind=kind, submitted_at=checked_at, knowledge=knowledge, programs=programs,
        lesson_result=lesson_result,
    )
    write_json_atomic(learning_progress_path(request_topic), progress_data)
    return {"checked_at": checked_at, "attempt": attempt, "lesson_result": lesson_result}


@app.post("/api/learning/knowledge-test")
def check_knowledge_test(request: KnowledgeTestRequest) -> dict[str, Any]:
    content, lesson = load_lesson(request.topic, request.lesson_index)
    questions = knowledge_questions(lesson)
    specs = lesson_specs(request.topic, content, lesson)
    evaluation = evaluate_knowledge_part(specs, questions, request.answers)
    knowledge = {"answers": request.answers, **evaluation}
    finished = finish_submission(
        request.topic, content, request.lesson_index, lesson,
        kind="knowledge_test", knowledge=knowledge, programs={},
    )
    return {**evaluation, **finished}


@app.post("/api/learning/programming-task")
def check_programming_task(request: ProgrammingTaskRequest) -> dict[str, Any]:
    """Wertet eine Programmieraufgabe automatisch aus. Der Code wird dabei nicht ausgeführt."""
    content, lesson = load_lesson(request.topic, request.lesson_index)
    tasks = gradable_programming_tasks(lesson)
    if not any(item.get("id") == request.task_id for item in tasks):
        raise HTTPException(status_code=400, detail=f"Unbekannte Programmieraufgabe: {request.task_id}")
    specs = lesson_specs(request.topic, content, lesson)
    evaluation = evaluate_programming_part(specs, request.task_id, request.code)
    finished = finish_submission(
        request.topic, content, request.lesson_index, lesson,
        kind="programming_task", knowledge=None,
        programs={request.task_id: {"code": request.code, **evaluation}},
    )
    return {**evaluation, **finished}


@app.post("/api/learning/submission")
def submit_lesson(request: LessonSubmissionRequest) -> dict[str, Any]:
    """Gemeinsame Lektionsabgabe: Wissenstest und alle Programmieraufgaben in einem Versuch."""
    content, lesson = load_lesson(request.topic, request.lesson_index)
    questions = knowledge_questions(lesson)
    tasks = gradable_programming_tasks(lesson)
    task_ids = [item["id"] for item in tasks]
    unknown = sorted(set(request.programs) - set(task_ids))
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unbekannte Programmieraufgabe: {', '.join(unknown)}")
    missing_answers = [question["id"] for question in questions if question.get("id") not in request.answers]
    if missing_answers:
        raise HTTPException(status_code=400, detail="Bitte beantworte für die Abgabe alle Fragen des Wissenstests.")
    missing_code = [task_id for task_id in task_ids if not request.programs.get(task_id, "").strip()]
    if missing_code:
        raise HTTPException(status_code=400, detail="Bitte gib für die Abgabe zu jeder Programmieraufgabe Code ab.")
    specs = lesson_specs(request.topic, content, lesson)
    knowledge = {"answers": request.answers, **evaluate_knowledge_part(specs, questions, request.answers)}
    programs = {
        task_id: {"code": request.programs[task_id], **evaluate_programming_part(specs, task_id, request.programs[task_id])}
        for task_id in task_ids
    }
    finished = finish_submission(
        request.topic, content, request.lesson_index, lesson,
        kind="lesson", knowledge=knowledge, programs=programs,
    )
    return {"knowledge_test": knowledge, "programming_tasks": programs, **finished}


@app.get("/api/learning/attempts")
def lesson_attempts(topic: str, lesson_index: int | None = None) -> dict[str, Any]:
    attempts = read_attempts(topic)
    if lesson_index is not None:
        attempts = [item for item in attempts if item.get("lesson_index") == lesson_index]
    return {"topic": topic, "pass_ratio": PASS_RATIO, "attempts": attempts}


@app.post("/api/session/close")
def close_session(request: CloseRequest) -> dict[str, bool]:
    global session_close_requested
    session_close_requested = True
    return {"closed": True, "saved": request.save_progress}


@app.get("/api/session/status")
def session_status() -> dict[str, bool]:
    return {"close_requested": session_close_requested}


@app.get("/api/file")
def file_content(project: str, path: str) -> dict[str, str]:
    return get_file_entry(project, path)


@app.get("/api/progress")
def progress(project: str, path: str | None = None, topic: str | None = None) -> dict[str, Any]:
    data = read_progress(project, topic)
    if path is not None:
        return data.get("files", {}).get(path, {"status": "offen"})
    return data


@app.put("/api/status")
def update_status(request: StatusRequest) -> dict[str, str]:
    if request.status not in {"offen", "in_arbeit", "abgeschlossen"}:
        raise HTTPException(status_code=400, detail="Ungültiger Lernstatus.")
    get_file_entry(request.project, request.path)
    data = read_progress(request.project, request.topic)
    entry = data.setdefault("files", {}).setdefault(request.path, {})
    entry["status"] = request.status
    entry["last_activity"] = datetime.now().astimezone().isoformat(timespec="seconds")
    write_progress(request.project, data, request.topic)
    return {"status": request.status}


@app.post("/api/run")
def run_code(request: RunRequest) -> dict[str, Any]:
    language = request.language.lower().lstrip(".")
    commands = {
        "py": [sys.executable],
        "python": [sys.executable],
        "js": [shutil.which("node") or ""],
        "javascript": [shutil.which("node") or ""],
    }
    if language not in commands:
        return {"supported": False, "stdout": "", "stderr": "", "exit_code": None,
                "message": "Für diese Sprache ist kein lokaler Interpreter eingerichtet. Nutze die KI-Simulation."}
    command = commands[language]
    if not command[0]:
        return {"supported": False, "stdout": "", "stderr": "", "exit_code": None,
                "message": "Node.js wurde nicht gefunden. Bitte installiere Node.js oder nutze die KI-Simulation."}
    extension = ".py" if language in {"py", "python"} else ".js"
    with tempfile.TemporaryDirectory(prefix="code-lern-") as temp_dir:
        source = Path(temp_dir) / f"challenge{extension}"
        source.write_text(request.code, encoding="utf-8")
        try:
            completed = subprocess.run(
                [*command, str(source)],
                cwd=temp_dir,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return {
                "supported": True,
                "stdout": completed.stdout[-20_000:],
                "stderr": completed.stderr[-20_000:],
                "exit_code": completed.returncode,
                "message": "",
            }
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = exc.stderr.decode(errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return {
                "supported": True,
                "stdout": stdout[-20_000:],
                "stderr": (stderr + "\nAusführung nach 5 Sekunden abgebrochen.")[-20_000:],
                "exit_code": -1,
                "message": "Zeitlimit überschritten.",
            }
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Code konnte nicht gestartet werden: {exc}") from exc


async def available_model() -> str:
    configured = load_config()["ollama_model"]
    async with httpx.AsyncClient(timeout=3) as client:
        response = await client.get(f"{OLLAMA_URL}/api/tags")
        response.raise_for_status()
    models = response.json().get("models", [])
    names = [model.get("name", "") for model in models if model.get("name")]
    if not names:
        raise HTTPException(
            status_code=503,
            detail="Kein Ollama-Modell gefunden. Bitte Ollama lokal starten und ein Modell herunterladen.",
        )
    if configured in names:
        return configured
    matching = next((name for name in names if name.split(":")[0] == configured.split(":")[0]), None)
    return matching or names[0]


def response_text(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    message = choices[0].get("message")
    if not isinstance(message, dict):
        return ""
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "".join(
            item.get("text", "") for item in content
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        ).strip()
    return ""


async def ask_ollama(prompt: str, max_tokens: int = 900) -> tuple[str, str]:
    started = time.perf_counter()
    model = await available_model()
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=3)) as client:
        response = await client.post(
            f"{OLLAMA_URL}/api/generate",
            json={
                "model": model,
                "prompt": prompt,
                "stream": False,
                "options": {"num_predict": max_tokens},
            },
        )
        response.raise_for_status()
    result = response.json()
    answer = result.get("response") if isinstance(result, dict) else None
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Ollama returned an empty response.")
    logger.info(
        "Ollama generation metrics: prompt_eval_count=%s, prompt_eval_duration_s=%s, "
        "eval_count=%s, eval_duration_s=%s, wall_duration_s=%.3f",
        result.get("prompt_eval_count"),
        result.get("prompt_eval_duration") / 1_000_000_000
        if isinstance(result.get("prompt_eval_duration"), (int, float)) else None,
        result.get("eval_count"),
        result.get("eval_duration") / 1_000_000_000
        if isinstance(result.get("eval_duration"), (int, float)) else None,
        time.perf_counter() - started,
    )
    return answer.strip(), f"Ollama · {model}"


async def ask_openai_compatible(
    prompt: str,
    provider: str,
    base_url: str,
    max_tokens: int = 900,
) -> tuple[str, str]:
    async with httpx.AsyncClient(timeout=httpx.Timeout(600, connect=3)) as client:
        models_response = await client.get(f"{base_url}/models")
        models_response.raise_for_status()
        models_data = models_response.json()
        models = models_data.get("data", []) if isinstance(models_data, dict) else []
        model = next(
            (item.get("id") for item in models if isinstance(item, dict) and isinstance(item.get("id"), str)),
            None,
        )
        if not model:
            raise ValueError(f"{provider} reported no available models.")
        response = await client.post(
            f"{base_url}/chat/completions",
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "max_tokens": max_tokens,
            },
        )
        response.raise_for_status()
    answer = response_text(response.json())
    if not answer:
        raise ValueError(f"{provider} returned an empty response.")
    return answer, f"{provider} · {model}"


def reserve_gemini_request() -> int | None:
    today = datetime.now().astimezone().date().isoformat()
    with GEMINI_USAGE_LOCK:
        if GEMINI_USAGE_PATH.is_file():
            try:
                usage = json.loads(GEMINI_USAGE_PATH.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise HTTPException(status_code=500, detail="Gemini-Tageslimit kann nicht gelesen werden.") from exc
            if (
                not isinstance(usage, dict)
                or not isinstance(usage.get("date"), str)
                or not isinstance(usage.get("requests"), int)
                or isinstance(usage.get("requests"), bool)
                or usage["requests"] < 0
            ):
                raise HTTPException(status_code=500, detail="Gemini-Tageslimit hat ein ungültiges Format.")
        else:
            usage = {"date": today, "requests": 0}

        used = usage["requests"] if usage["date"] == today else 0
        if used >= GEMINI_DAILY_REQUEST_LIMIT:
            return None

        used += 1
        write_json_atomic(GEMINI_USAGE_PATH, {"date": today, "requests": used})
        return used


async def ask_gemini(prompt: str, api_key: str, max_tokens: int, request_number: int) -> tuple[str, str]:
    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=5)) as client:
        response = await client.post(
            GEMINI_API_URL,
            headers={"x-goog-api-key": api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "maxOutputTokens": max_tokens,
                    "responseMimeType": "application/json",
                },
            },
        )
        response.raise_for_status()
    data = response.json()
    candidates = data.get("candidates", []) if isinstance(data, dict) else []
    if not candidates or not isinstance(candidates[0], dict):
        raise ValueError("Gemini returned no response candidate.")
    content = candidates[0].get("content", {})
    parts = content.get("parts", []) if isinstance(content, dict) else []
    answer = "".join(
        part["text"] for part in parts
        if isinstance(part, dict) and isinstance(part.get("text"), str)
    ).strip()
    if not answer:
        raise ValueError("Gemini returned an empty response.")
    return answer, f"Gemini Free · {request_number}/{GEMINI_DAILY_REQUEST_LIMIT} heute"


async def ask_local_model(
    prompt: str,
    max_tokens: int = 900,
    allow_gemini: bool = True,
) -> tuple[str, str]:
    failures = []
    providers = [
        ("Ollama", ask_ollama, (prompt, max_tokens)),
        *(
            (name, ask_openai_compatible, (prompt, name, base_url, max_tokens))
            for name, base_url in LOCAL_OPENAI_PROVIDERS
        ),
    ]
    if allow_gemini:
        gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
        gemini_free_tier_confirmed = (
            os.environ.get("GEMINI_FREE_TIER_CONFIRMED", "").strip().lower()
            == GEMINI_FREE_TIER_CONFIRMATION
        )
        if gemini_key and gemini_free_tier_confirmed:
            request_number = reserve_gemini_request()
            if request_number is None:
                failures.append(f"Gemini: Tageslimit von {GEMINI_DAILY_REQUEST_LIMIT} Anfragen erreicht")
            else:
                providers.insert(0, ("Gemini Free", ask_gemini, (prompt, gemini_key, max_tokens, request_number)))
        elif gemini_key:
            failures.append("Gemini: nicht freigegeben; GEMINI_FREE_TIER_CONFIRMED=yes fehlt")

    for name, request, arguments in providers:
        try:
            return await request(*arguments)
        except httpx.RequestError as exc:
            failures.append(f"{name}: {exc.__class__.__name__}")
        except httpx.HTTPStatusError as exc:
            failures.append(f"{name}: HTTP {exc.response.status_code}")
        except HTTPException as exc:
            failures.append(f"{name}: {exc.detail}")
        except ValueError as exc:
            failures.append(f"{name}: {exc}")

    details = "; ".join(failures)
    raise HTTPException(
        status_code=503,
        detail=(
            "Kein kostenloser KI-Anbieter erreichbar. Starte Ollama mit einem installierten Modell "
            "oder öffne LM Studio, Jan oder llama.cpp mit aktiviertem lokalen API-Server. "
            f"Geprüfte lokale Anbieter: {details}"
        ),
    )


@app.post("/api/tutor")
async def tutor(request: TutorRequest) -> dict[str, str]:
    file_data = get_file_entry(request.project, request.path)
    mode_prompts = {
        "explain": "Erkläre Zweck, Datenfluss, Funktionen/Blöcke und wichtige Konzepte dieser Datei übersichtlich und sprachunabhängig.",
        "questions": "Erstelle 3 bis 5 gezielte Verständnisfragen zu Logik, Edge-Cases und Designentscheidungen. Verrate keine Antworten.",
        "challenge": "Erstelle eine kleine konkrete Code-Challenge passend zur Datei. Beschreibe Ziel, klare Ein-/Ausgaben und Akzeptanzkriterien, aber keine Lösung.",
        "review": "Bewerte konstruktiv die eingereichte Lösung. Berücksichtige den echten lokalen Tester-Output. Nenne Stärken, Fehler und konkrete Hinweise.",
        "chat": "Beantworte die Rückfrage anhand der Datei. Falls der Lernende eine eigene Quiz-Antwort oder Erklärung einreicht, bewerte sie konstruktiv, erkläre Missverständnisse und stelle bei Bedarf eine gezielte Folgefrage.",
        "simulate": "Simuliere den eingereichten Code gedanklich als Dry-Run. Gehe die wesentlichen Schritte und erwarteten Ausgaben durch und weise klar darauf hin, dass dies keine echte Ausführung ist.",
    }
    if request.mode not in mode_prompts:
        raise HTTPException(status_code=400, detail="Unbekannter Tutor-Modus.")
    prompt = (
        "Du bist ein geduldiger, sprachagnostischer Programmier-Tutor. Antworte auf Deutsch. "
        "Beziehe dich nur auf den gegebenen Kontext und kennzeichne Annahmen.\n\n"
        f"Aufgabe: {mode_prompts[request.mode]}\n"
        f"Projektdatei: {request.path}\n\n"
        f"Originalcode:\n```\n{file_data['content'][:30_000]}\n```\n"
    )
    if request.message:
        prompt += f"\nEingabe des Lernenden:\n{request.message[:20_000]}\n"
    if request.code:
        prompt += f"\nEingereichter Lösungscode:\n```\n{request.code[:30_000]}\n```\n"
    if request.terminal_output:
        prompt += f"\nEchter lokaler Tester-Output:\n```\n{request.terminal_output[:20_000]}\n```\n"
    answer, model = await ask_local_model(prompt)

    data = read_progress(request.project, request.topic)
    entry = data.setdefault("files", {}).setdefault(request.path, {})
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    entry["last_activity"] = now
    entry["last_result"] = {"mode": request.mode, "content": answer, "timestamp": now}
    if request.code:
        entry["challenge_code"] = request.code
    if request.terminal_output:
        entry["last_test"] = {"output": request.terminal_output, "timestamp": now}
    history = entry.setdefault("qa_history", [])
    if request.mode in {"chat", "review"}:
        history.append({
            "mode": request.mode,
            "question": request.message or "Lösung zur Prüfung eingereicht",
            "answer": answer,
            "timestamp": now,
        })
        del history[:-100]
    write_progress(request.project, data, request.topic)
    return {"answer": answer, "mode": request.mode, "model": model}


@app.post("/api/test-result")
def save_test_result(request: TutorRequest) -> dict[str, str]:
    get_file_entry(request.project, request.path)
    data = read_progress(request.project, request.topic)
    entry = data.setdefault("files", {}).setdefault(request.path, {})
    now = datetime.now().astimezone().isoformat(timespec="seconds")
    entry["last_activity"] = now
    entry["challenge_code"] = request.code
    entry["last_test"] = {"output": request.terminal_output, "timestamp": now}
    write_progress(request.project, data, request.topic)
    return {"saved": "true"}


@app.post("/api/notes")
def save_note(request: NoteRequest) -> dict[str, str]:
    file_data = get_file_entry(request.project, request.path)
    source_path = safe_path(code_root(), request.project, request.path)
    relative = Path(request.path)
    note_dir = ROOT_DIR / "Markiert" / request.project / relative.parent
    note_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().astimezone().strftime("%Y-%m-%d_%H-%M-%S")
    destination = note_dir / f"{source_path.stem}_{timestamp}.md"
    if not destination.resolve().is_relative_to((ROOT_DIR / "Markiert").resolve()):
        raise HTTPException(status_code=400, detail="Ungültiger Notizpfad.")
    language = file_data["extension"].lstrip(".") or "text"
    selected = request.selected_code.strip() or "Keine Auswahl – Notiz zur gesamten Datei."
    markdown = (
        f"# Notiz zu `{request.path}`\n\n"
        f"- **Projekt:** {request.project}\n"
        f"- **Zeitstempel:** {datetime.now().astimezone().isoformat(timespec='seconds')}\n\n"
        f"## Markierter Code\n\n```{language}\n{selected}\n```\n\n"
        f"## Kommentar\n\n{request.comment.strip()}\n"
    )
    destination.write_text(markdown, encoding="utf-8")
    return {"filename": destination.name}


@app.get("/api/notes")
def list_notes(project: str, path: str) -> list[dict[str, str]]:
    safe_path(code_root(), project, path)
    relative = Path(path)
    note_dir = ROOT_DIR / "Markiert" / project / relative.parent
    prefix = f"{relative.stem}_"
    if not note_dir.is_dir():
        return []
    notes = []
    for note in sorted(note_dir.glob(f"{prefix}*.md"), reverse=True):
        try:
            notes.append({"filename": note.name, "content": note.read_text(encoding="utf-8")})
        except OSError:
            continue
    return notes


@app.get("/")
def index() -> FileResponse:
    return FileResponse(APP_DIR / "index.html")


@app.get("/logo")
def logo() -> FileResponse:
    if not LOGO_PATH.is_file():
        raise HTTPException(status_code=404, detail=f"Logo nicht gefunden: {LOGO_PATH}")
    return FileResponse(LOGO_PATH, media_type="image/jpeg")


@app.get("/style.css")
def stylesheet() -> FileResponse:
    return FileResponse(APP_DIR / "style.css", media_type="text/css")


@app.get("/app.js")
def frontend_script() -> FileResponse:
    return FileResponse(APP_DIR / "app.js", media_type="text/javascript")


@app.get("/learning.js")
def learning_script() -> FileResponse:
    return FileResponse(APP_DIR / "learning.js", media_type="text/javascript")
