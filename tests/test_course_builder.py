import json
import tempfile
import unittest
from pathlib import Path

from App.course_builder import (
    MAX_SOURCE_CHARS,
    MAX_SOURCE_FILES,
    SourceFile,
    TaskDiscoveryError,
    build_course,
    detect_javascript_concepts,
    detect_python_concepts,
    detect_processing_concepts,
    discover_tasks,
    select_source_files,
)


class ProcessingConceptDetectionTests(unittest.TestCase):
    def test_detects_processing_setup_draw_variables_conditions_and_loops(self):
        source = SourceFile(
            "sketch.pde",
            ".pde",
            """
int count = 0;
void setup() {
  size(400, 400);
}
void draw() {
  if (count > 0) {
    count--;
  } else {
    count = 1;
  }
  for (int i = 0; i < 3; i++) {}
  while (count < 2) { count++; }
}
""",
        )

        concepts = detect_processing_concepts([source])

        self.assertTrue({"variables", "setup", "draw", "conditions", "for_loops", "while_loops"} <= concepts.keys())

    def test_detects_functions_arrays_and_classes(self):
        source = SourceFile(
            "sketch.pde",
            ".pde",
            """
int[] values = {1, 2, 3};
float calculate(int value) {
  return value * 2;
}
class Particle {
  float x;
}
""",
        )

        concepts = detect_processing_concepts([source])

        self.assertTrue({"arrays", "functions", "classes"} <= concepts.keys())

    def test_detects_real_variable_but_ignores_keywords_inside_its_string(self):
        source = SourceFile(
            "sketch.pde",
            ".pde",
            '// void setup() { }\nString note = "class Particle { if (x) }";\n',
        )

        concepts = detect_processing_concepts([source])

        self.assertEqual(set(concepts), {"variables"})
        self.assertEqual(concepts["variables"], ['String note = "class Particle { if (x) }";'])

    def test_ignores_concepts_mentioned_only_in_comments_or_string_literals(self):
        source = SourceFile(
            "sketch.pde",
            ".pde",
            '// void setup() { class Commented {} if (x) for (;;) while (x) }\n'
            'println("class Particle { if (x) for (;;) while (x) }");\n',
        )

        self.assertEqual(detect_processing_concepts([source]), {})


class PythonConceptDetectionTests(unittest.TestCase):
    def test_detects_python_concepts_and_keeps_real_source_examples(self):
        source_text = (
            "count: int = 0\n"
            "values = [1, 2, 3]\n"
            "def calculate(value):\n"
            "    if value > 0:\n"
            "        return value\n"
            "    elif value == 0:\n"
            "        return 0\n"
            "    else:\n"
            "        return -value\n"
            "for item in values:\n"
            "    count += item\n"
            "while count < 10:\n"
            "    count += 1\n"
            "class Counter:\n"
            "    pass\n"
        )
        source = SourceFile("lesson.py", ".py", source_text)

        concepts = detect_python_concepts([source])

        self.assertEqual(
            set(concepts),
            {"variables", "lists", "functions", "conditions", "for_loops", "while_loops", "classes"},
        )
        for examples in concepts.values():
            self.assertTrue(examples)
            self.assertTrue(all(example in {line.strip() for line in source_text.splitlines()} for example in examples))

    def test_ignores_python_comments_and_string_contents(self):
        source = SourceFile(
            "notes.py",
            ".py",
            "# def fake(): if x: for y in z: class Fake: values = []\n"
            'print("def fake(): if x: for y in z: class Fake: values = []")\n'
            'message = "if while for class def"\n',
        )

        concepts = detect_python_concepts([source])

        self.assertEqual(set(concepts), {"variables"})
        self.assertEqual(concepts["variables"], ['message = "if while for class def"'])

    def test_python_string_and_comments_alone_do_not_create_concepts(self):
        source = SourceFile(
            "notes.py",
            ".py",
            "# def fake(): if x: for y in z: class Fake: values = []\n"
            'print("def fake(): if x: for y in z: class Fake: values = []")\n',
        )

        self.assertEqual(detect_python_concepts([source]), {})


