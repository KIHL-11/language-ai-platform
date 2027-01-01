#!/usr/bin/env python3
"""Unit tests for deploy/scripts/check-uv-pins.py (offline).

  python3 deploy/scripts/test_check_uv_pins.py [-v]
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
_TOOL = os.environ.get("LAP_CHECK_UV_PINS", os.path.join(HERE, "check-uv-pins.py"))  # mutation-sec07.py
_loader = importlib.machinery.SourceFileLoader("check_uv_pins", _TOOL)
_spec = importlib.util.spec_from_loader("check_uv_pins", _loader)
C = importlib.util.module_from_spec(_spec)
_loader.exec_module(C)

X86, ARM = "a" * 64, "b" * 64
LOCKS = f"UV_EXPECTED=0.13.17\nUV_SHA256_X86_64={X86}\nUV_SHA256_AARCH64={ARM}\n"
LITERAL = f"""jobs:
  locks:
    steps:
      - uses: astral-sh/setup-uv@v6
        with:
          version: '0.13.17'
          checksum: '{X86}'
          enable-cache: false
      - name: next
        run: true
"""
MATRIX = f"""jobs:
  build:
    strategy:
      matrix:
        include:
          - arch: x86_64
            runner: ubuntu-24.04
            uv_sha256: {X86}
          - arch: aarch64
            runner: ubuntu-24.04-arm
            uv_sha256: '{ARM}'
    steps:
      - name: uv
        uses: astral-sh/setup-uv@v6
        with:
          version: "0.13.17"
          checksum: ${{{{ matrix.uv_sha256 }}}}
