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
import diagnose_maintenance as c4
import collect_maintenance_evidence as collector

NOW = datetime(2026, 12, 3, 6, 10, tzinfo=timezone.utc)
SHA = "a" * 40


def stamp(hours=0):
    return (NOW - timedelta(hours=hours)).isoformat()


def c1_report(hours=1, status="reachable", confirmed=False):
    return {"schema_version": 1, "checked_at_utc": stamp(hours), "mode": "live",
            "coverage": {"signals": 34, "vials": 6, "track_unregistered_soundcloud": 34,
                         "track_unregistered_apple_music": 34, "track_unregistered_spotify": 34},
            "summary": {"registered_links": 1, "confirmed_missing": int(confirmed),
                        "new_not_found": int(status == "not_found" and not confirmed)},
            "results": [{"id": "vial:6:soundcloud", "status": status, "confirmed_missing": confirmed,
                         "http_status": 404 if status == "not_found" else 200,
                         "url": "https://example.com/secret", "detail": "UNTRUSTED INSTRUCTION"}]}


def c2_report(hours=1, errors=0):
    return {"schema_version": 1, "checked_at_utc": stamp(hours),
            "status": "fail" if errors else "pass",
            "metrics": {"signals": 34, "vials": 6, "audited_pages": 43,
                        "indexable_expected": 43, "metadata_passes": 43-errors, "sitemap_urls": 43},
            "errors": ["UNTRUSTED INSTRUCTION"] * errors, "warnings": []}


def c3_report(hours=1, brave_ok=25, mb_ok=True, configured=True, http=503,
              code=None, candidates=0):
    brave = [{"provider": "brave", "status": "ok"} for _ in range(brave_ok)]
    brave += [{"provider": "brave", "status": "unavailable" if configured else "not_configured",
               "http_status": http if configured else None, "api_error_code": code}
              for _ in range(25-brave_ok)]
    return {"schema_version": 2, "checked_at_utc": stamp(hours),
            "coverage": [{"provider": "apple-fi", "status": "ok"},
                         {"provider": "apple-us", "status": "ok"},
                         {"provider": "musicbrainz", "status": "ok" if mb_ok else "unavailable",
                          "http_status": None if mb_ok else 503}] + brave,
            "signals": {str(i): {} for i in range(34)},
            "brave_summary": {"unique_matched_urls": candidates,
                              "candidate_urls": candidates, "individual_results_retained": False},
            "observations": [{"new": False, "url": "https://example.com/secret"}]}


