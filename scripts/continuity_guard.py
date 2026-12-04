#!/usr/bin/env python3
"""D3 cooperative stop gate. Not an authentication or cancellation boundary."""
import os


def enabled(value):
    return value == "RUN"


def main():
    if not enabled(os.environ.get("D3_AUTOMATION_ENABLE")):
        print("D3 STOP: privileged automation not enabled.")
        raise SystemExit(1)
    print("D3 RUN: stop gate passed; existing authorization still required.")


if __name__ == "__main__":
    main()
