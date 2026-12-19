#!/usr/bin/env python3
"""Retrieve bounded JSON evidence from the latest two completed main runs.

Run-scoped artifacts only; never use PR artifacts or silently fall back to
an earlier successful run. No ZIP extraction or execution of downloaded data.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import subprocess
import zipfile
import zlib
from datetime import datetime, timedelta
from pathlib import Path

from carbon_authority import REPOSITORY_ID

SOURCES = {
    "c1": ("c1-link-monitor.yml", "c1-link-report", "link-status.json"),
    "c2": ("site.yml", "c2-discoverability", "discoverability.json"),
    "c3": ("c3-external-signals.yml", "c3-external-observations", "observations.json"),
}
REPO = "AIphaD0c/AIphaD0ctrine"
MAIN_EVENTS = frozenset({"push", "workflow_dispatch", "schedule"})
# A workflow recreated under the same name needs a reviewed ID update.
PRODUCERS = {
    SOURCES["c1"][1:]: (SOURCES["c1"][0], 437891647, MAIN_EVENTS),
    SOURCES["c2"][1:]: (SOURCES["c2"][0], 436974474, MAIN_EVENTS - {"schedule"}),
    SOURCES["c3"][1:]: (SOURCES["c3"][0], 437957332, MAIN_EVENTS),
    ("c4-maintenance-diagnostics", "diagnostics.json"): ("c4-maintenance.yml", 439179748, MAIN_EVENTS),
    ("c42-maintenance-proposals", "proposals.json"): ("c4-proposals.yml", 439411368, MAIN_EVENTS),
    ("c43-security-gate", "security-gate.json"): ("c4-security.yml", 439900946,
                                                 {"push", "workflow_dispatch", "workflow_run"}),
    ("c44-maintenance-plan", "maintenance-plan.json"): ("c4-loop.yml", 439910417,
                                                       MAIN_EVENTS | {"workflow_run"}),
    ("c44-branch-handoff", "handoff.json"): ("c4-loop.yml", 439910417, {"workflow_dispatch"}),
}
MAX_BYTES = 8_000_000
EVIDENCE_ERROR_CODES = frozenset({
    "github_api_unavailable", "github_response_invalid",
    "artifact_listing_failed", "artifact_download_failed", "artifact_validation_failed",
})


class EvidenceError(ValueError):
    """A fixed diagnostic code; no command, response, path or credentials."""


def api(endpoint):
    try:
        result = subprocess.run(["gh", "api", endpoint], capture_output=True,
                                check=True, timeout=45)
    except (OSError, subprocess.SubprocessError):
        raise EvidenceError("github_api_unavailable") from None
    if len(result.stdout) > MAX_BYTES:
        raise EvidenceError("github_response_invalid")
    return result.stdout


def json_api(endpoint):
    raw = api(endpoint)
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        raise EvidenceError("github_response_invalid") from None


def select_runs(payload):
    rows = payload["workflow_runs"]
    selected = [r for r in rows if r.get("head_branch") == "main"
                and r.get("status") == "completed"
                and r.get("event") in MAIN_EVENTS]
    selected.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
    return selected[:2]


def positive(value):
    return type(value) is int and value > 0


def in_run(when, run):
    def instant(value):
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("timezone required")
        return stamp

    skew = timedelta(seconds=10)
    return instant(run["run_started_at"])-skew <= instant(when) <= instant(run["updated_at"])+skew


def trusted_run(repo, run, name, filename):
    workflow, workflow_id, events = PRODUCERS[name, filename]
    return (repo == REPO and positive(run["id"]) and positive(run["run_attempt"])
            and run["workflow_id"] == workflow_id and run["path"] == ".github/workflows/" + workflow
            and run["event"] in events and run["head_branch"] == "main"
            and run["status"] == "completed" and run["conclusion"] == "success"
            and re.fullmatch("[a-f0-9]{40}", run["head_sha"]) is not None
            and all(run[k]["id"] == int(REPOSITORY_ID) and run[k]["full_name"] == REPO
                    for k in ("repository", "head_repository")))


def artifact_bytes(repo, run, name, filename, *, reader=None):
    """Check GitHub's run, artifact metadata and archive digest before reading JSON."""
    try:
        if not trusted_run(repo, run, name, filename):
            raise ValueError("wrong producer")
        endpoint = f"repos/{repo}/actions/runs/{run['id']}/artifacts?per_page=100"
        listing = json_api(endpoint) if reader is None else json.loads(reader(endpoint))
        artifacts = listing["artifacts"]
        if (not isinstance(artifacts, list) or not positive(listing["total_count"])
                or listing["total_count"] != len(artifacts) or len(artifacts) > 100):
            raise ValueError("incomplete listing")
        matches = [a for a in artifacts if a["name"] == name]
        if len(matches) != 1:
            raise ValueError("missing or ambiguous artifact")
        a = matches[0]
        origin = a["workflow_run"]
        if (a["expired"] is not False or not positive(a["id"])
                or not positive(a["size_in_bytes"]) or a["size_in_bytes"] > MAX_BYTES
                or not re.fullmatch("sha256:[0-9a-f]{64}", a["digest"])
                or origin["id"] != run["id"] or origin["head_sha"] != run["head_sha"]
                or origin["head_branch"] != "main" or origin["repository_id"] != int(REPOSITORY_ID)
                or origin["head_repository_id"] != int(REPOSITORY_ID)
                or not in_run(a["created_at"], run)):
            raise ValueError("invalid artifact metadata")
    except EvidenceError as exc:
        reason = "artifact_listing_failed" if str(exc) == "github_api_unavailable" else "artifact_validation_failed"
        raise EvidenceError(reason) from None
    except (OSError, subprocess.SubprocessError):
        raise EvidenceError("artifact_listing_failed") from None
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        raise EvidenceError("artifact_validation_failed") from None
    try:
        raw = (reader or api)(f"repos/{repo}/actions/artifacts/{a['id']}/zip")
    except EvidenceError as exc:
        reason = "artifact_download_failed" if str(exc) == "github_api_unavailable" else "artifact_validation_failed"
        raise EvidenceError(reason) from None
    except (OSError, subprocess.SubprocessError):
        raise EvidenceError("artifact_download_failed") from None
    try:
        if len(raw) != a["size_in_bytes"] or "sha256:" + hashlib.sha256(raw).hexdigest() != a["digest"]:
            raise ValueError("archive mismatch")
        return extract_report(raw, filename)
    except (ValueError, KeyError, TypeError, EOFError, OSError, zlib.error, zipfile.BadZipFile, RuntimeError):
        raise EvidenceError("artifact_validation_failed") from None


