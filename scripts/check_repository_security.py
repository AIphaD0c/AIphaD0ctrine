#!/usr/bin/env python3
"""D1 repository policy: deterministic checks, not a substitute for server rules."""
from __future__ import annotations

import argparse
import re
import subprocess
from pathlib import Path

import yaml

from carbon_authority import carbon_owns_all


class StrictLoader(yaml.BaseLoader):
    pass


def strict_mapping(loader, node):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if not isinstance(key, str) or key in result:
            raise ValueError("duplicate or non-scalar YAML key")
        result[key] = loader.construct_object(value_node)
    return result


StrictLoader.add_constructor("tag:yaml.org,2002:map", strict_mapping)

PIN = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*@[a-f0-9]{40}\Z")
MAIN = "github.ref == 'refs/heads/main' && github.event_name != 'pull_request'"
OWNER = ("github.ref == 'refs/heads/main' && github.event_name == 'workflow_dispatch'"
         " && inputs.approve_pr && github.actor == 'AIphaD0c' && github.run_attempt == 1")
UPSTREAM = ("github.event_name != 'workflow_run' || "
            "(github.event.workflow_run.head_repository.full_name == github.repository && "
            "github.event.workflow_run.head_branch == 'main' && github.event.workflow_run.event != 'pull_request')")
C44_WRITER = ("c4-loop.yml", "prepare-branch")
HANDOFF_DIR = "${{ runner.temp }}/c44-handoff"
WRITE_JOBS = {
    ("site.yml", "deploy"): {"pages", "id-token"},
    ("c1-link-monitor.yml", "monitor"): {"issues"},
    ("c4-loop.yml", "issues"): {"issues"},
    C44_WRITER: {"contents"},
    ("codeql.yml", "codeql"): {"security-events"},
}
I3_KEY_EXPRESSION = "${{ steps.budget.outputs.reserved == 'true' && steps.reservation.outputs.artifact-id != '' && secrets.BRAVE_SEARCH_API_KEY || '' }}"
I3_RECEIPT_EXPRESSION = "${{ steps.reservation.outputs.artifact-id }}"
I3_GH_EXPRESSION = "${{ github.token }}"
SECRET_JOBS = {
    ("c3-external-signals.yml", "observe"): "BRAVE_SEARCH_API_KEY",
    ("c4-proposals.yml", "propose"): "OPENAI_API_KEY",
}
# D3 adds an independent cooperative stop precondition to existing operations.
D3_ENVIRONMENT = "d3-automation"
D3_LIVE_IF = ("github.run_attempt == 1 && (github.event_name == 'schedule' || "
              "(github.event_name == 'workflow_dispatch' && inputs.live && github.actor == 'AIphaD0c'))")
D3_TARGETS = {
    ("c1-link-monitor.yml", "monitor"): "python scripts/sync_c1_issues.py --report c1-report/link-status.json",
    ("c3-external-signals.yml", "observe"): "python scripts/observe_external_signals.py --previous c3-previous.json --output c3-report",
    ("c4-proposals.yml", "propose"): "python scripts/propose_maintenance.py --live",
    ("c4-loop.yml", "issues"): "python scripts/maintenance_loop.py issues",
    ("c4-loop.yml", "preflight"): "python scripts/maintenance_loop.py stage",
    C44_WRITER: "python scripts/maintenance_loop.py publish",
}
# Keep read authority as narrow as write authority. All other jobs are
# limited to reading repository contents unless separately reviewed.
EXTRA_READS = {
    **{key: {"actions"} for key in D3_TARGETS},
    ("c4-maintenance.yml", "diagnose"): {"actions"},
    ("c4-security.yml", "gateway"): {"actions"},
    ("c4-loop.yml", "plan"): {"actions"},
    ("c4-loop.yml", "feedback"): {"actions", "pull-requests"},
    ("c4-loop.yml", "preflight"): {"actions", "pages"},
    ("c4-human-interface.yml", "report"): {"actions", "pull-requests"},
    ("codeql.yml", "codeql"): {"actions"},
    ("site.yml", "build"): {"pages"},
}
D3_NEEDS = {
    ("c4-loop.yml", "issues"): "plan",
    ("c4-loop.yml", "preflight"): "plan",
    C44_WRITER: "preflight",
}


