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

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 5, tzinfo=UTC)
ANCHOR_TIME = "2026-12-13T04:36:47Z"
ANCHOR_SHA = "a5641517429ad65071cd62d960ffdcc968997b54"
SHA = "b" * 40


def approved():
    return {"schema_version": 1, "state": "approved", "monthly_ceiling": 1000,
            "period": "2026-12", "approved_at_utc": "2026-12-13T05:00:00Z",
            "owner": "AIphaD0c", "baseline_attempts": 875, "additional_ceiling": 25,
            "provider_period_confirmed": True, "provider_no_extra_spend_confirmed": True,
            "other_usage_accounted": True,
            "checkpoint": {"run_id": 49067471452, "run_number": 70,
                           "created_at_utc": ANCHOR_TIME, "head_sha": ANCHOR_SHA},
            "slots": {
                "2026-12-14": {"limit": 4, "event": "schedule",
                               "not_before_utc": "2026-12-14T00:00:00Z"},
                "2026-12-18": {"limit": 11, "event": "workflow_dispatch",
                               "not_before_utc": "2026-12-18T10:00:00Z"},
                "2026-12-19": {"limit": 6, "event": "schedule",
                               "not_before_utc": "2026-12-19T00:00:00Z"}}}


def row(n, rid, created, event="schedule", attempt=1, sha=SHA, actor="AIphaD0c", branch="main"):
    return {"run_number": n, "id": rid, "created_at": created, "event": event,
            "run_attempt": attempt, "head_sha": sha, "head_branch": branch,
            "workflow_id": budget.WORKFLOW_ID, "path": budget.WORKFLOW_PATH,
            "actor": {"login": actor}, "conclusion": "cancelled"}


def anchor():
    return row(70, 49067471452, ANCHOR_TIME, "push", sha=ANCHOR_SHA)


def pages(rows):
    return [{"total_count": len(rows), "workflow_runs": rows}]


def env(rid=101, n=71, event="schedule", attempt="1"):
    return {"GITHUB_REPOSITORY": budget.REPO, "GITHUB_REF": "refs/heads/main",
            "GITHUB_RUN_ATTEMPT": attempt, "GITHUB_RUN_ID": str(rid),
            "GITHUB_RUN_NUMBER": str(n), "GITHUB_EVENT_NAME": event, "GITHUB_SHA": SHA,
            "GITHUB_ACTOR": "AIphaD0c", "GITHUB_TRIGGERING_ACTOR": "AIphaD0c",
            "GITHUB_REPOSITORY_ID": "1202625827", "GITHUB_REPOSITORY_OWNER_ID": "273951503",
            "GITHUB_ACTOR_ID": "273951503"}


def first():
    return row(71, 101, "2026-12-14T04:20:00Z")


def write_config(root, config):
    p = root/budget.GRANT_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(budget.canonical(config))


