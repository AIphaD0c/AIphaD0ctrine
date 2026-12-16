"""Offline K4 regression checks for GitHub metadata, archives and baseline reuse."""
import hashlib
import io
import json
import sys
import tempfile
import unittest
import zipfile
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import collect_maintenance_evidence as collector

STAMP = "2026-12-16T04:21:00Z"
REPO = "AIphaD0c/AIphaD0ctrine"
ENV = {"GITHUB_REPOSITORY": REPO, "GITHUB_REPOSITORY_ID": "1202625827",
       "GITHUB_EVENT_NAME": "schedule", "GITHUB_REF": "refs/heads/main",
       "GITHUB_RUN_ID": "124", "GITHUB_RUN_NUMBER": "11"}
C1 = {"schema_version": 1, "mode": "live", "checked_at_utc": STAMP,
      "results": [{"id": "test", "url": "https://example.org/", "status": "not_found",
                   "http_status": 404}]}
C3 = {"schema_version": 2, "checked_at_utc": STAMP, "ledger": [],
      "brave_summary": {"individual_results_retained": False},
      "brave_resilience": {"current": {"run_id": 123}}}


def completed_run(source="c1"):
    path, workflow_id = {"c1": ("c1-link-monitor.yml", 437891647),
                         "c3": ("c3-external-signals.yml", 437957332)}[source]
    repo = {"id": 1202625827, "full_name": REPO}
    return {"id": 123, "run_number": 10, "run_attempt": 1, "status": "completed",
            "conclusion": "success", "head_sha": "a"*40, "head_branch": "main",
            "event": "schedule", "workflow_id": workflow_id, "path": ".github/workflows/"+path,
            "created_at": "2026-12-16T04:20:00Z", "run_started_at": "2026-12-16T04:20:00Z",
            "updated_at": "2026-12-16T04:22:00Z", "repository": repo, "head_repository": repo}


