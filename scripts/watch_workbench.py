"""Watch recorded playback or durable activity in an existing local inbox."""

import argparse
import copy
from difflib import unified_diff
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time

from scripts import inbox_trial, maintenance_handoff as handoff, recorded_dispatch, source_inbox as inbox, workbench as wb


def play(path, *, emit, pause=None, maintenance=False):
    if Path(path).exists():
        raise ValueError("playback requires a new inbox")
    corpus = wb.export_cue(sorted((wb.ROOT / "corpus").glob("*.cue")))
    fixture = corpus["scenarios"]["retry-safety"]
    emit("Recorded synthetic playback — no model calls or semantic verdicts.")
    previous = ""
    seen = set()

    def proposed(entry):
        batch = entry["batch"]
        label = f"recorded patch for {', '.join(batch)}" if batch else "authored maintenance (no incoming source)"
        emit(f"  Proposed  · {label}")
        for op in entry["patch"]["operations"]:
            if op["op"] == "add":
                claim = op["assertion"]
                sources = ", ".join(dict.fromkeys(c["source"] for c in claim["evidence"]))
                emit(f"    + {claim['id']} [{claim['scope']}] ← {sources}")
            else:
                emit(f"    − {op['id']} → {op['replacement']}")
        if not entry["patch"]["operations"]:
            emit("    No claim operations; source accounting only." if batch else "    No claim operations or source accounting.")

    def render():
        nonlocal previous
        cached = inbox.projection(path)
        if cached["status"] == "behind":
            emit("  Behind    · cached reader view needs refresh")
        projection = inbox.refresh_projection(path)
        positions = projection["projected"]
        label = "Unchanged" if cached["status"] == "caught-up" else "Refreshed"
        emit(f"  {label:<9} · reader view at intake {positions['intake']}, reconciliation {positions['reconciliation']}")
        handbook = projection["projection"]["handbook"]
        for line in unified_diff(previous.splitlines(), handbook.splitlines(), fromfile="before", tofile="after", lineterm="", n=0):
            emit("    " + line)
        previous = handbook

    for index, step in enumerate(fixture["steps"], 1):
        emit(f"\n{index:02d}  {step['id']}")
        for key in step["receive"]:
            source = fixture["sources"][key]
            receipt = inbox.receive(path, key, source)
            label = "Redelivery" if key in seen else "Received"
            emit(f"  {label} · {key} #{receipt['position']} {source['anchor']}: {json.dumps(source['text'], ensure_ascii=False)}")
            seen.add(key)
        state = inbox.snapshot(path)["state"]
        batch = set(step["reconcile"]) - set(state["processed"])
        if batch:
            def show_proposal(entry):
                if set(entry["batch"]) != batch:
                    raise ValueError("recorded proposal disagrees with playback round")
                proposed(entry)

            try:
                result = recorded_dispatch.advance(path, on_proposal=show_proposal)
            except ValueError as error:
                emit(f"  Rejected  · {error}")
                return 2
            except (OSError, sqlite3.Error) as error:
                emit(f"  Stopped   · {error}; commit acknowledgment unavailable")
                return 2
            if result["status"] != "advanced":
                emit(f"  Stopped   · {result['status']}")
                return 2
            receipt = result["receipt"]
            emit(f"  Committed · position {receipt['position']}, revision {receipt['revision']}")
        else:
            boundary = "receipt only" if not step["reconcile"] else "batch already processed"
            emit(f"  No commit · {boundary}")
        state = inbox.snapshot(path)["state"]
        pending = sorted(set(state["received"]) - set(state["processed"]))
        if pending:
            emit(f"  Pending   · {', '.join(pending)}")
        render()
        if pause and (index < len(fixture["steps"]) or maintenance):
            pause()
    result = recorded_dispatch.advance(path)
    if result["status"] != "complete":
        emit(f"\nStopped · {result['status']}")
        return 2
    position = result["position"]
    if maintenance:
        try:
            position = play_maintenance(path, base=position, emit=emit, proposed=proposed, render=render, pause=pause)
        except ValueError as error:
            emit(f"  Rejected  · {error}")
            return 2
        except (OSError, sqlite3.Error) as error:
            emit(f"  Stopped   · {error}; acknowledgment unavailable")
            return 2
    emit(f"\nComplete · {position} durable commits, no model calls.")
    return 0


