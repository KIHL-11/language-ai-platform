#!/usr/bin/env python3
"""SEC-07 mutation tests: disable one security check at a time in a copy of
deploy/host/bin/lap-verify-release (or deploy/scripts/t0-bootstrap.py) and
require test_verify_release.py to FAIL; likewise deploy/scripts/check-uv-pins.py
against test_check_uv_pins.py.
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
BOOTSTRAP = os.path.join(HERE, "t0-bootstrap.py")
UV_PINS = os.path.join(HERE, "check-uv-pins.py")
TARGETS = {"verifier": (TOOL, "LAP_VERIFY_RELEASE", "lap-verify-release", TESTS),
           "bootstrap": (BOOTSTRAP, "LAP_T0_BOOTSTRAP", "t0-bootstrap.py", TESTS),
           "uvpins": (UV_PINS, "LAP_CHECK_UV_PINS", "check-uv-pins.py", os.path.join(HERE, "test_check_uv_pins.py"))}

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
    ("F3/F5 record: release without verified record accepted", "        if not os.path.isfile(rec_file):\n            raise", "        if False:\n            raise"),
    ("F2 lint: root units may run release code", "            if privileged and not (", "            if False and not ("),
    ("F2 lint: root env files not allowlisted", "        if \"=\" not in line or not APP_ENV_KEY.fullmatch(key):", "        if False:"),
    ("F7 gate: downgrade not refused", "    if idx >= floor:\n        return", "    if True:\n        return"),
    # review remediation (REVIEW-106-d9ad2c4): F-1 symlink escape through an allowlisted absolute link
    ("F-1 symlinks: an absolute link reached through a relative one is not carried out",
     "                ends_absolute = True  # carried out of the inner resolution\n", "                pass\n"),
    ("F-1 symlinks: components after an absolute link allowed", "        if ends_absolute:\n            return None", "        if False:\n            return None"),
    ("F-1 backstop: on-disk realpath containment not enforced", '    if escaped:\n        raise Refused(f"symlink escapes', '    if False:\n        raise Refused(f"symlink escapes'),
    ("F-1 backstop: realpath accepts any target", "if real == base or real.startswith(base + os.sep) or real in interpreters:", "if True:"),
    # m-2 test-mode state outside test mode
    ("m-2 record: test-mode record accepted outside test mode", 'if rec.get("test_mode") is not False:', "if False:"),
    ("m-2 record: policy digest not compared", 'if rec.get("policy_sha256") != policy_sha256:', "if False:"),
    ("m-2 record: variant id accepted outside test mode", '    if not _COMMIT.fullmatch(rid):\n        return "has a harness variant id"', '    if False:\n        return "has a harness variant id"'),
    ("m-2 check: installed policy need not be formal outside test mode", "        lint_policy(policy, allow_test_refs=False)\n        problem", "        problem"),
    ("m-2 check: record problems ignored", '        if problem:\n            raise Refused(f"{rid} {problem}', '        if False:\n            raise Refused(f"{rid} {problem}'),
    ("m-2 production-lint: verified records not scanned", '        if problem:\n            problems.append(f"verified record', '        if False:\n            problems.append(f"verified record'),
    # m-4 unit lint
    ("m-4 lint: OnFailure=/OnSuccess= to any unit", 'if sec == "Unit" and key in ("OnFailure", "OnSuccess"):', "if False:"),
    ("m-4 lint: capabilities / supplementary groups for the lap unit", "            if granted:\n", "            if False:\n"),
    ("m-4 lint: any Group= for the lap unit", '        if group not in ("", "lap"):', "        if False:"),
    # m-1: the reviewer's surviving mutants with a real test gap (ids from the review)
    ("R1 light check: release_json_sha256 not compared",
     '            or rec.get("release_json_sha256") != sha256_file(os.path.join(rel, RELEASE_JSON))):', "            ):"),
    ("R2 light check: MANIFEST.v2 digest vs RELEASE.json skipped",
     'if info.get("release_id") != rid or sha256_file(os.path.join(rel, MANIFEST)) != info.get("manifest_sha256"):', 'if info.get("release_id") != rid:'),
    ("R14 lint: unit set need not equal the allowlist", "    if set(names) != UNITS:", "    if False:"),
    ("R16 lint: '!' prefix not privileged", 'privileged = root or "+" in prefixes or "!" in prefixes', 'privileged = root or "+" in prefixes'),
    ("R17 lint: timer Unit= not allowlisted", 'if sec == "Timer" and key == "Unit" and value not in UNITS:', "if False:"),
    ("R30 manifest: arch not checked", "    if info.get(\"arch\") != platform.machine():", "    if False:"),
    ("R31 manifest: release_id vs directory not checked",
     "    if info.get(\"release_id\") != release_id or os.path.basename(root) != release_id:", "    if False:"),
    ("R31b manifest: directory name not compared", " or os.path.basename(root) != release_id:", ":"),
    ("R32 manifest: mount-point dirs not required",
     "        if not os.path.isdir(os.path.join(root, mp)) or os.path.islink(os.path.join(root, mp)):", "        if False:"),
    ("R33 manifest: TOP_FILES regular/non-writable not checked",
     '        if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o022:\n            raise Refused(f"{name} is not',
     '        if False:\n            raise Refused(f"{name} is not'),
    ("R35 policy: gh path need not be absolute", 'if not isinstance(gh, str) or not gh.startswith("/"):', "if not isinstance(gh, str):"),
    ("R38 production-lint: test-mode marker ignored", "    if os.path.lexists(TEST_MODE_FILE):", "    if False:"),
    ("R39 production-lint: unit drop-ins ignored", "            if os.path.lexists(drop_in_dir):", "            if False:"),
    ("R40 trusted_path: group/other-writable parents accepted", "        if dst.st_uid != 0 or dst.st_mode & 0o022:", "        if False:"),
    ("R21 gh: --deny-self-hosted-runners dropped from the command", '"--deny-self-hosted-runners", "--format", "json"]', '"--format", "json"]'),
    ("R22 gh: non-zero exit ignored", "    if r.returncode != 0:\n        tail", "    if False:\n        tail"),
    ("R28 unpack: second-line extraction filter disabled",
     "tf.extractall(incoming, members=members, filter=_extract_filter(allowed_abs_links(policy), top))",
     'tf.extractall(incoming, members=members, filter="fully_trusted")'),
    ("N-2 gate: --reason without text not refused", "                if i + 1 >= len(args) or i == 0:", "                if False:"),
    # delta review of 448c8b9: D-1 (policy change), D-3 (N5, N20), D-4 (N7)
    ("D-1 record: policy binding skipped in test mode", '    if rec.get("policy_sha256") != current_sha:\n        raise Refused(f"{rid} {POLICY_CHANGED}{hint}")',
     '    if False:\n        raise Refused(f"{rid} {POLICY_CHANGED}{hint}")'),
    ("D-1 reverify: directory RELEASE.json not compared with the signed one", "    if sha256_file(os.path.join(rel, RELEASE_JSON)) != signed:", "    if False:"),
    ("D-1 reverify: archive root not compared with the directory", "        if top != rid:", "        if False:"),
    ("D-1 reverify: directory tree not verified",
     "    info = verify_tree(rel, policy=policy, release_id=rid)\n    if sha256_file(os.path.join(rel, RELEASE_JSON)) != signed:",
     '    info = json.load(open(os.path.join(rel, RELEASE_JSON), encoding="utf-8"))\n    if sha256_file(os.path.join(rel, RELEASE_JSON)) != signed:'),
    ("D-1 restamp: record not checked under the installed policy first",
     '        rec = check_release(rel, policy=current, state_dir=state_dir, releases=releases, check_owner=check_owner,\n'
     '                            test=test, policy_sha256=current_sha)["record"]',
     '        rec = json.load(open(record_path(state_dir, rid), encoding="utf-8"))'),
    ("D-1 restamp: new policy need not be formal", "        new_policy = lint_policy(json.load(f), allow_test_refs=False)", "        new_policy = lint_policy(json.load(f), allow_test_refs=True)"),
    ("D-1 restamp: attested source ref not re-evaluated", '            if not any(fnmatch.fnmatchcase(ref, p) for p in new_policy["source_refs"]):', "            if False:"),
    ("D-1 restamp: attested signer not re-evaluated", "            if rec.get(\"signer\") != f\"https://github.com/{new_policy['signer_workflow']}@{ref}\":", "            if False:"),
    ("D-1 restamp: tree not checked under the new policy", "        verify_tree(rel, policy=new_policy, release_id=rid)\n        new = {", "        new = {"),
    ("D-1 restamp: records replaced before the policy swap", '        write_atomic(rec_file + ".next",', "        write_atomic(rec_file,"),
    ("N5 backstop: prefix check without separator", "real.startswith(base + os.sep)", "real.startswith(base)"),
    ("N7 inspect: first-level link parent skipped", "        for i in range(2, len(parts)):", "        for i in range(3, len(parts)):"),
    ("N20 backstop: interpreter exemption widened to /usr", "or real in interpreters:", 'or real.startswith("/usr/"):'),
    # delta review of 38c440c: N-c (P1, P3, P4, P5, P9 of run3.py) and N-a (staged records)
    ("P1 restamp: test_mode reset to False", '        new = {**rec, "policy_sha256": new_sha,', '        new = {**rec, "test_mode": False, "policy_sha256": new_sha,'),
    ("P3 reverify: production record written in test mode", "    rec = make_record(att, rel, test=test, policy_path=policy_path)", "    rec = make_record(att, rel, test=False, policy_path=policy_path)"),
    ("P4 check: record without policy_sha256 accepted in test mode", '    if rec.get("policy_sha256") != current_sha:\n        raise Refused(f"{rid} {POLICY_CHANGED}{hint}")',
     '    if rec.get("policy_sha256") not in (current_sha, None):\n        raise Refused(f"{rid} {POLICY_CHANGED}{hint}")'),
    ("P5 reverify: non-root allowed", '            if os.geteuid() != 0:\n                raise Refused("reverify must run as root")', '            if False:\n                raise Refused("reverify must run as root")'),
    ("P9 reverify: falls back to the directory's RELEASE.json",
     '        if m is None or not m.isreg():\n            raise Refused("the tarball has no regular RELEASE.json")\n        signed = hashlib.sha256(tf.extractfile(m).read()).hexdigest()',
     '        signed = hashlib.sha256(tf.extractfile(m).read()).hexdigest() if m is not None and m.isreg() else sha256_file(os.path.join(rel, RELEASE_JSON))'),
    ("N-a commit: staged record moved without the check", "        try:\n            check_release(os.path.join(releases, rid), policy=current, state_dir=state_dir, releases=releases,\n"
     "                          check_owner=check_owner, test=test, policy_sha256=current_sha, record_file=path,\n"
     "                          record=rec)\n"
     "        except Refused as e:\n", "        if False:\n"),
    ("N-a commit: record staged for another policy moved in", "        if rec.get(\"policy_sha256\") != current_sha:\n            stale.append(path)\n            continue\n", ""),
    ("N-a commit: stale staging and *.tmp-* not removed", "            os.unlink(p)\n            removed.append(p)\n", "            removed.append(p)\n"),
    # fix round after the c9e824a delta review: N-a1..N-a4, A4, A6 (run4.py/run5.py)
    ("N-a1 commit: each record moved right after its own check (not all checked first)",
     "        moves.append((path, raw))\n", "        _write_bytes_atomic(path[:-len('.next')], raw); moves.append((path, raw))\n"),
    ("N-a1 commit: unreadable staged record skipped, the others moved",
     "        raw, rec = _read_staged(path, n, check_owner=check_owner)\n",
     "        try:\n            raw, rec = _read_staged(path, n, check_owner=check_owner)\n        except Refused:\n            continue\n"),
    ("N-a2 commit: record for a missing release removed silently (no audit, no quarantine)",
     "            orphans.append((path, raw))\n", "            stale.append(path)\n"),
    # fix round after the 59056b9 delta review: N-a5, N-a6
    ("N-a5 commit: every record orphaned (empty/wrong releases root) accepted",
     "    if orphans and not moves:\n        raise", "    if False:\n        raise"),
    ("N-a5 commit: dangling current/previous ignored",
     "        if not os.path.isdir(p):\n            raise Refused(f\"{p} ->", "        if False:\n            raise Refused(f\"{p} ->"),
    ("N-a5 commit: orphan deleted instead of quarantined",
     "            _write_new(q, raw, 0o600)\n", ""),
    ("N-a5 commit: quarantine readable by others",
     "            _write_new(q, raw, 0o600)\n", "            _write_new(q, raw, 0o644)\n"),
    ("N-a5 commit: orphan audit without its quarantine path",
     'audit(state_dir, "RESTAMP_ORPHANED", staged=os.path.basename(path), quarantined=q,', 'audit(state_dir, "RESTAMP_ORPHANED", staged=os.path.basename(path), quarantined="",'),
    ("N-a5 commit: dangling-symlink release dir taken for an orphan (exists, not lexists)",
     "and not os.path.lexists(os.path.join(releases, rid))):", "and not os.path.exists(os.path.join(releases, rid))):"),
    ("N-a6 read: staged record opened blocking (FIFO hangs)",
     "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC", "os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC"),
    ("N-a6 check: staged record re-opened by path",
     "    if record is not None:\n        # N-a6", "    if False:\n        # N-a6"),
    ("N-a6 commit: checked bytes not the ones written (path renamed instead)",
     "        _write_bytes_atomic(staged[:-len(\".next\")], raw)\n", "        os.replace(staged, staged[:-len(\".next\")])\n"),
    ("N-a2 commit: refusal does not name the staged file",
     'raise Refused(f"staged record verified/{n} does not pass under the installed policy: {e}; "\n                          "nothing moved") from None', "raise"),
    ("N-a3 commit: non-regular staged record (fstat) accepted",
     "        if not stat.S_ISREG(st.st_mode):\n            raise Refused(f\"staged record", "        if False:\n            raise Refused(f\"staged record"),
    ("N-a3 read: symlinked staged record followed (O_NOFOLLOW dropped)",
     "os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC", "os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC"),
    ("N-a4 commit: directory leftover not refused before the moves", "            if stat.S_ISDIR(os.lstat(path).st_mode):", "            if False:"),
    ("N-a4 commit: cleanup error raised before the audit", "        except OSError as e:\n            errors.append(", "        except ZeroDivisionError as e:\n            errors.append("),
    ("A4 commit: verified/ not fsynced", "            os.fsync(fd)\n        finally:\n            os.close(fd)\n        audit(state_dir, \"RESTAMP_COMMITTED\"",
     "            pass\n        finally:\n            os.close(fd)\n        audit(state_dir, \"RESTAMP_COMMITTED\""),
    ("A6 production-lint: *.tmp-* leftovers not named", '        if ".tmp-" in n:\n            problems.append(', '        if False:\n            problems.append('),
    ("N-a check: no hint at a staged record", '        hint = " - a re-stamped record is staged', '        hint = "" if True else " - a re-stamped record is staged'),
    ("N-a production-lint: staged records not named", '        if n.endswith(".json.next"):\n            problems.append(', '        if False:\n            problems.append('),
    # fix round after the 7851545 delta review (reviewer mutants C1, C8, C9, U1, U-1)
    ("N-a6 read: staged record owner/mode not checked (check_owner)",
     "        if check_owner and (st.st_uid != 0 or st.st_mode & 0o022):", "        if False:"),
    ("N-a6 commit: parents of the staged records (verified/) not checked",
     "            if check_owner:  # the parents", "            if False:  # the parents"),
    ("N-a5 commit: existing quarantine/ mode not forced to 0700", "        os.chmod(qdir, 0o700)\n", ""),
    ("N-a5 production-lint: quarantined records not reported",
     "    names = sorted(os.listdir(qdir)) if os.path.isdir(qdir) else []", "    names = []"),
    ("uv pins: *.yaml workflows not scanned",
     '\n                   + glob.glob(os.path.join(root, ".github/workflows/*.yaml"))', "", "uvpins"),
    ("uv pins: composite actions not scanned",
     '\n                   + glob.glob(os.path.join(root, ".github/actions/**/action.yml"), recursive=True)', "", "uvpins"),
    ("uv pins: matrix entry without its checksum accepted (U-1)", "                    if not val:", "                    if False:", "uvpins"),
    ("uv pins: no include entries accepted", "                if not entries:", "                if False:", "uvpins"),
    ("uv pins: matrix axis accepted", "            problems.append(f\"line {k + 1}: matrix axis", "            (f\"line {k + 1}: matrix axis", "uvpins"),
    ("uv pins: matrix of the whole file read (not the job's)",
     "                entries, problems = matrix_entries(lines, *job_range(lines, i), key)",
     "                entries, problems = matrix_entries(lines, 0, len(lines), key)", "uvpins"),
    ("uv pins: owner/repo matched case-sensitively", r'_USES = re.compile(r"^(\s*)(-\s+)?uses:\s*" + _REPO, re.I)',
     r'_USES = re.compile(r"^(\s*)(-\s+)?uses:\s*" + _REPO)', "uvpins"),
    ("uv pins: flow-mapping steps not checked", "            if _FLOW.match(line):", "            if False:", "uvpins"),
    ("uv pins: multi-line flow mapping accepted", '                if "}" not in line.split("uses:", 1)[1]:', "                if False:", "uvpins"),
    ("uv pins: pip/pipx/script install of uv accepted", "            if _OTHER_INSTALL.search(code):", "            if False:", "uvpins"),
    ("uv pins: vacuous run (no setup-uv) accepted", "    if not seen:\n", "    if False:\n", "uvpins"),
    ("uv pins: literal checksum need not be a pinned value", "            elif not _HEX.fullmatch(c) or c not in sums.values():",
     "            elif not _HEX.fullmatch(c):", "uvpins"),
    ("uv pins: version not compared", "            if v != version:", "            if False:", "uvpins"),
    ("uv pins: matrix value need not match its arch", "                    elif arch not in sums or val != sums[arch]:",
     "                    elif arch not in sums or val not in sums.values():", "uvpins"),
    # t0-bootstrap.py (B3/B4 of the review, B1/B5/B7 for completeness)
    ("B1 bootstrap: harness_variant flag ignored", ' and not info.get("harness_variant"))', ")", "bootstrap"),
    ("B3 bootstrap: MANIFEST.v2 vs RELEASE.json not compared",
     'if hashlib.sha256(manifest_bytes).hexdigest() != info.get("manifest_sha256"):', "if False:", "bootstrap"),
    ("B4 bootstrap: T0 file digest vs MANIFEST.v2 not compared",
     'if manifest.get(rel, ("", "", ""))[0] != "f" or manifest[rel][2] != digest:', "if False:", "bootstrap"),
    ("B5 bootstrap: policy lint result ignored", "    if r.returncode != 0:\n        shutil.rmtree", "    if False:\n        shutil.rmtree", "bootstrap"),
    ("B7 bootstrap: lint-policy without --formal", '"lint-policy", "--formal",', '"lint-policy",', "bootstrap"),
]


def main():
    sources = {k: open(v[0], encoding="utf-8").read() for k, v in TARGETS.items()}
    rows, survived = [], 0
    with tempfile.TemporaryDirectory() as d:
        for label, old, new, *target in MUTANTS:
            target = target[0] if target else "verifier"
            src, (_, var, name, tests) = sources[target], TARGETS[target]
            if src.count(old) != 1:
                rows.append((label, f"MUTATION NOT APPLICABLE ({src.count(old)} matches)"))
                survived += 1
                continue
            # A fresh directory per mutant and no bytecode: the tests load the
            # tool with SourceFileLoader, whose __pycache__ entry (keyed by
            # mtime and size) could otherwise hand a mutant the previous
            # mutant's code.
            path = os.path.join(d, str(len(rows)), name)
            os.makedirs(os.path.dirname(path))
            with open(path, "w", encoding="utf-8") as f:
                f.write(src.replace(old, new))
            env = {k: v for k, v in os.environ.items() if k not in [t[1] for t in TARGETS.values()]}
            env[var] = path
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            r = subprocess.run([sys.executable, tests], env=env, capture_output=True, text=True)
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