class JavaScriptConceptDetectionTests(unittest.TestCase):
    def test_detects_javascript_concepts_and_keeps_real_source_examples(self):
        source_text = (
            "const count = 0;\n"
            "let values = [1, 2, 3];\n"
            "function calculate(value) { return value; }\n"
            "const double = (value) => value * 2;\n"
            "if (count > 0) {} else if (count === 0) {} else {}\n"
            "for (let i = 0; i < values.length; i++) {}\n"
            "while (count < 10) {}\n"
            "class Counter {\n"
            "  increment() { return 1; }\n"
            "}\n"
        )
        source = SourceFile("lesson.js", ".js", source_text)

        concepts = detect_javascript_concepts([source])

        self.assertEqual(
            set(concepts),
            {"variables", "arrays", "functions", "conditions", "for_loops", "while_loops", "classes"},
        )
        for examples in concepts.values():
            self.assertTrue(examples)
            self.assertTrue(all(example in {line.strip() for line in source_text.splitlines()} for example in examples))

    def test_ignores_javascript_comments_and_string_contents(self):
        source = SourceFile(
            "notes.js",
            ".js",
            "// function fake() {} if (x) {} for (;;) {} while (x) {} class Fake {}\n"
            "/* const hidden = []; function fake() {} */\n"
            'console.log("function fake() {} if (x) {} for (;;) {} while (x) {} class Fake {}");\n'
            'const message = `if (x) {} class Fake {}`;\n',
        )

        concepts = detect_javascript_concepts([source])

        self.assertEqual(set(concepts), {"variables"})
        self.assertEqual(concepts["variables"], ["const message = `if (x) {} class Fake {}`;"])

    def test_javascript_comments_and_strings_alone_do_not_create_concepts(self):
        source = SourceFile(
            "notes.js",
            ".js",
            "// function fake() {} if (x) {} for (;;) {} while (x) {} class Fake {}\n"
            'console.log("function fake() {} if (x) {} for (;;) {} while (x) {} class Fake {}");\n',
        )

        self.assertEqual(detect_javascript_concepts([source]), {})

    def test_javascript_regex_literals_do_not_create_concepts(self):
        source = SourceFile(
            "patterns.js",
            ".js",
            r"const matcher = /class Thing|if \(|for \(|while \(/g;" "\n",
        )

        concepts = detect_javascript_concepts([source])

        self.assertEqual(set(concepts), {"variables"})
        self.assertEqual(concepts["variables"], [r"const matcher = /class Thing|if \(|for \(|while \(/g;"])

    def test_real_javascript_concepts_after_regex_literals_are_still_detected(self):
        source = SourceFile(
            "app.js",
            ".js",
            r"const matcher = /class Thing|if \(|for \(|while \(/g;" "\n"
            "class Widget {}\n"
            "function render() {}\n"
            "if (ready) {}\n"
            "for (let index = 0; index < 3; index++) {}\n"
            "for (const item of items) {}\n"
            "while (ready) {}\n"
            "const values = [1, 2, 3];\n",
        )

        concepts = detect_javascript_concepts([source])

        self.assertEqual(
            set(concepts),
            {
                "variables", "functions", "conditions", "for_loops",
                "for_each_loops", "while_loops", "classes", "arrays",
            },
        )
        self.assertEqual(concepts["classes"], ["class Widget {}"])
        self.assertEqual(concepts["conditions"], ["if (ready) {}"])
        self.assertEqual(concepts["for_loops"], ["for (let index = 0; index < 3; index++) {}"])
        self.assertEqual(concepts["for_each_loops"], ["for (const item of items) {}"])