"""


class CheckUvPins(unittest.TestCase):
    def repo(self, files):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        os.makedirs(os.path.join(d.name, "deploy/scripts"))
        os.makedirs(os.path.join(d.name, ".github/workflows"))
        with open(os.path.join(d.name, "deploy/scripts/compile-locks.sh"), "w") as f:
            f.write(LOCKS)
        for name, text in files.items():
            with open(os.path.join(d.name, ".github/workflows", name), "w") as f:
                f.write(text)
        return d.name

    def findings(self, files):
        with contextlib.redirect_stdout(io.StringIO()):
            return C.check(self.repo(files))

    def test_literal_and_matrix_pins_pass(self):
        self.assertEqual(self.findings({"a.yml": LITERAL, "b.yaml": MATRIX}), [])

    def test_unquoted_version_is_accepted(self):
        self.assertEqual(self.findings({"a.yml": LITERAL.replace("'0.13.17'", "0.13.17")}), [])

    def test_missing_or_other_version_is_refused(self):
        for text in (LITERAL.replace("          version: '0.13.17'\n", ""), LITERAL.replace("0.13.17", "0.13.16")):
            self.assertTrue(any("version" in f for f in self.findings({"a.yml": text})))

    def test_missing_or_unknown_checksum_is_refused(self):
        no_sum = LITERAL.replace(f"          checksum: '{X86}'\n", "")
        self.assertTrue(any("no checksum" in f for f in self.findings({"a.yml": no_sum})))
        other = LITERAL.replace(X86, "c" * 64)
        self.assertTrue(any("not a pinned" in f for f in self.findings({"a.yml": other})))

    def test_yaml_extension_is_scanned(self):
        # reviewer mutant U1: the finding must come from the .yaml file itself
        no_sum = LITERAL.replace(f"          checksum: '{X86}'\n", "")
        found = self.findings({"a.yml": LITERAL, "b.yaml": no_sum})
        self.assertTrue(any(f.startswith(".github/workflows/b.yaml:") and "no checksum" in f for f in found), found)

    def test_matrix_checksum_must_match_its_arch(self):
        swapped = MATRIX.replace(f"uv_sha256: {X86}", "uv_sha256: SWAP").replace(f"'{ARM}'", f"'{X86}'").replace("SWAP", ARM)
        self.assertEqual(len(self.findings({"b.yml": swapped})), 2)
        missing = MATRIX.replace(f"            uv_sha256: {X86}\n", "").replace(f"            uv_sha256: '{ARM}'\n", "")
        self.assertEqual(len([f for f in self.findings({"b.yml": missing}) if "does not set uv_sha256" in f]), 2)

    def test_every_matrix_entry_must_pin_its_checksum(self):
        # U-1: one more include entry without the key (or with it empty) would
        # give setup-uv an empty checksum, which skips verification silently
        extra = MATRIX.replace("    steps:\n", "          - arch: x86_64\n            runner: ubuntu-24.04\n    steps:\n")
        found = self.findings({"b.yml": extra})
        self.assertEqual(len(found), 1, found)
        self.assertIn("does not set uv_sha256", found[0])
        empty = MATRIX.replace(f"uv_sha256: {X86}", "uv_sha256: ''")
        self.assertTrue(any("does not set uv_sha256" in f for f in self.findings({"b.yml": empty})))
        axis = MATRIX.replace("        include:\n", f"        uv_sha256: ['{X86}']\n        include:\n")
        self.assertTrue(any("matrix axis uv_sha256" in f for f in self.findings({"b.yml": axis})))

    def test_matrix_of_another_job_is_not_read(self):
        # the entries must come from the job that runs this setup-uv step
        other = "jobs:\n  other:\n    strategy:\n      matrix:\n        include:\n          - arch: x86_64\n            uv_sha256: x\n" \
                "    steps:\n      - run: true\n" + MATRIX.split("jobs:\n", 1)[1]
        self.assertEqual(self.findings({"b.yml": other}), [])
        no_own = "jobs:\n  other:\n" + MATRIX.split("jobs:\n  build:\n", 1)[1].split("    steps:\n")[0] + \
                 "    steps:\n      - run: true\n  build:\n    steps:\n" + MATRIX.split("    steps:\n", 1)[1]
        self.assertTrue(any("no include entries" in f for f in self.findings({"b.yml": no_own})))

    def test_owner_case_and_flow_mapping_steps_are_checked(self):
        base = "jobs:\n  j:\n    steps:\n"
        for step in ("      - uses: Astral-SH/Setup-UV@v6\n", "      - {uses: astral-sh/setup-uv@v6}\n",
                     "      - {name: uv, uses: 'astral-sh/setup-uv@v6', with: {version: 0.13.17}}\n"):
            self.assertTrue(any("no checksum" in f for f in self.findings({"a.yml": LITERAL, "c.yml": base + step})), step)
        ok = f"      - {{uses: astral-sh/setup-uv@v6, with: {{version: '0.13.17', checksum: {X86}}}}}\n"
        self.assertEqual(self.findings({"c.yml": base + ok}), [])
        multi = "      - {uses: astral-sh/setup-uv@v6,\n          with: {version: 0.13.17}}\n"
        self.assertTrue(any("multi-line flow" in f for f in self.findings({"c.yml": base + multi})))

    def test_uv_installed_in_a_run_step_is_refused(self):
        base = "jobs:\n  j:\n    steps:\n"
        for run in ("pip install uv", "python3 -m pip install --user 'uv==0.13.17'", "pipx install uv",
                    "curl -LsSf https://astral.sh/uv/install.sh | sh"):
            found = self.findings({"a.yml": LITERAL, "c.yml": base + f"      - run: {run}\n"})
            self.assertTrue(any("outside astral-sh/setup-uv" in f for f in found), run)
        for run in ("uv pip install --no-cache x", "pip install uvicorn", "python3 -m pip install --user checkov",
                    "uv pip compile a.in  # not: pip install uv"):
            self.assertEqual(self.findings({"a.yml": LITERAL, "c.yml": base + f"      - run: {run}\n"}), [], run)

    def test_composite_actions_are_scanned(self):
        action = "runs:\n  using: composite\n  steps:\n    - uses: astral-sh/setup-uv@v6\n"
        d = self.repo({"a.yml": LITERAL})
        os.makedirs(os.path.join(d, ".github/actions/x"))
        with open(os.path.join(d, ".github/actions/x/action.yml"), "w") as f:
            f.write(action)
        with contextlib.redirect_stdout(io.StringIO()):
            found = C.check(d)
        self.assertTrue(any(".github/actions/x/action.yml" in f and "no checksum" in f for f in found), found)

    def test_next_step_keys_are_not_read_as_this_steps(self):
        # a checksum in a LATER step must not satisfy this one
        text = LITERAL.replace(f"          checksum: '{X86}'\n", "") + f"        with:\n          checksum: '{X86}'\n"
        self.assertTrue(any("no checksum" in f for f in self.findings({"a.yml": text})))

    def test_no_setup_uv_at_all_is_a_finding(self):
        self.assertTrue(self.findings({"a.yml": "jobs: {}\n"}))


if __name__ == "__main__":
    unittest.main()
