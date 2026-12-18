"""Durable local source receipt and saved-patch commits; no worker or network calls."""

import argparse
from contextlib import closing, contextmanager
from difflib import unified_diff
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from scripts import provenance, source_search_text, workbench as wb


MAX_SOURCE_BYTES = 256 * 1024
MAX_BATCH_BYTES = 1024 * 1024
MAX_BATCH_SOURCES = 64
MAX_PREPARATION_BYTES = 128 * 1024
MAX_BATCH_INSPECTION_BYTES = 4 * 1024 * 1024
MAX_VERSION_QUOTE_CHECKS = 64
BATCH_INSPECTION_VERSION = "local-batch-inspection-v3"
MAX_COMMIT_BYTES = 1024 * 1024
PROJECTION_VERSION = 1
COMMIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS reconciliation_receipts (
    position INTEGER PRIMARY KEY,
    operation_id TEXT NOT NULL UNIQUE,
    request_digest TEXT NOT NULL,
    revision INTEGER NOT NULL
)
"""
# Keep the original table name so existing batch inspection receipts remain readable.
INSPECTION_RECEIPT_SCHEMA = """
CREATE TABLE IF NOT EXISTS batch_inspection_receipts (
    position INTEGER PRIMARY KEY REFERENCES reconciliation_receipts(position),
    inspection_sha256 TEXT NOT NULL
)
"""
REJECTION_SCHEMA = """
CREATE TABLE IF NOT EXISTS reconciliation_rejections (
    position INTEGER PRIMARY KEY,
    operation_id TEXT NOT NULL,
    base_position INTEGER NOT NULL
)
"""
STATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS reconciliation_state (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    position INTEGER NOT NULL,
    payload TEXT NOT NULL
)
"""
PROJECTION_SCHEMA = """
CREATE TABLE IF NOT EXISTS reader_projection (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    reconciliation_position INTEGER NOT NULL,
    intake_position INTEGER NOT NULL,
    payload TEXT NOT NULL
)
"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS source_inbox (
    position INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL
)
"""


def _sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _writer(path, *, create=False):
    path = Path(path).resolve()
    uri = path.as_uri() + ("?mode=rwc" if create else "?mode=rw")
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as db:
        if db.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
            raise ValueError("inbox could not enable rollback journaling")
        db.execute("PRAGMA synchronous=EXTRA")
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    _sync_directory(path.parent)


def _source_payload(source_id, source):
    payload = provenance.encoded(source)
    if len(payload.encode()) > MAX_SOURCE_BYTES:
        raise ValueError("source exceeds local inbox byte bound")
    wb.validate("#ID", source_id)
    wb.validate("#InboxSource", source)
    state = wb.new_state()
    wb.receive(state, source_id, source)
    if provenance.encoded(state["received"][source_id]) != payload:
        raise ValueError("inbox cannot silently drop source fields")
    return payload


def receive_batch(path, records):
    """Acknowledge a bounded ordered batch only after all its rows are durable."""
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_BATCH_SOURCES:
        raise ValueError("batch requires between 1 and 64 source records")
    if len(provenance.encoded(records).encode()) > MAX_BATCH_BYTES:
        raise ValueError("source batch exceeds local byte bound")
    payloads = []
    for record in records:
        if not isinstance(record, dict) or set(record) != {"source_id", "source"}:
            raise ValueError("batch record requires exactly source_id and source")
        key = record["source_id"]
        payloads.append((key, _source_payload(key, record["source"])))
    receipts = []
    with _writer(path, create=True) as db:
        db.execute(SCHEMA)
        for key, payload in payloads:
            row = db.execute("SELECT position, payload FROM source_inbox WHERE source_id = ?", (key,)).fetchone()
            if row is None:
                position = db.execute("INSERT INTO source_inbox(source_id, payload) VALUES (?, ?)", (key, payload)).lastrowid
            else:
                position, recorded = row
                if recorded != payload:
                    raise ValueError("source identity reused with different content")
            receipts.append({"source_id": key, "position": position, "status": "received-pending"})
    return receipts


def receive(path, source_id, source):
    """Return a receipt only after committing the immutable pending row."""
    return receive_batch(path, [{"source_id": source_id, "source": source}])[0]


def receive_markdown(path, markdown, *, anchor, scope):
    """Receive exact UTF-8 Markdown bytes under an explicitly supplied anchor."""
    with Path(markdown).open("rb") as stream:
        raw = stream.read(MAX_SOURCE_BYTES + 1)
    if len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("Markdown file exceeds local inbox byte bound")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("Markdown file must be UTF-8") from None
    content_sha256 = hashlib.sha256(raw).hexdigest()
    source_id = "markdown-" + state_digest({"anchor": anchor, "content_sha256": content_sha256})
    receipt = receive(path, source_id, {"kind": "document", "anchor": anchor, "scope": scope, "text": text})
    return {**receipt, "content_sha256": content_sha256}


def _has_table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _load_reconciliation(db):
    state = wb.new_state()
    position = 0
    if _has_table(db, "reconciliation_state"):
        row = db.execute("SELECT position, payload FROM reconciliation_state WHERE singleton = 1").fetchone()
        if row is not None:
            position, payload = row
            state.update(json.loads(payload, object_pairs_hook=provenance.unique_object))
    return position, state


def _load(db, *, check_intake=False):
    position, state = _load_reconciliation(db)
    if check_intake and state["received"]:
        raise ValueError("reconciliation payload contains source receipts")
    rows = db.execute("SELECT position, source_id, payload FROM source_inbox ORDER BY position")
    for index, (intake_position, source_id, payload) in enumerate(rows, 1):
        if check_intake and intake_position != index:
            raise ValueError(f"intake receipt sequence disagrees at position {index}")
        try:
            wb.receive(state, source_id, json.loads(payload, object_pairs_hook=provenance.unique_object))
            if check_intake and provenance.encoded(state["received"][source_id]) != payload:
                raise ValueError("stored source differs from canonical payload")
        except (ValueError, TypeError, KeyError, RecursionError):
            if not check_intake:
                raise
            raise ValueError(f"invalid stored source payload at intake position {index}") from None
    return position, state


def commit(path, operation_id, *, base_position, patch, batch, analysis, route, expected_state_sha256=None):
    """Atomically persist a validated ingestion patch and its idempotency receipt."""
    return _commit(path, operation_id, base_position=base_position, patch=patch, batch=batch,
                   analysis=analysis, route=route, expected_state_sha256=expected_state_sha256)


def _commit(path, operation_id, *, base_position, patch, batch, analysis, route,
            expected_state_sha256=None, inspection_sha256=None):
    if not isinstance(batch, list) or any(not isinstance(key, str) for key in batch):
        raise ValueError("batch must be a list of source IDs")

    def apply(state, args):
        return wb.commit(state, args["patch"], args["batch"], args["analysis"], args["route"])

    operands = _patch_operands("commit", patch, analysis, route, batch=batch, expected_state_sha256=expected_state_sha256)
    return _transition(path, operation_id, base_position, operands, apply, record_rejection=True,
                       inspection_sha256=inspection_sha256)


def maintain(path, operation_id, *, base_position, patch, analysis, route, expected_state_sha256=None):
    """Persist maintenance over already processed evidence, without source intake."""
    return _maintain(path, operation_id, base_position=base_position, patch=patch, analysis=analysis,
                     route=route, expected_state_sha256=expected_state_sha256)


def _maintain(path, operation_id, *, base_position, patch, analysis, route,
              expected_state_sha256=None, inspection_sha256=None):
    def apply(state, args):
        request = args["maintenance"]
        return wb.maintain(state, request["patch"], request["analysis"], request["route"])

    operands = _patch_operands("maintain", patch, analysis, route, expected_state_sha256=expected_state_sha256)
    return _transition(path, operation_id, base_position, operands, apply, record_rejection=True,
                       allow_no_change=True, inspection_sha256=inspection_sha256)


def _patch_operands(kind, patch, analysis, route, *, batch=None, expected_state_sha256=None):
    payload = {"patch": patch, "analysis": analysis, "route": route}
    operands = {**payload, "batch": batch} if kind == "commit" else {"maintenance": payload}
    if expected_state_sha256 is not None:
        operands["expected_state_sha256"] = expected_state_sha256
    return operands


def state_digest(state):
    return hashlib.sha256(provenance.encoded(state).encode()).hexdigest()


def source_record_digest(source_id, record):
    return state_digest({"source_id": source_id, "source": record})


def _recovery_operands(kind, payload, expected_state_sha256):
    operands = {kind: payload}
    if expected_state_sha256 is not None:
        operands["expected_state_sha256"] = expected_state_sha256
    return operands


def restore(path, operation_id, *, base_position, request, expected_state_sha256=None):
    """Persist a compensating restore without deleting source receipts or history."""
    return _transition(path, operation_id, base_position, _recovery_operands("restore", request, expected_state_sha256),
                       lambda state, args: wb.restore(state, args["restore"]))


def _recovery_preview_state(path, base_position, expected_state_sha256):
    if type(base_position) is not int or base_position < 0:
        raise ValueError("base_position must be a nonnegative commit position")
    saved = snapshot(path)
    if base_position != saved["reconciliation_position"]:
        raise ValueError("stale reconciliation position")
    state = saved["state"]
    if expected_state_sha256 is not None and expected_state_sha256 != state_digest(state):
        raise ValueError("inbox state changed since inspection")
    return state


def _recovery_preview(before, after, base_position, *, scope=None):
    report = {"status": "preview" if after != before else "no-change",
            "base_position": base_position, "expected_state_sha256": state_digest(before),
            "revision_before": before["revision"], "revision_after": after["revision"],
            **_transition_coverage(before, after),
            "boundary": "Read-only preview; no receipt written and no recovery operation authorized."}
    if scope is not None:
        report["reader_comparison"] = wb.compare_reader_views(before, after, scope=scope)
    return report


def preview_restore(path, *, base_position, request, expected_state_sha256=None, scope=None):
    """Review a saved restore request without committing."""
    before = _recovery_preview_state(path, base_position, expected_state_sha256)
    after = wb.restore(before, request)
    return {**_recovery_preview(before, after, base_position, scope=scope), "target_prefix": request["targetPosition"]}


def preview_replay(path, *, base_position, journal_position, base_revision, expected_state_sha256=None, scope=None):
    """Revalidate and preview exact replay without committing."""
    before = _recovery_preview_state(path, base_position, expected_state_sha256)
    after = wb.replay(before, journal_position, base_revision=base_revision)
    return {**_recovery_preview(before, after, base_position, scope=scope), "replayed_position": journal_position + 1}


def save_recovery_request(path, envelope, preview):
    """Save the reviewed request exclusively; no-change previews write nothing."""
    if preview["status"] != "preview":
        return False
    bound = {**envelope, "expected_state_sha256": preview["expected_state_sha256"]}
    payload = (provenance.encoded(bound) + "\n").encode()
    if len(payload) > MAX_COMMIT_BYTES:
        raise ValueError("bound recovery file exceeds local byte bound")
    with Path(path).open("xb") as stream:
        stream.write(payload)
    return True


def replay(path, operation_id, *, base_position, journal_position, base_revision, expected_state_sha256=None):
    """Persist exact replay of a recorded patch, not redelivery of its receipt."""
    operands = _recovery_operands("replay", {"journal_position": journal_position, "base_revision": base_revision},
                                  expected_state_sha256)
    return _transition(path, operation_id, base_position, operands,
                       lambda state, args: wb.replay(state, args["replay"]["journal_position"],
                                                     base_revision=args["replay"]["base_revision"]))


