#!/usr/bin/env python3
"""SEC-07 mutation tests: disable one security check at a time in a copy of
deploy/host/bin/lap-verify-release and require test_verify_release.py to FAIL.
A mutant that survives (tests still pass) means a regression would go unnoticed.

  python3 deploy/scripts/mutation-sec07.py      # exit 1 if any mutant survives

The bash-level mutants (lap-activate without verification, without rollback
re-verification, with a root preflight) run in validate-deployment.sh on the
CI VMs, where systemd is real.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "..", "host", "bin", "lap-verify-release")
TESTS = os.path.join(HERE, "test_verify_release.py")

MUTANTS = [
    ("F1 signature: subject digest not compared", '(digest in subjects, "tarball sha256', '(True, "tarball sha256'),
    ("F1 signature: source ref not checked", 'any(fnmatch.fnmatchcase(ref, p) for p in policy["source_refs"])', "True"),
    ("F1 signature: runner environment not checked", '(cert.get("runnerEnvironment") == "github-hosted"', "(True"),
    ("F1 signature: signer workflow not checked", '''(cert.get("buildSignerURI") == f"https://github.com/{policy['signer_workflow']}@{ref}",''', "(True,"),
    ("F1 signature: repository not checked", '(cert.get("sourceRepositoryURI") == repo_uri,', "(True,"),
    ("F1/F8 policy: non-formal refs accepted outside test mode", "if not allow_test_refs and not set(refs) <= set(FORMAL_REFS):", "if False:"),
    ("F8 policy: harness may change other fields", "        if policy.get(key) != want:\n", "        if False:\n"),
    ("F8 test mode: marker not required", "    return stat.S_ISREG(st.st_mode) and st.st_uid == 0", "    return True"),
    ("F6 unpack: symlink escape allowed", "        if link_escapes(rel, target, links, allowed_abs):\n            raise Refused(f\"symlink {top}", "        if False:\n            raise Refused(f\"symlink {top}"),
    ("F6 unpack: '..' components allowed", 'if any(p in ("", ".", "..") for p in parts):', "if False:"),
    ("F6 unpack: hard links allowed", "        if m.islnk():\n", "        if False:\n"),
    ("F6 unpack: setuid/setgid allowed", "        if m.mode & (stat.S_ISUID | stat.S_ISGID):\n", "        if False:\n"),
    ("F6 unpack: devices allowed", "        if m.ischr() or m.isblk():\n", "        if False:\n"),
    ("F6 unpack: member below a symlink allowed", "            if parent and parent in links:\n", "            if False:\n"),
    ("F6 unpack: existing target overwritten", "        if os.path.lexists(target):\n            raise Refused(f\"{target} already exists", "        if False:\n            raise Refused(f\"{target} already exists"),
    ("F3 manifest: venv not covered", 'COVERED = ("backend", "frontend", "deploy", "venv")', 'COVERED = ("backend", "frontend", "deploy")'),
    ("F3 manifest: bytecode not covered", 'stack.extend(f"{rel}/{n}" for n in os.listdir(p))', 'stack.extend(f"{rel}/{n}" for n in os.listdir(p) if n != "__pycache__" and not n.endswith(".pyc"))'),
    ("F3 manifest: unlisted files tolerated", "    if want != have:\n", "    if set(want) - set(have):\n"),
    ("F3 manifest: modes not recorded", 'return f"f\\t{mode & ~0o022:04o}\\t{sha256_file(p)}\\t{rel}"', 'return f"f\\t0644\\t{sha256_file(p)}\\t{rel}"'),
    ("F3 manifest: RELEASE.json digest not compared", 'if sha256_file(os.path.join(root, MANIFEST)) != info.get("manifest_sha256"):', "if False:"),
    ("F7 record: RELEASE.json (release_index) not bound to the verified record",
     '            or rec.get("release_index") != info.get("release_index")\n'
     '            or rec.get("release_json_sha256") != sha256_file(os.path.join(rel, RELEASE_JSON))):',
     "            or False):"),
    ("F3/F5 record: release without verified record accepted", "    if not os.path.isfile(rec_file):\n        raise", "    if False:\n        raise"),
    ("F2 lint: root units may run release code", "            if privileged and not (", "            if False and not ("),
    ("F2 lint: root env files not allowlisted", "        if \"=\" not in line or not APP_ENV_KEY.fullmatch(key):", "        if False:"),
    ("F7 gate: downgrade not refused", "    if idx >= floor:\n        return", "    if True:\n        return"),
]


def main():
    src = open(TOOL, encoding="utf-8").read()
    env = dict(os.environ)
    rows, survived = [], 0
    with tempfile.TemporaryDirectory() as d:
        for label, old, new in MUTANTS:
            if src.count(old) != 1:
                rows.append((label, f"MUTATION NOT APPLICABLE ({src.count(old)} matches)"))
                survived += 1
                continue
            path = os.path.join(d, "lap-verify-release")
            with open(path, "w", encoding="utf-8") as f:
                f.write(src.replace(old, new))
            env["LAP_VERIFY_RELEASE"] = path
            r = subprocess.run([sys.executable, TESTS], env=env, capture_output=True, text=True)
            failed = [line.split()[1] for line in r.stderr.splitlines() if line.startswith(("FAIL:", "ERROR:"))]
            if r.returncode == 0:
                survived += 1
                rows.append((label, "SURVIVED (tests still pass)"))
            else:
                rows.append((label, f"killed by {len(failed)} test(s): {', '.join(sorted(set(failed))[:3])}"))
    width = max(len(r[0]) for r in rows)
    for label, result in rows:
        print(f"{label:<{width}}  {result}")
    print(f"\n{len(rows) - survived}/{len(rows)} mutants killed")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
