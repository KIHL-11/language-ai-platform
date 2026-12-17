#!/usr/bin/env python3
"""SEC-07 unit tests for deploy/host/bin/lap-verify-release (no root, no network).

Signature identity checks on gh's verified output (F1), structured unpack (F6),
the complete manifest incl. venv, bytecode, modes and symlinks (F3), the
downgrade gate (F7), unit/env/policy lint (F2/F8) and test-mode gating (F8).
The gh call itself and everything needing root/systemd run in CI on throwaway
VMs (validate-deployment.sh).

  python3 deploy/scripts/test_verify_release.py [-v]
"""
from __future__ import annotations

import copy
import importlib.machinery
import importlib.util
import io
import json
import os
import platform
import re
import stat
import sys
import tarfile
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.environ.get("LAP_VERIFY_RELEASE", os.path.join(HERE, "..", "host", "bin", "lap-verify-release"))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))


def load():
    loader = importlib.machinery.SourceFileLoader("lap_verify_release", TOOL)
    spec = importlib.util.spec_from_loader("lap_verify_release", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


V = load()
COMMIT = "a" * 40
POLICY = V.lint_policy(json.load(open(os.path.join(REPO, "deploy/host/trust/policy.json"))), allow_test_refs=False)
POLICY_SHA = V.sha256_file(os.path.join(REPO, "deploy/host/trust/policy.json"))


def ti(name, typ=tarfile.REGTYPE, mode=0o644, link="", size=0):
    t = tarfile.TarInfo(name)
    t.type, t.mode, t.linkname, t.size = typ, mode, link, size
    return t


def good_members(top=COMMIT):
    return [ti(top, tarfile.DIRTYPE, 0o755), ti(f"{top}/backend", tarfile.DIRTYPE, 0o755),
            ti(f"{top}/backend/app.py"), ti(f"{top}/venv", tarfile.DIRTYPE, 0o755),
            ti(f"{top}/venv/lib64", tarfile.SYMTYPE, link="lib"),
            ti(f"{top}/venv/bin", tarfile.DIRTYPE, 0o755), ti(f"{top}/venv/bin/python", mode=0o755)]


def make_release(base, rid=COMMIT, index=100, commit=COMMIT):
    root = os.path.join(base, rid)
    files = {
        "backend/app.py": "print('app')\n",
        "backend/__pycache__/app.cpython-312.pyc": "\x00pyc",
        "frontend/dist/index.html": "<html></html>\n",
        "deploy/host/bin/lap-tool": "#!/bin/sh\n",
        "venv/pyvenv.cfg": "home = /usr/bin\nversion = 3.12.3\n",
        "venv/bin/python": "\x7fELF",
        "venv/lib/python3.12/site-packages/mod.py": "X = 1\n",
        "venv/lib/python3.12/site-packages/__pycache__/mod.cpython-312.pyc": "\x00pyc2",
    }
    for rel, data in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(data)
    os.chmod(os.path.join(root, "venv/bin/python"), 0o755)
    os.chmod(os.path.join(root, "deploy/host/bin/lap-tool"), 0o755)
    os.makedirs(os.path.join(root, "backend/storage"))
    os.makedirs(os.path.join(root, "backend/media"))
    os.symlink("lib", os.path.join(root, "venv/lib64"))
    for d, _, fs in os.walk(root):
        os.chmod(d, 0o755)
    with open(os.path.join(root, V.MANIFEST), "w") as f:
        f.write(V.build_manifest(root))
    import hashlib
    info = {"commit": commit, "release_id": rid, "release_index": index, "manifest_format": 2,
            "arch": platform.machine(),
            "manifest_sha256": hashlib.sha256(open(os.path.join(root, V.MANIFEST), "rb").read()).hexdigest()}
    with open(os.path.join(root, V.RELEASE_JSON), "w") as f:
        json.dump(info, f)
    return root


def rewrite_manifest(root):
    import hashlib
    with open(os.path.join(root, V.MANIFEST), "w") as f:
        f.write(V.build_manifest(root))
    rj = os.path.join(root, V.RELEASE_JSON)
    info = json.load(open(rj))
    info["manifest_sha256"] = hashlib.sha256(open(os.path.join(root, V.MANIFEST), "rb").read()).hexdigest()
    with open(rj, "w") as f:
        json.dump(info, f)


def add_abs_hop(root, name, link):
    """venv/bin/python3 -> /usr/bin/python3.12 (allowlisted), venv/l -> bin/python3,
    <name> -> <link>; manifest and RELEASE.json regenerated (a 'signed' bad build)."""
    os.symlink("/usr/bin/python3.12", os.path.join(root, "venv/bin/python3"))
    os.symlink("bin/python3", os.path.join(root, "venv/l"))
    os.symlink(link, os.path.join(root, name))
    rewrite_manifest(root)


def write_record(state, root, rid, **over):
    """A verified record as `install` writes it outside test mode (formal policy)."""
    info = json.load(open(os.path.join(root, V.RELEASE_JSON)))
    rec = {"commit": info["commit"], "release_id": rid, "manifest_sha256": info["manifest_sha256"],
           "release_index": info["release_index"],
           "release_json_sha256": V.sha256_file(os.path.join(root, V.RELEASE_JSON)),
           "policy_sha256": POLICY_SHA, "test_mode": False, "source_ref": "refs/heads/main",
           "signer": f"https://github.com/{POLICY['signer_workflow']}@refs/heads/main", "digest": "d" * 64}
    rec.update(over)
    with open(V.record_path(state, rid), "w") as f:
        json.dump(rec, f)


def tarball(root, path):
    with tarfile.open(path, "w:gz") as tf:
        tf.add(root, arcname=os.path.basename(root))
    return path


def result(**over):
    cert = {"issuer": POLICY["oidc_issuer"],
            "sourceRepositoryURI": "https://github.com/KIHL-11/language-ai-platform",
            "sourceRepositoryRef": "refs/heads/main", "sourceRepositoryDigest": COMMIT,
            "buildSignerURI": "https://github.com/KIHL-11/language-ai-platform/.github/workflows/release-build.yml@refs/heads/main",
            "runnerEnvironment": "github-hosted"}
    cert.update(over.pop("cert", {}))
    statement = {"predicateType": POLICY["predicate_type"], "subject": [{"name": "x.tar.gz", "digest": {"sha256": "d" * 64}}]}
    statement.update(over.pop("statement", {}))
    return [{"verificationResult": {"signature": {"certificate": cert}, "statement": statement}}]


class Signature(unittest.TestCase):
    def test_formal_main_accepted(self):
        att = V.check_attestation(result(), POLICY, "d" * 64)
        self.assertEqual(att["commit"], COMMIT)

    def test_formal_tag_accepted(self):
        ref = "refs/tags/v1.2.0"
        r = result(cert={"sourceRepositoryRef": ref, "buildSignerURI": f"https://github.com/{POLICY['signer_workflow']}@{ref}"})
        self.assertEqual(V.check_attestation(r, POLICY, "d" * 64)["source_ref"], ref)

    def test_pull_request_ref_refused_by_formal_policy(self):
        ref = "refs/pull/106/merge"
        r = result(cert={"sourceRepositoryRef": ref, "buildSignerURI": f"https://github.com/{POLICY['signer_workflow']}@{ref}"})
        with self.assertRaisesRegex(V.Refused, "source ref"):
            V.check_attestation(r, POLICY, "d" * 64)

    def test_other_branch_and_lookalike_tag_refused(self):
        for ref in ("refs/heads/main-evil", "refs/heads/claude/x", "refs/tags/release-1"):
            r = result(cert={"sourceRepositoryRef": ref, "buildSignerURI": f"https://github.com/{POLICY['signer_workflow']}@{ref}"})
            with self.assertRaises(V.Refused, msg=ref):
                V.check_attestation(r, POLICY, "d" * 64)

    def test_identity_mismatches_refused(self):
        cases = {
            "repository": {"cert": {"sourceRepositoryURI": "https://github.com/evil/language-ai-platform"}},
            "signer workflow": {"cert": {"buildSignerURI": "https://github.com/KIHL-11/language-ai-platform/.github/workflows/deploy-validate.yml@refs/heads/main"}},
            "signer ref": {"cert": {"buildSignerURI": f"https://github.com/{POLICY['signer_workflow']}@refs/heads/other"}},
            "runner": {"cert": {"runnerEnvironment": "self-hosted"}},
            "issuer": {"cert": {"issuer": "https://evil.example"}},
            "commit": {"cert": {"sourceRepositoryDigest": "not-a-sha"}},
            "predicate": {"statement": {"predicateType": "https://example/other"}},
            "subject": {"statement": {"subject": [{"digest": {"sha256": "e" * 64}}]}},
        }
        for label, over in cases.items():
            with self.assertRaises(V.Refused, msg=label):
                V.check_attestation(result(**copy.deepcopy(over)), POLICY, "d" * 64)

    def test_incomplete_result_refused(self):
        r = result()
        del r[0]["verificationResult"]["signature"]["certificate"]["sourceRepositoryRef"]
        with self.assertRaises(V.Refused):
            V.check_attestation(r, POLICY, "d" * 64)
        with self.assertRaises(V.Refused):
            V.check_attestation([], POLICY, "d" * 64)


class GhCommand(unittest.TestCase):
    """The gh call itself, with gh and its T0 path check stubbed (the real call runs on the CI VMs)."""
    def run_gh(self, returncode=0, stdout="[]", policy=POLICY):
        import subprocess
        from unittest import mock
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, returncode, stdout, "error: verification failed\n")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(V, "trusted_path", lambda *a, **k: None), \
                mock.patch.object(V, "STATE_DIR", d), mock.patch.object(V.os.path, "expanduser", lambda p: d), \
                mock.patch.object(V.subprocess, "run", fake_run):
            try:
                return V.run_gh_verify(policy, "/x.tar.gz", "/x.jsonl", None), calls[0]
            except V.Refused as e:
                return e, calls[0]

    def test_formal_flags_and_exit_status(self):
        out, cmd = self.run_gh(stdout=json.dumps(result()))
        self.assertIsInstance(out, list)
        for flag in ("--repo", "--signer-workflow", "--cert-oidc-issuer", "--predicate-type", "--deny-self-hosted-runners"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--signer-workflow") + 1], POLICY["signer_workflow"])
        self.assertNotIn("--source-ref", cmd)  # two formal refs: enforced by check_attestation (N-1)
        _, cmd = self.run_gh(stdout=json.dumps(result()), policy={**POLICY, "source_refs": ["refs/heads/main"]})
        self.assertEqual(cmd[cmd.index("--source-ref") + 1], "refs/heads/main")
        # gh's refusal wins even if it printed JSON (R22)
        err, _ = self.run_gh(returncode=1, stdout=json.dumps(result()))
        self.assertIsInstance(err, V.Refused)
        self.assertIn("refused the release (exit 1)", str(err))


class BundleCopy(unittest.TestCase):
    """gh refuses a bundle whose name is not *.json/*.jsonl: the private copy keeps it."""
    def test_private_copy_keeps_the_bundle_suffix(self):
        with tempfile.TemporaryDirectory() as d:
            for name, suffix in (("attestation.jsonl", ".jsonl"), ("attestation.json", ".json")):
                src = os.path.join(d, name)
                open(src, "w").write("{}\n")
                self.assertEqual(V.bundle_suffix(src), suffix)
                dst = V._private_copy(src, os.path.join(d, "incoming"), V.bundle_suffix(src))
                self.assertTrue(dst.endswith(suffix))
                self.assertEqual(open(dst).read(), "{}\n")
                self.assertEqual(stat.S_IMODE(os.stat(dst).st_mode), 0o600)
            with self.assertRaisesRegex(V.Refused, "json or .jsonl"):
                V.bundle_suffix(os.path.join(d, "bundle.tar.gz"))


class Policy(unittest.TestCase):
    def harness(self, **extra):
        p = json.load(open(os.path.join(REPO, "deploy/host/trust/policy.json")))
        p["source_refs"] = ["refs/pull/106/merge"]
        p.update(extra)
        return p

    def test_shipped_policy_is_formal(self):
        V.lint_policy(json.load(open(os.path.join(REPO, "deploy/host/trust/policy.json"))), allow_test_refs=False)

    def test_harness_policy_refused_outside_test_mode(self):
        with self.assertRaisesRegex(V.Refused, "non-formal source refs"):
            V.lint_policy(self.harness(), allow_test_refs=False)
        V.lint_policy(self.harness(), allow_test_refs=True)

    def test_harness_may_differ_only_in_refs(self):
        for key, value in (("repository", "evil/x"), ("signer_workflow", "KIHL-11/language-ai-platform/.github/workflows/deploy-validate.yml"),
                           ("deny_self_hosted_runners", False), ("oidc_issuer", "https://x"), ("predicate_type", "x"),
                           ("python_symlink_targets", ["/opt/evil/python"]), ("unknown", 1)):
            with self.assertRaises(V.Refused, msg=key):
                V.lint_policy(self.harness(**{key: value}), allow_test_refs=True)

    def test_test_mode_needs_variable_and_root_marker(self):
        with tempfile.TemporaryDirectory() as d:
            marker = os.path.join(d, "test-mode")
            self.assertFalse(V.test_mode({"LAP_TEST_MODE": "1"}, marker))
            open(marker, "w").close()
            self.assertFalse(V.test_mode({}, marker))
            self.assertEqual(V.test_mode({"LAP_TEST_MODE": "1"}, marker), os.geteuid() == 0)
            if os.geteuid() == 0:
                os.chown(marker, 65534, 65534)  # not root-owned
                self.assertFalse(V.test_mode({"LAP_TEST_MODE": "1"}, marker))
            link = os.path.join(d, "test-mode-link")
            os.symlink("/etc/passwd", link)  # root-owned target, but a symlink
            self.assertFalse(V.test_mode({"LAP_TEST_MODE": "1"}, link))
            self.assertFalse(V.test_mode({"LAP_TEST_MODE": "yes"}, "/etc/passwd"))


class Unpack(unittest.TestCase):
    def refused(self, members, pattern, test=False, commit=COMMIT):
        with self.assertRaisesRegex(V.Refused, pattern):
            V.inspect_members(members, commit=commit, test=test, policy=POLICY)

    def test_good_archive(self):
        self.assertEqual(V.inspect_members(good_members(), commit=COMMIT, test=False, policy=POLICY), COMMIT)

    def test_rejections(self):
        top = COMMIT
        cases = [
            ([ti(f"{top}/../x")], r"'\.\.'"),
            ([ti("/etc/x")], "absolute"),
            ([ti(f"{top}/backend/p", tarfile.LNKTYPE, link="/etc/passwd")], "hard link"),
            ([ti(f"{top}/backend/c", tarfile.CHRTYPE)], "device"),
            ([ti(f"{top}/backend/b", tarfile.BLKTYPE)], "device"),
            ([ti(f"{top}/backend/f", tarfile.FIFOTYPE)], "FIFO"),
            ([ti(f"{top}/backend/s", mode=0o4755)], "setuid"),
            ([ti(f"{top}/backend/g", mode=0o2755)], "setgid"),
            ([ti(f"{top}/backend/w", mode=0o666)], "world-writable"),
            ([ti(f"{top}/backend/e", tarfile.SYMTYPE, link="../../../etc")], "escapes"),
            ([ti(f"{top}/backend/e", tarfile.SYMTYPE, link="/etc/passwd")], "escapes"),
            ([ti(f"{top}/backend/l", tarfile.SYMTYPE, link="."), ti(f"{top}/backend/l/x")], "below the symlink"),
            ([ti("other/x")], "outside"),
            ([ti(f"{top}/backend/storage/x")], "mount point"),
            ([ti(f"{top}/evil.sh")], "unexpected top-level"),
            ([ti(f"{top}/backend/a\nb")], "unsafe member name"),
            ([ti(f"{top}/backend/app.py")], "duplicate"),
        ]
        for extra, pattern in cases:
            self.refused(good_members() + extra, pattern)

    def test_symlink_chain_escape(self):
        top = COMMIT
        members = good_members() + [ti(f"{top}/backend/up", tarfile.SYMTYPE, link=".."),
                                    ti(f"{top}/backend/esc", tarfile.SYMTYPE, link="up/../..")]
        self.refused(members, "escapes")
        # physically escaping only through another link (lexically inside)
        members = good_members() + [ti(f"{top}/venv/deep", tarfile.SYMTYPE, link="lib64/../.."),
                                    ti(f"{top}/venv/x", tarfile.SYMTYPE, link="deep/..")]
        self.refused(members, "escapes")

    def abs_hop(self, *extra):
        top = COMMIT
        return good_members() + [ti(f"{top}/venv/bin/python3", tarfile.SYMTYPE, link="/usr/bin/python3.12"),
                                 ti(f"{top}/venv/l", tarfile.SYMTYPE, link="bin/python3"),
                                 ti(f"{top}/deploy", tarfile.DIRTYPE, 0o755)] + [
            ti(f"{top}/{name}", tarfile.SYMTYPE, link=link) for name, link in extra]

    def test_escape_through_allowlisted_absolute_link(self):
        # F-1: a relative link that reaches the allowlisted absolute python
        # link through another relative link and then continues ('..', '.',
        # a name): the kernel applies the rest to /usr/bin/python3.12.
        for name, link in (("deploy/escape", "../venv/l/../../../etc"),   # two hops, then '..'
                           ("venv/m", "l/../../.."),                     # two hops -> /
                           ("venv/n", "l/.."),
                           ("venv/o", "l/."),
                           ("venv/p", "l/x"),
                           ("venv/q", "l/"),
                           ("venv/r", "bin/python3/.."),                 # one hop
                           ("deploy/e2", "../venv/l2/..")):              # three hops (l2 -> l)
            extra = [(name, link)] + ([("venv/l2", "l")] if "l2" in link else [])
            self.refused(self.abs_hop(*extra), "escapes")
        # in either member order
        m = self.abs_hop(("deploy/escape", "../venv/l/../../../etc"))
        self.refused([m[0]] + list(reversed(m[1:])), "escapes")

    def test_links_ending_on_allowlisted_interpreter_accepted(self):
        V.inspect_members(self.abs_hop(("venv/l2", "l"), ("deploy/py", "../venv/l"), ("deploy/py2", "../venv/l2")),
                          commit=COMMIT, test=False, policy=POLICY)

    def test_member_below_a_top_level_symlink(self):
        # review D-4 (N7): the first path component below the archive root
        top = COMMIT
        self.refused([ti(top, tarfile.DIRTYPE, 0o755), ti(f"{top}/deploy", tarfile.DIRTYPE, 0o755),
                      ti(f"{top}/frontend", tarfile.SYMTYPE, link="deploy"), ti(f"{top}/frontend/x")], "below the symlink 'frontend'")

    def test_member_below_a_symlink_declared_later(self):
        top = COMMIT
        self.refused(good_members() + [ti(f"{top}/backend/x/evil"), ti(f"{top}/backend/x", tarfile.SYMTYPE, link="../deploy")],
                     "below the symlink")

    def test_safe_unpack_refuses_two_hop_escape(self):
        with tempfile.TemporaryDirectory() as d:
            root = make_release(os.path.join(d, "src"))
            add_abs_hop(root, "deploy/escape", "../venv/l/../../../etc")
            rel = os.path.join(d, "releases"); os.makedirs(rel)
            with self.assertRaisesRegex(V.Refused, "escapes"):
                V.safe_unpack(tarball(root, os.path.join(d, "r.tar.gz")), rel, commit=COMMIT, test=False, policy=POLICY)
            self.assertEqual(os.listdir(rel), [])

    def test_python_link_outside_allowlist(self):
        members = [m for m in good_members() if not m.name.endswith("/venv/bin/python")]
        self.refused(members + [ti(f"{COMMIT}/venv/bin/python", tarfile.SYMTYPE, link="/opt/evil/python3.12")], "escapes")
        self.refused(members + [ti(f"{COMMIT}/venv/bin/pip", tarfile.SYMTYPE, link="/usr/bin/python3.12")], "escapes")

    def test_allowlisted_python_link(self):
        members = [m for m in good_members() if not m.name.endswith("/venv/bin/python")]
        members.append(ti(f"{COMMIT}/venv/bin/python", tarfile.SYMTYPE, link="/usr/bin/python3.12"))
        V.inspect_members(members, commit=COMMIT, test=False, policy=POLICY)

    def test_variant_suffix_only_in_test_mode(self):
        top = COMMIT + "-broken"
        self.refused(good_members(top), "not the attested commit")
        self.assertEqual(V.inspect_members(good_members(top), commit=COMMIT, test=True, policy=POLICY), top)
        self.refused(good_members("b" * 40 + "-broken"), "not the attested commit", test=True)

    def test_safe_unpack_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            src, rel = os.path.join(d, "src"), os.path.join(d, "releases")
            os.makedirs(rel)
            tgz = tarball(make_release(src), os.path.join(d, "r.tar.gz"))
            target = V.safe_unpack(tgz, rel, commit=COMMIT, test=False, policy=POLICY)
            self.assertEqual(target, os.path.join(rel, COMMIT))
            self.assertEqual(sorted(os.listdir(rel)), [COMMIT])  # no .incoming leftovers
            with self.assertRaisesRegex(V.Refused, "already exists"):
                V.safe_unpack(tgz, rel, commit=COMMIT, test=False, policy=POLICY)
            with self.assertRaisesRegex(V.Refused, "not the attested commit"):
                V.safe_unpack(tgz, os.path.join(d, "src"), commit="b" * 40, test=False, policy=POLICY)

    def test_second_line_filter_refuses_absolute_link(self):
        # with the structured member checks bypassed, the extraction filter
        # still refuses an absolute link before anything is checked (R28)
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, "src", COMMIT); os.makedirs(os.path.join(src, "backend"))
            os.symlink("/etc", os.path.join(src, "backend/etc"))
            rel = os.path.join(d, "releases"); os.makedirs(rel)
            with mock.patch.object(V, "inspect_members", lambda *a, **k: COMMIT):
                with self.assertRaises(tarfile.AbsoluteLinkError):
                    V.safe_unpack(tarball(src, os.path.join(d, "r.tar.gz")), rel, commit=COMMIT, test=False, policy=POLICY)
            self.assertEqual(os.listdir(rel), [])

    def test_safe_unpack_refuses_release_json_commit_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            rel = os.path.join(d, "releases"); os.makedirs(rel)
            tgz = tarball(make_release(os.path.join(d, "src"), commit="c" * 40), os.path.join(d, "r.tar.gz"))
            with self.assertRaisesRegex(V.Refused, "release id does not start|attested commit"):
                V.safe_unpack(tgz, rel, commit=COMMIT, test=False, policy=POLICY)
            self.assertEqual(os.listdir(rel), [])


