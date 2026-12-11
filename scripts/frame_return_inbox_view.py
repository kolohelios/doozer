"""Read the reviewed frame-return fixture from one durable inbox snapshot."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts import frame_return_placement as trial, frame_return_reader as reader, source_inbox as inbox


REVIEWED_POSITIONS = {"initial": 1, "circulation": 2}
CIRCULATION_ID = "after-hours-update"
# The fixture review accepts this record as evidence of circulation only.
CIRCULATION = {"kind": "document", "scope": "Completed exhibition frame returns",
               "anchor": "fixture://frame-return/after-hours-update",
               "text": "A new after-hours procedure has been circulated."}
CIRCULATION_LABEL = "Circulation notice — does not state a route"


def records(fixture=None):
    if fixture is None:
        fixture = json.loads(trial.FIXTURE.read_bytes())
    return {key: {"kind": "document", "scope": fixture["scope"], "anchor": f"fixture://frame-return/{key}", "text": text}
            for key, text in fixture["sources"].items()}


def _evidence(source, record):
    raw = record["text"].encode()
    return {"source": source, "quote": record["text"], "sha256": sha256(raw).hexdigest(),
            "startByte": 0, "endByte": len(raw), "anchor": record["anchor"],
            "source_record_sha256": inbox.source_record_digest(source, record)}


def view(path, task, hours, *, review="initial", at_position=None):
    if review not in REVIEWED_POSITIONS:
        raise ValueError("unknown frame-return coverage review")
    if at_position is not None and at_position != REVIEWED_POSITIONS[review]:
        raise ValueError("only the reviewed frame-return prefix can be opened historically")
    state, positions = inbox._reader_state(path, at_position)
    received, processed = state["received"], set(state["processed"])
    pending = len(received.keys() - processed) if at_position is None else None
    base = {"positions": positions, "pending_count": pending, "historical": at_position is not None,
            "coverage_review": review,
            "boundary": ("Reviewed reconciliation prefix only; historical intake is not reconstructed."
                         if at_position is not None else "Local fixture inventory only; not a complete source universe.")}
    if pending:
        return {**base, "status": "pending-intake", "view": None}
    fixture = json.loads(trial.FIXTURE.read_bytes())
    expected = records(fixture)
    if review == "circulation":
        expected[CIRCULATION_ID] = CIRCULATION
    if received.keys() - expected.keys():
        return {**base, "status": "coverage-unreviewed", "view": None}
    if any(received[key] != expected[key] for key in processed):
        return {**base, "status": "source-record-mismatch", "view": None}
    if review == "circulation" and processed != expected.keys():
        return {**base, "status": "coverage-unreviewed", "view": None}

    fixture["sources"] = {key: received[key]["text"] for key in processed if key != CIRCULATION_ID}
    result = reader.read(fixture, task, hours)
    if result["view"] is not None:
        evidence = {}
        for key in sorted(reader.REVIEWED.keys() - set(result["withheld_bundles"])):
            source = fixture["bundles"][key]["source"]
            evidence[key] = _evidence(source, received[source])
        if review == "circulation":
            result["view"]["follow"].append({"id": CIRCULATION_ID, "label": CIRCULATION_LABEL})
            evidence[CIRCULATION_ID] = _evidence(CIRCULATION_ID, received[CIRCULATION_ID])
        result["evidence"] = evidence
    return {**base, **result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--task", choices=("route", "decision"), required=True)
    parser.add_argument("--hours", choices=("staffed", "unstaffed"), required=True)
    parser.add_argument("--review", choices=tuple(REVIEWED_POSITIONS), default="initial")
    parser.add_argument("--at-position", type=int, choices=tuple(REVIEWED_POSITIONS.values()))
    args = parser.parse_args(argv)
    if args.at_position is not None and args.at_position != REVIEWED_POSITIONS[args.review]:
        parser.error("--at-position must match the selected coverage review")
    result = view(args.db, args.task, args.hours, review=args.review, at_position=args.at_position)
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if result["view"] is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
