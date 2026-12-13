"""I4: read-only Brave resource evidence, accounting and forecast.

No Brave API, OpenAI inference, billing API, credential or write authority.
I3 remains the sole execution gate. Historical attempts, conservative
reservations and provider billing are intentionally separate.
"""
from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import brave_budget as budget
import brave_resilience as resilience
from brave_efficiency import execution_record

AUDIT_PATH = Path("docs/I1_resource_audit.json")
HEX = re.compile(r"[0-9a-f]{64}\Z")
RELEASE_DAY = budget.RELEASE_AT.date().isoformat()
RELEASE_LIMIT = 11
WARN_AT_PERCENT = 80
INVALID = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError)


def require(ok):
    if not ok:
        raise ValueError("invalid resource evidence")


def integer(value, low=0, high=budget.MAX_MONTH):
    return budget.number(value, low, high)


def grant_hash(value):
    require(isinstance(value, str) and HEX.fullmatch(value))
    return value


def attempt_record(raw, before):
    """Allowlisted numeric/date identity only; never retain search results."""
    require(isinstance(raw, dict))
    checked = budget.stamp(raw["checked_at_utc"])
    day = budget.day(raw["day"])
    require(day == checked.date() and checked <= before)
    period = raw["period"]
    require(period == day.strftime("%Y-%m"))
    reserved = integer(raw["reserved"], 1, budget.MAX_RUN)
    attempts = integer(raw["attempts"], 0, reserved)
    ok = integer(raw["ok"], 0, attempts)
    return {"period": period, "day": day.isoformat(),
            "run_id": budget.positive(raw["run_id"]),
            "grant_sha256": grant_hash(raw["grant_sha256"]),
            "reserved": reserved, "attempts": attempts, "ok": ok,
            "checked_at_utc": checked.isoformat()}


def attempt_rows(raw, before):
    require(isinstance(raw, list) and len(raw) <= 31)
    rows = [attempt_record(r, before) for r in raw]
    require(len({r["day"] for r in rows}) == len(rows)
            and len({r["run_id"] for r in rows}) == len(rows)
            and len({r["grant_sha256"] for r in rows}) <= 1
            and len({r["period"] for r in rows}) <= 1)
    return sorted(rows, key=lambda r: r["day"])


def budget_record(raw, execution, checked):
    """Accept I3 reports and I4's additive grant digest."""
    require(isinstance(raw, dict) and isinstance(execution, dict))
    state = raw["state"]
    if state in {"disabled", "blocked"}:
        require(execution["state"] == "skipped_policy"
                and integer(raw["attempts"], 0, 0) == 0
                and execution["attempts"] == 0)
        return {"state": state, "attempts": 0}
    require(state == "reserved" and execution["state"] == "budgeted")
    day = budget.day(raw["day"])
    require(day == checked.date() and raw["period"] == day.strftime("%Y-%m"))
    ceiling = integer(raw["monthly_ceiling"], 1)
    baseline = integer(raw["baseline_attempts"], 0, ceiling)
    additional = integer(raw["additional_ceiling"], 0, ceiling-baseline)
    allocated = integer(raw["allocated"], 1, additional)
    prior = integer(raw["prior_reserved"], 0, allocated)
    reserved = integer(raw["reserved"], 1, budget.MAX_RUN)
    require(reserved == execution["reserved"] and prior+reserved <= allocated)
    result = {"state": state, "day": day.isoformat(), "period": raw["period"],
              "run_id": budget.positive(raw["run_id"]), "monthly_ceiling": ceiling,
              "baseline_attempts": baseline, "additional_ceiling": additional,
              "allocated": allocated, "prior_reserved": prior, "reserved": reserved}
    if "grant_sha256" in raw:
        result["grant_sha256"] = grant_hash(raw["grant_sha256"])
    return result


