#!/usr/bin/env python3
"""C4.5 read-only owner interface. Never approves, writes, or calls an LLM."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml
import maintenance_loop as loop
import maintenance_handoff as handoff
import brave_monitoring
from collect_maintenance_evidence import artifact_bytes
from diagnose_maintenance import (
    timestamp, reporting_revision, revision_state, discoverability_snapshot, render_discoverability,
)
from validate_catalog import FM_RE

REPO = loop.REPO
BASE_URL = "https://github.com/" + REPO
SHA = re.compile(r"[a-f0-9]{40}\Z")
DEFAULT_EXPIRY = "2027-01-02"
WORKFLOWS = {
    "c41": ("c4-maintenance.yml", "c4-maintenance-diagnostics", "diagnostics.json",
            {"push", "schedule", "workflow_dispatch"}),
    "c42": ("c4-proposals.yml", "c42-maintenance-proposals", "proposals.json",
            {"push", "schedule", "workflow_dispatch"}),
    "c43": ("c4-security.yml", "c43-security-gate", "security-gate.json",
            {"push", "workflow_dispatch", "workflow_run"}),
    "c44": ("c4-loop.yml", "c44-maintenance-plan", "maintenance-plan.json",
            {"push", "schedule", "workflow_dispatch", "workflow_run"}),
}
STATUS = {"critical", "action_required", "watch", "no_action_required", "review_required",
          "dry_run_ready", "no_findings", "no_live_proposals", "review_gate_passed", "blocked"}
FINDING = re.compile(r"[a-z0-9_.:-]{1,140}\Z")


def expiry(now, configured=None):
    raw = configured or DEFAULT_EXPIRY
    result = {"source": "owner_configured_date" if configured else "estimated_initial_key_date"}
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            raise ValueError
        deadline = date.fromisoformat(raw)
    except (ValueError, TypeError):
        return {**result, "status": "invalid_expiry_configuration"}
    days = (deadline - now.date()).days
    return {**result, "date": deadline.isoformat(), "days_remaining": days,
            "status": "expired_date" if days <= 0 else "renew_now" if days <= 2
                      else "renew_soon" if days <= 7 else "ok",
            "actual_key_validity_verified": False}


def fetch_source(key, now):
    workflow, artifact, filename, events = WORKFLOWS[key]
    meta = loop.latest_run(workflow, events)
    if not meta:
        return {"state": "missing"}, None
    rid = meta["id"]
    if type(rid) is not int or rid <= 0 or not SHA.fullmatch(meta.get("head_sha", "")):
        raise ValueError("invalid run")
    finished = timestamp(meta["updated_at"])
    result = {"run_id": rid, "head_sha": meta["head_sha"], "finished_at_utc": finished.isoformat(),
              "conclusion": meta["conclusion"], "url": BASE_URL + "/actions/runs/" + str(rid)}
    if meta["conclusion"] != "success":
        return {**result, "state": "failed"}, None
    if not timedelta(minutes=-10) <= now-finished <= timedelta(hours=48):
        return {**result, "state": "stale"}, None
    try:
        report = json.loads(artifact_bytes(REPO, meta, artifact, filename))
        checked = timestamp(report["checked_at_utc"])
        if (type(report.get("schema_version")) is not int or report["schema_version"] != 1
                or not timedelta(minutes=-10) <= now-checked <= timedelta(hours=48)
                or not timestamp(meta["created_at"])-timedelta(minutes=10) <= checked <= finished+timedelta(minutes=10)
                or report.get("status") not in STATUS):
            raise ValueError("invalid report")
    except Exception:
        return {**result, "state": "invalid_or_missing_artifact"}, None
    return {**result, "state": "available", "status": report["status"],
            "checked_at_utc": checked.isoformat()}, report


def prs():
    """Only locally generated marker/branch pairs; never propagate arbitrary PR text."""
    rows = []
    for state in ("open", "closed"):
        payload = loop.gh("/pulls?state="+state+"&base=main&per_page=100&sort=updated&direction=desc")
        if not isinstance(payload, list):
            raise ValueError("invalid PR history")
        # A truncated open queue is not proof of no matching PR.
        if state == "open" and len(payload) == 100:
            raise ValueError("open PR history incomplete")
        for pr in payload:
            head = pr.get("head", {}).get("ref", "")
            marker = loop.MARKER.search(pr.get("body") or "")
            number = pr.get("number")
            if (not marker or head != loop.BRANCH_PREFIX+marker[1]
                    or type(number) is not int or number <= 0):
                continue
            commit = pr.get("merge_commit_sha") or ""
            merged = bool(pr.get("merged_at")) and bool(SHA.fullmatch(commit))
            rows.append({"pr": number, "candidate_id": marker[1], "slug": marker[2],
                         "destination_sha256": marker[3], "state": "merged" if merged
                         else "closed_unmerged" if state == "closed"
                         else "draft" if pr.get("draft") is True else "open_review",
                         "merge_commit": commit if merged else None,
                         "url": BASE_URL+"/pull/"+str(number)})
    return rows


def approval_queue(root, candidates, decisions, history):
    decisions = {d["finding_ref"]: d for d in decisions}
    queue = []
    for candidate in candidates:
        if not loop.matches_apple_artist(candidate.get("apple_artist_id")):
            raise ValueError("invalid Apple artist identity")
        op = candidate["operation"]
        match = loop.guard.PATH.fullmatch(op["path"])
        if not match or op["field"] != loop.FIELD or not loop.guard.strict_destination(loop.FIELD, op["new_url"]):
            raise ValueError("invalid candidate")
        slug = match.group(1)
        key = hashlib.sha256(op["new_url"].encode("ascii")).hexdigest()
        existing = [p for p in history if p["slug"] == slug and p["destination_sha256"] == key]
        if any(p["state"] in {"draft", "open_review"} for p in existing):
            state = "already_in_review"
        elif any(p["state"] == "merged" for p in existing):
            state = "previously_merged_review_required"
        elif any(p["state"] == "closed_unmerged" for p in existing):
            state = "previously_closed_review_required"
        else:
            state = "awaiting_owner_approval"
        original = (root/op["path"]).read_bytes()
        if hashlib.sha256(original).hexdigest() != op["base_sha256"]:
            raise ValueError("changed file")
        front = FM_RE.match(original.decode("utf-8"))
        if not front:
            raise ValueError("invalid metadata")
        old = yaml.safe_load(front.group(1)).get(loop.FIELD)
        d = decisions[candidate["finding_ref"]]
        queue.append({"candidate_id": candidate["candidate_id"], "gate_run": candidate["gate_run_id"],
                      "apple_artist_id": candidate["apple_artist_id"],
                      "base_commit": candidate["base_commit"], "path": op["path"], "field": loop.FIELD,
                      "old_url": loop.apple_url(old) if old else None, "old_url_registered": bool(old),
                      "new_url": op["new_url"], "priority": d["priority"], "finding_id": d["finding_id"],
                      "state": state, "identity_verified": False, "execution_authorized": False,
                      "approval_url": BASE_URL+"/actions/workflows/c4-loop.yml",
                      "matching_prs": [p["pr"] for p in existing]})
    return queue


def make_report(root, now, configured=None):
    result = {"schema_version": 1, "checked_at_utc": now.isoformat(),
              "sources": {}, "approval_queue": [], "pull_requests": [], "feedback": [],
              "priority_findings": [], "key_expiry": expiry(now, configured),
              "approval_queue_state": "unavailable", "model_calls": 0, "writes": 0}
    reports = {}
    for key in WORKFLOWS:
        try:
            result["sources"][key], reports[key] = fetch_source(key, now)
        except Exception:
            result["sources"][key], reports[key] = {"state": "unavailable"}, None
    d = reports["c41"]
    target = reporting_revision()
    # Use only the already retrieved C4.1 evidence; no new API requests.
    result["discoverability"] = discoverability_snapshot(
        d.get("sources") if isinstance(d, dict) else None, now, target)
    result["priority_evidence_revision_state"] = revision_state(
        result["sources"]["c41"].get("head_sha"), target)
    for row in result["sources"].values():
        row["revision_state"] = revision_state(row.get("head_sha"), target)
    if d:
        result["priority_findings"] = [{"id": f["id"], "priority": f["priority"]}
            for f in d.get("findings", []) if isinstance(f, dict) and f.get("priority") in {"P1", "P2"}
            and isinstance(f.get("id"), str) and FINDING.fullmatch(f["id"])][:50]
    # I4 uses the already recovered C4.1 evidence and, only for an active
    # grant, a bounded GET of C3 run history. This does not authorize requests.
    c3 = d.get("sources", {}).get("c3") if isinstance(d, dict) and isinstance(d.get("sources"), dict) else None
    result["brave_resources"] = brave_monitoring.make_snapshot(root, now, c3)
    latest_c3 = result["brave_resources"]["latest_c3"]
    latest_c3["revision_state"] = revision_state(latest_c3.get("head_sha"), target)
    result["priority_findings"].extend(result["brave_resources"]["warnings"])
    try:
        history = prs()
        result["pull_requests"] = history
        result["pr_history_state"] = "available"
    except Exception:
        history = None
        result["pr_history_state"] = "unavailable"
    try:
        result["feedback"] = loop.feedback()
        result["feedback_state"] = "available"
    except Exception:
        result["feedback_state"] = "unavailable"
    try:
        saved = reports["c44"]
        if history is None or not saved or saved["status"] not in {"review_gate_passed", "no_live_proposals"}:
            raise ValueError("plan unavailable")
        current = loop.plan(root, now)
        # Recompute; never present stale candidates as actionable.
        keys = ("status", "gate_run_id", "base_commit", "proposal_run_id", "diagnostic_run_id",
                "decisions", "candidates", "issues", "unproposed_refs", "additional_findings")
        if not all(loop.governance_policy.strict_equal(saved[k], current[k]) for k in keys):
            raise ValueError("plan superseded")
        loop.current_main(current["base_commit"])
        queue = approval_queue(root, current["candidates"], current["decisions"], history)
        if queue:
            handoff.annotate(root, queue, current, result["sources"]["c44"]["run_id"], now)
        result["approval_queue"] = queue
        result["approval_queue_state"] = "current"
        result["gate_run"] = current["gate_run_id"]
        result["base_commit"] = current["base_commit"]
    except Exception:
        result["approval_queue_state"] = "blocked_or_superseded"
    return result


def render(report):
    lines = ["# C4.5 — Human review and notifications", "", report["checked_at_utc"], "",
             "| Stage | Evidence | Status | Revision relation |", "|---|---|---|---|"]
    for key, row in report["sources"].items():
        link = "[run]("+row["url"]+")" if "url" in row else "—"
        lines.append(f"| {key.upper()} | {row['state']} {link} | "
                     f"{row.get('status', row.get('conclusion', 'unknown'))} | "
                     f"{row.get('revision_state', 'unknown')} |")
    lines += ["", "## Owner approval queue", "",
              "Queue state: **"+report["approval_queue_state"]+"**",
              "Awaiting owner approval: "+str(sum(x["state"] == "awaiting_owner_approval" for x in report["approval_queue"]))]
    for row in report["approval_queue"]:
        lines += ["", f"- {row['priority']} · {row['path']} · {row['state']}",
                  "  - Old: "+(row["old_url"] or ("registered; inspect source" if row["old_url_registered"] else "not registered")),
                  "  - New: "+row["new_url"], "  - Gate: "+str(row["gate_run"]),
                  "  - Apple artist ID (C3): "+str(row["apple_artist_id"]),
                  "  - Base: "+row["base_commit"], "  - Candidate: "+row["candidate_id"]]
        if row["state"] == "awaiting_owner_approval":
            lines.append("  - Check the release with your distributor before [owner approval]("+row["approval_url"]+").")
        elif row["state"] == "awaiting_aiphac0d_draft":
            lines += ["  - Prepared commit: "+row["prepared_commit"],
                      f"  - Send **K7.4 {row['dispatch_run_id']}** to AIphaC0d for a draft. Do not dispatch again."]
        elif row["state"] == "branch_review_required":
            lines.append("  - Inspect the existing branch and run history. Do not dispatch again.")
    if "discoverability" in report:
        lines += render_discoverability(report["discoverability"])
    lines += ["", "## Priority findings", "",
              "Diagnostic revision relation: "
              + report.get("priority_evidence_revision_state", "unknown")
              + ". Different or unknown revision is not a current health claim.",
              "Resource warnings use the separate I4 evidence below."]
    lines += [f"- {x['priority']} · {x['id']}" for x in report["priority_findings"]]
    lines += ["", "## PR and feedback", "", "PR history: "+report["pr_history_state"],
              "Feedback: "+report["feedback_state"]]
    lines += [f"- [PR #{p['pr']}]({p['url']}) · {p['slug']} · {p['state']}" for p in report["pull_requests"]]
    lines += [f"- PR #{x['pr']} · {x['status']}" for x in report["feedback"]]
    if "brave_resources" in report:
        lines += brave_monitoring.render(report["brave_resources"])
    k = report["key_expiry"]
    lines += ["", "## API key rotation", "", "Expiry status: **"+k["status"]+"**",
              "Date: "+k.get("date", "unknown")+" · "+k["source"],
              "Actual key validity is not inferred from the configured date.",
              "Update OPENAI_KEY_EXPIRES_ON after rotating the secret. No secret is read.",
              "", "No approvals, merges, writes or model calls performed by C4.5.",
              "A missing or stale report is not evidence that no changes are needed.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=Path("c45-report"))
    args = parser.parse_args()
    report = make_report(args.root, datetime.now(timezone.utc), os.environ.get("OPENAI_KEY_EXPIRES_ON"))
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output/"report.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    summary = render(report)
    (args.output/"summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(summary)


if __name__ == "__main__":
    main()
