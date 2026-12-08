"""Capture the current site's outputs on each CSV snapshot, as non-regression references.

Run on the unmodified CSV code path, before changing how sessions are built:

    .\\.venv\\Scripts\\python.exe scripts\\capture_reference.py

Writes tests/reference/<snapshot>/ with sessions.json, live.json (full text) and
digests.json (sha256 of every output, page contexts and HTML included).
"""

import copy
import glob
import hashlib
import json
import os
import subprocess
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from src import parity  # noqa: E402

SNAPSHOT_GLOB = os.path.join(BASE_DIR, "tests", "data", "TowerFallStat_snapshot_*.csv")
REFERENCE_DIR = os.path.join(BASE_DIR, "tests", "reference")


def cached_loader(path):
    sessions = parity.load_csv_sessions(path)
    return lambda: copy.deepcopy(sessions)


def capture(path: str) -> str:
    name = os.path.splitext(os.path.basename(path))[0]
    out_dir = os.path.join(REFERENCE_DIR, name)
    os.makedirs(out_dir, exist_ok=True)
    loader = cached_loader(path)
    now = parity.default_now(loader())
    outputs = parity.site_outputs(loader, now)
    for keep in ("sessions.json", "live.json"):
        with open(os.path.join(out_dir, keep), "w", encoding="utf-8", newline="\n") as f:
            f.write(outputs[keep])
    with open(path, "rb") as f:
        csv_sha = hashlib.sha256(f.read()).hexdigest()
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=BASE_DIR, capture_output=True, text=True).stdout.strip()
    meta = {
        "snapshot": os.path.basename(path),
        "csv_sha256": csv_sha,
        "now": now.isoformat(),
        "captured_on_commit": head,
        "digests": {key: parity.digest(text) for key, text in sorted(outputs.items())},
    }
    with open(os.path.join(out_dir, "digests.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=1, sort_keys=True)
        f.write("\n")
    return f"{name}: {len(outputs)} sorties, maintenant figé à {now.isoformat()}"


def main() -> None:
    for path in sorted(glob.glob(SNAPSHOT_GLOB)):
        print(capture(path))


if __name__ == "__main__":
    main()