class Manifest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.root = make_release(self.d.name)

    def tearDown(self):
        self.d.cleanup()

    def ok(self):
        V.verify_tree(self.root, policy=POLICY, release_id=COMMIT)

    def bad(self, pattern="MANIFEST"):
        with self.assertRaisesRegex(V.Refused, pattern):
            self.ok()

    def test_clean(self):
        self.ok()
        lines = open(os.path.join(self.root, V.MANIFEST)).read()
        for path in ("venv/lib/python3.12/site-packages/mod.py", "backend/__pycache__/app.cpython-312.pyc",
                     "venv/lib/python3.12/site-packages/__pycache__/mod.cpython-312.pyc", "venv/lib64"):
            self.assertIn("\t" + path + "\n", lines)

    def test_venv_site_packages_tamper(self):
        with open(os.path.join(self.root, "venv/lib/python3.12/site-packages/mod.py"), "a") as f:
            f.write("import os\n")
        self.bad("changed")

    def test_pyc_tamper(self):
        with open(os.path.join(self.root, "backend/__pycache__/app.cpython-312.pyc"), "a") as f:
            f.write("x")
        self.bad("changed")

    def test_planted_pyc(self):
        open(os.path.join(self.root, "venv/lib/python3.12/site-packages/__pycache__/evil.cpython-312.pyc"), "w").close()
        self.bad("unlisted")

    def test_exec_bit_change(self):
        os.chmod(os.path.join(self.root, "venv/lib/python3.12/site-packages/mod.py"), 0o755)
        self.bad("changed")

    def test_group_writable(self):
        os.chmod(os.path.join(self.root, "backend/app.py"), 0o664)
        self.bad("writable")

    def test_symlink_retarget(self):
        os.unlink(os.path.join(self.root, "venv/lib64"))
        os.symlink("/usr/lib", os.path.join(self.root, "venv/lib64"))
        self.bad("changed")

    def test_file_replaced_by_symlink(self):
        p = os.path.join(self.root, "venv/lib/python3.12/site-packages/mod.py")
        os.unlink(p); os.symlink("/etc/passwd", p)
        self.bad("changed")

    def test_missing_file(self):
        os.unlink(os.path.join(self.root, "frontend/dist/index.html"))
        self.bad("missing")

    def test_extra_top_level(self):
        open(os.path.join(self.root, "sitecustomize.py"), "w").close()
        self.bad("unexpected top-level")

    def test_regenerated_manifest_without_record_digest(self):
        # E5: an attacker can regenerate MANIFEST.v2; RELEASE.json (bound by the
        # signature through the tarball digest) then no longer matches.
        with open(os.path.join(self.root, "backend/app.py"), "a") as f:
            f.write("# evil\n")
        with open(os.path.join(self.root, V.MANIFEST), "w") as f:
            f.write(V.build_manifest(self.root))
        self.bad("manifest_sha256")

    def test_two_hop_escape_refused_by_full_check(self):
        add_abs_hop(self.root, "deploy/escape", "../venv/l/../../../etc")
        self.bad("escapes the release root")

    def test_realpath_backstop_enforced_by_full_check(self):
        # the full check refuses on the backstop alone, with the virtual resolver disabled
        from unittest import mock
        add_abs_hop(self.root, "deploy/escape", "../venv/l/../../../etc")
        with mock.patch.object(V, "link_escapes", lambda *a, **k: False):
            self.bad("escapes the release root on disk")

    def test_realpath_backstop_is_independent(self):
        # the on-disk backstop alone (as if the virtual resolver were wrong)
        allowed = V.allowed_abs_links(POLICY)
        add_abs_hop(self.root, "deploy/escape", "../venv/l/../../../etc")
        os.symlink("../../..", os.path.join(self.root, "venv/lib/up"))
        links = {"venv/bin/python3": "/usr/bin/python3.12", "venv/l": "bin/python3", "venv/lib64": "lib",
                 "deploy/escape": "../venv/l/../../../etc", "venv/lib/up": "../../.."}
        bad = V.realpath_escapes(self.root, links, allowed)
        self.assertEqual([b.split(" ")[0] for b in bad], ["deploy/escape", "venv/lib/up"])
        os.unlink(os.path.join(self.root, "deploy/escape")); os.unlink(os.path.join(self.root, "venv/lib/up"))
        del links["deploy/escape"], links["venv/lib/up"]
        self.assertEqual(V.realpath_escapes(self.root, links, allowed), [])
        # an absolute link that is not the exact allowlisted one
        os.symlink("/etc", os.path.join(self.root, "venv/bin/etc"))
        self.assertEqual(len(V.realpath_escapes(self.root, {**links, "venv/bin/etc": "/etc"}, allowed)), 1)
        # D-3 (N20): only the interpreter itself is exempt, not other system paths
        os.symlink("/usr/lib", os.path.join(self.root, "venv/bin/usrlib"))
        self.assertEqual(len(V.realpath_escapes(self.root, {**links, "venv/bin/usrlib": "/usr/lib"}, allowed)), 1)

    def test_realpath_backstop_sibling_with_the_same_prefix(self):
        # D-3 (N5): <root>-evil next to <root> is outside, although it starts with <root>
        sibling = self.root + "-evil"
        os.makedirs(sibling)
        os.symlink(f"../../../{os.path.basename(sibling)}", os.path.join(self.root, "venv/lib/sib"))
        bad = V.realpath_escapes(self.root, {"venv/lib/sib": f"../../../{os.path.basename(sibling)}"}, V.allowed_abs_links(POLICY))
        self.assertEqual(len(bad), 1)
        self.assertIn("-evil", bad[0])

    def test_arch_release_id_and_top_files_checked(self):
        # m-1 (R30, R31, R33)
        rj = os.path.join(self.root, V.RELEASE_JSON)
        orig = open(rj).read()
        info = json.loads(orig)
        for over, pattern in (({"arch": "s390x" if platform.machine() != "s390x" else "x86_64"}, "release is for"),
                              ({"release_id": "b" * 40}, "release_id")):
            with open(rj, "w") as f:
                json.dump({**info, **over}, f)
            self.bad(pattern)
        with open(rj, "w") as f:
            f.write(orig)
        self.ok()
        os.chmod(rj, 0o664)
        self.bad("not a regular, non-writable file")
        os.chmod(rj, 0o644)
        # directory name differs from RELEASE.json release_id (and from the record id)
        moved = self.root + "-x"
        os.rename(self.root, moved)
        with self.assertRaisesRegex(V.Refused, "release_id"):
            V.verify_tree(moved, policy=POLICY, release_id=COMMIT)
        os.rename(moved, self.root)

    def test_mount_points_required(self):
        # m-1 (R32): a build without the (empty) state mount points, manifest regenerated
        os.rmdir(os.path.join(self.root, "backend/storage"))
        rewrite_manifest(self.root)
        self.bad("mount point missing")

    def test_python_version(self):
        with open(os.path.join(self.root, "venv/pyvenv.cfg"), "w") as f:
            f.write("version = 3.11.9\n")
        self.bad("Python 3.12|changed")

    def test_record_check_and_gate(self):
        state = os.path.join(self.d.name, "state")
        releases = self.d.name
        chk = lambda **kw: V.check_release(self.root, policy=POLICY, state_dir=state, releases=releases,  # noqa: E731
                                           check_owner=False, test=False, policy_sha256=POLICY_SHA, **kw)
        with self.assertRaisesRegex(V.Refused, "no verified record"):
            chk()
        os.makedirs(os.path.join(state, "verified"))
        write_record(state, self.root, COMMIT)
        new = chk()
        self.assertEqual(chk(full=False)["release_index"], 100)
        rj = os.path.join(self.root, V.RELEASE_JSON)
        info = json.load(open(rj))
        # RELEASE.json edited after verification (e.g. release_index raised to pass
        # the downgrade gate): refused by the full and the light check alike.
        orig = open(rj).read()
        with open(rj, "w") as f:
            json.dump({**info, "release_index": 10_000}, f)
        for full in (True, False):
            with self.assertRaisesRegex(V.Refused, "verified record", msg=f"full={full}"):
                chk(full=full)
        with open(rj, "w") as f:
            f.write(orig)
        self.assertEqual(V.record_activation(new, None, state_dir=state), 100)
        older = {**new, "release_id": "old", "release_index": 90}
        with self.assertRaisesRegex(V.Refused, "downgrade refused"):
            V.gate(older, state_dir=state, allow_downgrade=False, reason="")
        with self.assertRaisesRegex(V.Refused, "needs --reason"):
            V.gate(older, state_dir=state, allow_downgrade=True, reason=" ")
        V.gate(older, state_dir=state, allow_downgrade=True, reason="incident 7")
        self.assertIn("DOWNGRADE_AUTHORIZED", open(os.path.join(state, "audit.log")).read())
        V.gate({**new, "release_index": 100}, state_dir=state, allow_downgrade=False, reason="")
        # after activating 120 with previous 100, 100 stays allowed, 99 does not
        newer = {**new, "release_id": "n", "release_index": 120}
        self.assertEqual(V.record_activation(newer, new, state_dir=state), 100)
        with self.assertRaises(V.Refused):
            V.gate({**new, "release_index": 99}, state_dir=state, allow_downgrade=False, reason="")
        # tampering after verification is caught by the record check
        with open(os.path.join(self.root, "venv/lib/python3.12/site-packages/mod.py"), "a") as f:
            f.write("x\n")
        with self.assertRaises(V.Refused):
            chk()

    def test_record_bindings_each_checked(self):
        # every field of the record is bound on its own, by the full and the light check (m-1: R1/R2)
        state = os.path.join(self.d.name, "state")
        os.makedirs(os.path.join(state, "verified"))
        for field, value in (("release_json_sha256", "0" * 64), ("commit", "b" * 40),
                             ("release_index", 101), ("manifest_sha256", "0" * 64)):
            write_record(state, self.root, COMMIT, **{field: value})
            for full in (True, False):
                with self.assertRaisesRegex(V.Refused, "verified record", msg=f"{field} full={full}"):
                    V.check_release(self.root, policy=POLICY, state_dir=state, releases=self.d.name,
                                    check_owner=False, test=False, policy_sha256=POLICY_SHA, full=full)
        write_record(state, self.root, COMMIT)
        # RELEASE.json still matches the record, MANIFEST.v2 was swapped: the light check refuses too
        with open(os.path.join(self.root, V.MANIFEST), "a") as f:
            f.write("d\t0755\t-\tbackend/evil\n")
        for full in (True, False):
            with self.assertRaisesRegex(V.Refused, "RELEASE.json|manifest_sha256", msg=f"full={full}"):
                V.check_release(self.root, policy=POLICY, state_dir=state, releases=self.d.name,
                                check_owner=False, test=False, policy_sha256=POLICY_SHA, full=full)

    def test_test_mode_state_refused_outside_test_mode(self):
        # m-2: records and variant ids verified in test mode are not activatable
        # once test mode is off; production-lint names them.
        state = os.path.join(self.d.name, "state")
        os.makedirs(os.path.join(state, "verified"))
        variant = make_release(self.d.name, rid=COMMIT + "-tools")

        def chk(root, test, policy=POLICY, full=True):
            return V.check_release(root, policy=policy, state_dir=state, releases=self.d.name, check_owner=False,
                                   test=test, policy_sha256=POLICY_SHA, full=full)
        cases = (
            (self.root, {"test_mode": True}, "verified in test mode", True),
            (self.root, {"test_mode": None}, "verified in test mode", True),
            # D-1: bound to the installed policy file in test mode too
            (self.root, {"policy_sha256": "e" * 64}, "another trust policy", False),
            (variant, {}, "harness variant id", True),
        )
        for root, over, pattern, ok_in_test_mode in cases:
            write_record(state, root, os.path.basename(root), **over)
            for full in (True, False):
                with self.assertRaisesRegex(V.Refused, pattern, msg=f"{over} full={full}"):
                    chk(root, test=False, full=full)
                if ok_in_test_mode:
                    chk(root, test=True, full=full)  # the CI harness keeps working in test mode
                else:
                    with self.assertRaisesRegex(V.Refused, pattern, msg=f"{over} full={full} test mode"):
                        chk(root, test=True, full=full)
        write_record(state, self.root, COMMIT)
        chk(self.root, test=False)
        harness = {**POLICY, "source_refs": ["refs/pull/106/merge"]}
        with self.assertRaisesRegex(V.Refused, "non-formal source refs"):
            chk(self.root, test=False, policy=harness)
        chk(self.root, test=True, policy=harness)

    def test_production_lint_scans_verified_records(self):
        state = os.path.join(self.d.name, "state")
        os.makedirs(os.path.join(state, "verified"))
        policy_path = os.path.join(self.d.name, "policy.json")
        with open(os.path.join(REPO, "deploy/host/trust/policy.json"), "rb") as fi, open(policy_path, "wb") as fo:
            fo.write(fi.read())
        saved = V.STATE_DIR, V.POLICY_PATH
        V.STATE_DIR, V.POLICY_PATH = state, policy_path
        try:
            records = lambda: [p for p in V.production_lint() if p.startswith("verified record")]  # noqa: E731
            write_record(state, self.root, COMMIT)
            self.assertEqual(records(), [])
            write_record(state, self.root, COMMIT, test_mode=True)
            self.assertEqual(len(records()), 1)
            self.assertIn("test mode", records()[0])
            write_record(state, self.root, COMMIT, policy_sha256="e" * 64)
            self.assertIn("another trust policy", records()[0])
            write_record(state, self.root, COMMIT)
            variant = make_release(self.d.name, rid=COMMIT + "-tools")
            write_record(state, variant, COMMIT + "-tools")
            self.assertEqual(len(records()), 1)
            self.assertIn("variant", records()[0])
        finally:
            V.STATE_DIR, V.POLICY_PATH = saved


