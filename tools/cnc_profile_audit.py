#!/usr/bin/env python3
"""Audit protected Klipper macros without automatically approving changes."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default="/home/dunga/printer_data/config/cnc_preflight_profile.json")
    parser.add_argument("--url", default="http://127.0.0.1:7125/printer/objects/query?configfile")
    parser.add_argument("--candidate", help="Write a reviewed candidate profile; never replaces the active profile")
    args = parser.parse_args()

    profile_path = Path(args.profile)
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    with urlopen(args.url, timeout=5) as response:
        payload = json.load(response)
    config = {
        name.lower(): value
        for name, value in payload["result"]["status"]["configfile"]["config"].items()
    }
    candidate = json.loads(json.dumps(profile))
    changed = 0
    missing = 0
    for name, expected in profile.get("macro_sha256", {}).items():
        entry = config.get(name.lower())
        if entry is None:
            print(f"MISSING  {name}")
            missing += 1
            continue
        actual = hashlib.sha256(entry.get("gcode", "").encode()).hexdigest()
        state = "MATCH" if actual == expected else "CHANGED"
        print(f"{state:7} {name} {actual}")
        candidate["macro_sha256"][name] = actual
        changed += actual != expected
    if args.candidate:
        destination = Path(args.candidate)
        destination.write_text(json.dumps(candidate, indent=2) + "\n", encoding="utf-8")
        print(f"Candidate written to {destination}; review its diff before installation.")
    print(f"Summary: {changed} changed, {missing} missing, {len(profile.get('macro_sha256', {}))} protected")
    return 1 if changed or missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