def _transition(path, operation_id, base_position, operands, apply, *, record_rejection=False,
                allow_no_change=False, inspection_sha256=None):
    wb.validate("#ID", operation_id)
    if type(base_position) is not int or base_position < 0:
        raise ValueError("base_position must be a nonnegative commit position")
    request = provenance.encoded({"base_position": base_position, **operands}).encode()
    if len(request) > MAX_COMMIT_BYTES:
        raise ValueError("commit exceeds local byte bound")
    digest = (hashlib.sha256(request).hexdigest() if inspection_sha256 is None
              else state_digest({"request": json.loads(request), "inspection_sha256": inspection_sha256}))
    rejection = None
    with _writer(path) as db:
        row = (db.execute("SELECT position, request_digest, revision FROM reconciliation_receipts WHERE operation_id = ?",
                          (operation_id,)).fetchone() if _has_table(db, "reconciliation_receipts") else None)
        if row is not None:
            position, recorded, revision = row
            if recorded != digest:
                raise ValueError("operation identity reused with different content")
        else:
            latest, state = _load(db)
            if base_position != latest:
                raise ValueError("stale reconciliation position")
            if "expected_state_sha256" in operands and operands["expected_state_sha256"] != state_digest(state):
                raise ValueError("inbox state changed since inspection")
            # Apply the exact serialized request used for the idempotency key.
            try:
                updated = apply(state, json.loads(request))
            except ValueError as error:
                if not record_rejection:
                    raise
                # Record only a confirmed patch rejection, not its request or exception text.
                db.execute(REJECTION_SCHEMA)
                db.execute("INSERT INTO reconciliation_rejections(operation_id, base_position) VALUES (?, ?)",
                           (operation_id, base_position))
                rejection = error
            else:
                if updated == state:
                    if allow_no_change:
                        return {"operation_id": operation_id, "position": latest,
                                "revision": state["revision"], "status": "no-change"}
                    raise ValueError("no state change; no operation receipt recorded")
                position, revision = latest + 1, updated["revision"]
                material = {key: value for key, value in updated.items() if key != "received"}
                db.execute(COMMIT_SCHEMA)
                db.execute(STATE_SCHEMA)
                db.execute("INSERT INTO reconciliation_receipts VALUES (?, ?, ?, ?)", (position, operation_id, digest, revision))
                if inspection_sha256 is not None:
                    db.execute(INSPECTION_RECEIPT_SCHEMA)
                    db.execute("INSERT INTO batch_inspection_receipts VALUES (?, ?)", (position, inspection_sha256))
                db.execute("INSERT INTO reconciliation_state VALUES (1, ?, ?) ON CONFLICT(singleton) DO UPDATE "
                           "SET position = excluded.position, payload = excluded.payload", (position, provenance.encoded(material)))
    if rejection is not None:
        raise rejection
    receipt = {"operation_id": operation_id, "position": position, "revision": revision, "status": "committed-locally"}
    if inspection_sha256 is not None:
        receipt["inspection_sha256"] = inspection_sha256
    return receipt


