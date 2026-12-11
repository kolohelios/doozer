"""Render a reviewed cancellation as a read-only, fixture-bound card."""

import argparse
from hashlib import sha256
import json

from scripts import pattern_decision_preview as trial


BASELINES = {
    "a": "64651a7d08b4b74a5266aa743ffbcf45a8cafbd121dcbcd0d0f8de05b0407ab4",
    "b": "bf8e085a90cf05f6fea933b3c0d9f2bb9e859d250325a4368ca7e7468d4619d0",
}
DESK = "materials desk"
SHELF = "blue shelf"


def card(raw, arm):
    if sha256(raw).hexdigest() != BASELINES[arm]:
        raise ValueError("card requires the full reviewed baseline for the selected arm")
    baseline = json.loads(raw)
    status = baseline["reviewed_decision"]["status"]
    cancelled = status == "approved"
    clipped = DESK if cancelled else SHELF
    return {
        "kind": "fixture-bound-reader-projection",
        "baseline_sha256": BASELINES[arm], "cutoff": baseline["cutoff"],
        "window": "March 6 evening workshop only",
        "scope": "Completed pattern envelopes only.",
        "reviewed_decision": baseline["reviewed_decision"],
        "action": "update-current" if cancelled else "leave-current",
        "routes": {"workshop_clipped": clipped, "workshop_unclipped": DESK,
                   "workshop_clip_unknown": ({"route": DESK} if cancelled else
                                             {"if_clipped": clipped, "if_unclipped": DESK}),
                   "outside_workshop": DESK, "incomplete": None},
        "earlier_notice": {"source": "approved-shelf-notice", "clipped_route": SHELF,
                           "status": "previous" if cancelled else "in-force"},
        "citations": [{"source": row["id"], "quote": row["text"]} for row in baseline["sources"]],
        "boundary": "Reviewed synthetic fixture only. Null means not established. No write or authority inference.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=tuple(BASELINES), required=True)
    args = parser.parse_args(argv)
    _, raw = trial.preview(json.loads(trial.FIXTURE.read_bytes()), args.arm)
    print(json.dumps(card(raw, args.arm), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