def unique_fields(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("ambiguous JSON")
    return row


def finite_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("invalid number")
    return number


def extract_report(raw, filename):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        # upload-artifact places a single-directory artifact's files at its root.
        entries = [x for x in archive.infolist() if x.filename == filename]
        if len(entries) != 1 or not 0 < entries[0].file_size <= MAX_BYTES:
            raise ValueError("invalid report archive")
        with archive.open(entries[0]) as member:
            data = member.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("oversized report")
        if not isinstance(json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields,
                                     parse_float=finite_number, parse_constant=finite_number), dict):
            raise ValueError("invalid report JSON")
        return data


def valid_baseline(source, report, run):
    if (type(report["schema_version"]) is not int
            or not in_run(report["checked_at_utc"], run)):
        return False
    if source == "c1":
        rows = report["results"]
        return (report["schema_version"] == 1 and report["mode"] == "live"
                and isinstance(rows, list) and 0 < len(rows) <= 5000
                and all(isinstance(r["id"], str) and r["id"]
                        and isinstance(r["url"], str) and r["url"]
                        and r["status"] in {"reachable", "not_found", "restricted",
                                            "transient", "uncertain", "invalid"}
                        and (r["status"] != "not_found" or r["http_status"] in (404, 410))
                        for r in rows) and len({r["id"] for r in rows}) == len(rows))
    rows = report["ledger"]
    return (report["schema_version"] == 2
            and report["brave_summary"]["individual_results_retained"] is False
            and report["brave_resilience"]["current"]["run_id"] == run["id"]
            and isinstance(rows, list) and len(rows) <= 5000
            and all(isinstance(r[k], str) and r[k] for r in rows
                    for k in ("url", "first_seen", "last_seen"))
            and len({r["url"] for r in rows}) == len(rows))


