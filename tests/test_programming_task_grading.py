import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from App import main
from App.course_builder import (
    KNOWLEDGE_CATEGORIES,
    CourseValidationError,
    TaskDiscoveryError,
    build_course,
    grade_programming_submission,
    validate_course,
)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


PYTHON_TASK = "def total(values):\n    result = 0\n    for value in values:\n        result += value\n    return result\n"
PROCESSING_TASK = "void draw() {\n  for (int i = 0; i < 3; i++) {\n    rect(i, i, 5, 5);\n  }\n}\n"
JAVASCRIPT_TASK = "function count(items) {\n  let n = 0;\n  for (const item of items) { n++; }\n  return n;\n}\n"


class CombinedAssessmentStructureTests(unittest.TestCase):
    """Jede Lektion hat zwei Prüfungsteile: Wissenstest und Programmieraufgaben."""

    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def build(self, mode="code"):
        write(self.root / "Aufgabe1" / "summe.py", PYTHON_TASK)
        write(self.root / "Aufgabe2" / "sketch.pde", PROCESSING_TASK)
        write(self.root / "Aufgabe3" / "app.js", JAVASCRIPT_TASK)
        write(self.root / "Aufgabe4" / "README.md", "Beschreibe nur die Idee.")
        return build_course(self.root, "Kurs", mode)

    def test_every_lesson_has_both_parts_and_a_consistent_overview(self):
        for mode in ("code", "theory"):
            course = self.build(mode)
            for lesson in course["lessons"]:
                with self.subTest(mode=mode, lesson=lesson["title"]):
                    self.assertTrue(lesson["knowledge_test"])
                    self.assertTrue(lesson["programming_tasks"])
                    for question in lesson["knowledge_test"]:
                        self.assertIn(question["category"], KNOWLEDGE_CATEGORIES)
                    for task in lesson["programming_tasks"]:
                        self.assertTrue(task["criteria"])
                        self.assertEqual(task["max_points"], sum(item["points"] for item in task["criteria"]))
                    overview = lesson["assessment"]
                    knowledge_points = sum(question["points"] for question in lesson["knowledge_test"])
                    programming_points = sum(task["max_points"] for task in lesson["programming_tasks"])
                    self.assertEqual(overview["knowledge_test"]["questions"], len(lesson["knowledge_test"]))
                    self.assertEqual(overview["knowledge_test"]["max_points"], knowledge_points)
                    self.assertEqual(overview["programming_tasks"]["tasks"], len(lesson["programming_tasks"]))
                    self.assertEqual(overview["programming_tasks"]["max_points"], programming_points)
                    self.assertEqual(overview["max_points"], knowledge_points + programming_points)

    def test_knowledge_test_covers_concept_syntax_and_flow(self):
        course = self.build()
        for lesson in course["lessons"][:3]:
            with self.subTest(lesson=lesson["title"]):
                self.assertEqual(
                    {question["category"] for question in lesson["knowledge_test"]},
                    set(KNOWLEDGE_CATEGORIES),
                )

    def test_check_definitions_stay_private(self):
        course = self.build()
        public = json.dumps(course["lessons"], ensure_ascii=False)
        self.assertNotIn('"kind"', public)
        self.assertNotIn('"checks"', public)
        for lesson in course["lessons"]:
            specs = course["_assessment_specs"][lesson["task_id"]]["programming_tasks"]
            for task, spec in zip(lesson["programming_tasks"], specs):
                self.assertEqual([item["id"] for item in task["criteria"]], [item["id"] for item in spec["checks"]])

    def test_checks_follow_the_concepts_of_the_original_code(self):
        course = self.build()
        python_lesson = next(lesson for lesson in course["lessons"] if lesson["title"] == "Aufgabe1")
        spec = course["_assessment_specs"][python_lesson["task_id"]]["programming_tasks"]
        first = {check["id"] for check in spec[0]["checks"]}
        second = {check["id"] for check in spec[1]["checks"]}
        self.assertTrue({"not-empty", "syntax", "concept-for_loops", "concept-functions"} <= first)
        self.assertIn("concept-conditions", second)

    def test_validation_reports_broken_assessment_parts(self):
        course = self.build()

        def specs(course_copy):
            return course_copy["_assessment_specs"][course_copy["lessons"][0]["task_id"]]

        breakages = {
            "keine Bewertungskriterien": lambda c: c["lessons"][0]["programming_tasks"][0].update(criteria=[]),
            "keine automatische Prüfung": lambda c: specs(c)["programming_tasks"][0].pop("checks"),
            "nicht zu den Prüfungsdaten": lambda c: specs(c)["programming_tasks"][0]["checks"].pop(),
            "falsche Höchstpunktzahl": lambda c: c["lessons"][0]["programming_tasks"][0].update(max_points=99),
            "Prüfungsübersicht": lambda c: c["lessons"][0].pop("assessment"),
            "keiner Kategorie": lambda c: c["lessons"][0]["knowledge_test"][0].update(category="sonstiges"),
        }
        for message, breakage in breakages.items():
            with self.subTest(message):
                broken = copy.deepcopy(course)
                breakage(broken)
                with self.assertRaises(CourseValidationError) as raised:
                    validate_course(broken)
                self.assertIn(message, str(raised.exception))


