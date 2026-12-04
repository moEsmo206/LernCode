import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from App import main


class KnowledgeTestGradingTests(unittest.IsolatedAsyncioTestCase):
    """Wissenstests werden mit den privaten Musterlösungen ausgewertet."""

    async def asyncSetUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.project_root = self.root / "Code" / "kurs"
        (self.project_root / "Aufgabe1").mkdir(parents=True)
        (self.project_root / "Aufgabe1" / "loop.pde").write_text(
            "void draw() {\n  for (int i = 0; i < 3; i++) {}\n}\n", encoding="utf-8"
        )
        (self.project_root / "Aufgabe2").mkdir()
        (self.project_root / "Aufgabe2" / "main.py").write_text(
            "def greet(name):\n    return name\n", encoding="utf-8"
        )
        self.patches = [
            patch.object(main, "ROOT_DIR", self.root),
            patch.object(main, "RESULT_DIR", self.root / "Result"),
            patch.object(main, "code_root", return_value=self.project_root),
            patch.object(
                main,
                "load_start_settings",
                return_value={"topic": "Kurs", "learning_mode": "code"},
            ),
        ]
        for item in self.patches:
            item.start()
        response = await main.generate_learning(main.GenerateRequest(topic="Kurs"))
        self.content = response["content"]
        self.specs_path = self.root / "Musterloesungen" / "Kurs" / "assessment_specs.json"
        self.specs = json.loads(self.specs_path.read_text(encoding="utf-8"))["specs"]

    async def asyncTearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temporary_directory.cleanup()

    def solutions(self, lesson_index):
        lesson = self.content["lessons"][lesson_index]
        return {
            question_id: answer["correct_option"]
            for question_id, answer in self.specs[lesson["task_id"]]["knowledge_test"].items()
        }

    def wrong_answers(self, lesson_index):
        lesson = self.content["lessons"][lesson_index]
        correct = self.solutions(lesson_index)
        return {
            question["id"]: next(
                option["id"] for option in question["options"] if option["id"] != correct[question["id"]]
            )
            for question in lesson["knowledge_test"]
        }

    def check(self, lesson_index, answers):
        return main.check_knowledge_test(main.KnowledgeTestRequest(
            topic="Kurs", lesson_index=lesson_index, answers=answers,
        ))

    def test_all_correct_answers_get_full_score(self):
        for lesson_index in range(len(self.content["lessons"])):
            with self.subTest(lesson_index=lesson_index):
                result = self.check(lesson_index, self.solutions(lesson_index))
                self.assertEqual(result["score"], result["max_score"])
                self.assertGreater(result["max_score"], 0)
                self.assertTrue(all(item["correct"] for item in result["results"]))

    def test_wrong_answers_get_no_points_and_show_the_right_option(self):
        correct = self.solutions(0)
        result = self.check(0, self.wrong_answers(0))
        self.assertEqual(result["score"], 0)
        for item in result["results"]:
            self.assertFalse(item["correct"])
            self.assertTrue(item["answered"])
            self.assertEqual(item["correct_option"], correct[item["question_id"]])
            self.assertTrue(item["feedback"])

    def test_points_follow_the_stored_weights(self):
        lesson = self.content["lessons"][0]
        weights = {
            question_id: answer["points"]
            for question_id, answer in self.specs[lesson["task_id"]]["knowledge_test"].items()
        }
        answers = self.wrong_answers(0)
        first_question = lesson["knowledge_test"][0]["id"]
        answers[first_question] = self.solutions(0)[first_question]
        result = self.check(0, answers)
        self.assertEqual(result["score"], weights[first_question])
        self.assertEqual(result["max_score"], sum(weights.values()))

    def test_unanswered_questions_count_as_not_answered(self):
        result = self.check(0, {})
        self.assertEqual(result["score"], 0)
        self.assertTrue(all(not item["answered"] for item in result["results"]))

    def test_result_is_saved_in_progress_and_kept_by_other_updates(self):
        result = self.check(0, self.solutions(0))
        main.update_learning_progress(main.LearningProgressRequest(
            topic="Kurs", current_lesson=1, completed_lessons=[0], answer="Notiz",
        ))
        saved = main.get_learning("Kurs")["progress"]["knowledge_tests"]["0"]
        self.assertEqual(saved["score"], result["score"])
        self.assertEqual(saved["answers"], self.solutions(0))

    def test_invalid_input_is_rejected(self):
        question_id = self.content["lessons"][0]["knowledge_test"][0]["id"]
        cases = {
            "unbekannte Frage": ({"gibt-es-nicht": "a"}, 0),
            "unbekannte Antwort": ({question_id: "z"}, 0),
            "unbekannte Lektion": ({}, 99),
        }
        for name, (answers, lesson_index) in cases.items():
            with self.subTest(name):
                with self.assertRaises(main.HTTPException) as raised:
                    self.check(lesson_index, answers)
                self.assertEqual(raised.exception.status_code, 400)

    def test_missing_solutions_file_is_reported(self):
        self.specs_path.unlink()
        with self.assertRaises(main.HTTPException) as raised:
            self.check(0, self.solutions(0))
        self.assertEqual(raised.exception.status_code, 404)
        self.assertIn("neu generieren", raised.exception.detail)

    def test_solutions_from_another_course_are_not_used(self):
        stored = json.loads(self.specs_path.read_text(encoding="utf-8"))
        stored["task_inventory_hash"] = "0" * 64
        self.specs_path.write_text(json.dumps(stored), encoding="utf-8")
        with self.assertRaises(main.HTTPException) as raised:
            self.check(0, self.solutions(0))
        self.assertEqual(raised.exception.status_code, 409)

    def test_old_course_without_knowledge_test_is_rejected_clearly(self):
        content_path = main.archived_learning_content_path("Kurs")
        stored = json.loads(content_path.read_text(encoding="utf-8"))
        for lesson in stored["lessons"]:
            lesson.pop("knowledge_test")
        content_path.write_text(json.dumps(stored), encoding="utf-8")
        with self.assertRaises(main.HTTPException) as raised:
            self.check(0, {})
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("keinen Wissenstest", raised.exception.detail)

    def test_solutions_are_not_shown_before_answering(self):
        shown = json.dumps(main.get_learning("Kurs"), ensure_ascii=False)
        self.assertNotIn("correct_option", shown)
        self.assertNotIn("_assessment_specs", shown)


if __name__ == "__main__":
    unittest.main()
