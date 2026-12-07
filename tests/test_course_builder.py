import copy
import json
import tempfile
import unittest
from pathlib import Path

from App.course_builder import (
    GENERATOR_VERSION,
    MAX_SOURCE_CHARS,
    MAX_SOURCE_FILES,
    SourceFile,
    CourseValidationError,
    NO_STATEMENT_TEXT,
    TaskDiscoveryError,
    validate_course,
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


LESSON_FIELDS = {
    "task_id", "order", "statement", "code_context", "title", "summary", "content", "example", "exercise", "quiz",
    "animation_steps", "sections", "knowledge_test", "programming_tasks", "assessment",
}


def section(lesson, title):
    return next(item for item in lesson["sections"] if item["title"] == title)


def recognized_concepts(lesson):
    return section(lesson, "Erkannte Konzepte")["content"]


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
            {
                "topic", "mode", "source_path", "generated_at", "lessons",
                "generator_version", "task_inventory_hash", "_assessment_specs",
            },
        )
        self.assertEqual(restored["topic"], "Processing Basics")
        self.assertEqual(restored["mode"], "code")
        self.assertEqual(restored["source_path"], "Code/Processing")
        self.assertTrue(restored["generated_at"])
        self.assertEqual(restored["generator_version"], GENERATOR_VERSION)
        self.assertRegex(restored["task_inventory_hash"], r"^[0-9a-f]{64}$")
        self.assertEqual(len(restored["lessons"]), 1)
        lesson = restored["lessons"][0]
        self.assertEqual(set(lesson), LESSON_FIELDS)
        self.assertEqual(set(restored["_assessment_specs"]), {lesson["task_id"]})
        for field in ("title", "summary", "content", "example", "exercise", "quiz"):
            self.assertTrue(lesson[field], field)
        self.assertEqual(lesson["animation_steps"], [])

    def test_task_without_recognized_concepts_says_so(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "notes.pde").write_text("// setup and draw are not code here\n", encoding="utf-8")
            (root / "README.md").write_text("Documentation only.", encoding="utf-8")

            course = build_course(root, "Unbekanntes Projekt")

        self.assertEqual(len(course["lessons"]), 1)
        lesson = course["lessons"][0]
        self.assertEqual(lesson["title"], root.name)
        self.assertIn("kein unterstütztes Sprachkonzept", recognized_concepts(lesson))
        self.assertNotIn("Processing: setup()", lesson["content"])
        self.assertNotIn("Processing: draw()", lesson["content"])
        self.assertEqual(lesson["animation_steps"], [])

    def test_program_files_come_before_markdown_and_explicit_limits_are_respected(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "a.pde").write_text("void setup() {}", encoding="utf-8")
            (root / "b.pde").write_text("void draw() {}", encoding="utf-8")
            (root / "c.py").write_text("def main(): pass", encoding="utf-8")
            (root / "d.js").write_text("function main() {}", encoding="utf-8")
            (root / "README.md").write_text("README content " * 1000, encoding="utf-8")

            selected = select_source_files(root)
            limited = select_source_files(root, max_files=2, max_chars=32)

        self.assertIsNone(MAX_SOURCE_FILES)
        self.assertIsNone(MAX_SOURCE_CHARS)
        self.assertEqual(len(selected), 5)
        self.assertEqual(
            [source.extension for source in selected],
            [".pde", ".pde", ".py", ".js", ".md"],
        )
        self.assertLessEqual(len(limited), 2)
        self.assertLessEqual(sum(len(source.content) for source in limited), 32)
        self.assertTrue(all(source.extension != ".md" for source in limited))

    def test_mixed_processing_python_and_javascript_sources_form_one_lesson(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "sketch.pde").write_text("void setup() {}\n", encoding="utf-8")
            (root / "script.py").write_text("def calculate(value):\n    return value\n", encoding="utf-8")
            (root / "app.js").write_text("class Widget {}\n", encoding="utf-8")
            (root / "README.md").write_text("Documentation only.", encoding="utf-8")

            course = build_course(root, "Mixed project")

        self.assertEqual(len(course["lessons"]), 1)
        lesson = course["lessons"][0]
        self.assertEqual(set(lesson), LESSON_FIELDS)
        self.assertEqual(lesson["title"], root.name)
        concepts = recognized_concepts(lesson)
        self.assertIn("Processing: setup()", concepts)
        self.assertIn("Python: Funktionen", concepts)
        self.assertIn("JavaScript: Klassen", concepts)
        for filename in ("sketch.pde", "script.py", "app.js"):
            self.assertIn(f"{filename}:", lesson["example"])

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
            restored = json.loads(json.dumps(course, ensure_ascii=False))

        self.assertEqual(len(restored["lessons"]), 1)
        lesson = restored["lessons"][0]
        concepts = recognized_concepts(lesson)
        for real in ("Processing: setup()", "Python: Funktionen", "JavaScript: Klassen"):
            self.assertIn(real, concepts)
        for imaginary in (
            "Processing: Klassen", "Processing: Bedingungen",
            "Python: Klassen", "Python: while-Schleifen", "Python: for-Schleifen",
            "JavaScript: Funktionen", "JavaScript: Bedingungen",
            "JavaScript: while-Schleifen", "JavaScript: for-Schleifen",
        ):
            self.assertNotIn(imaginary, concepts)
        for filename, source in source_texts.items():
            self.assertIn(f"{filename}:\n{source.strip()}", lesson["example"])

    def test_processing_classic_and_for_each_loops_are_recognized_separately(self):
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

        concepts = recognized_concepts(course["lessons"][0])
        self.assertIn(
            "Processing: for-Schleifen — erkannt in sketch.pde: for (int i = 0; i < 3; i++) {}",
            concepts,
        )
        self.assertIn(
            "Processing: for-each-Schleifen — erkannt in sketch.pde: for (Particle item : particles) {}",
            concepts,
        )

    def test_javascript_classic_and_for_of_loops_are_recognized_separately(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            (root / "loops.js").write_text(
                "for (let index = 0; index < values.length; index++) {}\n"
                "for (const value of values) {}\n",
                encoding="utf-8",
            )

            course = build_course(root, "JavaScript loops")

        concepts = recognized_concepts(course["lessons"][0])
        self.assertIn(
            "JavaScript: for-Schleifen — erkannt in loops.js: "
            "for (let index = 0; index < values.length; index++) {}",
            concepts,
        )
        self.assertIn(
            "JavaScript: for...of-Schleifen — erkannt in loops.js: for (const value of values) {}",
            concepts,
        )


class TaskToLessonMappingTests(unittest.TestCase):
    """Jede erkannte Aufgabe muss genau eine eigene Lektion ergeben."""

    TASK_COUNT = 30

    def build(self, files, encoding="utf-8"):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "projekt"
            for relative_path, content in files.items():
                path = root / relative_path
                path.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(content, bytes):
                    path.write_bytes(content)
                else:
                    path.write_text(content, encoding=encoding)
            return build_course(root, "Aufgaben")

    def assert_one_lesson_per_task(self, course, expected_titles):
        lessons = course["lessons"]
        self.assertEqual(len(lessons), len(expected_titles))
        self.assertEqual([lesson["title"] for lesson in lessons], expected_titles)
        task_ids = [lesson["task_id"] for lesson in lessons]
        self.assertEqual(len(set(task_ids)), len(task_ids))
        self.assertEqual(set(course["_assessment_specs"]), set(task_ids))

    def numbered(self, prefix):
        return [f"{prefix}{index:02d}" for index in range(1, self.TASK_COUNT + 1)]

    def test_thirty_task_folders_give_thirty_lessons(self):
        names = self.numbered("Aufgabe")
        course = self.build({f"{name}/sketch.pde": "void draw() {}\n" for name in names})
        self.assert_one_lesson_per_task(course, names)

    def test_collection_folder_named_like_a_task_does_not_merge_tasks(self):
        for container, prefix in (("Aufgaben", "Aufgabe"), ("Tasks", "task_")):
            with self.subTest(container=container):
                names = self.numbered(prefix)
                files = {f"{container}/{name}/main.py": "x = 1\n" for name in names}
                files[f"{container}/README.md"] = "Übersicht über alle Aufgaben."
                course = self.build(files)
                self.assert_one_lesson_per_task(course, names)

    def test_task_without_usable_code_is_not_skipped(self):
        names = self.numbered("Aufgabe")
        files = {f"{name}/sketch.pde": "void draw() {}\n" for name in names[:-3]}
        files[f"{names[-3]}/README.md"] = "# Aufgabe\nNur die Aufgabenstellung, noch kein Code."
        files[f"{names[-2]}/sketch.pde"] = ""
        files[f"{names[-1]}/sketch.pde"] = "// Größe\n".encode("latin-1")
        course = self.build(files)
        self.assert_one_lesson_per_task(course, names)
        readme_only = course["lessons"][-3]
        self.assertIn("Nur die Aufgabenstellung", readme_only["summary"])

    def test_nested_task_folders_stay_separate_lessons(self):
        course = self.build({
            "Aufgabe1/README.md": "Hauptaufgabe",
            "Aufgabe1/a.pde": "void draw() {}\n",
            "Aufgabe1/Teil_b/Aufgabe1b/README.md": "Teilaufgabe",
            "Aufgabe1/Teil_b/Aufgabe1b/b.pde": "void setup() {}\n",
        })
        self.assert_one_lesson_per_task(course, ["Aufgabe1", "Aufgabe1b"])
        outer, inner = course["lessons"]
        self.assertEqual(outer["summary"], "Hauptaufgabe")
        self.assertIn("a.pde", outer["example"])
        self.assertNotIn("b.pde", outer["example"])
        self.assertEqual(inner["summary"], "Teilaufgabe")
        self.assertIn("b.pde", inner["example"])

    def test_statement_files_side_by_side_are_matched_to_their_code(self):
        names = self.numbered("Aufgabe")
        files = {}
        for index, name in enumerate(names, start=1):
            files[f"{name}.md"] = f"Beschreibung {index}"
            files[f"{name}_loesung.py"] = f"value = {index}\n"
        course = self.build(files)
        self.assert_one_lesson_per_task(course, names)
        for index, lesson in enumerate(course["lessons"], start=1):
            self.assertEqual(lesson["summary"], f"Beschreibung {index}")
            self.assertIn(f"value = {index}", lesson["example"])
            self.assertEqual(lesson["example"].count("_loesung.py:"), 1)

    def test_similar_statement_names_are_not_confused(self):
        course = self.build({
            "Aufgabe1.md": "Eins",
            "Aufgabe11.md": "Elf",
            "Aufgabe1_loesung.py": "eins = 1\n",
            "Aufgabe11_loesung.py": "elf = 11\n",
        })
        lessons = {lesson["title"]: lesson for lesson in course["lessons"]}
        self.assertEqual(set(lessons), {"Aufgabe1", "Aufgabe11"})
        self.assertIn("eins = 1", lessons["Aufgabe1"]["example"])
        self.assertNotIn("elf = 11", lessons["Aufgabe1"]["example"])
        self.assertIn("elf = 11", lessons["Aufgabe11"]["example"])

    def test_unassignable_code_next_to_several_statements_is_an_error(self):
        with self.assertRaises(TaskDiscoveryError):
            self.build({
                "Aufgabe1.md": "Eins",
                "Aufgabe2.md": "Zwei",
                "helper.py": "x = 1\n",
            })


class LessonStructureTests(unittest.TestCase):
    """Jede Lektion braucht ID, Reihenfolge, Aufgabenstellung, Code-Kontext und Prüfungen."""

    def build(self, files):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory) / "projekt"
            for relative_path, content in files.items():
                path = root / relative_path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            return build_course(root, "Struktur")

    def course_with_thirty_tasks(self):
        files = {}
        for index in range(1, 31):
            files[f"Aufgabe{index:02d}/README.md"] = f"Zeichne {index} Kreise."
            files[f"Aufgabe{index:02d}/sketch.pde"] = f"void draw() {{\n  for (int i = 0; i < {index}; i++) {{}}\n}}\n"
        return self.build(files)

    def test_every_lesson_is_complete(self):
        course = self.course_with_thirty_tasks()
        validate_course(course)
        lessons = course["lessons"]
        self.assertEqual([lesson["order"] for lesson in lessons], list(range(1, 31)))
        self.assertEqual(len({lesson["task_id"] for lesson in lessons}), 30)
        for index, lesson in enumerate(lessons, start=1):
            self.assertEqual(lesson["statement"]["text"], f"Zeichne {index} Kreise.")
            self.assertEqual(lesson["statement"]["source"], f"Aufgabe{index:02d}/README.md")
            self.assertEqual(lesson["code_context"], [{
                "path": f"Aufgabe{index:02d}/sketch.pde",
                "language": "processing",
                "content": f"void draw() {{\n  for (int i = 0; i < {index}; i++) {{}}\n}}\n",
            }])
            specs = course["_assessment_specs"][lesson["task_id"]]
            self.assertTrue(lesson["knowledge_test"])
            self.assertEqual({question["id"] for question in lesson["knowledge_test"]}, set(specs["knowledge_test"]))
            self.assertTrue(lesson["programming_tasks"])
            self.assertEqual(
                [item["id"] for item in lesson["programming_tasks"]],
                [item["id"] for item in specs["programming_tasks"]],
            )

    def test_missing_statement_and_missing_code_are_marked_explicitly(self):
        course = self.build({
            "Aufgabe1/sketch.pde": "void draw() {}\n",
            "Aufgabe2/README.md": "Nur Text.",
        })
        without_statement, without_code = course["lessons"]
        self.assertEqual(without_statement["statement"], {"text": NO_STATEMENT_TEXT, "source": ""})
        self.assertEqual(without_code["statement"], {"text": "Nur Text.", "source": "Aufgabe2/README.md"})
        self.assertEqual(without_code["code_context"], [])

    def test_answer_options_do_not_reveal_the_solution(self):
        course = self.course_with_thirty_tasks()
        correct_positions = set()
        for lesson in course["lessons"]:
            answers = course["_assessment_specs"][lesson["task_id"]]["knowledge_test"]
            for question in lesson["knowledge_test"]:
                option_ids = [option["id"] for option in question["options"]]
                self.assertEqual(option_ids, ["a", "b", "c"][:len(option_ids)])
                self.assertNotIn("correct", json.dumps(question))
                correct_positions.add(option_ids.index(answers[question["id"]]["correct_option"]))
        self.assertGreater(len(correct_positions), 1)

    def test_correct_answer_still_points_to_the_right_text(self):
        course = self.build({"Aufgabe1/loop.pde": "void draw() {\n  for (int i = 0; i < 3; i++) {}\n}\n"})
        lesson = course["lessons"][0]
        answers = course["_assessment_specs"][lesson["task_id"]]["knowledge_test"]
        logic = next(question for question in lesson["knowledge_test"] if question["id"] == "programming-logic")
        correct = next(option for option in logic["options"] if option["id"] == answers["programming-logic"]["correct_option"])
        self.assertEqual(correct["text"], answers["programming-logic"]["feedback"])

    def test_course_building_is_deterministic(self):
        first = self.course_with_thirty_tasks()
        second = self.course_with_thirty_tasks()
        self.assertEqual(first["lessons"], second["lessons"])
        self.assertEqual(first["_assessment_specs"], second["_assessment_specs"])

    def test_validation_reports_each_missing_part(self):
        valid = self.build({"Aufgabe1/a.pde": "void draw() {}\n", "Aufgabe2/b.pde": "void setup() {}\n"})

        def spec(course, index=0):
            return course["_assessment_specs"][course["lessons"][index]["task_id"]]

        breakages = {
            "keine ID": lambda c: c["lessons"][0].pop("task_id"),
            "nicht eindeutig": lambda c: c["lessons"][1].update(task_id=c["lessons"][0]["task_id"]),
            "Reihenfolge": lambda c: c["lessons"][1].update(order=5),
            "keine Aufgabenstellung": lambda c: c["lessons"][0].update(statement={"text": " ", "source": ""}),
            "kein Code-Kontext": lambda c: c["lessons"][0].pop("code_context"),
            "Code-Kontext ist unvollständig": lambda c: c["lessons"][0]["code_context"][0].pop("content"),
            "kein Wissenstest": lambda c: c["lessons"][0].update(knowledge_test=[]),
            "keine gültige Musterlösung": lambda c: spec(c)["knowledge_test"].clear(),
            "keine Programmieraufgabe": lambda c: c["lessons"][0].update(programming_tasks=[]),
            "passen nicht zusammen": lambda c: spec(c)["programming_tasks"].pop(),
            "keine Prüfungsdaten": lambda c: c["_assessment_specs"].pop(c["lessons"][0]["task_id"]),
        }
        for expected_message, breakage in breakages.items():
            with self.subTest(expected_message):
                broken = copy.deepcopy(valid)
                breakage(broken)
                with self.assertRaises(CourseValidationError) as raised:
                    validate_course(broken)
                self.assertIn(expected_message, str(raised.exception))