def play_maintenance(path, *, base, emit, proposed, render, pause):
    fixture = wb.export_cue(sorted((wb.ROOT / "experiments/workbench").glob("*.cue")))["maintenance"]["consolidation"]
    def inspect_fixture(patch):
        prepared = handoff.prepare(path)
        context = prepared["preparation"]
        emit(f"  Prepared  · reconciliation {context['base_position']}; offline snapshot, no incoming source")
        # Encode the authored operations in the same reference vocabulary as a saved proposal.
        refs = {key: ref for ref, key in context["claim_refs"]["existing"].items()}
        wire = copy.deepcopy(patch)
        del wire["accounting"]  # The prepared response carries no intake dispositions.
        additions = [op for op in wire["operations"] if op["op"] == "add"]
        slots = context["claim_refs"]["new"]
        if len(additions) > len(slots):
            raise ValueError("fixture exceeds its offered claim slots")
        for op, slot in zip(additions, slots):
            claim = op["assertion"]
            refs[claim["id"]] = slot
            claim["id"] = slot
        for op in wire["operations"]:
            if op["op"] == "retire":
                op["id"], op["replacement"] = refs[op["id"]], refs[op["replacement"]]
        proposed({"patch": wire, "batch": []})
        report = handoff.inspect(path, json.dumps(wire).encode(), prepared=prepared)
        inspected = report["inspection"]
        emit(f"  Inspected · {len(inspected['before']['claims'])} → {len(inspected['after']['claims'])} active claims in a copy; not committed")
        if inspected["recovery"]["status"] == "exercised-in-isolated-copy":
            emit("    Recovery  · restore and exact replay checked in a copy")
        lost = inspected["scope_impact"]["lost_active_scopes"]
        if lost:
            emit(f"    Exact-scope search · {len(lost)} active labels would disappear; see history separately")
        for op in additions:
            slot = op["assertion"]["id"]
            emit(f"    {slot} → {slots[slot]}")
        return report

    def show_receipt(label, receipt, *, historical_scopes=()):
        emit(f"  {label:<9} · position {receipt['position']}, revision {receipt['revision']}")
        render()
        if historical_scopes:
            recovered = 0
            for scope in historical_scopes:
                history = inbox.discover(path, scope_history=scope)
                if history["positions"]["reconciliation"] != receipt["position"]:
                    raise ValueError("historical lookup did not read the displayed reconciliation position")
                recovered += len(history["records"])
            emit(f"  History   · {recovered} inactive records found by former exact scope; not active guidance")
        if pause:
            pause()

    emit("\nMaintenance · consolidate with no incoming source")
    report = inspect_fixture(fixture["patch"])
    if pause:
        pause()
    applied = handoff.apply(path, "demo-consolidate", report, inspection_sha256=report["inspection_sha256"])
    show_receipt("Maintained", applied, historical_scopes=[
        item["scope"] for item in report["inspection"]["scope_impact"]["lost_active_scopes"]])

    emit("\nMaintenance · recorded no-op")
    report = inspect_fixture(fixture["repeatPatch"])
    repeat = handoff.apply(path, "demo-maintenance-noop", report, inspection_sha256=report["inspection_sha256"])
    if repeat["status"] != "no-change":
        raise ValueError("fixture no-op unexpectedly changed the inbox")
    show_receipt("No commit", repeat)

    emit("\nRecovery · restore the view before consolidation")
    restored = inbox.restore(path, "demo-undo-consolidation", base_position=applied["position"],
                             request={"baseRevision": applied["revision"], "targetPosition": base,
                                      "reason": "Show the earlier active claims without deleting history."})
    show_receipt("Restored", restored)

    emit("\nRecovery · replay the recorded consolidation")
    replayed = inbox.replay(path, "demo-redo-consolidation", base_position=restored["position"],
                            journal_position=base, base_revision=restored["revision"])
    emit(f"  Replayed  · position {replayed['position']}, revision {replayed['revision']}")
    render()
    return replayed["position"]


