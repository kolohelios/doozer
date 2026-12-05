"""Read a conditional timeline over explicitly selected durable source versions."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from scripts import condition_context, condition_item_view as reader, condition_trial as trial
from scripts import maintenance_proposer as proposer
from scripts import source_inbox as inbox


def _validate_positions(at_position, expected):
    def position(value):
        return type(value) is int and value >= 0

    if at_position is not None and not position(at_position):
        raise ValueError("at_position must be a nonnegative reconciliation position")
    if expected is None:
        return
    if (not isinstance(expected, dict) or set(expected) != {"reconciliation", "intake"}
            or not position(expected["reconciliation"]) or
            (at_position is None and not position(expected["intake"]))):
        raise ValueError("expected_positions requires nonnegative reconciliation and intake positions for a current read")
    if at_position is not None and (expected["reconciliation"] != at_position or expected["intake"] is not None):
        raise ValueError("historical expected_positions requires the pinned reconciliation position and null intake")


def _validate_source_hashes(selected, expected):
    if expected is not None and (not isinstance(expected, dict) or expected.keys() != selected.keys()
                                 or any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
                                        for value in expected.values())):
        raise ValueError("expected_source_record_sha256 requires one lowercase SHA-256 per selected label")


def timeline(path, case, selected, raw, *, audiences, routes, at_position=None, expected_positions=None,
             expected_source_record_sha256=None, **query):
    """Use one read snapshot; selection is not a supersession decision."""
    if (not isinstance(selected, dict) or not selected
            or any(not isinstance(label, str) or not re.fullmatch(condition_context.LABEL, label)
                   or not isinstance(key, str) or not key for label, key in selected.items())
            or len(set(selected.values())) != len(selected)):
        raise ValueError("select distinct durable source IDs under exact source labels")
    _validate_positions(at_position, expected_positions)
    _validate_source_hashes(selected, expected_source_record_sha256)
    state, positions = inbox._reader_state(path, at_position)
    if expected_positions is not None and expected_positions != positions:
        return {"status": "position-mismatch", "positions": positions,
                "expected_positions": dict(expected_positions), "segments": []}
    processed = set(state["processed"])
    pending = sorted(state["received"].keys() - processed) if positions["intake"] is not None else None
    base = {"positions": positions, "reconciliation_position": positions["reconciliation"],
            "pending": pending, "source_ids": dict(selected),
            "boundary": "Explicit source selection only; no inferred supersession or completeness."}
    if at_position is not None:
        base["boundary"] += " Historical intake and pending coverage are not reconstructed."
    unavailable = {label: ("not-processed" if key in state["received"] else
                           "not-in-prefix" if at_position is not None else "unknown-source")
                   for label, key in selected.items() if key not in processed}
    # Until a new receipt is interpreted, it may affect this answer. Never send
    # pending text to the compiler, even when it was not explicitly selected.
    if unavailable or pending:
        return {**base, "status": "source-selection-unavailable" if unavailable else "pending-intake",
                "unavailable_sources": unavailable, "segments": []}
    records = {label: state["received"][key] for label, key in selected.items()}
    unsupported = {label: "unsupported-source-context" for label, record in records.items()
                   if record["kind"] != "document" or record.keys() & {"excerpts", "replyTo", "derivedFrom"}}
    if unsupported:
        return {**base, "status": "source-selection-unavailable", "unavailable_sources": unsupported, "segments": []}
    record_hashes = {label: inbox.state_digest({"source_id": selected[label], "source": record})
                     for label, record in records.items()}
    if expected_source_record_sha256 is not None and expected_source_record_sha256 != record_hashes:
        return {**base, "status": "source-record-mismatch", "source_record_sha256": record_hashes,
                "mismatched_sources": sorted(label for label in records
                                             if record_hashes[label] != expected_source_record_sha256[label]),
                "segments": []}
    value = {"audiences": audiences, "routes": routes,
             "sources": {label: record["text"] for label, record in records.items()}}
    return {**reader.timeline(case, value, raw, **query), **base, "source_record_sha256": record_hashes,
            "source_anchors": {label: record["anchor"] for label, record in records.items()},
            "source_sha256": {label: sha256(record["text"].encode()).hexdigest() for label, record in records.items()}}


def _read_request(path):
    request = proposer.parse_proposal(reader._read_comparison_input(path), max_depth=3)
    required = {"case", "selected", "audiences", "routes", "audience", "item"}
    optional = {"first", "last", "at_position", "expected_positions", "expected_source_record_sha256"}
    if not isinstance(request, dict) or not required <= request.keys() <= required | optional:
        raise ValueError("invalid timeline request fields")
    if request["case"] not in trial.EVIDENCE_CASES:
        raise ValueError("choose a known evaluation case")
    for key in ("audiences", "routes"):
        labels = request[key]
        if (not isinstance(labels, list) or not labels
                or any(not isinstance(label, str) or not re.fullmatch(condition_context.LABEL, label) for label in labels)
                or len(set(labels)) != len(labels)):
            raise ValueError(f"{key} must be a nonempty list of distinct labels")
    if request["audience"] not in request["audiences"]:
        raise ValueError("query requires an exact audience label")
    item = request["item"]
    if not isinstance(item, str) or not re.fullmatch(condition_context.LABEL, item):
        raise ValueError("query requires an exact singular item label")
    first, last = request.get("first", 0), request.get("last", trial.MAX_MINUTES)
    if not reader._valid_minute(first) or not reader._valid_minute(last) or first > last:
        raise ValueError("invalid inclusive timeline range")
    if "at_position" in request and request["at_position"] is None:
        raise ValueError("at_position must be a nonnegative reconciliation position")
    for field in ("expected_positions", "expected_source_record_sha256"):
        if field in request and request[field] is None:
            raise ValueError(f"{field} must be a JSON object")
    _validate_positions(request.get("at_position"), request.get("expected_positions"))
    return request


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="Existing SQLite inbox")
    parser.add_argument("--request", required=True, type=Path, help="JSON timeline query and source ID selection")
    parser.add_argument("--proposal", required=True, type=Path, help="Saved comparison-extraction JSON")
    args = parser.parse_args(argv)
    try:
        request = _read_request(args.request)
        raw = reader._read_comparison_input(args.proposal)
        result = timeline(args.db, raw=raw, **request)
    except (OSError, ValueError, RecursionError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["status"] == "timeline" else 2


if __name__ == "__main__":
    raise SystemExit(main())
