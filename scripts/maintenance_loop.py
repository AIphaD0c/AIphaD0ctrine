#!/usr/bin/env python3
"""C4.4 controlled loop. Read-only planning and one owner-approved branch.

No model calls, no merge, no direct main writes, no arbitrary patch execution.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qs, parse_qsl, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

import yaml
import validate_maintenance_proposals as gate
import maintenance_change_guard as guard
import governance_policy
from apple_identity import APPLE_ARTIST_ID, matches_apple_artist, validate_apple_registry
from carbon_authority import carbon_dispatch, carbon_owns_all
from issue_identity import CREATOR_FILTER, trusted_issue
from collect_maintenance_evidence import artifact_bytes, json_api, unique_fields, EvidenceError, EVIDENCE_ERROR_CODES
from diagnose_maintenance import load_json, timestamp
from validate_catalog import source_catalog, FM_RE
from check_release_links import probe

REPO = "AIphaD0c/AIphaD0ctrine"
GATE_WORKFLOW = "c4-security.yml"
SHA = re.compile(r"[a-f0-9]{40}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")
FIELD = "apple_music_url"
MAX_CANDIDATES = 40
MAX_ISSUES = 3
BRANCH_PREFIX = "c4-maintenance/"
MARKER = re.compile(r"<!-- C44:([a-f0-9]{64}):([a-z0-9-]+):([a-f0-9]{64}) -->")
ISSUE_ID = re.compile(r"(?:c[123]\.(?:missing|report|invalid|stale|workflow)|c2\.integrity|c3\.(?:apple-fi|apple-us|musicbrainz|brave)\.(?:config|coverage)|catalog\.mismatch)\Z")


class LoopError(Exception):
    pass


# Public failure output is restricted to fixed codes, including existing
# authorization decisions. Never stringify unknown exceptions into reports.
LOOP_ERROR_CODES = frozenset({
    "apple_artist_id_mismatch", "apple_registry_invalid",
    "apple_artist_or_title_mismatch", "apple_destination_mismatch",
    "apple_destination_not_publicly_reachable", "apple_track_not_unique",
    "approval_scope_mismatch", "branch_creation_mismatch",
    "candidate_identity_mismatch", "candidate_not_current_or_ambiguous",
    "canonical_catalog_invalid", "catalog_response_too_large",
    "constitutional_policy_denied", "decision_missing",
    "gate_contract_invalid", "gate_expired",
    "gate_superseded_or_mismatch", "git_check_failed",
    "github_request_failed", "independent_apple_lookup_unavailable",
    "invalid_approval_fields", "invalid_approved_gate_id",
    "invalid_base_blob", "invalid_base_revision",
    "invalid_gate_run_id", "invalid_issue_create_response",
    "invalid_issue_response", "invalid_lookup_response",
    "invalid_new_commit", "invalid_source_run_id",
    "invalid_track", "issue_history_limit",
    "issue_id_denied", "latest_gate_unavailable",
    "main_advanced", "main_not_protected", "carbon_codeowners_required",
    "main_required_checks_missing", "main_review_rule_missing",
    "main_rules_missing", "main_rules_unverifiable",
    "oversized_github_response", "owner_dispatch_required",
    "preflight_digest_mismatch", "preview_mismatch",
    "source_expired", "source_provenance_mismatch",
    "source_timestamp_mismatch", "source_unavailable",
    "unexpected_local_diff", "invalid_dispatch_run", "prepared_branch_mismatch",
    "unexpected_remote_diff", "unsupported_catalog_evidence",
    "wrong_repository",
})


def failure_reason(exc):
    if isinstance(exc, LoopError) and str(exc) in LOOP_ERROR_CODES:
        return str(exc)
    if isinstance(exc, EvidenceError) and str(exc) in EVIDENCE_ERROR_CODES:
        return str(exc)
    if isinstance(exc, gate.GateError):
        return "gate_revalidation_failed"
    return "unexpected_internal_error"


def require(ok, reason):
    if not ok:
        raise LoopError(reason)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def gh(route, payload=None, method=None):
    require(os.environ.get("GITHUB_REPOSITORY", REPO) == REPO, "wrong_repository")
    args = ["gh", "api", "repos/" + REPO + route]
    if method:
        args += ["--method", method]
    raw = None
    if payload is not None:
        args += ["--input", "-"]
        raw = canonical(payload)
    try:
        p = subprocess.run(args, input=raw, capture_output=True, check=True, timeout=45)
        require(len(p.stdout) <= 8_000_000, "oversized_github_response")
        return json.loads(p.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise LoopError("github_request_failed") from None


def git(root, *args):
    try:
        return subprocess.run(["git", "-C", str(root), *args], check=True,
                              capture_output=True, timeout=20).stdout.decode().strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise LoopError("git_check_failed") from None


def latest_run(workflow, events, commit=None):
    payload = json_api(f"repos/{REPO}/actions/workflows/{workflow}/runs"
                       "?branch=main&status=completed&per_page=50")
    runs = [r for r in payload["workflow_runs"] if r.get("head_branch") == "main"
            and r.get("status") == "completed" and r.get("event") in events
            and r.get("path", "").split("@")[0] == ".github/workflows/" + workflow
            and (commit is None or r.get("head_sha") == commit)]
    return max(runs, key=lambda r: (r["created_at"], r["id"]), default=None)


def get_gate(now, *, wait=False):
    current = gate.ready_run(REPO, GATE_WORKFLOW, {"push", "workflow_dispatch", "workflow_run"}, wait=wait)
    require(current is not None and current["conclusion"] == "success", "latest_gate_unavailable")
    rid = current["id"]
    require(type(rid) is int and rid > 0, "invalid_gate_run_id")
    report = json.loads(artifact_bytes(REPO, current, "c43-security-gate", "security-gate.json"))
    require(type(report.get("schema_version")) is int and report["schema_version"] == 1
            and report.get("execution_authorized") is False
            and report.get("repository_write_authorized") is False
            and report.get("approved_mutations") == [], "gate_contract_invalid")
    checked = timestamp(report["checked_at_utc"])
    require(timedelta(minutes=-10) <= now-checked <= timedelta(hours=48)
            and timestamp(current["created_at"])-timedelta(minutes=10) <= checked
            <= timestamp(current["updated_at"])+timedelta(minutes=10), "gate_expired")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        gate.collect(REPO, path)
        p = load_json(path/"proposals.json")
        provenance = load_json(path/"provenance.json")
        d = load_json(path/"diagnostics.json") if (path/"diagnostics.json").is_file() else {}
        actual = gate.check(p, d, provenance, now)
    # Compare independently recomputed decisions, not arbitrary fields in an artifact.
    keys = ("status", "proposal_run_id", "diagnostic_run_id", "decisions",
            "unproposed_refs", "additional_findings")
    require(actual["status"] in {"review_gate_passed", "no_live_proposals"}
            and all(actual.get(k) == report.get(k) for k in keys), "gate_superseded_or_mismatch")
    return rid, actual, d


def upstream(diagnostic, source, now):
    row = diagnostic["sources"][source]
    require(row.get("state") == "available" and row.get("conclusion") == "success", "source_unavailable")
    require(timedelta(minutes=-10) <= now-timestamp(row["checked_at_utc"]) <= timedelta(hours=48),
            "source_expired")
    rid = row["run_id"]
    require(type(rid) is int and rid > 0, "invalid_source_run_id")
    workflow, name, filename = {
        "c1": ("c1-link-monitor.yml", "c1-link-report", "link-status.json"),
        "c3": ("c3-external-signals.yml", "c3-external-observations", "observations.json")}[source]
    meta = gh(f"/actions/runs/{rid}")
    require(meta.get("id") == rid and meta.get("path", "").split("@")[0] == ".github/workflows/"+workflow
            and meta.get("head_branch") == "main" and meta.get("conclusion") == "success"
            and meta.get("status") == "completed" and meta.get("event") in {"push", "schedule", "workflow_dispatch"}
            and meta.get("head_sha") == row["head_sha"], "source_provenance_mismatch")
    payload = json.loads(artifact_bytes(REPO, meta, name, filename))
    require(timestamp(payload["checked_at_utc"]) == timestamp(row["checked_at_utc"]),
            "source_timestamp_mismatch")
    return payload


def apple_url(value):
    """Strip only Apple's numeric uo tracking parameter; reject all other extras."""
    if not isinstance(value, str) or not 1 <= len(value) <= 500:
        return None
    try:
        p = urlsplit(value)
        if p.scheme != "https" or p.netloc != "music.apple.com" or p.fragment or "%" in p.path:
            return None
        pairs = parse_qsl(p.query, keep_blank_values=True, max_num_fields=4)
        if len({k for k, _ in pairs}) != len(pairs) or any(
                k not in {"i", "uo"} or not re.fullmatch(r"[0-9]+", v) for k, v in pairs):
            return None
        clean = urlunsplit(("https", p.netloc, p.path, urlencode([(k, v) for k, v in pairs if k != "uo"]), ""))
        return clean if guard.strict_destination(FIELD, clean) else None
    except ValueError:
        return None


