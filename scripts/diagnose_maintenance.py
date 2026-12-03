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
    elif source == "c2":
        metrics = mapping(report["metrics"])
        errors, warnings = sequence(report["errors"]), sequence(report["warnings"])
        if report["status"] not in ("pass", "fail") or (report["status"] == "pass") != (not errors):
            raise ValueError("inconsistent C2 status")
        for key in ("signals", "vials", "audited_pages", "indexable_expected", "metadata_passes", "sitemap_urls"):
            data[key] = count(metrics[key])
        data.update(errors=len(errors), warnings=len(warnings), audit_status=report["status"])
    elif source == "c3":
        rows = sequence(report["coverage"])
        provider_rows = {p: [] for p in sorted(PROVIDERS)}
        for row in rows:
            row = mapping(row)
            provider, status = row["provider"], row["status"]
            if provider not in PROVIDERS or status not in {"ok", "unavailable", "not_configured"}:
                raise ValueError("invalid live C3 coverage")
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
        brave = mapping(report["brave_summary"])
        if brave.get("individual_results_retained") is not False:
            raise ValueError("Brave retention policy mismatch")
        data["brave_matches"] = count(brave["unique_matched_urls"])
        data["brave_candidates"] = count(brave["candidate_urls"])
        if data["brave_candidates"] > data["brave_matches"]:
            raise ValueError("inconsistent Brave counts")
        if data["providers"]["brave"]["ok"] == 0 and data["brave_matches"]:
            raise ValueError("matches without a successful query")
        observations = sequence(report["observations"])
        data["catalog_urls"] = len(observations)
        data["new_catalog_urls"] = sum(mapping(x).get("new") is True for x in observations)
    return data


def diagnose(manifest, directory, now):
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
                if p["ok"] == p["total"]:
                    continue
                if p["not_configured"] == p["total"]:
                    add("P2", "c3." + provider + ".config", "c3", provider + ": not configured.",
                        "Verify configuration without exposing or rotating secrets automatically.")
                    continue
                old = prior["providers"][provider] if prior else None
                repeated = bool(old and old["ok"] == 0 and old["unavailable"] > 0
                                and p["ok"] == 0 and p["unavailable"] > 0)
                auth = any(k in p["api_codes"] for k in ERROR_CODES if k.startswith("SUBSCRIPTION_TOKEN_"))
                auth = auth or any(k in p["http"] for k in ("401", "403"))
                priority = "P2" if repeated or auth or (provider == "brave" and p["ok"] == 0) else "P3"
                detail = f"{provider}: {p['ok']}/{p['total']} successful queries."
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
            lines.append(f"- C3 {provider}: {p['ok']}/{p['total']} successful queries; "
                         f"{p['unavailable']} unavailable; {p['not_configured']} unconfigured.")
        lines.append(f"- C3: {c3['catalog_urls']} catalog URLs; "
                     f"{c3['new_catalog_urls']} new relative to the retained baseline; "
                     f"{c3['brave_matches']} Brave matched URLs; "
                     f"{c3['brave_candidates']} unverified candidates (this run only).")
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
    report = diagnose(manifest, args.input, datetime.now(timezone.utc))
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
