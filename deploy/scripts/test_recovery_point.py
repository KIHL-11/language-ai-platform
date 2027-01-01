#!/usr/bin/env python3
"""DEP-02: pairing and alarm logic of deploy/host/bin/lap-recovery-point with
synthetic snapshot histories (on schedule, delayed, failed, missing, out of
order, stale pending, DB log lag, restore-window edges). No AWS. Synthetic
results never prove a real AWS RPO/RTO.

  python3 deploy/scripts/test_recovery_point.py
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "host" / "bin" / "lap-recovery-point"
_loader = importlib.machinery.SourceFileLoader("lap_recovery_point", str(TOOL))
_spec = importlib.util.spec_from_loader("lap_recovery_point", _loader)
rp = importlib.util.module_from_spec(_spec)
_loader.exec_module(rp)

NOW = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)
GROUP = "lap-staging-media"


def iso(t: datetime) -> str:
    return t.isoformat().replace("+00:00", "Z")


def snap(minutes_ago: float, state: str = "completed", sid: str | None = None, group: str = GROUP) -> dict:
    start = NOW - timedelta(minutes=minutes_ago)
    return {"SnapshotId": sid or f"snap-{int(minutes_ago * 60):08d}", "StartTime": iso(start), "State": state,
            "Tags": [{"Key": "SnapshotGroup", "Value": group}, {"Key": "Schedule", "Value": "half-hourly"}]}


def doc(snaps, db_lag_min: float | None = 4, earliest_days: float | None = 35) -> dict:
    db = {}
    if db_lag_min is not None:
        db["latest_restorable"] = iso(NOW - timedelta(minutes=db_lag_min))
    if earliest_days is not None:
        db["earliest_restorable"] = iso(NOW - timedelta(days=earliest_days))
    return {"now": iso(NOW), "snapshot_group": GROUP, "snapshots": snaps, "db": db}


class Pairing(unittest.TestCase):
    def test_on_schedule_every_30_minutes(self):
        r = rp.evaluate(doc([snap(m) for m in (10, 40, 70, 100)]))
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual(r["pair"]["snapshot_id"], "snap-00000600")
        self.assertEqual(r["combined_recovery_point"], iso(NOW - timedelta(minutes=12)))
        self.assertEqual(r["combined_age_s"], 12 * 60)
        self.assertEqual(r["media_age_s"], 10 * 60)
        self.assertEqual(r["db_lag_s"], 4 * 60)

    def test_delayed_snapshot_within_dlm_window_raises_combined_alarm(self):
        # Both half-hourly runs slipped (DLM: "within one hour"): newest completed start 75 min ago.
        r = rp.evaluate(doc([snap(75), snap(105)]))
        self.assertFalse(r["ok"])
        self.assertEqual(r["combined_age_s"], 77 * 60)
        self.assertTrue(any("combined recovery point is 4620 s old" in p for p in r["problems"]), r["problems"])

    def test_combined_boundary_is_inclusive(self):
        r = rp.evaluate(doc([snap(58)]))  # T_db = 60 min ago exactly
        self.assertTrue(r["ok"], r["problems"])
        self.assertEqual(r["combined_age_s"], 3600)
        r = rp.evaluate(doc([snap(58 + 1 / 60)]))
        self.assertFalse(r["ok"])

    def test_failed_latest_snapshot_alarms_and_pairs_with_previous(self):
        r = rp.evaluate(doc([snap(5, "error", "snap-failed"), snap(35)]))
        self.assertFalse(r["ok"])
        self.assertEqual(r["failed_snapshots_24h"], ["snap-failed"])
        self.assertEqual(r["pair"]["snapshot_id"], "snap-00002100")
        self.assertEqual(r["combined_age_s"], 37 * 60)
        self.assertEqual(rp.metrics(r)[4], {"MetricName": "FailedSnapshots24h", "Value": 1.0, "Unit": "Count"})

    def test_failure_older_than_24h_is_history(self):
        r = rp.evaluate(doc([snap(10), snap(25 * 60, "error")]))
        self.assertTrue(r["ok"], r["problems"])

    def test_missing_snapshots(self):
        r = rp.evaluate(doc([]))
        self.assertFalse(r["ok"])
        self.assertIsNone(r["pair"])
        self.assertIn("no completed media snapshot", r["problems"])
        m = {x["MetricName"]: x["Value"] for x in rp.metrics(r)}
        self.assertEqual(m["RecoveryPairValid"], 0.0)
        self.assertGreater(m["CombinedRecoveryPointAgeSeconds"], 3600)  # breaching, never omitted

    def test_out_of_order_listing_and_completion(self):
        # Newest run still pending (completes later than an older one); listing shuffled.
        snaps = [snap(100), snap(3, "pending", "snap-newest-pending"), snap(40), snap(70), snap(10)]
        for seed in range(5):
            random.Random(seed).shuffle(snaps)
            r = rp.evaluate(doc(list(snaps)))
            self.assertTrue(r["ok"], r["problems"])
            self.assertEqual(r["pair"]["snapshot_id"], "snap-00000600")
            self.assertEqual(r["latest_completed_media"]["snapshot_id"], "snap-00000600")

    def test_stale_pending_snapshot(self):
        r = rp.evaluate(doc([snap(10), snap(3 * 60, "pending", "snap-stuck")]))
        self.assertFalse(r["ok"])
        self.assertEqual(r["stale_pending"], ["snap-stuck"])

    def test_db_log_lag_alarms_and_pairs_with_older_snapshot(self):
        # LatestRestorableTime 20 min old: the 10-min snapshot cannot pair (T_db would be
        # after the newest DB restore point); the 40-min one can.
        r = rp.evaluate(doc([snap(10), snap(40)], db_lag_min=20))
        self.assertFalse(r["ok"])
        self.assertTrue(any("database restore point is 1200 s old" in p for p in r["problems"]))
        self.assertEqual(r["pair"]["snapshot_id"], "snap-00002400")
        self.assertEqual(r["combined_age_s"], 42 * 60)

    def test_pair_must_be_inside_the_db_restore_window(self):
        # Only snapshot is older than the earliest restorable DB time (retention).
        r = rp.evaluate(doc([snap(36 * 24 * 60)], earliest_days=35))
        self.assertIsNone(r["pair"])
        self.assertIn("no media snapshot pairs with the database restore window", r["problems"])

    def test_no_db_restore_point(self):
        r = rp.evaluate(doc([snap(10)], db_lag_min=None))
        self.assertFalse(r["ok"])
        self.assertIsNone(r["pair"])
        self.assertIn("database has no LatestRestorableTime", r["problems"])

    def test_foreign_snapshots_are_never_recovery_points(self):
        r = rp.evaluate(doc([snap(5, group="lap-production-media"), snap(50)]))
        self.assertEqual(r["ignored_foreign_snapshots"], 1)
        self.assertEqual(r["pair"]["snapshot_id"], "snap-00003000")

    def test_future_snapshot_is_refused(self):
        r = rp.evaluate(doc([snap(-5, sid="snap-future"), snap(20)]))
        self.assertFalse(r["ok"])
        self.assertEqual(r["pair"]["snapshot_id"], "snap-00001200")
        self.assertTrue(any("snap-future" in p for p in r["problems"]))

    def test_aws_timestamp_forms(self):
        self.assertEqual(rp.parse_time("2026-12-11T11:58:00.123Z"), datetime(2026, 12, 11, 11, 58, 0, 123000, tzinfo=timezone.utc))
        self.assertEqual(rp.parse_time("2026-12-11T13:58:00+02:00"), datetime(2026, 12, 11, 11, 58, tzinfo=timezone.utc))
        with self.assertRaises(ValueError):
            rp.parse_time("2026-12-11T11:58:00")

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good, bad = Path(tmp, "good.json"), Path(tmp, "bad.json")
            good.write_text(json.dumps(doc([snap(10)])))
            bad.write_text(json.dumps(doc([])))
            ok = subprocess.run([sys.executable, str(TOOL), "--evaluate", str(good)], capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertTrue(json.loads(ok.stdout)["ok"])
            ko = subprocess.run([sys.executable, str(TOOL), "--evaluate", str(bad)], capture_output=True, text=True)
            self.assertEqual(ko.returncode, 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
