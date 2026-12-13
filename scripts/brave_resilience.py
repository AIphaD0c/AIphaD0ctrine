"""I5: fail-closed Brave circuit and typed failure evidence.

The previous eligible slot is checked directly by run ID, never by a
mutable 'latest report' pointer. A completed healthy slot proves its
own predecessor was checked. Missing evidence is a closed gate.
No provider requests, retries, payments, secrets or automatic recovery.
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from datetime import timedelta

import brave_budget as budget
from brave_efficiency import execution_record

FAILURES = {"capacity_or_billing_restricted", "quota_limited", "credential_rejected",
            "rate_limited", "service_unavailable", "network_unavailable",
            "request_rejected", "invalid_response", "unexpected_failure",
            "credential_missing", "reservation_expired", "release_catalog_mismatch",
            "slot_incomplete", "receipt_unverified", "prior_slot_unverified",
            "prior_slot_latched"}
PAUSES = {"grant_disabled", "event_not_eligible", "no_eligible_slot",
          "outside_approved_period", "rerun_denied", "daily_slot_already_reserved",
          "slot_not_open", "release_owner_confirmation_required"}
REASONS = {"healthy": {"slot_completed"}, "latched": FAILURES,
           "policy_paused": PAUSES, "blocked": {"budget_or_history_unavailable"}}
HASH = re.compile(r"[0-9a-f]{64}\Z")
INVALID = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError,
           zipfile.BadZipFile, RuntimeError)
AUTH_CODES = {"SUBSCRIPTION_TOKEN_INVALID", "SUBSCRIPTION_TOKEN_INACTIVE",
              "SUBSCRIPTION_TOKEN_DEACTIVATED", "SUBSCRIPTION_TOKEN_MISSING"}


def classify(row):
    """Use only allowlisted status/code/type. No bodies or exception text.

    QUOTA_LIMITED and 402 are not proof of actual balance depletion.
    A generic 429 is rate limiting, not a credit-balance reading.
    """
    code, status = row.get("api_error_code"), row.get("http_status")
    code = code if isinstance(code, str) else None
    status = status if type(status) is int else None
    if code in AUTH_CODES or status in {401, 403}:
        return "credential_rejected"
    if status == 402:
        return "capacity_or_billing_restricted"
    if code == "QUOTA_LIMITED":
        return "quota_limited"
    if code == "RATE_LIMITED" or status == 429:
        return "rate_limited"
    if code == "INTERNAL" or (type(status) is int and 500 <= status <= 599):
        return "service_unavailable"
    if code == "VALIDATION" or (type(status) is int and 300 <= status <= 499):
        return "request_rejected"
    error_type = row.get("error_type")
    error_type = error_type if isinstance(error_type, str) else None
    if error_type in {"URLError", "TimeoutError", "ConnectionError",
                                 "ConnectionResetError", "OSError", "gaierror",
                                 "SSLError", "RemoteDisconnected"}:
        return "network_unavailable"
    if error_type in {"ValueError", "JSONDecodeError", "UnicodeError",
                                 "UnicodeDecodeError", "TypeError", "KeyError"}:
        return "invalid_response"
    return "unexpected_failure"


def record(raw, before):
    """Closed vocabulary and identities; safe for C4.1 and C4.5."""
    budget.need(isinstance(raw, dict), "invalid_resilience_record")
    state, reason = raw["state"], raw["reason"]
    budget.need(state in REASONS and reason in REASONS[state], "invalid_resilience_state")
    checked = budget.stamp(raw["checked_at_utc"])
    budget.need(checked <= before, "future_resilience_record")
    run_id = raw.get("run_id")
    if run_id is not None:
        run_id = budget.positive(run_id)
    sha = raw.get("grant_sha256")
    budget.need(sha is None or (isinstance(sha, str) and HASH.fullmatch(sha)),
                "invalid_resilience_grant")
    previous = raw.get("previous_slot_run_id")
    if previous is not None:
        previous = budget.positive(previous)
        budget.need(previous != run_id, "self_referential_slot")
    if state == "healthy":
        budget.need(sha is not None and run_id is not None, "unbound_healthy_slot")
    return {"state": state, "reason": reason, "checked_at_utc": checked.isoformat(),
            "run_id": run_id, "grant_sha256": sha, "previous_slot_run_id": previous}


def summary(raw, before):
    budget.need(isinstance(raw, dict), "invalid_resilience_summary")
    current = record(raw["current"], before)
    last = raw.get("last_latch")
    if last is not None:
        last = record(last, budget.stamp(current["checked_at_utc"]))
        budget.need(last["state"] == "latched" and last["grant_sha256"] is not None
                    and last["grant_sha256"] == current["grant_sha256"],
                    "invalid_latched_history")
    if current["state"] == "healthy":
        budget.need(last is None, "healthy_slot_with_latch")
    return {"current": current, "last_latch": last}


def read_slot(run_id):
    """Retrieve only the run-scoped observation artifact; no ZIP extraction."""
    run_id = budget.positive(run_id)
    payload = json.loads(budget.api_bytes(
        f"repos/{budget.REPO}/actions/runs/{run_id}/artifacts?per_page=100"))
    artifacts = payload["artifacts"]
    budget.need(isinstance(artifacts, list) and payload["total_count"] == len(artifacts)
                and len(artifacts) <= 100, "incomplete_slot_artifacts")
    found = [a for a in artifacts if a.get("name") == "c3-external-observations"
             and a.get("expired") is False]
    budget.need(len(found) == 1, "slot_artifact_missing")
    artifact = budget.positive(found[0]["id"])
    budget.number(found[0]["size_in_bytes"], 1, budget.MAX_BYTES)
    raw = budget.api_bytes(f"repos/{budget.REPO}/actions/artifacts/{artifact}/zip")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = [e for e in archive.infolist() if e.filename == "observations.json"]
        budget.need(len(entries) == 1 and 0 < entries[0].file_size <= budget.MAX_BYTES,
                    "invalid_slot_archive")
        data = archive.read(entries[0])
    budget.need(len(data) <= budget.MAX_BYTES, "oversized_slot_report")
    return json.loads(data)


def slot_chain(grant, pages, today):
    rows = budget.history_rows(pages)
    start = grant["checkpoint"]["run_number"]
    prior = []
    for day, slot in sorted(grant["slots"].items()):
        if day >= today:
            continue
        candidates = [r for r in rows if r["number"] > start
                      and r["created"].date().isoformat() == day and budget.eligible(r, slot)]
        if candidates:
            prior.append((day, min(candidates, key=lambda r: r["number"])))
    return prior


def verify_healthy(report, grant, day, slot_run, predecessor_id, now):
    """Validate successful completion and the preceding link of the chain."""
    checked = budget.stamp(report["checked_at_utc"])
    budget.need(report.get("schema_version") == 2 and
                slot_run["created"] <= checked <= now and checked.date().isoformat() == day,
                "slot_report_time_mismatch")
    br = report["brave_budget"]
    sha = budget.digest(grant)
    limit = grant["slots"][day]["limit"]
    budget.need(br["state"] == "reserved" and br["grant_sha256"] == sha
                and br["run_id"] == slot_run["id"] and br["day"] == day
                and br["period"] == grant["period"] and br["reserved"] == limit,
                "slot_budget_mismatch")
    coverage = report["coverage"]
    budget.need(isinstance(coverage, list) and len(coverage) <= 28, "invalid_slot_coverage")
    rows = [r for r in coverage if r["provider"] == "brave"]
    budget.need(isinstance(report["signals"], dict) and
                len(rows) == 8 + min(17, len(report["signals"])), "incomplete_slot_plan")
    ex = execution_record(report["brave_execution"], len(rows))
    count_ok = sum(r["status"] == "ok" for r in rows)
    budget.need(ex["state"] == "budgeted" and ex["reserved"] == limit
                and ex["attempts"] == count_ok == min(ex["unique_planned"], limit)
                and all(type(r.get("duplicate")) is bool for r in rows)
                and sum(r["duplicate"] for r in rows) == ex["duplicates"]
                and all((r["status"] == "ok" and not r["duplicate"]) or
                        (r["status"] == "skipped_policy" and
                         r.get("skip_reason") == ("duplicate_query" if r["duplicate"] else "reserved_limit"))
                        for r in rows), "prior_slot_not_healthy")
    evidence = summary(report["brave_resilience"], checked)
    current = evidence["current"]
    budget.need(current["state"] == "healthy" and current["run_id"] == slot_run["id"]
                and current["grant_sha256"] == sha
                and budget.stamp(current["checked_at_utc"]) == checked
                and current["previous_slot_run_id"] == predecessor_id,
                "prior_slot_chain_unverified")


def gate(grant, reservation, pages, now, loader=None):
    """Check latest prior committed slot and its chain link; fail closed.

    Each I5 healthy report binds the prior checked slot. Checking that
    exact predecessor, not all historical artifacts, avoids an O(days^2)
    read loop. An older/non-I5 report cannot certify the chain.
    """
    loader = read_slot if loader is None else loader
    prior_id = None
    try:
        prior = slot_chain(grant, pages, reservation["day"])
        budget.need(sum(grant["slots"][d]["limit"] for d, _ in prior) ==
                    reservation["prior_reserved"], "prior_reservation_mismatch")
        if not prior:
            return {"state": "ready", "reason": "first_slot", "previous_slot_run_id": None}
        day, last = prior[-1]
        prior_id = last["id"]
        raw = next(r for page in pages for r in page["workflow_runs"] if r["id"] == prior_id)
        if (raw.get("status") != "completed" or raw.get("conclusion") != "success"
                or last["attempt"] != 1):
            return {"state": "latched", "reason": "prior_slot_unverified",
                    "previous_slot_run_id": prior_id}
        report = loader(prior_id)
        checked = budget.stamp(report["checked_at_utc"])
        budget.need(checked <= budget.stamp(raw["updated_at"])+timedelta(minutes=1),
                    "slot_report_after_completion")
        # A reported latch or blocked reservation remains latched; no retry.
        prior_state = summary(report["brave_resilience"], checked)["current"]
        budget.need(prior_state["run_id"] == prior_id and
                    prior_state["grant_sha256"] == budget.digest(grant), "prior_slot_identity")
        if prior_state["state"] == "latched":
            return {"state": "latched", "reason": "prior_slot_latched",
                    "previous_slot_run_id": prior_id}
        verify_healthy(report, grant, day, last, prior[-2][1]["id"] if len(prior)>1 else None, now)
        return {"state": "ready", "reason": "prior_slot_healthy", "previous_slot_run_id": prior_id}
    except INVALID + (StopIteration,):
        return {"state": "latched", "reason": "prior_slot_unverified",
                "previous_slot_run_id": prior_id}


def finish(report, decision, grant, now, run_id, previous=None):
    """Current circuit state plus a same-grant dated latch for human reports."""
    sha = None
    try:
        if budget.grant_rules(grant)["active"]:
            sha = budget.digest(grant)
    except INVALID:
        pass
    br = report.get("brave_budget", {})
    gate_ = decision.get("resilience_gate", {})
    previous_id = gate_.get("previous_slot_run_id")
    if br.get("state") == "reserved":
        ex = report["brave_execution"]
        rows = [r for r in report["coverage"] if r["provider"] == "brave"]
        failures = [r for r in rows if r["status"] == "unavailable"]
        ok = sum(r["status"] == "ok" for r in rows)
        if failures:
            state, reason = "latched", classify(failures[0])
        elif any(r["status"] == "not_configured" for r in rows):
            state, reason = "latched", "credential_missing"
        elif any(r.get("skip_reason") == "reservation_expired" for r in rows):
            state, reason = "latched", "reservation_expired"
        elif any(r.get("skip_reason") == "release_catalog_mismatch" for r in rows):
            state, reason = "latched", "release_catalog_mismatch"
        elif (gate_.get("state") == "ready" and ex["attempts"] == ok ==
              min(ex["reserved"], ex["unique_planned"])):
            state, reason = "healthy", "slot_completed"
        else:
            state, reason = "latched", "slot_incomplete"
    elif gate_.get("state") == "latched":
        state, reason = "latched", gate_["reason"]
    elif decision.get("state") == "prepared":
        state, reason = "latched", "receipt_unverified"
    elif br.get("state") == "disabled":
        state, reason = "policy_paused", "grant_disabled"
    elif decision.get("reason") in PAUSES:
        state, reason = "policy_paused", decision["reason"]
    else:
        state, reason = "blocked", "budget_or_history_unavailable"
    current = record({"state": state, "reason": reason, "checked_at_utc": report["checked_at_utc"],
                      "run_id": run_id, "grant_sha256": sha, "previous_slot_run_id": previous_id}, now)
    last = None
    if state != "healthy" and sha is not None:
        try:
            old = summary(previous["brave_resilience"], budget.stamp(previous["checked_at_utc"]))
            candidate = old["last_latch"]
            if candidate and candidate["grant_sha256"] == sha and (
                    budget.stamp(candidate["checked_at_utc"]) < budget.stamp(current["checked_at_utc"])):
                last = candidate
        except INVALID:
            pass
        if state == "latched" and (last is None or reason not in
                                   {"prior_slot_latched", "prior_slot_unverified"}):
            last = current
    return summary({"current": current, "last_latch": last}, now)