@contextmanager
def _reader(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        yield db


def _heads(db):
    # Durable commit receipts double as ordered invalidation markers.
    reconciliation = 0
    if _has_table(db, "reconciliation_receipts"):
        reconciliation, = db.execute("SELECT COALESCE(MAX(position), 0) FROM reconciliation_receipts").fetchone()
    intake, = db.execute("SELECT COALESCE(MAX(position), 0) FROM source_inbox").fetchone()
    return reconciliation, intake


def _cached(db):
    if not _has_table(db, "reader_projection"):
        return None
    row = db.execute("SELECT reconciliation_position, intake_position, payload FROM reader_projection WHERE singleton = 1").fetchone()
    if row is None:
        return None
    rec, intake, raw = row
    payload = json.loads(raw, object_pairs_hook=provenance.unique_object)
    if set(payload) == {"renderer_version", "projection"}:
        return rec, intake, payload["renderer_version"], payload["projection"]
    return rec, intake, None, payload  # Legacy unversioned render.


def _projection_freshness(heads, cached):
    if cached is None:
        return "missing"
    return "caught-up" if cached[:3] == (*heads, PROJECTION_VERSION) else "behind"


def _projection_status(heads, cached):
    def positions(pair):
        return dict(zip(("reconciliation", "intake"), pair))

    return {"status": _projection_freshness(heads, cached),
            "available": positions(heads), "projected": None if cached is None else positions(cached[:2]),
            "projection": None if cached is None else cached[3]}


def projection(path):
    """Read the cached projection and freshness markers from one snapshot."""
    with _reader(path) as db:
        return _projection_status(_heads(db), _cached(db))


def refresh_projection(path):
    """Coalesce pending invalidations into a latest local projection transaction."""
    with _writer(path) as db:
        heads, cached = _heads(db), _cached(db)
        if _projection_freshness(heads, cached) != "caught-up":
            position, state = _load(db)
            if position != heads[0]:
                raise ValueError("reconciliation state disagrees with durable commit markers")
            rendered = wb.project(state)
            payload = provenance.encoded({"renderer_version": PROJECTION_VERSION, "projection": rendered})
            db.execute(PROJECTION_SCHEMA)
            db.execute("INSERT INTO reader_projection VALUES (1, ?, ?, ?) ON CONFLICT(singleton) DO UPDATE "
                       "SET reconciliation_position = excluded.reconciliation_position, "
                       "intake_position = excluded.intake_position, payload = excluded.payload", (*heads, payload))
            cached = (*heads, PROJECTION_VERSION, rendered)
    return _projection_status(heads, cached)


def _entry_kind(entry):
    if entry["kind"] == "restore":
        return "restore"
    if entry["replayOf"] is not None:
        return "replay"
    if entry.get("maintenance", False):
        return "maintenance"
    return "patch" if entry["patch"]["operations"] else "processing-only"


def _transition_coverage(before, after):
    previous, current = set(before["processed"]), set(after["processed"])
    old_links, new_links = before["redirects"], after["redirects"]
    return {"processed": sorted(current - previous), "returned_to_pending": sorted(previous - current),
            "redirects_added": {key: value for key, value in new_links.items() if old_links.get(key) != value},
            "redirects_removed": {key: value for key, value in old_links.items() if new_links.get(key) != value},
            "scope_impact": wb.scope_impact(before, after),
            "historical_reference_changes": wb.historical_reference_changes(before, after)}


def explain(path, position, *, scope=None):
    """Read the recorded effect of one durable reconciliation position."""
    if type(position) is not int or position < 1:
        raise ValueError("reconciliation position must be a positive integer")
    with _reader(path) as db:
        latest, state = _load(db)
        if position > latest:
            raise ValueError("unknown reconciliation position")
        row = db.execute("SELECT operation_id, revision FROM reconciliation_receipts WHERE position = ?", (position,)).fetchone()
        inspection = (db.execute("SELECT inspection_sha256 FROM batch_inspection_receipts WHERE position = ?",
                                 (position,)).fetchone() if _has_table(db, "batch_inspection_receipts") else None)
    if row is None or len(state["journal"]) != latest:
        raise ValueError("reconciliation receipt disagrees with the journal")
    operation, revision = row
    before, after = (wb.historical_view(state, prefix) for prefix in (position - 1, position))
    entry = state["journal"][position - 1]
    if revision != after["revision"] or revision != entry["revision"]:
        raise ValueError("receipt revision disagrees with the journal")
    added = {key: value for key, value in after["claims"].items() if key not in before["claims"]}
    removed = {key: value for key, value in before["claims"].items() if key not in after["claims"]}
    # Redirect endpoints come from the adjacent views; history supplies immutable scope labels.
    coverage = _transition_coverage({**before, "history": state["history"]}, {**after, "history": state["history"]})
    kind = _entry_kind(entry)
    detail = {"position": position, "operation": operation, "kind": kind,
              "revision_before": before["revision"], "revision_after": revision,
              "added_claims": added, "removed_claims": removed,
              **coverage,
              "citation_impact": wb.citation_impact(before, after),
              "reused_active_citations": wb.reused_active_citations(before, after)}
    source_ids = set(coverage["processed"]) | set(coverage["returned_to_pending"])
    for claim in (*added.values(), *removed.values()):
        source_ids.update(citation["source"] for citation in claim["evidence"])
    if kind == "restore":
        detail["reason"] = entry["request"]["reason"]
        detail["target_prefix"] = entry["request"]["targetPosition"]
    else:
        detail["reason"] = entry["patch"]["rationale"]
        detail["accounting"] = entry["patch"]["accounting"]
        if kind == "replay":
            detail["replayed_position"] = entry["replayOf"] + 1
        for disposition in detail["accounting"].values():
            source_ids.update(citation["source"] for citation in disposition.get("basis", []))
    detail["source_anchors"] = {key: state["received"][key]["anchor"] for key in sorted(source_ids)}
    if inspection is not None:
        detail["inspection_sha256"] = inspection[0]
    if scope is not None:
        detail["reader_comparison"] = _compare_prefixes(state, position - 1, position, scope=scope)
    return detail


def activity(path, *, after=(0, 0), after_rejection=0):
    """Read durable activity since (reconciliation, intake) positions."""
    if len(after) != 2 or any(type(position) is not int or position < 0 for position in after):
        raise ValueError("activity cursor requires two nonnegative positions")
    if type(after_rejection) is not int or after_rejection < 0:
        raise ValueError("rejection cursor requires a nonnegative position")
    with _reader(path) as db:
        heads = _heads(db)
        rejection_head, rejections = 0, []
        if _has_table(db, "reconciliation_rejections"):
            rejection_head, = db.execute("SELECT COALESCE(MAX(position), 0) FROM reconciliation_rejections").fetchone()
            rejections = db.execute("SELECT position, operation_id, base_position FROM reconciliation_rejections "
                                    "WHERE position > ? ORDER BY position", (after_rejection,)).fetchall()
        if any(old > head for old, head in zip(after, heads)) or after_rejection > rejection_head:
            raise ValueError("inbox positions moved backwards; restart the watch")
        receipts = db.execute("SELECT position, source_id FROM source_inbox WHERE position > ? ORDER BY position",
                              (after[1],)).fetchall()
        commits = []
        if heads[0] > after[0]:
            position, payload = db.execute("SELECT position, payload FROM reconciliation_state WHERE singleton = 1").fetchone()
            journal = json.loads(payload)["journal"]
            if position != heads[0] or len(journal) != position:
                raise ValueError("reconciliation positions disagree with the journal")
            for number, operation, revision in db.execute(
                    "SELECT position, operation_id, revision FROM reconciliation_receipts WHERE position > ? ORDER BY position", (after[0],)):
                entry = journal[number - 1]
                if entry["revision"] != revision:
                    raise ValueError("receipt revision disagrees with the journal")
                commits.append({"position": number, "operation": operation, "revision": revision, "kind": _entry_kind(entry)})
            if len(commits) != heads[0] - after[0]:
                raise ValueError("missing reconciliation receipt")
        cached = _cached(db)
        projected = cached[:2] if cached is not None else None
    return {"positions": heads, "receipts": receipts, "commits": commits, "projected": projected,
            "rejection_position": rejection_head, "rejections": rejections,
            "projection_status": _projection_freshness(heads, cached)}


def pending(path, *, limit=20):
    """Read the pending intake backlog without exposing source payloads."""
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError("pending limit must be between 1 and 256")
    with _reader(path) as db:
        reconciliation, state = _load_reconciliation(db)
        _, intake = _heads(db)
        processed = set(state["processed"])
        rows = []
        total = 0
        for position, source_id in db.execute("SELECT position, source_id FROM source_inbox ORDER BY position"):
            if source_id in processed:
                continue
            total += 1
            if len(rows) < limit:
                rows.append({"position": position, "source_id": source_id})
    return {"positions": {"reconciliation": reconciliation, "intake": intake},
            "pending_count": total, "pending": rows, "truncated": total > limit}


def _check_inbox(db):
    if db.execute("PRAGMA quick_check(1)").fetchall() != [("ok",)]:
        raise ValueError("SQLite consistency check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("SQLite foreign key check failed")
    positions = _heads(db)
    position, state = _load(db, check_intake=True)
    if position != positions[0] or position != len(state["journal"]):
        raise ValueError("reconciliation head disagrees with journal or receipts")
    receipts = (list(db.execute("SELECT position, revision, operation_id, request_digest "
                               "FROM reconciliation_receipts ORDER BY position"))
                if _has_table(db, "reconciliation_receipts") else [])
    for index, (receipt, entry) in enumerate(zip(receipts, state["journal"], strict=True), 1):
        if receipt[:2] != (index, entry["revision"]):
            raise ValueError("reconciliation receipt disagrees with journal")
    if state["revision"] != (state["journal"][-1]["revision"] if position else 0):
        raise ValueError("reconciliation revision disagrees with journal")
    if not set(state["processed"]) <= state["received"].keys():
        raise ValueError("processed source is missing from the inbox")
    inspections = (list(db.execute("SELECT position, inspection_sha256 FROM batch_inspection_receipts ORDER BY position"))
                   if _has_table(db, "batch_inspection_receipts") else [])
    return positions, state, receipts, inspections


def _reconciliation_digest(state, receipts, inspections):
    return state_digest({"version": "doozer-reconciliation-v1",
                         "state": {key: value for key, value in state.items() if key != "received"},
                         "receipts": receipts, "inspections": inspections})


def _intake_digest(state):
    # _load inserts receipts in position order; _check_inbox rejects gaps.
    digest = hashlib.sha256(b"doozer-intake-v1\n")
    for key, source in state["received"].items():
        digest.update((provenance.encoded([key, source]) + "\n").encode())
    return digest.hexdigest()


def _check_fingerprints(report, *, expected_intake_sha256=None, expected_reconciliation_sha256=None, expected_report=None):
    if expected_report is not None:
        if expected_intake_sha256 is not None or expected_reconciliation_sha256 is not None:
            raise ValueError("use an expected report or individual fingerprints, not both")
        if not isinstance(expected_report, dict):
            raise ValueError("invalid expected inbox report")
        positions = expected_report.get("positions")
        fingerprints = [expected_report.get(key) for key in ("intake_sha256", "reconciliation_sha256")]
        if (not isinstance(positions, dict) or set(positions) != {"reconciliation", "intake"}
                or any(type(value) is not int or value < 0 for value in positions.values())
                or any(not isinstance(value, str) or len(value) != 64
                       or any(char not in "0123456789abcdef" for char in value) for value in fingerprints)):
            raise ValueError("expected inbox report requires both positions and fingerprints")
        expected_intake_sha256, expected_reconciliation_sha256 = fingerprints
        if positions != report["positions"]:
            raise ValueError("inbox positions do not match the expected report")
    if expected_intake_sha256 is not None and report["intake_sha256"] != expected_intake_sha256:
        raise ValueError("intake fingerprint does not match")
    if expected_reconciliation_sha256 is not None and report["reconciliation_sha256"] != expected_reconciliation_sha256:
        raise ValueError("reconciliation fingerprint does not match")


def _snapshot_fingerprints(positions, state, receipts, inspections):
    return {"positions": dict(zip(("reconciliation", "intake"), positions)),
            "intake_sha256": _intake_digest(state),
            "reconciliation_sha256": _reconciliation_digest(state, receipts, inspections)}


def check_inbox(path, *, audit_journal=False, expected_intake_sha256=None, expected_reconciliation_sha256=None,
                expected_report=None):
    """Check SQLite and local receipt/journal consistency without modifying the inbox."""
    with _reader(path) as db:
        positions, state, receipts, inspections = _check_inbox(db)
    result = {"status": "inbox-consistent", **_snapshot_fingerprints(positions, state, receipts, inspections)}
    _check_fingerprints(result, expected_intake_sha256=expected_intake_sha256,
                        expected_reconciliation_sha256=expected_reconciliation_sha256, expected_report=expected_report)
    if audit_journal:
        wb.audit_journal(state)
        result["journal_audit"] = "rebuilt-in-memory"
    return result


def backup(path, output, *, audit_journal=False, expected_report=None):
    """Copy one consistent SQLite inbox to a new local file, without replacing anything."""
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"backup output already exists: {output}")
    with TemporaryDirectory(prefix=".doozer-backup-", dir=output.parent) as directory:
        staged = Path(directory) / "inbox.sqlite"
        with closing(sqlite3.connect(staged)) as target:
            with _reader(path) as source:
                positions = _heads(source)  # Pin the read snapshot before copying any pages.
                source.backup(target)
            copied_positions, state, receipts, inspections = _check_inbox(target)
            if copied_positions != positions:
                raise ValueError("SQLite backup did not pass consistency checks")
        result = {"status": "backup-created", **_snapshot_fingerprints(copied_positions, state, receipts, inspections)}
        _check_fingerprints(result, expected_report=expected_report)
        if audit_journal:
            wb.audit_journal(state)
        staged.chmod(0o600)
        with staged.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(staged, output)  # Atomic publication, including refusal of a racing destination.
        _sync_directory(output.parent)
    if audit_journal:
        result["journal_audit"] = "rebuilt-in-memory"
    return result


def snapshot(path, *, include_inspections=False):
    """Read reconciliation state and optional inspection hashes in one snapshot."""
    with _reader(path) as db:
        position, state = _load(db)
        result = {"state": state, "reconciliation_position": position, "status": "receipt-snapshot", "network_calls": 0}
        if include_inspections:
            result["inspection_hashes"] = (dict(db.execute("SELECT position, inspection_sha256 FROM batch_inspection_receipts"))
                                           if _has_table(db, "batch_inspection_receipts") else {})
    return result


def prepare_batch(path, source_ids, *, evidence_ids=(), nominate_evidence=False, compare_pair=None, citations_only=False):
    """Prepare a local read-only starting point for a saved reconciliation patch."""
    return _prepare_batch(snapshot(path), source_ids, evidence_ids,
                          nominate_evidence=nominate_evidence, compare_pair=compare_pair, citations_only=citations_only)


def _retained_source_view(source):
    record = source.copy()
    if "excerpts" in record:
        wb.citation_passages(record)
        del record["text"]  # The joined index is not a contiguous quotation.
    return record


def _selected_pending(state, source_ids):
    if (not isinstance(source_ids, list) or not 1 <= len(source_ids) <= MAX_BATCH_SOURCES
            or any(not isinstance(key, str) for key in source_ids) or len(set(source_ids)) != len(source_ids)):
        raise ValueError("select between 1 and 64 distinct pending source IDs")
    pending_ids = state["received"].keys() - set(state["processed"])
    if not set(source_ids) <= pending_ids:
        raise ValueError("selected sources must all be durably received and pending")
    return pending_ids


def _prepare_batch(saved, source_ids, evidence_ids=(), *, nominate_evidence=False, compare_pair=None, citations_only=False):
    if citations_only and compare_pair is None:
        raise ValueError("citation-only preparation requires a version pair")
    state = saved["state"]
    pending_ids = _selected_pending(state, source_ids)
    received = state["received"]
    processed = set(state["processed"])
    if (not isinstance(evidence_ids, (list, tuple)) or len(evidence_ids) > MAX_BATCH_SOURCES
            or any(not isinstance(key, str) for key in evidence_ids) or len(set(evidence_ids)) != len(evidence_ids)):
        raise ValueError("select at most 64 distinct evidence source IDs")
    if not set(evidence_ids) <= processed:
        raise ValueError("additional evidence must already be processed")
    claims = [state["claims"][key] for key in sorted(state["claims"])]
    cited = {c["source"] for claim in claims for c in claim["evidence"]}
    extra = set(evidence_ids) - cited
    shown = set(source_ids) | cited | extra
    parents = {received[key]["replyTo"] for key in shown if "replyTo" in received[key]}
    reply_context = {key: wb.recorded_reply_context(received, processed, key) for key in sorted(parents - shown)}
    prepared = {"commit_binding": {"base_position": saved["reconciliation_position"], "batch": source_ids,
                                   "expected_state_sha256": state_digest(state)},
                "base_revision": state["revision"], "current_claims": claims,
                "incoming": {key: _retained_source_view(received[key]) for key in source_ids},
                "cited_sources": {key: _retained_source_view(received[key]) for key in sorted(cited)},
                "reply_context": reply_context, "other_pending_count": len(pending_ids) - len(source_ids),
                "boundary": "Local preparation only. Reply context is not a citation. Unselected pending text is withheld; no processing occurred."}
    if extra:
        prepared["additional_evidence"] = {key: _retained_source_view(received[key]) for key in sorted(extra)}
    if nominate_evidence:
        terms = set().union(*(wb.discovery_terms(received[key]["text"]) for key in source_ids
                              if received[key]["kind"] != "projection"))
        prepared["evidence_nominations"] = _rank_sources(state, terms, cited=cited, limit=8, exclude=shown)
    if compare_pair is not None:
        if (not isinstance(compare_pair, (list, tuple)) or len(compare_pair) != 2
                or any(not isinstance(key, str) for key in compare_pair)):
            raise ValueError("select one processed and one incoming version ID")
        before_id, after_id = compare_pair
        if before_id not in cited | extra or after_id not in source_ids:
            raise ValueError("version comparison requires shown processed evidence and selected incoming text")
        compare = _compare_source_citations if citations_only else _compare_source_text
        prepared["source_comparison"] = compare(state, before_id, after_id, pending_after=True)
    if len(provenance.encoded(prepared).encode()) > MAX_PREPARATION_BYTES:
        raise ValueError("batch preparation exceeds local byte bound; no evidence was trimmed")
    return prepared


def _batch_validator_fingerprints():
    paths = (Path(__file__), Path(wb.__file__), Path(provenance.__file__), wb.CONTRACTS, wb.ROOT / "flake.lock")
    return {str(path.relative_to(wb.ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def inspect_batch(path, prepared, proposal, *, query=None, scope=None):
    """Preview a saved reconciliation request without writing to the inbox."""
    return _inspect_batch_snapshot(snapshot(path), prepared, proposal, query=query, scope=scope)


def _inspect_batch_snapshot(saved, prepared, proposal, *, query=None, scope=None):
    if not isinstance(proposal, dict) or set(proposal) != {"patch", "analysis", "route"}:
        raise ValueError("proposal requires exactly patch, analysis, and route")
    binding = prepared["commit_binding"]
    extra = list(prepared.get("additional_evidence", {}))
    comparison = prepared.get("source_comparison")
    pair = (comparison["before_id"], comparison["after_id"]) if comparison is not None else None
    citations_only = comparison is not None and comparison.get("mode") == "citations-only"
    if (binding["expected_state_sha256"] != state_digest(saved["state"])
            or prepared != _prepare_batch(saved, binding["batch"], extra,
                                          nominate_evidence="evidence_nominations" in prepared, compare_pair=pair,
                                          citations_only=citations_only)):
        raise ValueError("batch preparation no longer matches this inbox")
    request = {**binding, **proposal}
    if len(provenance.encoded(request).encode()) > MAX_COMMIT_BYTES:
        raise ValueError("commit exceeds local byte bound")
    patch, analysis, route = (proposal[key] for key in ("patch", "analysis", "route"))
    state = saved["state"]
    updated = wb.commit(state, patch, binding["batch"], analysis, route)
    cited = {c["source"] for claim in analysis["assertions"] for c in claim["evidence"]}
    cited.update(c["source"] for op in patch["operations"] if op["op"] == "add" for c in op["assertion"]["evidence"])
    cited.update(c["source"] for disposition in patch["accounting"].values() for c in disposition.get("basis", []))
    if not cited <= prepared["incoming"].keys() | prepared["cited_sources"].keys() | set(extra):
        raise ValueError("proposal cites a source outside the prepared batch context")
    report = {"version": BATCH_INSPECTION_VERSION, "request": request,
              "validator_sha256": _batch_validator_fingerprints(),
              "before": wb.project(state), "after": wb.project(updated),
              "scope_impact": wb.scope_impact(state, updated),
              "citation_impact": wb.citation_impact(state, updated),
              "reused_active_citations": wb.reused_active_citations(state, updated),
              "recovery": wb.rehearse_recovery(state, updated),
              "semantic_judgment": "not-evaluated", "status": "inspected-in-isolated-copy"}
    if comparison is not None:
        report["source_comparison"] = comparison
        report["version_quote_check"] = _version_quote_check(state, *pair)
        report["source_usage_impact"] = _source_usage_delta(state, updated, comparison["anchor"])
    if query is not None or scope is not None:
        report["reader_comparison"] = wb.compare_reader_views(state, updated, query, scope=scope)
    report["inspection_sha256"] = state_digest(report)
    if len(json.dumps(report, indent=2).encode()) + 1 > MAX_BATCH_INSPECTION_BYTES:
        raise ValueError("batch inspection exceeds local byte bound")
    return report


def _projection_echo_match(state, cited_ids, source_id):
    incoming = state["received"][source_id]
    if (set(incoming) != {"kind", "text", "anchor", "scope", "derivedFrom"}
            or incoming["kind"] != "projection" or len(incoming["derivedFrom"]) != 1):
        return None, "not-a-single-input-whole-projection"
    parent_id, = incoming["derivedFrom"]
    if parent_id not in cited_ids:
        return None, "input-not-in-active-citations"
    parent = state["received"][parent_id]
    if parent["kind"] == "projection" or "excerpts" in parent or "text" not in parent:
        return None, "input-not-a-whole-source"
    if parent["text"] != incoming["text"] or parent["scope"] != incoming["scope"]:
        return None, "text-or-scope-mismatch"
    citation = {"source": parent_id, "quote": incoming["text"]}
    matches = [claim for claim in state["claims"].values() if claim["scope"] == incoming["scope"]
               and claim["text"] == incoming["text"] and citation in claim["evidence"]]
    if len(matches) != 1:
        return None, "ambiguous-active-match" if matches else "no-exact-active-match"
    claim, = matches
    return (claim, citation), None


def preview_projection_echoes(path, source_ids):
    """Select only exact echo matches from a bounded set of pending sources."""
    saved = snapshot(path)
    state = saved["state"]
    _selected_pending(state, source_ids)
    cited_ids = {ref["source"] for claim in state["claims"].values() for ref in claim["evidence"]}
    cited_ids.intersection_update(state["processed"])
    claims, accounting, held = {}, {}, {}
    for source_id in source_ids:
        match, reason = _projection_echo_match(state, cited_ids, source_id)
        if match is None:
            held[source_id] = reason
            continue
        claim, citation = match
        claims[claim["id"]] = claim
        accounting[source_id] = {"mode": "dependent-no-op", "claims": [claim["id"]],
                                 "reason": "Same whole text and exact scope as the declared source and active claim.",
                                 "basis": [citation]}
    eligible = list(accounting)
    inspection = None
    if eligible:
        proposal = {"analysis": {"assertions": list(claims.values())}, "route": {"action": "analyze"},
                    "patch": {"baseRevision": state["revision"], "operations": [],
                              "rationale": "A declared projection repeats retained guidance without adding evidence.",
                              "accounting": accounting}}
        inspection = _inspect_batch_snapshot(saved, _prepare_batch(saved, eligible), proposal)
    return {"eligible_ids": eligible, "held_ids": list(held), "held_reasons": held, "inspection": inspection}


def preview_projection_echo(path, source_id):
    """Inspect a processing-only choice for a narrowly defined exact projection echo."""
    return preview_projection_echoes(path, [source_id])["inspection"]


def apply_batch(path, operation_id, report, *, inspection_sha256):
    """Commit the exact request in an explicitly selected local inspection."""
    if (not isinstance(report, dict) or report.get("version") != BATCH_INSPECTION_VERSION
            or report.get("inspection_sha256") != inspection_sha256
            or state_digest({key: value for key, value in report.items() if key != "inspection_sha256"}) != inspection_sha256):
        raise ValueError("exact batch inspection hash required")
    if report.get("validator_sha256") != _batch_validator_fingerprints():
        raise ValueError("batch validator changed since inspection; inspect again")
    request = report.get("request")
    if (not isinstance(request, dict) or set(request) != {"base_position", "expected_state_sha256", "batch", "patch", "analysis", "route"}
            or not isinstance(request["expected_state_sha256"], str)):
        raise ValueError("batch inspection requires a snapshot-bound request")
    return _commit(path, operation_id, **request, inspection_sha256=inspection_sha256)


def inspection_receipts(path, *, after=0, limit=20):
    """List original inspection receipts in reconciliation order, without reading payloads."""
    if type(after) is not int or not 0 <= after <= 2**63 - 1:
        raise ValueError("inspection receipt cursor must be a nonnegative SQLite position")
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError("inspection receipt limit must be between 1 and 256")
    with _reader(path) as db:
        rows = (db.execute("SELECT position, operation_id, revision, inspection_sha256 "
                           "FROM batch_inspection_receipts JOIN reconciliation_receipts USING (position) "
                           "WHERE position > ? ORDER BY position LIMIT ?", (after, limit + 1)).fetchall()
                if _has_table(db, "batch_inspection_receipts") else [])
    receipts = [{"position": position, "operation_id": operation, "revision": revision, "inspection_sha256": digest}
                for position, operation, revision, digest in rows[:limit]]
    return {"receipts": receipts, "next_after": receipts[-1]["position"] if len(rows) > limit else None}


def verify_inspection(path, position, report):
    """Match a saved hashed payload to an original durable receipt, without applying it."""
    if position is not None and (type(position) is not int or position < 1):
        raise ValueError("reconciliation position must be a positive integer")
    if not isinstance(report, dict):
        raise ValueError("inspection does not match the recorded hash")
    # Maintenance hashes the nested payload; batch hashes all fields except the digest.
    payload = (report["inspection"] if "inspection" in report else
               {key: value for key, value in report.items() if key != "inspection_sha256"})
    digest = state_digest(payload) if isinstance(payload, dict) else None
    if digest is None or digest != report.get("inspection_sha256"):
        raise ValueError("inspection does not match the recorded hash")
    with _reader(path) as db:
        rows = []
        if _has_table(db, "batch_inspection_receipts"):
            query = ("SELECT position, operation_id, inspection_sha256 FROM batch_inspection_receipts "
                     "JOIN reconciliation_receipts USING (position)")
            if position is None:
                rows = db.execute(query + " WHERE inspection_sha256 = ? LIMIT 2", (digest,)).fetchall()
            else:
                rows = db.execute(query + " WHERE position = ?", (position,)).fetchall()
    if not rows:
        raise ValueError("no inspection recorded for this report or position")
    if len(rows) != 1:
        raise ValueError("multiple receipts match this inspection; specify a position")
    position, operation, recorded = rows[0]
    if recorded != digest:
        raise ValueError("inspection does not match the recorded hash")
    return {"status": "matches-recorded-inspection", "position": position,
            "operation_id": operation, "inspection_sha256": digest}


def verify_recovery(path, operation_id, kind, envelope):
    """Check a saved recovery request against its durable operation receipt."""
    fields = {"restore": {"request"}, "replay": {"journal_position", "base_revision"}}
    if kind not in fields or not isinstance(envelope, dict):
        raise ValueError("expected a restore or replay request envelope")
    required = fields[kind] | {"base_position"}
    if set(envelope) - {"expected_state_sha256"} != required:
        raise ValueError("unexpected recovery request fields")
    payload = envelope["request"] if kind == "restore" else {key: envelope[key] for key in fields[kind]}
    operands = _recovery_operands(kind, payload, envelope.get("expected_state_sha256"))
    return _verify_request(path, operation_id, kind, envelope["base_position"], operands, "recovery")


def verify_patch_request(path, operation_id, kind, envelope):
    """Match a direct commit or maintain request, not an apply-inspection receipt."""
    if kind not in ("commit", "maintain") or not isinstance(envelope, dict):
        raise ValueError("expected a commit or maintain request envelope")
    required = {"base_position", "patch", "analysis", "route"}
    if kind == "commit":
        required.add("batch")
    if set(envelope) - {"expected_state_sha256"} != required:
        raise ValueError("unexpected patch request fields")
    operands = _patch_operands(kind, **{key: value for key, value in envelope.items() if key != "base_position"})
    return _verify_request(path, operation_id, kind, envelope["base_position"], operands, "patch-request")


def _verify_request(path, operation_id, kind, base_position, operands, label):
    digest = state_digest({"base_position": base_position, **operands})
    with _reader(path) as db:
        row = (db.execute("SELECT position, revision, request_digest FROM reconciliation_receipts WHERE operation_id = ?",
                          (operation_id,)).fetchone() if _has_table(db, "reconciliation_receipts") else None)
    if row is None or row[2] != digest:
        subject = "recovery request" if label == "recovery" else "patch request"
        raise ValueError(f"{subject} does not match a recorded receipt")
    return {"status": f"matches-recorded-{label}", "kind": kind, "operation_id": operation_id,
            "position": row[0], "revision": row[1]}


def _read_bounded_json(path, limit):
    with Path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("input file exceeds local byte bound")
    return json.loads(raw, object_pairs_hook=provenance.unique_object)


def _reader_state(path, at_position=None):
    with _reader(path) as db:
        position, state = _load(db)
        _, intake = _heads(db)
    if at_position is None:
        return state, {"reconciliation": position, "intake": intake}
    return wb.reconciliation_prefix(state, at_position), {"reconciliation": at_position, "intake": None}


def _reader_result(result, positions):
    if positions["intake"] is None:
        if "pending" in result:
            result["pending"] = None
        lineage_sources = result.get("declared_lineage", {}).get("sources", {})
        for entries in (result.get("reply_context", {}), result.get("derivation_inputs", {}), lineage_sources):
            for entry in entries.values():
                if entry["status"] == "missing":
                    entry["status"] = "not-in-prefix"
        result["position_boundary"] = "Recorded reconciliation prefix only; historical intake and pending coverage are not reconstructed."
    return {**result, "positions": positions}


def _record_bound_evidence(state, claim_id, *, locate_quotes=False, lineage=False):
    result = wb.claim_evidence(state, claim_id, locate_quotes=locate_quotes, lineage=lineage)
    for citation in result["citations"]:
        if "quote_locations" in citation:
            key = citation["source"]
            citation["source_record_sha256"] = source_record_digest(key, state["received"][key])
    return result


def evidence(path, claim_id, *, at_position=None, locate_quotes=False, follow_reference=False, lineage=False):
    state, positions = _reader_state(path, at_position)

    def trail(key):
        return _reader_result(_record_bound_evidence(state, key, locate_quotes=locate_quotes, lineage=lineage), positions)

    result = trail(claim_id)
    if follow_reference:
        path_ids = wb.reference_path(state, claim_id) if result["status"] == "historical-claim" else []
        target = state["claims"].get(path_ids[-1]) if len(path_ids) > 1 else None
        result["reference_path"] = path_ids if len(path_ids) > 1 else []
        result["resolved_reference"] = trail(target["id"]) if target is not None else None
        result["missing_exact_citations"] = (wb.missing_exact_citations(result["claim"], target)
                                             if target is not None else None)
        result["reference_boundary"] = "Recorded navigation only. The target does not establish applicability to the original scope."
    return result


def claim_timeline(path, claim_id):
    """Show changes in active membership or reference resolution for an exact ID."""
    wb.validate("#ID", claim_id)
    saved = snapshot(path)
    state = saved["state"]
    position = saved["reconciliation_position"]
    events = []
    if claim_id in state["history"]:
        def reference(view):
            target = wb.resolve(view, claim_id)
            return {"active": claim_id in view["claims"], "resolves_to": target["id"] if target else None}

        before = reference(wb.historical_view(state, 0))
        for index, entry in enumerate(state["journal"], 1):
            view = wb.historical_view(state, index)
            after = reference(view)
            if after != before:
                events.append({"position": index, "revision": view["revision"], "kind": _entry_kind(entry),
                               "before": before, "after": after})
            before = after
    return {"claim_id": claim_id, "status": "known-claim" if claim_id in state["history"] else "unknown-claim",
            "reconciliation_position": position, "events": events,
            "boundary": "Recorded membership and reference changes only; not a source-time history or a truth verdict."}


def _source_status(state, source_id, at_position):
    if source_id not in state["received"]:
        return "unknown-source" if at_position is None else "not-in-prefix"
    return "processed" if source_id in state["processed"] else "pending"


def source_versions(path, anchor, *, limit=20, with_usage=False, at_position=None):
    """List locally received versions at an exact anchor without selecting one."""
    if not isinstance(anchor, str) or not anchor.strip():
        raise ValueError("source versions require a nonempty exact anchor")
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError("source version limit must be between 1 and 256")
    if at_position is None:
        with _reader(path) as db:
            reconciliation, state = _load(db)
            _, intake = _heads(db)
            versions, total = _version_rows(state, anchor, limit, db.execute(
                "SELECT position, source_id FROM source_inbox ORDER BY position"), unprocessed="pending")
        positions = {"reconciliation": reconciliation, "intake": intake}
        order = "Local receipt order only"
    else:
        state, positions = _reader_state(path, at_position)
        versions, total = _version_rows(state, anchor, limit, ((None, key) for key in sorted(state["received"])),
                                        unprocessed="not-processed")
        order = "Reconciliation-visible versions in source ID order only"
    result = {"anchor": anchor, "versions": versions, "version_count": total, "truncated": total > limit,
              "boundary": f"{order}; shared anchors and recency do not establish supersession or authority."}
    if with_usage:
        counts = {row["source_id"]: {"active": 0, "historical": 0} for row in versions}
        for source_id, membership, _, _ in _claim_citations(state, counts.keys()):
            counts[source_id][membership] += 1
        for row in versions:
            row["citing_claim_counts"] = counts[row["source_id"]]
        result["usage_boundary"] = "Distinct directly citing claims only; historical citations can remain after restore reopens processing."
    return _reader_result(result, positions)


def _version_rows(state, anchor, limit, receipts, *, unprocessed):
    processed = set(state["processed"])
    versions = []
    total = 0
    for position, key in receipts:
        if state["received"][key]["anchor"] != anchor:
            continue
        total += 1
        if len(versions) < limit:
            versions.append({"source_id": key, "intake_position": position,
                             "status": "processed" if key in processed else unprocessed})
    return versions, total


def compare_sources(path, before_id, after_id, *, at_position=None, pending_after=False, check_citations=False,
                    citations_only=False):
    """Compare selected records at one anchor without inferring supersession."""
    if pending_after and at_position is not None:
        raise ValueError("pending comparison requires the current inbox, not a reconciliation prefix")
    for key in (before_id, after_id):
        wb.validate("#ID", key)
    if before_id == after_id:
        raise ValueError("select two distinct source IDs")
    state, positions = _reader_state(path, at_position)
    compare = _compare_source_citations if citations_only else _compare_source_text
    result = compare(state, before_id, after_id, pending_after=pending_after)
    if check_citations or citations_only:
        result["version_quote_check"] = _version_quote_check(state, before_id, after_id)
    return _reader_result(result, positions)


def _source_comparison_pair(state, before_id, after_id, *, pending_after):
    before_status, after_status = (_source_status(state, key, None) for key in (before_id, after_id))
    if pending_after:
        if (before_status, after_status) != ("processed", "pending"):
            raise ValueError("pending comparison requires a processed before source and a pending after source")
    elif (before_status, after_status) != ("processed", "processed"):
        raise ValueError("source comparison requires two processed sources")
    before, after = (state["received"][key] for key in (before_id, after_id))
    if before["anchor"] != after["anchor"]:
        raise ValueError("source comparison requires the same exact anchor")
    return {"anchor": before["anchor"], "before_id": before_id, "after_id": after_id,
            "before_status": before_status, "after_status": after_status}


def _compare_source_citations(state, before_id, after_id, *, pending_after):
    pair = _source_comparison_pair(state, before_id, after_id, pending_after=pending_after)
    return {**pair, "mode": "citations-only",
            "boundary": "Citation comparison only; no text diff or supersession inference."}


def _compare_source_text(state, before_id, after_id, *, pending_after):
    pair = _source_comparison_pair(state, before_id, after_id, pending_after=pending_after)
    before, after = (state["received"][key] for key in (before_id, after_id))
    if "excerpts" in before or "excerpts" in after:
        raise ValueError("source comparison requires whole retained text; inspect excerpts separately")
    left, right = (source["text"].splitlines(keepends=True) for source in (before, after))
    if max(len(left), len(right)) > 2048:
        raise ValueError("source comparison exceeds the local line limit")
    return {**pair, "diff": list(unified_diff(left, right, fromfile=before_id, tofile=after_id)),
            "boundary": "Caller-selected text comparison; order does not establish supersession or authority."}


def _version_quote_check(state, before_id, after_id):
    """Check active before-source quotes against single retained passages."""
    after = state["received"][after_id]
    passages = wb.citation_passages(after)
    excerpted = "excerpts" in after
    miss_key = "not_observed_quotes" if excerpted else "missing_quotes"
    locate = after_id in state["processed"]
    rows = []
    checked = 0
    truncated = False
    for key, claim in sorted(state["claims"].items()):
        quotes = sorted({c["quote"] for c in claim["evidence"] if c["source"] == before_id})
        remaining = MAX_VERSION_QUOTE_CHECKS - checked
        selected = quotes[:remaining]
        if selected:
            present = [quote for quote in selected if any(quote in passage for passage in passages)]
            row = {"claim_id": key, "scope": claim["scope"], "checked_quotes": len(selected),
                   miss_key: len(selected) - len(present)}
            if locate:
                row["after_quote_locations"] = [
                    {"quote_sha256": hashlib.sha256(quote.encode()).hexdigest(), **wb.quote_locations(after, quote)}
                    for quote in present]
            rows.append(row)
            checked += len(selected)
        if len(quotes) > remaining:
            truncated = True
            break
    return {"claims": rows, "truncated": truncated,
            **({"after_source_record_sha256": source_record_digest(after_id, after)} if locate else {}),
            **({"after_coverage": "retained-excerpts",
                "coverage_boundary": "A miss in retained excerpts does not establish absence from the original."}
               if excerpted else {}),
            "boundary": "Literal occurrence only, not support or supersession. Existing citations are unchanged."}


def show_source(path, source_id, *, at_position=None):
    """Display one processed record, preserving retained excerpt boundaries."""
    wb.validate("#ID", source_id)
    state, positions = _reader_state(path, at_position)
    status = _source_status(state, source_id, at_position)
    result = {"source_id": source_id, "status": status, "record": None,
              "boundary": "Retained source only; not a verdict about authority or support."}
    if status == "processed":
        record = state["received"][source_id]
        result.update(record=_retained_source_view(record), source_record_sha256=source_record_digest(source_id, record))
    return _reader_result(result, positions)


def source_span(path, source_id, *, start, end, expected_source_record_sha256, at_position=None):
    """Read a processed whole-text range or a range inside one retained excerpt."""
    wb.validate("#ID", source_id)
    expected = expected_source_record_sha256
    if not isinstance(expected, str) or len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("expected source record hash must be a lowercase SHA-256")
    if type(start) is not int or type(end) is not int or not 0 <= start < end:
        raise ValueError("source span requires 0 <= start < end")
    state, positions = _reader_state(path, at_position)
    status = _source_status(state, source_id, at_position)
    result = {"source_id": source_id, "status": status, "startByte": start, "endByte": end,
              "boundary": "Literal retained text only; not a verdict about authority or support."}
    if status != "processed":
        return _reader_result(result, positions)
    record = state["received"][source_id]
    if source_record_digest(source_id, record) != expected:
        return _reader_result({**result, "status": "source-record-mismatch"}, positions)
    excerpt_info = {}
    if "excerpts" in record:
        wb.citation_passages(record)
        excerpt = next((row for row in record["excerpts"] if row["startByte"] <= start < end <= row["endByte"]), None)
        if excerpt is None:
            return _reader_result({**result, "status": "range-not-retained"}, positions)
        offset = excerpt["startByte"]
        raw = excerpt["text"].encode()
        excerpt_info = {"basis": "recorded-source-bytes",
                        "excerpt": {key: excerpt[key] for key in ("startByte", "endByte", "sha256")}}
    else:
        offset, raw = 0, record["text"].encode()
        if end > len(raw):
            return _reader_result({**result, "status": "invalid-byte-range"}, positions)
    try:
        quote = raw[start - offset:end - offset].decode()
    except UnicodeDecodeError:
        return _reader_result({**result, "status": "invalid-byte-range"}, positions)
    return _reader_result({**result, "status": "source-span", "anchor": record["anchor"],
                           "source_record_sha256": expected, "quote": quote, **excerpt_info}, positions)


def _source_processing_history(state, source_id):
    events = []
    for position, entry in enumerate(state["journal"], 1):
        if entry["kind"] == "patch" and source_id in entry["batch"]:
            disposition = entry["patch"]["accounting"][source_id]
            events.append({"position": position, "kind": _entry_kind(entry), "status": "processed",
                           "disposition": {key: disposition[key] for key in ("mode", "claims", "reason")}})
        elif entry["kind"] == "restore":
            before = source_id in entry["beforeProcessed"]
            after = source_id in wb.historical_view(state, position)["processed"]
            if before != after:
                events.append({"position": position, "kind": "restore", "status": "processed" if after else "pending"})
    return events


def _effective_source_processing(state, source_ids):
    """Find processing records on the effective branch of the selected prefix."""
    remaining = set(source_ids)
    journal = state["journal"]
    position = len(journal)
    result = {}
    while position and remaining:
        entry = journal[position - 1]
        if entry["kind"] == "restore":
            position = entry["request"]["targetPosition"]
            continue
        accounting = entry["patch"]["accounting"]
        for key in remaining.intersection(entry["batch"]):
            result[key] = {"position": position, "kind": _entry_kind(entry), "mode": accounting[key]["mode"]}
        remaining.difference_update(entry["batch"])
        position -= 1
    return result


def _effective_processing_basis(state, source_id, at_position):
    """Locate the effective accounting basis without exposing other branches' text."""
    if _source_status(state, source_id, at_position) != "processed":
        return None
    result = _effective_source_processing(state, {source_id}).get(source_id)
    if result is None or result["mode"] != "dependent-no-op":
        return result
    entry = state["journal"][result["position"] - 1]
    accounting = entry["patch"]["accounting"][source_id]
    basis = accounting["basis"]
    citations = []
    for item in basis[:8]:
        key = item["source"]
        status = _source_status(state, key, at_position)
        row = {"source_id": key, "status": status}
        if status == "processed":
            source = state["received"][key]
            row.update(anchor=source["anchor"], source_record_sha256=source_record_digest(key, source),
                       quote_locations=wb.quote_locations(source, item["quote"]))
        citations.append(row)
    claim_ids = accounting["claims"]
    claims = [{"id": key, "membership": ("active" if key in state["claims"] else
                                          "historical" if key in state["history"] else "not-in-view")}
              for key in claim_ids[:8]]
    return {**result, "basis": {"citations": citations, "truncated": len(basis) > 8,
                               "recorded_claims": claims, "recorded_claims_truncated": len(claim_ids) > 8}}


def _claim_citations(state, source_ids):
    for key, claim in state["history"].items():
        matches = {citation["source"] for citation in claim["evidence"]} & source_ids
        membership = "active" if key in state["claims"] else "historical"
        for source_id in matches:
            yield source_id, membership, key, claim["scope"]


def source_usage(path, source_id, *, at_position=None, processing_history=False):
    """List active and historical citations to one exact source ID."""
    wb.validate("#ID", source_id)
    state, positions = _reader_state(path, at_position)
    source = state["received"].get(source_id)
    status = _source_status(state, source_id, at_position)
    usage = {"active": [], "historical": []}
    for _, membership, key, scope in sorted(_claim_citations(state, {source_id})):
        usage[membership].append({"id": key, "scope": scope})
    result = {"revision": state["revision"], "source_id": source_id, "status": status,
              "anchor": source["anchor"] if status == "processed" else None,
              **usage,
              "boundary": "Direct citations only; not reply links, derivation, or evidence of entailment."}
    if processing_history:
        result["processing_history"] = _source_processing_history(state, source_id)
        result["effective_processing"] = _effective_processing_basis(state, source_id, at_position)
        result["processing_boundary"] = "Recorded dispositions and basis locations, not truth or current support."
    return _reader_result(result, positions)


def search_sources(path, query, *, limit=10, at_position=None, with_usage=False, locate_literal=False, source_id=None):
    """Nominate processed sources, optionally within one explicitly selected record."""
    if type(limit) is not int or not 1 <= limit <= 64:
        raise ValueError("source search limit must be between 1 and 64")
    terms = wb.discovery_terms(query)
    if not terms:
        raise ValueError("source search requires a nonempty lexical query")
    if source_id is not None:
        wb.validate("#ID", source_id)
    state, positions = _reader_state(path, at_position)
    cited = {c["source"] for claim in state["claims"].values() for c in claim["evidence"]}
    result = _rank_sources(state, terms, cited=cited, limit=limit, only=source_id)
    if source_id is not None:
        status = _source_status(state, source_id, at_position)
        if status == "processed" and state["received"][source_id]["kind"] == "projection":
            status = "excluded-projection"
        result.update(selected_source={"id": source_id, "status": status},
                      selection_boundary="One exact record only. No version inference or fallback.")
    if locate_literal:
        for hit in result["hits"]:
            source_id = hit["source_id"]
            record = state["received"][source_id]
            hit.update(literal_locations=wb.quote_locations(record, query),
                       source_record_sha256=source_record_digest(source_id, record))
        result["literal_boundary"] = ("Exact case-sensitive query bytes, within a single retained passage. "
                                      "Lexical nominations may have no literal match.")
    if with_usage:
        usage_limit = 8
        hits = {hit["source_id"]: hit for hit in result["hits"]}
        processing = _effective_source_processing(state, hits)
        for source_id, hit in hits.items():
            hit["processing"] = processing.get(source_id)
            hit["source_match_terms"] = sorted(terms & wb.discovery_terms(state["received"][source_id]["text"]))
            hit["usage"] = {membership: {"claims": [], "truncated": False} for membership in ("active", "historical")}
        for source_id, membership, key, scope in sorted(_claim_citations(state, hits.keys())):
            group = hits[source_id]["usage"][membership]
            if len(group["claims"]) < usage_limit:
                quote_terms = set().union(*(wb.discovery_terms(c["quote"]) for c in state["history"][key]["evidence"]
                                            if c["source"] == source_id))
                group["claims"].append({"id": key, "scope": scope, "quote_match_terms": sorted(terms & quote_terms)})
            else:
                group["truncated"] = True
        result.update(usage_limit_per_membership=usage_limit,
                      usage_boundary="Direct citations only. Quote matches consider only quotations for the displayed source. "
                                     "Word overlap may span multiple quotations; it is not a phrase match or an entailment check. "
                                     "Historical links are not current guidance.",
                      processing_boundary="Recorded disposition on the selected reconciliation branch, not current support or truth.",
                      pending_count=(len(state["received"].keys() - set(state["processed"]))
                                     if at_position is None else None))
    return _reader_result(result, positions)


def _rank_sources(state, terms, *, cited, limit, exclude=(), only=None):
    hits = []
    for key in state["processed"]:
        if only is not None and key != only:
            continue
        source = state["received"][key]
        if key in exclude or source["kind"] == "projection":
            continue
        score = len(terms & wb.discovery_terms(source["text"]))
        if score:
            hits.append({"source_id": key, "anchor": source["anchor"], "score": score, "cited_by_active_claim": key in cited})
    hits.sort(key=lambda hit: (-hit["score"], hit["source_id"]))
    return {"hits": hits[:limit], "matching_sources": len(hits), "truncated": len(hits) > limit,
            "boundary": "Lexical nominations only. Pending sources and projections are not searched; matches do not establish support."}


def discover(path, query=None, *, scope=None, find_scopes=False, scope_history=None, at_position=None,
             match_details=False, group_exact=False, limit=None):
    """Read committed claims, history, and pending coverage at one durable position."""
    if sum((scope is not None, find_scopes, scope_history is not None)) > 1:
        raise ValueError("select at most one scope mode")
    if (query is None) != (scope_history is not None):
        raise ValueError("a query is required except for historical scope lookup")
    if find_scopes or scope_history is not None:
        if match_details:
            raise ValueError("match details require claim search")
        if group_exact:
            raise ValueError("exact grouping requires claim search")
        if limit is not None:
            raise ValueError("hit limit requires claim search")
    state, positions = _reader_state(path, at_position)
    if scope_history is not None:
        result = wb.discover_scope_history(state, scope_history)
    elif find_scopes:
        result = wb.discover_scopes(state, query)
    else:
        result = wb.discover(state, query, scope=scope, match_details=match_details, group_exact=group_exact, limit=limit)
    return _reader_result(result, positions)


def list_scopes(path, *, at_position=None, limit=20, offset=0):
    """List exact claim labels without returning claim or source text."""
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError("scope list limit must be between 1 and 256")
    if type(offset) is not int or offset < 0:
        raise ValueError("scope list offset must be a nonnegative integer")
    state, positions = _reader_state(path, at_position)
    counts = _scope_counts(state)
    labels = sorted(counts)
    return _reader_result({"scopes": [{"scope": label, **counts[label]} for label in labels[offset:offset + limit]],
                           "scope_count": len(labels), "offset": offset,
                           "next_offset": offset + limit if offset + limit < len(labels) else None,
                           "boundary": "Exact recorded claim labels only; counts do not establish applicability or completeness."}, positions)


def _scope_counts(state):
    counts = {}
    for key, claim in state["history"].items():
        row = counts.setdefault(claim["scope"], {"active": 0, "historical": 0})
        row["active" if key in state["claims"] else "historical"] += 1
    return counts


def browse(path, scope, *, at_position=None):
    """Read every active claim under an explicitly selected exact label."""
    state, positions = _reader_state(path, at_position)
    return _reader_result(wb.scope_view(state, scope), positions)


def _comparison_prefixes(state, from_position, to_position):
    if type(from_position) is not int or type(to_position) is not int or from_position >= to_position:
        raise ValueError("comparison requires two increasing reconciliation positions")
    return tuple(wb.reconciliation_prefix(state, position) for position in (from_position, to_position))


def _source_usage_delta(before, after, anchor, *, limit=20):
    def links(state):
        return {(citation["source"], key, claim["scope"])
                for key, claim in state["claims"].items() for citation in claim["evidence"]
                if state["received"][citation["source"]]["anchor"] == anchor}

    old, new = links(before), links(after)
    changes = sorted([(link, "removed") for link in old - new] + [(link, "added") for link in new - old])
    return {"anchor": anchor,
            "changes": [{"source_id": source, "claim_id": claim, "scope": scope, "change": change}
                        for (source, claim, scope), change in changes[:limit]],
            "change_count": len(changes), "truncated": len(changes) > limit,
            "boundary": "Net changes in active direct citation links only; no historical intake or semantic judgment."}


def compare_scopes(path, *, from_position, to_position, limit=20, offset=0):
    """Compare metadata-only scope counts at two recorded positions."""
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError("scope comparison limit must be between 1 and 256")
    if type(offset) is not int or offset < 0:
        raise ValueError("scope comparison offset must be a nonnegative integer")
    before, after = _comparison_prefixes(snapshot(path)["state"], from_position, to_position)
    old, new = _scope_counts(before), _scope_counts(after)
    labels = [key for key in sorted(old.keys() | new.keys()) if old.get(key) != new.get(key)]
    return {"from_position": from_position, "to_position": to_position,
            "changes": [{"scope": key, "before": old.get(key), "after": new.get(key)}
                        for key in labels[offset:offset + limit]],
            "change_count": len(labels), "offset": offset,
            "next_offset": offset + limit if offset + limit < len(labels) else None,
            "boundary": "Net claim counts at reconciliation prefixes only; no intake, claim identity, or semantic judgment."}


def compare_source_usage(path, anchor, *, from_position, to_position, limit=20):
    """Compare exact active claim-to-version links, not just citation counts."""
    if not isinstance(anchor, str) or not anchor.strip():
        raise ValueError("usage comparison requires a nonempty exact anchor")
    if type(limit) is not int or not 1 <= limit <= 256:
        raise ValueError("usage comparison limit must be between 1 and 256")
    before, after = _comparison_prefixes(snapshot(path)["state"], from_position, to_position)
    return {**_source_usage_delta(before, after, anchor, limit=limit),
            "from_position": from_position, "to_position": to_position}


def compare(path, query=None, *, from_position, to_position, scope=None):
    """Compare two reconciliation prefixes of one read-only inbox snapshot."""
    if query is None and scope is None:
        raise ValueError("comparison requires a query or an exact scope")
    return _compare_prefixes(snapshot(path)["state"], from_position, to_position, query, scope=scope)


def _compare_prefixes(state, from_position, to_position, query=None, *, scope=None):
    before, after = _comparison_prefixes(state, from_position, to_position)
    result = wb.compare_reader_views(before, after, query, scope=scope)
    for key, position in (("before", from_position), ("after", to_position)):
        result[key] = _reader_result(result[key], {"reconciliation": position, "intake": None})
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, help="Local SQLite path in an existing directory")
    modes = parser.add_subparsers(dest="mode", required=True)
    accept = modes.add_parser("receive")
    accept.add_argument("--source-id", required=True)
    accept.add_argument("--source", required=True, help="JSON source record")
    bulk = modes.add_parser("receive-batch", help="Atomically receive an ordered JSON array of source records")
    bulk.add_argument("--sources", required=True, help="JSON array of {source_id, source} records")
    markdown = modes.add_parser("receive-markdown", help="Receive one local UTF-8 Markdown document")
    markdown.add_argument("--file", required=True)
    markdown.add_argument("--anchor", required=True, help="Stable caller-supplied document anchor")
    markdown.add_argument("--scope", required=True)
    markdown.add_argument("--original", action="store_true", required=True,
                          help="Declare this an original document, not a generated projection")
    reconcile = modes.add_parser("commit")
    reconcile.add_argument("--operation-id", required=True)
    reconcile.add_argument("--request", required=True, help="Saved JSON envelope: base_position, patch, batch, analysis, route")
    maintenance = modes.add_parser("maintain", help="Persist a source-free maintenance patch")
    maintenance.add_argument("--operation-id", required=True)
    maintenance.add_argument("--request", required=True, help="Saved JSON envelope: base_position, patch, analysis, route")
    restore_preview = modes.add_parser("preview-restore", help="Preview a restore request without writing to the inbox")
    replay_preview = modes.add_parser("preview-replay", help="Preview exact replay without writing to the inbox")
    for recovery in (restore_preview, replay_preview):
        recovery.add_argument("--request", required=True, help="Saved recovery request envelope")
        recovery.add_argument("--output", help="Save a state-bound request to a new file if the preview changes state")
        recovery.add_argument("--scope", help="Include an exact-scope comparison with claim text and citations")
    recover = modes.add_parser("restore", help="Persist a compensating restore to a journal prefix")
    recover.add_argument("--operation-id", required=True)
    recover.add_argument("--request", required=True, help="Saved JSON envelope: base_position and request (baseRevision, targetPosition, reason)")
    repeat = modes.add_parser("replay", help="Persist exact replay of a recorded patch")
    repeat.add_argument("--operation-id", required=True)
    repeat.add_argument("--request", required=True, help="Saved JSON envelope: base_position, journal_position, base_revision")
    batch_preview = modes.add_parser("prepare-batch", help="Show selected pending sources and active claims for local reconciliation")
    batch_preview.add_argument("--source-id", action="append", required=True, help="Pending source ID; repeat to select a batch")
    batch_preview.add_argument("--evidence-id", action="append", default=[], help="Explicitly include an already-processed source as evidence")
    batch_preview.add_argument("--nominate-evidence", action="store_true", help="Suggest older sources by overlap with selected incoming text")
    batch_preview.add_argument("--compare-versions", nargs=2, metavar=("BEFORE_ID", "AFTER_ID"),
                               help="Compare shown processed evidence with one selected pending version")
    batch_preview.add_argument("--citations-only", action="store_true", help="With --compare-versions, omit the text diff and inspect retained quotes")
    inspection = modes.add_parser("inspect-batch", help="Preview a saved reconciliation patch against a prepared batch")
    inspection.add_argument("--prepared", required=True, help="Saved prepare-batch JSON")
    inspection.add_argument("--proposal", required=True, help="JSON with patch, analysis, and route")
    inspection.add_argument("--query", help="Compare local lexical search before and after the patch")
    inspection.add_argument("--scope", help="Compare this exact scope, optionally filtered by --query")
    echo = modes.add_parser("preview-projection-echo", help="Inspect a processing-only choice for an exact projection echo")
    echo.add_argument("--source-id", required=True, help="One pending source ID")
    echo.add_argument("--output", required=True, help="New inspection artifact if the exact rule matches")
    echoes = modes.add_parser("preview-projection-echoes", help="Select exact projection echoes from mixed pending intake")
    echoes.add_argument("--source-id", action="append", required=True, help="Selected pending source ID; repeat for a batch")
    echoes.add_argument("--output", required=True, help="New inspection artifact for the matching subset")
    apply_inspection = modes.add_parser("apply-batch", help="Commit the request from an exact saved batch inspection")
    apply_inspection.add_argument("--inspection", required=True)
    apply_inspection.add_argument("--sha256", required=True)
    apply_inspection.add_argument("--operation-id", required=True)
    backlog = modes.add_parser("pending", help="List pending source IDs in intake order, without payloads")
    backlog.add_argument("--limit", type=int, default=20, help="Maximum rows to display (1–256)")
    check = modes.add_parser("check-inbox", help="Check SQLite and receipt/journal consistency without writes")
    check.add_argument("--expected-report", help="Verify both positions and fingerprints from a saved backup or check report")
    check.add_argument("--expected-intake-sha256", help="Require a match to a previously recorded intake fingerprint")
    check.add_argument("--expected-reconciliation-sha256", help="Require a match to a recorded reconciliation fingerprint")
    check.add_argument("--audit-journal", action="store_true", help="Rebuild up to 256 reconciliation entries in memory")
    backup_mode = modes.add_parser("backup", help="Copy the durable inbox to a new SQLite file")
    backup_mode.add_argument("--output", required=True)
    backup_mode.add_argument("--expected-report", help="Publish only if the copy matches a saved backup or check report")
    backup_mode.add_argument("--audit-journal", action="store_true", help="Rebuild up to 256 reconciliation entries before publishing")
    export = modes.add_parser("snapshot")
    export.add_argument("--output", required=True, help="New JSON workbench inspection artifact")
    modes.add_parser("projection", help="Read the local projection and its freshness markers")
    modes.add_parser("refresh-projection", help="Catch up the local projection")
    trail = modes.add_parser("evidence", help="Read a claim's citations and recorded reply context")
    trail.add_argument("--claim", required=True, help="Exact active or historical claim ID")
    trail.add_argument("--quote-locations", action="store_true", help="List byte ranges for literal quotation matches")
    trail.add_argument("--lineage", action="store_true", help="Trace bounded declared source derivations, not additional citations")
    trail.add_argument("--follow-reference", action="store_true", help="Also show evidence for a historical claim's resolved target")
    search = modes.add_parser("discover", help="Search a read-only snapshot of committed inbox state")
    search.add_argument("--query", help="Lexical search terms")
    search.add_argument("--match-details", action="store_true", help="Show which active or historical claim fields matched")
    search.add_argument("--group-exact", action="store_true", help="Group hits identical apart from ID without retiring claims")
    search.add_argument("--limit", type=int, help="Show at most this many hits after optional grouping (1–64)")
    scopes = search.add_mutually_exclusive_group()
    scopes.add_argument("--scope", help="Restrict current search to this exact scope")
    scopes.add_argument("--find-scopes", action="store_true", help="List candidate active scopes without selecting one")
    scopes.add_argument("--scope-history", help="Look up inactive claims by their original exact scope, without a query")
    browse_mode = modes.add_parser("browse", help="List all active claims under an exact scope without a lexical query")
    browse_mode.add_argument("--scope", required=True, help="Exact stored scope label")
    scope_list = modes.add_parser("list-scopes", help="List exact scope labels and claim counts without claim text")
    scope_list.add_argument("--limit", type=int, default=20)
    scope_list.add_argument("--offset", type=int, default=0)
    timeline = modes.add_parser("claim-timeline", help="Show recorded active membership and reference changes for an exact claim ID")
    timeline.add_argument("--claim", required=True)
    usage = modes.add_parser("source-usage", help="List active and historical claims citing an exact source ID")
    usage.add_argument("--source-id", required=True)
    usage.add_argument("--processing-history", action="store_true", help="Include recorded dispositions and processing changes")
    versions = modes.add_parser("source-versions", help="List received source versions at an exact anchor without text")
    versions.add_argument("--anchor", required=True)
    versions.add_argument("--limit", type=int, default=20)
    versions.add_argument("--with-usage", action="store_true", help="Count active and historical claims citing each version")
    source_diff = modes.add_parser("compare-sources", help="Compare selected versions at the same exact anchor")
    source_diff.add_argument("--before-id", required=True)
    source_diff.add_argument("--after-id", required=True)
    source_diff.add_argument("--pending-after", action="store_true", help="Include the explicitly named pending after source")
    source_diff.add_argument("--check-citations", action="store_true", help="Check whether active before-source quotes occur in the after text")
    source_diff.add_argument("--citations-only", action="store_true", help="Check quotes within retained passages without diffing the texts")
    source_view = modes.add_parser("show-source", help="Show one processed source and its retained metadata")
    source_view.add_argument("--source-id", required=True)
    span = modes.add_parser("source-span", help="Read exact bytes from a hash-checked processed source")
    span.add_argument("--source-id", required=True)
    span.add_argument("--expected-source-record-sha256", required=True)
    span.add_argument("--byte-range", type=int, nargs=2, required=True, metavar=("START", "END"))
    source_search = modes.add_parser("search-sources", help="Find processed sources by words in their retained text")
    source_search.add_argument("--query", required=True)
    source_search.add_argument("--limit", type=int, default=10)
    source_search.add_argument("--source-id", help="Restrict the search to one exact source record")
    source_search.add_argument("--with-usage", action="store_true", help="Show bounded active and historical citing claim links")
    source_search.add_argument("--locate-literal", action="store_true", help="Locate exact query bytes in each nominated source")
    source_search.add_argument("--format", choices=("json", "text"), default="json",
                               help="Text includes citation links and literal locations")
    for reader in (trail, search, browse_mode, scope_list, usage, versions, source_view, span, source_search, source_diff):
        reader.add_argument("--at-position", type=int, help="Read a recorded reconciliation prefix, not historical intake")
    comparison = modes.add_parser("compare", help="Compare lexical search or exact scope at two reconciliation positions")
    comparison.add_argument("--query", help="Lexical query; omit to compare all claims under --scope")
    comparison.add_argument("--scope", help="Select or restrict to this exact scope")
    usage_diff = modes.add_parser("compare-source-usage", help="Compare active citation links at one exact anchor")
    usage_diff.add_argument("--anchor", required=True)
    usage_diff.add_argument("--limit", type=int, default=20)
    scope_diff = modes.add_parser("compare-scopes", help="Compare active and historical claim counts by exact scope")
    scope_diff.add_argument("--limit", type=int, default=20)
    scope_diff.add_argument("--offset", type=int, default=0)
    for diff in (comparison, usage_diff, scope_diff):
        diff.add_argument("--from-position", type=int, required=True)
        diff.add_argument("--to-position", type=int, required=True)
    inspections = modes.add_parser("inspection-receipts", help="List original batch and maintenance inspection receipts")
    inspections.add_argument("--after", type=int, default=0, help="Exclusive reconciliation position cursor")
    inspections.add_argument("--limit", type=int, default=20)
    verify = modes.add_parser("verify-inspection", help="Match a saved inspection payload to its original commit receipt")
    verify.add_argument("--position", type=int, help="Check a specific position instead of finding it by verified hash")
    verify.add_argument("--inspection", required=True)
    verify_recovery_mode = modes.add_parser("verify-recovery", help="Match a saved restore or replay request to its receipt")
    verify_recovery_mode.add_argument("--kind", required=True, choices=("restore", "replay"))
    verify_recovery_mode.add_argument("--operation-id", required=True)
    verify_recovery_mode.add_argument("--request", required=True)
    verify_patch_mode = modes.add_parser("verify-patch-request", help="Match a saved direct commit or maintain request to its receipt")
    verify_patch_mode.add_argument("--kind", required=True, choices=("commit", "maintain"))
    verify_patch_mode.add_argument("--operation-id", required=True)
    verify_patch_mode.add_argument("--request", required=True)
    args = parser.parse_args(argv)
    if args.mode == "compare" and args.query is None and args.scope is None:
        comparison.error("--query or --scope is required")
    if args.mode == "discover":
        if (args.query is None) != (args.scope_history is not None):
            search.error("--query is required except with --scope-history")
        if args.find_scopes or args.scope_history is not None:
            if args.match_details:
                search.error("--match-details requires claim search")
            if args.group_exact:
                search.error("--group-exact requires claim search")
            if args.limit is not None:
                search.error("--limit requires claim search")
        if args.limit is not None and not 1 <= args.limit <= 64:
            search.error("--limit must be between 1 and 64")
    if args.mode == "receive":
        with Path(args.source).open("rb") as stream:
            raw = stream.read(MAX_SOURCE_BYTES + 1)
        if len(raw) > MAX_SOURCE_BYTES:
            raise ValueError("source file exceeds local inbox byte bound")
        source = json.loads(raw, object_pairs_hook=provenance.unique_object)
        print(json.dumps(receive(args.db, args.source_id, source)))
    elif args.mode == "receive-batch":
        with Path(args.sources).open("rb") as stream:
            raw = stream.read(MAX_BATCH_BYTES + 1)
        if len(raw) > MAX_BATCH_BYTES:
            raise ValueError("source batch file exceeds local byte bound")
        records = json.loads(raw, object_pairs_hook=provenance.unique_object)
        print(json.dumps(receive_batch(args.db, records)))
    elif args.mode == "receive-markdown":
        print(json.dumps(receive_markdown(args.db, args.file, anchor=args.anchor, scope=args.scope)))
    elif args.mode in ("commit", "maintain", "restore", "replay"):
        with Path(args.request).open("rb") as stream:
            raw = stream.read(MAX_COMMIT_BYTES + 1)
        if len(raw) > MAX_COMMIT_BYTES:
            raise ValueError("commit file exceeds local byte bound")
        request = json.loads(raw, object_pairs_hook=provenance.unique_object)
        apply = {"commit": commit, "maintain": maintain, "restore": restore, "replay": replay}[args.mode]
        print(json.dumps(apply(args.db, args.operation_id, **request)))
    elif args.mode in ("preview-restore", "preview-replay"):
        preview = preview_restore if args.mode == "preview-restore" else preview_replay
        envelope = _read_bounded_json(args.request, MAX_COMMIT_BYTES)
        if isinstance(envelope, dict) and "scope" in envelope:
            raise ValueError("select the preview scope with --scope, not in the request")
        report = preview(args.db, **envelope, scope=args.scope)
        if args.output is not None:
            save_recovery_request(args.output, envelope, report)
        print(json.dumps(report, indent=2))
    elif args.mode == "prepare-batch":
        print(json.dumps(prepare_batch(args.db, args.source_id, evidence_ids=args.evidence_id,
                                       nominate_evidence=args.nominate_evidence, compare_pair=args.compare_versions,
                                       citations_only=args.citations_only), indent=2))
    elif args.mode == "inspect-batch":
        prepared = _read_bounded_json(args.prepared, MAX_COMMIT_BYTES)
        proposal = _read_bounded_json(args.proposal, MAX_COMMIT_BYTES)
        print(json.dumps(inspect_batch(args.db, prepared, proposal, query=args.query, scope=args.scope), indent=2))
    elif args.mode == "preview-projection-echo":
        report = preview_projection_echo(args.db, args.source_id)
        if report is None:
            print("No exact projection echo matched; source remains pending and no inspection was written.")
            return 0
        with Path(args.output).open("x") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
        print(report["inspection_sha256"])
    elif args.mode == "preview-projection-echoes":
        choices = preview_projection_echoes(args.db, args.source_id)
        report = choices.pop("inspection")
        if report is not None:
            with Path(args.output).open("x") as stream:
                json.dump(report, stream, indent=2, allow_nan=False)
                stream.write("\n")
        print(json.dumps({**choices, "inspection_sha256": report["inspection_sha256"] if report else None}, indent=2))
    elif args.mode == "apply-batch":
        report = _read_bounded_json(args.inspection, MAX_BATCH_INSPECTION_BYTES)
        print(json.dumps(apply_batch(args.db, args.operation_id, report, inspection_sha256=args.sha256)))
    elif args.mode == "inspection-receipts":
        print(json.dumps(inspection_receipts(args.db, after=args.after, limit=args.limit), indent=2))
    elif args.mode == "verify-patch-request":
        try:
            envelope = _read_bounded_json(args.request, MAX_COMMIT_BYTES)
            receipt = verify_patch_request(args.db, args.operation_id, args.kind, envelope)
        except (OSError, ValueError, RecursionError, sqlite3.Error):
            verify_patch_mode.exit(1, "Patch request verification failed: no matching receipt for the saved request.\n")
        print(json.dumps(receipt))
    elif args.mode == "verify-recovery":
        try:
            envelope = _read_bounded_json(args.request, MAX_COMMIT_BYTES)
            receipt = verify_recovery(args.db, args.operation_id, args.kind, envelope)
        except (OSError, ValueError, RecursionError, sqlite3.Error):
            verify_recovery_mode.exit(1, "Recovery verification failed: no matching receipt for the saved request.\n")
        print(json.dumps(receipt))
    elif args.mode == "verify-inspection":
        try:
            report = _read_bounded_json(args.inspection, 16 * 1024 * 1024)
            receipt = verify_inspection(args.db, args.position, report)
        except (OSError, ValueError, RecursionError, sqlite3.Error):
            # Do not surface JSON parser input or filesystem details.
            verify.exit(1, "Inspection verification failed: use the saved report; specify the original commit position if needed.\n")
        print(json.dumps(receipt))
    elif args.mode == "pending":
        print(json.dumps(pending(args.db, limit=args.limit), indent=2))
    elif args.mode in ("check-inbox", "backup"):
        expected = _read_bounded_json(args.expected_report, MAX_COMMIT_BYTES) if args.expected_report is not None else None
        if args.expected_report is not None and not isinstance(expected, dict):
            raise ValueError("invalid expected inbox report")
        if args.mode == "backup":
            result = backup(args.db, args.output, audit_journal=args.audit_journal, expected_report=expected)
        else:
            result = check_inbox(args.db, audit_journal=args.audit_journal,
                                 expected_intake_sha256=args.expected_intake_sha256,
                                 expected_reconciliation_sha256=args.expected_reconciliation_sha256, expected_report=expected)
        print(json.dumps(result))
    elif args.mode == "projection":
        print(json.dumps(projection(args.db)))
    elif args.mode == "refresh-projection":
        print(json.dumps(refresh_projection(args.db)))
    elif args.mode == "evidence":
        print(json.dumps(evidence(args.db, args.claim, at_position=args.at_position,
                                  locate_quotes=args.quote_locations, follow_reference=args.follow_reference,
                                  lineage=args.lineage), indent=2))
    elif args.mode == "claim-timeline":
        print(json.dumps(claim_timeline(args.db, args.claim), indent=2))
    elif args.mode == "search-sources":
        text = args.format == "text"
        result = search_sources(args.db, args.query, limit=args.limit, at_position=args.at_position,
                                with_usage=args.with_usage or text, locate_literal=args.locate_literal or text,
                                source_id=args.source_id)
        print(source_search_text.render(result) if text else json.dumps(result, indent=2))
    elif args.mode == "source-versions":
        print(json.dumps(source_versions(args.db, args.anchor, limit=args.limit, with_usage=args.with_usage,
                                         at_position=args.at_position), indent=2))
    elif args.mode == "compare-scopes":
        print(json.dumps(compare_scopes(args.db, from_position=args.from_position, to_position=args.to_position,
                                        limit=args.limit, offset=args.offset), indent=2))
    elif args.mode == "compare-source-usage":
        print(json.dumps(compare_source_usage(args.db, args.anchor, from_position=args.from_position,
                                              to_position=args.to_position, limit=args.limit), indent=2))
    elif args.mode == "compare-sources":
        print(json.dumps(compare_sources(args.db, args.before_id, args.after_id, at_position=args.at_position,
                                         pending_after=args.pending_after, check_citations=args.check_citations,
                                         citations_only=args.citations_only), indent=2))
    elif args.mode == "show-source":
        print(json.dumps(show_source(args.db, args.source_id, at_position=args.at_position), indent=2))
    elif args.mode == "source-span":
        try:
            result = source_span(args.db, args.source_id, start=args.byte_range[0], end=args.byte_range[1],
                                 expected_source_record_sha256=args.expected_source_record_sha256, at_position=args.at_position)
        except (ValueError, OSError, sqlite3.Error) as error:
            parser.error(str(error))
        print(json.dumps(result, indent=2))
        return 0 if result["status"] == "source-span" else 2
    elif args.mode == "source-usage":
        print(json.dumps(source_usage(args.db, args.source_id, at_position=args.at_position,
                                      processing_history=args.processing_history), indent=2))
    elif args.mode == "list-scopes":
        print(json.dumps(list_scopes(args.db, at_position=args.at_position, limit=args.limit, offset=args.offset), indent=2))
    elif args.mode == "browse":
        print(json.dumps(browse(args.db, args.scope, at_position=args.at_position), indent=2))
    elif args.mode == "compare":
        print(json.dumps(compare(args.db, args.query, from_position=args.from_position,
                                 to_position=args.to_position, scope=args.scope), indent=2))
    elif args.mode == "discover":
        print(json.dumps(discover(args.db, args.query, scope=args.scope, find_scopes=args.find_scopes,
                                  scope_history=args.scope_history, at_position=args.at_position,
                                  match_details=args.match_details, group_exact=args.group_exact, limit=args.limit), indent=2))
    else:
        report = snapshot(args.db)
        with Path(args.output).open("x") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
