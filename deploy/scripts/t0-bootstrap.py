#!/usr/bin/env python3
"""T0 bootstrap helper for the Owner's WORKSTATION (SEC-07 section 6.4).

Run only AFTER the workstation's own `gh attestation verify` accepted the
release (deploy/README.md "Trust anchor"). It reads the verified tarball with
structured tarfile members (nothing is extracted to disk except the T0 files),
checks each T0 file against the release's MANIFEST.v2, writes them to <out-dir>
and prints their sha256 for the change record. The files are then copied to
the host and installed with `install -o root -g root` (README).

  python3 -I t0-bootstrap.py extract <release.tar.gz> <out-dir>
"""
import hashlib
import os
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
        manifest = {}
        for line in tf.extractfile(members[f"{top}/MANIFEST.v2"]).read().decode().splitlines():
            kind, mode, value, path = line.split("\t")
            manifest[path] = (kind, mode, value)
        os.makedirs(out, mode=0o700, exist_ok=True)
        for rel, name in wanted.items():
            m = members.get(f"{top}/{rel}")
            if m is None or not m.isreg():
                print(f"t0-bootstrap: {rel} missing or not a regular file", file=sys.stderr)
                return 1
            data = tf.extractfile(m).read()
            digest = hashlib.sha256(data).hexdigest()
            if manifest.get(rel, ("", "", ""))[0] != "f" or manifest[rel][2] != digest:
                print(f"t0-bootstrap: {rel} does not match MANIFEST.v2", file=sys.stderr)
                return 1
            with open(os.open(os.path.join(out, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(data)
            print(f"{digest}  {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
