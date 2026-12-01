"""Exercise the inventory CLI with synthetic JARs."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile


SCRIPT = Path(__file__).with_name("inventory.py")
PREFIX = "META-INF/native-image/"


class InventoryTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def jar(self, name, entries):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(path, "w") as archive:
            for resource, content in entries.items():
                archive.writestr(resource, content)
        return path

    def run_inventory(self, *paths):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *map(str, paths)],
            capture_output=True, text=True, check=False,
        )

    def test_inventory(self):
        provider = PREFIX + "org.example/provider/"
        properties = provider + "native-image.properties"
        unified = provider + "reachability-metadata.json"
        legacy = PREFIX + "other/reflect-config.json"
        first = self.jar("first/provider.jar", {
            provider: "",
            unified: "{}",
            properties: (
                "# Args=--initialize-at-build-time=Ignored\n"
                "Args : --initialize-at-build-time=org.example.Early \\\n"
                "    -Dlabel=provider's -Dpath=provider\\\\ --initialize-at-run-time=org.example.Late\n"
                "Other=--initialize-at-run-time=Ignored\n"
            ),
        })
        second = self.jar("second/provider.jar", {legacy: "[]"})
        empty = self.jar("plain.jar", {"META-INF/MANIFEST.MF": ""})

        result = self.run_inventory(first, second, empty)
        reordered = self.run_inventory(empty, second, first)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(reordered.returncode, 0, reordered.stderr)
        self.assertEqual(result.stdout, reordered.stdout)

        def digest(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()

        self.assertNotEqual(digest(first), digest(second))
        expected = [
            {"filename": first.name, "sha256": digest(first), "resources": [
                {"path": properties, "initialization_options": [
                    "--initialize-at-build-time=org.example.Early",
                    "--initialize-at-run-time=org.example.Late",
                ]},
                {"path": unified},
            ]},
            {"filename": second.name, "sha256": digest(second), "resources": [
                {"path": legacy},
            ]},
            {"filename": empty.name, "sha256": digest(empty), "resources": []},
        ]
        expected.sort(key=lambda archive: (archive["filename"], archive["sha256"]))
        self.assertEqual(json.loads(result.stdout), {"archives": expected})

    def test_malformed_archive(self):
        malformed = self.root / "malformed.jar"
        malformed.write_bytes(b"invalid archive")
        result = self.run_inventory(self.jar("valid.jar", {}), malformed)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertIn(str(malformed), result.stderr)
        self.assertIn("zip file", result.stderr.lower())


if __name__ == "__main__":
    unittest.main()