def apple_track(url):
    clean = apple_url(url)
    if clean is None:
        return None
    p = urlsplit(clean)
    country = p.path.split("/")[1]
    track = parse_qs(p.query).get("i", [p.path.rsplit("/", 1)[-1]])[0]
    if country not in {"fi", "us"} or not re.fullmatch(r"[1-9][0-9]{0,18}", track):
        return None
    return country, track


def apple_rows(report):
    require(report.get("schema_version") == 2 and
            report.get("brave_summary", {}).get("individual_results_retained") is False,
            "unsupported_catalog_evidence")
    found = {}
    for row in report.get("observations", []):
        url = row.get("url")
        track = apple_track(url)
        if track is None:
            continue
        country, trackid = track
        for e in row.get("evidence", []):
            # The ID must be on the very same observation as the URL and slug.
            if not isinstance(e, dict) or not matches_apple_artist(e.get("apple_artist_id")):
                continue
            slugs = e.get("signals")
            if (e.get("url") == url and e.get("provider") == "apple-"+country
                    and e.get("kind") == "catalog_discovery" and isinstance(slugs, list)
                    and len(slugs) == 1 and isinstance(slugs[0], str) and SLUG.fullmatch(slugs[0])):
                found.setdefault(slugs[0], {}).setdefault(trackid, set()).add(apple_url(url))
    return found


