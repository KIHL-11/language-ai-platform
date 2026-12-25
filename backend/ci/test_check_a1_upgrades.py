import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from check_a1_upgrades import INDEXES, compare_reports


class CompareReportsTests(unittest.TestCase):
    def setUp(self):
        workdir = tempfile.TemporaryDirectory()
        self.addCleanup(workdir.cleanup)
        self.root = Path(workdir.name)
        self.history = self.root / "base-upgrades.txt"
        self.declarations = self.root / "head-upgrades.txt"
        self.history.write_text("")
        self.declarations.write_text("")
        for index in INDEXES:
            for side in ("base", "head"):
                self.write_report(side, index, {"Demo_Pkg": "1.0", "transitive": "3.0"})

    def write_report(self, side, index, packages):
        entries = [{"metadata": {"name": name, "version": version}}
                   for name, version in packages.items()]
        (self.root / f"{side}-{index}.json").write_text(json.dumps({"install": entries}))

    def upgrade(self, index, version="2.0+cpu", **packages):
        self.write_report("head", index, {"demo.pkg": version, "transitive": "3.0", **packages})

    def compare(self):
        return compare_reports(self.root, "base-sha", self.history, self.declarations)

    def test_exact_noop(self):
        result = self.compare()
        self.assertTrue(result["accepted"])
        self.assertTrue(result["identical"])

    def test_undeclared_difference(self):
        self.upgrade("cpu")
        self.assertEqual(self.compare()["errors"], ["cpu: no exact declaration for demo-pkg 1.0 -> 2.0+cpu"])

    def test_exact_declared_difference(self):
        self.declarations.write_text("DEMO--PKG 1.0 2.0+cpu\n")
        self.upgrade("cpu")
        self.upgrade("pypi")
        result = self.compare()
        self.assertTrue(result["accepted"])
        self.assertFalse(result["identical"])
        self.assertEqual(result["cpu"]["only_base"], ["demo-pkg==1.0"])
        self.assertEqual(result["pypi"]["only_head"], ["demo-pkg==2.0+cpu"])

    def test_exact_declaration_can_apply_to_one_index(self):
        self.declarations.write_text("demo-pkg 1.0 2.0+cpu\n")
        self.upgrade("cpu")
        self.assertTrue(self.compare()["accepted"])

    def test_extra_transitive_add_remove_differences(self):
        self.declarations.write_text("demo-pkg 1.0 2.0+cpu\n")
        self.upgrade("cpu", transitive="4.0")
        self.write_report("head", "pypi", {"demo-pkg": "1.0", "other": "1.0"})
        self.assertEqual(self.compare()["errors"], [
            "cpu: no exact declaration for transitive 3.0 -> 4.0",
            "pypi: added package other==1.0",
            "pypi: removed package transitive==3.0",
        ])

    def test_wrong_old_or_new_version(self):
        self.upgrade("cpu")
        for entry in ("demo-pkg 1.0.0 2.0+cpu", "demo-pkg 1.0 2.0"):
            with self.subTest(entry=entry):
                self.declarations.write_text(entry + "\n")
                errors = self.compare()["errors"]
                self.assertIn("cpu: no exact declaration for demo-pkg 1.0 -> 2.0+cpu", errors)
                self.assertIn(f"unused declaration for demo-pkg {entry.split()[1]} -> {entry.split()[2]}", errors)

    def test_match_on_one_index_cannot_hide_other_index_drift(self):
        self.declarations.write_text("demo-pkg 1.0 2.0+cpu\n")
        self.upgrade("cpu")
        self.upgrade("pypi", version="2.0")
        self.assertEqual(self.compare()["errors"], ["pypi: no exact declaration for demo-pkg 1.0 -> 2.0"])

    def test_unused_declaration(self):
        self.declarations.write_text("demo-pkg 1.0 2.0\n")
        self.assertEqual(self.compare()["errors"], ["unused declaration for demo-pkg 1.0 -> 2.0"])

    def test_historic_declaration_cannot_authorize_drift(self):
        historic = "demo-pkg 1.0 2.0+cpu\n"
        self.history.write_text(historic)
        self.declarations.write_text(historic)
        self.assertTrue(self.compare()["accepted"])
        self.upgrade("cpu")
        self.assertFalse(self.compare()["accepted"])

    def test_historical_entries_are_append_only(self):
        self.history.write_text("demo-pkg 0.9 1.0\nother 1.0 2.0\n")
        for prefix in ("", "demo-pkg 0.8 1.0\nother 1.0 2.0\n", "other 1.0 2.0\ndemo-pkg 0.9 1.0\n"):
            with self.subTest(prefix=prefix):
                self.declarations.write_text(prefix + "demo-pkg 1.0 2.0+cpu\n")
                self.assertIn("historical declarations", self.compare()["errors"][0])
        self.declarations.write_text(self.history.read_text() + "demo-pkg 1.0 2.0+cpu\n")
        self.upgrade("cpu")
        self.assertTrue(self.compare()["accepted"])

    def test_duplicate_declarations(self):
        for entry in ("demo.pkg 1.0 2.0", "demo.pkg 1.0 3.0"):
            with self.subTest(entry=entry):
                self.declarations.write_text(f"DEMO_PKG 1.0 2.0\n{entry}\n")
                self.assertIn("duplicate", self.compare()["errors"][0])

    def test_malformed_declarations(self):
        for entry in ("* 1.0 2.0", "demo-pkg 1.* 2.0", "demo-pkg 1.0 >=2.0",
                      "demo-pkg 1.0", "demo-pkg 1.0 2.0 extra", "demo-pkg 1.0 1.0.0"):
            with self.subTest(entry=entry):
                self.declarations.write_text(entry + "\n")
                self.assertIn(f"{self.declarations}:1:", self.compare()["errors"][0])

    def test_cli_writes_diagnostics_and_gates_on_acceptance(self):
        self.upgrade("cpu")
        cmd = [sys.executable, "-B", str(Path(__file__).with_name("check_a1_upgrades.py")),
               str(self.root), "base-sha", str(self.history), str(self.declarations)]
        for accepted in (False, True):
            with self.subTest(accepted=accepted):
                if accepted:
                    self.declarations.write_text("demo-pkg 1.0 2.0+cpu\n")
                run = subprocess.run(cmd, capture_output=True, text=True, check=False)
                self.assertEqual(run.returncode, 0 if accepted else 1, run.stderr)
                result = json.loads((self.root / "a1.json").read_text())
                self.assertEqual(json.loads(run.stdout), result)
                self.assertEqual(result["accepted"], accepted)


if __name__ == "__main__":
    unittest.main()
