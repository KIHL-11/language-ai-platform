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

    def test_python_version(self):
        with open(os.path.join(self.root, "venv/pyvenv.cfg"), "w") as f:
            f.write("version = 3.11.9\n")
        self.bad("Python 3.12|changed")

    def test_record_check_and_gate(self):
        state = os.path.join(self.d.name, "state")
        releases = self.d.name
        with self.assertRaisesRegex(V.Refused, "no verified record"):
            V.check_release(self.root, policy=POLICY, state_dir=state, releases=releases, check_owner=False)
        os.makedirs(os.path.join(state, "verified"))
        info = json.load(open(os.path.join(self.root, V.RELEASE_JSON)))
        rj = os.path.join(self.root, V.RELEASE_JSON)
        record = {"commit": COMMIT, "manifest_sha256": info["manifest_sha256"], "release_index": 100,
                  "release_json_sha256": V.sha256_file(rj)}
        with open(V.record_path(state, COMMIT), "w") as f:
            json.dump(record, f)
        new = V.check_release(self.root, policy=POLICY, state_dir=state, releases=releases, check_owner=False)
        self.assertEqual(V.check_release(self.root, policy=POLICY, state_dir=state, releases=releases,
                                         check_owner=False, full=False)["release_index"], 100)
        # RELEASE.json edited after verification (e.g. release_index raised to pass
        # the downgrade gate): refused by the full and the light check alike.
        orig = open(rj).read()
        with open(rj, "w") as f:
            json.dump({**info, "release_index": 10_000}, f)
        for full in (True, False):
            with self.assertRaisesRegex(V.Refused, "verified record", msg=f"full={full}"):
                V.check_release(self.root, policy=POLICY, state_dir=state, releases=releases,
                                check_owner=False, full=full)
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
            V.check_release(self.root, policy=POLICY, state_dir=state, releases=releases, check_owner=False)


class Bootstrap(unittest.TestCase):
    """t0-bootstrap.py: only a formal release with the formal policy yields T0 files."""
    script = os.path.join(HERE, "t0-bootstrap.py")
    tools = ("lap-verify-release", "lap-activate", "lap-install-host", "lap-preflight", "lap-healthcheck",
             "lap-check-media", "lap-fetch-secrets", "lap-recovery-point", "lap-migrate", "lap-prepare-media")

    def build(self, rid=COMMIT, policy_refs=None, variant=False):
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
