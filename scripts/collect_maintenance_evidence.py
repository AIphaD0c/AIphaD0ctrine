#!/usr/bin/env python3
"""Retrieve bounded JSON evidence from the latest two completed main runs.

Run-scoped artifacts only; never use PR artifacts or silently fall back to
an earlier successful run. No ZIP extraction or execution of downloaded data.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import subprocess
import zipfile
from pathlib import Path

SOURCES = {
    "c1": ("c1-link-monitor.yml", "c1-link-report", "link-status.json"),
    "c2": ("site.yml", "c2-discoverability", "discoverability.json"),
    "c3": ("c3-external-signals.yml", "c3-external-observations", "observations.json"),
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
                and r.get("event") in {"push", "schedule", "workflow_dispatch"}]
    selected.sort(key=lambda r: (r["created_at"], r["id"]), reverse=True)
    return selected[:2]


def artifact_bytes(repo, run_id, name, filename):
    # Keep metadata, archive download and validation failures distinct.
    # All remain fail-closed and all existing limits/checks are preserved.
    try:
        artifacts = json_api(f"repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100")["artifacts"]
        matches = [a for a in artifacts if a.get("name") == name and a.get("expired") is False]
        if len(matches) != 1:
            raise ValueError("missing or ambiguous artifact")
        a = matches[0]
        if type(a["id"]) is not int or type(a["size_in_bytes"]) is not int or not 0 < a["size_in_bytes"] <= MAX_BYTES:
            raise ValueError("invalid artifact metadata")
    except EvidenceError as exc:
        reason = "artifact_listing_failed" if str(exc) == "github_api_unavailable" else "artifact_validation_failed"
        raise EvidenceError(reason) from None
    except (OSError, subprocess.SubprocessError):
        raise EvidenceError("artifact_listing_failed") from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise EvidenceError("artifact_validation_failed") from None
    try:
        raw = api(f"repos/{repo}/actions/artifacts/{a['id']}/zip")
    except EvidenceError as exc:
        reason = "artifact_download_failed" if str(exc) == "github_api_unavailable" else "artifact_validation_failed"
        raise EvidenceError(reason) from None
    except (OSError, subprocess.SubprocessError):
        raise EvidenceError("artifact_download_failed") from None
    try:
        return extract_report(raw, filename)
    except (ValueError, KeyError, TypeError, EOFError, OSError, zipfile.BadZipFile, RuntimeError):
        raise EvidenceError("artifact_validation_failed") from None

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
        if not isinstance(json.loads(data), dict):
            raise ValueError("invalid report JSON")
        return data


def collect(repo, output):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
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
            try:
                raw = artifact_bytes(repo, run["id"], artifact, filename)
                (output / f"{source}-{index}.json").write_bytes(raw)
            except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError,
                    zipfile.BadZipFile, RuntimeError):
                print(f"{source}: report unavailable for selected run")
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--output", type=Path, default=Path("c4-input"))
    args = parser.parse_args()
    collect(args.repo, args.output)


if __name__ == "__main__":
    main()