def poll(path, *, emit, previous=None):
    current = inbox.activity(path, after=(0, 0) if previous is None else previous["positions"],
                             after_rejection=0 if previous is None else previous["rejection_position"])
    for position, source_id in current["receipts"]:
        emit(f"Received  · intake {position}: {source_id}")
    for commit in current["commits"]:
        label = {"patch": "Committed", "restore": "Restored", "replay": "Replayed", "processing-only": "Processed", "maintenance": "Maintained"}[commit["kind"]]
        emit(f"{label:<9} · reconciliation {commit['position']}, revision {commit['revision']}: {commit['operation']}")
    for position, operation, base in current["rejections"]:
        emit(f"Rejected  · attempt {position} at reconciliation {base}: {operation} (patch not applied)")
    freshness = (current["projection_status"], current["projected"], current["positions"])
    if previous is None or freshness != (previous["projection_status"], previous["projected"], previous["positions"]):
        projected = current["projected"]
        cached = "none" if projected is None else f"intake {projected[1]}, reconciliation {projected[0]}"
        rec, intake = current["positions"]
        emit(f"Reader    · {current['projection_status']}; cached {cached}; available intake {intake}, reconciliation {rec}")
    return current


def play_exact_duplicates(path, *, emit, pause=None):
    emit("Synthetic duplicate fixture — authored setup, deterministic cleanup, no model calls.")
    checkpoint = inbox_trial.seed(path, "closure")["snapshot"]
    original = checkpoint["state"]["claims"]["east-vent"]
    duplicate = {**original, "id": "east-vent-copy"}
    inbox.maintain(path, "authored-duplicate", base_position=checkpoint["reconciliation_position"],
                   patch={"baseRevision": checkpoint["state"]["revision"], "accounting": {},
                          "operations": [{"op": "add", "assertion": duplicate}], "rationale": "Seed one exact duplicate for the demo."},
                   analysis={"assertions": [duplicate]}, route={"action": "analyze"})
    previous = None

    def show():
        nonlocal previous
        inbox.refresh_projection(path)
        previous = poll(path, emit=emit, previous=previous)
        view = inbox.browse(path, original["scope"])
        emit("East scope · " + ", ".join(claim["id"] for claim in view["claims"]))
        if pause:
            pause()

    show()
    cleaned = handoff.compact_duplicates(path, max_retirements=1)
    show()
    repeated = handoff.compact_duplicates(path, max_retirements=1)
    emit(f"Repeat    · {repeated['status']}; {repeated['retirements']} retirements")
    restored = inbox.restore(path, "undo-exact-cleanup", base_position=cleaned["position"],
                             request={"baseRevision": cleaned["revision"], "targetPosition": cleaned["position"] - 1,
                                      "reason": "Show the duplicate restored without erasing history."})
    show()
    inbox.replay(path, "redo-exact-cleanup", base_position=restored["position"],
                 journal_position=cleaned["position"] - 1, base_revision=restored["revision"])
    show()
    return 0


