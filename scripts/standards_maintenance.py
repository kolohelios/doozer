"""Bounded public-source intake and saved-patch execution in isolated local state; no live calls."""

import argparse
import base64
import copy
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from scripts import maintenance_proposer as proposer, provenance, source_inbox as inbox, standards_replay as replay, workbench as wb


TITLE = "HTTP problem details"


def implementation():
    paths = ("scripts/standards_maintenance.py", "scripts/standards_replay.py", "scripts/workbench.py",
             "scripts/maintenance_proposer.py", "scripts/provenance.py", "scripts/source_inbox.py", "experiments/workbench/contracts.cue",
             "experiments/workbench/standards-maintenance.cue", "flake.lock")
    return {p: hashlib.sha256((wb.ROOT / p).read_bytes()).hexdigest() for p in paths}


def source_records(capture, plan, checkpoint):
    context = json.loads(replay.packet(capture, plan, checkpoint)["messages"][1]["content"])
    originals = {row["id"]: row for row in capture["sources"]}
    result = {}
    for key, row in context["sources"].items():
        original = originals[key]
        origin = {"artifact": key, "kind": row["kind"], "bodySHA256": original["bodySHA256"], "bodyBytes": original["bodyBytes"],
                  "captureSHA256": plan["captureSHA256"], "versionNotBefore": row["versionNotBefore"],
                  "availabilityBasis": row["availabilityBasis"], "attribution": row["attribution"], "thread": row["thread"],
                  "rights": "IETF TLP 5.0 section 3.c.iii; https://trustee.ietf.org/documents/trust-legal-provisions/tlp-5/"}
        if "legalNotice" in row:
            origin["legalNotice"] = row["legalNotice"]
        source = {"kind": "document" if row["kind"] in ("published-rfc", "internet-draft") else "conversation",
                  "text": "\n\n".join(e["text"] for e in row["excerpts"]), "excerpts": copy.deepcopy(row["excerpts"]),
                  "anchor": row["anchor"], "scope": "Recorded " + row["kind"] + "; scope/authority require interpretation.", "origin": origin}
        if row["statementAt"] is not None:
            source["saidAt"] = row["statementAt"]
        if row["actor"] is not None:
            source["attributedTo"] = copy.deepcopy(row["actor"])
        result[key] = source
    return result, context


def _checkpoint(plan, checkpoint_id):
    checkpoint = next((c for c in plan["checkpoints"] if c["id"] == checkpoint_id), None)
    if checkpoint is None:
        raise ValueError("unknown corpus cutoff")
    return checkpoint


def _cutoff_differences(eligible, received):
    return {"missing": sorted(eligible.keys() - received.keys()),
            "unexpected": sorted(received.keys() - eligible.keys()),
            "altered": sorted(key for key in eligible.keys() & received.keys() if eligible[key] != received[key])}


def check_cutoff(checkpoint_id, path):
    """Compare one durable snapshot against the curated cutoff without exposing source payloads."""
    capture, plan = replay.load()
    checkpoint = _checkpoint(plan, checkpoint_id)
    eligible, _ = source_records(capture, plan, checkpoint)
    saved = inbox.snapshot(path)
    state = saved["state"]
    differences = _cutoff_differences(eligible, state["received"])
    exact = (eligible.keys() & state["received"].keys()) - set(differences["altered"])
    processed = set(state["processed"])
    return {"status": "cutoff-mismatch" if any(differences.values()) else "cutoff-matches",
            "checkpoint": checkpoint_id, "as_of": checkpoint["asOf"], "capture_sha256": plan["captureSHA256"],
            "reconciliation_position": saved["reconciliation_position"], "received_count": len(state["received"]),
            **differences, "matching_pending": sorted(exact - processed), "matching_processed": sorted(exact & processed),
            "network_calls": 0}


