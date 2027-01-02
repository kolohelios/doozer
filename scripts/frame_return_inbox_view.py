"""Read the reviewed frame-return fixture from one durable inbox snapshot."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts import frame_return_placement as trial, frame_return_reader as reader, source_inbox as inbox, workbench


REVIEWED_POSITIONS = {"initial": 1, "circulation": 2, "tagged-route": 3}
CIRCULATION_ID = "after-hours-update"
# The fixture review accepts this record as evidence of circulation only.
CIRCULATION = {"kind": "document", "scope": "Completed exhibition frame returns",
               "anchor": "fixture://frame-return/after-hours-update",
               "text": "A new after-hours procedure has been circulated."}
CIRCULATION_LABEL = "Circulation notice — does not state a route"
TAGGED_ROUTE_ID = "yellow-tag-route"
TAGGED_ROUTE = {"kind": "document", "scope": "Completed exhibition frame returns",
                "anchor": "fixture://frame-return/yellow-tag-route",
                "text": "During unstaffed hours, place completed frame returns with a yellow tag in the locked cabinet. "
                        "This notice does not decide the separate return-rack proposal or establish a route for other after-hours returns."}
TAGGED_ROUTE_LABEL = "Reviewed unstaffed route — yellow tag only"
EXTRA_REVIEWED = {
    "initial": {},
    "circulation": {CIRCULATION_ID: (CIRCULATION, CIRCULATION_LABEL)},
    "tagged-route": {CIRCULATION_ID: (CIRCULATION, CIRCULATION_LABEL), TAGGED_ROUTE_ID: (TAGGED_ROUTE, TAGGED_ROUTE_LABEL)},
}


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


def _check_review(review, at_position):
    if review not in REVIEWED_POSITIONS:
        raise ValueError("unknown frame-return coverage review")
    if at_position is not None and at_position != REVIEWED_POSITIONS[review]:
        raise ValueError("only the reviewed frame-return prefix can be opened historically")


def _view(state, positions, task, hours, review, *, proposed_placement=None, max_rows=1):
    received, processed = state["received"], set(state["processed"])
    historical = positions["intake"] is None
    pending = None if historical else len(received.keys() - processed)
    base = {"positions": positions, "pending_count": pending, "historical": historical, "coverage_review": review,
            "boundary": ("Reviewed reconciliation prefix only; historical intake is not reconstructed."
                         if historical else "Local fixture inventory only; not a complete source universe.")}
    if proposed_placement is not None:
        base.update(task=task, hours=hours, proposed_placement=proposed_placement)
    if pending:
        return {**base, "status": "pending-intake", "view": None}
    fixture = json.loads(trial.FIXTURE.read_bytes())
    extras = EXTRA_REVIEWED[review]
    expected = records(fixture) | {key: record for key, (record, _) in extras.items()}
    if received.keys() - expected.keys():
        return {**base, "status": "coverage-unreviewed", "view": None}
    if any(received[key] != expected[key] for key in processed):
        return {**base, "status": "source-record-mismatch", "view": None}
    if extras and processed != expected.keys():
        return {**base, "status": "coverage-unreviewed", "view": None}

    fixture["sources"] = {key: received[key]["text"] for key in processed - extras.keys()}
    result = reader.read(fixture, task, hours, max_rows=max_rows)
    if result["view"] is not None:
        view = result["view"]
        visible_extra = None
        if TAGGED_ROUTE_ID in extras and hours == "unstaffed" and task in ("route", "both"):
            source = received[TAGGED_ROUTE_ID]
            ref = _evidence(TAGGED_ROUTE_ID, source)
            row = {"id": TAGGED_ROUTE_ID, "label": TAGGED_ROUTE_LABEL, "text": ref["quote"],
                   "citation": {key: ref[key] for key in ("source", "startByte", "endByte", "sha256")}}
            if task == "route":
                view["initial"] = row
                result["placement"] = "reviewed-route-first"
            else:
                view["rows"][0] = {"task": "route", **row}
            visible_extra = TAGGED_ROUTE_ID
        if proposed_placement is not None and result["placement"] != proposed_placement:
            return {**base, "status": "proposal-does-not-fit", "view": None}
        evidence = {}
        for key in sorted(reader.REVIEWED.keys() - set(result["withheld_bundles"])):
            source = fixture["bundles"][key]["source"]
            evidence[key] = _evidence(source, received[source])
        for key, (_, label) in extras.items():
            if key != visible_extra:
                view["follow"].append({"id": key, "label": label})
            evidence[key] = _evidence(key, received[key])
        result["evidence"] = evidence
    return {**base, **result}


def view(path, task, hours, *, review="initial", at_position=None, proposed_placement=None, max_rows=1):
    _check_review(review, at_position)
    if proposed_placement is not None and proposed_placement not in trial.PLACEMENTS:
        raise ValueError("unknown proposed frame-return placement")
    state, positions = inbox._reader_state(path, at_position)
    return _view(state, positions, task, hours, review, proposed_placement=proposed_placement, max_rows=max_rows)


def compare_initial(path, task, hours, *, review="initial", at_position=None, max_rows=1):
    """Compare the same request at the initial prefix and a selected view, in one snapshot."""
    _check_review(review, at_position)
    state, positions = inbox._reader_state(path)

    def pinned(key, position):
        if position > positions["reconciliation"]:
            return {"status": "prefix-not-recorded", "requested_position": position, "view": None}
        prefix = workbench.reconciliation_prefix(state, position)
        return _view(prefix, {"reconciliation": position, "intake": None}, task, hours, key, max_rows=max_rows)

    before = pinned("initial", REVIEWED_POSITIONS["initial"])
    after = (_view(state, positions, task, hours, review, max_rows=max_rows) if at_position is None
             else pinned(review, at_position))
    result = {"before": before, "after": after,
              "boundary": "Compares exact reviewed views, not source entailment or policy authority."}
    if before["view"] is None or after["view"] is None:
        return {**result, "status": "uncompared", "changes": None}
    old, new = before["evidence"], after["evidence"]
    visible = "rows" if task == "both" else "initial"
    return {**result, "status": "compared", "changes": {
        f"{visible}_changed": before["view"][visible] != after["view"][visible],
        "links_changed": before["view"]["follow"] != after["view"]["follow"],
        "evidence_added": sorted(new.keys() - old.keys()),
        "evidence_removed": sorted(old.keys() - new.keys()),
        "evidence_changed": sorted(key for key in old.keys() & new.keys() if old[key] != new[key]),
    }}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--task", choices=reader.TASKS, required=True)
    parser.add_argument("--row-limit", type=int, choices=(1, 2), default=1)
    parser.add_argument("--hours", choices=("staffed", "unstaffed"), required=True)
    parser.add_argument("--review", choices=tuple(REVIEWED_POSITIONS), default="initial")
    parser.add_argument("--at-position", type=int, choices=tuple(REVIEWED_POSITIONS.values()))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compare-initial", action="store_true", help="Compare with the first reviewed prefix")
    mode.add_argument("--proposed-placement", choices=trial.PLACEMENTS, help="Check only this placement without a fallback")
    args = parser.parse_args(argv)
    if args.at_position is not None and args.at_position != REVIEWED_POSITIONS[args.review]:
        parser.error("--at-position must match the selected coverage review")
    options = {"review": args.review, "at_position": args.at_position, "max_rows": args.row_limit}
    if args.compare_initial:
        result = compare_initial(args.db, args.task, args.hours, **options)
    else:
        result = view(args.db, args.task, args.hours, proposed_placement=args.proposed_placement, **options)
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    ready = result["status"] == "compared" if args.compare_initial else result["view"] is not None
    return 0 if ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
