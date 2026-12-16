import copy
import io
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import brave_budget as budget
import brave_monitoring as monitoring
import brave_resilience as resilience
import observe_external_signals as c3
from test_maintenance_provenance import completed_run, listing_for
from test_brave_budget import approved, anchor, row, pages, env, write_config

UTC = timezone.utc
D14 = datetime(2026, 12, 14, 4, 30, tzinfo=UTC)
D18 = datetime(2026, 12, 18, 10, 5, tzinfo=UTC)
D19 = datetime(2026, 12, 19, 5, tzinfo=UTC)


def finished_row(n, rid, created, event="schedule", conclusion="success"):
    r = row(n, rid, created, event=event)
    r.update(status="completed", conclusion=conclusion,
             updated_at=(budget.stamp(created)+timedelta(minutes=10)).isoformat())
    return r


def healthy_report(grant, checked=D14, rid=101, prior=None):
    day = checked.date().isoformat()
    limit = grant["slots"][day]["limit"]
    coverage = [{"provider": "brave", "status": "ok", "duplicate": False}
                for _ in range(limit)]
    coverage += [{"provider": "brave", "status": "skipped_policy",
                  "duplicate": False, "skip_reason": "reserved_limit"}
                 for _ in range(25-limit)]
    report = {"schema_version": 2, "checked_at_utc": checked.isoformat(),
              "signals": {str(i): {} for i in range(34)}, "coverage": coverage,
              "brave_execution": {"state": "budgeted", "reason": "authorized_slot",
                  "planned": 25, "unique_planned": 25, "duplicates": 0,
                  "reserved": limit, "attempts": limit},
              "brave_budget": {"state": "reserved", "grant_sha256": budget.digest(grant),
                  "run_id": rid, "day": day, "period": grant["period"], "reserved": limit}}
    decision = {"state": "prepared", "resilience_gate": {
        "state": "ready", "reason": "first_slot" if prior is None else "prior_slot_healthy",
        "previous_slot_run_id": prior}}
    report["brave_resilience"] = resilience.finish(report, decision, grant, checked, rid)
    return report