def compare_readers(before_id, before_db, after_id, after_db, query=None, *, scope=None):
    """Compare reader access in two exact cutoffs with a shared reconciliation prefix."""
    if query is None and scope is None:
        raise ValueError("reader comparison requires a query or an exact scope")
    capture, plan = replay.load()
    checkpoints = [_checkpoint(plan, key) for key in (before_id, after_id)]
    if replay.instant(checkpoints[0]["asOf"]) >= replay.instant(checkpoints[1]["asOf"]):
        raise ValueError("compare cutoffs in strictly increasing time order")
    snapshots = []
    for checkpoint, path in zip(checkpoints, (before_db, after_db)):
        eligible, _ = source_records(capture, plan, checkpoint)
        saved = inbox.snapshot(path)
        if any(_cutoff_differences(eligible, saved["state"]["received"]).values()):
            raise ValueError(f"inbox does not match {checkpoint['id']}; run --check-cutoff")
        snapshots.append(saved)
    before, after = (saved["state"] for saved in snapshots)
    position, head = (saved["reconciliation_position"] for saved in snapshots)
    if position > head or wb.reconciliation_prefix(before, position) != wb.reconciliation_prefix(after, position):
        raise ValueError("inboxes do not share the earlier reconciliation prefix")
    result = wb.compare_reader_views(before, after, query, scope=scope)
    for side, checkpoint, saved in zip(("before", "after"), checkpoints, snapshots):
        result[side].update(checkpoint=checkpoint["id"], as_of=checkpoint["asOf"],
                            reconciliation_position=saved["reconciliation_position"])
    return {**result, "newly_received_ids": sorted(after["received"].keys() - before["received"].keys()),
            "boundary": "Recorded snapshots and lexical hits or exact scope membership, not inferred intake history, authority, or semantic judgment.",
            "network_calls": 0}


def stage_inbox(checkpoint_id, output, *, from_db=None):
    """Publish a new inbox with eligible excerpts, optionally extending a verified copy."""
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError("output exists; no overwrite")
    capture, plan = replay.load()
    checkpoint = _checkpoint(plan, checkpoint_id)
    sources, _ = source_records(capture, plan, checkpoint)
    keys = sorted(sources, key=lambda key: (sources[key]["origin"]["versionNotBefore"], key))
    with TemporaryDirectory(prefix=".doozer-stage-", dir=output.parent) as directory:
        staged = Path(directory) / "cutoff.sqlite"
        if from_db is not None:
            inbox.backup(from_db, staged, audit_journal=True)
            existing = inbox.snapshot(staged)["state"]["received"]
            differences = _cutoff_differences(sources, existing)
            if differences["unexpected"]:
                raise ValueError("inbox contains sources unavailable at this cutoff; no historical filtering")
            if differences["altered"]:
                raise ValueError("inbox source disagrees with the curated cutoff record")
            missing = set(differences["missing"])
            keys = [key for key in keys if key in missing]
        if keys or from_db is None:
            inbox.receive_batch(staged, [{"source_id": key, "source": sources[key]} for key in keys])
        result = inbox.backup(staged, output)
    return {**result, "status": "cutoff-staged-pending", "checkpoint": checkpoint_id,
            "as_of": checkpoint["asOf"], "newly_received": len(keys), "network_calls": 0, "canonical_acceptance": False}