class CourseBuilderTests(unittest.TestCase):
    def test_course_has_expected_metadata_json_and_lesson_fields(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "sketch.pde").write_text(
                "int count = 0;\nvoid draw() { count++; }\n",
                encoding="utf-8",
            )

            course = build_course(root, "Processing Basics", source_path="Code/Processing")
            restored = json.loads(json.dumps(course, ensure_ascii=False))

        self.assertEqual(
            set(restored),
            {"topic", "mode", "source_path", "generated_at", "lessons"},
        )
        self.assertEqual(restored["topic"], "Processing Basics")
        self.assertEqual(restored["mode"], "code")
        self.assertEqual(restored["source_path"], "Code/Processing")
        self.assertTrue(restored["generated_at"])
        self.assertTrue(restored["lessons"])
        for lesson in restored["lessons"]:
            self.assertEqual(
                set(lesson),
                {"title", "summary", "content", "example", "exercise", "quiz", "animation_steps"},
            )
            self.assertTrue(lesson["title"])
            self.assertTrue(lesson["summary"])
            self.assertTrue(lesson["content"])
            self.assertTrue(lesson["example"])
            self.assertTrue(lesson["exercise"])
            self.assertTrue(lesson["quiz"])
            self.assertEqual(lesson["animation_steps"], [])

    def test_general_fallback_does_not_claim_concepts_exist_in_project(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "notes.pde").write_text("// setup and draw are not code here\n", encoding="utf-8")
            (root / "README.md").write_text("Documentation only.", encoding="utf-8")

            course = build_course(root, "Unbekanntes Projekt")

        self.assertEqual(len(course["lessons"]), 1)
        lesson = course["lessons"][0]
        self.assertIn("Allgemeiner Einstieg", lesson["title"])
        self.assertIn("Allgemeine Erklärung", lesson["summary"])
        self.assertIn("kein unterstütztes Konzept erkannt", lesson["summary"])
        self.assertEqual(lesson["example"], "")
        self.assertEqual(lesson["animation_steps"], [])

    def test_program_files_are_prioritized_over_markdown_and_limits_are_respected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "a.pde").write_text("void setup() {}", encoding="utf-8")
            (root / "b.pde").write_text("void draw() {}", encoding="utf-8")
            (root / "c.py").write_text("def main(): pass", encoding="utf-8")
            (root / "d.js").write_text("function main() {}", encoding="utf-8")
            (root / "README.md").write_text("README content " * 1000, encoding="utf-8")

            selected = select_source_files(root)
            limited = select_source_files(root, max_files=4, max_chars=32)

        self.assertEqual(len(selected), 5)
        self.assertEqual(
            [source.extension for source in selected],
            [".pde", ".pde", ".py", ".js", ".md"],
        )
        self.assertLessEqual(len(limited), 4)
        self.assertLessEqual(sum(len(source.content) for source in limited), 32)
        self.assertIsNone(MAX_SOURCE_FILES)
        self.assertIsNone(MAX_SOURCE_CHARS)

    def test_mixed_processing_python_and_javascript_sources_create_lessons(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "sketch.pde").write_text("void setup() {}\n", encoding="utf-8")
            (root / "script.py").write_text("def calculate(value):\n    return value\n", encoding="utf-8")
            (root / "app.js").write_text("class Widget {}\n", encoding="utf-8")
            (root / "README.md").write_text("Documentation only.", encoding="utf-8")

            course = build_course(root, "Mixed project")

        titles = {lesson["title"] for lesson in course["lessons"]}
        self.assertIn("Processing: setup()", titles)
        self.assertIn("Python: Funktionen", titles)
        self.assertIn("JavaScript: Klassen", titles)
        expected_fields = {
            "title", "summary", "content", "example", "exercise", "quiz", "animation_steps",
        }
        for lesson in course["lessons"]:
            self.assertEqual(set(lesson), expected_fields)
            self.assertTrue(lesson["example"])

    def test_isolated_mixed_course_uses_only_real_concepts_and_source_examples(self):
        source_texts = {
            "sketch.pde": (
                "void setup() {}\n"
                "// class Imaginary {} if (false) {}\n"
            ),
            "lesson.py": (
                "def greet(name):\n"
                '    """class Imaginary: while False"""\n'
                "    return name\n"
                "# for item in imaginary: pass\n"
            ),
            "lesson.js": (
                "class Widget {}\n"
                '// function imaginary() {} if (false) {}\n'
                'console.log("while, for, if, function");\n'
            ),
        }

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            for filename, source in source_texts.items():
                (root / filename).write_text(source, encoding="utf-8")

            course = build_course(root, "Mixed offline example")
            serialized = json.dumps(course, ensure_ascii=False)
            restored = json.loads(serialized)

        lessons = restored["lessons"]
        expected_titles = {
            "Processing: setup()",
            "Python: Funktionen",
            "JavaScript: Klassen",
        }
        expected_fields = {
            "title", "summary", "content", "example", "exercise", "quiz", "animation_steps",
        }
        self.assertEqual({lesson["title"] for lesson in lessons}, expected_titles)
        self.assertEqual(len(lessons), 3)
        source_by_title = {
            "Processing: setup()": source_texts["sketch.pde"],
            "Python: Funktionen": source_texts["lesson.py"],
            "JavaScript: Klassen": source_texts["lesson.js"],
        }
        for lesson in lessons:
            self.assertEqual(set(lesson), expected_fields)
            self.assertTrue(lesson["example"])
            source_lines = {
                line.strip() for line in source_by_title[lesson["title"]].splitlines() if line.strip()
            }
            self.assertTrue(all(line in source_lines for line in lesson["example"].splitlines()))
        self.assertEqual(
            {lesson["title"] for lesson in restored["lessons"]},
            expected_titles,
        )

    def test_processing_classic_and_for_each_loops_have_separate_lessons(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "sketch.pde").write_text(
                "void draw() {\n"
                "  for (int i = 0; i < 3; i++) {}\n"
                "  for (Particle item : particles) {}\n"
                "}\n",
                encoding="utf-8",
            )

            course = build_course(root, "Processing loops")

        lessons = {lesson["title"]: lesson for lesson in course["lessons"]}
        classic = lessons["Processing: for-Schleifen"]
        for_each = lessons["Processing: for-each-Schleifen"]
        self.assertEqual(classic["example"], "for (int i = 0; i < 3; i++) {}")
        self.assertEqual(for_each["example"], "for (Particle item : particles) {}")
        self.assertIn("klassische for-Schleife", classic["content"])
        self.assertIn("drei Teile", classic["quiz"])
        self.assertIn("Elemente einer Sammlung", for_each["content"])
        self.assertIn("Schleifenvariable", for_each["quiz"])
        expected_fields = {
            "title", "summary", "content", "example", "exercise", "quiz", "animation_steps",
        }
        self.assertEqual(set(classic), expected_fields)
        self.assertEqual(set(for_each), expected_fields)

    def test_javascript_classic_and_for_of_loops_have_separate_lessons(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "loops.js").write_text(
                "for (let index = 0; index < values.length; index++) {}\n"
                "for (const value of values) {}\n",
                encoding="utf-8",
            )

            course = build_course(root, "JavaScript loops")

        lessons = {lesson["title"]: lesson for lesson in course["lessons"]}
        classic = lessons["JavaScript: for-Schleifen"]
        for_of = lessons["JavaScript: for...of-Schleifen"]
        self.assertEqual(classic["example"], "for (let index = 0; index < values.length; index++) {}")
        self.assertEqual(for_of["example"], "for (const value of values) {}")
        self.assertIn("Initialisierung", classic["content"])
        self.assertIn("klassischen for-Schleife", classic["quiz"])
        self.assertIn("Werte eines Iterables", for_of["content"])
        self.assertIn("Schleifenvariable", for_of["quiz"])
        expected_fields = {
            "title", "summary", "content", "example", "exercise", "quiz", "animation_steps",
        }
        self.assertEqual(set(classic), expected_fields)
        self.assertEqual(set(for_of), expected_fields)


