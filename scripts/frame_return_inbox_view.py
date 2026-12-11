"""Read the reviewed frame-return fixture from one durable inbox snapshot."""

import argparse
import json
from pathlib import Path

from scripts import frame_return_placement as trial, frame_return_reader as reader, source_inbox as inbox


REVIEWED_POSITION = 1


def records(fixture=None):
    if fixture is None:
        fixture = json.loads(trial.FIXTURE.read_bytes())
    return {key: {"kind": "document", "scope": fixture["scope"], "anchor": f"fixture://frame-return/{key}", "text": text}
            for key, text in fixture["sources"].items()}


def view(path, task, hours, *, at_position=None):
    if at_position is not None and at_position != REVIEWED_POSITION:
        raise ValueError("only the reviewed frame-return prefix can be opened historically")
    state, positions = inbox._reader_state(path, at_position)
    received, processed = state["received"], set(state["processed"])
    pending = len(received.keys() - processed) if at_position is None else None
    base = {"positions": positions, "pending_count": pending, "historical": at_position is not None,
            "boundary": ("Reviewed reconciliation prefix only; historical intake is not reconstructed."
                         if at_position is not None else "Local fixture inventory only; not a complete source universe.")}
    if pending:
        return {**base, "status": "pending-intake", "view": None}
    fixture = json.loads(trial.FIXTURE.read_bytes())
    expected = records(fixture)
    if received.keys() - expected.keys():
        return {**base, "status": "coverage-unreviewed", "view": None}
    if any(received[key] != expected[key] for key in processed):
        return {**base, "status": "source-record-mismatch", "view": None}

    fixture["sources"] = {key: received[key]["text"] for key in processed}
    result = reader.read(fixture, task, hours)
    if result["view"] is not None:
        evidence = {}
        for key in sorted(reader.REVIEWED.keys() - set(result["withheld_bundles"])):
            record = trial.bundle(fixture, key)
            source = record["citation"]["source"]
            evidence[key] = {"quote": record["text"], **record["citation"], "anchor": received[source]["anchor"],
                             "source_record_sha256": inbox.source_record_digest(source, received[source])}
        result["evidence"] = evidence
    return {**base, **result}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--task", choices=("route", "decision"), required=True)
    parser.add_argument("--hours", choices=("staffed", "unstaffed"), required=True)
    parser.add_argument("--at-position", type=int, choices=(REVIEWED_POSITION,))
    args = parser.parse_args(argv)
    result = view(args.db, args.task, args.hours, at_position=args.at_position)
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return 0 if result["view"] is not None else 2


if __name__ == "__main__":
    raise SystemExit(main())