def catalog(root):
    _, songs, errors = source_catalog(root)
    require(not errors, "canonical_catalog_invalid")
    titles = {}
    for song in songs:
        titles[song["slug"]] = song["title"]
    return titles


def norm(s):
    # Match the existing C3 normalization, but insist on a unique canonical title.
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKC", str(s)).casefold().replace("@", "a")
                   if c.isalnum())


def candidates(root, base, rid, decisions, report, c1, titles):
    require(isinstance(base, str) and SHA.fullmatch(base), "invalid_base_revision")
    require(validate_apple_registry(root), "apple_registry_invalid")
    found = apple_rows(report)
    unique_titles = {s for s, title in titles.items()
                     if sum(norm(title) == norm(other) for other in titles.values()) == 1}
    out = []
    for decision in decisions:
        if decision["decision"] != "metadata_review":
            continue
        finding = decision["finding_id"]
        for slug in sorted(found):
            if slug not in unique_titles or len(found[slug]) != 1:
                continue
            if decision["action"] == "verify_replacement" and finding != "c1.missing.signal:"+slug+":apple_music":
                continue
            if decision["action"] not in {"verify_replacement", "review_metadata"}:
                continue
            tid, urls = next(iter(found[slug].items()))
            # Prefer FI over US; deterministic choice if duplicate representations.
            url = sorted(urls, key=lambda x: (apple_track(x)[0] != "fi", x))[0]
            path = "_signals/"+slug+".md"
            target = root/path
            if target.is_symlink() or not target.is_file() or target.stat().st_size > guard.MAX_FILE:
                continue
            original = target.read_bytes()
            if decision["action"] == "verify_replacement":
                front = FM_RE.match(original.decode("utf-8"))
                if not front:
                    continue
                old = yaml.safe_load(front.group(1)).get(FIELD)
                rows = [r for r in c1.get("results", []) if r.get("id") == "signal:"+slug+":apple_music"
                        and r.get("url") == old and r.get("confirmed_missing") is True
                        and r.get("status") == "not_found" and r.get("http_status") in (404, 410)]
                if len(rows) != 1:
                    continue
            op = {"path": path, "field": FIELD, "base_sha256": digest(original), "new_url": url}
            try:
                preview = guard.preview(root, op, decision)
            except guard.PreviewDenied:
                continue
            entry = {"gate_run_id": rid, "base_commit": base, "finding_ref": decision["finding_ref"],
                     "finding_id": finding, "operation": op, "track_id": tid,
                     "apple_artist_id": APPLE_ARTIST_ID,
                     "candidate_sha256": preview["candidate_sha256"]}
            entry["candidate_id"] = digest(canonical(entry))
            out.append(entry)
    return sorted(out, key=lambda x: (x["operation"]["path"], x["finding_ref"]))[:MAX_CANDIDATES]


