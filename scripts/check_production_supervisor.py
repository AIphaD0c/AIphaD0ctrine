#!/usr/bin/env python3
"""Exercise the actual production admission gate without starting a backend."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AIphaD0m/src"))
from aiphad0m import production_supervisor as supervisor
from aiphad0m import production_verifier as verifier
from governance_policy import load_policy


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path, required=True)
    args = parser.parse_args()
    policy = load_policy(ROOT / ".github/policy/constitution.json")
    config = verifier.p._object(
        verifier.owner_record(args.config_dir, "verifier.json"),
        verifier.MAX_TRUST_BYTES, {"schema_version", "key_id_sha256", "stop_directory"},
    )
    verifier.p._version(config["schema_version"])
    trust = verifier.TrustStore(args.config_dir.parent / "Trust", config["key_id_sha256"])
    trust.public_key()
    gate = supervisor.ProductionSupervisor(
        stop_directory=config["stop_directory"], state_path=args.config_dir / "state",
        policy=policy, context=None,
    )
    try:
        gate.run_stage(None, None, expected_stage="E4",
                       predecessor_receipt_sha256=None, cycle_deadline=None)
    except supervisor.SupervisorError as exc:
        print(json.dumps({"dispatch": "denied", "reason": str(exc), "backend_started": False,
                          "carbon_public_key": "verified"}))
    else:
        raise SystemExit("Unexpected dispatch result")


if __name__ == "__main__":
    main()