def normalized_evidence(report, execution, ok, checked):
    """C4.1 sanitization; corrupt resource data cannot imply budget health."""
    if "brave_budget" not in report and "brave_attempt_evidence" not in report:
        return {"state": "legacy_unavailable"}
    try:
        record = budget_record(report["brave_budget"], execution, checked)
        rows = attempt_rows(report.get("brave_attempt_evidence", []), checked)
        if record["state"] == "reserved" and "grant_sha256" in record:
            current = [r for r in rows if r["day"] == record["day"]]
            require(len(current) == 1)
            require(all(current[0][k] == record[k] for k in
                        ("period", "day", "run_id", "grant_sha256", "reserved")))
            require(current[0]["attempts"] == execution["attempts"]
                    and current[0]["ok"] == ok and
                    budget.stamp(current[0]["checked_at_utc"]) == checked)
        elif record["state"] == "disabled":
            require(not rows)
        result = {"state": "available", "budget": record, "attempt_evidence": rows}
        if "brave_resilience" in report:
            try:
                circuit = resilience.summary(report["brave_resilience"], checked)
                current = circuit["current"]
                require(budget.stamp(current["checked_at_utc"]) == checked)
                if record["state"] == "reserved":
                    require(current["state"] in {"healthy", "latched"} and
                            current["run_id"] == record["run_id"] and
                            current["grant_sha256"] == record.get("grant_sha256"))
                    if current["state"] == "healthy":
                        require(execution["attempts"] == ok ==
                                min(execution["reserved"], execution["unique_planned"]))
                else:
                    require(current["state"] != "healthy")
                    if record["state"] == "disabled":
                        require(current["state"] == "policy_paused" and
                                current["reason"] == "grant_disabled")
                result.update(resilience_state="available", resilience=circuit)
            except INVALID:
                result["resilience_state"] = "invalid"
        else:
            result["resilience_state"] = "legacy_unavailable"
        return result
    except INVALID:
        return {"state": "invalid"}


def carry_attempts(root, previous, report, now):
    """Reuse the already recovered C3 artifact; no extra network reads.

    A ledger entry is evidence of a finished report, not evidence that
    missing/cancelled runs consumed zero. C4.5 reconciles IDs to history.
    """
    try:
        grant = budget.read_json(root/budget.GRANT_PATH)
        rules = budget.grant_rules(grant)
        if not rules["active"] or rules["period"] != now.strftime("%Y-%m"):
            return []
        sha = budget.digest(grant)
    except INVALID:
        return []
    rows = []
    try:
        if isinstance(previous, dict) and previous.get("schema_version") == 2:
            checked = budget.stamp(previous["checked_at_utc"])
            require(checked < now)
            ex = previous.get("brave_execution")
            if ex:
                normalized = normalized_evidence(previous, ex,
                    sum(r["provider"] == "brave" and r["status"] == "ok"
                        for r in previous["coverage"]), checked)
                if normalized["state"] == "available":
                    rows = [r for r in normalized["attempt_evidence"]
                            if r["grant_sha256"] == sha and r["period"] == rules["period"]
                            and r["day"] in grant["slots"]
                            and r["reserved"] == grant["slots"][r["day"]]["limit"]]
    except INVALID:
        rows = []
    current = report.get("brave_budget", {})
    if current.get("state") == "reserved":
        execution = report["brave_execution"]
        row = attempt_record({
            **{k: current[k] for k in ("period", "day", "run_id", "reserved")},
            "grant_sha256": sha, "attempts": execution["attempts"],
            "ok": sum(r["provider"] == "brave" and r["status"] == "ok" for r in report["coverage"]),
            "checked_at_utc": report["checked_at_utc"]}, now)
        # A conflicting history entry is not allowed to overwrite a run.
        # Keep the new report valid; uncertainty remains explicit via missing rows.
        rows = [r for r in rows if r["day"] != row["day"] and r["run_id"] != row["run_id"]]
        rows.append(row)
    return attempt_rows(rows, now)