def prepare(checkpoint_id, *, state=None, from_db=None, source_id=None, maintenance=False):
    if state is not None and from_db is not None:
        raise ValueError("choose a saved state or an inbox, not both")
    saved = inbox.snapshot(from_db) if from_db is not None else None
    if saved is not None:
        state = saved["state"]
    capture, plan = replay.load()
    approval = replay.approval_status(capture, plan)
    settings = wb.export_cue(sorted((wb.ROOT / "experiments/workbench").glob("*.cue")))["standardsMaintenance"]
    if (settings["plannedCalls"] != 0 or settings["budgetUSD"] != 0 or settings["model"] is not None
            or settings["provider"] is not None or type(maintenance) is not bool or (maintenance and source_id is not None)):
        raise ValueError("invalid offline batch mode or execution authority")
    checkpoint = _checkpoint(plan, checkpoint_id)
    eligible, context = source_records(capture, plan, checkpoint)
    before = copy.deepcopy(wb.new_state() if state is None else state)
    if not set(before["received"]) <= eligible.keys():
        raise ValueError("state contains sources unavailable at this cutoff; no inferred historical filtering")
    if from_db is not None and before["received"].keys() != eligible.keys():
        raise ValueError("inbox is missing eligible sources; stage the selected cutoff first")
    if len(before["processed"]) != len(set(before["processed"])) or not set(before["processed"]) <= before["received"].keys():
        raise ValueError("invalid processing coverage")
    for key, source in eligible.items():
        wb.receive(before, key, source)  # Pure copy; redelivery cannot change source/version/attribution.
    available = {key: before["received"][key] for key in before["processed"]}
    for key, claim in before["claims"].items():
        wb.validate("#Assertion", claim)
        if claim["id"] != key or before["history"].get(key) != claim:
            raise ValueError("current claim disagrees with immutable history")
        wb.check_evidence(claim, available, canonical=True)
    pending = sorted(set(before["received"]) - set(before["processed"]),
                     key=lambda key: (before["received"][key]["origin"]["versionNotBefore"], key))
    if maintenance and not before["claims"]:
        raise ValueError("source-free maintenance needs an existing working view")
    if source_id is not None and source_id not in pending:
        raise ValueError("requested source is unavailable or already processed; do not fabricate intake")
    batch = [] if maintenance or not pending else [source_id or pending[0]]
    mode = "maintenance" if maintenance else "ingest" if batch else "idle"
    cited = {c["source"] for claim in before["claims"].values() for c in claim["evidence"]}
    shown = cited | set(batch)
    public_sources = {}
    for key in sorted(shown):
        value = copy.deepcopy(before["received"][key])
        del value["text"]  # Search index concatenation is never presented as continuous evidence.
        public_sources[key] = value
    public = {"as_of": checkpoint["asOf"], "mode": mode, "current_revision": before["revision"],
              "current_claims": copy.deepcopy(list(before["claims"].values())), "incoming": batch,
              "reserved_claim_ids": sorted(before["history"]), "existing_aliases": copy.deepcopy(before["redirects"]),
              "sources": public_sources, "unavailable_context": context["unavailableContext"],
              "coverage": {"received": len(before["received"]), "processed": len(before["processed"]),
                           "pending_outside_batch": len(pending) - len(batch),
                           "boundary": "One source artifact per batch; all current claims and their complete retained source excerpts are protected. Other pending text is withheld, not reconciled or globally absent."}}
    contract = subprocess.run(["cue", "def", str(wb.CONTRACTS), "-e", "#Patch"], check=True, capture_output=True, text=True).stdout
    messages = [] if mode == "idle" else [{"role": "system", "content": settings["instructions"] + "\n\nExact patch contract:\n" + contract},
                                           {"role": "user", "content": json.dumps(public, sort_keys=True)}]
    if len(json.dumps(messages).encode()) > settings["maxPromptBytes"]:
        raise ValueError("protected context plus batch exceeds byte bound; no source/claim truncation or processing")
    frozen = {"plan": settings, "capture_sha256": plan["captureSHA256"], "checkpoint": checkpoint,
              "before": before, "batch": batch, "mode": mode, "messages": messages, "shown_sources": sorted(shown),
              "implementation_sha256": implementation(),
              "evaluation": {"original_full_context_approval": approval, "original_reference": plan["references"][checkpoint_id],
                             "boundary": "Approved meanings refer to the original full cutoff contexts, not this partial working view or a generated patch. No semantic score or automatic acceptance follows."}}
    if saved is not None:
        frozen["commit_binding"] = {"base_position": saved["reconciliation_position"],
                                    "expected_state_sha256": inbox.state_digest(saved["state"])}
    return {"status": "idle-no-unprocessed-source" if mode == "idle" else "prepared-offline-batch",
            "protocol": {"sha256": proposer.digest(frozen), "frozen": frozen}, "network_calls": 0, "canonical_acceptance": False}


def check(prepared):
    frozen = prepared["protocol"]["frozen"]
    if (prepared["status"] != "prepared-offline-batch" or proposer.digest(frozen) != prepared["protocol"]["sha256"]
            or frozen["implementation_sha256"] != implementation() or frozen["mode"] not in ("ingest", "maintenance")
            or frozen["plan"]["plannedCalls"] != 0 or frozen["plan"]["budgetUSD"] != 0):
        raise ValueError("changed/inactive preparation; never silently reapply or reassess")
    return frozen


def model_messages(prepared):
    """The prospective model boundary; never transmit the private preparation/state."""
    return copy.deepcopy(check(prepared)["messages"])


def view(state, *, title=TITLE):
    return {"revision": state["revision"], "claims": len(state["claims"]), "received": len(state["received"]),
            "processed": len(state["processed"]), "projection": wb.project(state, title=title)}