class Cli(unittest.TestCase):
    def test_gate_reason_without_text_fails_closed(self):
        # N-2: a usage error, not a traceback
        import contextlib
        for args in (["gate", "/nonexistent", "--allow-downgrade", "--reason"], ["gate"], ["gate", "--reason", "x"]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(V.main(args), 1, args)
            self.assertIn("usage: gate", err.getvalue())


class TrustedPath(unittest.TestCase):
    """m-1 (R40): the T0 rule holds for every parent directory, not only the file."""
    def fake_stat(self, tree):
        import types
        def stat_(p, *a, **k):
            if p not in tree:
                raise FileNotFoundError(p)
            uid, mode = tree[p]
            return types.SimpleNamespace(st_uid=uid, st_mode=mode)
        return stat_

    def run_with(self, tree, path="/t0/sbin/tool", **kw):
        from unittest import mock
        with mock.patch.object(V.os, "stat", self.fake_stat(tree)), \
                mock.patch.object(V.os.path, "realpath", lambda p, *a, **k: p):
            V.trusted_path(path, **kw)

    def test_parents_checked(self):
        good = {"/t0/sbin/tool": (0, 0o100755), "/t0/sbin": (0, 0o40755), "/t0": (0, 0o40755), "/": (0, 0o40755)}
        self.run_with(good, executable=True)
        for parent, value, pattern in (("/t0/sbin", (0, 0o40775), "directory /t0/sbin"),
                                       ("/t0", (0, 0o40757), "directory /t0"),
                                       ("/t0", (1000, 0o40755), "directory /t0"),
                                       ("/t0/sbin/tool", (0, 0o100775), "/t0/sbin/tool is not root-owned"),
                                       ("/t0/sbin/tool", (0, 0o100644), "not executable")):
            with self.assertRaisesRegex(V.Refused, pattern, msg=parent):
                self.run_with({**good, parent: value}, executable=True)


class ProductionLint(unittest.TestCase):
    """m-1 (R38, R39): marker and unit drop-ins, with the module paths redirected."""
    def test_marker_and_drop_ins(self):
        with tempfile.TemporaryDirectory() as d:
            units = os.path.join(d, "systemd"); os.makedirs(units)
            for n in V.UNITS:
                with open(os.path.join(REPO, "deploy/host/systemd", n)) as fi, open(os.path.join(units, n), "w") as fo:
                    fo.write(fi.read())
            names = ("SYSTEMD_DIR", "TEST_MODE_FILE", "STATE_DIR")
            saved = {n: getattr(V, n) for n in names}
            V.SYSTEMD_DIR, V.TEST_MODE_FILE, V.STATE_DIR = units, os.path.join(d, "test-mode"), os.path.join(d, "state")
            try:
                relevant = lambda: [p for p in V.production_lint() if "test-mode" in p or "drop-in" in p]  # noqa: E731
                self.assertEqual(relevant(), [])
                open(V.TEST_MODE_FILE, "w").close()
                self.assertEqual(len(relevant()), 1)
                os.unlink(V.TEST_MODE_FILE)
                os.makedirs(os.path.join(units, "language-ai.service.d"))
                self.assertEqual(len(relevant()), 1)
                self.assertIn("language-ai.service.d", relevant()[0])
            finally:
                for n, v in saved.items():
                    setattr(V, n, v)


class PolicyChange(unittest.TestCase):
    """D-1: records are bound to the installed policy file. A byte change makes
    every record unusable (fail closed); `reverify` and `restamp` are the two
    explicit, checked ways back - never a silent acceptance of old records."""
    def setUp(self):
        import hashlib
        self.d = tempfile.TemporaryDirectory()
        d = self.d.name
        self.releases = os.path.join(d, "releases"); os.makedirs(self.releases)
        self.state = os.path.join(d, "state"); os.makedirs(os.path.join(self.state, "verified"))
        self.tgz = tarball(make_release(os.path.join(d, "src")), os.path.join(d, "r.tar.gz"))
        self.root = V.safe_unpack(self.tgz, self.releases, commit=COMMIT, test=False, policy=POLICY)
        pol = json.load(open(os.path.join(REPO, "deploy/host/trust/policy.json")))
        self.old = self.policy_file("old", pol, indent=2)
        self.new = self.policy_file("new", pol, indent=4)  # same content, other bytes
        write_record(self.state, self.root, COMMIT, policy_sha256=V.sha256_file(self.old))
        self.att = {"commit": COMMIT, "source_ref": "refs/heads/main", "run": "",
                    "signer": f"https://github.com/{POLICY['signer_workflow']}@refs/heads/main",
                    "digest": hashlib.sha256(open(self.tgz, "rb").read()).hexdigest()}

    def tearDown(self):
        self.d.cleanup()

    def policy_file(self, name, pol, indent=2):
        path = os.path.join(self.d.name, f"policy-{name}.json")
        with open(path, "w") as f:
            json.dump(pol, f, indent=indent, sort_keys=True)
        return path

    def chk(self, policy_path, root=None, test=False, full=True):
        return V.check_release(root or self.root, policy=POLICY, state_dir=self.state, releases=self.releases,
                               check_owner=False, test=test, full=full, policy_sha256=V.sha256_file(policy_path))

    def reverify(self, tgz=None, att=None, test=False, root=None, policy_path=None):
        return V.reverify_release(root or self.root, tgz or self.tgz, att or self.att, policy=POLICY, test=test,
                                  state_dir=self.state, releases=self.releases, policy_path=policy_path or self.new,
                                  check_owner=False)

    def record(self, rid=COMMIT):
        return open(V.record_path(self.state, rid)).read()

    def test_policy_byte_change_invalidates_records_in_and_outside_test_mode(self):
        self.chk(self.old)
        for test in (False, True):
            for full in (True, False):
                with self.assertRaisesRegex(V.Refused, "another trust policy", msg=f"test={test} full={full}"):
                    self.chk(self.new, test=test, full=full)
        for test in (False, True):  # P4: a record without policy_sha256 is refused too
            write_record(self.state, self.root, COMMIT, policy_sha256=None)
            with self.assertRaises(V.Refused, msg=f"test={test}"):
                self.chk(self.old, test=test)
        write_record(self.state, self.root, COMMIT, policy_sha256=V.sha256_file(self.old))
        with self.assertRaisesRegex(V.Refused, "already exists"):  # install cannot re-verify
            V.safe_unpack(self.tgz, self.releases, commit=COMMIT, test=False, policy=POLICY)

    def test_reverify_rebinds_the_existing_release(self):
        rec = self.reverify()
        self.assertEqual(rec["policy_sha256"], V.sha256_file(self.new))
        self.assertIs(rec["test_mode"], False)
        self.chk(self.new)
        self.assertIn("REVERIFIED", open(os.path.join(self.state, "audit.log")).read())
        # also for a release left without a record (crash between rename and record)
        os.unlink(V.record_path(self.state, COMMIT))
        self.reverify()
        self.chk(self.new)

    def test_reverify_in_test_mode_writes_a_test_mode_record(self):
        # P3
        rec = self.reverify(test=True)
        self.assertIs(rec["test_mode"], True)
        self.assertIs(json.loads(self.record())["test_mode"], True)
        with self.assertRaisesRegex(V.Refused, "verified in test mode"):
            self.chk(self.new)

    def test_reverify_needs_the_signed_release_json(self):
        # P9: never the directory's own copy
        before = self.record()
        for kind in ("missing", "symlink"):
            path = os.path.join(self.d.name, f"no-release-json-{kind}.tar.gz")
            with tarfile.open(path, "w:gz") as tf:
                tf.add(self.root, arcname=COMMIT, filter=lambda t: None if t.name.endswith("/" + V.RELEASE_JSON) else t)
                if kind == "symlink":
                    t = tarfile.TarInfo(f"{COMMIT}/{V.RELEASE_JSON}"); t.type = tarfile.SYMTYPE; t.linkname = "MANIFEST.v2"
                    tf.addfile(t)
            with self.assertRaisesRegex(V.Refused, "no regular RELEASE.json", msg=kind):
                self.reverify(tgz=path)
        self.assertEqual(self.record(), before)

    def test_reverify_cli_refuses_non_root(self):
        # P5, before any file is read or written
        import contextlib
        from unittest import mock
        err = io.StringIO()
        with mock.patch.object(V.os, "geteuid", lambda: 1000), contextlib.redirect_stderr(err):
            self.assertEqual(V.main(["reverify", self.root, self.tgz, "--bundle", self.tgz + ".jsonl"]), 1)
        self.assertIn("must run as root", err.getvalue())

    def commit(self, policy_path=None):
        return V.commit_restamp(state_dir=self.state, releases=self.releases, policy_path=policy_path or self.new,
                                test=False, check_owner=False)

    def test_crash_after_the_policy_swap_is_recoverable(self):
        # N-a: restamp staged, policy swapped, the moves never happened
        V.write_restamped(self.restamp([self.root]), self.state)
        with self.assertRaisesRegex(V.Refused, "--finish-restamp"):  # every check names the staged record
            self.chk(self.new)
        saved = V.STATE_DIR, V.POLICY_PATH
        V.STATE_DIR, V.POLICY_PATH = self.state, self.new
        try:
            lint = [p for p in V.production_lint() if "verified/" in p]
            self.assertEqual(len(lint), 1)
            self.assertIn("interrupted --upgrade-tools", lint[0])
        finally:
            V.STATE_DIR, V.POLICY_PATH = saved
        done = self.commit()
        self.assertEqual([os.path.basename(p) for p in done["moved"]], [COMMIT + ".json.next"])
        self.chk(self.new)
        self.assertEqual(self.commit(), {"moved": [], "removed": [], "orphaned": [], "quarantined": []})  # idempotent
        self.chk(self.new)
        self.assertIn("RESTAMP_COMMITTED", open(os.path.join(self.state, "audit.log")).read())

    def test_commit_removes_stale_staging_and_never_moves_a_bad_record(self):
        verified = os.path.join(self.state, "verified")
        # stopped BEFORE the policy swap: the staged record is bound to the new
        # policy, the old one is still installed -> removed, old record kept
        V.write_restamped(self.restamp([self.root]), self.state)
        open(os.path.join(verified, COMMIT + ".json.tmp-abcd"), "w").close()
        before = self.record()
        done = self.commit(policy_path=self.old)
        self.assertEqual(sorted(os.path.basename(p) for p in done["removed"]), [COMMIT + ".json.next", COMMIT + ".json.tmp-abcd"])
        self.assertEqual(sorted(os.listdir(verified)), [COMMIT + ".json"])
        self.assertEqual(self.record(), before)
        self.chk(self.old)
        # a staged record bound to the installed policy that does not pass
        # (edited release_index) is never moved, and nothing else is either
        staged = self.restamp([self.root])
        staged[0][1]["release_index"] = 10_000
        V.write_restamped(staged, self.state)
        with self.assertRaisesRegex(V.Refused, "verified record"):
            self.commit()
        self.assertTrue(os.path.exists(V.record_path(self.state, COMMIT) + ".next"))
        self.assertEqual(self.record(), before)
        # a test-mode staged record outside test mode is not moved either
        staged = self.restamp([self.root])
        staged[0][1]["test_mode"] = True
        V.write_restamped(staged, self.state)
        with self.assertRaisesRegex(V.Refused, "verified in test mode"):
            self.commit()
        self.assertEqual(self.record(), before)

    def second_release(self, rid="b" * 40):
        """A second installed release (sorted after COMMIT), recorded under the old policy."""
        root = make_release(self.releases, rid=rid, commit=rid)
        write_record(self.state, root, rid, policy_sha256=V.sha256_file(self.old))
        return root

    def staged(self, rid):
        return V.record_path(self.state, rid) + ".next"

    def audit_events(self):
        path = os.path.join(self.state, "audit.log")
        return [json.loads(line) for line in open(path)] if os.path.exists(path) else []

    def test_commit_checks_every_staged_record_before_moving_any(self):
        # N-a1 (reviewer mutant A1b): the first staged record is valid, the
        # second fails its check -> the refusal names the second, and the first
        # is NOT moved (no partial commit caused by a bad record)
        other = self.second_release()
        before = self.record()
        staged = self.restamp([self.root, other])
        staged[1][1]["release_index"] = 10_000
        V.write_restamped(staged, self.state)
        with self.assertRaisesRegex(V.Refused, re.escape(f"verified/{'b' * 40}.json.next") + ".*verified record"):
            self.commit()
        self.assertTrue(os.path.exists(self.staged(COMMIT)))
        self.assertTrue(os.path.exists(self.staged("b" * 40)))
        self.assertEqual(self.record(), before)
        self.assertNotIn("RESTAMP_COMMITTED", [e["event"] for e in self.audit_events()])

    def test_commit_refuses_an_unreadable_staged_record_and_moves_nothing(self):
        # N-a1/N-a4 (reviewer mutant A7): an unreadable record is never skipped
        other = self.second_release()
        before = self.record()
        V.write_restamped(self.restamp([self.root, other]), self.state)
        for bad in ("{", "[1]"):
            with open(self.staged("b" * 40), "w") as f:
                f.write(bad)
            with self.assertRaisesRegex(V.Refused, re.escape(f"verified/{'b' * 40}.json.next") + " is unreadable",
                                        msg=bad):
                self.commit()
            self.assertTrue(os.path.exists(self.staged(COMMIT)), msg=bad)
            self.assertEqual(self.record(), before, msg=bad)

    def test_commit_quarantines_a_staged_record_whose_release_is_gone(self):
        # N-a2/N-a5 (reviewer mutants A8, B3): the release was deleted between
        # the crash and the recovery. Its staged record is never moved in and
        # never deleted: it is quarantined (0600, same bytes) and audited with
        # that path and its sha256; the valid record is still committed.
        import hashlib
        import shutil
        other = self.second_release()
        V.write_restamped(self.restamp([self.root, other]), self.state)
        orphan = self.staged("b" * 40)
        raw = open(orphan, "rb").read()
        shutil.rmtree(other)
        done = self.commit()
        self.assertEqual([os.path.basename(p) for p in done["moved"]], [COMMIT + ".json.next"])
        self.assertEqual([os.path.basename(p) for p in done["orphaned"]], ["b" * 40 + ".json.next"])
        self.assertFalse(os.path.lexists(orphan))
        [q] = done["quarantined"]
        self.assertEqual(os.path.dirname(q), os.path.join(self.state, "quarantine"))
        self.assertTrue(os.path.basename(q).startswith("b" * 40 + ".json.next."))
        self.assertEqual(open(q, "rb").read(), raw)  # recoverable: exactly the staged bytes
        self.assertEqual(stat.S_IMODE(os.stat(q).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(q)).st_mode), 0o700)
        self.assertEqual(json.loads(open(V.record_path(self.state, "b" * 40)).read())["policy_sha256"],
                         V.sha256_file(self.old))  # the orphan's old record is not replaced by the staged one
        self.chk(self.new)
        events = self.audit_events()
        orphaned = [e for e in events if e["event"] == "RESTAMP_ORPHANED"]
        self.assertEqual([(e["staged"], e["quarantined"], e["sha256"]) for e in orphaned],
                         [("b" * 40 + ".json.next", q, hashlib.sha256(raw).hexdigest())])
        committed = [e for e in events if e["event"] == "RESTAMP_COMMITTED"]
        self.assertEqual(committed[-1]["orphaned"], ["b" * 40 + ".json.next"])
        self.assertEqual(committed[-1]["quarantined"], [q])
        self.assertEqual(committed[-1]["moved"], [COMMIT + ".json.next"])
        self.assertEqual(self.commit(), {"moved": [], "removed": [], "orphaned": [], "quarantined": []})
        # a missing releases directory as a whole is never read as "every release is gone"
        with open(self.staged(COMMIT), "w") as f:  # staged, bound to the installed policy
            f.write(self.record())
        with self.assertRaises(V.Refused):
            V.commit_restamp(state_dir=self.state, releases=os.path.join(self.d.name, "no-such-dir"),
                             policy_path=self.new, test=False, check_owner=False)
        self.assertTrue(os.path.exists(self.staged(COMMIT)))

    def assert_nothing_changed(self, before_listing, before_record):
        self.assertEqual(sorted(os.listdir(os.path.join(self.state, "verified"))), before_listing)
        self.assertEqual(self.record(), before_record)
        self.assertFalse(os.path.exists(os.path.join(self.state, "quarantine")))
        self.assertNotIn("RESTAMP_COMMITTED", [e["event"] for e in self.audit_events()])
        self.assertNotIn("RESTAMP_ORPHANED", [e["event"] for e in self.audit_events()])

    def test_commit_refuses_when_every_staged_record_would_be_orphaned(self):
        # N-a5: an empty (or wrong) releases root, or one holding none of the
        # staged releases, changes nothing and fails (never exit 0)
        other = self.second_release()
        V.write_restamped(self.restamp([self.root, other]), self.state)
        listing, before = sorted(os.listdir(os.path.join(self.state, "verified"))), self.record()
        empty = os.path.join(self.d.name, "empty", "releases")
        os.makedirs(empty)
        for releases in (empty,):
            with self.assertRaisesRegex(V.Refused, "every staged record names a release that is not in"):
                V.commit_restamp(state_dir=self.state, releases=releases, policy_path=self.new,
                                 test=False, check_owner=False)
        unrelated = os.path.join(self.d.name, "other", "releases")
        make_release(unrelated, rid="c" * 40, commit="c" * 40)
        with self.assertRaisesRegex(V.Refused, "every staged record names a release"):
            V.commit_restamp(state_dir=self.state, releases=unrelated, policy_path=self.new,
                             test=False, check_owner=False)
        self.assert_nothing_changed(listing, before)

    def test_commit_refuses_a_dangling_current_or_previous(self):
        # N-a5: current/previous are never orphaned; a missing or dangling
        # target fails closed before anything changes
        import shutil
        other = self.second_release()
        V.write_restamped(self.restamp([self.root, other]), self.state)
        listing, before = sorted(os.listdir(os.path.join(self.state, "verified"))), self.record()
        root = os.path.dirname(self.releases)
        os.symlink(self.root, os.path.join(root, "current"))
        os.symlink(other, os.path.join(root, "previous"))
        moved = other + ".gone"
        os.rename(other, moved)  # previous -> missing release; its staged record would be an orphan
        with self.assertRaisesRegex(V.Refused, "previous -> .* is missing or dangling; nothing moved"):
            self.commit()
        self.assert_nothing_changed(listing, before)
        os.rename(moved, other)
        os.unlink(os.path.join(root, "current"))
        os.symlink(os.path.join(self.releases, "f" * 40), os.path.join(root, "current"))  # dangling
        with self.assertRaisesRegex(V.Refused, "current -> .* is missing or dangling"):
            self.commit()
        self.assert_nothing_changed(listing, before)
        # with both links valid the commit goes through
        os.unlink(os.path.join(root, "current"))
        os.symlink(self.root, os.path.join(root, "current"))
        done = self.commit()
        self.assertEqual(len(done["moved"]), 2)
        shutil.rmtree(os.path.join(self.state, "quarantine"), ignore_errors=True)

    def test_commit_refuses_a_release_dir_that_is_a_dangling_symlink(self):
        # reviewer mutant B4: a dangling symlink in place of the release
        # directory is not an orphan (it lexists); the check refuses and names it
        listing, before = None, self.record()
        V.write_restamped(self.restamp([self.root]), self.state)
        listing = sorted(os.listdir(os.path.join(self.state, "verified")))
        os.rename(self.root, self.root + ".real")
        os.symlink("/nonexistent-lap-release", self.root)
        with self.assertRaisesRegex(V.Refused, re.escape(f"verified/{COMMIT}.json.next") + " does not pass"):
            self.commit()
        self.assert_nothing_changed(listing, before)

    def test_commit_reads_each_staged_record_once_and_commits_those_bytes(self):
        # N-a6: one open (O_NOFOLLOW|O_NONBLOCK) per staged record; the checked
        # bytes are what is written, the path is never re-opened
        from unittest import mock
        V.write_restamped(self.restamp([self.root]), self.state)
        staged = self.staged(COMMIT)
        raw = open(staged, "rb").read()
        opens, real_open, real_builtin_open = [], os.open, open

        def os_open(p, flags, *a, **k):
            if p == staged:
                opens.append(flags)
            return real_open(p, flags, *a, **k)

        def builtin_open(p, *a, **k):
            if p == staged:
                raise AssertionError("staged record re-opened by path")
            return real_builtin_open(p, *a, **k)
        with mock.patch.object(V.os, "open", os_open), mock.patch("builtins.open", builtin_open):
            self.commit()
        self.assertEqual(len(opens), 1)
        self.assertTrue(opens[0] & os.O_NOFOLLOW and opens[0] & os.O_NONBLOCK)
        self.assertEqual(open(V.record_path(self.state, COMMIT), "rb").read(), raw)
        self.assertFalse(os.path.lexists(staged))

    def test_commit_refuses_a_fifo_without_hanging(self):
        # N-a6: a FIFO swapped in for the staged record (even after any lstat)
        # is refused at once, never opened blocking
        import signal
        from unittest import mock
        before = self.record()
        V.write_restamped(self.restamp([self.root]), self.state)
        staged = self.staged(COMMIT)
        regular = os.lstat(staged)
        os.unlink(staged)
        os.mkfifo(staged, 0o644)
        real_lstat = os.lstat

        def lstat(p, *a, **k):  # the race: a regular file at lstat time, a FIFO at open time
            return regular if p == staged else real_lstat(p, *a, **k)

        def alarm(*_):
            raise TimeoutError("commit_restamp blocked on a FIFO")
        old = signal.signal(signal.SIGALRM, alarm)
        signal.alarm(5)
        try:
            with mock.patch.object(V.os, "lstat", lstat):
                with self.assertRaisesRegex(V.Refused, re.escape(f"verified/{COMMIT}.json.next") + " is not a regular file"):
                    self.commit()
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
        self.assertEqual(self.record(), before)

    def test_commit_refuses_a_symlinked_staged_record(self):
        # N-a3: the staged record is never opened through a symlink nor moved in as one
        before = self.record()
        staged = self.restamp([self.root])
        elsewhere = os.path.join(self.d.name, "elsewhere.json")
        with open(elsewhere, "w") as f:
            json.dump(staged[0][1], f)
        os.symlink(elsewhere, self.staged(COMMIT))
        with self.assertRaisesRegex(V.Refused, re.escape(f"verified/{COMMIT}.json.next") + " is not a regular file"):
            self.commit()
        self.assertTrue(os.path.islink(self.staged(COMMIT)))
        self.assertEqual(self.record(), before)

    def test_commit_refuses_a_non_file_leftover_before_moving(self):
        # N-a4: a leftover that cannot be removed refuses BEFORE anything is moved
        before = self.record()
        V.write_restamped(self.restamp([self.root]), self.state)
        os.mkdir(os.path.join(self.state, "verified", COMMIT + ".json.tmp-dir"))
        with self.assertRaisesRegex(V.Refused, re.escape(f"verified/{COMMIT}.json.tmp-dir") + " is a directory"):
            self.commit()
        self.assertTrue(os.path.exists(self.staged(COMMIT)))
        self.assertEqual(self.record(), before)

    def test_commit_audits_a_cleanup_error_after_the_moves(self):
        # N-a4: a removal that fails after the moves is still audited, then refused
        from unittest import mock
        V.write_restamped(self.restamp([self.root]), self.state)
        tmp = os.path.join(self.state, "verified", COMMIT + ".json.tmp-abcd")
        open(tmp, "w").close()
        real_unlink = os.unlink

        def unlink(p, *a, **k):
            if p == tmp:
                raise PermissionError(13, "Permission denied")
            return real_unlink(p, *a, **k)
        with mock.patch.object(V.os, "unlink", unlink):
            with self.assertRaisesRegex(V.Refused, "could not be removed.*tmp-abcd"):
                self.commit()
        self.chk(self.new)  # the record was moved in
        committed = [e for e in self.audit_events() if e["event"] == "RESTAMP_COMMITTED"]
        self.assertEqual(len(committed), 1)
        self.assertEqual(committed[0]["moved"], [COMMIT + ".json.next"])
        self.assertIn("tmp-abcd", committed[0]["cleanup_errors"][0])

    def test_commit_fsyncs_the_verified_directory(self):
        # A4: the directory entry changes are made durable before the audit
        from unittest import mock
        V.write_restamped(self.restamp([self.root]), self.state)
        verified = os.stat(os.path.join(self.state, "verified"))
        synced = []
        real_fsync = os.fsync

        def fsync(fd):
            st = os.fstat(fd)
            synced.append((st.st_dev, st.st_ino) == (verified.st_dev, verified.st_ino))
            return real_fsync(fd)
        with mock.patch.object(V.os, "fsync", fsync):
            self.commit()
        self.assertIn(True, synced)

    def commit_as_root(self, uid=0, mode=None):
        """commit_restamp(check_owner=True) without root (reviewer ownerprobe):
        the policy loader and trusted_path are replaced (trusted_path records
        what it was asked to check), and fstat of a staged record reports the
        given owner (and permission bits). Returns (result, trusted_path calls)."""
        from unittest import mock
        real_fstat, verified, calls = os.fstat, os.path.join(self.state, "verified"), []
        staged = {(st.st_dev, st.st_ino) for st in (os.stat(os.path.join(verified, n))
                                                     for n in os.listdir(verified) if n.endswith(".next"))}

        def fstat(fd):
            st = real_fstat(fd)
            if (st.st_dev, st.st_ino) not in staged:
                return st
            f = list(st[:10])
            f[0] = stat.S_IFMT(st.st_mode) | (stat.S_IMODE(st.st_mode) if mode is None else mode)
            f[4] = uid
            return os.stat_result(f)
        with mock.patch.object(V, "trusted_path", lambda p, **k: calls.append(os.path.abspath(p))), \
             mock.patch.object(V, "load_policy", lambda *a, **k: POLICY), \
             mock.patch.object(V.os, "fstat", fstat):
            done = V.commit_restamp(state_dir=self.state, releases=self.releases, policy_path=self.new,
                                    test=False, check_owner=True)
        return done, calls

    def test_commit_as_root_refuses_a_staged_record_not_root_owned_or_writable(self):
        # N-a6 (reviewer mutant C1): the owner/mode check of _read_staged
        V.write_restamped(self.restamp([self.root]), self.state)
        before = self.record()
        for uid, mode in ((1000, 0o644), (0, 0o664), (0, 0o646), (0, 0o666)):
            with self.assertRaisesRegex(V.Refused, re.escape(f"verified/{COMMIT}.json.next") +
                                        " is not root-owned or is writable by group/other", msg=(uid, oct(mode))):
                self.commit_as_root(uid=uid, mode=mode)
            self.assertTrue(os.path.exists(self.staged(COMMIT)))
            self.assertEqual(self.record(), before)
        done, calls = self.commit_as_root(uid=0, mode=0o644)
        self.assertEqual([os.path.basename(p) for p in done["moved"]], [COMMIT + ".json.next"])
        # reviewer mutant C8: the parents of the staged records (verified/) are
        # checked as root-owned, and so is the release the record is checked for
        self.assertIn(os.path.abspath(os.path.join(self.state, "verified")), calls)
        self.assertIn(os.path.abspath(self.root), calls)
        self.chk(self.new)

    def test_commit_forces_the_quarantine_directory_to_0700(self):
        # reviewer mutant C9: a quarantine/ that already exists with a wider
        # mode (made by hand, or by an older tool) is tightened, not reused as is
        import shutil
        other = self.second_release()
        V.write_restamped(self.restamp([self.root, other]), self.state)
        shutil.rmtree(other)
        qdir = os.path.join(self.state, "quarantine")
        os.mkdir(qdir)
        os.chmod(qdir, 0o755)
        done = self.commit()
        self.assertEqual(len(done["quarantined"]), 1)
        self.assertEqual(stat.S_IMODE(os.stat(qdir).st_mode), 0o700)

    def test_production_lint_warns_about_quarantined_records(self):
        # NIT: a quarantined record is reported (with the recovery pointer) but
        # never fails production-lint by itself
        import contextlib
        import shutil
        from unittest import mock
        other = self.second_release()
        V.write_restamped(self.restamp([self.root, other]), self.state)
        shutil.rmtree(other)
        saved = V.STATE_DIR, V.POLICY_PATH
        V.STATE_DIR, V.POLICY_PATH = self.state, self.new
        try:
            self.assertEqual(V.production_lint_warnings(), [])
            [q] = self.commit()["quarantined"]
            [w] = V.production_lint_warnings()
            self.assertIn(f"quarantine/{os.path.basename(q)}", w)
            self.assertIn("reverify", w)
            self.assertIn("deploy/README.md", w)
            self.assertFalse([p for p in V.production_lint() if "quarantine" in p])  # not a problem
            for problems, rc in (([], 0), (["x"], 1)):  # the exit status is the problems' alone
                err = io.StringIO()
                with mock.patch.object(V, "production_lint", lambda: problems), contextlib.redirect_stderr(err):
                    self.assertEqual(V.main(["production-lint"]), rc)
                self.assertIn("PRODUCTION LINT WARNING: quarantine/" + os.path.basename(q), err.getvalue())
        finally:
            V.STATE_DIR, V.POLICY_PATH = saved

    def test_production_lint_names_write_leftovers(self):
        # A6: a *.tmp-* leftover is named as such, not as an unreadable record
        saved = V.STATE_DIR, V.POLICY_PATH
        V.STATE_DIR, V.POLICY_PATH = self.state, self.old
        try:
            open(os.path.join(self.state, "verified", COMMIT + ".json.tmp-abcd"), "w").close()
            lint = [p for p in V.production_lint() if "tmp-abcd" in p]
            self.assertEqual(len(lint), 1)
            self.assertIn("leftover of an interrupted write", lint[0])
        finally:
            V.STATE_DIR, V.POLICY_PATH = saved

    def test_reverify_refuses_a_changed_directory(self):
        before = self.record()
        with open(os.path.join(self.root, "backend/app.py"), "a") as f:
            f.write("# evil\n")
        with self.assertRaisesRegex(V.Refused, "MANIFEST"):
            self.reverify()
        self.assertEqual(self.record(), before)

    def test_reverify_refuses_another_tarball(self):
        before = self.record()
        d = os.path.join(self.d.name, "other")
        other = tarball(make_release(d, index=101), os.path.join(self.d.name, "other.tar.gz"))  # same commit, other build
        with self.assertRaisesRegex(V.Refused, "RELEASE.json differs"):
            self.reverify(tgz=other)
        variant = tarball(make_release(os.path.join(self.d.name, "v"), rid=COMMIT + "-tools"), os.path.join(self.d.name, "v.tar.gz"))
        with self.assertRaisesRegex(V.Refused, "not the attested commit"):  # variant outside test mode
            self.reverify(tgz=variant)
        with self.assertRaisesRegex(V.Refused, f"is release {COMMIT}-tools, not {COMMIT}"):
            self.reverify(tgz=variant, test=True)
        with self.assertRaisesRegex(V.Refused, "not the attested commit"):
            self.reverify(att={**self.att, "commit": "b" * 40})
        self.assertEqual(self.record(), before)

    def restamp(self, paths, new=None, test=False):
        return V.restamp(new or self.new, paths, state_dir=self.state, releases=self.releases, policy_path=self.old,
                         test=test, check_owner=False)

    def test_restamp_rebinds_before_the_policy_swap(self):
        staged = self.restamp([self.root, self.root])
        self.assertEqual(len(staged), 1)
        files = V.write_restamped(staged, self.state)
        self.assertEqual(files, [V.record_path(self.state, COMMIT) + ".next"])
        self.chk(self.old)  # nothing changed until the caller moves the records in
        os.replace(files[0], files[0][:-len(".next")])
        self.chk(self.new)
        rec = json.loads(self.record())
        self.assertEqual(rec["restamped_from_policy_sha256"], V.sha256_file(self.old))
        self.assertIs(rec["test_mode"], False)
        self.assertIn("RESTAMPED", open(os.path.join(self.state, "audit.log")).read())

    def test_restamp_is_all_or_nothing_and_never_accepts_a_bad_record(self):
        other = make_release(self.releases, rid="b" * 40, commit="b" * 40)
        write_record(self.state, other, "b" * 40, policy_sha256="e" * 64)  # not valid under the installed policy
        with self.assertRaisesRegex(V.Refused, "another trust policy"):
            self.restamp([self.root, other])
        write_record(self.state, other, "b" * 40, policy_sha256=V.sha256_file(self.old), test_mode=True)
        with self.assertRaisesRegex(V.Refused, "verified in test mode"):
            self.restamp([self.root, other])  # a test-mode record is never promoted
        self.assertFalse(any(n.endswith(".next") for n in os.listdir(os.path.join(self.state, "verified"))))

    def test_restamp_reevaluates_the_attestation_and_links_under_the_new_policy(self):
        pol = json.load(open(self.new))
        tags_only = self.policy_file("tags", {**pol, "source_refs": ["refs/tags/v*"]})
        with self.assertRaisesRegex(V.Refused, "not trusted by the new policy"):
            self.restamp([self.root], new=tags_only)
        write_record(self.state, self.root, COMMIT, policy_sha256=V.sha256_file(self.old), test_mode=True)
        staged = self.restamp([self.root], new=tags_only, test=True)  # test-mode records are not production records anyway
        self.assertIs(staged[0][1]["test_mode"], True)  # P1: never laundered into a production record
        write_record(self.state, self.root, COMMIT, policy_sha256=V.sha256_file(self.old),
                     signer=f"https://github.com/{POLICY['signer_workflow']}@refs/heads/other")
        with self.assertRaisesRegex(V.Refused, "signer"):
            self.restamp([self.root])
        write_record(self.state, self.root, COMMIT, policy_sha256=V.sha256_file(self.old))
        with self.assertRaisesRegex(V.Refused, "non-formal source refs"):
            self.restamp([self.root], new=self.policy_file("harness", {**pol, "source_refs": ["refs/pull/1/merge"]}))
        # the tree under the new policy's link rules
        os.symlink("/usr/bin/python3.12", os.path.join(self.root, "venv/bin/python3"))
        rewrite_manifest(self.root)
        write_record(self.state, self.root, COMMIT, policy_sha256=V.sha256_file(self.old))
        self.restamp([self.root])
        local = self.policy_file("local", {**pol, "python_symlink_targets": ["/usr/local/bin/python3.12"]})
        with self.assertRaisesRegex(V.Refused, "escapes"):
            self.restamp([self.root], new=local)


