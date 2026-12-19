"""D1 review aid. Read the PR merge locally and emit only fixed labels and counts."""
import json
import os
import subprocess
from collections import Counter
from pathlib import Path

import yaml
from check_repository_security import StrictLoader, contains_secret, writes

SENSITIVE = (".github/", "scripts/", "docs/D", "docs/I3_brave_budget.json",
             "_data/artist_platforms.yml", "requirements-site.txt")
COSTS = {
    "C3 Brave limits and request count": (".github/workflows/c3-", "scripts/brave_",
                                          "scripts/observe_external_signals", "docs/I3_"),
    "C4.2 model calls": (".github/workflows/c4-proposals", "scripts/propose_maintenance"),
}
EFFECTS = {
    "C1 link probes and issues": (".github/workflows/c1-", "scripts/check_release_links", "scripts/sync_c1"),
    "Apple catalog and artist identity": ("scripts/apple_identity", "scripts/observe_external_signals",
                                          "_data/artist_platforms", "scripts/validate_artist_identity"),
    "C4.4 issues and draft PRs": (".github/workflows/c4-loop", "scripts/maintenance_loop",
                                 "scripts/maintenance_change_guard", "scripts/maintenance_handoff",
                                 "scripts/maintenance_reporting", ".github/workflows/c4-human-interface"),
    "Pages deployment": (".github/workflows/site.",),
}


def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.DEVNULL)


def grants(raw):
    """Keep job identities private and compare declared grants per job, including inheritance."""
    if any(isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken)) for t in yaml.scan(raw)):
        raise ValueError
    workflow = yaml.load(raw, Loader=StrictLoader)
    result = set()
    for job, spec in workflow["jobs"].items():
        permissions = spec.get("permissions", workflow["permissions"])
        writes(permissions)  # D1 validates both scope and level against fixed vocabularies.
        result.update((job, scope+" "+level) for scope, level in permissions.items() if level != "none")
        if contains_secret(spec):
            result.add((job, "job referencing secrets"))
    return result


def summarize(pr):
    parents = git("rev-parse", "HEAD^1", "HEAD^2").decode("ascii").splitlines()
    if parents != [pr["base"]["sha"], pr["head"]["sha"]]:
        raise ValueError
    # NUL-delimited paths, with moves reported as delete + add. Read blobs, never follow links.
    fields = git("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-status",
                 "-z", "HEAD^1", "HEAD", "--").decode("utf-8", "surrogateescape").split("\0")[:-1]
    paths, changes = [], Counter()
    for status, path in zip(fields[::2], fields[1::2], strict=True):
        if not path.startswith(SENSITIVE):
            continue
        paths.append(path)
        if path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml")):
            old = set() if status == "A" else grants(git("cat-file", "blob", "HEAD^1:"+path))
            new = set() if status == "D" else grants(git("cat-file", "blob", "HEAD:"+path))
            changes.update("added "+label for _, label in new-old)
            changes.update("removed "+label for _, label in old-new)
    if not paths:
        return ""
    def focus(areas):
        return ", ".join(label for label, prefixes in areas.items() if any(p.startswith(prefixes) for p in paths))
    permissions = ", ".join(f"{n} × {label}" for label, n in sorted(changes.items()))
    return "\n".join([
        "## Carbon review · security impact", "",
        f"{len(paths)} sensitive files changed. Check the PR description against the diff.", "",
        "- **Token grants and jobs referencing secrets** — "+(permissions or "no job-level delta detected"),
        "- **Costs and API calls** — review "+(focus(COSTS) or "provider calls, limits and triggers"),
        "- **External effects** — review "+(focus(EFFECTS) or "outbound data, writes and deployments"),
        "", "Path hints cannot establish actual costs, access or behavior. Review conditions and secret scopes manually.", ""
    ])


def main():
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
        report = summarize(event["pull_request"])
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError, yaml.YAMLError):
        report = ("## Carbon review · comparison unavailable\n\n"
                  "Check permissions, costs, API calls and external effects directly in Files changed.\n")
    if report:
        print(report)
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(report)


if __name__ == "__main__":
    main()