def archive_bytes(report, filename="link-status.json"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(filename, report if isinstance(report, str) else json.dumps(report))
    return buf.getvalue()


def listing_for(raw, name="c1-link-report", run_id=123):
    origin = {"id": run_id, "head_branch": "main", "head_sha": "a"*40,
              "repository_id": 1202625827, "head_repository_id": 1202625827}
    return {"total_count": 1, "artifacts": [{"name": name, "id": 55, "expired": False,
            "size_in_bytes": len(raw), "workflow_run": origin, "created_at": STAMP,
            "digest": "sha256:"+hashlib.sha256(raw).hexdigest()}]}


class ProvenanceTests(unittest.TestCase):
    def fetch(self, run, repo=REPO):
        return collector.artifact_bytes(repo, run, "c1-link-report", "link-status.json")

    def test_wrong_repository_workflow_or_event_cannot_start_download(self):
        for key, value in (("id", True), ("head_branch", "other"), ("event", "pull_request"),
                           ("path", ".github/workflows/other.yml"), ("workflow_id", 9),
                           ("head_sha", "x"*40), ("conclusion", "failure"), ("status", "queued"),
                           ("head_repository", {"id": 1, "full_name": REPO}),
                           ("repository", {"id": 1202625827, "full_name": "other/repo"})):
            with self.subTest(field=key), patch.object(collector, "api") as api:
                with self.assertRaises(collector.EvidenceError):
                    self.fetch({**completed_run(), key: value})
                api.assert_not_called()
        with patch.object(collector, "api") as api:
            with self.assertRaises(collector.EvidenceError):
                self.fetch(completed_run(), "other/repo")
            api.assert_not_called()

    def test_listing_must_bind_one_artifact_to_exact_revision_and_attempt(self):
        raw = archive_bytes(C1)
        listing = listing_for(raw)
        artifact = listing["artifacts"][0]
        origin = artifact["workflow_run"]
        changes = [{"expired": True}, {"name": "other"}, {"digest": None},
                   {"id": -1}, {"size_in_bytes": collector.MAX_BYTES+1},
                   {"created_at": "2026-12-15T04:00:00Z"}]
        changes += [{"workflow_run": {**origin, key: value}} for key, value in
                    (("repository_id", 1), ("head_repository_id", 1), ("id", 100),
                     ("head_branch", "other"), ("head_sha", "b"*40))]
        cases = [{**listing, "total_count": 2}, {"total_count": 2, "artifacts": [artifact]*2}]
        cases.extend({**listing, "artifacts": [{**artifact, **change}]} for change in changes)
        for data in cases:
            with self.subTest(data=data), patch.object(collector, "json_api", return_value=data), \
                    patch.object(collector, "api") as download:
                with self.assertRaises(collector.EvidenceError):
                    self.fetch(completed_run())
                download.assert_not_called()

    def test_archive_must_match_size_digest_and_unique_finite_json(self):
        raw = archive_bytes(C1)
        for change in ({"size_in_bytes": 1}, {"digest": "sha256:"+"b"*64}):
            listing = listing_for(raw)
            listing["artifacts"][0].update(change)
            with patch.object(collector, "json_api", return_value=listing), \
                    patch.object(collector, "api", return_value=raw), \
                    patch.object(collector, "extract_report") as parse:
                with self.assertRaises(collector.EvidenceError):
                    self.fetch(completed_run())
                parse.assert_not_called()
        for value in ('{"x":{"a":1,"a":0}}', '{"a":NaN}', '{"a":1e9999}', '[]'):
            with self.assertRaises(ValueError):
                collector.extract_report(archive_bytes(value), "link-status.json")

    def test_c1_and_c3_accept_matching_evidence_only(self):
        for source, report in (("c1", C1), ("c3", C3)):
            workflow, name, filename = collector.SOURCES[source]
            raw = archive_bytes(report, filename)
            history = {"workflow_runs": [completed_run(source)]}
            with tempfile.TemporaryDirectory() as tmp, chdir(tmp), \
                    patch.object(collector, "json_api", side_effect=[history, listing_for(raw, name)]) as get, \
                    patch.object(collector, "api", return_value=raw):
                collector.recover_previous(REPO, source, ENV)
                self.assertIn(f"/workflows/{workflow}/runs?", get.call_args_list[0].args[0])
                self.assertEqual(Path(source+"-previous.json").read_bytes(), json.dumps(report).encode())

    def test_failed_or_unverified_latest_clears_stale_file_without_fallback(self):
        run = completed_run()
        old = {**run, "id": 122, "run_number": 9}
        for change in ({"conclusion": "failure"}, {}):
            history = {"workflow_runs": [old, {**run, **change},
                       {**run, "id": 124, "run_number": 11}, {**run, "id": 125, "run_number": 12}]}
            with tempfile.TemporaryDirectory() as tmp, chdir(tmp), \
                    patch.object(collector, "json_api", return_value=history), \
                    patch.object(collector, "artifact_bytes", side_effect=ValueError("rejected")) as read:
                Path("c1-previous.json").write_text("stale")
                collector.recover_previous(REPO, "c1", ENV)
                self.assertFalse(Path("c1-previous.json").exists())
                if change:
                    read.assert_not_called()
                else:
                    read.assert_called_once_with(REPO, run, "c1-link-report", "link-status.json")

    def test_baseline_contract_rejects_bad_evidence_even_with_verified_archive(self):
        for source, bad in (("c1", {**C1, "mode": "offline"}),
                            ("c1", {**C1, "results": C1["results"]*2}),
                            ("c1", {**C1, "results": [{**C1["results"][0], "http_status": 503}]}),
                            ("c1", {**C1, "checked_at_utc": "2026-12-10T00:00:00Z"}),
                            ("c3", {**C3, "brave_resilience": {"current": {"run_id": 9}}}),
                            ("c3", {**C3, "brave_summary": {"individual_results_retained": True}})):
            self.assertFalse(collector.valid_baseline(source, bad, completed_run(source)))


if __name__ == "__main__":
    unittest.main()