def d3_gate(key):
    step = {"name": "D3 continuity stop gate",
            "env": {"D3_AUTOMATION_ENABLE": "${{ secrets.D3_AUTOMATION_ENABLE }}"},
            "run": "python scripts/continuity_guard.py"}
    if key == ("c4-proposals.yml", "propose"):
        step["if"] = D3_LIVE_IF
    return step


def d3_guard_valid(key, spec, steps):
    condition = OWNER if key in {("c4-loop.yml", "preflight"), C44_WRITER} else MAIN
    if (spec.get("environment") != D3_ENVIRONMENT or spec.get("if") != condition
            or spec.get("needs") != D3_NEEDS.get(key, "validate")
            or spec.get("continue-on-error", "false") != "false"
            or any(field in spec for field in ("strategy", "defaults", "container"))):
        return False
    target = D3_TARGETS[key]
    indices = [i for i, step in enumerate(steps)
               if isinstance(step, dict) and step.get("run") == target]
    gates = [i for i, step in enumerate(steps) if step == d3_gate(key)]
    if len(indices) != 1 or len(gates) != 1 or gates[0] != indices[0] - 1:
        return False
    operation = steps[indices[0]]
    return (operation.get("if") == d3_gate(key).get("if")
            and operation.get("continue-on-error", "false") == "false"
            and "shell" not in operation and "working-directory" not in operation)


def c44_handoff_valid(workflow, steps):
    """Only a successful, owner-bound writer can attest to the prepared branch."""
    approve = workflow["on"]["workflow_dispatch"]["inputs"]["approve_pr"]
    if (approve.get("type") != "boolean" or approve.get("default") != "false"
            or approve.get("required") != "true" or len(steps) < 2):
        return False
    writer, upload = steps[-2:]
    return (writer.get("run") == D3_TARGETS[C44_WRITER]
            and writer.get("env") == {
                "GH_TOKEN": "${{ github.token }}",
                "C44_APPROVE": "${{ inputs.approve_pr }}",
                "C44_GATE_RUN": "${{ inputs.gate_run }}",
                "C44_BASE": "${{ inputs.base_commit }}",
                "C44_CANDIDATE": "${{ inputs.candidate_id }}",
                "C44_PREFLIGHT_SHA": "${{ needs.preflight.outputs.candidate_sha }}",
                "C44_HANDOFF_DIR": HANDOFF_DIR}
            and upload == {"name": "Retain verified branch handoff for AIphaC0d",
                           "if": "success()",
                           "uses": "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
                           "with": {"name": "c44-branch-handoff",
                                    "path": HANDOFF_DIR + "/handoff.json",
                                    "if-no-files-found": "error", "retention-days": "2"}})


def verified_history(steps, source):
    """Keep the verified baseline reader directly before the consumer or I3 preflight."""
    target = ("python scripts/check_release_links.py --previous c1-previous.json --output c1-report"
              if source == "c1" else "python scripts/brave_budget.py")
    indices = [i for i, step in enumerate(steps) if isinstance(step, dict) and step.get("run") == target]
    return (len(indices) == 1 and indices[0] > 0
            and steps[indices[0]-1] == {"name": "Recover verified previous report",
                                        "env": {"GH_TOKEN": I3_GH_EXPRESSION},
                                        "run": "python scripts/collect_maintenance_evidence.py --previous " + source})