def audit_snapshot(root, now, ceiling):
    """I1 estimate with its original cutoff, not a balance read or renewal."""
    try:
        a = budget.read_json(root/AUDIT_PATH)
        require(a.get("phase") == "I1" and a.get("schema_version") == 1)
        scope, totals, pricing = a["scope"], a["totals"], a["pricing"]
        cutoff = budget.stamp(scope["latest_repository_run_created_at"])
        period = scope["month"]
        require(scope["timezone"] == "UTC" and period == cutoff.strftime("%Y-%m")
                and cutoff <= now and budget.day(a["observed_on"]) >= cutoff.date()
                and budget.day(a["observed_on"]) <= now.date()
                and scope["provider_account_billing"] == "not_accessed"
                and pricing["account_limit_verified"] is False)
        attempts = integer(totals["application_attempts"], 0, 1_000_000)
        low = integer(totals["confirmed_ok_min"], 0, attempts)
        high = integer(totals["confirmed_ok_max"], low, attempts)
        result = {"state": "historical", "period": period,
                  "cutoff_utc": cutoff.isoformat(), "audited_on": a["observed_on"],
                  "last_c3_run_id": budget.positive(scope["latest_c3_run_id"]),
                  "application_attempts": attempts, "confirmed_ok_min": low,
                  "confirmed_ok_max": high, "same_period": period == now.strftime("%Y-%m")}
        if result["same_period"]:
            result["modeled_remaining_at_cutoff"] = max(0, ceiling-attempts)
        return result
    except INVALID:
        return {"state": "unavailable"}


def latest_c3(source, now):
    """Latest completed diagnostic evidence, not a fresh provider/balance read."""
    try:
        require(isinstance(source, dict) and source["state"] in {"available", "stale"})
        checked = budget.stamp(source["checked_at_utc"])
        require(checked <= now and source["conclusion"] == "success")
        rid = budget.positive(source["run_id"])
        sha = source["head_sha"]
        require(isinstance(sha, str) and budget.SHA.fullmatch(sha))
        p = source["providers"]["brave"]
        ex = execution_record(source["brave_execution"], integer(p["total"], 1, budget.MAX_RUN))
        ok = integer(p["ok"], 0, ex["attempts"])
        require(ok + integer(p["unavailable"], 0, ex["attempts"]) == ex["attempts"])
        ev = source.get("brave_resource_evidence", {"state": "legacy_unavailable"})
        require(isinstance(ev, dict) and ev.get("state") in {"available", "invalid", "legacy_unavailable"})
        result = {"state": "stale" if source["state"] == "stale" or
                  now-checked > timedelta(hours=48) else "available",
                  "checked_at_utc": checked.isoformat(), "run_id": rid, "head_sha": sha,
                  "execution_state": ex["state"], "attempts": ex["attempts"],
                  "successful": ok, "reserved": ex.get("reserved", 0),
                  "resource_evidence_state": ev["state"]}
        if ev["state"] == "available":
            record = budget_record(ev["budget"], ex, checked)
            if record["state"] == "reserved":
                require(record["run_id"] == rid)
            rows = attempt_rows(ev["attempt_evidence"], checked)
            if record["state"] == "reserved" and "grant_sha256" in record:
                matches = [r for r in rows if r["run_id"] == rid]
                require(len(matches) == 1 and matches[0]["attempts"] == ex["attempts"]
                        and matches[0]["ok"] == ok)
            result["budget_state"] = record["state"]
            result["resilience_evidence_state"] = ev.get("resilience_state", "legacy_unavailable")
            if result["resilience_evidence_state"] == "available":
                try:
                    circuit = resilience.summary(ev["resilience"], checked)
                    require(circuit["current"]["run_id"] == rid and
                            budget.stamp(circuit["current"]["checked_at_utc"]) == checked)
                    if record["state"] == "reserved":
                        require(circuit["current"]["grant_sha256"] == record.get("grant_sha256"))
                        if circuit["current"]["state"] == "healthy":
                            require(ex["attempts"] == ok == min(ex["reserved"], ex["unique_planned"]))
                    result["resilience"] = circuit
                except INVALID:
                    result["resilience_evidence_state"] = "invalid"
            elif result["resilience_evidence_state"] not in {"invalid", "legacy_unavailable"}:
                result["resilience_evidence_state"] = "invalid"
            return result, rows
        return result, []
    except INVALID:
        return {"state": "unavailable"}, []


