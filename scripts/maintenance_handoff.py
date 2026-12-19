"""K7.4 read-only verification of the branch prepared by Carbon's C4.4 dispatch."""
import json
from datetime import timedelta

import governance_policy
import maintenance_loop as loop
from carbon_authority import OWNER, OWNER_ID, carbon_owns_all
from collect_maintenance_evidence import artifact_bytes, trusted_run


def dispatch_receipt(run, now):
    """Distinguish a plan-only dispatch from a missing or invalid writer receipt."""
    if run["event"] != "workflow_dispatch":
        return None
    jobs = loop.gh(f"/actions/runs/{run['id']}/jobs?per_page=100")
    if jobs["total_count"] != len(jobs["jobs"]):
        raise ValueError("incomplete dispatch")
    results = []
    for name in ("preflight", "prepare-branch"):
        job, = [j for j in jobs["jobs"] if j["name"] == name]
        if (job["run_id"] != run["id"] or job["run_attempt"] != run["run_attempt"]
                or job["head_sha"] != run["head_sha"] or job["status"] != "completed"):
            raise ValueError("wrong dispatch job")
        results.append(job["conclusion"])
    if results == ["skipped", "skipped"]:
        return None
    if (results != ["success", "success"] or run["run_attempt"] != 1
            or not timedelta(0) <= now-loop.timestamp(run["created_at"]) <= timedelta(hours=48)
            or any(run[key]["login"] != OWNER or run[key]["id"] != int(OWNER_ID)
                   for key in ("actor", "triggering_actor"))):
        raise ValueError("unverified dispatch")
    receipt = json.loads(artifact_bytes(loop.REPO, run, "c44-branch-handoff", "handoff.json"))
    if not isinstance(receipt, dict):
        raise ValueError("invalid handoff")
    return receipt


def draft_request(candidate, commit, run_id):
    """Build the connector fields from recomputed data only. Preserve C4.4 feedback."""
    op = candidate["operation"]
    slug = loop.guard.PATH.fullmatch(op["path"]).group(1)
    key = loop.digest(op["new_url"].encode("ascii"))
    cid = candidate["candidate_id"]
    body = (f"<!-- C44:{cid}:{slug}:{key} -->\n"
            f"Prepared by [C4.4](https://github.com/{loop.REPO}/actions/runs/{run_id}) "
            f"for Carbon review. Gate `{candidate['gate_run_id']}`, candidate `{cid}`.\n\n"
            f"Change only `{loop.FIELD}` in `{op['path']}` to {op['new_url']} "
            f"for Apple artist `{candidate['apple_artist_id']}`.\n\n"
            f"Base `{candidate['base_commit']}`. Prepared commit `{commit}`. "
            "Carbon must verify the release, diff and required checks before merging.")
    return {"repository_full_name": loop.REPO, "base": "main", "head": loop.BRANCH_PREFIX+cid,
            "draft": True, "title": "[C4.4] Review Apple Music link: "+slug, "body": body}


def annotate(root, queue, plan, run_id, now):
    """An existing ref never grants permission. Never search older runs for a receipt."""
    run = loop.gate.ready_run(loop.REPO, "c4-loop.yml", {"push", "workflow_dispatch", "workflow_run", "schedule"})
    if (run["id"] != run_id or run["head_sha"] != plan["base_commit"]
            or not trusted_run(loop.REPO, run, "c44-maintenance-plan", "maintenance-plan.json")):
        raise ValueError("superseded plan")
    receipt = dispatch_receipt(run, now)
    loop.current_gate(plan["gate_run_id"], plan["base_commit"])
    refs = loop.gh("/git/matching-refs/heads/"+loop.BRANCH_PREFIX)
    if not isinstance(refs, list) or len({ref["ref"] for ref in refs}) != len(refs):
        raise ValueError("invalid branch listing")
    tips = {}
    for ref in refs:
        if ref["object"]["type"] != "commit" or not loop.SHA.fullmatch(ref["object"]["sha"]):
            raise ValueError("invalid branch tip")
        tips[ref["ref"]] = ref["object"]["sha"]
    matched = False
    for row, candidate in zip(queue, plan["candidates"], strict=True):
        branch = loop.BRANCH_PREFIX+candidate["candidate_id"]
        commit = tips.get("refs/heads/"+branch)
        if row["state"] != "awaiting_owner_approval" or commit is not None:
            row.pop("approval_url", None)
        if commit is None:
            continue
        if row["state"] == "awaiting_owner_approval":
            row["state"] = "branch_review_required"
        if not governance_policy.strict_equal(receipt, loop.branch_receipt(candidate, commit, run_id)):
            continue
        if matched or not carbon_owns_all(root):
            raise ValueError("ambiguous handoff or missing owner")
        matched = True
        if row["state"] != "branch_review_required":
            continue
        governance_policy.require_eligible(root, "silicon", "prepare_apple_link_draft_after_owner_approval")
        # A renamed or removed marker must not allow a second PR for this branch.
        if loop.gh(f"/pulls?state=all&head={OWNER}:{branch}&per_page=1") != []:
            continue
        loop.verify_branch(candidate, commit)
        loop.current_main(plan["base_commit"])
        row.update(state="awaiting_aiphac0d_draft", dispatch_run_id=run_id, prepared_commit=commit,
                   draft_request=draft_request(candidate, commit, run_id))
    if receipt is not None and not matched:
        raise ValueError("handoff does not match the current plan and branch")
