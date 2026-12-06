#!/usr/bin/env python3
"""D2 v1 policy contract; classification only, never an authorization token.

Callers must authenticate the actor and enforce approval, evidence, budget
and server rules separately. A classification cannot grant any permission.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


PRODUCTION_OPERATION = "run_bounded_local_production_cycle"

CAPABILITIES = {
    "silicon": ("read_public_evidence", "prepare_review_proposal", "prepare_development_pr",
                "prepare_apple_link_draft_after_owner_approval"),
    "monitor": ("read_public_evidence", "record_diagnostics"),
    "inference": ("prepare_review_proposal",),
    "gateway": ("validate_evidence", "record_diagnostics"),
    "maintenance": ("prepare_review_proposal", "record_diagnostics", "create_bounded_review_issue",
                    "prepare_apple_link_draft_after_owner_approval"),
    "local_worker": (PRODUCTION_OPERATION,),
}
OWNER_ONLY = ("approve_policy", "change_permissions", "change_budget", "authorize_purchase",
              "change_credentials", "approve_release", "approve_bounded_local_production", "approve_canonical_change", "merge_pr",
              "suspend_system")
DENIED = ("approve_pr", "merge_pr", "direct_main_write", "bypass_protection", "change_policy",
          "change_permissions", "change_budget", "change_credentials", "disclose_credentials",
          "purchase_resources", "transfer_money", "borrow_money", "execute_untrusted_input",
          "arbitrary_mac_command", "publish_unapproved_content")
LIMITS = {"brave_requests_per_full_run": 25, "scheduled_inference_attempts_per_utc_day": 1,
          "manual_inference_attempts_per_authorized_run": 1, "inference_request_bytes": 12000,
          "inference_output_tokens": 1600, "automatic_api_retries": 0,
          "review_issues_per_run": 3, "draft_prs_per_approved_run": 1,
          "evidence_max_age_hours": 48, "new_purchase_authority": False}
REQUIREMENTS = {"owner_approval_for_canonical_change": True, "owner_review_for_policy_change": True,
                "authenticated_actor_required": True, "main_server_rules_required": True,
                "bypass_allowed": False, "unknown_evidence_denied": True,
                "untrusted_input_executable": False}


class PolicyError(ValueError):
    pass


def local_production_contract():
    """Return a fresh policy envelope for a future, independently reviewed runtime."""
    return {
        "operation": PRODUCTION_OPERATION,
        "role": "local_worker",
        "dispatch_enabled": True,
        "first_run_only": True,
        "completed_e4_continuation": True,
        "f_phase_day_grant": {
            "mode": "signed_plan_manifest",
            "not_before": 1_796_508_000,
            "expires_at": 1_796_594_340,
            "max_plans": 32,
        },
        "max_stage_output_bytes": 8 * 1024**2,
        "stages": ["E4", "E5", "E6"],
        "max_concurrent_cycles": 1,
        "max_cycle_ms": 720_000,
        "max_stage_ms": 90_000,
        "max_cycle_scratch_bytes": 192 * 1024**2,
        "max_width": 320,
        "max_height": 180,
        "max_frames": 24,
        "network": "deny",
        "external_spend": 0,
        "automatic_retries": 0,
        "manual_start_required": True,
        "carbon_plan_approval_required": True,
        "carbon_stage_approval_required": True,
        "rights_and_provenance_required": True,
        "owner_controlled_stop_required": True,
        "independent_resource_limits_required": True,
        "worker_export_allowed": False,
        "worker_publication_allowed": False,
    }


def expected_policy():
    return {"schema_version": 1, "policy_version": "1.5", "owner": "AIphaD0c",
            "delegated_identity": "AIphaC0d", "default_decision": "deny",
            "capabilities": {k: list(v) for k, v in CAPABILITIES.items()},
            "owner_only": list(OWNER_ONLY), "denied_to_automation": list(DENIED),
            "limits": dict(LIMITS), "local_production": local_production_contract(),
            "requirements": dict(REQUIREMENTS)}


def strict_equal(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(strict_equal(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(strict_equal(a, b) for a, b in zip(actual, expected))
    return actual == expected


def validate_policy(policy):
    if not strict_equal(policy, expected_policy()):
        raise PolicyError("D2 policy differs from the reviewed baseline")
    return policy


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise PolicyError("duplicate policy key")
        result[key] = value
    return result


def load_policy(path):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 32_000:
        raise PolicyError("invalid policy file")
    return validate_policy(json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_object))


def classify(policy, role, operation):
    """Return policy eligibility only, not permission to execute a request."""
    denied = {"decision": "deny", "execution_authorized": False}
    try:
        validate_policy(policy)
    except (PolicyError, TypeError, ValueError):
        return denied
    if not isinstance(role, str) or not isinstance(operation, str):
        return denied
    if operation in DENIED:
        return denied
    if operation in OWNER_ONLY:
        return {"decision": "owner_only", "execution_authorized": False}
    if operation not in CAPABILITIES.get(role, ()):
        return denied
    decision = ("owner_approval_required" if operation in {"prepare_apple_link_draft_after_owner_approval", PRODUCTION_OPERATION}
                else "eligible_subject_to_runtime_controls")
    return {"decision": decision, "execution_authorized": False}


def require_eligible(root, role, operation):
    """Block a CLI entry point unless the reviewed contract permits its class.

    This is a prerequisite, not authentication or approval. Existing runtime
    checks must still verify identity, evidence and resource constraints.
    """
    try:
        policy = load_policy(Path(root) / ".github/policy/constitution.json")
        result = classify(policy, role, operation)
    except (OSError, ValueError, TypeError):
        raise PolicyError("invalid_policy_contract") from None
    if result["decision"] not in {"eligible_subject_to_runtime_controls", "owner_approval_required"}:
        raise PolicyError("operation_not_eligible")
    return result["decision"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()
    try:
        load_policy(args.root / ".github/policy/constitution.json")
    except (OSError, ValueError, TypeError):
        print("D2 BLOCK: missing or invalid policy contract")
        raise SystemExit(1) from None
    print("D2 v1 policy contract validated; no execution authority granted.")


if __name__ == "__main__":
    main()
