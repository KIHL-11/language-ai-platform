"""V2-R1 CORE runtime acceptance: A4, A5, A6 and A7-proxy (spec 14, section 9).

Measures a runtime-only CORE venv (built from backend/requirements-core.txt,
no dev dependencies, no tests run in it) and the backend started from it:

- A4: `du -s --block-size=1M <venv>` (MiB, disk usage; the apparent size is
  recorded too). Threshold <= 160 MiB. Owner decision 2026-12-16: the CORE
  venv is built `--without-pip` and filled from a separate tool venv
  (`<tool>/bin/pip --python <venv>/bin/python install ...`); the size with
  pip added back is recorded as a reference only, never judged.
- A5: VmRSS of the uvicorn process 30 s after start. Threshold <= 160 MiB.
- A6: VmRSS after 50 /api/ipa + 50 /api/segment requests. Threshold <= 300 MiB.
- A7-proxy: from the start command (systemd-run) returning to the first
  /api/health 200 (judged; the time from invoking it is recorded as well),
  polled every 50 ms, after `sync; echo 3 > /proc/sys/vm/drop_caches`.
  Threshold <= 5 s. Under systemd the unit gets CPUQuota=200% and
  MemoryMax=12G and runs as a non-root user: a constrained proxy of the
  2 OCPU / 12 GB target, not the target itself.

Each RSS / timing figure is the median of 3 runs. All raw values, the
environment and the commit go to a JSON file; exit 1 on any threshold breach.

    core_runtime_acceptance.py --venv V --pip-tool T --backend DIR --out FILE.json
        [--launcher systemd --user U]   (CI: root, systemd as PID 1)
        [--launcher local]              (local smoke run, no limits, no drop_caches)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request

UNIT = "lap-core"
PORT = 8000
THRESHOLDS = {"A4_venv_MiB": 160, "A5_idle_rss_MiB": 160, "A6_loaded_rss_MiB": 300, "A7_proxy_seconds": 5.0}
WORDS = ["hello", "world", "language", "listening", "shadowing",
         "comprehension", "dictation", "retell", "dialogue", "practice"]


def run(command: list[str], **kwargs) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True, **kwargs).stdout.strip()


def du_mib(path: str, apparent: bool) -> int:
    command = ["du", "-s", "--block-size=1M"] + (["--apparent-size"] if apparent else []) + [path]
    return int(run(command).split()[0])


def largest_entries(venv: str, count: int = 12) -> dict[str, int]:
    """Disk usage of the biggest site-packages entries, to explain the A4 figure."""
    import glob

    sizes = {}
    for root in glob.glob(f"{venv}/lib/python*/site-packages"):
        for entry in os.listdir(root):
            sizes[entry] = du_mib(os.path.join(root, entry), False)
    return dict(sorted(sizes.items(), key=lambda item: -item[1])[:count])


_DIST_FILES = r"""
import importlib.metadata as md, json, sys, sysconfig
purelib = sysconfig.get_paths()["purelib"]
out = {}
for dist in md.distributions():
    tops = sorted({str(f).split("/")[0] for f in (dist.files or []) if not str(f).startswith("..")})
    out[f"{dist.metadata['Name']}=={dist.version}"] = tops