def recover_previous(repo, source, env):
    """Use only the last eligible predecessor. A missing baseline cannot confirm a loss."""
    if source not in ("c1", "c3"):
        raise ValueError("invalid source")
    output = Path(f"{source}-previous.json")
    output.unlink(missing_ok=True)
    workflow, name, filename = SOURCES[source]
    try:
        if (repo != REPO or env["GITHUB_REPOSITORY"] != REPO
                or env["GITHUB_REPOSITORY_ID"] != REPOSITORY_ID
                or env["GITHUB_REF"] != "refs/heads/main" or env["GITHUB_EVENT_NAME"] not in MAIN_EVENTS):
            raise ValueError("wrong context")
        current_id, number = int(env["GITHUB_RUN_ID"]), int(env["GITHUB_RUN_NUMBER"])
        history = json_api(f"repos/{repo}/actions/workflows/{workflow}/runs"
                           "?branch=main&status=completed&per_page=50")
        rows = history["workflow_runs"]
        if (not positive(current_id) or not positive(number)
                or any(not positive(r["run_number"]) or not positive(r["id"]) for r in rows)):
            raise ValueError("invalid run sequence")
        prior = [r for r in rows if r["id"] != current_id and r["run_number"] < number]
        runs = select_runs({"workflow_runs": prior})
        if not runs or runs[0]["conclusion"] != "success":
            raise ValueError("no prior success")
        raw = artifact_bytes(repo, runs[0], name, filename)
        if not valid_baseline(source, json.loads(raw), runs[0]):
            raise ValueError("invalid baseline")
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        print(f"{source}: no verified previous report, starting a new baseline")
        return
    # A filesystem failure must fail the step instead of passing partial data on.
    with output.open("xb") as stream:
        stream.write(raw)


def collect(repo, output):
    if repo != REPO:
        raise ValueError("invalid repository")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {}
    for source, (workflow, artifact, filename) in SOURCES.items():
        manifest[source] = []
        for i in range(2):
            (output / f"{source}-{i}.json").unlink(missing_ok=True)
        try:
            runs = select_runs(json_api(f"repos/{repo}/actions/workflows/{workflow}/runs"
                                        "?branch=main&status=completed&per_page=20"))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            print(f"{source}: workflow history unavailable")
            continue
        for index, run in enumerate(runs):
            # Preserve provenance even if a failed workflow produced no report.
            record = {"run_id": run["id"], "head_sha": run["head_sha"],
                      "updated_at": run["updated_at"], "conclusion": run["conclusion"]}
            manifest[source].append(record)
            if run["conclusion"] != "success":
                continue
            try:
                raw = artifact_bytes(repo, run, artifact, filename)
                (output / f"{source}-{index}.json").write_bytes(raw)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
                    zipfile.BadZipFile, RuntimeError):
                print(f"{source}: report unavailable for selected run")
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--output", type=Path, default=Path("c4-input"))
    parser.add_argument("--previous", choices=("c1", "c3"))
    args = parser.parse_args()
    if args.previous:
        recover_previous(args.repo, args.previous, os.environ)
    else:
        collect(args.repo, args.output)


if __name__ == "__main__":
    main()
