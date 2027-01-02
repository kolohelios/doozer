"""Read the reviewed frame-return fixture from one durable inbox snapshot."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts import frame_return_placement as trial, frame_return_reader as reader, source_inbox as inbox, workbench


REVIEWED_POSITIONS = {"initial": 1, "circulation": 2, "tagged-route": 3, "withdrawal": 4}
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
WITHDRAWAL_ID = "yellow-tag-route-withdrawal"
WITHDRAWAL = {"kind": "document", "scope": "Completed exhibition frame returns",
              "anchor": "fixture://frame-return/yellow-tag-route-withdrawal",
              "text": "The locked-cabinet route is withdrawn for completed yellow-tagged frame returns during unstaffed hours. "
                      "Do not put those returns in that cabinet. No replacement route is established, and the separate "
                      "return-rack proposal is still undecided."}
WITHDRAWAL_LABEL = "Unstaffed yellow-tag cabinet route withdrawn — no replacement"
HISTORICAL_ROUTE_LABEL = "Earlier yellow-tag notice — cabinet route withdrawn"
TAG_BRANCHES = ("yellow", "not-yellow")
TAGS = (*TAG_BRANCHES, "unknown")
CIRCULATION_SOURCES = {CIRCULATION_ID: (CIRCULATION, CIRCULATION_LABEL)}
TAGGED_ROUTE_SOURCES = {**CIRCULATION_SOURCES, TAGGED_ROUTE_ID: (TAGGED_ROUTE, TAGGED_ROUTE_LABEL)}
EXTRA_REVIEWED = {
    "initial": {},
    "circulation": CIRCULATION_SOURCES,
    "tagged-route": TAGGED_ROUTE_SOURCES,
    "withdrawal": {**TAGGED_ROUTE_SOURCES, TAGGED_ROUTE_ID: (TAGGED_ROUTE, HISTORICAL_ROUTE_LABEL),
                   WITHDRAWAL_ID: (WITHDRAWAL, WITHDRAWAL_LABEL)},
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


def _tagged_route_row(ref, tag, *, withdrawal=None):
    # The withdrawal is an explicitly reviewed record, not a newer-text heuristic.
    withdrawn = withdrawal is not None and tag != "not-yellow"
    basis = withdrawal if withdrawn else ref
    row = {"id": basis["source"], "label": WITHDRAWAL_LABEL if withdrawn else TAGGED_ROUTE_LABEL, "text": basis["quote"],
           "citation": {key: basis[key] for key in ("source", "startByte", "endByte", "sha256")}}
    yellow = ({"outcome": "withdrawn", "prohibited_destination": "locked cabinet"} if withdrawn else
              {"outcome": "established", "destination": "locked cabinet"})
    if tag == "yellow":
        return {**row, **yellow}
    if tag == "not-yellow":
        return {**row, "label": "Unstaffed route not established for this tag", "outcome": "not-established",
                "text": "These reviewed sources establish no unstaffed route for completed returns without a yellow tag."}
    if tag == "unknown":
        return {**row, "label": "Unstaffed routing depends on the tag", "outcome": "conditional",
                "text": ("The yellow-tag cabinet route was withdrawn. The tag is unknown; no destination is selected."
                         if withdrawn else
                         "The reviewed cabinet route requires a yellow tag. The tag is unknown; no destination is selected."),
                "branches": [{"tag": "yellow", **yellow}, {"tag": "not-yellow", "outcome": "not-established"}]}
    return row


def _check_tag(task, hours, tag):
    if tag is not None and (tag not in TAGS or hours != "unstaffed" or task not in ("route", "both")):
        raise ValueError("tag selection requires an unstaffed routing task and a reviewed tag value")


def _check_review(review, at_position):
    if review not in REVIEWED_POSITIONS:
        raise ValueError("unknown frame-return coverage review")
    if at_position is not None and at_position != REVIEWED_POSITIONS[review]:
        raise ValueError("only the reviewed frame-return prefix can be opened historically")


def _view(state, positions, task, hours, review, *, proposed_placement=None, max_rows=1, tag=None):
    received, processed = state["received"], set(state["processed"])
    historical = positions["intake"] is None
    pending = None if historical else len(received.keys() - processed)
    base = {"positions": positions, "pending_count": pending, "historical": historical, "coverage_review": review,
            "boundary": ("Reviewed reconciliation prefix only; historical intake is not reconstructed."
                         if historical else "Local fixture inventory only; not a complete source universe.")}
    if proposed_placement is not None:
        base.update(task=task, hours=hours, proposed_placement=proposed_placement)
    if tag is not None:
        base["tag"] = tag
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
            route_ref = _evidence(TAGGED_ROUTE_ID, received[TAGGED_ROUTE_ID])
            withdrawal = _evidence(WITHDRAWAL_ID, received[WITHDRAWAL_ID]) if WITHDRAWAL_ID in extras else None
            row = _tagged_route_row(route_ref, tag, withdrawal=withdrawal)
            if task == "route":
                view["initial"] = row
                result["placement"] = "reviewed-route-first"
            else:
                view["rows"][0] = {"task": "route", **row}
            visible_extra = row["id"]
        elif tag is not None:
            route = view["initial"] if task == "route" else view["rows"][0]
            route["outcome"] = "not-established"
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


def view(path, task, hours, *, review="initial", at_position=None, proposed_placement=None, max_rows=1, tag=None):
    _check_review(review, at_position)
    _check_tag(task, hours, tag)
    if proposed_placement is not None and proposed_placement not in trial.PLACEMENTS:
        raise ValueError("unknown proposed frame-return placement")
    state, positions = inbox._reader_state(path, at_position)
    return _view(state, positions, task, hours, review, proposed_placement=proposed_placement, max_rows=max_rows, tag=tag)


def _route_outcomes(view, task, tag):
    """Compare outcomes for the fixture's explicit tag classes, not row formatting."""
    row = next(row for row in view["rows"] if row["task"] == "route") if task == "both" else view["initial"]

    def outcome(item):
        return item["outcome"], item.get("destination"), item.get("prohibited_destination")

    if tag != "unknown":
        return {tag: outcome(row)}
    if row["outcome"] != "conditional":
        # The earlier reviewed no-answer applies uniformly to both tag classes.
        return dict.fromkeys(TAG_BRANCHES, outcome(row))
    return {branch["tag"]: outcome(branch) for branch in row["branches"]}


