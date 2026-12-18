"""J7: three read-only origin requests on the scheduled C1 main run."""
from __future__ import annotations

import http.client
import re
import ssl
from datetime import datetime, timezone
from urllib.parse import urlsplit

from carbon_authority import first_main_attempt
from origin_validation import ERROR_CODES, validate
from validate_artist_identity import HOME

HOST = urlsplit(HOME).hostname
PATHS = {"robots": "/robots.txt", "main": urlsplit(HOME).path + "sitemap.xml",
         "video": urlsplit(HOME).path + "video-sitemap.xml"}
MAX_BYTES = 2 * 1024 * 1024
NETWORK_ERRORS = {"timeout", "tls", "network", "type", "encoding", "oversize", "truncated"}


def fetch(name):
    """One direct GET. No redirects, retries, provider credentials or discovered URLs."""
    limit = 500 * 1024 if name == "robots" else MAX_BYTES
    mime = {"text/plain"} if name == "robots" else {"application/xml", "text/xml"}
    status = None
    connection = http.client.HTTPSConnection(HOST, timeout=10)
    try:
        connection.request("GET", PATHS[name], headers={
            "User-Agent": "AIphaD0ctrine-J7/1.0", "Accept-Encoding": "identity",
        })
        with connection.getresponse() as response:
            status = response.status
            if status != 200:
                return status, None, f"http_{status}"
            if response.getheader("Content-Type", "").partition(";")[0].strip().lower() not in mime:
                return status, None, "type"
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                return status, None, "encoding"
            size = response.length
            if size is not None and size > limit:
                return status, None, "oversize"
            body = response.read(limit + 1)
            if len(body) > limit:
                return status, None, "oversize"
            if size is not None and len(body) != size:
                return status, None, "truncated"
            return status, body, None
    except TimeoutError:
        return status, None, "timeout"
    except ssl.SSLError:
        return status, None, "tls"
    except (OSError, http.client.HTTPException):
        return status, None, "network"
    finally:
        connection.close()


def _known(code):
    if not isinstance(code, str):
        return False
    target, _, reason = code.partition(":")
    if target not in PATHS:
        return False
    if reason in NETWORK_ERRORS or re.fullmatch(r"http_[1-9][0-9]{2}", reason):
        return True
    return re.sub(r":[0-9a-f]{12}$", "", code) in ERROR_CODES


def _baseline(previous):
    # C1 restores only a verified predecessor. Carry codes, never a purported
    # current measurement, across intervening push/dispatch runs.
    codes = (previous or {}).get("j7_last_errors")
    if (isinstance(codes, list) and len(codes) <= 32 and all(map(_known, codes))
            and codes == sorted(set(codes))):
        return codes
    return None


def attach(report, previous, root, env):
    """Extend the live report without changing C1 link counts or issue eligibility."""
    prior = _baseline(previous)
    if not (first_main_attempt(env) and env.get("GITHUB_EVENT_NAME") == "schedule"
            and env.get("GITHUB_WORKFLOW_REF") ==
            "AIphaD0c/AIphaD0ctrine/.github/workflows/c1-link-monitor.yml@refs/heads/main"):
        if prior is not None:
            report["j7_last_errors"] = prior
        return

    documents, statuses, failures = {}, {}, []
    for name in PATHS:
        statuses[name], data, error = fetch(name)
        if error:
            failures.append(name + ":" + error)
        else:
            documents[name] = data
    counts, findings = validate(root, documents)
    errors = sorted(set(failures + findings))
    report["j7_last_errors"] = errors
    report["j7_origin"] = {
        "version": 1, "run_id": int(env["GITHUB_RUN_ID"]), "sha": env["GITHUB_SHA"],
        "checked_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "http": statuses, "urls": counts, "errors": errors,
        "baseline": prior is not None, "added": sorted(set(errors).difference(prior or [])),
    }


def summary(sample):
    lines = ["", "## J7 — public origin", "",
             "Direct GETs only. This does not measure Google indexing.", ""]
    for name, path in PATHS.items():
        status = sample["http"][name]
        count = sample["urls"].get(name)
        suffix = "" if count is None else f", {count} distinct URLs"
        lines.append(f"- `{path}`: HTTP {status or 'unavailable'}{suffix}")
    lines.append("- Findings: " + (", ".join(sample["errors"]) or "none"))
    label = "New or changed" if sample["baseline"] else "First observation without baseline"
    lines.append(f"- {label}: " + (", ".join(sample["added"]) or "none"))
    return "\n".join(lines) + "\n"
