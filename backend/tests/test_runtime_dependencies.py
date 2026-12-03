"""Prevent function/layer dependency drift and verify the installed versions."""
from importlib.metadata import version
from pathlib import Path
import unittest


class TestRuntimeDependencies(unittest.TestCase):
    def test_exact_function_and_layer_versions_match_installed_environment(self):
        backend = Path(__file__).resolve().parents[1]

        def pins(path):
            result = {}
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip() or line.startswith("#"):
                    continue
                self.assertEqual(line.count("=="), 1, "Every runtime dependency must be pinned")
                name, pinned = line.strip().split("==")
                self.assertEqual(version(name), pinned)
                result[name.lower()] = pinned
            return result

        self.assertEqual(pins(backend / "src/requirements.txt"), pins(backend / "layers/pillow/requirements.txt"))


if __name__ == "__main__":
    unittest.main()