def issue_plan(decisions):
    # C1 already owns confirmed broken-link issues. Do not duplicate them.
    return [{"finding_id": d["finding_id"], "priority": d["priority"], "action": d["action"]}
            for d in decisions if d["priority"] in {"P1", "P2"}
            and d["decision"] == "manual_review" and ISSUE_ID.fullmatch(d["finding_id"])][:MAX_ISSUES]


def plan(root, now, *, wait=False):
    base = git(root, "rev-parse", "HEAD")
    rid, checked, diagnostic = get_gate(now, wait=wait)
    decisions = checked["decisions"]
    result = {"schema_version": 1, "checked_at_utc": now.isoformat(),
              "status": checked["status"], "gate_run_id": rid, "base_commit": base,
              "proposal_run_id": checked.get("proposal_run_id"),
              "diagnostic_run_id": checked.get("diagnostic_run_id"),
              "decisions": decisions, "candidates": [], "issues": issue_plan(decisions),
              "unproposed_refs": checked.get("unproposed_refs", []),
              "additional_findings": checked.get("additional_findings", 0),
              "merge_authorized": False, "main_write_authorized": False}
    if any(d["decision"] == "metadata_review" for d in decisions):
        # C3 evidence is only used when there is a corresponding gate decision.
        c3 = upstream(diagnostic, "c3", now)
        c1 = upstream(diagnostic, "c1", now) if any(
            d["action"] == "verify_replacement" for d in decisions) else {}
        result["candidates"] = candidates(root, base, rid, decisions, c3, c1, catalog(root))
    return result


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def lookup(country, track_id):
    require(country in {"fi", "us"} and re.fullmatch(r"[1-9][0-9]{0,18}", track_id), "invalid_track")
    req = Request("https://itunes.apple.com/lookup?"+urlencode(
        {"id": track_id, "country": country, "entity": "song"}),
        headers={"Accept": "application/json", "User-Agent": "AIphaD0ctrine-C4.4/1.0"})
    try:
        with build_opener(NoRedirect()).open(req, timeout=20) as resp:
            raw = resp.read(1_000_001)
        require(len(raw) <= 1_000_000, "catalog_response_too_large")
        return json.loads(raw, object_pairs_hook=unique_fields)
    except LoopError:
        raise
    except Exception:
        raise LoopError("independent_apple_lookup_unavailable") from None


def verify_identity(candidate, titles, requester=lookup):
    require(matches_apple_artist(candidate.get("apple_artist_id")), "apple_artist_id_mismatch")
    op = candidate["operation"]
    slug = guard.PATH.fullmatch(op["path"]).group(1)
    country, tid = apple_track(op["new_url"])
    require(tid == candidate["track_id"] and slug in titles, "candidate_identity_mismatch")
    payload = requester(country, tid)
    rows = payload.get("results")
    require(isinstance(rows, list) and len(rows) <= 100, "invalid_lookup_response")
    matches = [r for r in rows if isinstance(r, dict) and str(r.get("trackId")) == tid]
    require(len(matches) == 1, "apple_track_not_unique")
    row = matches[0]
    require(matches_apple_artist(row.get("artistId")), "apple_artist_id_mismatch")
    require(row.get("wrapperType") == "track" and row.get("kind") == "song"
            and isinstance(row.get("artistName"), str) and row["artistName"].casefold() == "aiphad0c"
            and isinstance(row.get("trackName"), str) and norm(row["trackName"]) == norm(titles[slug])
            and sum(norm(v) == norm(row["trackName"]) for v in titles.values()) == 1,
            "apple_artist_or_title_mismatch")
    # Match the track ID and storefront independently; tracking query strings
    # are not allowed in the candidate. A lookup is not proof of streaming rights.
    view = row.get("trackViewUrl")
    require(isinstance(view, str) and apple_track(view) == (country, tid), "apple_destination_mismatch")
    return True


