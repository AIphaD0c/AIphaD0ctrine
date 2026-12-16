#!/usr/bin/env python3
"""C4.3: read-only, fail-closed review gateway. No LLM or repository writes."""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from collect_maintenance_evidence import MAIN_EVENTS, artifact_bytes, json_api
from diagnose_maintenance import load_json, timestamp
from propose_maintenance import prepare, build_request, MODEL, MAX_OUTPUT_TOKENS

PROPOSAL_WORKFLOW = "c4-proposals.yml"
DIAGNOSTIC_WORKFLOW = "c4-maintenance.yml"
ACTIONS = {
    "no_change": "no_change",
    "await_confirmation": "observe",
    "inspect_workflow": "manual_review",
    "restore_report": "manual_review",
    "investigate_build": "manual_review",
    "inspect_provider": "manual_review",
    "review_configuration": "manual_review",
    "review_quota": "manual_review",
    "verify_catalog": "manual_review",
    "review_candidates": "manual_review",
    "review_audit_warnings": "manual_review",
    "review_metadata": "metadata_review",
    "verify_replacement": "metadata_review",
}
ORDER = {"P1": 1, "P2": 2, "P3": 3, "INFO": 4}
MAX_AGE = timedelta(hours=48)
SKEW = timedelta(minutes=10)
SHA = re.compile(r"[0-9a-f]{40}\Z")
ROW_KEYS = {"finding_ref", "finding_id", "priority", "source", "source_run_id",
            "action", "action_description", "rationale_untrusted",
            "verification_untrusted", "state", "execution_authorized"}


class GateError(Exception):
    pass


def require(condition, reason):
    if not condition:
        raise GateError(reason)


def integer(value, low=0, high=10**16-1):
    return type(value) is int and low <= value <= high


def run_meta(row, expected_workflow):
    require(isinstance(row, dict), "invalid_run")
    require(integer(row.get("id"), 1), "invalid_run_id")
    require(row.get("head_branch") == "main" and row.get("status") == "completed"
            and row.get("conclusion") == "success", "upstream_not_successful")
    require(row.get("event") in {"push", "schedule", "workflow_dispatch"}, "invalid_run_event")
    require(isinstance(row.get("path"), str)
            and row["path"].split("@")[0] == ".github/workflows/" + expected_workflow,
            "wrong_workflow")
    require(isinstance(row.get("head_sha"), str) and SHA.fullmatch(row["head_sha"]),
            "invalid_commit")
    return {"run_id": row["id"], "head_sha": row["head_sha"],
            "finished_at_utc": row["updated_at"], "created_at_utc": row["created_at"],
            "conclusion": row["conclusion"], "head_branch": row["head_branch"],
            "event": row["event"], "run_attempt": row.get("run_attempt")}


def ready_run(repo, workflow, events, *, wait=False):
    """Select before filtering by completion. Never move back past a pending run."""
    pending = None
    retries = 12 if wait else 0
    for attempt in range(retries + 1):
        history = json_api(f"repos/{repo}/actions/workflows/{workflow}/runs"
                           "?branch=main&per_page=50")
        rows = [r for r in history["workflow_runs"]
                if r.get("head_branch") == "main" and r.get("event") in events]
        require(bool(rows), "upstream_run_missing")
        current = max(rows, key=lambda r: (r["created_at"], r["id"]))
        require(current.get("path") == ".github/workflows/" + workflow, "wrong_workflow")
        require(integer(current.get("id"), 1) and integer(current.get("run_attempt"), 1),
                "invalid_run")
        identity = current["created_at"], current["id"], current["run_attempt"]
        require(pending is None or identity >= pending, "upstream_history_regressed")
        if current["status"] == "completed":
            return current
        require(attempt < retries and current["status"] in {
            "requested", "waiting", "pending", "queued", "in_progress"}, "upstream_not_ready")
        pending = identity
        time.sleep(5)


def latest(repo, workflow, *, wait=False):
    run = ready_run(repo, workflow, MAIN_EVENTS, wait=wait)
    return run, run_meta(run, workflow)


def collect(repo, directory, *, wait=False):
    require(bool(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo)), "invalid_repository")
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("proposals.json", "diagnostics.json", "provenance.json"):
        (directory / name).unlink(missing_ok=True)
    proposal_run, proposal_meta = latest(repo, PROPOSAL_WORKFLOW, wait=wait)
    raw = artifact_bytes(repo, proposal_run, "c42-maintenance-proposals", "proposals.json")
    proposal = json.loads(raw)
    (directory / "proposals.json").write_bytes(raw)
    # A newer diagnostic invalidates an old proposal; never fall back to an older
    # successful live run when the latest proposal run failed or was a dry run.
    diagnostic_run, current = latest(repo, DIAGNOSTIC_WORKFLOW, wait=wait)
    provenance = {"proposal": proposal_meta, "latest_diagnostic": current}
    if proposal.get("status") == "review_required":
        rid = proposal.get("provenance", {}).get("diagnostic_run_id")
        require(integer(rid, 1), "invalid_diagnostic_reference")
        require(rid == current["run_id"], "diagnostic_superseded")
        (directory / "diagnostics.json").write_bytes(
            artifact_bytes(repo, diagnostic_run, "c4-maintenance-diagnostics", "diagnostics.json"))
    (directory / "provenance.json").write_text(json.dumps(provenance, indent=2)+"\n", encoding="utf-8")