def play_prepared_batch(path, *, emit, pause=None, contextual_reply=False):
    if Path(path).exists():
        raise ValueError("playback requires a new inbox")
    emit("Synthetic batch fixture — authored proposal, no model calls.")
    if contextual_reply:
        fixture = recorded_dispatch.fixture_state()
        index = next(i for i, row in enumerate(fixture["journal"]) if "no" in row["batch"])
        prefix_sources = dict.fromkeys(key for row in fixture["journal"][:index] for key in row["batch"])
        inbox.receive_batch(path, [{"source_id": key, "source": fixture["received"][key]} for key in prefix_sources])
        recorded_dispatch.drain(path, max_steps=index)
        entry = fixture["journal"][index]
        label = "contextual-reply"
    else:
        fixture = inbox_trial.reference_snapshot("closure")["state"]
        entry, = fixture["journal"]
        label = "closure"
    inbox.receive_batch(path, [{"source_id": key, "source": fixture["received"][key]} for key in entry["batch"]])
    previous = poll(path, emit=emit)
    emit(f"Pending   · {inbox.pending(path)['pending_count']} sources")
    if pause:
        pause()

    prepared = inbox.prepare_batch(path, entry["batch"])
    emit(f"Prepared  · {len(prepared['incoming'])} pending sources at reconciliation {prepared['commit_binding']['base_position']}")
    options = {"query": "automatic retries", "scope": "automatic-retries"} if contextual_reply else {}
    inspected = inbox.inspect_batch(path, prepared, {key: entry[key] for key in ("patch", "analysis", "route")}, **options)
    if contextual_reply:
        parent = prepared["incoming"]["no"]["replyTo"]
        emit(f"Context   · no replies to {parent}; both selected in the batch")
        gained = inspected["reader_comparison"]["gained_hit_ids"]
        emit("Search    · automatic-retries scope would gain: " + ", ".join(gained))
    emit(f"Inspected · {len(inspected['before']['claims'])} → {len(inspected['after']['claims'])} active claims in a copy; not committed")
    if inspected["recovery"]["status"] == "exercised-in-isolated-copy":
        emit("Recovery  · restore and exact replay checked in a copy")
    if pause:
        pause()

    def show_reader():
        nonlocal previous
        projection = inbox.refresh_projection(path)["projection"]
        previous = poll(path, emit=emit, previous=previous)
        emit(f"Pending   · {inbox.pending(path)['pending_count']} sources; {len(projection['claims'])} active claims")

    applied = inbox.apply_batch(path, f"authored-{label}-batch", inspected, inspection_sha256=inspected["inspection_sha256"])
    show_reader()
    if pause:
        pause()

    restored = inbox.restore(path, f"undo-{label}-batch", base_position=applied["position"],
                             request={"baseRevision": applied["revision"], "targetPosition": applied["position"] - 1,
                                      "reason": "Return the batch to pending without deleting receipts."})
    show_reader()
    if pause:
        pause()

    inbox.replay(path, f"redo-{label}-batch", base_position=restored["position"],
                 journal_position=applied["position"] - 1, base_revision=restored["revision"])
    show_reader()
    return 0