def claim_references(state, *, slots):
    """Allocate bounded, checkpoint-local references without reserving live IDs."""
    if type(slots) is not int or not 1 <= slots <= 16:
        raise ValueError("expected one to sixteen new claim slots")
    existing = {f"existing-{i}": key for i, key in enumerate(sorted(state["claims"]), 1)}
    occupied = set(state["claims"]) | set(state["history"]) | set(state["redirects"]) | set(state["redirects"].values())
    fresh = {}
    index = 0
    for slot in range(1, slots + 1):
        index += 1
        while f"claim-slot-{index}" in occupied:
            index += 1
        fresh[f"new-{slot}"] = f"claim-slot-{index}"
    return {"existing": existing, "new": fresh}


def lower_claim_references(patch, state, refs):
    """Translate declared claim operands only; never reinterpret evidence or prose."""
    if refs != claim_references(state, slots=len(refs["new"])):
        raise ValueError("claim reference table disagrees with checkpoint")
    return translate_claim_references(patch, refs)


def translate_claim_references(patch, refs):
    """Translate against a reference table already bound to an inspected checkpoint."""
    lowered = copy.deepcopy(patch)
    existing, fresh = refs["existing"], refs["new"]
    used = {}
    for op in lowered["operations"]:
        if op["op"] == "add":
            slot = op["assertion"]["id"]
            if slot not in fresh or slot in used:
                raise ValueError("add must use a listed new slot exactly once")
            used[slot] = op["assertion"]["id"] = fresh[slot]
    available = {**existing, **used}
    for op in lowered["operations"]:
        if op["op"] == "retire":
            if op["id"] not in existing or op["replacement"] not in available:
                raise ValueError("retire requires an existing reference and a declared replacement reference")
            op["id"] = existing[op["id"]]
            op["replacement"] = available[op["replacement"]]
    for entry in lowered["accounting"].values():
        if any(ref not in available for ref in entry["claims"]):
            raise ValueError("accounting references an unknown or unused claim slot")
        entry["claims"] = [available[ref] for ref in entry["claims"]]
    return lowered


def inspect_proposal(prepared, raw, *, query=None, scope=None):
    if query is not None and not wb.discovery_terms(query):
        raise ValueError("reader comparison requires a nonempty lexical query")
    frozen = check(prepared)
    bound = frozen["plan"]["maxProposalBytes"]
    captured = raw[:bound]
    before = copy.deepcopy(frozen["before"])
    result = {"status": "not-applied", "protocol": copy.deepcopy(prepared["protocol"]),
              "input": {"base64": base64.b64encode(captured).decode(), "captured_bytes": len(captured),
                        "sha256": hashlib.sha256(captured).hexdigest(), "complete": len(raw) <= bound},
              "state": before, "network_calls": 0, "canonical_acceptance": False, "semantic_judgment": "not-evaluated"}
    if len(raw) > bound:
        result.update(status="oversized-not-applied", reason="Only a bounded prefix captured; retain original bytes.")
        return result
    try:
        patch = proposer.parse_proposal(raw, max_depth=frozen["plan"]["maxProposalDepth"])
    except (ValueError, UnicodeError, RecursionError):
        result.update(status="invalid-json-not-applied", reason="Strict JSON/depth validation failed; no repair.")
        return result
    result["proposal"] = copy.deepcopy(patch)
    try:
        wb.validate("#MaintenancePatch" if frozen["mode"] == "maintenance" else "#Patch", patch)
        if "claim_refs" in frozen:
            patch = lower_claim_references(patch, before, frozen["claim_refs"])
            result["lowered_patch"] = copy.deepcopy(patch)
        additions = [copy.deepcopy(op["assertion"]) for op in patch["operations"] if op["op"] == "add"]
        citations = [c for assertion in additions for c in assertion["evidence"]]
        citations += [c for disposition in patch["accounting"].values() for c in disposition.get("basis", [])]
        if not {c["source"] for c in citations} <= set(frozen["shown_sources"]):
            raise ValueError("proposal cites source text outside the transmitted context")
        analysis = {"assertions": additions or copy.deepcopy(list(before["claims"].values()))}
        route = {"action": "analyze"}
        after = wb.commit(before, patch, frozen["batch"], analysis, route, maintenance=frozen["mode"] == "maintenance")
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as error:
        result.update(status="rejected-not-applied", failure={"type": type(error).__name__, "detail": str(error)})
        return result
    title = frozen.get("projection_title", TITLE)
    changed = wb.material(after) != wb.material(before)
    result.update(status="applied-in-isolated-copy" if patch["operations"] else "processing-only-in-isolated-copy" if changed else "no-op-in-isolated-copy",
                  state=after, derived_analysis=analysis, before=view(before, title=title), after=view(after, title=title),
                  scope_impact=wb.scope_impact(before, after), citation_impact=wb.citation_impact(before, after),
                  semantic_judgment="pending-human-review")
    if query is not None or scope is not None:
        result["reader_options"] = {"query": query, "scope": scope}
        result["reader_comparison"] = wb.compare_reader_views(before, after, query, scope=scope)
    if not changed:
        result["recovery"] = {"status": "not-exercised-no-change"}
        return result
    position = len(before["journal"])
    restored = wb.restore(after, {"baseRevision": after["revision"], "targetPosition": position,
                                  "reason": "Exercise the actual isolated batch proposal without publication."})
    replayed = wb.replay(restored, position, base_revision=restored["revision"])
    if (wb.material(restored) != wb.material(before) or wb.material(replayed) != wb.material(after)
            or replayed["history"] != after["history"] or replayed["received"] != after["received"]):
        raise ValueError("actual batch rollback/replay mismatch")
    result["recovery"] = {"status": "exercised", "material_recovered": True,
                          "restored": view(restored, title=title), "replayed": view(replayed, title=title), "state": replayed}
    if "commit_binding" in frozen:
        request = {**frozen["commit_binding"], "patch": patch, "analysis": analysis, "route": route}
        if frozen["mode"] == "ingest":
            request["batch"] = frozen["batch"]
        result["durable_request"] = request
        result["inspection_sha256"] = inbox.state_digest(result)
    return result


