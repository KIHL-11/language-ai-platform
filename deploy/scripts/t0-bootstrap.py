#!/usr/bin/env python3
"""T0 bootstrap helper for the Owner's WORKSTATION (SEC-07 section 6.4).

Run only AFTER the workstation's own `gh attestation verify` accepted the
release (deploy/README.md "Trust anchor"). It reads the verified tarball with
structured tarfile members (nothing is extracted to disk except the T0 files),
refuses anything but a formal release (archive root, RELEASE.json commit and
release_id are the same 40-hex commit, no harness variant, MANIFEST.v2 matches
RELEASE.json manifest_sha256), checks each T0 file against MANIFEST.v2,
refuses a trust policy that is not the formal one (the release's own verifier,
`lint-policy --formal`: a harness-only policy can never be bootstrapped), writes
them to <out-dir> and prints their sha256 for the change record. The files are then copied to
the host and installed with `install -o root -g root` (README).

  python3 -I t0-bootstrap.py extract <release.tar.gz> <out-dir>
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile

T0_TOOLS = ("lap-verify-release", "lap-activate", "lap-install-host", "lap-preflight",
            "lap-healthcheck", "lap-check-media", "lap-fetch-secrets", "lap-recovery-point",
            "lap-migrate", "lap-prepare-media")


def main(argv):
    if len(argv) != 3 or argv[0] != "extract":
        print(__doc__, file=sys.stderr)
        return 2
    tgz, out = argv[1], argv[2]
    wanted = {f"deploy/host/bin/{t}": t for t in T0_TOOLS}
    wanted["deploy/host/trust/policy.json"] = "policy.json"
    with tarfile.open(tgz, "r:gz") as tf:
        members = {m.name: m for m in tf.getmembers()}
        top = next(iter(members)).split("/")[0]
        try:
            info = json.loads(tf.extractfile(members[f"{top}/RELEASE.json"]).read())
            manifest_bytes = tf.extractfile(members[f"{top}/MANIFEST.v2"]).read()
        except (KeyError, AttributeError, ValueError) as e:
            print(f"t0-bootstrap: no readable RELEASE.json / MANIFEST.v2 ({e})", file=sys.stderr)
            return 1
        if not (re.fullmatch(r"[0-9a-f]{40}", top) and info.get("commit") == top
                and info.get("release_id") == top and not info.get("harness_variant")):
            print(f"t0-bootstrap: {top} is not a formal release (harness variant or id mismatch)", file=sys.stderr)
            return 1
        if hashlib.sha256(manifest_bytes).hexdigest() != info.get("manifest_sha256"):
            print("t0-bootstrap: MANIFEST.v2 does not match RELEASE.json manifest_sha256", file=sys.stderr)
            return 1
        manifest = {}
        for line in manifest_bytes.decode().splitlines():
            kind, mode, value, path = line.split("\t")
            manifest[path] = (kind, mode, value)
        lines = []
        os.makedirs(out, mode=0o700)  # must not exist: removed again on any refusal
        for rel, name in wanted.items():
            m = members.get(f"{top}/{rel}")
            if m is None or not m.isreg():
                print(f"t0-bootstrap: {rel} missing or not a regular file", file=sys.stderr)
                shutil.rmtree(out, ignore_errors=True)
                return 1
            data = tf.extractfile(m).read()
            digest = hashlib.sha256(data).hexdigest()
            if manifest.get(rel, ("", "", ""))[0] != "f" or manifest[rel][2] != digest:
                print(f"t0-bootstrap: {rel} does not match MANIFEST.v2", file=sys.stderr)
                shutil.rmtree(out, ignore_errors=True)
                return 1
            with open(os.open(os.path.join(out, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(data)
            lines.append(f"{digest}  {name}")
    r = subprocess.run([sys.executable, "-I", os.path.join(out, "lap-verify-release"), "lint-policy", "--formal",
                        os.path.join(out, "policy.json")], capture_output=True, text=True)
    if r.returncode != 0:
        shutil.rmtree(out, ignore_errors=True)
        print("t0-bootstrap: the release's trust policy is not the formal policy; nothing extracted: "
              + r.stderr.strip(), file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