def selected(root, plan_data, gate_run, base, candidate_id):
    require(type(gate_run) is int and gate_run == plan_data["gate_run_id"]
            and base == plan_data["base_commit"] == git(root, "rev-parse", "HEAD")
            and isinstance(candidate_id, str) and DIGEST.fullmatch(candidate_id), "approval_scope_mismatch")
    rows = [c for c in plan_data["candidates"] if c["candidate_id"] == candidate_id]
    require(len(rows) == 1, "candidate_not_current_or_ambiguous")
    candidate = rows[0]
    require(matches_apple_artist(candidate.get("apple_artist_id")), "apple_artist_id_mismatch")
    decisions = [d for d in plan_data["decisions"] if d["finding_ref"] == candidate["finding_ref"]]
    require(len(decisions) == 1, "decision_missing")
    pv = guard.preview(root, candidate["operation"], decisions[0])
    require(pv["candidate_sha256"] == candidate["candidate_sha256"], "preview_mismatch")
    return candidate, pv


REQUIRED_MAIN_CHECKS = {"D1 policy", "build", "CodeQL (python)",
                        "CodeQL (javascript-typescript)", "CodeQL (actions)"}


def enforce_main_rules(rows):
    """Fail closed for branch writes unless server-side main rules are active.

    The branch-rules API reports active rules, not every bypass permission.
    The owner must independently ensure automation is not exempted.
    """
    require(isinstance(rows, list) and len(rows) < 100 and all(isinstance(r, dict) for r in rows),
            "main_rules_unverifiable")
    types = {r.get("type") for r in rows}
    require({"deletion", "non_fast_forward", "pull_request", "required_status_checks"} <= types,
            "main_rules_missing")
    reviews = [r.get("parameters", {}) for r in rows if r.get("type") == "pull_request"]
    require(any(isinstance(p, dict) and type(p.get("required_approving_review_count")) is int
                and p["required_approving_review_count"] >= 1
                and p.get("require_code_owner_review") is True
                and p.get("dismiss_stale_reviews_on_push") is True for p in reviews),
            "main_review_rule_missing")
    checks = [r.get("parameters", {}) for r in rows if r.get("type") == "required_status_checks"]
    require(any(p.get("strict_required_status_checks_policy") is True
                and REQUIRED_MAIN_CHECKS <= {c.get("context") for c in p.get("required_status_checks", [])}
                for p in checks), "main_required_checks_missing")


def current_main(base):
    require(SHA.fullmatch(base) and gh("/git/ref/heads/main")["object"]["sha"] == base,
            "main_advanced")
    require(gh("/branches/main").get("protected") is True, "main_not_protected")
    enforce_main_rules(gh("/rules/branches/main?per_page=100"))


def current_gate(gate_run, base):
    """Recheck the already validated gate before offering or preparing a branch."""
    run = gate.ready_run(REPO, GATE_WORKFLOW, {"push", "workflow_dispatch", "workflow_run"})
    require(run["id"] == gate_run and run["head_sha"] == base and run["run_attempt"] == 1
            and run["conclusion"] == "success", "gate_superseded_or_mismatch")