class Bootstrap(unittest.TestCase):
    """t0-bootstrap.py: only a formal release with the formal policy yields T0 files."""
    script = os.environ.get("LAP_T0_BOOTSTRAP", os.path.join(HERE, "t0-bootstrap.py"))  # mutation-sec07.py
    tools = ("lap-verify-release", "lap-activate", "lap-install-host", "lap-preflight", "lap-healthcheck",
             "lap-check-media", "lap-fetch-secrets", "lap-recovery-point", "lap-migrate", "lap-prepare-media")

    def build(self, rid=COMMIT, policy_refs=None, variant=False, tamper=None):
        d = tempfile.mkdtemp(dir=self.d.name)
        root = os.path.join(d, rid)
        os.makedirs(os.path.join(root, "deploy/host/bin"))
        os.makedirs(os.path.join(root, "deploy/host/trust"))
        for t in self.tools:
            with open(os.path.join(REPO, "deploy/host/bin", t), "rb") as fi, open(os.path.join(root, "deploy/host/bin", t), "wb") as fo:
                fo.write(fi.read())
        policy = json.load(open(os.path.join(REPO, "deploy/host/trust/policy.json")))
        if policy_refs:
            policy["source_refs"] = policy_refs
        json.dump(policy, open(os.path.join(root, "deploy/host/trust/policy.json"), "w"))
        manifest = "".join(f"f\t0755\t{V.sha256_file(os.path.join(root, 'deploy/host/bin', t))}\tdeploy/host/bin/{t}\n" for t in self.tools)
        manifest += f"f\t0644\t{V.sha256_file(os.path.join(root, 'deploy/host/trust/policy.json'))}\tdeploy/host/trust/policy.json\n"
        open(os.path.join(root, V.MANIFEST), "w").write(manifest)
        import hashlib
        info = {"commit": COMMIT, "release_id": rid, "manifest_sha256": hashlib.sha256(manifest.encode()).hexdigest()}
        if variant:
            info["harness_variant"] = True
        json.dump(info, open(os.path.join(root, V.RELEASE_JSON), "w"))
        if tamper == "tool":      # a T0 file changed after MANIFEST.v2 was written
            open(os.path.join(root, "deploy/host/bin/lap-activate"), "a").write("\n# evil\n")
        elif tamper == "manifest":  # MANIFEST.v2 changed after RELEASE.json was written
            open(os.path.join(root, V.MANIFEST), "a").write("f\t0644\t" + "0" * 64 + "\tx\n")
        return tarball(root, os.path.join(d, "r.tar.gz"))

    def run_bootstrap(self, tgz):
        import subprocess
        out = os.path.join(self.d.name, "t0-" + os.urandom(4).hex())
        r = subprocess.run([sys.executable, "-I", self.script, "extract", tgz, out], capture_output=True, text=True)
        return r, out

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.d.cleanup()

    def test_formal_release_extracts(self):
        r, out = self.run_bootstrap(self.build())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(out)), sorted(self.tools + ("policy.json",)))

    def test_harness_policy_refused(self):
        r, out = self.run_bootstrap(self.build(policy_refs=["refs/pull/1/merge"]))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("not the formal policy", r.stderr)
        self.assertFalse(os.path.exists(out))

    def test_harness_variant_refused(self):
        for kw in ({"rid": COMMIT + "-tools"}, {"variant": True}):
            r, out = self.run_bootstrap(self.build(**kw))
            self.assertNotEqual(r.returncode, 0, kw)
            self.assertIn("not a formal release", r.stderr)
            self.assertFalse(os.path.exists(out))


    def test_manifest_and_t0_digest_mismatch_refused(self):
        # m-1 (B3/B4): each binding on its own; nothing extracted
        for tamper, message in (("manifest", "MANIFEST.v2 does not match RELEASE.json"),
                                ("tool", "deploy/host/bin/lap-activate does not match MANIFEST.v2")):
            r, out = self.run_bootstrap(self.build(tamper=tamper))
            self.assertNotEqual(r.returncode, 0, tamper)
            self.assertIn(message, r.stderr)
            self.assertFalse(os.path.exists(out))


