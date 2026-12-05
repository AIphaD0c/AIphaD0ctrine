#!/usr/bin/env python3
"""Check the read-only installation of the local F7 production verifier."""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "AIphaD0m/src"))
from aiphad0m import production_verifier as verifier

from governance_policy import classify, load_policy

CONFIG_FIELDS = {"schema_version", "key_id_sha256", "stop_directory"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path, required=True)
    args = parser.parse_args()
    policy = load_policy(ROOT / ".github/policy/constitution.json")
    config = verifier.p._object(
        verifier.owner_record(args.config_dir, "verifier.json"),
        verifier.MAX_TRUST_BYTES, CONFIG_FIELDS,
    )
    verifier.p._version(config["schema_version"])
    trust = verifier.TrustStore(args.config_dir.parent / "Trust", config["key_id_sha256"])
    trust.public_key()

    def status(check):
        try:
            return check()
        except verifier.p.ProtocolError as exc:
            return str(exc)

    def verify_stop():
        value = verifier.p._object(verifier.owner_record(Path(config["stop_directory"]), "control.json"),
                                   verifier.MAX_TRUST_BYTES, {"mode"})
        verifier.require(value["mode"] == "STOP", "stop_not_confirmed")
        return "STOP"

    print(json.dumps({
        "carbon_key_id": trust.key_id,
        "public_key_binding": "verified",
        "revocation": status(lambda: trust.revocation(time.time())["state"]),
        "stop": status(verify_stop),
        "policy_dispatch": classify(policy, "local_worker", verifier.OPERATION)["decision"],
        "execution_authorized": False,
    }, indent=2))


if __name__ == "__main__":
    main()