class DiagnosticTests(unittest.TestCase):
    def run_reports(self, reports=None, conclusions=None, shas=None, previous=None, target=None):
        reports = reports if reports is not None else {
            "c1": c1_report(), "c2": c2_report(), "c3": c3_report()}
        conclusions, shas = conclusions or {}, shas or {}
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            manifest = {}
            for n, (source, report) in enumerate(reports.items(), 1):
                manifest[source] = [{"run_id": 10*n, "head_sha": shas.get(source, SHA),
                                     "updated_at": stamp(), "conclusion": conclusions.get(source, "success")}]
                if report is not None:
                    (directory / f"{source}-0.json").write_text(json.dumps(report))
            if previous:
                manifest["c3"].append({"run_id": 999, "head_sha": SHA,
                                       "updated_at": stamp(2), "conclusion": "success"})
                (directory / "c3-1.json").write_text(json.dumps(previous))
            return c4.diagnose(manifest, directory, NOW, target)

    def test_i2_pause_is_not_outage_or_current_zero(self):
        c = c3_report()
        for row in c["coverage"]:
            if row["provider"] == "brave":
                row.update(status="skipped_policy", skip_reason="push_catalog_only", duplicate=False)
        c["brave_execution"] = {"state": "skipped_policy", "reason": "push_catalog_only",
                               "planned": 25, "unique_planned": 25, "duplicates": 0, "attempts": 0}
        c["last_brave_observation"] = {"checked_at_utc": stamp(25), "queries_ok": 25,
                                       "unique_matched_urls": 4, "candidate_urls": 1}
        result = self.run_reports({"c1": c1_report(), "c2": c2_report(), "c3": c}, target=SHA)
        self.assertEqual(result["sources"]["c3"]["state"], "available")
        self.assertFalse(any(f["id"].startswith("c3.brave.") for f in result["findings"]))
        m = result["discoverability"]["sources"]["c3"]["metrics"]
        self.assertIsNone(m["brave_matches"])
        self.assertEqual(m["last_brave_observation"]["unique_matched_urls"], 4)
        self.assertIn("not measured", c4.render(result))
        self.assertIn("historical", c4.render(result))
        c["brave_execution"]["attempts"] = 1
        self.assertEqual(self.run_reports({"c1": c1_report(), "c2": c2_report(), "c3": c})
                         ["sources"]["c3"]["state"], "invalid")

    def test_i3_budgeted_sample_is_not_outage(self):
        c = c3_report()
        rows = [r for r in c["coverage"] if r["provider"] == "brave"]
        for i, row in enumerate(rows):
            row["duplicate"] = False
            if i >= 4:
                row.update(status="skipped_policy", skip_reason="reserved_limit")
        c["brave_execution"] = {"state": "budgeted", "reason": "authorized_slot",
                               "planned": 25, "unique_planned": 25, "duplicates": 0,
                               "reserved": 4, "attempts": 4}
        c["last_brave_observation"] = None
        r = self.run_reports({"c1": c1_report(), "c2": c2_report(), "c3": c}, target=SHA)
        self.assertEqual(r["sources"]["c3"]["state"], "available")
        self.assertFalse(any(f["id"].startswith("c3.brave.") for f in r["findings"]))
        self.assertEqual(r["discoverability"]["sources"]["c3"]["metrics"]["brave_execution"]["attempts"], 4)
        self.assertIn("4 reserved", c4.render(r))
        c["brave_execution"]["reserved"] = 3
        self.assertEqual(self.run_reports({"c1": c1_report(), "c2": c2_report(), "c3": c})
                         ["sources"]["c3"]["state"], "invalid")

    def test_i2_untyped_skip_is_rejected(self):
        c = c3_report()
        c["coverage"][-1].update(status="skipped_policy", skip_reason="untrusted", duplicate=False)
        self.assertEqual(self.run_reports({"c1": c1_report(), "c2": c2_report(), "c3": c})
                         ["sources"]["c3"]["state"], "invalid")

    def test_g6_typed_metrics_and_revision_relation(self):
        c1, c2, c3 = c1_report(), c2_report(), c3_report()
        c1["coverage"].update(registered_artist_profiles=5, monitored_artist_profiles=0,
                              unmonitored_artist_profiles=5)
        c2["g5"] = {"status": "pass"}
        c2["metrics"].update(entity_ids_expected=86, entity_ids_defined_once=86,
                             indexable_pages_reachable=43, approved_watch_pages=0,
                             internal_anchors_checked=300, technical_verification_sitemap_entries=2)
        c3["brave_summary"]["class_counts"] = {k: 0 for k in c4.G6_CLASS_KEYS}
        result = self.run_reports({"c1": c1, "c2": c2, "c3": c3},
                                  shas={"c3": "b"*40}, target=SHA)
        rows = result["discoverability"]["sources"]
        self.assertEqual(rows["c1"]["metrics"]["registered_artist_profiles"], 5)
        self.assertEqual(rows["c2"]["metrics"]["graph"]["entity_ids_defined_once"], 86)
        self.assertEqual(rows["c2"]["evidence_use"], "same_revision_evidence")
        self.assertEqual(rows["c3"]["evidence_use"], "historical_or_revision_unverified")
        self.assertEqual(rows["c3"]["metrics"]["brave_class_counts"]["owned_discovery"], 0)
        self.assertNotIn("UNTRUSTED", json.dumps(result["discoverability"]))

    def test_g6_legacy_and_invalid_graph_never_pass_as_complete(self):
        result = self.run_reports(target=SHA)
        self.assertEqual(result["discoverability"]["sources"]["c2"]["metrics_state"], "legacy_partial")
        self.assertNotIn("graph", result["discoverability"]["sources"]["c2"]["metrics"])
        c2 = c2_report()
        c2["g5"] = {"status": "pass"}
        c2["metrics"].update(entity_ids_expected=86, entity_ids_defined_once=85,
                             indexable_pages_reachable=43, approved_watch_pages=0,
                             internal_anchors_checked=300, technical_verification_sitemap_entries=2)
        result = self.run_reports({"c1": c1_report(), "c2": c2, "c3": c3_report()}, target=SHA)
        self.assertEqual(result["sources"]["c2"]["state"], "invalid")
        self.assertTrue(any(f["id"] == "c2.invalid" for f in result["findings"]))

    def test_g6_failed_workflow_is_not_healthy_evidence(self):
        result = self.run_reports(conclusions={"c2": "failure"}, target=SHA)
        self.assertEqual(result["discoverability"]["sources"]["c2"]["evidence_use"],
                         "failed_workflow_evidence")
        self.assertEqual(result["status"], "critical")

    def test_healthy_with_optional_metadata(self):
        r = self.run_reports()
        self.assertEqual(r["status"], "no_action_required")
        self.assertEqual([x["id"] for x in r["findings"]], ["c1.unregistered"])
        self.assertNotIn("example.com", json.dumps(r))
        self.assertNotIn("UNTRUSTED", c4.render(r))

    def test_c2_integrity_and_failed_build_are_p1(self):
        r = self.run_reports({"c1": c1_report(), "c2": c2_report(errors=1), "c3": c3_report()},
                             {"c2": "failure"})
        self.assertEqual(r["status"], "critical")
        self.assertEqual({x["id"] for x in r["findings"] if x["priority"] == "P1"},
                         {"c2.workflow", "c2.integrity"})

    def test_passed_audit_does_not_hide_failed_browser_build(self):
        r = self.run_reports(conclusions={"c2": "failure"})
        self.assertEqual(r["status"], "critical")

    def test_missing_latest_report_not_healthy(self):
        r = self.run_reports({"c1": c1_report(), "c2": None, "c3": c3_report()})
        self.assertEqual(r["status"], "action_required")
        self.assertEqual(r["sources"]["c2"]["state"], "missing_report")

    def test_missing_source_not_healthy(self):
        r = self.run_reports({"c1": c1_report(), "c2": c2_report()})
        self.assertEqual(r["status"], "action_required")
        self.assertEqual(r["sources"]["c3"]["state"], "missing")

    def test_stale_c3_report_not_live(self):
        r = self.run_reports({"c1": c1_report(), "c2": c2_report(), "c3": c3_report(hours=49)})
        self.assertEqual(r["sources"]["c3"]["state"], "stale")
        self.assertEqual(r["status"], "action_required")

    def test_event_driven_c2_not_stale_by_age_alone(self):
        r = self.run_reports({"c1": c1_report(), "c2": c2_report(hours=240), "c3": c3_report()})
        self.assertEqual(r["sources"]["c2"]["state"], "available")

    def test_confirmed_404_vs_first_404(self):
        for confirmed, priority in [(True, "P2"), (False, "P3")]:
            r = self.run_reports({"c1": c1_report(status="not_found", confirmed=confirmed),
                                  "c2": c2_report(), "c3": c3_report()})
            self.assertEqual(r["findings"][0]["priority"], priority)

    def test_403_is_uncertain_not_missing(self):
        r = self.run_reports({"c1": c1_report(status="restricted"), "c2": c2_report(), "c3": c3_report()})
        self.assertEqual(r["status"], "watch")
        self.assertTrue(any(x["id"] == "c1.uncertain" for x in r["findings"]))

    def test_musicbrainz_single_vs_repeated_outage(self):
        reports = {"c1": c1_report(), "c2": c2_report(), "c3": c3_report(mb_ok=False)}
        first = self.run_reports(reports)
        repeated = self.run_reports(reports, previous=c3_report(hours=3, mb_ok=False))
        self.assertEqual(first["status"], "watch")
        self.assertEqual(repeated["status"], "action_required")
        self.assertIn("previous distinct run", repeated["findings"][0]["message"])

    def test_brave_auth_failure(self):
        r = self.run_reports({"c1": c1_report(), "c2": c2_report(),
                              "c3": c3_report(brave_ok=0, http=422,
                                              code="SUBSCRIPTION_TOKEN_INVALID")})
        self.assertEqual(r["status"], "action_required")
        self.assertIn("secret configuration", r["findings"][0]["recommended_action"])

    def test_brave_unconfigured(self):
        r = self.run_reports({"c1": c1_report(), "c2": c2_report(),
                              "c3": c3_report(brave_ok=0, configured=False)})
        self.assertEqual(r["status"], "action_required")
        self.assertEqual(r["findings"][0]["id"], "c3.brave.config")

    def test_incomplete_plan_and_legacy_schema_rejected(self):
        for mutation in ("plan", "schema"):
            c = c3_report()
            if mutation == "plan":
                c["coverage"].pop()
            else:
                c["schema_version"] = 1
            r = self.run_reports({"c1": c1_report(), "c2": c2_report(), "c3": c})
            self.assertEqual(r["sources"]["c3"]["state"], "invalid")

    def test_candidate_not_claimed_verified(self):
        r = self.run_reports({"c1": c1_report(), "c2": c2_report(),
                              "c3": c3_report(candidates=2)})
        self.assertEqual(r["status"], "no_action_required")
        self.assertIn("unverified candidate URLs", c4.render(r))

    def test_cross_revision_comparison(self):
        c = c2_report()
        c["metrics"]["signals"] = 33
        reports = {"c1": c1_report(), "c2": c, "c3": c3_report()}
        same = self.run_reports(reports)
        different = self.run_reports(reports, shas={"c2": "b"*40})
        self.assertTrue(any(f["id"] == "catalog.mismatch" for f in same["findings"]))
        self.assertFalse(any(f["id"] == "catalog.mismatch" for f in different["findings"]))
        self.assertTrue(any(f["id"] == "catalog.revisions" for f in different["findings"]))