class Lint(unittest.TestCase):
    units = os.path.join(REPO, "deploy/host/systemd")

    def unit(self, name):
        return open(os.path.join(self.units, name)).read()

    def test_shipped_units_and_env_pass(self):
        V.lint_units(self.units)
        for env in ("staging", "production"):
            V.lint_env(os.path.join(REPO, f"deploy/host/env/{env}.app.env"))

    def test_root_unit_running_release_code_refused(self):
        bad = self.unit("language-ai-healthcheck.service").replace(
            "ExecStart=/usr/local/sbin/lap-healthcheck", "ExecStart=/opt/language-ai/current/deploy/host/bin/lap-healthcheck")
        with self.assertRaisesRegex(V.Refused, "outside /usr/local/sbin"):
            V.lint_unit("language-ai-healthcheck.service", bad)
        for line in ("ExecStartPre=/opt/language-ai/current/x", "ExecStartPost=-/bin/sh -c id", "ExecStop=/usr/local/sbin/../bin/sh"):
            with self.assertRaises(V.Refused, msg=line):
                V.lint_unit("language-ai-media-check.service", self.unit("language-ai-media-check.service") + line + "\n")

    def test_lap_unit_privileged_prefix_refused(self):
        bad = self.unit("language-ai.service").replace("[Service]", "[Service]\nExecStartPre=+/opt/language-ai/current/venv/bin/python -c 1", 1)
        with self.assertRaisesRegex(V.Refused, "root ExecStartPre"):
            V.lint_unit("language-ai.service", bad)

    def test_other_unit_escapes(self):
        cases = {
            "language-ai.service": self.unit("language-ai.service").replace("User=lap", "User=nobody"),
            "language-ai-secrets.service": self.unit("language-ai-secrets.service").replace(
                "[Service]", "[Service]\nEnvironment=LD_PRELOAD=/opt/language-ai/current/x.so", 1),
            "language-ai-backup-check.service": self.unit("language-ai-backup-check.service").replace(
                "[Service]", "[Service]\nEnvironmentFile=/opt/language-ai/current/deploy/x.env", 1),
            "language-ai-healthcheck.timer": self.unit("language-ai-healthcheck.timer") + "[Service]\nExecStart=/bin/sh\n",
            "evil.service": "[Service]\nExecStart=/usr/local/sbin/lap-activate\n",
        }
        for name, text in cases.items():
            with self.assertRaises(V.Refused, msg=name):
                V.lint_unit(name, text)

    def test_unit_set_must_be_exactly_the_allowlist(self):
        # m-1 (R14): a missing unit is refused too, not only an extra one
        import shutil
        with tempfile.TemporaryDirectory() as d:
            for n in os.listdir(self.units):
                shutil.copy(os.path.join(self.units, n), d)
            V.lint_units(d)
            os.unlink(os.path.join(d, "language-ai-healthcheck.timer"))
            with self.assertRaisesRegex(V.Refused, "not exactly the allowlist"):
                V.lint_units(d)

    def test_bang_prefix_is_privileged(self):
        # m-1 (R16): '!' (full privileges without user switch) in the lap unit
        bad = self.unit("language-ai.service").replace("[Service]", "[Service]\nExecStartPre=!/opt/language-ai/current/venv/bin/python -c 1", 1)
        with self.assertRaisesRegex(V.Refused, "root ExecStartPre"):
            V.lint_unit("language-ai.service", bad)
        ok = self.unit("language-ai.service").replace("[Service]", "[Service]\nExecStartPre=-/opt/language-ai/current/venv/bin/python -c 1", 1)
        V.lint_unit("language-ai.service", ok)

    def test_timer_unit_must_be_allowlisted(self):
        # m-1 (R17)
        bad = self.unit("language-ai-healthcheck.timer").replace("[Timer]", "[Timer]\nUnit=debug-shell.service", 1)
        with self.assertRaisesRegex(V.Refused, "Unit=debug-shell.service not allowlisted"):
            V.lint_unit("language-ai-healthcheck.timer", bad)
        V.lint_unit("language-ai-healthcheck.timer", self.unit("language-ai-healthcheck.timer").replace(
            "[Timer]", "[Timer]\nUnit=language-ai-healthcheck.service", 1))

    def test_unit_hooks_and_lap_capabilities_refused(self):
        # m-4: [Unit] OnFailure=/OnSuccess= to arbitrary units; capabilities or
        # extra groups for the lap unit
        for name in ("language-ai-healthcheck.service", "language-ai.service", "language-ai-backup-check.timer"):
            for key in ("OnFailure", "OnSuccess"):
                bad = self.unit(name).replace("[Unit]", f"[Unit]\n{key}=debug-shell.service", 1)
                with self.assertRaisesRegex(V.Refused, f"{key}=debug-shell.service not allowlisted", msg=name):
                    V.lint_unit(name, bad)
        V.lint_unit("language-ai.service", self.unit("language-ai.service").replace(
            "[Unit]", "[Unit]\nOnFailure=language-ai-healthcheck.service", 1))
        lap = self.unit("language-ai.service")
        for line, pattern in (("AmbientCapabilities=CAP_NET_BIND_SERVICE", "AmbientCapabilities"),
                              ("CapabilityBoundingSet=CAP_SYS_ADMIN", "CapabilityBoundingSet"),
                              ("SupplementaryGroups=root", "SupplementaryGroups")):
            with self.assertRaisesRegex(V.Refused, pattern, msg=line):
                V.lint_unit("language-ai.service", lap.replace("[Service]", f"[Service]\n{line}", 1))
        with self.assertRaisesRegex(V.Refused, "Group=root"):  # the last assignment counts
            V.lint_unit("language-ai.service", lap.replace("Group=lap", "Group=root"))
        # root units keep their own groups (the secrets unit runs with Group=lap)
        V.lint_unit("language-ai-secrets.service", self.unit("language-ai-secrets.service"))

    def test_policy_gh_must_be_absolute(self):
        # m-1 (R35)
        p = json.load(open(os.path.join(REPO, "deploy/host/trust/policy.json")))
        for gh in ("gh", "./gh", 1):
            with self.assertRaisesRegex(V.Refused, "absolute", msg=gh):
                V.lint_policy({**p, "gh": gh}, allow_test_refs=False)

    def test_continuation_lines_are_joined(self):
        text = "[Service]\nExecStart=/usr/local/sbin/lap-check-media \\\n  --x\nExecStartPost=\\\n/opt/evil\n"
        with self.assertRaises(V.Refused):
            V.lint_unit("language-ai-media-check.service", text)

    def test_env_lint(self):
        with tempfile.NamedTemporaryFile("w", suffix=".env", delete=False) as f:
            f.write("LAP_ENV=staging\nLD_PRELOAD=/opt/x.so\n")
        try:
            with self.assertRaisesRegex(V.Refused, "LD_PRELOAD"):
                V.lint_env(f.name)
            for key in ("HOME", "PATH", "PYTHONPATH", "BASH_ENV", "LAP_RESTART_CMD", "LAP_TEST_MODE", "CURL_HOME"):
                open(f.name, "w").write(f"{key}=/opt/language-ai/current\n")
                with self.assertRaises(V.Refused, msg=key):
                    V.lint_env(f.name)
        finally:
            os.unlink(f.name)


if __name__ == "__main__":
    unittest.main()