def independent_action_allowed(identifier, priority, action):
    """Second decision layer; never use action_description or model commentary."""
    rules = {
        "c1.uncertain": {"await_confirmation", "inspect_provider"},
        "c1.unregistered": {"review_metadata", "no_change"},
        "c2.integrity": {"investigate_build"},
        "c2.warnings": {"review_audit_warnings", "no_change"},
        "c3.candidates": {"review_candidates", "no_change"},
        "catalog.mismatch": {"verify_catalog"},
        "catalog.revisions": {"no_change"},
    }
    if identifier in rules:
        return action in rules[identifier]
    if re.fullmatch(r"c[123]\.(missing|report|invalid|stale)", identifier):
        return action in {"restore_report", "inspect_workflow"}
    if re.fullmatch(r"c[123]\.workflow", identifier):
        return action == "inspect_workflow" or (identifier == "c2.workflow" and action == "investigate_build")
    if identifier.startswith("c1.missing."):
        return priority == "P2" and action in {"verify_replacement", "await_confirmation"}
    if identifier.startswith("c1.first."):
        return priority == "P3" and action == "await_confirmation"
    if re.fullmatch(r"c3\.(apple-fi|apple-us|musicbrainz|brave)\.config", identifier):
        return priority == "P2" and action == "review_configuration"
    if re.fullmatch(r"c3\.(apple-fi|apple-us|musicbrainz|brave)\.coverage", identifier):
        return (action in {"await_confirmation", "inspect_provider"} if priority == "P3"
                else priority == "P2" and action in {"inspect_provider", "review_configuration", "review_quota"})
    return False


def validate_time(meta, now):
    require(meta.get("head_branch") == "main" and meta.get("conclusion") == "success"
            and integer(meta.get("run_id"), 1), "invalid_provenance")
    require(isinstance(meta.get("head_sha"), str) and SHA.fullmatch(meta["head_sha"]), "invalid_commit")
    start, end = timestamp(meta["created_at_utc"]), timestamp(meta["finished_at_utc"])
    require(start <= end <= now + SKEW and now-end <= MAX_AGE, "stale_or_invalid_run")
    return start, end


