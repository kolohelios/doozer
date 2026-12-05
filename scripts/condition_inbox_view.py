"""Read a conditional timeline over explicitly selected durable source versions."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3

from scripts import condition_context, condition_item_view as reader, condition_trial as trial
from scripts import condition_inbox_text, maintenance_proposer as proposer
from scripts import source_inbox as inbox, workbench as wb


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
    state, positions = inbox._reader_state(path)
    base, value = _select(state, positions, selected, audiences=audiences, routes=routes, at_position=at_position,
                          expected_positions=expected_positions, expected_source_record_sha256=expected_source_record_sha256)
    return _render(case, base, value, raw, query)


def _select(state, positions, selected, *, audiences, routes, at_position=None, expected_positions=None,
            expected_source_record_sha256=None):
    if (not isinstance(selected, dict) or not selected
            or any(not isinstance(label, str) or not re.fullmatch(condition_context.LABEL, label)
                   or not isinstance(key, str) or not key for label, key in selected.items())
            or len(set(selected.values())) != len(selected)):
        raise ValueError("select distinct durable source IDs under exact source labels")
    _validate_positions(at_position, expected_positions)
    _validate_source_hashes(selected, expected_source_record_sha256)
    if at_position is not None:
        state = wb.reconciliation_prefix(state, at_position)
        positions = {"reconciliation": at_position, "intake": None}
    if expected_positions is not None and expected_positions != positions:
        return {"status": "position-mismatch", "positions": positions,
                "expected_positions": dict(expected_positions), "segments": []}, None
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
                "unavailable_sources": unavailable, "segments": []}, None
    records = {label: state["received"][key] for label, key in selected.items()}
    unsupported = {label: "unsupported-source-context" for label, record in records.items()
                   if record["kind"] != "document" or record.keys() & {"excerpts", "replyTo", "derivedFrom"}}
    if unsupported:
        return {**base, "status": "source-selection-unavailable", "unavailable_sources": unsupported, "segments": []}, None
    record_hashes = {label: inbox.state_digest({"source_id": selected[label], "source": record})
                     for label, record in records.items()}
    if expected_source_record_sha256 is not None and expected_source_record_sha256 != record_hashes:
        return {**base, "status": "source-record-mismatch", "source_record_sha256": record_hashes,
                "mismatched_sources": sorted(label for label in records
                                             if record_hashes[label] != expected_source_record_sha256[label]),
                "segments": []}, None
    value = {"audiences": audiences, "routes": routes,
             "sources": {label: record["text"] for label, record in records.items()}}
    return {**base, "source_record_sha256": record_hashes,
            "source_anchors": {label: record["anchor"] for label, record in records.items()},
            "source_sha256": {label: sha256(record["text"].encode()).hexdigest() for label, record in records.items()}}, value


def _render(case, base, value, raw, query):
    if value is None:
        return base
    rendered = reader.timeline(case, value, raw, **query)
    segments = []
    for segment in rendered["segments"]:
        view = segment["view"]
        # The compiler uses fixture anchors. Durable citations resolve their
        # source label through this side's source_ids and source_anchors instead.
        rows = [{**row, "citations": [{key: value for key, value in cite.items() if key != "anchor"}
                                     for cite in row["citations"]]} for row in view["rows"]]
        segments.append({**segment, "view": {**view, "rows": rows}})
    return {**rendered, **base, "segments": segments}


def _query(request):
    return {"audience": request["audience"], "item": request["item"], "first": request.get("first", 0),
            "last": request.get("last", trial.MAX_MINUTES)}


def compare(path, before, before_raw, after, after_raw, *, emit_receipt=False, expected_receipt=None):
    """Compare explicit requests against one read-only snapshot of the inbox."""
    if emit_receipt and expected_receipt is not None:
        raise ValueError("choose either receipt emission or verification")
    before, after = _validate_request(before), _validate_request(after)
    query = _query(before)
    if query != _query(after) or any(before[k] != after[k] for k in ("case", "audiences", "routes")):
        raise ValueError("comparison requires the same case, query, and label lists")
    state, positions = inbox._reader_state(path)
    sides = {}
    for side, request in (("before", before), ("after", after)):
        options = {key: value for key, value in request.items() if key not in {*query, "case"}}
        sides[side] = _select(state, positions, **options)
    if any(value is None for _, value in sides.values()):
        return {**query, "status": "comparison-unavailable", "changes": [],
                "sides": {side: {**base, "status": base.get("status", "not-rendered")}
                          for side, (base, _) in sides.items()}}
    inputs = None
    if emit_receipt or expected_receipt is not None:
        bindings = {side: {"request": request, "proposal_sha256": sha256(raw).hexdigest(), "selection": sides[side][0]}
                    for side, request, raw in (("before", before, before_raw), ("after", after, after_raw))}
        inputs = {"status": "receipt", "version": "conditional-inbox-comparison-v1",
                  "inputs_sha256": proposer.digest(bindings)}
        if expected_receipt is not None and (not isinstance(expected_receipt, dict)
                                             or set(expected_receipt) != {*inputs, "view_sha256"}
                                             or any(expected_receipt[key] != value for key, value in inputs.items())):
            return _receipt_mismatch(query, "receipt-input-mismatch")
    left, right = (_render(before["case"], *sides[side], raw, query)
                   for side, raw in (("before", before_raw), ("after", after_raw)))
    result = {**reader._diff_timelines(left, right, **query),
              "sides": {side: {key: value for key, value in view.items() if key != "segments"}
                        for side, view in (("before", left), ("after", right))}}
    if inputs is None or result["status"] == "comparison-unavailable":
        return result
    receipt = {**inputs, "view_sha256": proposer.digest({"before": left, "after": right, "comparison": result})}
    if emit_receipt:
        return receipt
    if receipt != expected_receipt:
        return _receipt_mismatch(query, "receipt-view-mismatch")
    return {**result, "comparison_receipt": "matched"}


def _receipt_mismatch(query, reason):
    return {**query, "status": "comparison-unavailable", "changes": [], "reason": reason}


def _read_request(path):
    return _validate_request(proposer.parse_proposal(reader._read_comparison_input(path), max_depth=3))


def _validate_request(request):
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
    parser.add_argument("--format", choices=("json", "text"), default="json", help="Use text for a compact timeline or comparison")
    parser.add_argument("--before-request", type=Path, help="Optional earlier query and source selection for comparison")
    parser.add_argument("--before-proposal", type=Path, help="Saved comparison-extraction JSON for the earlier request")
    receipts = parser.add_mutually_exclusive_group()
    receipts.add_argument("--emit-comparison-receipt", action="store_true", help="Print a receipt instead of the diff")
    receipts.add_argument("--comparison-receipt", type=Path, help="Verify a saved inbox comparison receipt")
    args = parser.parse_args(argv)
    if (args.before_request is None) != (args.before_proposal is None):
        parser.error("--before-request and --before-proposal must be supplied together")
    if args.format == "text" and args.emit_comparison_receipt:
        parser.error("receipt emission requires JSON format")
    if args.before_request is None and (args.emit_comparison_receipt or args.comparison_receipt is not None):
        parser.error("comparison receipts require both before inputs")
    try:
        request = _read_request(args.request)
        raw = reader._read_comparison_input(args.proposal)
        if args.before_request is None:
            result = timeline(args.db, raw=raw, **request)
        else:
            expected = None
            if args.comparison_receipt is not None:
                expected = proposer.parse_proposal(reader._read_comparison_input(args.comparison_receipt), max_depth=2)
                if not isinstance(expected, dict):
                    raise ValueError("comparison receipt must be a JSON object")
            result = compare(args.db, _read_request(args.before_request), reader._read_comparison_input(args.before_proposal),
                             request, raw, emit_receipt=args.emit_comparison_receipt, expected_receipt=expected)
    except (OSError, ValueError, RecursionError, sqlite3.Error) as error:
        parser.error(str(error))
    if args.format == "text":
        if args.before_request is None:
            print(condition_inbox_text.render(result, audience=request["audience"], item=request["item"]))
        else:
            print(condition_inbox_text.render_comparison(result))
    else:
        print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["status"] in {"timeline", "changed", "unchanged", "receipt"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
