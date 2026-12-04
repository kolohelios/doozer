"""Read a conditional timeline over explicitly selected durable source versions."""

from hashlib import sha256
import re

from scripts import condition_context, condition_item_view as reader
from scripts import source_inbox as inbox, workbench as wb


def timeline(path, case, selected, raw, *, audiences, routes, at_position=None, **query):
    """Use one read snapshot; selection is not a supersession decision."""
    if (not isinstance(selected, dict) or not selected
            or any(not isinstance(label, str) or not re.fullmatch(condition_context.LABEL, label)
                   or not isinstance(key, str) or not key for label, key in selected.items())
            or len(set(selected.values())) != len(selected)):
        raise ValueError("select distinct durable source IDs under exact source labels")
    saved = inbox.snapshot(path)
    state = saved["state"]
    if at_position is not None:
        state = wb.reconciliation_prefix(state, at_position)
    position = saved["reconciliation_position"] if at_position is None else at_position
    processed = set(state["processed"])
    pending = sorted(state["received"].keys() - processed) if at_position is None else None
    base = {"reconciliation_position": position, "pending": pending, "source_ids": dict(selected),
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
    value = {"audiences": audiences, "routes": routes,
             "sources": {label: record["text"] for label, record in records.items()}}
    return {**reader.timeline(case, value, raw, **query), **base,
            "source_anchors": {label: record["anchor"] for label, record in records.items()},
            "source_sha256": {label: sha256(record["text"].encode()).hexdigest() for label, record in records.items()}}