class ProgrammingSubmissionGradingTests(unittest.TestCase):
    """Code wird statisch anhand der Kriterien bewertet."""

    def checks_for(self, filename, source, practice=0):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write(root / "Aufgabe1" / filename, source)
            course = build_course(root, "Kurs")
        lesson = course["lessons"][0]
        spec = course["_assessment_specs"][lesson["task_id"]]["programming_tasks"][practice]
        return spec["language"], spec["checks"]

    def test_good_solutions_get_full_score_in_every_language(self):
        solutions = {
            ("summe.py", PYTHON_TASK): "def doubled(items):\n    out = []\n    for item in items:\n        out.append(item * 2)\n    return out\n",
            ("sketch.pde", PROCESSING_TASK): "void setup() {\n  for (int x = 0; x < 10; x++) {\n    point(x, x);\n  }\n}\n",
            ("app.js", JAVASCRIPT_TASK): "function sum(list) {\n  let s = 0;\n  for (const v of list) { s += v; }\n  return s;\n}\n",
        }
        for (filename, source), solution in solutions.items():
            with self.subTest(filename):
                language, checks = self.checks_for(filename, source)
                result = grade_programming_submission(language, checks, solution)
                self.assertEqual(result["score"], result["max_score"], result["results"])

    def test_empty_or_comment_only_code_gets_no_points(self):
        for filename, source, code in (
            ("summe.py", PYTHON_TASK, "# nur ein Kommentar\n\n"),
            ("sketch.pde", PROCESSING_TASK, "// for (int i = 0; i < 3; i++) {}\n/* void f() {} */"),
            ("app.js", JAVASCRIPT_TASK, "   \n// for (const a of b) {}"),
        ):
            with self.subTest(filename):
                language, checks = self.checks_for(filename, source)
                result = grade_programming_submission(language, checks, code)
                self.assertEqual(result["score"], 0)
                self.assertFalse(any(item["passed"] for item in result["results"]))

    def test_missing_concept_and_syntax_errors_lose_exactly_their_points(self):
        language, checks = self.checks_for("summe.py", PYTHON_TASK)
        points = {check["id"]: check["points"] for check in checks}
        without_loop = grade_programming_submission(language, checks, "def f(x):\n    return x\n")
        self.assertEqual(without_loop["score"], without_loop["max_score"] - points["concept-for_loops"])
        broken = grade_programming_submission(language, checks, "def f(x)\n    for i in x: pass\n")
        failed = {item["check_id"] for item in broken["results"] if not item["passed"]}
        self.assertIn("syntax", failed)
        self.assertNotIn("not-empty", failed)

    def test_unbalanced_processing_code_fails_the_syntax_check(self):
        language, checks = self.checks_for("sketch.pde", PROCESSING_TASK)
        result = grade_programming_submission(language, checks, "void draw() {\n  for (int i = 0; i < 3; i++) {\n")
        syntax = next(item for item in result["results"] if item["check_id"] == "syntax")
        self.assertFalse(syntax["passed"])
        balanced = grade_programming_submission(language, checks, 'void draw() {\n  text("}", 1, 1);\n}\n')
        syntax = next(item for item in balanced["results"] if item["check_id"] == "syntax")
        self.assertTrue(syntax["passed"], "Klammern in Zeichenketten zählen nicht")

    def test_edge_case_task_requires_a_condition(self):
        language, checks = self.checks_for("summe.py", PYTHON_TASK, practice=1)
        without = grade_programming_submission(language, checks, "def f(values):\n    for v in values:\n        print(v)\n")
        with_condition = grade_programming_submission(
            language, checks, "def f(values):\n    if not values:\n        return 0\n    for v in values:\n        print(v)\n"
        )
        self.assertLess(without["score"], with_condition["score"])
        self.assertEqual(with_condition["score"], with_condition["max_score"])


class CustomManifestCheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        write(self.root / "a.py", "x = 1\n")

    def tearDown(self):
        self.temporary_directory.cleanup()

    def manifest(self, programming_tasks):
        write(self.root / "learning_tasks.json", json.dumps({"tasks": [{
            "title": "Eigene Aufgabe", "files": ["a.py"], "programming_tasks": programming_tasks,
        }]}))

    def test_manifest_checks_are_used_for_grading(self):
        self.manifest([{
            "prompt": "Schreibe eine Funktion greet, die einen Gruß zurückgibt.",
            "checks": [
                {"id": "name", "kind": "contains", "value": "def greet", "description": "Funktion greet existiert", "points": 2},
                {"id": "return", "kind": "regex", "value": r"^\s+return\b", "description": "Gibt etwas zurück", "points": 1},
                {"id": "lines", "kind": "min_lines", "value": 2, "description": "Mindestens 2 Zeilen", "points": 1},
                {"id": "func", "kind": "concept", "concept": "functions", "description": "", "points": 1},
            ],
        }])
        course = build_course(self.root, "Kurs")
        lesson = course["lessons"][0]
        task = lesson["programming_tasks"][0]
        self.assertEqual(task["max_points"], 5)
        self.assertTrue(task["criteria"][3]["description"], "Konzeptprüfung bekommt eine Standardbeschreibung")
        spec = course["_assessment_specs"][lesson["task_id"]]["programming_tasks"][0]
        good = grade_programming_submission(spec["language"], spec["checks"], "def greet(name):\n    return 'Hallo ' + name\n")
        bad = grade_programming_submission(spec["language"], spec["checks"], "print('Hallo')\n")
        self.assertEqual(good["score"], 5)
        self.assertEqual(bad["score"], 0)

    def test_invalid_manifest_checks_are_rejected(self):
        cases = {
            "kaputter Regex": [{"kind": "regex", "value": "(", "description": "x"}],
            "unbekannte Art": [{"kind": "run", "description": "x"}],
            "ohne Beschreibung": [{"kind": "contains", "value": "x"}],
            "unbekanntes Konzept": [{"kind": "concept", "concept": "magie", "description": "x"}],
            "null Punkte": [{"kind": "not_empty", "description": "x", "points": 0}],
            "leere Liste": [],
        }
        for name, checks in cases.items():
            with self.subTest(name):
                self.manifest([{"prompt": "Aufgabe", "checks": checks}])
                with self.assertRaises(TaskDiscoveryError):
                    build_course(self.root, "Kurs")

    def test_unsupported_test_cases_are_not_silently_ignored(self):
        self.manifest([{"prompt": "Aufgabe", "test_cases": [{"input": "1", "output": "1"}]}])
        with self.assertRaises(TaskDiscoveryError) as raised:
            build_course(self.root, "Kurs")
        self.assertIn("checks", str(raised.exception))

    def test_manifest_task_without_checks_gets_default_checks(self):
        self.manifest([{"prompt": "Schreibe etwas Python."}])
        course = build_course(self.root, "Kurs")
        criteria = course["lessons"][0]["programming_tasks"][0]["criteria"]
        self.assertIn("not-empty", [item["id"] for item in criteria])


class ProgrammingTaskEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.project_root = self.root / "Code" / "kurs"
        write(self.project_root / "Aufgabe1" / "summe.py", PYTHON_TASK)
        write(self.project_root / "Aufgabe2" / "sketch.pde", PROCESSING_TASK)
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
        self.lesson = self.content["lessons"][0]
        self.specs_path = self.root / "Musterloesungen" / "Kurs" / "assessment_specs.json"

    async def asyncTearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temporary_directory.cleanup()

    def submit(self, code, task_id="practice-1", lesson_index=0):
        return main.check_programming_task(main.ProgrammingTaskRequest(
            topic="Kurs", lesson_index=lesson_index, task_id=task_id, code=code,
        ))

    def answer_knowledge_test_correctly(self):
        specs = json.loads(self.specs_path.read_text(encoding="utf-8"))["specs"]
        solutions = {
            question_id: answer["correct_option"]
            for question_id, answer in specs[self.lesson["task_id"]]["knowledge_test"].items()
        }
        return main.check_knowledge_test(main.KnowledgeTestRequest(topic="Kurs", lesson_index=0, answers=solutions))

    def test_submission_is_graded_and_saved(self):
        code = "def f(values):\n    for v in values:\n        print(v)\n"
        result = self.submit(code)
        self.assertEqual(result["score"], result["max_score"])
        main.update_learning_progress(main.LearningProgressRequest(topic="Kurs", current_lesson=1, answer="Notiz"))
        saved = main.get_learning("Kurs")["progress"]["programming_tasks"]["0"]["practice-1"]
        self.assertEqual(saved["code"], code)
        self.assertEqual(saved["score"], result["score"])

    def test_lesson_result_combines_both_parts(self):
        overview = self.lesson["assessment"]
        first = self.submit("def f(values):\n    for v in values:\n        print(v)\n")
        self.assertFalse(first["lesson_result"]["complete"])
        self.assertEqual(first["lesson_result"]["programming_tasks"]["done"], 1)
        knowledge = self.answer_knowledge_test_correctly()
        self.assertFalse(knowledge["lesson_result"]["complete"])
        last = self.submit(
            "def f(values):\n    if not values:\n        return 0\n    for v in values:\n        print(v)\n",
            task_id="practice-2",
        )
        result = last["lesson_result"]
        self.assertTrue(result["complete"])
        self.assertEqual(result["max_score"], overview["max_points"])
        self.assertEqual(result["score"], overview["max_points"])
        self.assertEqual(result["knowledge_test"]["score"], overview["knowledge_test"]["max_points"])

    def test_invalid_requests_are_rejected(self):
        for name, kwargs in {
            "unbekannte Aufgabe": {"task_id": "gibt-es-nicht"},
            "unbekannte Lektion": {"lesson_index": 99},
        }.items():
            with self.subTest(name):
                with self.assertRaises(main.HTTPException) as raised:
                    self.submit("x = 1", **kwargs)
                self.assertEqual(raised.exception.status_code, 400)

    def test_mismatched_solutions_are_not_used(self):
        stored = json.loads(self.specs_path.read_text(encoding="utf-8"))
        stored["task_inventory_hash"] = "0" * 64
        self.specs_path.write_text(json.dumps(stored), encoding="utf-8")
        with self.assertRaises(main.HTTPException) as raised:
            self.submit("x = 1")
        self.assertEqual(raised.exception.status_code, 409)

    def test_old_course_without_criteria_asks_for_regeneration(self):
        content_path = main.archived_learning_content_path("Kurs")
        stored = json.loads(content_path.read_text(encoding="utf-8"))
        for task in stored["lessons"][0]["programming_tasks"]:
            task.pop("criteria")
        content_path.write_text(json.dumps(stored), encoding="utf-8")
        with self.assertRaises(main.HTTPException) as raised:
            self.submit("x = 1")
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn("neu generieren", raised.exception.detail)

    def test_submitted_code_is_never_executed(self):
        marker = self.root / "ausgefuehrt.txt"
        self.submit(f"from pathlib import Path\nPath({str(marker)!r}).write_text('x')\n")
        self.assertFalse(marker.exists())

    def test_check_definitions_are_not_shown(self):
        shown = json.dumps(main.get_learning("Kurs"), ensure_ascii=False)
        self.assertNotIn('"checks"', shown)
        self.assertNotIn('"kind"', shown)
        self.assertNotIn("correct_option", shown)


if __name__ == "__main__":
    unittest.main()
