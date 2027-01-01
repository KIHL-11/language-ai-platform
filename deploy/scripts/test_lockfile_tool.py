#!/usr/bin/env python3
"""Unit tests for deploy/scripts/lockfile-tool.py (no network)."""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_loader = importlib.machinery.SourceFileLoader("lockfile_tool", os.path.join(HERE, "lockfile-tool.py"))
_spec = importlib.util.spec_from_loader("lockfile_tool", _loader)
T = importlib.util.module_from_spec(_spec)
_loader.exec_module(T)

H = lambda c: "sha256:" + c * 64  # noqa: E731
OPTS = "--index-url https://pypi.org/simple\n--extra-index-url https://download.pytorch.org/whl/cpu\n\n"
FULL = OPTS + f"""fastapi==1.0 \\
    --hash={H('a')} \\
    --hash={H('b')}
    # via -r backend/requirements-core.txt
iniconfig==2.0 \\
    --hash={H('c')}
    # via pytest
packaging==26.0 \\
    --hash={H('d')}
    # via
    #   pytest
    #   rich
pytest==8.4.2 \\
    --hash={H('e')}
    # via -r backend/requirements-dev.txt
torch==2.15.0+cpu \\
    --hash={H('f')}
    # via sentence-transformers
"""
CORE = OPTS + f"""fastapi==1.0 \\
    --hash={H('a')} \\
    --hash={H('b')}
    # via
    #   -c deploy/requirements/linux-x86_64.lock.txt
    #   -r backend/requirements-core.txt
packaging==26.0 \\
    --hash={H('d')}
    # via -c deploy/requirements/linux-x86_64.lock.txt
"""


class LockfileToolTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def write(self, name, text):
        path = os.path.join(self.d.name, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = T.main(list(args))
        return rc, out.getvalue()

    def test_subset_accepts_same_versions_and_hashes(self):
        rc, out = self.run_main("subset", self.write("f", FULL), self.write("c", CORE))
        self.assertEqual(rc, 0, out)
        self.assertIn("2 of 5 packages, 3 hashes identical", out)

    def test_subset_refuses_other_version(self):
        rc, out = self.run_main("subset", self.write("f", FULL), self.write("c", CORE.replace("fastapi==1.0", "fastapi==1.1")))
        self.assertEqual(rc, 1)
        self.assertIn("fastapi: core 1.1 != full 1.0", out)

    def test_subset_refuses_missing_or_extra_hash(self):
        for core in (CORE.replace(f" \\\n    --hash={H('b')}", ""),
                     CORE.replace(f"--hash={H('d')}", f"--hash={H('d')} \\\n    --hash={H('9')}")):
            rc, out = self.run_main("subset", self.write("f", FULL), self.write("c", core))
            self.assertEqual(rc, 1, core)
            self.assertIn("hash sets differ", out)

    def test_subset_refuses_package_not_in_full(self):
        core = CORE + f"evil==1.0 \\\n    --hash={H('7')}\n"
        rc, out = self.run_main("subset", self.write("f", FULL), self.write("c", core))
        self.assertEqual(rc, 1)
        self.assertIn("evil==1.0 is not in the full lock", out)

    def test_subset_refuses_other_index_options(self):
        core = CORE.replace("--extra-index-url https://download.pytorch.org/whl/cpu\n", "")
        rc, out = self.run_main("subset", self.write("f", FULL), self.write("c", core))
        self.assertEqual(rc, 1)
        self.assertIn("index options differ", out)

    def test_unhashed_entry_is_refused(self):
        with self.assertRaises(SystemExit):
            T.parse(self.write("c", OPTS + "fastapi==1.0\n"))

    def test_duplicate_entry_is_refused(self):
        # L5: a second entry for a package must not silently replace the first
        # (nor merge its hashes); also when the spellings differ (L6)
        for dup in ("fastapi==1.0", "FastAPI==1.0", "fastapi==9.9"):
            with self.assertRaisesRegex(SystemExit, "fastapi listed twice", msg=dup):
                T.parse(self.write("c", CORE + f"{dup} \\\n    --hash={H('7')}\n"))

    def test_names_are_normalised(self):
        # L6: case and "_" spellings name the same package in both locks
        full = FULL.replace("fastapi==1.0", "FastAPI==1.0")
        core = CORE.replace("packaging==26.0", "Packaging==26.0")
        entries, _ = T.parse(self.write("f", full))
        self.assertIn("fastapi", entries)
        rc, out = self.run_main("subset", self.write("f", full), self.write("c", core))
        self.assertEqual(rc, 0, out)
        entries, _ = T.parse(self.write("u", OPTS + f"typing_extensions==4.0 \\\n    --hash={H('1')}\n"))
        self.assertEqual(list(entries), ["typing-extensions"])

    def test_test_overlay_is_the_pytest_closure_minus_core(self):
        rc, out = self.run_main("test-overlay", self.write("f", FULL), self.write("c", CORE))
        self.assertEqual(rc, 0)
        names = [line.split("==")[0] for line in out.splitlines() if "==" in line]
        self.assertEqual(names, ["iniconfig", "pytest"])  # packaging is already in CORE, torch is not pytest's
        self.assertTrue(out.startswith("--index-url https://pypi.org/simple\n"))

    def test_split_separates_sdist_builds_and_keeps_hashes(self):
        full = self.write("f", FULL)
        b, sd = os.path.join(self.d.name, "b.lock"), os.path.join(self.d.name, "s.lock")
        rc, out = self.run_main("split", full, "Packaging", b, sd)
        self.assertEqual(rc, 0, out)
        bin_entries, bin_opts = T.parse(b)
        sd_entries, sd_opts = T.parse(sd)
        all_entries, opts = T.parse(full)
        self.assertEqual(bin_opts, opts)
        self.assertEqual(sd_opts, opts)
        self.assertEqual(list(sd_entries), ["packaging"])
        self.assertEqual(sorted(bin_entries), sorted(set(all_entries) - {"packaging"}))
        for name, e in {**bin_entries, **sd_entries}.items():  # nothing dropped or altered
            self.assertEqual((e["version"], e["hashes"]), (all_entries[name]["version"], all_entries[name]["hashes"]))
        rc, out = self.run_main("split", full, "packaging,not-there", b, sd)
        self.assertEqual(rc, 1)
        self.assertIn("not-there", out)
        rc, out = self.run_main("split", full, "", b, sd)
        self.assertEqual(rc, 1)

    def test_comments_only(self):
        diff = "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-    # via -r backend/requirements.txt\n+    # via -r backend/requirements-core.txt\n"
        rc, out = self.run_main("comments-only", self.write("d", diff))
        self.assertEqual(rc, 0, out)
        rc, out = self.run_main("comments-only", self.write("d", diff + f"-    --hash={H('a')}\n+    --hash={H('b')}\n"))
        self.assertEqual(rc, 1)
        self.assertIn("2 pin/hash/option", out)


if __name__ == "__main__":
    unittest.main()
