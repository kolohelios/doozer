"""Project reviewed caption decisions without interpreting new replies."""

import argparse
import json

from scripts import caption_decision_preview as trial, source_inbox as inbox


CUTOFF = "2026-02-06T16:00:00Z"
BASE = {
    "layout-guide": "de5a9e4dd8ef29dbfc21137f6e69fa7cf1cd063c019d627a93c7829cbcc31e11",
    "preview-proposal": "b20e78f69ee698b72c92e84d5b22dedc673b294fc95c78503eacb95ac4d9bba8",
}
REPLIES = {
    "a": ("approved", "432ceddb1b3da17a4dfa691e5fb04de7bb7f81dd75d13555a9c9667f02658839"),
    "b": ("undecided", "9cc4fac763ea3975794ca4ab7f77f78e721685d7e4cc8d0e2b0f9febf644b8d4"),
}
DEFAULT = "layout counter"


def card(context, arm):
    """Use an authored decision only at its reviewed cutoff and record identity."""
    sources = {row["id"]: row for row in context["sources"]}
    if (context["cutoff"] != CUTOFF or len(sources) != len(context["sources"])
            or not BASE.keys() <= sources.keys() <= BASE.keys() | {"lead-reply"}
            or any(inbox.state_digest(sources[key]) != digest for key, digest in BASE.items())):
        raise ValueError("reviewed guide, proposal, or cutoff does not match")
    status, expected = REPLIES[arm]
    reply = sources.get("lead-reply")
    matched = reply is not None and inbox.state_digest(reply) == expected
    if not matched:
        status = "unreviewed-reply" if reply is not None else "missing-reply"
    square = {"approved": "proof drawer", "undecided": DEFAULT}.get(status)
    unreadable = ({"route": DEFAULT} if status == "undecided" else
                  {"if_square_punch": square, "if_no_square_punch": DEFAULT})
    cited_ids = [*BASE, "lead-reply"] if matched else list(BASE)
    return {
        "scope": "Completed Cedar Gallery caption slips only.",
        "cutoff": CUTOFF,
        "window": "February 7, 2026 preview only",
        "decision_status": status,
        "routes": {"preview_square": square, "preview_no_square": DEFAULT,
                   "outside_preview": DEFAULT, "preview_unreadable": unreadable},
        "citations": [{"source": key, "quote": sources[key]["text"]} for key in cited_ids],
        "boundary": "Authored review of the synthetic fixture only. Null routes are unresolved. "
                    "Citations and record hashes do not authenticate an approver or infer a new decision.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=tuple(REPLIES), required=True)
    args = parser.parse_args(argv)
    _, baseline = trial.preview(json.loads(trial.FIXTURE.read_bytes()), args.arm)
    print(json.dumps(card(json.loads(baseline), args.arm), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