def reservations(grant, rules, pages, now):
    """Reconstruct I3's first eligible run per slot from complete GET history.

    Includes failed/cancelled runs; no receipt or outcome may imply a refund.
    This is read-only and cannot create/claim a permit.
    """
    rows = budget.history_rows(pages)
    by_number = {r["number"]: r for r in rows}
    checkpoint = grant["checkpoint"]
    anchor = by_number.get(checkpoint["run_number"])
    require(anchor is not None and anchor["id"] == checkpoint["run_id"]
            and anchor["sha"] == checkpoint["head_sha"]
            and anchor["created"] == rules["checkpoint_time"]
            and anchor["branch"] == "main")
    start, end = anchor["number"], max(by_number)
    require(end-start < budget.MAX_HISTORY and all(n in by_number for n in range(start, end+1)))
    require(all(r["created"] <= now+timedelta(minutes=1) for r in rows))
    committed = {}
    for d, slot in grant["slots"].items():
        candidates = [r for r in rows if r["number"] > start and r["created"] <= now
                      and r["created"].date().isoformat() == d and budget.eligible(r, slot)]
        if candidates:
            first = min(candidates, key=lambda r: r["number"])
            committed[d] = {"run_id": first["id"], "reserved": slot["limit"],
                            "created_at_utc": first["created"].isoformat()}
    return committed


def forecast(grant, rules, committed, evidence, now):
    today = now.date().isoformat()
    slots = grant["slots"]
    sha = budget.digest(grant)
    allocated = rules["allocated"]
    used = sum(r["reserved"] for r in committed.values())
    expired = sum(s["limit"] for d,s in slots.items() if d < today and d not in committed)
    pending = {d:s["limit"] for d,s in slots.items() if d >= today and d not in committed}
    planned = sum(pending.values())
    require(used+expired+planned == allocated)
    # Match only to the same approved grant, day, first eligible run and exact slot.
    matches = {r["day"]: r for r in evidence if r["grant_sha256"] == sha
               and r["period"] == rules["period"] and r["day"] in committed
               and r["run_id"] == committed[r["day"]]["run_id"]
               and r["reserved"] == committed[r["day"]]["reserved"]
               and budget.stamp(r["checked_at_utc"]) >=
                   budget.stamp(committed[r["day"]]["created_at_utc"])}
    measured = sum(r["attempts"] for r in matches.values())
    successful = sum(r["ok"] for r in matches.values())
    unknown = sum(v["reserved"] for d,v in committed.items() if d not in matches)
    ceiling, baseline = rules["monthly_ceiling"], rules["baseline_attempts"]
    debit = baseline+used
    projected = debit+planned
    require(0 <= measured <= measured+unknown <= used and projected <= ceiling)
    # The forecast is authorized-slot exhaustion, never provider credit exhaustion.
    full_day = None
    cumulative = debit
    if cumulative >= ceiling:
        full_day = today
    else:
        for d in sorted(pending):
            cumulative += pending[d]
            if cumulative >= ceiling:
                full_day = d
                break
    return {"state": "available", "history_as_of_utc": now.isoformat(),
            "reserved_slots": len(committed), "reserved": used,
            "expired_unclaimed": expired, "future_or_today_planned": planned,
            "unallocated_authorized": rules["additional_ceiling"]-allocated,
            "conservative_debit": debit, "local_headroom_after_reservations": ceiling-debit,
            "projected_debit": projected, "local_headroom_after_plan": ceiling-projected,
            "usage_percent_floor": 100*debit//ceiling,
            "forecast_percent_floor": 100*projected//ceiling,
            "measured_attempts_since_grant": measured,
            "measured_successful_since_grant": successful,
            "measured_slots": len(matches), "unmeasured_slots": len(committed)-len(matches),
            "attempts_since_grant_min": measured,
            "attempts_since_grant_max": measured+unknown,
            "attempts_since_grant_exact": measured if len(matches) == len(committed) else None,
            "next_unclaimed_slot": min(pending) if pending else None,
            "last_planned_slot": max(slots),
            "local_ceiling_reached_by_plan_on": full_day,
            "release_slot_reserved": RELEASE_DAY in committed,
            "release_slot_measured_attempts": matches[RELEASE_DAY]["attempts"] if RELEASE_DAY in matches else None}