def approval(root, now):
    require(carbon_dispatch(os.environ)
            and os.environ.get("C44_APPROVE") == "true", "owner_dispatch_required")
    require(carbon_owns_all(root), "carbon_codeowners_required")
    raw = os.environ.get("C44_GATE_RUN", "")
    require(bool(re.fullmatch(r"[1-9][0-9]{0,15}", raw)), "invalid_approved_gate_id")
    base, cid = os.environ.get("C44_BASE", ""), os.environ.get("C44_CANDIDATE", "")
    require(bool(SHA.fullmatch(base)) and bool(DIGEST.fullmatch(cid)), "invalid_approval_fields")
    current_main(base)
    p = plan(root, now)
    current_gate(int(raw), base)
    return selected(root, p, int(raw), base, cid)


def stage(root, now):
    candidate, pv = approval(root, now)
    verify_identity(candidate, catalog(root))
    require(probe(candidate["operation"]["new_url"], "apple_music").get("status") == "reachable",
            "apple_destination_not_publicly_reachable")
    target = root/candidate["operation"]["path"]
    target.write_bytes(pv["candidate_bytes"])  # local disposable, read-only-token runner
    require(git(root, "diff", "--name-only") == candidate["operation"]["path"], "unexpected_local_diff")
    catalog(root)
    return pv["candidate_sha256"]


def branch_receipt(candidate, commit, run_id):
    """Bind the writer's result to one dispatch. No instructions or PR authority."""
    return {"schema_version": 1, "status": "branch_prepared", "run_id": run_id,
            "repository": REPO, "branch": BRANCH_PREFIX + candidate["candidate_id"],
            "head_sha": commit, "candidate": candidate, "execution_authorized": False}


def verify_branch(candidate, commit):
    """Check the sole parent, exact file bytes and current ref, even after publication."""
    base = candidate["base_commit"]
    path = candidate["operation"]["path"]
    branch = BRANCH_PREFIX + candidate["candidate_id"]
    require(isinstance(commit, str) and SHA.fullmatch(commit) and commit != base, "invalid_new_commit")
    revision = gh("/commits/"+commit)
    files = revision["files"]
    require(revision["sha"] == commit and [p["sha"] for p in revision["parents"]] == [base]
            and len(files) == 1 and files[0]["filename"] == path and files[0]["status"] == "modified",
            "unexpected_remote_diff")
    content = gh("/contents/"+path+"?ref="+commit)
    require(content["type"] == "file" and content["path"] == path and content["sha"] == files[0]["sha"]
            and content["encoding"] == "base64" and 0 < content["size"] <= guard.MAX_FILE + 512,
            "prepared_branch_mismatch")
    raw = base64.b64decode("".join(content["content"].splitlines()), validate=True)
    require(len(raw) == content["size"] and digest(raw) == candidate["candidate_sha256"],
            "prepared_branch_mismatch")
    ref = gh("/git/ref/heads/"+branch)
    require(ref["ref"] == "refs/heads/"+branch and ref["object"]["type"] == "commit"
            and ref["object"]["sha"] == commit, "prepared_branch_mismatch")


def publish(root, now):
    candidate, pv = approval(root, now)
    require(os.environ.get("C44_PREFLIGHT_SHA") == pv["candidate_sha256"], "preflight_digest_mismatch")
    run = os.environ.get("GITHUB_RUN_ID", "")
    require(bool(re.fullmatch(r"[1-9][0-9]{0,15}", run)), "invalid_dispatch_run")
    base = candidate["base_commit"]
    current_main(base)
    path = candidate["operation"]["path"]
    branch = BRANCH_PREFIX+candidate["candidate_id"]
    # One deterministic branch per approved operation. Existing branch => stop.
    # No force update, deletion, auto-merge, or direct main write.
    ref = gh("/git/refs", {"ref": "refs/heads/"+branch, "sha": base}, "POST")
    require(ref.get("ref") == "refs/heads/"+branch and ref["object"]["sha"] == base, "branch_creation_mismatch")
    old_blob = git(root, "rev-parse", base+":"+path)
    require(bool(SHA.fullmatch(old_blob)), "invalid_base_blob")
    changed = gh("/contents/"+path, {"message": "C4.4: review Apple Music link for "+path,
                 "content": base64.b64encode(pv["candidate_bytes"]).decode("ascii"),
                 "sha": old_blob, "branch": branch}, "PUT")
    commit = changed["commit"]["sha"]
    verify_branch(candidate, commit)
    current_main(base)
    return branch_receipt(candidate, commit, int(run))


