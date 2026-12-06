"""One-snapshot pickup reader for a pinned synthetic revision sequence."""

import json

from scripts import pickup_reader as pickup, source_inbox as inbox


NOTICE = "route-notice-v1"
KEYS = ("pickup-key-v1", "pickup-key-v2", "pickup-key-v3")


def records():
    """Authored source identities and dependency assignments, not inferred by anchor."""
    texts = {row["id"]: row["text"] for row in json.loads(pickup.FIXTURE.read_bytes())["sources"]}
    result = {key: {"kind": "document", "text": texts[label], "anchor": f"fixture://pickup/{label}",
                    "scope": "library pickup"} for key, label in ((NOTICE, "route-notice"), (KEYS[0], "pickup-key"))}
    result[KEYS[1]] = {**result[KEYS[0]], "text": texts["pickup-key"] + " This key is withdrawn pending replacement."}
    result[KEYS[2]] = {**result[KEYS[0]], "text": pickup.REPLACEMENT_KEY}
    return result


def view(path, query, *, key_version, at_position=None):
    """Only the exact fixture key revision may be treated as scoped pending intake."""
    if key_version not in KEYS:
        raise ValueError("explicit fixture key version required")
    state, positions = inbox._reader_state(path, at_position)
    expected = records()
    selected = {"route-notice": NOTICE, "pickup-key": key_version}
    processed, received = set(state["processed"]), state["received"]
    pending = sorted(received.keys() - processed) if at_position is None else None
    scoped_pending = (key_version in (pending or ()) and received[key_version] == expected[key_version])
    unknown_pending = sorted(set(pending or ()) - ({key_version} if scoped_pending else set()))
    base = {"positions": positions, "pending": pending, "source_ids": selected, "canonical_acceptance": False,
            "boundary": "Selected fixture source versions only; no inferred supersession or pending scope."}
    if at_position is not None:
        base["boundary"] += " Historical intake and pending coverage are not reconstructed."
    if unknown_pending:
        return {**base, "status": "pending-intake", "branches": []}

    current, availability, bindings = {}, {}, {}
    for label, key in selected.items():
        if key not in processed:
            availability[label] = ("not-processed" if key in received else
                                   "not-in-prefix" if at_position is not None else "unknown-source")
            continue
        record = received[key]
        if record != expected[key]:
            availability[label] = "source-record-mismatch"
            continue
        availability[label] = "processed"
        current[label] = record["text"].encode()
        bindings[label] = {"source_id": key, "anchor": record["anchor"],
                           "source_record_sha256": inbox.source_record_digest(key, record)}
    if "source-record-mismatch" in availability.values():
        return {**base, "status": "source-record-mismatch", "source_availability": availability, "branches": []}
    report = pickup.project(query, stage="both", current=current)
    for branch in report["branches"]:
        for ref in branch["evidence"]:
            ref.update(bindings[ref["source"]])
    return {**report, **base, "status": "pickup-view", "source_availability": availability}
