"""Scheduled J7 integration and transport safety, with no network access."""
import contextlib
import io
import json
import os
import ssl
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_release_links as c1
import origin_monitor as j7

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE = {
    "GITHUB_EVENT_NAME": "schedule", "GITHUB_REF": "refs/heads/main",
    "GITHUB_REPOSITORY": "AIphaD0c/AIphaD0ctrine", "GITHUB_REPOSITORY_ID": "1202625827",
    "GITHUB_REPOSITORY_OWNER_ID": "273951503", "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_RUN_ID": "778", "GITHUB_SHA": "a" * 40,
    "GITHUB_WORKFLOW_REF": "AIphaD0c/AIphaD0ctrine/.github/workflows/c1-link-monitor.yml@refs/heads/main",
}


class OriginTransportTests(unittest.TestCase):
    def test_only_fixed_origin_and_paths_no_credentials_or_redirects(self):
        for name, path in (("robots", "/robots.txt"), ("main", "/AIphaD0ctrine/sitemap.xml"),
                           ("video", "/AIphaD0ctrine/video-sitemap.xml")):
            with self.subTest(name=name), patch("origin_monitor.http.client.HTTPSConnection") as https:
                conn = https.return_value
                response = conn.getresponse.return_value.__enter__.return_value
                response.status = 302
                self.assertEqual(j7.fetch(name), (302, None, "http_302"))
                https.assert_called_once_with("aiphad0c.github.io", timeout=10)
                conn.request.assert_called_once_with("GET", path, headers={
                    "User-Agent": "AIphaD0ctrine-J7/1.0", "Accept-Encoding": "identity"})
                response.read.assert_not_called()
                conn.close.assert_called_once()

    def test_media_type_size_and_truncation(self):
        for name, mime, body, size, encoding, expected in (
                ("robots", "text/plain; charset=utf-8", b"text", 4, "identity", None),
                ("robots", "text/html", b"<html>", 6, "identity", "type"),
                ("main", "application/xml", b"x", None, "identity", None),
                ("main", "application/xml", b"x", 8, "identity", "truncated"),
                ("main", "text/xml", b"x", j7.MAX_BYTES + 1, "identity", "oversize"),
                ("video", "text/xml", b"", 0, "gzip", "encoding"),
                ("video", "text/xml", b"x" * (j7.MAX_BYTES + 1), None, "identity", "oversize")):
            with self.subTest(name=name, expected=expected), patch("origin_monitor.http.client.HTTPSConnection") as factory:
                response = factory.return_value.getresponse.return_value.__enter__.return_value
                response.status, response.length = 200, size
                response.getheader.side_effect = {"Content-Type": mime, "Content-Encoding": encoding}.get
                response.read.return_value = body
                self.assertEqual(j7.fetch(name), (200, body if expected is None else None, expected))
                if size and size > j7.MAX_BYTES:
                    response.read.assert_not_called()

    def test_network_errors_are_redacted_and_not_retried(self):
        for exc, reason in ((TimeoutError, "timeout"), (ssl.SSLError, "tls"), (OSError, "network")):
            with patch("origin_monitor.http.client.HTTPSConnection") as factory:
                conn = factory.return_value
                conn.request.side_effect = exc("do not emit this")
                self.assertEqual(j7.fetch("main"), (None, None, reason))
                conn.request.assert_called_once()
                conn.close.assert_called_once()


class OriginScheduleTests(unittest.TestCase):
    @patch("origin_monitor.fetch")
    def test_no_probes_on_other_events_reruns_forks_or_offline(self, fetch):
        for key, value in (("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_EVENT_NAME", "push"),
                           ("GITHUB_EVENT_NAME", "workflow_dispatch"), ("GITHUB_RUN_ATTEMPT", "2"),
                           ("GITHUB_REPOSITORY", "other/repo"), ("GITHUB_REPOSITORY_ID", "77"),
                           ("GITHUB_REPOSITORY_OWNER_ID", "7"), ("GITHUB_REF", "refs/heads/dev"),
                           ("GITHUB_WORKFLOW_REF", "other")):
            report = {"mode": "live"}
            j7.attach(report, None, ROOT, {**SCHEDULE, key: value})
            self.assertNotIn("j7_origin", report)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SCHEDULE, clear=True), \
                patch.object(sys, "argv", ["c1", "--offline", "--output", tmp, "--root", str(ROOT)]), \
                contextlib.redirect_stdout(io.StringIO()):
            c1.main()
            self.assertNotIn("j7_origin", json.loads((Path(tmp) / "link-status.json").read_text()))
        fetch.assert_not_called()

    @patch("origin_monitor.validate", return_value=({}, []))
    @patch("origin_monitor.fetch")
    def test_new_same_changed_partial_and_full_recovery(self, fetch, validate):
        previous = None
        def run(main, video, expected):
            nonlocal previous
            fetch.side_effect = [(200, b"robots", None)] + [
                (s, None, f"http_{s}") if s != 200 else (200, b"xml", None) for s in (main, video)]
            report = {"mode": "live"}
            j7.attach(report, previous, ROOT, SCHEDULE)
            self.assertEqual(report["j7_origin"]["added"], expected)
            self.assertEqual(report["j7_origin"]["baseline"], previous is not None)
            previous = report
        run(404, 503, ["main:http_404", "video:http_503"])
        validate.assert_called_with(ROOT, {"robots": b"robots"})
        carry = {"mode": "live"}
        j7.attach(carry, previous, ROOT, dict(SCHEDULE, GITHUB_EVENT_NAME="push"))
        self.assertNotIn("j7_origin", carry)
        previous = carry
        run(404, 503, [])
        run(404, 200, [])
        run(403, 200, ["main:http_403"])
        run(200, 200, [])
        run(403, 200, ["main:http_403"])

    def test_untrusted_history_is_not_echoed(self):
        for codes in ("bad", ["main:http_404\n::error::"], [None], ["video:bogus"], ["x"] * 400):
            carry = {"mode": "live"}
            j7.attach(carry, {"j7_last_errors": codes}, ROOT, {})
            self.assertEqual(carry, {"mode": "live"})

    def test_cli_writes_bounded_evidence_separate_from_music_links(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, SCHEDULE, clear=True), \
                patch.object(sys, "argv", ["c1", "--output", tmp]), \
                patch.object(c1, "load_targets", return_value=([], {})), \
                patch.object(c1, "build_report", return_value={"mode": "live", "results": []}), \
                patch.object(c1, "render_markdown", return_value="C1\n"), \
                patch.object(j7, "fetch", return_value=(200, b"untrusted content", None)) as get, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            c1.main()
            self.assertEqual([call.args[0] for call in get.call_args_list], ["robots", "main", "video"])
            report = json.loads((Path(tmp) / "link-status.json").read_text())
            sample = report["j7_origin"]
            self.assertEqual(sample["run_id"], 778)
            self.assertEqual(report["results"], [])
            self.assertIn("main:xml", sample["added"])
            self.assertIn("video:xml", sample["added"])
            self.assertEqual(json.loads(output.getvalue().splitlines()[0].removeprefix("J7_ORIGIN ")), sample)
            self.assertNotIn("untrusted content", output.getvalue() + str(report))
            self.assertIn("J7", (Path(tmp) / "summary.md").read_text())
