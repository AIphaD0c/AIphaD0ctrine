#!/usr/bin/env python3
"""C1: reconcile repeated public 404/410 findings with dedicated GitHub Issues.

Only writes GitHub Issues. Never changes the song registry or public site.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from issue_identity import CREATOR_FILTER, REPOSITORY, trusted_issue

API_ROOT = "https://api.github.com"
MARKER_PREFIX = "<!-- AIphaD0ctrine C1 link: "


def issue_marker(link_id: str) -> str:
    if not re.fullmatch(r"[a-z0-9_:-]+", link_id):
        raise ValueError("Invalid link ID")
    return f"{MARKER_PREFIX}{link_id} -->"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api_request(repo: str, token: str, route: str, *, method: str = "GET",
                payload: dict | None = None) -> object:
    if repo != REPOSITORY:
        raise ValueError("Invalid GITHUB_REPOSITORY")
    if not route.startswith("/") or "://" in route:
        raise ValueError("Invalid GitHub API route")
    url = f"{API_ROOT}/repos/{repo}{route}"
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Authorization": "Bearer " + token,
        "User-Agent": "AIphaD0ctrine-C1-Issue-Tracker",
    }
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, method=method, headers=headers, data=data)
    with build_opener(NoRedirect()).open(req, timeout=15) as result:
        return json.load(result)


def open_link_issues(repo: str, token: str, rows: list[dict]) -> dict[str, dict]:
    issues: dict[str, dict] = {}
    targets = {row["id"]: row for row in rows}
    for page in range(1, 21):
        data = api_request(repo, token, f"/issues?state=open&{CREATOR_FILTER}&per_page=100&page={page}")
        if not isinstance(data, list):
            raise ValueError("Unexpected GitHub Issues API response")
        for issue in data:
            if not trusted_issue(issue):
                continue
            match = re.match(r"<!-- AIphaD0ctrine C1 link: ([a-z0-9_:-]+) -->\n", issue["body"])
            if match and match[1] in targets and matches_issue(issue, targets[match[1]]):
                if match[1] in issues:
                    raise ValueError("Ambiguous C1 issue identity")
                issues[match[1]] = issue
        if len(data) < 100:
            break
    else:
        raise ValueError("Incomplete C1 issue history")
    return issues


def issue_body(row: dict, checked_at: str) -> str:
    return "\n".join([
        issue_marker(row["id"]),
        "## C1: repeated public 404/410 requires manual verification",
        "",
        f"Scope: **{row['scope']}** · **{row['name']}** · **{row['platform']}**",
        "",
        f"Registered destination: {row['url']}",
        f"Last HTTP result: {row['http_status']}",
        f"Last check: {checked_at}",
        "",
        "Two distinct C1 checks returned public GET 404 or 410 for this exact URL.",
        "This is **not proof** that the music is removed: availability may vary",
        "by region, identity, bot protection, or distributor behavior.",
        "",
        "Review the destination manually and correct its canonical metadata",
        "only after independently verifying the right replacement.",
        "",
        "**This issue was created by a monitoring workflow. No lyrics or",
        "distribution metadata were edited automatically.**",
    ])


def issue_title(row: dict) -> str:
    return f"[C1] Repeated missing music link — {row['name']} / {row['platform']}"


def matches_issue(issue: object, row: dict) -> bool:
    if not trusted_issue(issue) or issue["state"] != "open" or issue["title"] != issue_title(row):
        return False
    # Reconstruct the original alert for this exact link. Only the original
    # missing status and time may differ from the current observation.
    prior = re.search(r"\nLast HTTP result: (404|410)\nLast check: ([0-9T:+-]+)\n", issue["body"])
    return bool(prior and issue["body"] == issue_body(dict(row, http_status=int(prior[1])), prior[2]))


def sync(report: dict, existing: dict[str, dict], *, repo: str, token: str,
         dry_run: bool) -> list[str]:
    actions: list[str] = []
    for row in report.get("results", []):
        key = row["id"]
        issue = existing.get(key)
        if not matches_issue(issue, row):
            issue = None
        if row.get("confirmed_missing") is True and row.get("status") == "not_found":
            if issue:
                actions.append(f"Already tracked: {key} (#{issue['number']})")
                continue
            actions.append(f"CREATE issue: {key}")
            if not dry_run:
                created = api_request(repo, token, "/issues", method="POST", payload={
                    "title": issue_title(row),
                    "body": issue_body(row, report["checked_at_utc"]),
                })
                if not matches_issue(created, row):
                    raise ValueError("Unexpected C1 issue creation response")
        elif issue and row.get("status") == "reachable":
            actions.append(f"CLOSE recovered issue: {key} (#{issue['number']})")
            if not dry_run:
                route = f"/issues/{issue['number']}"
                fresh = api_request(repo, token, route)
                if (not matches_issue(fresh, row) or fresh["id"] != issue["id"]
                        or fresh["number"] != issue["number"] or fresh["body"] != issue["body"]):
                    raise ValueError("C1 issue changed before recovery")
                api_request(repo, token, route,
                            method="PATCH", payload={"state": "closed", "state_reason": "completed"})
        # Blocked, rate-limited, or transient status never auto-close an issue.
    return actions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=Path("c1-report/link-status.json"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    if report.get("mode") != "live" or report.get("schema_version") != 1:
        raise ValueError("Cannot triage a non-live or unrecognized report")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GH_TOKEN", "")
    if not args.dry_run and (not repo or not token):
        raise ValueError("GITHUB_REPOSITORY and GH_TOKEN are required for changes")
    existing = open_link_issues(repo, token, report["results"]) if token and repo else {}
    actions = sync(report, existing, repo=repo, token=token, dry_run=args.dry_run)
    if not actions:
        actions = ["No issue changes: all confirmed missing links are tracked or absent."]
    print("\n".join(actions))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write("\n### GitHub Issue reconciliation\n\n")
            file.write("\n".join("- " + action for action in actions) + "\n")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, HTTPError, URLError, json.JSONDecodeError) as error:
        print("C1 issue sync failed:", error, file=sys.stderr)
        raise SystemExit(1) from error