class BudgetTests(unittest.TestCase):
    def test_committed_grant_schema_is_valid(self):
        repo = Path(__file__).resolve().parents[1]
        cfg = budget.read_json(repo/budget.GRANT_PATH)
        budget.grant_rules(cfg)

    def test_disabled_grant_never_reads_github(self):
        cfg = {"schema_version": 1, "state": "disabled", "monthly_ceiling": 1000,
               "reason": "unreconciled_balance"}
        self.assertFalse(budget.grant_rules(cfg)["active"])
        with tempfile.TemporaryDirectory() as tmp, patch.object(budget, "api_bytes") as api:
            root = Path(tmp)
            write_config(root, cfg)
            self.assertEqual(budget.prepare(root, env(), NOW)["state"], "disabled")
            self.assertIsNone(budget.claim(root, env(), NOW))
            self.assertFalse((root/budget.DIR/"reservation.json").exists())
            api.assert_not_called()

    def test_integer_budget_and_no_implicit_renewal(self):
        g = approved()
        self.assertEqual(budget.grant_rules(g)["allocated"], 21)
        for k, v in (("monthly_ceiling", 1001), ("baseline_attempts", 874),
                     ("additional_ceiling", 20), ("additional_ceiling", 126),
                     ("additional_ceiling", True), ("provider_no_extra_spend_confirmed", False),
                     ("other_usage_accounted", False), ("owner", "AIphaC0d")):
            invalid = dict(g, **{k: v})
            with self.subTest(field=k, value=v), self.assertRaises(budget.BudgetError):
                budget.grant_rules(invalid)
        with self.assertRaises(budget.BudgetError):
            budget.authorize(g, budget.context(env()), pages([anchor(), first()]),
                             datetime(2027, 1, 1, 5, tzinfo=UTC))

    def test_run_bound_slot_and_cancellation_no_refund(self):
        g = approved()
        res = budget.authorize(g, budget.context(env()), pages([anchor(), first()]), NOW)
        self.assertEqual(res["reserved"], 4)
        self.assertEqual(res["prior_reserved"], 0)
        second = row(72, 102, "2026-12-14T04:21:00Z")
        with self.assertRaisesRegex(budget.BudgetError, "daily_slot_already_reserved"):
            budget.authorize(g, budget.context(env(102, 72)),
                             pages([anchor(), first(), second]), NOW)
        # Later day cannot recover a cancelled earlier day's 4 requests.
        third = row(73, 103, "2026-12-19T04:20:00Z")
        res = budget.authorize(g, budget.context(env(103, 73)),
                               pages([anchor(), first(), second, third]),
                               datetime(2026, 12, 19, 5, tzinfo=UTC))
        self.assertEqual(res["prior_reserved"], 4)
        self.assertEqual(res["reserved"], 6)
        self.assertEqual(res["allocated"], 21)

    def test_missing_checkpoint_gap_duplicate_and_truncated_history_fail(self):
        g = approved()
        later = row(73, 103, "2026-12-14T04:22:00Z")
        for history in (pages([later]), pages([anchor(), later]),
                        pages([anchor(), first(), first()]),
                        [{"total_count": 3, "workflow_runs": [anchor(), later]}]):
            with self.subTest(history_len=len(history[0]["workflow_runs"])), self.assertRaises(budget.BudgetError):
                budget.authorize(g, budget.context(env(103, 73)), history, NOW)
        with self.assertRaises(budget.BudgetError):
            budget.authorize(g, budget.context(env()), pages([anchor(), row(
                71, 101, "2026-12-14T04:20:00Z", attempt=2)]), NOW)
        for changed in (env(attempt="2"), env(event="push"),
                        dict(env(), GITHUB_REF="refs/heads/topic")):
            with self.assertRaises(budget.BudgetError):
                budget.context(changed)

    def test_release_requires_owner_confirmation_after_exact_utc_time(self):
        g = approved()
        r = row(71, 101, "2026-12-18T10:01:00Z", "workflow_dispatch")
        manual = env(event="workflow_dispatch")
        with self.assertRaises(budget.BudgetError):
            budget.context(manual, False)
        with self.assertRaises(budget.BudgetError):
            budget.context(dict(manual, GITHUB_ACTOR="AIphaC0d"), True)
        with self.assertRaises(budget.BudgetError):
            budget.context(dict(manual, GITHUB_ACTOR_ID="364665594"), True)
        ctx = budget.context(manual, True)
        with self.assertRaises(budget.BudgetError):
            budget.authorize(g, ctx, pages([anchor(), r]),
                             datetime(2026, 12, 18, 9, 59, tzinfo=UTC))
        res = budget.authorize(g, ctx, pages([anchor(), r]),
                               datetime(2026, 12, 18, 10, 5, tzinfo=UTC))
        self.assertEqual(res["reserved"], 11)
        with self.assertRaises(budget.BudgetError):
            budget.authorize(g, budget.context(env()), pages([anchor(), first()]),
                             datetime(2026, 12, 18, 10, 5, tzinfo=UTC))

    def test_durable_receipt_exact_bytes_before_claim_and_no_reentry(self):
        g = approved()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_config(root, g)
            with patch.object(budget, "fetch_history", return_value=pages([anchor(), first()])):
                decision = budget.prepare(root, env(), NOW)
            self.assertEqual(decision["state"], "prepared")
            self.assertIsNone(budget.claim(root, env(), NOW))
            local = (root/budget.DIR/"reservation.json").read_bytes()
            handle = io.BytesIO()
            with zipfile.ZipFile(handle, "w") as archive:
                archive.writestr("reservation.json", local)
            meta = {"id": 800, "expired": False, "name": "c3-brave-reservation-101",
                    "created_at": NOW.isoformat(), "workflow_run": {"id": 101, "head_sha": SHA}}
            receipt_env = dict(env(), I3_RESERVATION_ARTIFACT_ID="800")
            with patch.object(budget, "api_bytes", side_effect=[json.dumps(
                    dict(meta, workflow_run={"id": 102, "head_sha": SHA})).encode()]):
                self.assertIsNone(budget.claim(root, receipt_env, NOW))
            with patch.object(budget, "api_bytes", side_effect=[
                    json.dumps(meta).encode(), b"not a zip"]):
                self.assertIsNone(budget.claim(root, receipt_env, NOW))
            with patch.object(budget, "api_bytes", side_effect=[
                    json.dumps(meta).encode(), handle.getvalue(),
                    json.dumps(meta).encode(), handle.getvalue()]):
                permit = budget.claim(root, receipt_env, NOW)
                self.assertIsNotNone(permit)
                self.assertEqual([permit.take(NOW) for _ in range(5)], [True, True, True, True, False])
                self.assertIsNone(budget.claim(root, receipt_env, NOW))
            self.assertFalse(permit.take(NOW+timedelta(days=1)))

    def test_reservation_expires_without_refund(self):
        res = budget.authorize(approved(), budget.context(env()), pages([anchor(), first()]), NOW)
        permit = budget.Permit(res)
        self.assertFalse(permit.take(NOW+timedelta(minutes=12)))
        self.assertEqual(permit.attempts, 0)
        self.assertEqual(permit.limit, 4)


if __name__ == "__main__":
    unittest.main()