def i3_guard_valid(workflow, spec, steps):
    """I3 narrows the existing C3 secret scope; no new write authority."""
    if spec.get("if") != MAIN or workflow.get("concurrency") != {
            "group": "c3-external-signals-" + "$" + "{{ github.ref }}",
            "cancel-in-progress": "false"}:
        return False
    target = D3_TARGETS[("c3-external-signals.yml", "observe")]
    indices = [i for i, step in enumerate(steps)
               if isinstance(step, dict) and step.get("run") == target]
    if len(indices) != 1 or indices[0] < 3:
        return False
    i = indices[0]
    prepare, retain, gate, collect = steps[i-3:i+1]
    return (prepare == {"name": "Prepare Brave budget reservation", "id": "budget",
                       "env": {"GH_TOKEN": I3_GH_EXPRESSION},
                       "run": "python scripts/brave_budget.py"}
            and retain == {"name": "Retain Brave reservation before requests",
                           "id": "reservation", "if": "steps.budget.outputs.reserved == 'true'",
                           "continue-on-error": "true",
                           "uses": "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9",
                           "with": {"name": "c3-brave-reservation-${{ github.run_id }}",
                                    "path": "c3-budget/reservation.json",
                                    "if-no-files-found": "error", "retention-days": "35"}}
            and gate == d3_gate(("c3-external-signals.yml", "observe"))
            and collect == {"name": "Collect source observations", "run": target,
                            "env": {"GH_TOKEN": I3_GH_EXPRESSION,
                                    "I3_RESERVATION_ARTIFACT_ID": I3_RECEIPT_EXPRESSION,
                                    "BRAVE_SEARCH_API_KEY": I3_KEY_EXPRESSION}})


SENSITIVE_NAMES = re.compile(
    r"(?:^|/)(?:\.env(?:\.[^/]+)?|\.netrc|id_(?:rsa|ed25519|ecdsa|dsa)|"
    r"credentials\.json|service-account\.json|[^/]+\.(?:pem|p12|pfx|key))$", re.I)
REPORT_DIRS = {"c1-report", "c1-offline", "c2-report", "c3-report", "c3-offline", "c3-budget",
               "c4-input", "c4-report", "c42-input", "c42-report", "c43-input", "c43-report",
               "c44-report", "c44-handoff", "c45-report", "d1-report"}
SECRET_PATTERNS = (
    re.compile(rb"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----"),
    re.compile(rb"(?<![A-Za-z0-9_-])(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,}|sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,})(?![A-Za-z0-9_-])"),
    re.compile(rb"(?<![A-Z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Z0-9])"),
)
ALLOWED_EVENTS = {"push", "pull_request", "schedule", "workflow_dispatch", "workflow_run"}
SCOPES = {"actions", "attestations", "checks", "contents", "deployments", "discussions",
          "id-token", "issues", "models", "packages", "pages", "pull-requests",
          "security-events", "statuses", "artifact-metadata"}


def codeql_comparison_valid(workflow):
    """Keep the same three scan identities on main and pull requests."""
    events = workflow.get("on", {})
    job = workflow["jobs"].get("codeql", {})
    strategy = job.get("strategy", {})
    matrix = strategy.get("matrix", {})
    language = "${{ matrix.language }}"
    if (events.get("push") != {"branches": ["main"]}
            or events.get("pull_request") not in ("", {})
            or job.get("name") != "CodeQL (" + language + ")"
            or strategy.get("fail-fast") != "false"
            or set(matrix) != {"language"}
            or not isinstance(matrix["language"], list)
            or sorted(matrix["language"]) != ["actions", "javascript-typescript", "python"]):
        return False
    steps = [step for step in job.get("steps", [])
             if step.get("uses", "").startswith("github/codeql-action/")]
    if [step["uses"].partition("@")[0] for step in steps] != [
            "github/codeql-action/init", "github/codeql-action/analyze"]:
        return False
    if any("if" in item or item.get("continue-on-error", "false") != "false"
           for item in (job, *steps)):
        return False
    init, analyze = (step.get("with", {}) for step in steps)
    return (init.get("languages") == language and init.get("queries") == "security-extended"
            and set(analyze) <= {"category", "upload"}
            and analyze.get("category") == "/language:" + language
            and analyze.get("upload", "always") == "always")


def writes(permissions):
    if not isinstance(permissions, dict):
        raise ValueError("permissions must be an explicit mapping")
    if any(key not in SCOPES or val not in {"read", "write", "none"}
           for key, val in permissions.items()):
        raise ValueError("unknown permission or level")
    return {key for key, val in permissions.items() if val == "write"}


def contains_secret(value):
    if isinstance(value, dict):
        return any(contains_secret(k) or contains_secret(v) for k, v in value.items())
    if isinstance(value, list):
        return any(contains_secret(v) for v in value)
    return isinstance(value, str) and bool(re.search(r"\$\{\{[^}]*\bsecrets\b", value, re.I | re.S))