def apply_inspection(path, operation_id, report, *, inspection_sha256):
    """Persist the selected standards inspection using the ordinary inbox receipt path."""
    if (not isinstance(report, dict) or report.get("inspection_sha256") != inspection_sha256
            or inbox.state_digest({key: value for key, value in report.items() if key != "inspection_sha256"}) != inspection_sha256):
        raise ValueError("exact standards inspection hash required")
    prepared = {"protocol": report["protocol"], "status": "prepared-offline-batch"}
    frozen = check(prepared)
    binding = frozen.get("commit_binding")
    if (not isinstance(binding, dict) or binding.keys() != {"base_position", "expected_state_sha256"}
            or binding["base_position"] != len(frozen["before"]["journal"])
            or binding["expected_state_sha256"] != inbox.state_digest(frozen["before"])
            or (frozen["mode"] == "maintenance" and frozen["batch"] != [])):
        raise ValueError("standards inspection requires its snapshot-bound request")
    options = report.get("reader_options", {})
    if (not isinstance(options, dict) or options.keys() - {"query", "scope"}
            or any(value is not None and not isinstance(value, str) for value in options.values())):
        raise ValueError("invalid standards reader options")
    raw = base64.b64decode(report["input"]["base64"], validate=True)
    rebuilt = inspect_proposal(prepared, raw, **options)
    if rebuilt.get("inspection_sha256") != inspection_sha256:
        raise ValueError("standards inspection does not match the saved patch and preview")
    request = rebuilt["durable_request"]
    apply = inbox._commit if frozen["mode"] == "ingest" else inbox._maintain
    return apply(path, operation_id, **request, inspection_sha256=inspection_sha256)