def review_issue_payload(row, gate_id):
    key = row["finding_id"]
    require(bool(ISSUE_ID.fullmatch(key)) and row["priority"] in ("P1", "P2")
            and gate.ACTIONS.get(row["action"]) == "manual_review"
            and gate.independent_action_allowed(key, row["priority"], row["action"]), "issue_id_denied")
    body = (f"<!-- C44-ISSUE:{key} -->\n<!-- C44-GATE:{gate_id} -->\nC4.3 validated review decision.\n"
            f"Priority: {row['priority']}\nAction: {row['action']}\n"
            f"Gateway run: {gate_id}\n"
            "Manual investigation required. No automatic fix, secret change or merge.")
    return {"title": "[C4.4] Review "+key, "body": body}


def existing_review(issue, gate_id):
    if not trusted_issue(issue):
        return None
    fields = re.match(r"<!-- C44-ISSUE:([a-z0-9_.-]+) -->\n<!-- C44-GATE:([1-9][0-9]{0,18}) -->\n"
                      r"C4\.3 validated review decision\.\nPriority: (P[12])\nAction: ([a-z_]+)\n", issue["body"])
    if not fields or (issue["state"] == "closed" and fields[2] != str(gate_id)):
        return None
    key, prior_gate, priority, action = fields.groups()
    try:
        expected = review_issue_payload({"finding_id": key, "priority": priority, "action": action}, prior_gate)
    except LoopError:
        return None
    return key if all(issue[k] == v for k, v in expected.items()) else None


def sync_issues(plan_data):
    rows = plan_data["issues"]
    if not rows:
        return []
    existing = set()
    gate_id = plan_data["gate_run_id"]
    require(type(gate_id) is int and gate_id > 0, "invalid_gate_run_id")
    require(len(rows) <= MAX_ISSUES, "issue_id_denied")
    pending = {row["finding_id"]: review_issue_payload(row, gate_id) for row in rows}
    for page in range(1, 21):
        issues = gh(f"/issues?state=all&{CREATOR_FILTER}&per_page=100&page={page}")
        require(isinstance(issues, list), "invalid_issue_response")
        for issue in issues:
            key = existing_review(issue, gate_id)
            if key:
                existing.add(key)
        if len(issues) < 100:
            break
    else:
        raise LoopError("issue_history_limit")
    created = []
    for key, payload in pending.items():
        if key in existing:
            continue
        response = gh("/issues", payload, "POST")
        require(trusted_issue(response) and response["state"] == "open"
                and all(response[k] == v for k, v in payload.items()), "invalid_issue_create_response")
        created.append(response["number"])
    return created