def inspect_workflow(path, raw):
    findings = []
    def add(rule, job="workflow"):
        findings.append((rule, path, job))
    try:
        # Alias expansion and duplicate keys are disallowed by design.
        if any(isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken)) for t in yaml.scan(raw)):
            raise ValueError("YAML aliases are not allowed")
        workflow = yaml.load(raw, Loader=StrictLoader)
        if not isinstance(workflow, dict) or not isinstance(workflow.get("jobs"), dict):
            raise ValueError("invalid workflow")
        events = workflow.get("on")
        event_names = set(events if isinstance(events, (dict, list)) else [events])
        if not event_names or not event_names <= ALLOWED_EVENTS:
            add("unsupported_event")
        if "workflow_run" in event_names:
            trigger = events.get("workflow_run") if isinstance(events, dict) else None
            if (not isinstance(trigger, dict) or trigger.get("branches") != ["main"]
                    or trigger.get("types") != ["completed"]):
                add("unsafe_workflow_run_trigger")
            if workflow["jobs"].get("validate", {}).get("if") != UPSTREAM:
                add("missing_upstream_repository_guard")
        inherited = workflow.get("permissions")
        if writes(inherited):
            add("workflow_level_write")
        filename = Path(path).name
        if filename == "codeql.yml" and not codeql_comparison_valid(workflow):
            add("codeql_comparison_contract", "codeql")
        defaults = {"contents", "pages"} if filename == "site.yml" else {"contents"}
        if any(v == "read" and k not in defaults for k, v in inherited.items()):
            add("unexpected_workflow_read_permissions")
        if contains_secret({k: v for k, v in workflow.items() if k != "jobs"}):
            add("workflow_level_secret")
        for expected_file, expected_job in D3_TARGETS:
            if expected_file == filename and expected_job not in workflow["jobs"]:
                add("missing_d3_job", expected_job)
        for job, spec in workflow["jobs"].items():
            if not isinstance(spec, dict):
                add("invalid_job", job)
                continue
            key = (filename, job)
            allowed = WRITE_JOBS.get(key, set())
            effective = spec.get("permissions", inherited)
            actual = writes(effective)
            reads = {scope for scope, level in effective.items() if level == "read"}
            if not reads <= {"contents"} | EXTRA_READS.get(key, set()):
                add("unexpected_read_permissions", job)
            if actual != allowed:
                add("unexpected_write_permissions", job)
            if actual:
                expected = (OWNER if key == C44_WRITER
                            else "github.ref == 'refs/heads/main' && needs.build.outputs.pages_source == 'workflow'"
                            if (filename, job) == ("site.yml", "deploy")
                            else MAIN if filename != "codeql.yml" else None)
                if expected and spec.get("if") != expected:
                    add("missing_privileged_job_guard", job)
            if spec.get("runs-on") != "ubuntu-latest":
                add("unexpected_runner", job)
            if not str(spec.get("timeout-minutes", "")).isdigit() or not 1 <= int(spec["timeout-minutes"]) <= 30:
                add("missing_or_excessive_timeout", job)
            if contains_secret({k: v for k, v in spec.items() if k != "steps"}):
                add("job_level_secret", job)
            steps = spec.get("steps")
            if not isinstance(steps, list):
                add("unsupported_job_type", job)
                continue
            if key == ("c4-loop.yml", "plan") and (spec.get("needs") != "validate" or spec.get("if") != MAIN):
                add("missing_d3_plan_dependency", job)
            if key in D3_TARGETS and ("defaults" in workflow or not d3_guard_valid(key, spec, steps)):
                add("missing_or_unsafe_d3_guard", job)
            if key == C44_WRITER and not c44_handoff_valid(workflow, steps):
                add("missing_or_unsafe_c44_handoff", job)
            if key in {("c1-link-monitor.yml", "monitor"), ("c3-external-signals.yml", "observe")}:
                if not verified_history(steps, filename[:2]):
                    add("missing_verified_history", job)
            if key == ("c3-external-signals.yml", "observe") and not i3_guard_valid(workflow, spec, steps):
                add("missing_or_unsafe_i3_reservation_guard", job)
            for step in steps:
                if not isinstance(step, dict):
                    add("invalid_step", job)
                    continue
                if (filename == "c4-loop.yml" and step.get("with", {}).get("name") == "c44-branch-handoff"
                        and (key != C44_WRITER or step is not steps[-1])):
                    add("misplaced_c44_handoff", job)
                uses = step.get("uses")
                if uses is not None:
                    if not isinstance(uses, str) or not PIN.fullmatch(uses):
                        add("unpinned_or_unsupported_action", job)
                    elif uses.startswith("actions/checkout@"):
                        cfg = step.get("with", {})
                        if (not isinstance(cfg, dict) or cfg.get("persist-credentials") != "false"
                                or any(k in cfg for k in ("ref", "repository", "token", "ssh-key"))):
                            add("unsafe_checkout", job)
                command = step.get("run", "")
                if not isinstance(command, str) or "${{" in command:
                    add("inline_expression_in_shell", job)
                elif any(target in command and (key != owner or command != target)
                         for owner, target in D3_TARGETS.items()):
                    add("misplaced_d3_operation", job)
                if contains_secret(step) and not (key in D3_TARGETS and step == d3_gate(key)):
                    expected = SECRET_JOBS.get(key)
                    env = step.get("env", {})
                    other = {k: v for k, v in step.items() if k != "env"}
                    expected_expression = (I3_KEY_EXPRESSION if key == ("c3-external-signals.yml", "observe")
                                           else "${{ secrets." + expected + " }}" if expected else None)
                    if (not expected or spec.get("if") != MAIN or not isinstance(env, dict)
                            or env.get(expected) != expected_expression
                            or command != D3_TARGETS[key]
                            or contains_secret(other)
                            or contains_secret({k:v for k,v in env.items() if k != expected})):
                        add("unexpected_secret_scope", job)
    except (ValueError, TypeError, KeyError, AttributeError, yaml.YAMLError):
        add("invalid_workflow_yaml_or_contract")
    return findings