print(json.dumps({"site_packages": purelib, "dists": out}))
"""


def du_bytes(path: str, apparent: bool) -> int:
    command = ["du", "-s", "--block-size=1"] + (["--apparent-size"] if apparent else []) + [path]
    return int(run(command).split()[0])


def per_distribution(venv: str) -> dict:
    """Disk / apparent size of every installed distribution (top-level entries incl. .libs and .dist-info)."""
    info = json.loads(run([f"{venv}/bin/python", "-I", "-c", _DIST_FILES]))
    site, rows, seen = info["site_packages"], [], set()
    for dist, tops in sorted(info["dists"].items()):
        paths = [os.path.join(site, top) for top in tops if os.path.exists(os.path.join(site, top))]
        shared = [path for path in paths if path in seen]
        seen.update(paths)
        own = [path for path in paths if path not in shared]
        disk = sum(du_bytes(path, False) for path in own)
        apparent = sum(du_bytes(path, True) for path in own)
        pyc = [os.path.join(root, name) for path in own if os.path.isdir(path)
               for root, _dirs, names in os.walk(path) for name in names if name.endswith(".pyc")]
        rows.append({"dist": dist, "entries": tops, "disk_MiB": round(disk / 2**20, 2),
                     "apparent_MiB": round(apparent / 2**20, 2),
                     "pyc_files": len(pyc), "pyc_apparent_MiB": round(sum(os.path.getsize(p) for p in pyc) / 2**20, 2)})
    rows.sort(key=lambda row: -row["disk_MiB"])
    site_disk, site_apparent = du_bytes(site, False), du_bytes(site, True)
    venv_disk, venv_apparent = du_bytes(venv, False), du_bytes(venv, True)
    return {
        "distributions": rows,
        "totals_MiB": {
            "distributions_disk": round(sum(r["disk_MiB"] for r in rows), 2),
            "distributions_apparent": round(sum(r["apparent_MiB"] for r in rows), 2),
            "site_packages_disk": round(site_disk / 2**20, 2),
            "site_packages_apparent": round(site_apparent / 2**20, 2),
            "venv_disk": round(venv_disk / 2**20, 2),
            "venv_apparent": round(venv_apparent / 2**20, 2),
            "pyc_apparent": round(sum(r["pyc_apparent_MiB"] for r in rows), 2),
        },
        "pyc_files": sum(r["pyc_files"] for r in rows),
        "filesystem": run(["stat", "-f", "-c", "type=%T block_size=%S fundamental_block_size=%s", venv]),
    }


def check_endpoints() -> dict:
    """Real learning endpoints from the pip-less CORE venv (mock mode), and the 503 contract."""
    expectations = [
        ("GET", "/api/health", None, 200),
        ("GET", "/api/ipa?word=hello", None, 200),
        ("POST", "/api/segment", {"text": "thequickbrownfox", "answer": "the quick brown fox"}, 200),
        ("POST", "/api/lesson/create", {"title": "Core lesson", "sentences": ["Hello world."]}, 200),
        ("GET", "/api/voices", None, 200),
        ("POST", "/api/tts", {"text": "hello", "accent": "en-US"}, 503),
    ]
    results = []
    for method, path, body, expected in expectations:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                status, payload = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, payload = error.code, error.read()
        detail = None
        if status == 503:
            detail = json.loads(payload).get("detail")
        ok = status == expected and (expected != 503 or (detail or {}).get("code") == "dependency_missing")
        if path == "/api/lesson/create" and ok:
            ok = json.loads(payload).get("title") == "Core lesson"
        results.append({"method": method, "path": path, "status": status, "expected": expected,
                        "detail": detail, "ok": ok})
    return {"checks": results, "all_ok": all(r["ok"] for r in results)}


def rss_mib(pid: int) -> float:
    with open(f"/proc/{pid}/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    raise RuntimeError("VmRSS not found")


def request(path: str, body: dict | None = None) -> None:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as response:
        if response.status != 200:
            raise RuntimeError(f"{path}: HTTP {response.status}")
        response.read()


def wait_healthy(started: float, limit: float = 120.0) -> float:
    while True:
        try:
            request("/api/health")
            return time.monotonic() - started
        except Exception:
            if time.monotonic() - started > limit:
                raise RuntimeError("backend did not become healthy")
            time.sleep(0.05)


class SystemdLauncher:
    def __init__(self, venv: str, backend: str, user: str):
        self.venv, self.backend, self.user = venv, backend, user

    def stop(self) -> None:
        subprocess.run(["systemctl", "stop", UNIT], capture_output=True)
        subprocess.run(["systemctl", "reset-failed", UNIT], capture_output=True)

    def prepare(self) -> None:
        self.stop()
        subprocess.run(["sync"], check=True)
        with open("/proc/sys/vm/drop_caches", "w", encoding="ascii") as handle:
            handle.write("3\n")

    def start(self) -> None:
        run(["systemd-run", f"--unit={UNIT}", "--property=CPUQuota=200%", "--property=MemoryMax=12G",
             f"--uid={self.user}", f"--gid={self.user}", f"--working-directory={self.backend}",
             "--setenv=AI_MODE=mock", "--",
             f"{self.venv}/bin/uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(PORT), "--workers", "1"])

    def pid(self) -> int:
        return int(run(["systemctl", "show", "-p", "MainPID", "--value", UNIT]))


class LocalLauncher:
    def __init__(self, venv: str, backend: str):
        self.venv, self.backend, self.process = venv, backend, None

    def stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.process.wait(timeout=30)
            self.process = None

    def prepare(self) -> None:
        self.stop()

    def start(self) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "TEST_POSTGRES", "CLOUD_"))}
        env["AI_MODE"] = "mock"
        self.process = subprocess.Popen(
            [f"{self.venv}/bin/uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(PORT), "--workers", "1"],
            cwd=self.backend, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def pid(self) -> int:
        return self.process.pid


def cpu_model() -> str:
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as handle:
            for line in handle:
                if line.lower().startswith(("model name", "cpu model")):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--venv", required=True)
    parser.add_argument("--pip-tool", required=True, help="separate venv whose pip installed --venv")
    parser.add_argument("--backend", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--launcher", choices=["systemd", "local"], default="systemd")
    parser.add_argument("--user", default="lapcore")
    parser.add_argument("--commit", default=os.environ.get("GITHUB_SHA", "unknown"))
    args = parser.parse_args()

    tool_pip = [f"{args.pip_tool}/bin/pip", "--python", f"{args.venv}/bin/python"]
    if run([f"{args.venv}/bin/python", "-c",
            "import importlib.util; print(importlib.util.find_spec('pip') is not None)"]) != "False":
        print("::error::The CORE venv must be built --without-pip.")
        return 1
    freeze = run(tool_pip + ["freeze", "--all"])
    pip_dirs = [path for path in __import__("glob").glob(f"{args.pip_tool}/lib/python*/site-packages/pip")]
    pip_MiB = sum(du_mib(path, False) for path in pip_dirs)
    report = {
        "commit": args.commit,
        "launcher": args.launcher,
        "environment": {
            "machine": platform.machine(),
            "cpu_model": cpu_model(),
            "cpu_count": os.cpu_count(),
            "kernel": platform.release(),
            "python": run([f"{args.venv}/bin/python", "-c", "import platform; print(platform.python_version())"]),
            "build_mode": "without-pip",
            "tool_pip": run([f"{args.pip_tool}/bin/pip", "--version"]).split()[1],
            "pip_freeze_sha256": hashlib.sha256(freeze.encode()).hexdigest(),
            "limits": "CPUQuota=200% MemoryMax=12G non-root" if args.launcher == "systemd" else "none (local smoke)",
        },
        "A4": {"du_disk_MiB": du_mib(args.venv, False), "du_apparent_MiB": du_mib(args.venv, True),
               "largest_site_packages_entries_MiB": largest_entries(args.venv),
               "reference_only_pip_package_MiB": pip_MiB,
               "reference_only_with_pip_MiB": du_mib(args.venv, False) + pip_MiB,
               "breakdown": per_distribution(args.venv)},
        "runs": [],
    }
    launcher = (SystemdLauncher(args.venv, args.backend, args.user) if args.launcher == "systemd"
                else LocalLauncher(args.venv, args.backend))
    try:
        for _ in range(3):
            launcher.prepare()
            invoked = time.monotonic()
            launcher.start()
            started = time.monotonic()  # spec 14 section 9.3: timed from when the start command returns
            healthy_at = started + wait_healthy(started)
            startup = healthy_at - started
            time.sleep(max(0.0, 30.0 - (time.monotonic() - started)))
            pid = launcher.pid()
            idle = rss_mib(pid)
            for index in range(50):
                request(f"/api/ipa?word={WORDS[index % len(WORDS)]}")
            for _ in range(50):
                request("/api/segment", {"text": "thequickbrownfoxjumpsoverthelazydog",
                                         "answer": "the quick brown fox jumps over the lazy dog"})
            loaded = rss_mib(pid)
            report["runs"].append({"startup_to_health_s": round(startup, 3),
                                   "invoke_to_health_s": round(healthy_at - invoked, 3),
                                   "idle_rss_MiB": round(idle, 1), "loaded_rss_MiB": round(loaded, 1)})
            launcher.stop()
        launcher.prepare()
        launcher.start()
        wait_healthy(time.monotonic())
        report["endpoints"] = check_endpoints()
    finally:
        launcher.stop()

    measured = {
        "A4_venv_MiB": report["A4"]["du_disk_MiB"],
        "A5_idle_rss_MiB": round(statistics.median(r["idle_rss_MiB"] for r in report["runs"]), 1),
        "A6_loaded_rss_MiB": round(statistics.median(r["loaded_rss_MiB"] for r in report["runs"]), 1),
        "A7_proxy_seconds": round(statistics.median(r["startup_to_health_s"] for r in report["runs"]), 3),
    }
    report["medians"] = measured
    report["thresholds"] = THRESHOLDS
    report["breaches"] = [key for key, value in measured.items() if value > THRESHOLDS[key]]
    if not report["endpoints"]["all_ok"]:
        report["breaches"].append("learning_endpoints")
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
    print(json.dumps(report, indent=2))
    for key in report["breaches"]:
        if key in measured:
            print(f"::error::{key} = {measured[key]} exceeds {THRESHOLDS[key]}")
        else:
            print(f"::error::{key} failed: {json.dumps(report['endpoints'])}")
    return 1 if report["breaches"] else 0


if __name__ == "__main__":
    sys.exit(main())