class ResilienceTests(unittest.TestCase):
    def test_error_classes_do_not_infer_balance_from_429(self):
        cases = [
            ({"http_status": 402}, "capacity_or_billing_restricted"),
            ({"http_status": 429, "api_error_code": "QUOTA_LIMITED"}, "quota_limited"),
            ({"http_status": 429}, "rate_limited"),
            ({"http_status": 422, "api_error_code": "SUBSCRIPTION_TOKEN_INVALID"}, "credential_rejected"),
            ({"http_status": 401}, "credential_rejected"),
            ({"http_status": 503}, "service_unavailable"),
            ({"error_type": "URLError"}, "network_unavailable"),
            ({"error_type": "TimeoutError"}, "network_unavailable"),
            ({"http_status": 422, "api_error_code": "VALIDATION"}, "request_rejected"),
            ({"error_type": "JSONDecodeError"}, "invalid_response"),
            ({"error_type": "secret arbitrary string", "api_error_code": "secret"}, "unexpected_failure"),
        ]
        for error, expected in cases:
            with self.subTest(error=error):
                self.assertEqual(resilience.classify(error), expected)

    def test_first_slot_does_not_read_previous_artifact(self):
        g = approved()
        history = pages([anchor(), row(71, 101, "2026-12-14T04:20:00Z")])
        with patch.object(resilience, "read_slot") as load:
            out = resilience.gate(g, {"day": "2026-12-14", "prior_reserved": 0},
                                  history, D14)
            load.assert_not_called()
        self.assertEqual(out, {"state": "ready", "reason": "first_slot",
                               "previous_slot_run_id": None})

    def test_healthy_predecessor_requires_exact_grant_run_and_chain(self):
        g = approved()
        history = pages([anchor(), finished_row(71, 101, "2026-12-14T04:20:00Z"),
                         finished_row(72, 102, "2026-12-18T10:01:00Z", "workflow_dispatch"),
                         row(73, 103, "2026-12-19T04:20:00Z")])
        reservation = {"day": "2026-12-19", "prior_reserved": 15}
        healthy = healthy_report(g, D18, 102, 101)
        with patch.object(resilience, "read_slot", return_value=healthy) as load:
            gate = resilience.gate(g, reservation, history, D19)
            load.assert_called_once_with(history[0]["workflow_runs"][2])
        self.assertEqual(gate["state"], "ready")
        self.assertEqual(gate["previous_slot_run_id"], 102)
        for mutate in ("grant", "run", "predecessor", "coverage", "future"):
            bad = copy.deepcopy(healthy)
            if mutate == "grant":
                bad["brave_budget"]["grant_sha256"] = "f"*64
            elif mutate == "run":
                bad["brave_budget"]["run_id"] = 999
            elif mutate == "predecessor":
                bad["brave_resilience"]["current"]["previous_slot_run_id"] = None
            elif mutate == "coverage":
                bad["coverage"][0]["status"] = "unavailable"
            else:
                bad["checked_at_utc"] = (D19+timedelta(days=1)).isoformat()
            with self.subTest(mutate=mutate):
                self.assertEqual(resilience.gate(g, reservation, history, D19,
                    loader=lambda _: bad)["state"], "latched")

    def test_cancelled_and_missing_previous_slot_never_authorize(self):
        g = approved()
        prior = finished_row(71, 101, "2026-12-14T04:20:00Z", conclusion="cancelled")
        current = row(72, 102, "2026-12-19T04:20:00Z")
        history = pages([anchor(), prior, current])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, g)
            with patch.object(budget, "fetch_history", return_value=history), \
                    patch.object(resilience, "read_slot") as read:
                decision = budget.prepare(root, env(102, 72), D19)
                read.assert_not_called()
            self.assertEqual(decision["state"], "blocked")
            self.assertEqual(decision["resilience_gate"]["state"], "latched")
            self.assertFalse((root/budget.DIR/"reservation.json").exists())
            self.assertIsNone(budget.claim(root, env(102, 72), D19))
        prior["conclusion"] = "success"
        with patch.object(resilience, "read_slot", side_effect=ValueError("unavailable")):
            out = resilience.gate(g, {"day": "2026-12-19", "prior_reserved": 4},
                                  history, D19)
        self.assertEqual(out["reason"], "prior_slot_unverified")
        prior["run_attempt"] = 2
        with patch.object(resilience, "read_slot") as read:
            self.assertEqual(resilience.gate(g, {"day": "2026-12-19", "prior_reserved": 4},
                history, D19)["state"], "latched")
            read.assert_not_called()

    def test_actual_latch_survives_later_catalogue_only_report(self):
        g = approved()
        report = healthy_report(g)
        report["coverage"][0] = {"provider": "brave", "status": "unavailable",
                                 "http_status": 429, "api_error_code": "QUOTA_LIMITED"}
        decision = {"state": "prepared", "resilience_gate": {
            "state": "ready", "reason": "first_slot", "previous_slot_run_id": None}}
        report["brave_resilience"] = resilience.finish(report, decision, g, D14, 101)
        self.assertEqual(report["brave_resilience"]["current"]["reason"], "quota_limited")
        later = {"checked_at_utc": D18.isoformat(),
                 "brave_budget": {"state": "blocked", "attempts": 0}}
        out = resilience.finish(later, {"state": "blocked", "reason": "event_not_eligible"},
                                g, D18, 200, report)
        self.assertEqual(out["current"]["state"], "policy_paused")
        self.assertEqual(out["last_latch"]["run_id"], 101)
        self.assertEqual(out["last_latch"]["reason"], "quota_limited")
        history = pages([anchor(), finished_row(71, 101, "2026-12-14T04:20:00Z")])
        with patch.object(resilience, "read_slot", return_value=report):
            out = resilience.gate(g, {"day": "2026-12-19", "prior_reserved": 4}, history, D19)
        self.assertEqual(out["reason"], "prior_slot_latched")

    def test_recovery_requires_new_reviewed_grant_and_later_utc_day(self):
        g = approved()
        g["checkpoint"] = {"run_id": 101, "run_number": 71,
                            "created_at_utc": "2026-12-14T04:20:00Z", "head_sha": "b"*40}
        g["approved_at_utc"] = "2026-12-14T05:00:00Z"
        g["baseline_attempts"] = 879
        g["slots"] = {"2026-12-14": {"limit": 4, "event": "schedule",
                                    "not_before_utc": "2026-12-14T05:01:00Z"}}
        with self.assertRaises(budget.BudgetError):
            budget.grant_rules(g)
        g["slots"] = {"2026-12-19": {"limit": 6, "event": "schedule",
                                    "not_before_utc": "2026-12-19T00:00:00Z"}}
        self.assertTrue(budget.grant_rules(g)["active"])
        old = healthy_report(approved())
        old["brave_resilience"]["current"]["state"] = "latched"
        old["brave_resilience"]["current"]["reason"] = "credential_rejected"
        old["brave_resilience"]["last_latch"] = dict(old["brave_resilience"]["current"])
        later = {"checked_at_utc": D19.isoformat(),
                 "brave_budget": {"state": "blocked", "attempts": 0}}
        out = resilience.finish(later, {"state": "blocked", "reason": "event_not_eligible"},
                                g, D19, 102, old)
        self.assertIsNone(out["last_latch"])

    def test_no_reservation_keeps_non_brave_observations(self):
        with patch.object(c3, "brave") as brave, \
                patch.object(c3, "get_json", return_value={"results": [], "recordings": []}) as get:
            coverage, _ = c3.collect({"a": {"title": "a", "vial": 6}}, set(), D19,
                                     "fake", event="schedule", permit=None)
        brave.assert_not_called()
        self.assertEqual(get.call_count, 3)
        self.assertTrue(all(r["status"] == "ok" for r in coverage if r["provider"] != "brave"))

    def test_exact_run_artifact_only_and_malformed_archive(self):
        g = approved()
        report = healthy_report(g)
        handle = io.BytesIO()
        with zipfile.ZipFile(handle, "w") as archive:
            archive.writestr("observations.json", json.dumps(report))
        run = {**completed_run("c3"), "id": 101}
        metadata = listing_for(handle.getvalue(), "c3-external-observations", 101)
        listing = json.dumps(metadata).encode()
        with patch.object(budget, "api_bytes", side_effect=[listing, handle.getvalue()]) as api:
            self.assertEqual(resilience.read_slot(run)["brave_budget"]["run_id"], 101)
            self.assertIn("/actions/runs/101/artifacts", api.call_args_list[0].args[0])
        with patch.object(budget, "api_bytes", side_effect=[listing, b"not a zip"]):
            with self.assertRaises(ValueError):
                resilience.read_slot(run)
        with patch.object(budget, "api_bytes", return_value=json.dumps(
                {**metadata, "total_count": 2}).encode()):
            with self.assertRaises(ValueError):
                resilience.read_slot(run)

    def test_c45_reports_latched_or_pending_without_provider_calls(self):
        g = approved()
        prior = finished_row(71, 101, "2026-12-14T04:20:00Z", conclusion="cancelled")
        history = pages([anchor(), prior])
        rules = budget.grant_rules(g)
        committed = monitoring.reservations(g, rules, history, D19)
        with patch.object(resilience, "read_slot") as load:
            status = monitoring.inspect_circuit(g, history, committed, D19)
            self.assertEqual(status["state"], "latched")
            load.assert_not_called()
        prior["status"] = "in_progress"
        self.assertEqual(monitoring.inspect_circuit(g, history, committed, D14)["state"],
                         "awaiting_slot_evidence")

    def test_typed_summary_rejects_malformed_or_future_latch(self):
        report = healthy_report(approved())
        bad = copy.deepcopy(report["brave_resilience"])
        bad["current"]["reason"] = "arbitrary error text"
        with self.assertRaises(budget.BudgetError):
            resilience.summary(bad, D14)
        bad = copy.deepcopy(report["brave_resilience"])
        bad["current"]["checked_at_utc"] = D19.isoformat()
        with self.assertRaises(budget.BudgetError):
            resilience.summary(bad, D14)


if __name__ == "__main__":
    unittest.main()