def tracked_paths(root):
    data = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True,
                          check=True, timeout=30).stdout
    return [p.decode("utf-8") for p in data.split(b"\0") if p]


def inspect_repository(root):
    findings = []
    if not carbon_owns_all(root):
        findings.append(("carbon_codeowners_required", ".github/CODEOWNERS", "repository"))
    files = sorted((root / ".github/workflows").glob("*.y*ml"))
    if not files:
        findings.append(("no_workflows", ".github/workflows", "repository"))
    present = {path.name for path in files if path.is_file() and not path.is_symlink()}
    if "codeql.yml" not in present:
        findings.append(("missing_codeql_workflow", ".github/workflows/codeql.yml", "repository"))
    for missing in sorted({filename for filename, _ in D3_TARGETS} - present):
        findings.append(("missing_d3_workflow", ".github/workflows/" + missing, "repository"))
    for path in files:
        if path.name not in present:
            findings.append(("invalid_workflow_file", path.relative_to(root).as_posix(), "repository"))
            continue
        findings += inspect_workflow(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8"))
    for name in tracked_paths(root):
        path = root / name
        parts = Path(name).parts
        if SENSITIVE_NAMES.search(name) and not name.endswith(".env.example"):
            findings.append(("sensitive_filename", name, "repository"))
        if any(part in REPORT_DIRS for part in parts) or re.fullmatch(r"c[134][a-z0-9-]*-previous\.(json|zip)", path.name):
            findings.append(("tracked_local_evidence", name, "repository"))
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        data = path.read_bytes()
        if b"\0" in data:
            continue  # binary/archive content is not inspected by this limited check
        if any(pattern.search(data) for pattern in SECRET_PATTERNS):
            findings.append(("possible_credential", name, "repository"))
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    findings = inspect_repository(args.root.resolve())
    if findings:
        for rule, path, job in findings:
            # Print only fixed finding class and repository path, never matched text.
            print(f"D1 BLOCK: {rule} — {path!r} ({job!r})")
        raise SystemExit(1)
    print("D1 policy passed: workflow boundaries and limited tracked-file checks.")
    print("Server rules, historical secrets, binary archives and dependencies require separate controls.")


if __name__ == "__main__":
    main()