def inspect_circuit(grant, pages, committed, now):
    """One exact predecessor read at existing report time, active grants only.

    A running current-day slot is pending, not automatically a failure.
    A completed first eligible slot must prove healthy I5 chain evidence.
    """
    if not committed:
        return {"state": "awaiting_first_slot", "reason": "no_committed_slot"}
    last_day = max(committed)
    run_id = committed[last_day]["run_id"]
    raw = next((r for page in pages for r in page["workflow_runs"] if r["id"] == run_id), None)
    if (isinstance(raw, dict) and raw.get("status") in
            {"queued", "in_progress", "waiting", "pending", "requested"}
            and last_day == now.date().isoformat()):
        return {"state": "awaiting_slot_evidence", "reason": "slot_not_completed",
                "run_id": run_id}
    # Synthetic read-only horizon includes the latest committed slot. The
    # gate returns no permit and performs no upload or provider request.
    result = resilience.gate(grant, {
        "day": (now.date()+timedelta(days=1)).isoformat(),
        "prior_reserved": sum(v["reserved"] for v in committed.values())}, pages, now)
    if result["state"] == "ready":
        return {"state": "prior_slot_healthy", "reason": result["reason"], "run_id": run_id}
    return {"state": "latched", "reason": result["reason"], "run_id": run_id}


def make_snapshot(root, now, source=None):
    """One existing C4.5 report, no new scheduled polling or provider calls."""
    period = now.strftime("%Y-%m")
    result = {"schema_version": 1, "period": period,
              "checked_at_utc": now.isoformat(), "provider_balance": None,
              "provider_billed_attempts": None, "provider_exhaustion_on": None,
              "provider_billing_state": "unverified", "automatic_renewal": False,
              "grant_state": "unavailable", "forecast": {"state": "unavailable"},
              "circuit": {"state": "unavailable", "reason": "budget_or_history_unavailable"},
              "warnings": []}
    latest, evidence = latest_c3(source, now)
    result["latest_c3"] = latest
    def warn(code):
        item = {"id": "resource.brave."+code, "priority": "P2"}
        if item not in result["warnings"]:
            result["warnings"].append(item)
    try:
        grant = budget.read_json(root/budget.GRANT_PATH)
        rules = budget.grant_rules(grant)
        ceiling = rules["monthly_ceiling"]
        result["local_monthly_ceiling"] = ceiling
    except INVALID:
        grant, rules = None, None
        ceiling = budget.MAX_MONTH
        warn("grant_unavailable")
    result["i1_audit"] = audit_snapshot(root, now, ceiling)
    if rules is not None and not rules["active"]:
        result.update(grant_state="disabled", authorized_additional=None, allocated=None)
        result["forecast"] = {"state": "disabled", "reason": "unreconciled_balance"}
        result["circuit"] = {"state": "policy_paused", "reason": "grant_disabled"}
        warn("grant_disabled")
        audit = result["i1_audit"]
        if audit.get("same_period") and 100*audit["application_attempts"] >= WARN_AT_PERCENT*ceiling:
            warn("historical_threshold")
    elif rules is not None:
        result.update(grant_state="approved" if rules["period"] == period and now >= rules["approved_at"]
                      else "outside_period",
                      grant_period=rules["period"], grant_approved_at_utc=rules["approved_at"].isoformat(),
                      authorized_additional=rules["additional_ceiling"], allocated=rules["allocated"],
                      owner_reconciled_baseline=rules["baseline_attempts"],
                      owner_attested_provider_constraints=True)
        if result["grant_state"] == "outside_period":
            result["circuit"] = {"state": "policy_paused", "reason": "outside_approved_period"}
            warn("grant_outside_period")
        else:
            try:
                pages = budget.fetch_history(grant)
                committed = reservations(grant, rules, pages, now)
                # A stale report may supply older measured evidence but never current balance.
                result["forecast"] = forecast(grant, rules, committed, evidence, now)
                f = result["forecast"]
                result["circuit"] = inspect_circuit(grant, pages, committed, now)
                if result["circuit"]["state"] == "latched":
                    warn("circuit_latched")
                if 100*f["conservative_debit"] >= WARN_AT_PERCENT*ceiling:
                    warn("usage_threshold")
                elif 100*f["projected_debit"] >= WARN_AT_PERCENT*ceiling:
                    warn("forecast_threshold")
                if f["unmeasured_slots"]:
                    warn("attempt_evidence_incomplete")
                if not f["next_unclaimed_slot"]:
                    warn("no_future_authorized_slot")
            except INVALID:
                warn("history_unavailable")
    if latest.get("resilience_evidence_state") == "invalid":
        warn("circuit_evidence_invalid")
    if latest["state"] != "available" or latest.get("resource_evidence_state") != "available":
        warn("c3_evidence_unavailable")
    if result["i1_audit"]["state"] == "unavailable" and period == "2026-12":
        warn("audit_unavailable")
    if period == "2026-12":
        release = {"day": RELEASE_DAY, "required": RELEASE_LIMIT,
                   "not_before_utc": budget.RELEASE_AT.isoformat(),
                   "owner_release_confirmation_required": True, "state": "unreserved"}
        if result["grant_state"] == "approved" and RELEASE_DAY in grant["slots"]:
            f = result["forecast"]
            release["state"] = ("history_unavailable" if f["state"] != "available"
                                else "reserved" if f["release_slot_reserved"]
                                else "allocated_awaiting_confirmation" if now.date().isoformat() <= RELEASE_DAY
                                else "expired_unclaimed")
            if f["state"] == "available":
                release["measured_attempts"] = f["release_slot_measured_attempts"]
        release["circuit_readiness"] = ("blocked_by_circuit" if result["circuit"]["state"] == "latched"
                                        else "not_verified" if result["circuit"]["state"] in {
                                            "unavailable", "awaiting_slot_evidence"}
                                        else "requires_eligible_run_and_owner_confirmation")
        result["release"] = release
        if release["state"] not in {"allocated_awaiting_confirmation", "reserved"} and now.date().day <= 25:
            warn("release_slot_unsecured")
    return result