def check(proposal, diagnostic, provenance, now):
    result = {"schema_version": 1, "checked_at_utc": now.isoformat(),
              "status": "blocked", "execution_authorized": False,
              "repository_write_authorized": False, "approved_mutations": [],
              "decisions": [], "api_calls": 0}
    try:
        pm, dm = provenance["proposal"], provenance["latest_diagnostic"]
        start, end = validate_time(pm, now)
        validate_time(dm, now)
        result["proposal_run_id"] = pm["run_id"]
        result["diagnostic_run_id"] = dm["run_id"]
        require(type(proposal.get("schema_version")) is int and proposal["schema_version"] == 1
                and proposal.get("execution_authorized") is False, "invalid_proposal_envelope")
        pt = timestamp(proposal["checked_at_utc"])
        require(start-SKEW <= pt <= end+SKEW and now-pt <= MAX_AGE and pt <= now+SKEW,
                "invalid_proposal_time")
        status = proposal.get("status")
        if status in {"dry_run_ready", "no_findings"}:
            require(proposal.get("proposals") == [] and proposal.get("api_calls") == 0,
                    "invalid_empty_proposal")
            result["status"] = "no_live_proposals"
            return result
        require(status == "review_required" and proposal.get("mode") == "live"
                and type(proposal.get("api_calls")) is int and proposal["api_calls"] == 1
                and proposal.get("model") == MODEL and pm.get("event") in {"workflow_dispatch", "schedule"}
                and type(pm.get("run_attempt")) is int and pm["run_attempt"] == 1,
                "invalid_live_authorization")
        if pm["event"] == "schedule":
            require(start.date() == pt.date() == timestamp(diagnostic["checked_at_utc"]).date()
                    == timestamp(dm["finished_at_utc"]).date(), "scheduled_diagnostic_not_current")
        require(set(proposal) == {"schema_version", "checked_at_utc", "model", "mode", "status",
                "api_calls", "execution_authorized", "usage", "provenance", "eligible_findings",
                "omitted_findings", "request_bytes", "not_proposed", "proposals"},
                "unexpected_envelope_field")
        # Reconstruct the exact C4.2 input from the independently retrieved
        # diagnostic, not from claims in the proposal artifact.
        safe, evidence, meta = prepare(diagnostic, dm, now)
        require(proposal.get("provenance") == meta, "evidence_digest_or_provenance_mismatch")
        require(timestamp(meta["diagnostic_checked_at_utc"]) <= pt+SKEW, "diagnostic_after_proposal")
        require(proposal.get("eligible_findings") == [{"ref": ref, **row} for ref, row in evidence.items()],
                "eligible_findings_mismatch")
        require(type(proposal.get("omitted_findings")) is int
                and proposal["omitted_findings"] == safe["additional_findings"],
                "omitted_findings_mismatch")
        require(type(proposal.get("request_bytes")) is int
                and proposal["request_bytes"] == len(build_request(safe)), "request_size_mismatch")
        usage = proposal["usage"]
        require(isinstance(usage, dict) and set(usage) == {"input_tokens", "output_tokens", "estimated_usd"}
                and integer(usage["input_tokens"], 1, 1_000_000)
                and integer(usage["output_tokens"], 1, MAX_OUTPUT_TOKENS),
                "invalid_usage")
        estimate = round((usage["input_tokens"] * .10 + usage["output_tokens"] * .50) / 1_000_000, 8)
        require(type(usage["estimated_usd"]) in (int, float)
                and usage["estimated_usd"] == estimate, "usage_estimate_mismatch")
        rows = proposal["proposals"]
        require(isinstance(rows, list) and 1 <= len(rows) <= 5, "invalid_proposal_count")
        seen, decisions = set(), []
        for row in rows:
            require(isinstance(row, dict) and set(row) == ROW_KEYS, "unexpected_proposal_field")
            ref, action = row["finding_ref"], row["action"]
            require(isinstance(ref, str) and ref in evidence and ref not in seen,
                    "unknown_or_duplicate_reference")
            e = evidence[ref]
            require(all(row[k] == e[k] for k in ("finding_id", "priority", "source", "source_run_id")),
                    "finding_binding_mismatch")
            require(row["state"] == "review_only" and row["execution_authorized"] is False,
                    "unexpected_execution_authority")
            require(isinstance(action, str) and action in ACTIONS and action in e["allowed_actions"]
                    and independent_action_allowed(e["finding_id"], e["priority"], action),
                    "action_denied")
            # Deliberately discard all model-generated natural language, including
            # action_description. It is not a trusted instruction, even if valid JSON.
            seen.add(ref)
            decisions.append({"finding_ref": ref, "finding_id": e["finding_id"],
                              "priority": e["priority"], "source_run_id": e["source_run_id"],
                              "action": action, "decision": ACTIONS[action],
                              "human_review_required": ACTIONS[action] in {"manual_review", "metadata_review"},
                              "execution_authorized": False})
        omitted = [ref for ref in evidence if ref not in seen]
        require(proposal.get("not_proposed") == omitted, "missing_reference_accounting")
        urgent = [ORDER[evidence[ref]["priority"]] for ref in omitted
                  if evidence[ref]["priority"] in {"P1", "P2"}]
        require(not urgent or not any(ORDER[row["priority"]] > min(urgent) for row in decisions),
                "urgent_finding_bypassed")
        result["unproposed_refs"] = omitted
        result["additional_findings"] = safe["additional_findings"]
        result["decisions"] = sorted(decisions, key=lambda x: (ORDER[x["priority"]], x["finding_ref"]))
        result["status"] = "review_gate_passed"
    except GateError as exc:
        result["error"] = str(exc)
    except Exception:
        # Never leak malformed evidence, model commentary, paths, or exception text.
        result["error"] = "invalid_evidence_or_contract"
    return result


def render(result):
    lines = ["# C4.3 — Validation and security gateway", "",
             f"Status: **{result['status']}**", "API calls: 0",
             f"Validated decisions: {len(result['decisions'])}",
             "Repository writes authorized: false", "Approved mutations: 0", ""]
    if "error" in result:
        lines.append("Blocked: " + result["error"])
    for row in result["decisions"]:
        lines.append(f"- {row['priority']} · {row['finding_ref']} · {row['action']} → {row['decision']}")
    if result.get("unproposed_refs") or result.get("additional_findings"):
        lines.append("Some diagnostic findings remain unproposed; no closure is implied.")
    lines += ["", "No model commentary is propagated. No patch or deployment is authorized.",
              "A passing gate means only that review decisions satisfy the contract.", ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true")
    parser.add_argument("--input", type=Path, default=Path("c43-input"))
    parser.add_argument("--output", type=Path, default=Path("c43-report"))
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    try:
        if args.collect:
            collect(os.environ.get("GITHUB_REPOSITORY", ""), args.input, wait=True)
        proposal = load_json(args.input/"proposals.json")
        provenance = load_json(args.input/"provenance.json")
        diagnostic = load_json(args.input/"diagnostics.json") if (args.input/"diagnostics.json").is_file() else {}
        result = check(proposal, diagnostic, provenance, now=datetime.now(timezone.utc))
    except Exception:
        result = {"schema_version": 1, "checked_at_utc": now.isoformat(), "status": "blocked",
                  "execution_authorized": False, "repository_write_authorized": False,
                  "approved_mutations": [], "decisions": [], "api_calls": 0,
                  "error": "evidence_collection_or_read_failed"}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output/"security-gate.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    summary = render(result)
    (args.output/"summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(summary)
    if result["status"] == "blocked":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
