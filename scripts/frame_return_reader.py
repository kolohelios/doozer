"""Read-only frame-return control with explicit task and hours, not prose inference."""

import argparse
from hashlib import sha256
import json

from scripts import frame_return_placement as trial


# Reviewed roles are bound to scope, labels, source IDs, exact bytes, and ranges.
REVIEWED = {
    "current": "5bf6cdfd031043d382fa6f87f2a70f6b013bc94d401499f33d4b0c5559229fe5",
    "discussion": "db734c4d40e5a9959ad245d8ea478c5980dcd7ceab9aac37ca93e53c3dcfeed4",
}
SOURCE_IDS = {"staffed-guide", "after-hours-note"}
CHOICES = {
    ("route", "staffed"): ("current-first", ("current",)),
    ("decision", "unstaffed"): ("discussion-first", ("discussion",)),
    ("route", "unstaffed"): ("insufficient-first", ("current", "discussion")),
}


def read(fixture, task, hours, *, pending=False):
    result = {"task": task, "hours": hours}
    selected = CHOICES.get((task, hours))
    if selected is None:
        return result | {"status": "needs-reviewed-request", "view": None}
    if pending or set(fixture["sources"]) - SOURCE_IDS:
        return result | {"status": "coverage-unreviewed", "view": None}

    bundles = {}
    for key, digest in REVIEWED.items():
        try:
            row = trial.bundle(fixture, key)
        except (KeyError, AttributeError):
            continue
        raw = trial.encode({"scope": fixture["scope"], "bundle": row})
        if sha256(raw).hexdigest() == digest:
            bundles[key] = row
    placement, required = selected
    withheld = [key for key in REVIEWED if key not in bundles]
    if any(key in withheld for key in required):
        return result | {"status": "evidence-unreviewed", "withheld_bundles": withheld, "view": None}

    # Render from the verified records; never re-read a withheld bundle to build a link.
    primary = placement.removesuffix("-first")
    view = {"scope": fixture["scope"], "initial": dict(trial.LIMITATION) if primary == "insufficient" else bundles[primary],
            "follow": [{"id": key, "label": row["label"]} for key, row in bundles.items() if key != primary]}
    return result | {"status": "reviewed-view", "placement": placement, "withheld_bundles": withheld, "view": view}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True, choices=("route", "decision"))
    parser.add_argument("--hours", required=True, choices=("staffed", "unstaffed"))
    parser.add_argument("--pending", action="store_true", help="Potentially relevant unreviewed intake is known")
    args = parser.parse_args(argv)
    result = read(json.loads(trial.FIXTURE.read_bytes()), args.task, args.hours, pending=args.pending)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["view"] is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