WARNING_TEXT = {
    "grant_unavailable": "Budget grant missing or invalid; inspect the reviewed configuration.",
    "grant_disabled": "Budget not activated; reconcile provider period, capacity and no-extra-spend settings.",
    "grant_outside_period": "Grant is outside its approved period; no automatic renewal.",
    "historical_threshold": "Historical I1 modeled usage reached at least 80% of the local ceiling; not a current balance.",
    "usage_threshold": "Conservative debit has reached at least 80% of the local ceiling.",
    "forecast_threshold": "The approved plan is forecast to reach at least 80% of the local ceiling.",
    "history_unavailable": "Complete C3 history unavailable; reservation totals and forecast unknown.",
    "attempt_evidence_incomplete": "Some reserved slots lack completed attempt evidence; do not treat them as zero.",
    "no_future_authorized_slot": "No remaining unclaimed authorized daily slot; no automatic reallocation.",
    "c3_evidence_unavailable": "Latest C3 resource evidence incomplete, unavailable or stale.",
    "audit_unavailable": "December I1 audit evidence unavailable; do not infer historical usage.",
    "release_slot_unsecured": "VIAL.6 release slot not secured or verified in the budget history.",
    "circuit_latched": "Prior eligible Brave slot did not prove healthy completion; no automatic recovery under this grant.",
    "circuit_evidence_invalid": "Malformed I5 circuit evidence; review without treating it as a provider outage."}


