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
_loader = importlib.machinery.SourceFileLoader("check_uv_pins", os.path.join(HERE, "check-uv-pins.py"))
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
        no_sum = LITERAL.replace(f"          checksum: '{X86}'\n", "")
        self.assertTrue(self.findings({"a.yaml": no_sum}))

    def test_matrix_checksum_must_match_its_arch(self):
        swapped = MATRIX.replace(f"uv_sha256: {X86}", "uv_sha256: SWAP").replace(f"'{ARM}'", f"'{X86}'").replace("SWAP", ARM)
        self.assertEqual(len(self.findings({"b.yml": swapped})), 2)
        missing = MATRIX.replace(f"            uv_sha256: {X86}\n", "").replace(f"            uv_sha256: '{ARM}'\n", "")
        self.assertTrue(any("no matrix entry" in f for f in self.findings({"b.yml": missing})))

    def test_next_step_keys_are_not_read_as_this_steps(self):
        # a checksum in a LATER step must not satisfy this one
        text = LITERAL.replace(f"          checksum: '{X86}'\n", "") + f"        with:\n          checksum: '{X86}'\n"
        self.assertTrue(any("no checksum" in f for f in self.findings({"a.yml": text})))

    def test_no_setup_uv_at_all_is_a_finding(self):
        self.assertTrue(self.findings({"a.yml": "jobs: {}\n"}))


if __name__ == "__main__":
    unittest.main()
