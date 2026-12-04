import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from App import main


class ProcessingFileRecognitionTests(unittest.TestCase):
    def test_pde_file_is_listed_and_included_in_learning_source(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "sketch.pde"
            source.write_text("void setup() { size(400, 400); }", encoding="utf-8")

            with (
                patch.object(main, "code_root", return_value=root),
                patch.object(main, "read_progress", return_value={"files": {}}),
            ):
                projects = main.projects(topic="Processing")

            self.assertEqual(projects[0]["tree"][0]["path"], "sketch.pde")
            self.assertIn("void setup()", main.learning_source(root, "code"))


if __name__ == "__main__":
    unittest.main()
