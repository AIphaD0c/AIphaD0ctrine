"""I2: typed Brave skip and historical aggregate evidence (no network)."""
from datetime import datetime, timezone

ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
MAX_PLAN = 25
RESULT_COUNT = 20
REASONS = {"push_catalog_only", "awaiting_budget_guard"}
ACTIVE_SKIP_REASONS = {"reserved_limit", "duplicate_query", "reservation_expired", "provider_stop",
                       "release_catalog_mismatch"}
CLASS_KEYS = ("owned_discovery", "platform_discovery",
              "independent_candidate", "playlist_candidate")


def request_params(query, language):
    # This is the actual request shape; equality includes every parameter.
    return {"q": query, "count": RESULT_COUNT, "country": "ALL",
            "search_lang": language, "spellcheck": "false",
            "text_decorations": "false", "result_filter": "web",
            "extra_snippets": "false"}


def deduplicated_plan(plan):
    """Stable first occurrence; mark repeats without retaining query hashes."""
    seen = set()
    for target, query, language in plan:
        identity = (ENDPOINT, tuple(sorted(request_params(query, language).items())))
        duplicate = identity in seen
        seen.add(identity)
        yield target, query, language, duplicate


def pause_reason(event):
    return "push_catalog_only" if event == "push" else "awaiting_budget_guard"


def _counter(value, limit=MAX_PLAN * RESULT_COUNT):
    if type(value) is not int or not 0 <= value <= limit:
        raise ValueError("invalid Brave count")
    return value


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("invalid Brave timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("missing Brave timezone")
    return parsed.astimezone(timezone.utc)


def execution_record(raw, total):
    """Validate typed skip/budget evidence; never authorize execution."""
    if not isinstance(raw, dict):
        raise ValueError("invalid Brave execution record")
    state, reason = raw.get("state"), raw.get("reason")
    if not ((state == "skipped_policy" and reason in REASONS)
            or (state == "budgeted" and reason == "authorized_slot")):
        raise ValueError("invalid Brave execution state")
    planned = _counter(raw["planned"], MAX_PLAN)
    unique = _counter(raw["unique_planned"], MAX_PLAN)
    duplicates = _counter(raw["duplicates"], MAX_PLAN)
    attempts = _counter(raw["attempts"], MAX_PLAN)
    if not 1 <= planned == total or unique < 1 or unique + duplicates != planned:
        raise ValueError("inconsistent Brave plan counters")
    result = {"state": state, "reason": reason, "planned": planned,
              "unique_planned": unique, "duplicates": duplicates, "attempts": attempts}
    if state == "skipped_policy":
        if attempts:
            raise ValueError("inconsistent Brave pause counters")
    else:
        reserved = _counter(raw["reserved"], MAX_PLAN)
        if not 1 <= reserved or attempts > min(unique, reserved):
            raise ValueError("attempts exceed reservation")
        result["reserved"] = reserved
    return result


def historical_record(raw, before):
    """Return only validated aggregate fields, never arbitrary provider data."""
    if not isinstance(raw, dict):
        raise ValueError("invalid historical Brave record")
    checked = _timestamp(raw["checked_at_utc"])
    if checked >= before:
        raise ValueError("historical Brave timestamp is not earlier")
    queries = _counter(raw["queries_ok"], MAX_PLAN)
    if not 1 <= queries:
        raise ValueError("no successful historical Brave query")
    matches = _counter(raw["unique_matched_urls"], queries * RESULT_COUNT)
    candidates = _counter(raw["candidate_urls"], matches)
    result = {"checked_at_utc": checked.isoformat(), "queries_ok": queries,
              "unique_matched_urls": matches, "candidate_urls": candidates}
    if "class_counts" in raw:
        counts = {k: _counter(raw["class_counts"][k], matches) for k in CLASS_KEYS}
        if not max(counts["independent_candidate"], counts["playlist_candidate"]) <= candidates <= (
                counts["independent_candidate"] + counts["playlist_candidate"]):
            raise ValueError("invalid historical Brave candidate count")
        result["class_counts"] = counts
    return result


def last_complete_observation(previous, now):
    """Carry prior complete aggregate observation with its original timestamp.

    The recovered artifact is historical, not a provider/billing attestation.
    Failed, partial, future or malformed prior reports cannot seed evidence.
    An I2 pause carries a prior validated aggregate, never a current zero.
    """
    try:
        if not isinstance(previous, dict) or type(previous.get("schema_version")) is not int:
            return None
        if previous["schema_version"] != 2:
            return None
        checked = _timestamp(previous["checked_at_utc"])
        if checked >= now:
            return None
        coverage = previous["coverage"]
        if not isinstance(coverage, list) or len(coverage) > MAX_PLAN + 3:
            return None
        brave = [r for r in coverage if r["provider"] == "brave"]
        expected = 8 + min(17, len(previous["signals"]))
        if len(brave) != expected:
            return None
        summary = previous["brave_summary"]
        if summary["individual_results_retained"] is not False:
            return None
        if all(r["status"] == "ok" for r in brave):
            if "brave_execution" in previous:
                execution = execution_record(previous["brave_execution"], len(brave))
                if execution["state"] != "budgeted" or execution["attempts"] != len(brave):
                    return None
            raw = {"checked_at_utc": checked.isoformat(), "queries_ok": len(brave),
                   "unique_matched_urls": summary["unique_matched_urls"],
                   "candidate_urls": summary["candidate_urls"]}
            if "class_counts" in summary:
                raw["class_counts"] = summary["class_counts"]
            return historical_record(raw, now)
        if "brave_execution" in previous:
            execution = execution_record(previous["brave_execution"], len(brave))
            if execution["state"] == "skipped_policy":
                if not all(r["status"] == "skipped_policy" for r in brave):
                    return None
                if summary["unique_matched_urls"] != 0 or summary["candidate_urls"] != 0:
                    return None
            elif execution["attempts"] != sum(r["status"] in {"ok", "unavailable"} for r in brave):
                return None
            return historical_record(previous["last_brave_observation"], checked)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        return None
    return None