def read_json(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(16 * 1024 * 1024 + 1)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError("local state/preparation exceeds artifact bound")
    value = json.loads(raw, object_pairs_hook=provenance.unique_object)
    provenance.encoded(value)
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", help="New private artifact; only model_messages() is prospective model input")
    parser.add_argument("--checkpoint")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--stage-inbox", action="store_true", help="Write a new SQLite inbox instead of a preparation artifact")
    mode.add_argument("--check-cutoff", action="store_true", help="Print a metadata-only comparison against a staged cutoff")
    mode.add_argument("--compare-readers", action="store_true", help="Compare lexical discovery or exact scope across two curated inboxes")
    mode.add_argument("--apply-inspection", metavar="FILE", help="Apply an explicitly selected saved standards inspection")
    parser.add_argument("--operation-id")
    parser.add_argument("--sha256", help="Exact saved inspection hash")
    parser.add_argument("--from-db", help="Select the curated inbox, or extend a copy with --stage-inbox")
    parser.add_argument("--to-checkpoint")
    parser.add_argument("--to-db")
    parser.add_argument("--query", help="Lexical query for cutoff comparison or saved-patch inspection")
    parser.add_argument("--scope", help="Exact scope for cutoff comparison or saved-patch inspection")
    parser.add_argument("--state", help="Existing local workbench/inspection artifact containing state")
    parser.add_argument("--source-id", help="Explicit eligible unprocessed artifact; default oldest available version")
    parser.add_argument("--maintenance", action="store_true")
    parser.add_argument("--prepared")
    parser.add_argument("--proposal", help="Saved raw patch; never generated here")
    args = parser.parse_args(argv)
    if args.apply_inspection is not None:
        if (not all((args.from_db, args.operation_id, args.sha256))
                or any((args.output, args.checkpoint, args.to_checkpoint, args.to_db, args.state, args.source_id,
                        args.maintenance, args.prepared, args.proposal, args.query, args.scope))):
            parser.error("--apply-inspection requires --from-db, --operation-id and --sha256 only")
        report = inbox._read_bounded_json(args.apply_inspection, inbox.MAX_BATCH_INSPECTION_BYTES)
        print(json.dumps(apply_inspection(args.from_db, args.operation_id, report, inspection_sha256=args.sha256)))
        return 0
    if args.operation_id is not None or args.sha256 is not None:
        parser.error("--operation-id and --sha256 require --apply-inspection")
    if args.compare_readers:
        if (not all((args.checkpoint, args.from_db, args.to_checkpoint, args.to_db)) or not (args.query or args.scope)
                or any((args.output, args.state, args.source_id, args.maintenance, args.prepared, args.proposal))):
            parser.error("--compare-readers requires --checkpoint, --from-db, --to-checkpoint, --to-db and --query or --scope")
        result = compare_readers(args.checkpoint, args.from_db, args.to_checkpoint, args.to_db, args.query, scope=args.scope)
        print(json.dumps(result, indent=2))
        return 0
    if args.to_checkpoint is not None or args.to_db is not None:
        parser.error("--to-checkpoint and --to-db require --compare-readers")
    if (args.query is not None or args.scope is not None) and (args.check_cutoff or args.stage_inbox or not args.prepared):
        parser.error("--query and --scope require --compare-readers or saved-patch inspection")
    if args.check_cutoff:
        if not args.checkpoint or not args.from_db or any((args.output, args.state, args.source_id, args.maintenance, args.prepared, args.proposal)):
            parser.error("--check-cutoff requires --checkpoint and --from-db, without output or patch options")
        report = check_cutoff(args.checkpoint, args.from_db)
        print(json.dumps(report, indent=2))
        return 1 if report["status"] == "cutoff-mismatch" else 0
    if not args.output:
        parser.error("--output is required except with --check-cutoff")
    if args.stage_inbox:
        if not args.checkpoint or any((args.state, args.source_id, args.maintenance, args.prepared, args.proposal)):
            parser.error("--stage-inbox requires --checkpoint and cannot be combined with patch options")
        print(json.dumps(stage_inbox(args.checkpoint, args.output, from_db=args.from_db)))
        return 0
    if args.from_db is not None and args.state is not None:
        parser.error("choose --from-db or --state, not both")
    if bool(args.prepared) != bool(args.proposal):
        parser.error("--prepared and --proposal are required together")
    if args.prepared and (args.checkpoint or args.state or args.from_db or args.source_id or args.maintenance):
        parser.error("saved inspection cannot change its source/cutoff/context")
    if not args.prepared and not args.checkpoint:
        parser.error("preparation requires --checkpoint")
    path = Path(args.output)
    if path.exists():
        raise ValueError("output exists; no overwrite")
    if args.prepared:
        prepared = read_json(args.prepared)
        frozen = check(prepared)
        with Path(args.proposal).open("rb") as stream:
            result = inspect_proposal(prepared, stream.read(frozen["plan"]["maxProposalBytes"] + 1),
                                      query=args.query, scope=args.scope)
    else:
        result = prepare(args.checkpoint, state=read_json(args.state)["state"] if args.state else None,
                         from_db=args.from_db, source_id=args.source_id, maintenance=args.maintenance)
    artifact = json.dumps(result, indent=2, allow_nan=False) + "\n"
    digest = result.get("inspection_sha256")
    if digest is not None and len(artifact.encode()) > inbox.MAX_BATCH_INSPECTION_BYTES:
        raise ValueError("standards inspection exceeds the local receipt verification byte bound")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x") as stream:
        stream.write(artifact)
    summary = {"output": str(path), "status": result["status"], "network_calls": 0, "canonical_acceptance": False}
    if digest is not None:
        summary["inspection_sha256"] = digest
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