class OneToOneLessonCountTests(unittest.TestCase):
    """N erkannte Aufgaben ergeben genau N Lektionen: in derselben Reihenfolge,
    mit derselben ID und nur mit dem eigenen Code."""

    LANGUAGES = (
        ("sketch.pde", "void draw() {{ int value = {index}; }}\n"),
        ("main.py", "value = {index}\n"),
        ("app.js", "const value = {index};\n"),
    )

    def project(self, files):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        root = Path(temporary_directory.name) / "projekt"
        for relative_path, content in files.items():
            path = root / relative_path
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        return root

    def task_folders(self, count, container=""):
        files = {}
        for index in range(1, count + 1):
            filename, template = self.LANGUAGES[index % len(self.LANGUAGES)]
            folder = f"{container}Aufgabe{index:02d}"
            files[f"{folder}/README.md"] = f"Aufgabe Nummer {index}"
            files[f"{folder}/{filename}"] = template.format(index=index)
        return files

    def assert_one_to_one(self, root, expected_count, mode="code"):
        tasks = discover_tasks(root)
        course = build_course(root, "Zuordnung", mode)
        lessons = course["lessons"]
        self.assertEqual(len(tasks), expected_count)
        self.assertEqual(len(lessons), expected_count)
        self.assertEqual([lesson["task_id"] for lesson in lessons], [task.task_id for task in tasks])
        self.assertEqual([lesson["title"] for lesson in lessons], [task.title for task in tasks])
        self.assertEqual([lesson["order"] for lesson in lessons], list(range(1, expected_count + 1)))
        self.assertEqual(len({lesson["task_id"] for lesson in lessons}), expected_count)
        self.assertEqual(list(course["_assessment_specs"]), [task.task_id for task in tasks])
        for task, lesson in zip(tasks, lessons):
            self.assertEqual(
                [item["path"] for item in lesson["code_context"]],
                [source.path for source in task.source_files],
            )
        return course

    def test_task_count_equals_lesson_count_for_different_sizes(self):
        for count in (1, 2, 3, 10, 29, 30, 31):
            with self.subTest(count=count):
                self.assert_one_to_one(self.project(self.task_folders(count)), count)

    def test_thirty_tasks_keep_their_own_statement_and_code(self):
        course = self.assert_one_to_one(self.project(self.task_folders(30)), 30)
        for index, lesson in enumerate(course["lessons"], start=1):
            self.assertEqual(lesson["title"], f"Aufgabe{index:02d}")
            self.assertEqual(lesson["statement"]["text"], f"Aufgabe Nummer {index}")
            self.assertEqual(len(lesson["code_context"]), 1)
            self.assertIn(f"value = {index}", lesson["code_context"][0]["content"])
            source = lesson["code_context"][0]
            self.assertEqual(lesson["example"], f"{source['path']}:\n{source['content'].strip()}")

    def test_thirty_tasks_in_theory_mode(self):
        self.assert_one_to_one(self.project(self.task_folders(30)), 30, mode="theory")

    def test_thirty_tasks_spread_over_several_collection_folders(self):
        files = {}
        for container, first in (("Woche1", 1), ("Woche2", 11), ("Aufgaben", 21)):
            for index in range(first, first + 10):
                files[f"{container}/Aufgabe{index:02d}/main.py"] = f"value = {index}\n"
        course = self.assert_one_to_one(self.project(files), 30)
        self.assertEqual(
            sorted(lesson["title"] for lesson in course["lessons"]),
            [f"Aufgabe{index:02d}" for index in range(1, 31)],
        )

    def test_ambiguous_code_outside_task_folders_is_reported_not_merged(self):
        root = self.project({
            "Aufgabe1/c.py": "z = 3\n",
            "Woche1/a.py": "x = 1\n",
            "Woche2/b.py": "y = 2\n",
        })
        with self.assertRaises(TaskDiscoveryError):
            build_course(root, "Zuordnung")

    def test_tasks_with_the_same_folder_name_stay_separate(self):
        root = self.project({
            "Woche1/Aufgabe1/main.py": "eins = 1\n",
            "Woche2/Aufgabe1/main.py": "zwei = 2\n",
        })
        course = self.assert_one_to_one(root, 2)
        self.assertEqual([lesson["title"] for lesson in course["lessons"]], ["Aufgabe1", "Aufgabe1"])
        self.assertIn("eins = 1", course["lessons"][0]["example"])
        self.assertIn("zwei = 2", course["lessons"][1]["example"])

    def test_thirty_manifest_tasks_give_thirty_lessons_in_manifest_order(self):
        files = {}
        entries = []
        for index in range(30, 0, -1):
            files[f"src/loesung_{index:02d}.py"] = f"value = {index}\n"
            entries.append({
                "id": f"aufgabe-{index:02d}",
                "title": f"Manifest-Aufgabe {index}",
                "statement_text": f"Beschreibung {index}",
                "files": [f"src/loesung_{index:02d}.py"],
            })
        files["learning_tasks.json"] = json.dumps({"tasks": entries})
        course = self.assert_one_to_one(self.project(files), 30)
        self.assertEqual(
            [lesson["task_id"] for lesson in course["lessons"]],
            [f"aufgabe-{index:02d}" for index in range(30, 0, -1)],
        )
        for lesson, index in zip(course["lessons"], range(30, 0, -1)):
            self.assertEqual(lesson["statement"]["text"], f"Beschreibung {index}")
            self.assertEqual(lesson["code_context"][0]["content"], f"value = {index}\n")

    def test_project_without_task_folders_is_exactly_one_lesson(self):
        root = self.project({"sketch.pde": "void draw() {}\n", "helper.pde": "void setup() {}\n"})
        course = self.assert_one_to_one(root, 1)
        self.assertEqual(len(course["lessons"][0]["code_context"]), 2)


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
