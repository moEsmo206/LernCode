import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from App import main

PYTHON_TASK = "def total(values):\n    result = 0\n    for value in values:\n        result += value\n    return result\n"
GOOD_CODE = {
    "practice-1": "def f(values):\n    for v in values:\n        print(v)\n",
    "practice-2": "def f(values):\n    if not values:\n        return 0\n    for v in values:\n        print(v)\n",
}


class LessonSubmissionTests(unittest.IsolatedAsyncioTestCase):
    """Gemeinsame Abgabe von Wissenstest und Programmieraufgaben mit Versuchshistorie."""

    async def asyncSetUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.project_root = self.root / "Code" / "kurs"
        for name in ("Aufgabe1", "Aufgabe2"):
            (self.project_root / name).mkdir(parents=True)
            (self.project_root / name / "summe.py").write_text(PYTHON_TASK, encoding="utf-8")
        self.patches = [
            patch.object(main, "ROOT_DIR", self.root),
            patch.object(main, "RESULT_DIR", self.root / "Result"),
            patch.object(main, "code_root", return_value=self.project_root),
            patch.object(main, "load_start_settings", return_value={"topic": "Kurs", "learning_mode": "code"}),
        ]
        for item in self.patches:
            item.start()
        response = await main.generate_learning(main.GenerateRequest(topic="Kurs"))
        self.content = response["content"]
        specs_path = self.root / "Musterloesungen" / "Kurs" / "assessment_specs.json"
        self.specs = json.loads(specs_path.read_text(encoding="utf-8"))["specs"]
        self.attempts_file = self.root / "Result" / "Kurs" / "attempts.json"

    async def asyncTearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temporary_directory.cleanup()

    def correct_answers(self, lesson_index=0):
        task_id = self.content["lessons"][lesson_index]["task_id"]
        return {key: value["correct_option"] for key, value in self.specs[task_id]["knowledge_test"].items()}

    def wrong_answers(self, lesson_index=0):
        correct = self.correct_answers(lesson_index)
        return {
            question["id"]: next(o["id"] for o in question["options"] if o["id"] != correct[question["id"]])
            for question in self.content["lessons"][lesson_index]["knowledge_test"]
        }

    def submit(self, answers=None, programs=None, lesson_index=0):
        return main.submit_lesson(main.LessonSubmissionRequest(
            topic="Kurs",
            lesson_index=lesson_index,
            answers=self.correct_answers(lesson_index) if answers is None else answers,
            programs=GOOD_CODE if programs is None else programs,
        ))

    def stored_attempts(self):
        return json.loads(self.attempts_file.read_text(encoding="utf-8"))["attempts"]

    def test_combined_submission_grades_both_parts(self):
        result = self.submit()
        lesson = self.content["lessons"][0]
        attempt = result["attempt"]
        self.assertEqual(attempt["kind"], "lesson")
        self.assertEqual(attempt["attempt"], 1)
        self.assertEqual(attempt["score"], lesson["assessment"]["max_points"])
        self.assertEqual(attempt["max_score"], lesson["assessment"]["max_points"])
        self.assertEqual(attempt["status"], "passed")
        self.assertEqual(attempt["lesson_status"], "passed")
        self.assertEqual(set(attempt["programming_tasks"]), set(GOOD_CODE))
        self.assertTrue(result["lesson_result"]["complete"])

    def test_attempt_is_persisted_with_all_details(self):
        self.submit()
        [attempt] = self.stored_attempts()
        lesson = self.content["lessons"][0]
        self.assertEqual(attempt["task_id"], lesson["task_id"])
        self.assertEqual(attempt["lesson_title"], lesson["title"])
        self.assertEqual(attempt["task_inventory_hash"], self.content["task_inventory_hash"])
        self.assertTrue(attempt["submitted_at"])
        self.assertEqual(attempt["knowledge_test"]["answers"], self.correct_answers())
        self.assertTrue(attempt["knowledge_test"]["results"])
        for task_id, code in GOOD_CODE.items():
            self.assertEqual(attempt["programming_tasks"][task_id]["code"], code)
            self.assertTrue(attempt["programming_tasks"][task_id]["results"])

    def test_all_attempts_are_kept_and_numbered_per_lesson(self):
        self.submit(answers=self.wrong_answers(), programs={key: "x = 1\n" for key in GOOD_CODE})
        self.submit()
        self.submit(lesson_index=1)
        main.check_programming_task(main.ProgrammingTaskRequest(
            topic="Kurs", lesson_index=0, task_id="practice-1", code="# nichts",
        ))
        attempts = self.stored_attempts()
        self.assertEqual(len(attempts), 4)
        self.assertEqual(
            [(item["lesson_index"], item["attempt"], item["kind"]) for item in attempts],
            [(0, 1, "lesson"), (0, 2, "lesson"), (1, 1, "lesson"), (0, 3, "programming_task")],
        )
        first = attempts[0]
        self.assertEqual(first["status"], "failed")
        self.assertLess(first["score"], first["max_score"])
        self.assertEqual(attempts[1]["status"], "passed")
        self.assertEqual(attempts[3]["status"], "partial")
        self.assertIsNone(attempts[3]["knowledge_test"])
        # Der schlechtere Einzelversuch verändert die früheren Versuche nicht.
        self.assertEqual(attempts[1]["score"], attempts[1]["max_score"])
        history = main.lesson_attempts("Kurs", lesson_index=0)["attempts"]
        self.assertEqual([item["attempt"] for item in history], [1, 2, 3])

    def test_single_part_checks_are_recorded_too(self):
        main.check_knowledge_test(main.KnowledgeTestRequest(
            topic="Kurs", lesson_index=0, answers=self.correct_answers(),
        ))
        [attempt] = self.stored_attempts()
        self.assertEqual(attempt["kind"], "knowledge_test")
        self.assertEqual(attempt["programming_tasks"], {})
        self.assertEqual(attempt["lesson_status"], "incomplete")

    def test_lesson_status_combines_latest_results(self):
        result = self.submit(programs={key: "x = 1\n" for key in GOOD_CODE})
        overview = result["lesson_result"]
        self.assertTrue(overview["complete"])
        expected = "passed" if overview["score"] >= main.PASS_RATIO * overview["max_score"] else "failed"
        self.assertEqual(overview["status"], expected)
        self.assertEqual(result["attempt"]["status"], expected)

    def test_progress_holds_latest_results_and_survives_progress_updates(self):
        self.submit()
        main.update_learning_progress(main.LearningProgressRequest(topic="Kurs", current_lesson=1, answer="Notiz"))
        progress = main.get_learning("Kurs")["progress"]
        self.assertEqual(progress["knowledge_tests"]["0"]["answers"], self.correct_answers())
        self.assertEqual(progress["programming_tasks"]["0"]["practice-2"]["code"], GOOD_CODE["practice-2"])
        self.assertEqual(len(self.stored_attempts()), 1)

    def test_incomplete_or_invalid_submissions_are_rejected_without_a_record(self):
        answers = self.correct_answers()
        first_question = next(iter(answers))
        cases = {
            "fehlende Antwort": ({k: v for k, v in answers.items() if k != first_question}, GOOD_CODE),
            "fehlender Code": (answers, {"practice-1": GOOD_CODE["practice-1"]}),
            "leerer Code": (answers, {**GOOD_CODE, "practice-2": "   "}),
            "unbekannte Aufgabe": (answers, {**GOOD_CODE, "practice-9": "x = 1"}),
            "unbekannte Antwort": ({**answers, first_question: "z"}, GOOD_CODE),
        }
        for name, (case_answers, programs) in cases.items():
            with self.subTest(name):
                with self.assertRaises(main.HTTPException) as raised:
                    self.submit(answers=case_answers, programs=programs)
                self.assertEqual(raised.exception.status_code, 400)
        self.assertFalse(self.attempts_file.exists())
        with self.assertRaises(main.HTTPException) as raised:
            self.submit(answers=answers, lesson_index=9)
        self.assertEqual(raised.exception.status_code, 400)

    def test_too_long_code_is_rejected(self):
        with self.assertRaises(ValidationError):
            main.LessonSubmissionRequest(
                topic="Kurs", lesson_index=0, answers={},
                programs={"practice-1": "x" * (main.MAX_SUBMISSION_CHARS + 1)},
            )

    def test_mismatched_solutions_do_not_create_an_attempt(self):
        specs_path = self.root / "Musterloesungen" / "Kurs" / "assessment_specs.json"
        stored = json.loads(specs_path.read_text(encoding="utf-8"))
        stored["task_inventory_hash"] = "0" * 64
        specs_path.write_text(json.dumps(stored), encoding="utf-8")
        with self.assertRaises(main.HTTPException) as raised:
            self.submit()
        self.assertEqual(raised.exception.status_code, 409)
        self.assertFalse(self.attempts_file.exists())

    def test_history_without_attempts_is_empty(self):
        self.assertEqual(main.lesson_attempts("Kurs")["attempts"], [])

    def test_broken_history_file_is_reported_and_not_overwritten(self):
        self.attempts_file.parent.mkdir(parents=True, exist_ok=True)
        self.attempts_file.write_text("{kaputt", encoding="utf-8")
        with self.assertRaises(main.HTTPException) as raised:
            self.submit()
        self.assertEqual(raised.exception.status_code, 500)
        self.assertEqual(self.attempts_file.read_text(encoding="utf-8"), "{kaputt")


if __name__ == "__main__":
    unittest.main()
