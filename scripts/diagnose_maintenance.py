#!/usr/bin/env python3
"""C4.1: deterministic, read-only diagnosis of C1-C3 reports.

No network, no LLM, no catalog modifications, no automatic fixes.
Only typed counters and known identifiers enter the derived report.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from brave_efficiency import execution_record, historical_record, REASONS, ACTIVE_SKIP_REASONS
from brave_monitoring import normalized_evidence

SOURCES = ("c1", "c2", "c3")
PRIORITY = {"P1": 1, "P2": 2, "P3": 3, "INFO": 4}
PROVIDERS = {"apple-fi", "apple-us", "musicbrainz", "brave"}
LINK_ID = re.compile(r"(?:artist:[a-z_]+|vial:[0-9]+:soundcloud|signal:[a-z0-9-]+:[a-z_]+)\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")
ERROR_CODES = {"VALIDATION", "SUBSCRIPTION_TOKEN_INVALID", "SUBSCRIPTION_TOKEN_INACTIVE",
               "SUBSCRIPTION_TOKEN_DEACTIVATED", "SUBSCRIPTION_TOKEN_MISSING",
               "QUOTA_LIMITED", "RATE_LIMITED", "INTERNAL"}
MAX_JSON = 8_000_000


def count(value):
    if type(value) is not int or not 0 <= value <= 1_000_000:
        raise ValueError("invalid counter")
    return value


def mapping(value):
    if not isinstance(value, dict):
        raise ValueError("expected object")
    return value


def sequence(value):
    if not isinstance(value, list) or len(value) > 20_000:
        raise ValueError("expected bounded list")
    return value


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("missing timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timezone missing")
    return parsed.astimezone(timezone.utc)


def load_json(path):
    if path.stat().st_size > MAX_JSON:
        raise ValueError("oversized JSON")
    return mapping(json.loads(path.read_text(encoding="utf-8")))



G6_PROFILE_KEYS = ("registered_artist_profiles", "monitored_artist_profiles",
                   "unmonitored_artist_profiles")
G6_GRAPH_KEYS = ("entity_ids_expected", "entity_ids_defined_once",
                 "indexable_pages_reachable", "approved_watch_pages",
                 "internal_anchors_checked", "technical_verification_sitemap_entries")
G6_CLASS_KEYS = ("owned_discovery", "platform_discovery",
                 "independent_candidate", "playlist_candidate")
SOURCE_STATES = {"missing", "missing_report", "invalid", "stale", "available"}
CONCLUSIONS = {"success", "failure", "cancelled", "timed_out", "action_required",
               "neutral", "skipped", "stale", "startup_failure"}


def profile_metrics(raw, actual_monitored):
    data = mapping(raw)
    values = {k: count(data[k]) for k in G6_PROFILE_KEYS}
    if (values["monitored_artist_profiles"] != actual_monitored
            or values["registered_artist_profiles"] !=
            values["monitored_artist_profiles"] + values["unmonitored_artist_profiles"]):
        raise ValueError("inconsistent profile coverage")
    return values


def graph_metrics(raw, page_count, audit_status, errors):
    data = mapping(raw)
    status = data["status"]
    if status not in {"pass", "fail", "unavailable"}:
        raise ValueError("invalid graph audit state")
    if status == "unavailable":
        if audit_status == "pass" or not errors:
            raise ValueError("unavailable graph cannot be healthy")
        return {"status": status}
    values = {k: count(data[k]) for k in G6_GRAPH_KEYS}
    if (values["entity_ids_defined_once"] > values["entity_ids_expected"]
            or values["indexable_pages_reachable"] > page_count
            or values["approved_watch_pages"] > page_count
            or values["entity_ids_expected"] == 0):
        raise ValueError("inconsistent graph counters")
    if status == "pass" and (
            values["entity_ids_defined_once"] != values["entity_ids_expected"]
            or values["indexable_pages_reachable"] != page_count):
        raise ValueError("incomplete passing graph audit")
    if status == "fail" and not errors:
        raise ValueError("graph failure absent from C2 errors")
    return {"status": status, **values}


def class_metrics(raw, total, candidates):
    values = {k: count(mapping(raw)[k]) for k in G6_CLASS_KEYS}
    if (any(v > total for v in values.values())
            or not max(values["independent_candidate"], values["playlist_candidate"])
            <= candidates <= values["independent_candidate"] + values["playlist_candidate"]):
        raise ValueError("inconsistent classified discovery counts")
    return values


def reporting_revision():
    """The trusted checkout revision, not a fresh remote-main API query."""
    sha = os.environ.get("GITHUB_SHA", "")
    return sha if os.environ.get("GITHUB_REF") == "refs/heads/main" and SHA.fullmatch(sha) else None


def revision_state(head, target):
    if not isinstance(head, str) or not SHA.fullmatch(head) or not target:
        return "unknown"
    return "same_revision" if head == target else "different_revision"


def discoverability_snapshot(sources, now, target=None):
    """Bounded, typed human-only projection of existing normalized C1-C3 evidence.

    Never turns unavailable or legacy metrics into zeros. Different revisions
    are historical, not proof of corruption. C2 is event driven; age alone
    does not expire its evidence. No source text, URL or model instruction.
    """
    target = target if isinstance(target, str) and SHA.fullmatch(target) else None
    result = {"reference_revision": target, "reference_kind": "reporting_checkout",
              "sources": {}, "external_indexation": "not_measured",
              "verified_organic_mentions": "not_automatically_determined"}
    if not isinstance(sources, dict):
        sources = {}
    for key in SOURCES:
        row = sources.get(key)
        out = {"state": "missing", "revision_state": "unknown", "metrics_state": "unavailable"}
        if not isinstance(row, dict):
            result["sources"][key] = out
            continue
        try:
            state = row["state"]
            if state not in SOURCE_STATES:
                raise ValueError("unknown source state")
            out["state"] = state
            if "run_id" in row:
                if type(row["run_id"]) is not int or row["run_id"] <= 0:
                    raise ValueError("invalid run")
                out["run_id"] = row["run_id"]
            if "head_sha" in row:
                if not isinstance(row["head_sha"], str) or not SHA.fullmatch(row["head_sha"]):
                    raise ValueError("invalid SHA")
                out["head_sha"] = row["head_sha"]
            out["revision_state"] = revision_state(out.get("head_sha"), target)
            if "conclusion" in row:
                if row["conclusion"] not in CONCLUSIONS:
                    raise ValueError("invalid workflow conclusion")
                out["conclusion"] = row["conclusion"]
            if "checked_at_utc" in row:
                checked = timestamp(row["checked_at_utc"])
                if checked > now + timedelta(minutes=10):
                    raise ValueError("future source report")
                out["checked_at_utc"] = checked.isoformat()
                out["age_seconds"] = max(0, int((now-checked).total_seconds()))
                if key != "c2" and now-checked > timedelta(hours=48):
                    out["state"] = "stale"
            if out["state"] != "available":
                result["sources"][key] = out
                continue
            if not all(k in out for k in ("run_id", "head_sha", "conclusion", "checked_at_utc")):
                raise ValueError("missing source provenance")
            if key == "c1":
                statuses = mapping(row["statuses"])
                reachable = count(statuses.get("reachable", 0))
                registered = count(row["registered_links"])
                if reachable > registered:
                    raise ValueError("inconsistent link totals")
                metrics = {"registered_links": registered, "reachable_links": reachable,
                           "confirmed_missing": len(sequence(row["confirmed_missing"])),
                           "unregistered_track_destinations": {
                               p: count(mapping(row["unregistered"])[p])
                               for p in ("soundcloud", "apple_music", "spotify")}}
                extra = row.get("g6_profiles")
                if extra is not None:
                    # Normalization already bound actual monitored count to raw C1 rows.
                    metrics.update(profile_metrics(extra, count(mapping(extra)["monitored_artist_profiles"])))
                    if metrics["monitored_artist_profiles"] > registered:
                        raise ValueError("monitored profile count exceeds link coverage")
            elif key == "c2":
                metrics = {k: count(row[k]) for k in
                           ("audited_pages", "indexable_expected", "metadata_passes", "errors", "warnings")}
                if row.get("audit_status") not in {"pass", "fail"}:
                    raise ValueError("invalid C2 audit state")
                metrics["audit_status"] = row["audit_status"]
                extra = row.get("g5_graph")
                if extra is not None:
                    metrics["graph"] = graph_metrics(extra, metrics["indexable_expected"],
                                                     metrics["audit_status"], metrics["errors"])
            else:
                metrics = {k: count(row[k]) for k in ("catalog_urls", "new_catalog_urls",
                                                      "brave_matches", "brave_candidates")}
                if (metrics["new_catalog_urls"] > metrics["catalog_urls"]
                        or metrics["brave_candidates"] > metrics["brave_matches"]):
                    raise ValueError("inconsistent external totals")
                providers = mapping(row["providers"])
                metrics["queries_ok"] = sum(count(mapping(providers[p])["ok"]) for p in PROVIDERS)
                metrics["queries_total"] = sum(count(mapping(providers[p])["total"]) for p in PROVIDERS)
                metrics["brave_queries_ok"] = count(mapping(providers["brave"])["ok"])
                metrics["brave_queries_total"] = count(mapping(providers["brave"])["total"])
                if (metrics["queries_ok"] > metrics["queries_total"]
                        or metrics["brave_queries_ok"] > metrics["brave_queries_total"]
                        or (metrics["brave_queries_ok"] == 0 and metrics["brave_matches"])):
                    raise ValueError("inconsistent query coverage")
                extra = row.get("g6_classes")
                if extra is not None:
                    metrics["brave_class_counts"] = class_metrics(
                        extra, metrics["brave_matches"], metrics["brave_candidates"])
                if "brave_execution" in row:
                    execution = execution_record(row["brave_execution"], metrics["brave_queries_total"])
                    p = mapping(providers["brave"])
                    ok = count(p["ok"])
                    failed = count(p["unavailable"])
                    unconfigured = count(p["not_configured"])
                    skipped = count(p.get("skipped_policy", 0))
                    if (ok + failed + unconfigured + skipped != execution["planned"]
                            or ok + failed != execution["attempts"]):
                        raise ValueError("inconsistent Brave coverage")
                    if execution["state"] == "skipped_policy":
                        if skipped != execution["planned"]:
                            raise ValueError("invalid policy pause")
                    elif execution["attempts"] + unconfigured > min(
                            execution["reserved"], execution["unique_planned"]):
                        raise ValueError("budgeted coverage exceeds reservation")
                    if not ok and (metrics["brave_matches"] or metrics["brave_candidates"]
                                   or any(metrics.get("brave_class_counts", {}).values())):
                        raise ValueError("matches without a successful query")
                    metrics["brave_execution"] = execution
                    if not ok:
                        metrics["brave_matches"] = None
                        metrics["brave_candidates"] = None
                        metrics.pop("brave_class_counts", None)
                    last = row.get("last_brave_observation")
                    metrics["last_brave_observation"] = (
                        historical_record(last, checked) if last is not None else None)
                    extra = execution
            out["metrics"] = metrics
            out["metrics_state"] = ("legacy_partial" if extra is None else
                                    "unavailable" if key == "c2" and metrics["graph"]["status"] == "unavailable"
                                    else "available")
            # Failed workflow evidence may be useful for diagnosis but cannot be healthy.
            if out["conclusion"] != "success":
                out["evidence_use"] = "failed_workflow_evidence"
            elif out["revision_state"] != "same_revision":
                out["evidence_use"] = "historical_or_revision_unverified"
            else:
                out["evidence_use"] = "same_revision_evidence"
        except (ValueError, KeyError, TypeError, OverflowError):
            out = {"state": "invalid", "revision_state": "unknown", "metrics_state": "unavailable"}
        result["sources"][key] = out
    return result


def render_discoverability(snapshot):
    lines = ["", "## G6 — Discoverability evidence", "",
             "Reference checkout: " + (snapshot.get("reference_revision") or "unknown"),
             "Same-revision evidence is not a live check; other revisions are historical.",
             "", "| Source | Run / revision | Evidence | Age (h) |",
             "|---|---|---|---:|"]
    for key, row in snapshot["sources"].items():
        age = f"{row['age_seconds']/3600:.1f}" if "age_seconds" in row else "unknown"
        rid = str(row.get("run_id", "unknown"))
        sha = row.get("head_sha", "unknown")
        lines.append(f"| {key.upper()} | {rid} / {sha[:12]} | {row['state']}; "
                     f"{row['revision_state']}; {row['metrics_state']}; "
                     f"{row.get('conclusion', 'unknown')} | {age} |")
    # Render only the typed projection; no external source text.
    for key, row in snapshot["sources"].items():
        m = row.get("metrics")
        if not m:
            continue
        label = f"{key.upper()} ({row.get('evidence_use', 'unknown')})"
        if key == "c1":
            lines.append(f"- {label}: {m['reachable_links']}/{m['registered_links']} reachable links; "
                         f"{m['confirmed_missing']} repeated missing. Artist profiles "
                         f"registered/monitored/outside scope: "
                         f"{m.get('registered_artist_profiles', 'unknown')}/"
                         f"{m.get('monitored_artist_profiles', 'unknown')}/"
                         f"{m.get('unmonitored_artist_profiles', 'unknown')}.")
        elif key == "c2":
            g = m.get("graph", {})
            lines.append(f"- {label}: audit {m['audit_status']}; "
                         f"{m['audited_pages']}/{m['indexable_expected']} pages; "
                         f"{m['errors']} errors; graph {g.get('status', 'unknown')}; "
                         f"IDs {g.get('entity_ids_defined_once', 'unknown')}/"
                         f"{g.get('entity_ids_expected', 'unknown')}; "
                         f"static reachable {g.get('indexable_pages_reachable', 'unknown')}; "
                         f"approved watch pages {g.get('approved_watch_pages', 'unknown')}.")
        else:
            classes = m.get("brave_class_counts", {})
            execution = m.get("brave_execution")
            if execution:
                if execution["state"] == "skipped_policy":
                    lines.append(f"- {label}: {m['queries_ok']}/{m['queries_total'] - execution['planned']} "
                                 f"non-Brave queries; {m['catalog_urls']} catalogue URLs ({m['new_catalog_urls']} new); "
                                 f"Brave skipped by policy ({execution['reason']}), "
                                 f"{execution['planned']} planned, {execution['unique_planned']} unique, 0 attempted; "
                                 "current matches/candidates not measured.")
                else:
                    lines.append(f"- {label}: Brave {execution['reserved']} reserved, "
                                 f"{execution['attempts']} attempted, {m['brave_queries_ok']} successful; "
                                 f"{execution['planned']} planned; {m['catalog_urls']} catalogue URLs.")
                    if m["brave_queries_ok"]:
                        lines.append(f"  - Budgeted sample: {m['brave_matches']} Brave matches, "
                                     f"{m['brave_candidates']} unverified candidates.")
                    else:
                        lines.append("  - Current matches/candidates not measured.")
                last = m.get("last_brave_observation")
                if last:
                    age = max(0, int((timestamp(row["checked_at_utc"]) -
                                      timestamp(last["checked_at_utc"])).total_seconds() // 3600))
                    lines.append(f"  - Last complete Brave observation (historical, "
                                 f"{age}h before source report): {last['checked_at_utc']}; "
                                 f"{last['queries_ok']} successful queries; "
                                 f"{last['unique_matched_urls']} matches, "
                                 f"{last['candidate_urls']} unverified candidates.")
                else:
                    lines.append("  - Last complete Brave observation: unavailable.")
            else:
                lines.append(f"- {label}: {m['queries_ok']}/{m['queries_total']} queries; "
                             f"{m['catalog_urls']} catalogue URLs ({m['new_catalog_urls']} new); "
                             f"{m['brave_matches']} Brave matches, {m['brave_candidates']} unverified candidates; "
                             f"owned/platform/independent/playlist class counts "
                             + "/".join(str(classes.get(k, "unknown")) for k in G6_CLASS_KEYS)
                             + " (may overlap).")
    lines += ["", "Technical readiness, public link reachability and external discovery are different.",
              "Actual indexation, playback, audience and verified organic mentions are not established here.",
              "Outside probe scope and unavailable evidence are not missing releases.", ""]
    return lines


def normalize(source, report):
    """Reject unknown schemas; never propagate source URLs, snippets or free text."""
    report = mapping(report)
    expected = 2 if source == "c3" else 1
    if type(report.get("schema_version")) is not int or report["schema_version"] != expected:
        raise ValueError("unsupported schema")
    checked = timestamp(report["checked_at_utc"])
    data = {"checked_at_utc": checked.isoformat()}
    if source == "c1":
        if report["mode"] != "live":
            raise ValueError("C1 is not live")
        cov, summary = mapping(report["coverage"]), mapping(report["summary"])
        rows = sequence(report["results"])
        data["signals"] = count(cov["signals"])
        data["vials"] = count(cov["vials"])
        data["registered_links"] = count(summary["registered_links"])
        if len(rows) != data["registered_links"] or not rows:
            raise ValueError("invalid C1 coverage")
        statuses = Counter()
        missing, first, seen = [], [], set()
        for row in rows:
            row = mapping(row)
            identifier, status = row["id"], row["status"]
            if not isinstance(identifier, str) or not LINK_ID.fullmatch(identifier) or identifier in seen:
                raise ValueError("invalid C1 identifier")
            seen.add(identifier)
            if status not in {"reachable", "not_found", "restricted", "transient", "uncertain", "invalid"}:
                raise ValueError("invalid live link status")
            if type(row["confirmed_missing"]) is not bool:
                raise ValueError("invalid confirmation")
            statuses[status] += 1
            if row["confirmed_missing"]:
                if status != "not_found" or row.get("http_status") not in (404, 410):
                    raise ValueError("invalid missing confirmation")
                missing.append(identifier)
            elif status == "not_found":
                first.append(identifier)
        if count(summary["confirmed_missing"]) != len(missing) or count(summary["new_not_found"]) != len(first):
            raise ValueError("inconsistent C1 totals")
        data.update(statuses=dict(statuses), confirmed_missing=sorted(missing),
                    first_not_found=sorted(first),
                    unregistered={p: count(cov["track_unregistered_" + p])
                                  for p in ("soundcloud", "apple_music", "spotify")})
        if any(k in cov for k in G6_PROFILE_KEYS):
            data["g6_profiles"] = profile_metrics(
                cov, sum(identifier.startswith("artist:") for identifier in seen))
    elif source == "c2":
        metrics = mapping(report["metrics"])
        errors, warnings = sequence(report["errors"]), sequence(report["warnings"])
        if report["status"] not in ("pass", "fail") or (report["status"] == "pass") != (not errors):
            raise ValueError("inconsistent C2 status")
        for key in ("signals", "vials", "audited_pages", "indexable_expected", "metadata_passes", "sitemap_urls"):
            data[key] = count(metrics[key])
        data.update(errors=len(errors), warnings=len(warnings), audit_status=report["status"])
        if "g5" in report:
            graph = mapping(report["g5"])
            data["g5_graph"] = graph_metrics(
                {**metrics, "status": graph["status"]}, data["indexable_expected"],
                data["audit_status"], data["errors"])
    elif source == "c3":
        rows = sequence(report["coverage"])
        provider_rows = {p: [] for p in sorted(PROVIDERS)}
        for row in rows:
            row = mapping(row)
            provider, status = row["provider"], row["status"]
            if (provider not in PROVIDERS
                    or status not in {"ok", "unavailable", "not_configured", "skipped_policy"}
                    or (status == "skipped_policy" and provider != "brave")):
                raise ValueError("invalid live C3 coverage")
            if status == "skipped_policy" and (row.get("http_status") is not None
                    or row.get("api_error_code") is not None or row.get("skip_reason") not in REASONS | ACTIVE_SKIP_REASONS
                    or type(row.get("duplicate")) is not bool):
                raise ValueError("invalid skipped Brave entry")
            status_code = row.get("http_status")
            if status_code is not None and (type(status_code) is not int or not 100 <= status_code <= 599):
                raise ValueError("invalid HTTP status")
            code = row.get("api_error_code")
            if code not in ERROR_CODES:
                code = None
            provider_rows[provider].append((status, status_code, code))
        for p in PROVIDERS - {"brave"}:
            if len(provider_rows[p]) != 1:
                raise ValueError("missing or duplicate C3 provider")
        data["signals"] = len(mapping(report["signals"]))
        if len(provider_rows["brave"]) != 8 + min(17, data["signals"]):
            raise ValueError("incomplete Brave query plan")
        data["providers"] = {}
        for provider, entries in provider_rows.items():
            statuses = Counter(e[0] for e in entries)
            http = Counter(str(e[1]) for e in entries if e[1] is not None)
            codes = Counter(e[2] for e in entries if e[2])
            data["providers"][provider] = {
                "total": len(entries), "ok": statuses["ok"],
                "unavailable": statuses["unavailable"], "not_configured": statuses["not_configured"],
                "http": dict(http), "api_codes": dict(codes)}
            if statuses["skipped_policy"]:
                data["providers"][provider]["skipped_policy"] = statuses["skipped_policy"]
        brave = mapping(report["brave_summary"])
        if brave.get("individual_results_retained") is not False:
            raise ValueError("Brave retention policy mismatch")
        data["brave_matches"] = count(brave["unique_matched_urls"])
        data["brave_candidates"] = count(brave["candidate_urls"])
        if data["brave_candidates"] > data["brave_matches"]:
            raise ValueError("inconsistent Brave counts")
        if data["providers"]["brave"]["ok"] == 0 and data["brave_matches"]:
            raise ValueError("matches without a successful query")
        if "class_counts" in brave:
            data["g6_classes"] = class_metrics(brave["class_counts"],
                                               data["brave_matches"], data["brave_candidates"])
        skipped = data["providers"]["brave"].get("skipped_policy", 0)
        if skipped or "brave_execution" in report or "last_brave_observation" in report:
            execution = execution_record(report["brave_execution"], len(provider_rows["brave"]))
            skipped_rows = [r for r in rows if r["status"] == "skipped_policy"]
            provider = data["providers"]["brave"]
            if provider["ok"] + provider["unavailable"] != execution["attempts"]:
                raise ValueError("inconsistent attempted count")
            if execution["state"] == "skipped_policy":
                if (skipped != execution["planned"] or data["brave_matches"] or data["brave_candidates"]
                        or any(data.get("g6_classes", {}).values())
                        or any(r["skip_reason"] != execution["reason"] for r in skipped_rows)
                        or sum(r["duplicate"] for r in skipped_rows) != execution["duplicates"]):
                    raise ValueError("inconsistent Brave pause report")
            else:
                brave_rows = [r for r in rows if r["provider"] == "brave"]
                if (execution["attempts"] + provider["not_configured"] >
                        min(execution["reserved"], execution["unique_planned"])
                        or any(type(r.get("duplicate")) is not bool for r in brave_rows)
                        or any(r["duplicate"] and r["status"] != "skipped_policy" for r in brave_rows)
                        or any(r["skip_reason"] not in ACTIVE_SKIP_REASONS or
                               r["duplicate"] != (r["skip_reason"] == "duplicate_query") for r in skipped_rows)
                        or sum(r["duplicate"] for r in brave_rows) != execution["duplicates"]
                        or data["brave_matches"] > 20 * provider["ok"]):
                    raise ValueError("inconsistent budgeted Brave evidence")
            data["brave_execution"] = execution
            data["brave_resource_evidence"] = normalized_evidence(report, execution, provider["ok"], checked)
            last = report.get("last_brave_observation")
            data["last_brave_observation"] = (
                historical_record(last, checked) if last is not None else None)
        observations = sequence(report["observations"])
        data["catalog_urls"] = len(observations)
        data["new_catalog_urls"] = sum(mapping(x).get("new") is True for x in observations)
    return data


def diagnose(manifest, directory, now, target_revision=None):
    findings, snapshots, usable = [], {}, {}

    def add(priority, key, source, message, action):
        findings.append(dict(priority=priority, id=key, source=source,
                             message=message, recommended_action=action))

    for source in SOURCES:
        records = manifest.get(source, [])
        snapshots[source] = {"state": "missing"}
        if not isinstance(records, list) or not records:
            add("P2", source + ".missing", source, "No completed main-branch run available.",
                "Check workflow scheduling, artifact retention and read permissions.")
            continue
        valid = []
        seen_runs = set()
        for index, record in enumerate(records[:2]):
            try:
                record = mapping(record)
                rid = record["run_id"]
                if type(rid) is not int or rid <= 0 or rid in seen_runs:
                    raise ValueError("invalid or duplicate run ID")
                seen_runs.add(rid)
                sha = record["head_sha"]
                if not isinstance(sha, str) or not SHA.fullmatch(sha):
                    raise ValueError("invalid commit")
                finished = timestamp(record["updated_at"])
                if finished > now + timedelta(minutes=10):
                    raise ValueError("future workflow")
                conclusion = record["conclusion"]
                if conclusion not in {"success", "failure", "cancelled", "timed_out",
                                      "action_required", "neutral", "skipped", "stale", "startup_failure"}:
                    raise ValueError("invalid workflow conclusion")
                meta = {"run_id": rid, "head_sha": sha, "conclusion": conclusion,
                        "finished_at_utc": finished.isoformat()}
                if index == 0:
                    snapshots[source] = {**meta, "state": "missing_report"}
                    if conclusion != "success":
                        add("P1" if source == "c2" and conclusion in {"failure", "timed_out"} else "P2",
                            source + ".workflow", source, "Latest completed workflow did not succeed.",
                            "Inspect the recorded workflow run; do not assume the previous report is current.")
                path = directory / (source + "-" + str(index) + ".json")
                if not path.is_file():
                    if index == 0:
                        add("P2", source + ".report", source, "Latest run has no readable report.",
                            "Inspect artifact upload and upstream steps.")
                    continue
                data = normalize(source, load_json(path))
                checked = timestamp(data["checked_at_utc"])
                if checked > finished + timedelta(minutes=10) or checked > now + timedelta(minutes=10):
                    raise ValueError("inconsistent report timestamp")
                stale = now - checked > timedelta(hours=48) if source != "c2" else False
                if index == 0:
                    snapshots[source].update(state="stale" if stale else "available", **data)
                    if stale:
                        add("P2", source + ".stale", source, "Latest report is over 48 hours old.",
                            "Check scheduled runs; do not use stale data as live evidence.")
                    # Failed C2 audits are still useful evidence, but not a healthy build.
                    if not stale and (conclusion == "success" or source == "c2"):
                        usable[source] = data
                valid.append((index, data, checked, conclusion))
            except (OSError, ValueError, TypeError, KeyError, OverflowError):
                if index == 0:
                    snapshots[source]["state"] = "invalid"
                    add("P2", source + ".invalid", source, "Report or provenance is invalid.",
                        "Inspect source schema and the artifact collection step.")
        if source == "c3" and source in usable:
            current = usable[source]
            prior = next((d for i, d, t, con in valid if i == 1 and con == "success"
                          and timedelta(0) < timestamp(current["checked_at_utc"]) - t <= timedelta(days=7)), None)
            for provider, p in current["providers"].items():
                execution = current.get("brave_execution") if provider == "brave" else None
                if p["ok"] == p["total"]:
                    continue
                if execution and execution["state"] == "skipped_policy":
                    continue
                if p["not_configured"] == p["total"] or (execution and p["not_configured"]):
                    add("P2", "c3." + provider + ".config", "c3", provider + ": not configured.",
                        "Verify configuration without exposing or rotating secrets automatically.")
                    continue
                if execution and not p["unavailable"]:
                    # Intentional partial coverage or expired reservation is not a provider outage.
                    continue
                old = prior["providers"][provider] if prior else None
                repeated = bool(old and old["ok"] == 0 and old["unavailable"] > 0
                                and p["ok"] == 0 and p["unavailable"] > 0)
                auth = any(k in p["api_codes"] for k in ERROR_CODES if k.startswith("SUBSCRIPTION_TOKEN_"))
                auth = auth or any(k in p["http"] for k in ("401", "403"))
                priority = "P2" if repeated or auth or (provider == "brave" and p["ok"] == 0) else "P3"
                denominator = execution["attempts"] if execution else p["total"]
                detail = f"{provider}: {p['ok']}/{denominator} successful attempted queries."
                if repeated:
                    detail += " Full outage also present in previous distinct run."
                if auth:
                    action = "Check API subscription, permissions and secret configuration; never reveal keys."
                elif "429" in p["http"]:
                    action = "Check rate limits and credit budget; do not automatically add retries."
                elif "422" in p["http"]:
                    action = "Check request parameters against provider API documentation."
                else:
                    action = "Inspect provider status and next scheduled run; absence is not evidence of no signal."
                add(priority, "c3." + provider + ".coverage", "c3", detail, action)
            if current["brave_candidates"]:
                add("INFO", "c3.candidates", "c3",
                    f"{current['brave_candidates']} unverified candidate URLs counted in this run.",
                    "Verify independently; Brave URLs and snippets are not retained.")

    c1, c2, c3 = (usable.get(x) for x in SOURCES)
    if c1:
        for identifier in c1["confirmed_missing"]:
            add("P2", "c1.missing." + identifier, "c1", "Repeated public 404/410: " + identifier,
                "Review existing C1 issue and independently verify the replacement; no automatic edits.")
        for identifier in c1["first_not_found"]:
            add("P3", "c1.first." + identifier, "c1", "First public 404/410: " + identifier,
                "Await independent C1 confirmation; do not declare a takedown.")
        uncertain = sum(c1["statuses"].get(k, 0) for k in ("restricted", "transient", "uncertain", "invalid"))
        if uncertain:
            add("P3", "c1.uncertain", "c1", f"{uncertain} registered links have inconclusive or invalid checks.",
                "Review C1 classifications; HTTP restrictions are not broken releases.")
        if sum(c1["unregistered"].values()):
            add("INFO", "c1.unregistered", "c1", "Optional per-track platform destinations remain unregistered.",
                "Consider adding independently verified metadata; missing registry entries are not outages.")
    if c2:
        if c2["errors"] or c2["audited_pages"] != c2["indexable_expected"] or c2["metadata_passes"] != c2["indexable_expected"]:
            add("P1", "c2.integrity", "c2", "Crawl-readiness audit has errors or incomplete page coverage.",
                "Inspect C2 artifact and repair build regression before publication.")
        elif c2["warnings"]:
            add("P3", "c2.warnings", "c2", f"{c2['warnings']} non-blocking audit warnings.",
                "Review metadata warnings; not evidence of external ranking or indexing.")
    # Compare like-for-like snapshots only, since workflows have different triggers.
    groups = {}
    for source, data in usable.items():
        sha = snapshots[source]["head_sha"]
        groups.setdefault(sha, []).append((source, data["signals"]))
    for pairs in groups.values():
        if len({n for _, n in pairs}) > 1:
            add("P2", "catalog.mismatch", "cross-source", "Canonical signal counts differ on the same commit.",
                "Verify catalog and report generation for the matching revision.")
    if len(groups) > 1:
        add("INFO", "catalog.revisions", "cross-source", "Reports refer to different repository commits.",
            "Do not interpret cross-revision count differences as catalog corruption.")

    findings.sort(key=lambda x: (PRIORITY[x["priority"]], x["id"]))
    highest = findings[0]["priority"] if findings else "INFO"
    return {"schema_version": 1, "checked_at_utc": now.isoformat(timespec="seconds"),
            "status": {"P1": "critical", "P2": "action_required", "P3": "watch", "INFO": "no_action_required"}[highest],
            "sources": snapshots, "findings": findings,
            "discoverability": discoverability_snapshot(snapshots, now, target_revision),
            "limitations": ["Latest completed main-branch runs, not live verification.",
                            "No external indexing, playback or organic resonance claims.",
                            "No individual Brave search results or source free text retained.",
                            "Read-only; recommendations require human review."]}


def render(report):
    lines = ["# C4.1 — Deterministic maintenance diagnostics", "",
             f"Status: **{report['status']}** · {report['checked_at_utc']}", "",
             "| Source | Report state | Workflow conclusion | Run ID |", "|---|---|---|---|"]
    for s, d in report["sources"].items():
        lines.append(f"| {s.upper()} | {d['state']} | {d.get('conclusion', 'unknown')} | {d.get('run_id', '—')} |")
    lines += ["", "## Source coverage", ""]
    c1, c2, c3 = (report["sources"][s] for s in SOURCES)
    if c1["state"] == "available":
        lines.append(f"- C1: {c1['registered_links']} registered links; "
                     f"{c1['statuses'].get('reachable', 0)} reachable; "
                     f"{len(c1['confirmed_missing'])} repeatedly missing.")
    if c2["state"] == "available":
        lines.append(f"- C2: {c2['audited_pages']}/{c2['indexable_expected']} audited pages; "
                     f"{c2['errors']} errors; {c2['warnings']} warnings.")
    if c3["state"] == "available":
        for provider, p in c3["providers"].items():
            if provider == "brave" and c3.get("brave_execution"):
                ex = c3["brave_execution"]
                if ex["state"] == "skipped_policy":
                    lines.append(f"- C3 Brave: {p['skipped_policy']} skipped by policy; "
                                 "0 attempted; current matches/candidates not measured.")
                else:
                    lines.append(f"- C3 Brave: {ex['reserved']} reserved; {ex['attempts']} attempted; "
                                 f"{p['ok']} successful; {p.get('skipped_policy', 0)} skipped.")
            else:
                lines.append(f"- C3 {provider}: {p['ok']}/{p['total']} successful queries; "
                             f"{p['unavailable']} unavailable; {p['not_configured']} unconfigured.")
        lines.append(f"- C3: {c3['catalog_urls']} catalog URLs; "
                     f"{c3['new_catalog_urls']} new relative to the retained baseline.")
        if not c3.get("brave_execution") or c3["providers"]["brave"]["ok"]:
            lines.append(f"- C3: {c3['brave_matches']} Brave matched URLs; "
                         f"{c3['brave_candidates']} unverified candidates (this run only).")
        elif c3["brave_execution"]["state"] == "budgeted":
            lines.append("- C3 Brave: current matches/candidates not measured.")
    if "discoverability" in report:
        lines += render_discoverability(report["discoverability"])
    lines += ["", "## Prioritized findings", ""]
    if not report["findings"]:
        lines.append("No findings under the implemented rules; not proof of universal health.")
    for f in report["findings"]:
        lines += [f"- **{f['priority']} · {f['id']}** — {f['message']} {f['recommended_action']}"]
    lines += ["", "## Limitations", ""] + ["- " + x for x in report["limitations"]]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("c4-input"))
    parser.add_argument("--output", type=Path, default=Path("c4-report"))
    args = parser.parse_args()
    manifest = load_json(args.input / "manifest.json")
    report = diagnose(manifest, args.input, datetime.now(timezone.utc), reporting_revision())
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "diagnostics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    summary = render(report)
    (args.output / "summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(summary)


if __name__ == "__main__":
    main()
