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
from urllib.request import Request, urlopen

API_ROOT = "https://api.github.com"
MARKER_PREFIX = "<!-- AIphaD0ctrine C1 link: "


def issue_marker(link_id: str) -> str:
    if not re.fullmatch(r"[a-z0-9:-]+", link_id):
        raise ValueError("Invalid link ID")
    return f"{MARKER_PREFIX}{link_id} -->"


def api_request(repo: str, token: str, route: str, *, method: str = "GET",
                payload: dict | None = None) -> object:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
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
    with urlopen(req, timeout=15) as result:
        return json.load(result)


def open_link_issues(repo: str, token: str) -> dict[str, dict]:
    issues: dict[str, dict] = {}
    for page in range(1, 21):
        data = api_request(repo, token, f"/issues?state=open&per_page=100&page={page}")
        if not isinstance(data, list):
            raise ValueError("Unexpected GitHub Issues API response")
        for issue in data:
            if "pull_request" in issue:
                continue
            body = issue.get("body") or ""
            match = re.search(
                r"<!-- AIphaD0ctrine C1 link: ([a-z0-9:-]+) -->", body
            )
            if match:
                issues[match.group(1)] = issue
        if len(data) < 100:
            break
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


def sync(report: dict, existing: dict[str, dict], *, repo: str, token: str,
         dry_run: bool) -> list[str]:
    actions: list[str] = []
    for row in report.get("results", []):
        key = row["id"]
        issue = existing.get(key)
        if row.get("confirmed_missing") and row.get("status") == "not_found":
            if issue:
                actions.append(f"Already tracked: {key} (#{issue['number']})")
                continue
            actions.append(f"CREATE issue: {key}")
            if not dry_run:
                api_request(repo, token, "/issues", method="POST", payload={
                    "title": f"[C1] Repeated missing music link — {row['name']} / {row['platform']}",
                    "body": issue_body(row, report["checked_at_utc"]),
                })
        elif issue and row.get("status") == "reachable":
            actions.append(f"CLOSE recovered issue: {key} (#{issue['number']})")
            if not dry_run:
                api_request(repo, token, f"/issues/{issue['number']}",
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
    existing = open_link_issues(repo, token) if token and repo else {}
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