def compare_initial(path, task, hours, *, review="initial", at_position=None, max_rows=1, tag=None):
    """Compare against the initial reviewed prefix."""
    return compare_reviews(path, task, hours, from_review="initial", review=review,
                           at_position=at_position, max_rows=max_rows, tag=tag)


def compare_reviews(path, task, hours, *, from_review, review, at_position=None, max_rows=1, tag=None):
    """Compare an earlier reviewed prefix and the same request on a selected view, in one snapshot."""
    _check_review(from_review, None)
    _check_review(review, at_position)
    _check_tag(task, hours, tag)
    before_position = REVIEWED_POSITIONS[from_review]
    if at_position is not None and before_position > at_position:
        raise ValueError("the before prefix cannot follow the selected after prefix")
    state, positions = inbox._reader_state(path)

    def pinned(key, position):
        if position > positions["reconciliation"]:
            return {"status": "prefix-not-recorded", "requested_position": position, "view": None}
        prefix = workbench.reconciliation_prefix(state, position)
        return _view(prefix, {"reconciliation": position, "intake": None}, task, hours, key, max_rows=max_rows, tag=tag)

    before = pinned(from_review, before_position)
    after = (_view(state, positions, task, hours, review, max_rows=max_rows, tag=tag) if at_position is None
             else pinned(review, at_position))
    result = {"before": before, "after": after,
              "boundary": "Compares exact reviewed views, not source entailment or policy authority."}
    if before["view"] is None or after["view"] is None:
        return {**result, "status": "uncompared", "changes": None}
    old, new = before["evidence"], after["evidence"]
    visible = "rows" if task == "both" else "initial"
    changes = {
        f"{visible}_changed": before["view"][visible] != after["view"][visible],
        "links_changed": before["view"]["follow"] != after["view"]["follow"],
        "evidence_added": sorted(new.keys() - old.keys()),
        "evidence_removed": sorted(old.keys() - new.keys()),
        "evidence_changed": sorted(key for key in old.keys() & new.keys() if old[key] != new[key]),
    }
    if task == "both":
        left, right = ({row["task"]: row for row in side["view"]["rows"]} for side in (before, after))
        changes["changed_tasks"] = [key for key in ("route", "decision") if left[key] != right[key]]
    if tag is not None:
        old_routes, new_routes = (_route_outcomes(side["view"], task, tag) for side in (before, after))
        changes["route_outcome_changed"] = old_routes != new_routes
        if tag == "unknown":
            changes["changed_tag_branches"] = [key for key in TAG_BRANCHES if old_routes.get(key) != new_routes.get(key)]
    return {**result, "status": "compared", "changes": changes}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--task", choices=reader.TASKS, required=True)
    parser.add_argument("--row-limit", type=int, choices=(1, 2), default=1)
    parser.add_argument("--hours", choices=("staffed", "unstaffed"), required=True)
    parser.add_argument("--tag", choices=TAGS, help="Explicit tag status for an unstaffed route")
    parser.add_argument("--review", choices=tuple(REVIEWED_POSITIONS), default="initial")
    parser.add_argument("--at-position", type=int, choices=tuple(REVIEWED_POSITIONS.values()))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--compare-initial", action="store_true", help="Compare with the first reviewed prefix")
    mode.add_argument("--from-review", choices=tuple(REVIEWED_POSITIONS), help="Compare with this pinned review")
    mode.add_argument("--proposed-placement", choices=trial.PLACEMENTS, help="Check only this placement without a fallback")
    args = parser.parse_args(argv)
    if args.at_position is not None and args.at_position != REVIEWED_POSITIONS[args.review]:
        parser.error("--at-position must match the selected coverage review")
    options = {"review": args.review, "at_position": args.at_position, "max_rows": args.row_limit, "tag": args.tag}
    baseline = "initial" if args.compare_initial else args.from_review
    try:
        if baseline is not None:
            result = compare_reviews(args.db, args.task, args.hours, from_review=baseline, **options)
        else:
            result = view(args.db, args.task, args.hours, proposed_placement=args.proposed_placement, **options)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    ready = result["status"] == "compared" if baseline is not None else result["view"] is not None
    return 0 if ready else 2


if __name__ == "__main__":
    raise SystemExit(main())
