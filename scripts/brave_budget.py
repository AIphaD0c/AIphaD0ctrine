#!/usr/bin/env python3
"""I3: conservative, owner-reviewed Brave allocation and durable reservation.

No provider access. GitHub history and reservation receipts are GET-only.
A daily allocation is spent in the ledger by its first eligible run, even
if cancelled, failed, unconfigured or never reaches the provider.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

REPO = "AIphaD0c/AIphaD0ctrine"
WORKFLOW_ID = 437957332
WORKFLOW_PATH = ".github/workflows/c3-external-signals.yml"
GRANT_PATH = Path("docs/I3_brave_budget.json")
DIR = Path("c3-budget")
MAX_MONTH = 1000
MAX_RUN = 25
MAX_HISTORY = 1000
MAX_BYTES = 8_000_000
RELEASE_AT = datetime(2026, 12, 18, 10, tzinfo=timezone.utc)
SHA = re.compile(r"[0-9a-f]{40}\Z")
EVENTS = {"push", "pull_request", "schedule", "workflow_dispatch"}
UTC = timezone.utc


class BudgetError(ValueError):
    """Fixed reason code only; never interpolate upstream payloads."""


def need(condition, reason):
    if not condition:
        raise BudgetError(reason)


def number(value, lower=0, upper=MAX_MONTH):
    need(type(value) is int and lower <= value <= upper, "invalid_integer")
    return value


def positive(value):
    return number(value, 1, 2**63 - 1)


def stamp(value):
    need(isinstance(value, str), "invalid_timestamp")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise BudgetError("invalid_timestamp") from None
    need(dt.tzinfo is not None and dt.utcoffset() == timedelta(0), "non_utc_timestamp")
    return dt.astimezone(UTC)


def day(value):
    need(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value), "invalid_day")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise BudgetError("invalid_day") from None


def canonical(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True) + "\n").encode()


def digest(grant):
    return hashlib.sha256(canonical(grant)).hexdigest()


def read_json(path):
    need(path.is_file() and path.stat().st_size <= MAX_BYTES, "missing_or_large_file")
    return json.loads(path.read_text(encoding="utf-8"))


def grant_rules(grant):
    need(isinstance(grant, dict) and type(grant.get("schema_version")) is int
         and grant["schema_version"] == 1, "invalid_grant_schema")
    ceiling = number(grant.get("monthly_ceiling"), 1)
    if grant.get("state") == "disabled":
        need(set(grant) == {"schema_version", "state", "monthly_ceiling", "reason"}
             and grant["reason"] == "unreconciled_balance", "invalid_disabled_grant")
        return {"active": False, "monthly_ceiling": ceiling}
    need(grant.get("state") == "approved", "grant_not_approved")
    need(set(grant) == {"schema_version", "state", "monthly_ceiling", "period",
                         "approved_at_utc", "owner", "baseline_attempts",
                         "additional_ceiling", "provider_period_confirmed",
                         "provider_no_extra_spend_confirmed", "other_usage_accounted",
                         "checkpoint", "slots"}, "invalid_grant_fields")
    need(grant["owner"] == "AIphaD0c" and all(grant[k] is True for k in (
        "provider_period_confirmed", "provider_no_extra_spend_confirmed",
        "other_usage_accounted")), "owner_reconciliation_required")
    month = grant["period"]
    need(isinstance(month, str) and re.fullmatch(r"\d{4}-\d{2}", month), "invalid_period")
    approved = stamp(grant["approved_at_utc"])
    need(approved.strftime("%Y-%m") == month, "approval_period_mismatch")
    baseline = number(grant["baseline_attempts"], 0, ceiling)
    if month == "2026-12":
        need(baseline >= 875, "december_baseline_below_i1_audit")
    additional = number(grant["additional_ceiling"], 0, ceiling-baseline)
    checkpoint = grant["checkpoint"]
    need(isinstance(checkpoint, dict) and set(checkpoint) == {
        "run_id", "run_number", "created_at_utc", "head_sha"}, "invalid_checkpoint")
    positive(checkpoint["run_id"])
    positive(checkpoint["run_number"])
    if month == "2026-12":
        need(checkpoint["run_number"] >= 70, "checkpoint_precedes_i2")
    need(isinstance(checkpoint["head_sha"], str) and SHA.fullmatch(checkpoint["head_sha"]),
         "invalid_checkpoint_revision")
    checkpoint_time = stamp(checkpoint["created_at_utc"])
    need(checkpoint_time <= approved, "checkpoint_after_approval")
    slots = grant["slots"]
    need(isinstance(slots, dict) and 1 <= len(slots) <= 31, "invalid_slots")
    total = 0
    for d, slot in slots.items():
        d0 = day(d)
        need(d.startswith(month+"-") and d0 >= approved.date()
             and d0 > checkpoint_time.date(), "slot_outside_period")
        need(isinstance(slot, dict) and set(slot) == {"limit", "event", "not_before_utc"},
             "invalid_slot")
        total += number(slot["limit"], 1, MAX_RUN)
        start = stamp(slot["not_before_utc"])
        need(start.date() == d0 and start >= approved, "invalid_slot_start")
        # No general manual escape hatch. Only Carbon's explicit post-release slot.
        if d0 == RELEASE_AT.date():
            need(slot["event"] == "workflow_dispatch" and start >= RELEASE_AT
                 and slot["limit"] == 11, "release_slot_requires_verified_manual_gate")
        else:
            need(slot["event"] == "schedule", "manual_slot_not_allowed")
    need(total <= additional and baseline+total <= ceiling, "allocation_exceeds_ceiling")
    return {"active": True, "monthly_ceiling": ceiling, "period": month,
            "baseline_attempts": baseline, "additional_ceiling": additional,
            "allocated": total, "approved_at": approved, "checkpoint_time": checkpoint_time}


def context(env, release_verified=False):
    need(env.get("GITHUB_REPOSITORY") == REPO
         and env.get("GITHUB_REF") == "refs/heads/main", "not_main")
    need(env.get("GITHUB_RUN_ATTEMPT") == "1", "rerun_denied")
    event = env.get("GITHUB_EVENT_NAME")
    need(event in {"schedule", "workflow_dispatch"}, "event_not_eligible")
    sha = env.get("GITHUB_SHA")
    need(isinstance(sha, str) and SHA.fullmatch(sha), "invalid_revision")
    if event == "workflow_dispatch":
        need(env.get("GITHUB_ACTOR") == "AIphaD0c"
             and env.get("GITHUB_TRIGGERING_ACTOR") == "AIphaD0c"
             and release_verified is True, "release_owner_confirmation_required")
    try:
        rid = positive(int(env["GITHUB_RUN_ID"]))
        rn = positive(int(env["GITHUB_RUN_NUMBER"]))
    except (ValueError, KeyError, TypeError):
        raise BudgetError("invalid_run_context") from None
    return {"run_id": rid, "run_number": rn, "head_sha": sha, "event": event}


def run_record(row):
    need(isinstance(row, dict) and row.get("workflow_id") == WORKFLOW_ID
         and isinstance(row.get("path"), str)
         and row["path"].split("@")[0] == WORKFLOW_PATH, "wrong_workflow")
    number_ = positive(row.get("run_number"))
    rid = positive(row.get("id"))
    attempt = positive(row.get("run_attempt"))
    event = row.get("event")
    need(event in EVENTS and isinstance(row.get("head_branch"), str), "invalid_run")
    sha = row.get("head_sha")
    need(isinstance(sha, str) and SHA.fullmatch(sha), "invalid_run_revision")
    actor = row.get("actor")
    need(isinstance(actor, dict) and isinstance(actor.get("login"), str), "invalid_actor")
    return {"number": number_, "id": rid, "attempt": attempt, "event": event,
            "branch": row["head_branch"], "sha": sha, "created": stamp(row.get("created_at")),
            "actor": actor["login"]}


def history_rows(pages):
    need(isinstance(pages, list) and 1 <= len(pages) <= 10, "history_unavailable")
    rows = []
    total = None
    for i, page in enumerate(pages):
        need(isinstance(page, dict), "invalid_history_page")
        n = number(page.get("total_count"), 1, MAX_HISTORY)
        if total is None:
            total = n
        need(n == total, "history_changed")
        batch = page.get("workflow_runs")
        need(isinstance(batch, list) and len(batch) == min(100, total-i*100),
             "incomplete_history_page")
        rows.extend(batch)
    need(len(rows) == total, "incomplete_history")
    checked = [run_record(r) for r in rows]
    need(len({r["id"] for r in checked}) == total
         and len({r["number"] for r in checked}) == total, "duplicate_history")
    return checked


def eligible(record, slot):
    return (record["branch"] == "main" and record["event"] == slot["event"]
            and record["created"] >= stamp(slot["not_before_utc"])
            and (record["event"] != "workflow_dispatch" or record["actor"] == "AIphaD0c"))


def authorize(grant, ctx, pages, now):
    rules = grant_rules(grant)
    need(rules["active"], "grant_disabled")
    need(now.strftime("%Y-%m") == rules["period"] and now >= rules["approved_at"],
         "outside_approved_period")
    d = now.date().isoformat()
    slot = grant["slots"].get(d)
    need(slot is not None and slot["event"] == ctx["event"], "no_eligible_slot")
    need(now >= stamp(slot["not_before_utc"]), "slot_not_open")
    checkpoint = grant["checkpoint"]
    rows = history_rows(pages)
    by_number = {r["number"]: r for r in rows}
    anchor = by_number.get(checkpoint["run_number"])
    need(anchor is not None and anchor["id"] == checkpoint["run_id"]
         and anchor["sha"] == checkpoint["head_sha"]
         and anchor["created"] == rules["checkpoint_time"]
         and anchor["branch"] == "main", "checkpoint_missing_or_changed")
    current = by_number.get(ctx["run_number"])
    need(current is not None and current["id"] == ctx["run_id"]
         and current["sha"] == ctx["head_sha"] and current["event"] == ctx["event"]
         and current["branch"] == "main" and current["attempt"] == 1
         and current["created"].date() == now.date()
         and current["created"] >= rules["approved_at"] and current["created"] <= now,
         "current_run_not_verified")
    # Deleted or missing run numbers after the pinned anchor fail closed.
    start, end = anchor["number"], max(by_number)
    need(end-start < MAX_HISTORY and ctx["run_number"] > start
         and all(n in by_number for n in range(start, end+1)), "history_gap")
    # Charge the first eligible run for each date even if no artifact survived,
    # it was cancelled, or a retry was attempted. No refunds or rollover.
    committed = {}
    for sd, allocation in grant["slots"].items():
        candidates = [r for r in rows if r["number"] > start and
                      r["created"].date().isoformat() == sd and eligible(r, allocation)]
        if candidates:
            first = min(candidates, key=lambda r: r["number"])
            committed[sd] = first
    need(d in committed and committed[d]["id"] == ctx["run_id"], "daily_slot_already_reserved")
    prior = sum(grant["slots"][sd]["limit"] for sd in committed if sd < d)
    limit = slot["limit"]
    need(prior+limit <= rules["allocated"] <= rules["additional_ceiling"], "budget_exhausted")
    expiry = min(now+timedelta(minutes=12),
                 datetime.combine(now.date()+timedelta(days=1), datetime.min.time(), UTC))
    return {"schema_version": 1, "grant_sha256": digest(grant), "period": rules["period"],
            "day": d, **ctx, "reserved": limit, "prior_reserved": prior,
            "allocated": rules["allocated"], "monthly_ceiling": rules["monthly_ceiling"],
            "baseline_attempts": rules["baseline_attempts"],
            "additional_ceiling": rules["additional_ceiling"],
            "reserved_at_utc": now.isoformat(), "expires_at_utc": expiry.isoformat()}


def api_bytes(path):
    # Fixed repo and GET endpoints; no untrusted shell interpolation or redirects
    # to arbitrary caller-supplied origins. Never print gh stderr or payloads.
    try:
        proc = subprocess.run(["gh", "api", "--method", "GET", path],
                              capture_output=True, check=True, timeout=20,
                              env={k: v for k, v in os.environ.items()
                                   if k != "BRAVE_SEARCH_API_KEY"})
    except (OSError, subprocess.SubprocessError):
        raise BudgetError("github_read_failed") from None
    need(len(proc.stdout) <= MAX_BYTES, "github_response_too_large")
    return proc.stdout


def fetch_history(grant):
    start = stamp(grant["checkpoint"]["created_at_utc"]).date().isoformat()
    pages = []
    for i in range(1, 11):
        params = urlencode({"per_page": 100, "page": i, "created": ">="+start})
        page = json.loads(api_bytes(f"repos/{REPO}/actions/workflows/{WORKFLOW_ID}/runs?{params}"))
        pages.append(page)
        total = number(page.get("total_count"), 1, MAX_HISTORY)
        if i*100 >= total:
            return pages
    raise BudgetError("incomplete_history")


def release_confirmation(env):
    try:
        path = Path(env.get("GITHUB_EVENT_PATH", ""))
        payload = read_json(path)
        # GitHub workflow_dispatch inputs are normally strings in event JSON.
        value = payload.get("inputs", {}).get("release_verified")
        return value is True or value == "true"
    except (BudgetError, OSError, ValueError, TypeError, AttributeError):
        return False


def prepare(root=Path("."), env=None, now=None):
    """Production preflight; write reservation only after a complete history check."""
    env = os.environ if env is None else env
    now = datetime.now(UTC) if now is None else now
    out = root/DIR
    # A fresh Actions workspace is required. Do not recycle earlier local state.
    out.mkdir(exist_ok=True)
    need(not (out/"reservation.json").exists(), "reservation_file_exists")
    decision = {"state": "blocked", "reason": "budget_evidence_unavailable"}
    try:
        grant = read_json(root/GRANT_PATH)
        rules = grant_rules(grant)
        if not rules["active"]:
            decision = {"state": "disabled", "reason": "unreconciled_balance",
                        "monthly_ceiling": rules["monthly_ceiling"]}
        else:
            from brave_resilience import gate
            ctx = context(env, release_confirmation(env))
            pages = fetch_history(grant)
            reservation = authorize(grant, ctx, pages, now)
            circuit = gate(grant, reservation, pages, now)
            if circuit["state"] != "ready":
                decision = {"state": "blocked", "reason": circuit["reason"],
                            "resilience_gate": circuit}
            else:
                reservation["resilience_gate"] = circuit
                with (out/"reservation.json").open("xb") as file:
                    file.write(canonical(reservation))
                decision = {"state": "prepared", "reason": "awaiting_durable_receipt",
                            "reserved": reservation["reserved"], "resilience_gate": circuit}
    except BudgetError as exc:
        # Fixed allowlisted codes only, not arbitrary upstream exception text.
        from brave_resilience import PAUSES
        reason = str(exc)
        decision = {"state": "blocked", "reason": reason if reason in PAUSES
                    else "budget_or_history_unavailable"}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        # A partial/invalid local reservation can never authorize a provider call.
        decision = {"state": "blocked", "reason": "budget_or_history_unavailable"}
    (out/"decision.json").write_bytes(canonical(decision))
    return decision


@dataclass
class Permit:
    """Single process, single run; full slot debited regardless of completion."""
    reservation: dict
    attempts: int = 0

    @property
    def limit(self):
        return self.reservation["reserved"]

    def take(self, now):
        if (now.date().isoformat() != self.reservation["day"]
                or not stamp(self.reservation["reserved_at_utc"]) <= now < stamp(self.reservation["expires_at_utc"])
                or self.attempts >= self.limit):
            return False
        self.attempts += 1
        return True


def claim(root=Path("."), env=None, now=None):
    """Verify the actual uploaded artifact bytes before permitting a request.

    Local file or artifact ID alone is not a reservation. The immutable
    receipt must be for this exact run and match the current grant and
    local bytes. A local exclusive claim prevents same-job reentry.
    """
    env = os.environ if env is None else env
    now = datetime.now(UTC) if now is None else now
    try:
        grant = read_json(root/GRANT_PATH)
        rules = grant_rules(grant)
        if not rules["active"]:
            return None
        ctx = context(env, release_confirmation(env))
        out = root/DIR
        decision = read_json(out/"decision.json")
        need(decision.get("state") == "prepared", "reservation_not_prepared")
        local = (out/"reservation.json").read_bytes()
        need(len(local) <= 16000, "invalid_reservation_size")
        reservation = json.loads(local)
        need(local == canonical(reservation), "invalid_reservation_bytes")
        need(reservation.get("schema_version") == 1
             and reservation["grant_sha256"] == digest(grant)
             and all(reservation[k] == v for k,v in ctx.items())
             and reservation["day"] == now.date().isoformat()
             and reservation["period"] == rules["period"]
             and now.strftime("%Y-%m") == rules["period"], "reservation_mismatch")
        slot = grant["slots"][reservation["day"]]
        need(slot["event"] == ctx["event"] and reservation["reserved"] == slot["limit"]
             and reservation["allocated"] == rules["allocated"]
             and reservation["baseline_attempts"] == rules["baseline_attempts"]
             and reservation["additional_ceiling"] == rules["additional_ceiling"]
             and reservation["monthly_ceiling"] == rules["monthly_ceiling"]
             and number(reservation["prior_reserved"], 0, rules["allocated"]) + slot["limit"] <= rules["allocated"],
             "reservation_budget_mismatch")
        circuit = reservation["resilience_gate"]
        need(isinstance(circuit, dict) and circuit == decision["resilience_gate"]
             and set(circuit) == {"state", "reason", "previous_slot_run_id"}
             and circuit["state"] == "ready", "resilience_gate_unverified")
        if reservation["prior_reserved"]:
            need(circuit["reason"] == "prior_slot_healthy"
                 and positive(circuit["previous_slot_run_id"]) != ctx["run_id"],
                 "prior_slot_chain_unverified")
        else:
            need(circuit["reason"] == "first_slot" and circuit["previous_slot_run_id"] is None,
                 "first_slot_chain_unverified")
        reserved = stamp(reservation["reserved_at_utc"])
        expires = stamp(reservation["expires_at_utc"])
        need(reserved.date() == now.date() and reserved >= stamp(slot["not_before_utc"])
             and reserved <= now < expires <= reserved+timedelta(minutes=12), "expired_reservation")
        artifact = positive(int(env.get("I3_RESERVATION_ARTIFACT_ID", "")))
        metadata = json.loads(api_bytes(f"repos/{REPO}/actions/artifacts/{artifact}"))
        need(metadata.get("id") == artifact and metadata.get("expired") is False
             and metadata.get("name") == f"c3-brave-reservation-{ctx['run_id']}"
             and metadata.get("workflow_run", {}).get("id") == ctx["run_id"]
             and metadata.get("workflow_run", {}).get("head_sha") == ctx["head_sha"],
             "receipt_not_bound_to_run")
        created = stamp(metadata.get("created_at"))
        need(reserved-timedelta(seconds=10) <= created <= now+timedelta(seconds=10),
             "receipt_time_mismatch")
        payload = api_bytes(f"repos/{REPO}/actions/artifacts/{artifact}/zip")
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            need(len(entries) == 1 and entries[0].filename == "reservation.json"
                 and entries[0].file_size <= 16000, "invalid_receipt_archive")
            need(archive.read(entries[0]) == local, "receipt_bytes_mismatch")
        with (out/"claimed").open("xb") as file:
            file.write(str(artifact).encode("ascii"))
        return Permit(reservation)
    except (BudgetError, OSError, ValueError, KeyError, TypeError, AttributeError,
            OverflowError, zipfile.BadZipFile, RuntimeError):
        return None


def main():
    decision = prepare()
    print("I3 budget preflight:", decision["state"], decision["reason"])
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as file:
            file.write("reserved="+("true" if decision["state"] == "prepared" else "false")+"\n")


if __name__ == "__main__":
    main()