def play_markdown_revision(path, *, emit, pause=None, inspection_directory=None):
    if Path(path).exists():
        raise ValueError("playback requires a new inbox")
    emit("Synthetic Markdown revisions — authored patches, no model calls.")
    anchor, scope = "fixture://lantern/closing-notes", "inventory"
    previous = None

    def show():
        nonlocal previous
        previous = poll(path, emit=emit, previous=previous)
        versions = inbox.source_versions(path, anchor, with_usage=True)["versions"]
        view = inbox.browse(path, scope)
        emit("Versions  · " + ", ".join(f"{v['intake_position']}: {v['status']}" for v in versions))
        emit("Claim use · " + "; ".join(
            f"{v['intake_position']}: {v['citing_claim_counts']['active']} active, "
            f"{v['citing_claim_counts']['historical']} historical" for v in versions))
        emit("Inventory · " + ("; ".join(claim["text"] for claim in view["claims"]) or "no active guidance"))

    with TemporaryDirectory(prefix="doozer-markdown-") as directory:
        markdown = Path(directory) / "closing.md"
        prior_id = None
        for index, text in enumerate(("Count the lanterns twice.", "Count the lanterns once."), 1):
            markdown.write_bytes(f"# Closure\n\n{text}\n".encode())
            source_id = inbox.receive_markdown(path, markdown, anchor=anchor, scope=scope)["source_id"]
            show()
            batch = inbox.prepare_batch(path, [source_id], compare_pair=(prior_id, source_id) if prior_id is not None else None)
            prior_id = source_id
            claim = {"id": f"closure-{index}", "text": text, "scope": scope, "attribution": "expressed",
                     "evidence": [{"source": source_id, "quote": text}]}
            operations = [{"op": "add", "assertion": claim}]
            if index == 2:
                claim["text"] = "The revised closure note says to count the lanterns once; the earlier note said twice."
                claim["attribution"] = "inferred"
                claim["evidence"] += batch["current_claims"][0]["evidence"]
                operations.append({"op": "retire", "id": "closure-1", "replacement": claim["id"],
                                   "reason": "The authored fixture adopts the revised instruction and retains the prior source path."})
            proposal = {"patch": {"baseRevision": batch["base_revision"], "operations": operations,
                                  "accounting": {source_id: {"mode": "represented", "claims": [claim["id"]],
                                                             "reason": "Record the selected document version."}},
                                  "rationale": "Apply the authored fixture's selected instruction."},
                        "analysis": {"assertions": [claim]}, "route": {"action": "analyze"}}
            inspected = inbox.inspect_batch(path, batch, proposal)
            if inspection_directory is not None:
                artifact = inspection_directory / f"inspection-{index}.json"
                with artifact.open("x", encoding="utf-8") as stream:
                    json.dump(inspected, stream, indent=2, allow_nan=False)
                    stream.write("\n")
                emit(f"Saved inspection · {artifact}")
            if "source_comparison" in inspected:
                emit("Source diff · processed → pending; not a supersession decision")
                for line in inspected["source_comparison"]["diff"]:
                    emit("    " + line.rstrip("\r\n"))
                for row in inspected["version_quote_check"]["claims"]:
                    emit(f"Quote check · {row['claim_id']} ({row['scope']}): "
                         f"{row['missing_quotes']}/{row['checked_quotes']} absent verbatim in pending version")
                usage = inspected["source_usage_impact"]
                for row in usage["changes"]:
                    emit(f"Active link · {row['change']}: {row['claim_id']} ({row['scope']}) → {row['source_id']}")
                if usage["truncated"]:
                    emit(f"Active link · showing {len(usage['changes'])} of {usage['change_count']} changes")
                emit("Inspected · authored replacement not yet committed")
                if pause:
                    pause()
            applied = inbox.apply_batch(path, f"authored-markdown-{index}", inspected,
                                        inspection_sha256=inspected["inspection_sha256"])
            show()
            if pause and index == 1:
                pause()

    def review_recovery(label, envelope, preview):
        comparison = preview(path, **envelope, scope=scope)
        view = comparison["reader_comparison"]
        before = "; ".join(claim["text"] for claim in view["before"]["claims"])
        after = "; ".join(claim["text"] for claim in view["after"]["claims"])
        emit(f"Preview {label} · {scope}: {before} → {after}")
        if inspection_directory is not None:
            artifact = inspection_directory / f"{label}-bound.json"
            inbox.save_recovery_request(artifact, envelope, comparison)
            emit(f"Saved recovery request · {artifact}")
        if pause:
            pause()
        return {**envelope, "expected_state_sha256": comparison["expected_state_sha256"]}

    undo = review_recovery("restore", {"base_position": applied["position"], "request": {
        "baseRevision": applied["revision"], "targetPosition": applied["position"] - 1,
        "reason": "Restore the prior instruction without deleting the newer file receipt.",
    }}, inbox.preview_restore)
    restored = inbox.restore(path, "undo-markdown-revision", **undo)
    show()
    redo = review_recovery("replay", {"base_position": restored["position"],
                                    "journal_position": applied["position"] - 1,
                                    "base_revision": restored["revision"]}, inbox.preview_replay)
    inbox.replay(path, "redo-markdown-revision", **redo)
    show()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", action="store_true", help="Pause for Enter between fixture rounds")
    demos = parser.add_mutually_exclusive_group()
    demos.add_argument("--maintenance", action="store_true", help="Extend playback with consolidation, no-op, restore, and replay")
    demos.add_argument("--exact-duplicates", action="store_true", help="Show deterministic duplicate cleanup in a disposable inbox")
    demos.add_argument("--prepared-batch", action="store_true", help="Show an authored batch preview and commit in a disposable inbox")
    demos.add_argument("--markdown-revision", action="store_true", help="Show Markdown intake, authored reconciliation, and recovery")
    parser.add_argument("--keep-demo", type=Path, metavar="NEW_DIRECTORY",
                        help="Keep the Markdown demo inbox and inspection reports in a new directory")
    parser.add_argument("--contextual-reply", action="store_true", help="Use the recorded retry correction with --prepared-batch")
    parser.add_argument("--db", help="Read durable activity from an existing inbox instead of playing the fixture")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--follow", action="store_true", help="Poll --db once per second until interrupted")
    mode.add_argument("--explain", type=int, metavar="POSITION", help="Show one reconciliation transition, including claim text and citations")
    parser.add_argument("--scope", help="Include an exact-scope comparison in --explain")
    args = parser.parse_args(argv)
    if args.scope is not None and args.explain is None:
        parser.error("--scope requires --explain")
    if (not args.db and (args.follow or args.explain is not None)) or (args.db and (args.step or args.maintenance or args.exact_duplicates or args.prepared_batch or args.markdown_revision)):
        parser.error("--follow and --explain require --db; demo options cannot be combined with --db")
    if args.contextual_reply and not args.prepared_batch:
        parser.error("--contextual-reply requires --prepared-batch")
    if args.keep_demo is not None and not args.markdown_revision:
        parser.error("--keep-demo requires --markdown-revision")
    if args.explain is not None:
        try:
            detail = inbox.explain(args.db, args.explain, scope=args.scope)
        except ValueError as error:
            parser.error(str(error))
        print(json.dumps(detail, indent=2, ensure_ascii=True))
        return 0
    if args.db:
        emit = lambda line: print(line, flush=True)
        emit("Durable inbox activity — intake, reconciliation, and rejections have separate positions.")
        previous = None
        try:
            while True:
                previous = poll(args.db, emit=emit, previous=previous)
                if not args.follow:
                    return 0
                time.sleep(1)
        except KeyboardInterrupt:
            return 130
    emit = lambda line: print(line, flush=True)
    pause = (lambda: input("Enter to continue… ")) if args.step else None
    try:
        if args.keep_demo is not None:
            try:
                args.keep_demo.mkdir(mode=0o700)
            except OSError as error:
                parser.error(f"could not create new demo directory: {error}")
            path = args.keep_demo / "watch.sqlite"
            emit(f"Demo inbox · {path}")
            return play_markdown_revision(path, emit=emit, pause=pause, inspection_directory=args.keep_demo)
        with TemporaryDirectory(prefix="doozer-watch-") as directory:
            path = Path(directory) / "watch.sqlite"
            if args.exact_duplicates:
                return play_exact_duplicates(path, emit=emit, pause=pause)
            if args.markdown_revision:
                return play_markdown_revision(path, emit=emit, pause=pause)
            if args.prepared_batch:
                return play_prepared_batch(path, emit=emit, pause=pause, contextual_reply=args.contextual_reply)
            return play(path, emit=emit, pause=pause, maintenance=args.maintenance)
    except (EOFError, KeyboardInterrupt):
        print("\nPlayback stopped.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