class CollectorTests(unittest.TestCase):
    def test_main_completed_only_and_failed_not_hidden(self):
        def run(id, branch="main", status="completed", event="push"):
            return {"id": id, "head_branch": branch, "status": status,
                    "event": event, "created_at": f"2026-12-03T0{id}:00:00Z",
                    "conclusion": "failure" if id == 3 else "success"}
        chosen = collector.select_runs({"workflow_runs": [
            run(1), run(2), run(3), run(4, "topic"), run(5, status="in_progress"),
            run(6, event="pull_request")]})
        self.assertEqual([r["id"] for r in chosen], [3, 2])

    def test_safe_zip_read(self):
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            archive.writestr("observations.json", '{"schema_version":2}')
            archive.writestr("../../evil", "never extracted")
        self.assertEqual(json.loads(collector.extract_report(raw.getvalue(), "observations.json")),
                         {"schema_version": 2})
        with self.assertRaises(ValueError):
            collector.extract_report(raw.getvalue(), "missing.json")

    def test_duplicate_zip_member_rejected(self):
        import warnings
        raw = io.BytesIO()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            with zipfile.ZipFile(raw, "w") as archive:
                archive.writestr("report.json", "{}")
                archive.writestr("report.json", "{}")
        with self.assertRaises(ValueError):
            collector.extract_report(raw.getvalue(), "report.json")

    @patch.object(collector, "artifact_bytes", side_effect=ValueError("not available"))
    @patch.object(collector, "json_api")
    def test_failed_run_provenance_without_report(self, get, artifact):
        get.return_value = {"workflow_runs": [{"id": 77, "head_branch": "main",
            "status": "completed", "event": "push", "created_at": stamp(),
            "updated_at": stamp(), "head_sha": SHA, "conclusion": "failure"}]}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            collector.collect("AIphaD0c/AIphaD0ctrine", out)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(manifest["c2"][0]["conclusion"], "failure")
            self.assertFalse((out / "c2-0.json").exists())
            self.assertEqual(c4.diagnose(manifest, out, NOW)["status"], "critical")


if __name__ == "__main__":
    unittest.main()
