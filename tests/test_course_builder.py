import json
import tempfile
import unittest
from pathlib import Path

from App.course_builder import (
    GENERATOR_VERSION,
    MAX_SOURCE_CHARS,
    MAX_SOURCE_FILES,
    SourceFile,
    TaskDiscoveryError,
    build_course,
    detect_javascript_concepts,
    detect_python_concepts,
    detect_processing_concepts,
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
    "task_id", "title", "summary", "content", "example", "exercise", "quiz",
    "animation_steps", "sections", "knowledge_test", "programming_tasks",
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


if __name__ == "__main__":
    unittest.main()