def feedback():
    """Conservative post-merge check: only exact merge-revision C1/C2 evidence."""
    prs = gh("/pulls?state=closed&base=main&per_page=30&sort=updated&direction=desc")
    result = []
    for pr in prs:
        head = pr.get("head", {}).get("ref", "")
        if not pr.get("merged_at") or not head.startswith(BRANCH_PREFIX):
            continue
        marker = MARKER.search(pr.get("body") or "")
        commit = pr.get("merge_commit_sha") or ""
        if (not marker or head != BRANCH_PREFIX+marker[1] or not SHA.fullmatch(commit)
                or not SLUG.fullmatch(marker[2]) or type(pr.get("number")) is not int):
            continue
        entry = {"pr": pr["number"], "merge_commit": commit, "status": "pending_exact_revision_checks"}
        try:
            a = latest_run("c1-link-monitor.yml", {"push", "schedule", "workflow_dispatch"}, commit)
            b = latest_run("site.yml", {"push", "workflow_dispatch"}, commit)
            if a and b and a["conclusion"] == b["conclusion"] == "success":
                c1 = json.loads(artifact_bytes(REPO, a, "c1-link-report", "link-status.json"))
                c2 = json.loads(artifact_bytes(REPO, b, "c2-discoverability", "discoverability.json"))
                rows = [r for r in c1.get("results", []) if r.get("id") == "signal:"+marker[2]+":apple_music"
                        and isinstance(r.get("url"), str) and digest(r["url"].encode("utf-8")) == marker[3]]
                if (c1.get("schema_version") == 1 and c1.get("mode") == "live"
                        and c2.get("schema_version") == 1 and c2.get("status") == "pass"
                        and c2.get("errors") == [] and len(rows) == 1
                        and rows[0].get("status") == "reachable"):
                    entry["status"] = "link_reachable_and_site_audit_passed"
                    entry["source_runs"] = {"c1": a["id"], "c2": b["id"]}
                elif len(rows) == 1 and rows[0].get("confirmed_missing") is True:
                    entry["status"] = "review_repeated_missing_link"
        except Exception:
            pass
        result.append(entry)
    return result[:10]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "issues", "stage", "publish", "feedback"))
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--output", type=Path, default=Path("c44-report"))
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    try:
        operations = {"issues": "create_bounded_review_issue",
                      "stage": "prepare_apple_link_draft_after_owner_approval",
                      "publish": "prepare_apple_link_draft_after_owner_approval"}
        if args.mode in operations:
            try:
                governance_policy.require_eligible(args.root, "maintenance", operations[args.mode])
            except governance_policy.PolicyError:
                raise LoopError("constitutional_policy_denied") from None
        if args.mode == "stage":
            value = stage(args.root, now)
            print("Local preview verified; no repository write.")
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
                file.write("candidate_sha="+value+"\n")
            return
        if args.mode == "publish":
            directory = Path(os.environ["C44_HANDOFF_DIR"])
            directory.mkdir(exist_ok=False)
            receipt = publish(args.root, now)
            (directory/"handoff.json").write_bytes(canonical(receipt) + b"\n")
            message = (f"Prepared `{receipt['branch']}` at `{receipt['head_sha']}`. "
                       f"After C4.5 verifies the handoff, send **K7.4 {receipt['run_id']}** "
                       "to AIphaC0d for a draft. No PR was opened by Actions.")
            print(message)
            if os.getenv("GITHUB_STEP_SUMMARY"):
                with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
                    file.write(message + "\n")
            return
        if args.mode == "issues":
            p = plan(args.root, now)
            print("Review issues created: "+str(len(sync_issues(p))))
            return
        if args.mode == "feedback":
            result = {"schema_version": 1, "status": "feedback", "feedback": feedback()}
        else:
            result = plan(args.root, now, wait=True)
    except Exception as exc:
        # Fixed reasons only; never print raw provider responses, tokens or model text.
        reason = failure_reason(exc)
        result = {"schema_version": 1, "status": "blocked", "error": reason,
                  "candidates": [], "issues": [], "merge_authorized": False}
        if args.mode in {"stage", "publish", "issues"}:
            print("C4.4 blocked: "+reason)
            raise SystemExit(1) from None
    args.output.mkdir(parents=True, exist_ok=True)
    name = "feedback" if args.mode == "feedback" else "maintenance-plan"
    (args.output/(name+".json")).write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    lines = ["# C4.4 — "+name, "", "Status: **"+result["status"]+"**",
             "Model calls: 0", "Automatic merges: 0"]
    if args.mode == "plan":
        lines += ["Candidate count: "+str(len(result.get("candidates", []))),
                  "Review issues eligible: "+str(len(result.get("issues", [])))]
        if "gate_run_id" in result:
            lines += ["Gate run: "+str(result["gate_run_id"]), "Base commit: "+result["base_commit"]]
        for c in result.get("candidates", []):
            lines.append(f"- {c['operation']['path']} · {c['operation']['new_url']} · "
                         f"Apple artist ID {c['apple_artist_id']} · {c['candidate_id']}")
    else:
        for f in result.get("feedback", []):
            lines.append("- PR #"+str(f["pr"])+" · "+f["status"])
    if "error" in result:
        lines.append("Blocked: "+result["error"])
    summary = "\n".join(lines)+"\n"
    (args.output/(name+".md")).write_text(summary, encoding="utf-8")
    print(summary)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(summary)
    if result["status"] == "blocked":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