def render(snapshot):
    lines = ["", "## I4 — Brave resource governance", "",
             "UTC period: "+snapshot["period"]+" · Grant: **"+snapshot["grant_state"]+"**",
             "Provider balance, actual billed calls and provider depletion date: **unknown**.",
             "Local ceiling: "+str(snapshot.get("local_monthly_ceiling", "unknown"))+" requests; "
             "not a verified provider quota. No automatic renewal or spending authority."]
    a = snapshot["i1_audit"]
    if a["state"] == "historical":
        lines.append(f"- I1 historical audit ({a['period']}, cutoff {a['cutoff_utc']}): "
                     f"{a['application_attempts']} application attempts, "
                     f"{a['confirmed_ok_min']}–{a['confirmed_ok_max']} successful.")
        if "modeled_remaining_at_cutoff" in a:
            lines.append(f"  - Modeled headroom at that cutoff only: {a['modeled_remaining_at_cutoff']} requests.")
    else:
        lines.append("- I1 audit evidence unavailable.")
    latest = snapshot["latest_c3"]
    if latest["state"] in {"available", "stale"}:
        lines.append(f"- Latest C3 evidence ({latest['state']}, run {latest['run_id']}, "
                     f"{latest['checked_at_utc']}): {latest['reserved']} reserved, "
                     f"{latest['attempts']} attempted, {latest['successful']} successful "
                     f"({latest['execution_state']}); revision {latest.get('revision_state', 'unknown')}.")
    else:
        lines.append("- Latest C3 attempt evidence unavailable.")
    circuit = snapshot.get("circuit", {"state": "unavailable", "reason": "budget_or_history_unavailable"})
    lines.append(f"- I5 circuit: **{circuit['state']}** ({circuit['reason']}); "
                 f"prior slot: {circuit.get('run_id', 'none')}. No automatic recovery.")
    observed = latest.get("resilience")
    if observed:
        current = observed["current"]
        lines.append(f"  - Latest C3 circuit evidence: {current['state']} ({current['reason']}) "
                     f"at {current['checked_at_utc']}; run {current['run_id']}.")
        last = observed.get("last_latch")
        if last:
            lines.append(f"  - Historical same-grant latch: {last['reason']}; "
                         f"run {last['run_id']}; {last['checked_at_utc']}.")
    if "authorized_additional" in snapshot:
        additional = snapshot["authorized_additional"]
        allocated = snapshot["allocated"]
        lines.append(f"- Owner-approved additional ceiling: {additional if additional is not None else 'none'}; "
                     f"allocated: {allocated if allocated is not None else 'none'}.")
    f = snapshot["forecast"]
    if f["state"] == "available":
        lines += [f"- Conservative reserved: {f['reserved']} across {f['reserved_slots']} slots "
                  f"(history as of {f['history_as_of_utc']}); expired unused: {f['expired_unclaimed']}.",
                  f"- Since-grant application attempts: {f['attempts_since_grant_min']}–"
                  f"{f['attempts_since_grant_max']}; {f['measured_slots']} measured / "
                  f"{f['unmeasured_slots']} unmeasured reserved slots; "
                  f"{f['measured_successful_since_grant']} known successful. Not billed usage.",
                  f"- Baseline plus reservations: {f['conservative_debit']}; local headroom: "
                  f"{f['local_headroom_after_reservations']}; unclaimed planned slots: "
                  f"{f['future_or_today_planned']} calls; unallocated approved capacity: {f['unallocated_authorized']}.",
                  f"- Forecast baseline plus reservations and remaining plan: {f['projected_debit']}; "
                  f"local headroom after plan: {f['local_headroom_after_plan']}.",
                  "- Local ceiling reached by plan: "+(f["local_ceiling_reached_by_plan_on"] or "not projected")
                  +"; next unclaimed slot: "+(f["next_unclaimed_slot"] or "none")
                  +"; last planned slot: "+f["last_planned_slot"]+"."]
    elif f["state"] == "disabled":
        lines.append("- No active grant or new Brave authorization. No depletion date forecast from a paused plan.")
    else:
        lines.append("- Reservation totals and depletion forecast: unavailable; no inferred current balance.")
    if "release" in snapshot:
        r = snapshot["release"]
        lines.append(f"- VIAL.6: {r['required']} calls, not before {r['not_before_utc']}; "
                     f"state **{r['state']}**; circuit readiness: {r.get('circuit_readiness', 'not_verified')}; "
                     "explicit Carbon release confirmation required.")
    lines += ["", "Resource warnings (P2, human review only):"]
    lines += [f"- P2 · {x['id']} — "+WARNING_TEXT[x["id"].rsplit(".",1)[-1]] for x in snapshot["warnings"]]
    if not snapshot["warnings"]:
        lines.append("- None under the implemented resource rules; provider billing still unverified.")
    return lines