class TaskDiscoveryTests(unittest.TestCase):
    def test_discovers_tasks_recursively_with_readme_txt_and_markdown_statements(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            nested_task = root / "Aufgabe_01"
            (nested_task / "src" / "nested").mkdir(parents=True)
            (nested_task / "README.md").write_text(
                "# Aufgabe 1\nImplementiere die Funktion.",
                encoding="utf-8",
            )
            (nested_task / "src" / "main.py").write_text("def main(): pass", encoding="utf-8")
            (nested_task / "src" / "nested" / "helper.py").write_text(
                "def helper(): pass",
                encoding="utf-8",
            )
            (root / "Aufgabe_02.txt").write_text(
                "Aufgabe 2: Verarbeite eine Liste.",
                encoding="utf-8",
            )
            (root / "Aufgabe_02.py").write_text("values = []", encoding="utf-8")
            (root / "Challenge_03.markdown").write_text(
                "# Challenge 3\nSchreibe einen Filter.",
                encoding="utf-8",
            )
            (root / "Challenge_03.js").write_text("function filterItems() {}", encoding="utf-8")

            tasks = discover_tasks(root)

        by_title = {task.title: task for task in tasks}
        self.assertEqual(set(by_title), {"Aufgabe_01", "Aufgabe_02", "Challenge_03"})
        self.assertEqual(
            {source.path for source in by_title["Aufgabe_01"].source_files},
            {
                "Aufgabe_01/src/main.py",
                "Aufgabe_01/src/nested/helper.py",
            },
        )
        self.assertEqual(by_title["Aufgabe_01"].statement_path, "Aufgabe_01/README.md")
        self.assertEqual(by_title["Aufgabe_02"].statement_path, "Aufgabe_02.txt")
        self.assertEqual(by_title["Challenge_03"].statement_path, "Challenge_03.markdown")

    def test_groups_multiple_files_into_one_named_task(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "Aufgabe_1.md").write_text("# Aufgabe 1", encoding="utf-8")
            (root / "Aufgabe_1.py").write_text("def main(): pass", encoding="utf-8")
            (root / "helper.py").write_text("def helper(): pass", encoding="utf-8")
            (root / "utils" / "format.py").parent.mkdir()
            (root / "utils" / "format.py").write_text("def format_value(): pass", encoding="utf-8")

            tasks = discover_tasks(root)

        self.assertEqual(len(tasks), 1)
        self.assertEqual(
            {source.path for source in tasks[0].source_files},
            {"Aufgabe_1.py", "helper.py", "utils/format.py"},
        )

    def test_separates_multiple_tasks_in_one_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "Aufgabe_Sammlung"
            root.mkdir()
            for number in (1, 2, 10):
                (root / f"Aufgabe_{number}.md").write_text(
                    f"# Aufgabe {number}",
                    encoding="utf-8",
                )
                (root / f"Aufgabe_{number}.py").write_text(
                    f"value = {number}",
                    encoding="utf-8",
                )

            tasks = discover_tasks(root)

        self.assertEqual(len(tasks), 3)
        self.assertEqual(
            {
                task.title: {source.path for source in task.source_files}
                for task in tasks
            },
            {
                "Aufgabe_1": {"Aufgabe_1.py"},
                "Aufgabe_2": {"Aufgabe_2.py"},
                "Aufgabe_10": {"Aufgabe_10.py"},
            },
        )

    def test_discovers_at_least_thirty_tasks_and_generates_stable_ids(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            for index in range(1, 31):
                task_directory = root / f"Task_{index:02}"
                task_directory.mkdir()
                (task_directory / "main.py").write_text(
                    f"value = {index}",
                    encoding="utf-8",
                )

            first = discover_tasks(root)
            second = discover_tasks(root)

        self.assertEqual(len(first), 30)
        self.assertEqual(
            [task.task_id for task in first],
            [task.task_id for task in second],
        )
        self.assertEqual(len({task.task_id for task in first}), 30)

    def test_ambiguous_code_requires_manifest_and_manifest_resolves_it(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "Aufgabe_1.md").write_text("# Aufgabe 1", encoding="utf-8")
            (root / "Aufgabe_2.md").write_text("# Aufgabe 2", encoding="utf-8")
            (root / "main.py").write_text("def main(): pass", encoding="utf-8")

            with self.assertRaisesRegex(TaskDiscoveryError, "learning_tasks.json"):
                discover_tasks(root)

            (root / "learning_tasks.json").write_text(
                json.dumps({
                    "tasks": [
                        {
                            "id": "task-one",
                            "title": "Aufgabe 1",
                            "statement": "Aufgabe_1.md",
                            "files": ["main.py"],
                        },
                        {
                            "id": "task-two",
                            "title": "Aufgabe 2",
                            "statement": "Aufgabe_2.md",
                            "files": [],
                        },
                    ],
                }),
                encoding="utf-8",
            )

            tasks = discover_tasks(root)

        self.assertEqual([task.task_id for task in tasks], ["task-one", "task-two"])
        self.assertEqual(tasks[0].source_files[0].path, "main.py")

    def test_readme_heading_is_used_as_an_assignment_statement(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "README.md").write_text(
                "# Aufgabe: Zahlen summieren\nSummiere alle Eingaben.",
                encoding="utf-8",
            )
            (root / "solution.py").write_text("def sum_values(values): return sum(values)", encoding="utf-8")

            tasks = discover_tasks(root)

        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0].title, "Aufgabe: Zahlen summieren")
        self.assertEqual(tasks[0].statement_path, "README.md")
        self.assertEqual([source.path for source in tasks[0].source_files], ["solution.py"])


if __name__ == "__main__":
    unittest.main()
