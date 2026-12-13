import copy
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import brave_budget as budget
import brave_monitoring as monitor
from test_brave_budget import approved, anchor, row, pages, write_config, SHA

UTC = timezone.utc
NOW = datetime(2026, 12, 19, 5, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[1]
I1 = budget.read_json(ROOT/monitor.AUDIT_PATH)


def put_audit(root):
    path = root/monitor.AUDIT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(budget.canonical(I1))


def execution(n=4, attempts=4):
    return {"state": "budgeted", "reason": "authorized_slot", "planned": 25,
            "unique_planned": 25, "duplicates": 0, "reserved": n, "attempts": attempts}


def paused():
    return {"state": "skipped_policy", "reason": "push_catalog_only", "planned": 25,
            "unique_planned": 25, "duplicates": 0, "attempts": 0}


def measured(g, d="2026-12-14", rid=101, reserved=4, attempts=3, ok=2):
    return {"period": "2026-12", "day": d, "run_id": rid,
            "grant_sha256": budget.digest(g), "reserved": reserved,
            "attempts": attempts, "ok": ok, "checked_at_utc": d+"T04:30:00+00:00"}


def source(g=None, ledger=None, when=NOW):
    record = {"state": "blocked" if g else "disabled", "attempts": 0}
    return {"state": "available", "checked_at_utc": when.isoformat(),
            "run_id": 500, "head_sha": SHA, "conclusion": "success",
            "providers": {"brave": {"ok": 0, "total": 25, "unavailable": 0}},
            "brave_execution": paused(),
            "brave_resource_evidence": {"state": "available", "budget": record,
                                        "attempt_evidence": ledger or []}}


class ResourceTests(unittest.TestCase):
    def test_disabled_report_historical_not_current_balance(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(budget, "fetch_history") as fetch:
            root = Path(tmp)
            write_config(root, {"schema_version": 1, "state": "disabled", "monthly_ceiling": 1000,
                                "reason": "unreconciled_balance"})
            put_audit(root)
            r = monitor.make_snapshot(root, NOW, source())
            fetch.assert_not_called()
        self.assertEqual(r["grant_state"], "disabled")
        self.assertEqual(r["latest_c3"]["attempts"], 0)
        self.assertEqual(r["i1_audit"]["modeled_remaining_at_cutoff"], 125)
        self.assertIsNone(r["provider_balance"])
        self.assertIsNone(r["provider_exhaustion_on"])
        self.assertIsNone(r["authorized_additional"])
        self.assertEqual(r["release"]["state"], "unreserved")
        ids = {x["id"] for x in r["warnings"]}
        self.assertIn("resource.brave.historical_threshold", ids)
        self.assertIn("resource.brave.release_slot_unsecured", ids)
        self.assertIn("P2", "\n".join(monitor.render(r)))
        self.assertIn("at that cutoff only", "\n".join(monitor.render(r)))

    def test_reservations_canceled_unknown_and_measured_lower_upper(self):
        g = approved()
        history = pages([anchor(), row(71, 101, "2026-12-14T04:20:00Z"),
                         row(72, 102, "2026-12-14T04:21:00Z"),
                         row(73, 103, "2026-12-19T04:20:00Z")])
        with tempfile.TemporaryDirectory() as tmp, patch.object(budget, "fetch_history",
                                                                 return_value=history) as fetch:
            root = Path(tmp)
            write_config(root, g)
            put_audit(root)
            r = monitor.make_snapshot(root, NOW, source(g, [measured(g)]))
            fetch.assert_called_once_with(g)
        f = r["forecast"]
        self.assertEqual(f["state"], "available")
        self.assertEqual(f["reserved"], 10)
        self.assertEqual(f["expired_unclaimed"], 11)
        self.assertEqual(f["future_or_today_planned"], 0)
        self.assertEqual(f["unallocated_authorized"], 4)
        self.assertEqual(f["attempts_since_grant_min"], 3)
        self.assertEqual(f["attempts_since_grant_max"], 9)
        self.assertIsNone(f["attempts_since_grant_exact"])
        self.assertEqual(f["unmeasured_slots"], 1)
        self.assertEqual(f["conservative_debit"], 885)
        self.assertEqual(r["release"]["state"], "expired_unclaimed")
        self.assertIsNone(r["provider_billed_attempts"])

    def test_pending_plan_and_release_forecast(self):
        g = approved()
        before = datetime(2026, 12, 14, 5, tzinfo=UTC)
        history = pages([anchor(), row(71, 101, "2026-12-14T04:20:00Z")])
        with tempfile.TemporaryDirectory() as tmp, patch.object(budget, "fetch_history", return_value=history):
            root = Path(tmp)
            write_config(root, g)
            put_audit(root)
            r = monitor.make_snapshot(root, before, source(g, [measured(g)], before))
        f = r["forecast"]
        self.assertEqual(f["reserved"], 4)
        self.assertEqual(f["future_or_today_planned"], 17)
        self.assertEqual(f["projected_debit"], 896)
        self.assertEqual(f["local_headroom_after_plan"], 104)
        self.assertEqual(f["attempts_since_grant_exact"], 3)
        self.assertEqual(r["release"]["state"], "allocated_awaiting_confirmation")
        self.assertIsNone(f["local_ceiling_reached_by_plan_on"])

    def test_history_gap_no_current_forecast_and_expired_grant_no_read(self):
        g = approved()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, g)
            put_audit(root)
            with patch.object(budget, "fetch_history", return_value=pages([
                    anchor(), row(72, 102, "2026-12-19T04:20:00Z")])):
                r = monitor.make_snapshot(root, NOW, source(g))
            self.assertEqual(r["forecast"]["state"], "unavailable")
            self.assertIn("resource.brave.history_unavailable", {x["id"] for x in r["warnings"]})
            with patch.object(budget, "fetch_history") as fetch:
                later = monitor.make_snapshot(root, datetime(2027, 1, 1, 5, tzinfo=UTC))
                fetch.assert_not_called()
            self.assertEqual(later["grant_state"], "outside_period")
            self.assertFalse(later["i1_audit"]["same_period"])
            self.assertNotIn("modeled_remaining_at_cutoff", later["i1_audit"])

    def test_wrong_grant_and_run_do_not_count_as_measured(self):
        g = approved()
        rules = budget.grant_rules(g)
        committed = monitor.reservations(g, rules, pages([anchor(),
            row(71, 101, "2026-12-14T04:20:00Z")]), NOW)
        for record in (dict(measured(g), grant_sha256="f"*64), dict(measured(g), run_id=999)):
            f = monitor.forecast(g, rules, committed, [record], NOW)
            self.assertEqual(f["attempts_since_grant_min"], 0)
            self.assertEqual(f["attempts_since_grant_max"], 4)
            self.assertEqual(f["unmeasured_slots"], 1)

    def test_normalization_and_carry_are_typed_and_bounded(self):
        g = approved()
        checked = datetime(2026, 12, 14, 4, 30, tzinfo=UTC)
        br = {"state": "reserved", "day": "2026-12-14", "period": "2026-12",
              "run_id": 101, "monthly_ceiling": 1000, "baseline_attempts": 875,
              "additional_ceiling": 25, "allocated": 21, "prior_reserved": 0,
              "reserved": 4, "grant_sha256": budget.digest(g)}
        report = {"schema_version": 2, "checked_at_utc": checked.isoformat(),
                  "brave_budget": br, "brave_execution": execution(attempts=3),
                  "coverage": [{"provider": "brave", "status": "ok"} for _ in range(2)]}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, g)
            report["brave_attempt_evidence"] = monitor.carry_attempts(root, None, report, checked)
            self.assertEqual(len(report["brave_attempt_evidence"]), 1)
            evidence = monitor.normalized_evidence(report, report["brave_execution"], 2, checked)
            self.assertEqual(evidence["state"], "available")
            subsequent = {"brave_budget": {"state": "blocked", "attempts": 0}}
            carried = monitor.carry_attempts(root, report, subsequent, NOW)
            self.assertEqual(carried, report["brave_attempt_evidence"])
        bad = copy.deepcopy(report)
        bad["brave_attempt_evidence"][0]["attempts"] = 5
        self.assertEqual(monitor.normalized_evidence(bad, report["brave_execution"], 2, checked)["state"], "invalid")
        bad = copy.deepcopy(report)
        bad["brave_attempt_evidence"][0]["checked_at_utc"] = NOW.isoformat()
        self.assertEqual(monitor.normalized_evidence(bad, report["brave_execution"], 2, checked)["state"], "invalid")

    def test_stale_evidence_not_reported_as_current(self):
        r, _ = monitor.latest_c3(source(when=NOW-timedelta(days=3)), NOW)
        self.assertEqual(r["state"], "stale")
        self.assertEqual(r["attempts"], 0)
        r, _ = monitor.latest_c3(source(when=NOW+timedelta(days=1)), NOW)
        self.assertEqual(r["state"], "unavailable")


if __name__ == "__main__":
    unittest.main()
