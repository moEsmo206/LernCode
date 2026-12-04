import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from App import main


class CourseGenerationPerformanceTests(unittest.IsolatedAsyncioTestCase):
    def test_code_source_prefers_processing_and_caps_files_and_characters(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            sketches = root / "Sketches"
            docs = root / "Docs"
            sketches.mkdir()
            docs.mkdir()
            for index in range(5):
                (sketches / f"sketch_{index}.pde").write_text(
                    f"// sketch {index}\n" + "x" * 1190,
                    encoding="utf-8",
                )
            (docs / "README.md").write_text("unnecessary documentation " * 1000, encoding="utf-8")

            source = main.learning_source(root, "code")
            blocks = source.split("\n\n")
            source_chars = sum(
                len(block.split("```\n", 1)[1].rsplit("\n```", 1)[0])
                for block in blocks
            )

            self.assertEqual(len(blocks), 4)
            self.assertTrue(all(".pde" in block.splitlines()[0] for block in blocks))
            self.assertNotIn("README.md", source)
            self.assertLessEqual(source_chars, 4_000)

    async def test_generation_uses_builder_and_preserves_progress(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            project_root = Path(temporary_directory) / "Code" / "creative-coding-master"
            sketches = project_root / "Sketches"
            docs = project_root / "Docs"
            sketches.mkdir(parents=True)
            docs.mkdir()
            (sketches / "lesson.pde").write_text("void draw() {}", encoding="utf-8")
            (docs / "README.md").write_text("large unrelated documentation", encoding="utf-8")
            root = project_root.parent.parent
            result_dir = root / "Result"
            previous_progress = {
                "current_lesson": 0,
                "completed_lessons": [],
                "answers": {"0": "Vorhandene Antwort"},
                "feedback": {"0": "Vorhandenes Feedback"},
                "last_activity": "2026-12-03T10:00:00+01:00",
            }
            builder_call = Mock(wraps=main.build_course)
            model_call = AsyncMock(side_effect=AssertionError("Kursgenerierung darf kein Modell aufrufen."))
            learning_source_call = Mock(side_effect=AssertionError("Legacy-Quellprompt darf nicht verwendet werden."))

            with (
                patch.object(main, "ROOT_DIR", root),
                patch.object(main, "RESULT_DIR", result_dir),
                patch.object(main, "code_root", return_value=project_root),
                patch.object(
                    main,
                    "load_start_settings",
                    return_value={
                        "source_path": "Code/creative-coding-master",
                        "topic": "Creative",
                        "learning_mode": "code",
                    },
                ),
                patch.object(main, "build_course", builder_call),
                patch.object(main, "ask_local_model", model_call),
                patch.object(main, "learning_source", learning_source_call),
            ):
                main.write_json_atomic(main.learning_progress_path("Creative"), previous_progress)
                previous_progress_bytes = main.learning_progress_path("Creative").read_bytes()
                response = await main.generate_learning(main.GenerateRequest(topic="Creative"))

                self.assertTrue(response["created"])
                content = response["content"]
                self.assertEqual(len(content["lessons"]), 1)
                self.assertEqual(content["lessons"][0]["title"], "creative-coding-master")
                self.assertIn("void draw() {}", content["lessons"][0]["example"])
                saved_lesson = content["lessons"][0]
                self.assertEqual(
                    set(saved_lesson),
                    {
                        "title", "summary", "content", "example", "exercise", "quiz", "animation_steps",
                        "task_id", "order", "statement", "code_context", "knowledge_test", "programming_tasks",
                        "assessment",
                    },
                )
                self.assertEqual(saved_lesson["order"], 1)
                self.assertEqual(saved_lesson["code_context"][0]["content"], "void draw() {}")
                self.assertTrue(saved_lesson["knowledge_test"])
                self.assertTrue(saved_lesson["programming_tasks"])
                saved_text = (result_dir / "Creative" / "learning_content.json").read_text(encoding="utf-8")
                self.assertNotIn("_assessment_specs", saved_text)
                self.assertNotIn("correct_option", saved_text)

                specs_path = root / "Musterloesungen" / "Creative" / "assessment_specs.json"
                self.assertTrue(specs_path.is_file())
                stored_specs = json.loads(specs_path.read_text(encoding="utf-8"))
                self.assertEqual(stored_specs["task_inventory_hash"], content["task_inventory_hash"])
                self.assertRegex(content["task_inventory_hash"], r"^[0-9a-f]{64}$")
                lesson_specs = stored_specs["specs"][saved_lesson["task_id"]]
                self.assertEqual(
                    set(lesson_specs["knowledge_test"]),
                    {question["id"] for question in saved_lesson["knowledge_test"]},
                )
                for question in saved_lesson["knowledge_test"]:
                    self.assertIn(
                        lesson_specs["knowledge_test"][question["id"]]["correct_option"],
                        {option["id"] for option in question["options"]},
                    )
                self.assertEqual(content["lessons"][0]["animation_steps"], [])
                self.assertEqual(content["model"], "Regelbasiert · offline")
                self.assertEqual(content["progress"], previous_progress)
                builder_call.assert_called_once_with(
                    project_root,
                    "Creative",
                    "code",
                    source_path="Code/creative-coding-master",
                )
                model_call.assert_not_awaited()
                learning_source_call.assert_not_called()

                archive_root = root / "lerninhaltGen"
                archives = list(archive_root.glob("*/learning_content.json"))
                result_content = result_dir / "Creative" / "learning_content.json"
                self.assertEqual(len(archives), 1)
                self.assertTrue(result_content.is_file())
                self.assertEqual(json.loads(archives[0].read_text(encoding="utf-8")), json.loads(result_content.read_text(encoding="utf-8")))
                self.assertEqual(
                    main.learning_progress_path("Creative").read_bytes(),
                    previous_progress_bytes,
                )

                progress = main.update_learning_progress(main.LearningProgressRequest(
                    topic="Creative",
                    current_lesson=0,
                    completed_lessons=[0],
                    answer="Die Zeichenfunktion zeichnet.",
                ))
                self.assertEqual(progress["completed_lessons"], [0])
                self.assertEqual(progress["answers"]["0"], "Die Zeichenfunktion zeichnet.")
                self.assertEqual(progress["feedback"]["0"], "Vorhandenes Feedback")
                self.assertEqual(main.get_learning("Creative")["progress"]["current_lesson"], 0)
                self.assertEqual(
                    main.learning_progress_path("Creative").read_text(encoding="utf-8").count("Die Zeichenfunktion"),
                    1,
                )

    async def test_archived_course_is_loaded_from_cache_without_builder_or_model(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            project_root = root / "Code" / "creative-coding-master"
            project_root.mkdir(parents=True)
            result_dir = root / "Result"
            cached = {
                "topic": "Creative",
                "mode": "code",
                "source_path": "Code/creative-coding-master",
                "generated_at": "2026-12-03T10:00:00+01:00",
                "lessons": [{
                    "title": "Gecachte Lektion",
                    "summary": "Vorhandene Zusammenfassung.",
                    "content": "Vorhandener Inhalt.",
                    "example": "void draw() {}",
                    "exercise": "Vorhandene Übung.",
                    "quiz": "Vorhandene Frage?",
                    "animation_steps": [],
                }],
            }
            archive = root / "lerninhaltGen" / "creative_Creative_2026-12-03" / "learning_content.json"
            main.write_json_atomic(archive, cached)
            builder_call = Mock(side_effect=AssertionError("Cache-Treffer darf den Builder nicht aufrufen."))
            model_call = AsyncMock(side_effect=AssertionError("Cache-Treffer darf kein Modell aufrufen."))

            with (
                patch.object(main, "ROOT_DIR", root),
                patch.object(main, "RESULT_DIR", result_dir),
                patch.object(main, "code_root", return_value=project_root),
                patch.object(
                    main,
                    "load_start_settings",
                    return_value={"topic": "Creative", "learning_mode": "code"},
                ),
                patch.object(main, "build_course", builder_call),
                patch.object(main, "ask_local_model", model_call),
            ):
                response = await main.generate_learning(main.GenerateRequest(topic="Creative"))

            self.assertFalse(response["created"])
            self.assertEqual(response["content"]["lessons"], cached["lessons"])
            self.assertEqual(response["content"]["progress"]["current_lesson"], 0)
            builder_call.assert_not_called()
            model_call.assert_not_awaited()

    async def test_result_compatibility_copy_is_loaded_from_cache(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            project_root = root / "Code" / "creative-coding-master"
            project_root.mkdir(parents=True)
            result_dir = root / "Result"
            cached = {
                "topic": "Creative",
                "mode": "code",
                "source_path": "Code/creative-coding-master",
                "generated_at": "2026-12-03T10:00:00+01:00",
                "lessons": [{
                    "title": "Kompatible Lektion",
                    "summary": "Gespeicherte Zusammenfassung.",
                    "content": "Gespeicherter Inhalt.",
                    "example": "void setup() {}",
                    "exercise": "Gespeicherte Übung.",
                    "quiz": "Gespeicherte Frage?",
                    "animation_steps": [],
                }],
            }
            main.write_json_atomic(result_dir / "Creative" / "learning_content.json", cached)
            builder_call = Mock(side_effect=AssertionError("Result-Cache darf den Builder nicht aufrufen."))
            model_call = AsyncMock(side_effect=AssertionError("Result-Cache darf kein Modell aufrufen."))

            with (
                patch.object(main, "ROOT_DIR", root),
                patch.object(main, "RESULT_DIR", result_dir),
                patch.object(main, "code_root", return_value=project_root),
                patch.object(
                    main,
                    "load_start_settings",
                    return_value={"topic": "Creative", "learning_mode": "code"},
                ),
                patch.object(main, "build_course", builder_call),
                patch.object(main, "ask_local_model", model_call),
            ):
                response = await main.generate_learning(main.GenerateRequest(topic="Creative"))

            self.assertFalse(response["created"])
            self.assertEqual(response["content"]["lessons"], cached["lessons"])
            builder_call.assert_not_called()
            model_call.assert_not_awaited()

    async def test_builder_failure_returns_clear_error_without_writing_course(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            project_root = root / "Code" / "creative-coding-master"
            project_root.mkdir(parents=True)
            result_dir = root / "Result"
            builder_call = Mock(side_effect=ValueError("invalid test source"))
            model_call = AsyncMock(side_effect=AssertionError("Fehlerpfad darf kein Modell aufrufen."))

            with (
                patch.object(main, "ROOT_DIR", root),
                patch.object(main, "RESULT_DIR", result_dir),
                patch.object(main, "code_root", return_value=project_root),
                patch.object(
                    main,
                    "load_start_settings",
                    return_value={"topic": "Creative", "learning_mode": "code"},
                ),
                patch.object(main, "build_course", builder_call),
                patch.object(main, "ask_local_model", model_call),
                self.assertLogs(main.logger, level="ERROR"),
            ):
                with self.assertRaises(main.HTTPException) as raised:
                    await main.generate_learning(main.GenerateRequest(topic="Creative"))

            self.assertEqual(raised.exception.status_code, 500)
            self.assertIn("invalid test source", raised.exception.detail)
            self.assertFalse((result_dir / "Creative" / "learning_content.json").exists())
            self.assertFalse((root / "lerninhaltGen").exists())
            self.assertFalse((root / "Musterloesungen").exists())
            builder_call.assert_called_once()
            model_call.assert_not_awaited()

    async def test_all_thirty_builder_lessons_are_saved_and_none_is_dropped_silently(self):
        def lesson(title):
            return {
                "title": title, "summary": "s", "content": "c", "example": "e",
                "exercise": "x", "quiz": "q", "animation_steps": [],
            }

        complete = {"lessons": [lesson(f"Aufgabe{index:02d}") for index in range(1, 31)]}
        broken = {"lessons": complete["lessons"][:29] + [lesson("   ")]}

        for built, should_fail in ((complete, False), (broken, True)):
            with self.subTest(should_fail=should_fail), tempfile.TemporaryDirectory() as temporary_directory:
                root = Path(temporary_directory)
                project_root = root / "Code" / "creative-coding-master"
                project_root.mkdir(parents=True)
                result_dir = root / "Result"
                with (
                    patch.object(main, "ROOT_DIR", root),
                    patch.object(main, "RESULT_DIR", result_dir),
                    patch.object(main, "code_root", return_value=project_root),
                    patch.object(
                        main,
                        "load_start_settings",
                        return_value={"topic": "Creative", "learning_mode": "code"},
                    ),
                    patch.object(main, "build_course", Mock(return_value=built)),
                ):
                    if should_fail:
                        with self.assertRaises(main.HTTPException) as raised:
                            await main.generate_learning(main.GenerateRequest(topic="Creative"))
                        self.assertIn("30 Lektionen", raised.exception.detail)
                        self.assertFalse((result_dir / "Creative" / "learning_content.json").exists())
                    else:
                        response = await main.generate_learning(main.GenerateRequest(topic="Creative"))
                        titles = [item["title"] for item in response["content"]["lessons"]]
                        self.assertEqual(titles, [f"Aufgabe{index:02d}" for index in range(1, 31)])


    async def test_thirty_real_tasks_end_up_as_thirty_saved_lessons(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            project_root = root / "Code" / "kurs"
            for index in range(1, 31):
                task = project_root / "Aufgaben" / f"Aufgabe{index:02d}"
                task.mkdir(parents=True)
                (task / "README.md").write_text(f"Aufgabe {index}", encoding="utf-8")
                (task / "main.py").write_text(f"value = {index}\n", encoding="utf-8")
            result_dir = root / "Result"
            with (
                patch.object(main, "ROOT_DIR", root),
                patch.object(main, "RESULT_DIR", result_dir),
                patch.object(main, "code_root", return_value=project_root),
                patch.object(
                    main,
                    "load_start_settings",
                    return_value={"topic": "Dreissig", "learning_mode": "code"},
                ),
            ):
                response = await main.generate_learning(main.GenerateRequest(topic="Dreissig"))
                reloaded = main.get_learning("Dreissig")

            expected_titles = [f"Aufgabe{index:02d}" for index in range(1, 31)]
            for content in (response["content"], reloaded):
                lessons = content["lessons"]
                self.assertEqual([lesson["title"] for lesson in lessons], expected_titles)
                self.assertEqual([lesson["order"] for lesson in lessons], list(range(1, 31)))
                self.assertEqual(len({lesson["task_id"] for lesson in lessons}), 30)

            saved = json.loads((result_dir / "Dreissig" / "learning_content.json").read_text(encoding="utf-8"))
            archives = list((root / "lerninhaltGen").glob("*/learning_content.json"))
            self.assertEqual(len(archives), 1)
            self.assertEqual(json.loads(archives[0].read_text(encoding="utf-8")), saved)
            self.assertEqual(len(saved["lessons"]), 30)
            for index, lesson in enumerate(saved["lessons"], start=1):
                self.assertEqual(lesson["statement"]["text"], f"Aufgabe {index}")
                self.assertEqual(lesson["code_context"][0]["content"], f"value = {index}\n")

            specs = json.loads(
                (root / "Musterloesungen" / "Dreissig" / "assessment_specs.json").read_text(encoding="utf-8")
            )["specs"]
            self.assertEqual(list(specs), [lesson["task_id"] for lesson in saved["lessons"]])

if __name__ == "__main__":
    unittest.main()
