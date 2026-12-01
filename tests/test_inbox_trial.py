import copy
import gzip
import hashlib
import json
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from scripts import maintenance_call as call, maintenance_handoff as handoff, source_inbox as inbox
from scripts import maintenance_proposer as proposer, watch_workbench as watch, workbench as wb


class InboxTrialTests(unittest.TestCase):
    def test_durable_seed_and_mock_response_leave_database_unchanged(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "trial.sqlite"
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                report = call.prepare_inbox(db)
            before = inbox.snapshot(db)
            frozen = report["protocol"]["frozen"]
            self.assertEqual(len(before["state"]["claims"]), 6)
            self.assertEqual(frozen["checkpoint"]["snapshot"]["state"], before["state"])
            self.assertEqual(frozen["limits"], {"budget_usd": 0.10, "max_calls": 1, "retries": 0})
            payload = frozen["operation"]["payload"]
            self.assertEqual(payload["messages"], frozen["checkpoint"]["prepared"]["preparation"]["messages"])
            context = json.loads(payload["messages"][1]["content"])
            self.assertEqual(context["pending_count"], 0)
            self.assertTrue(context["sources"])
            self.assertTrue(all(source["anchor"].startswith("fixture://") for source in context["sources"].values()))
            self.assertNotIn("claim_refs", json.dumps(payload))
            self.assertNotIn("journal", context)
            self.assertNotIn("accounting", payload["messages"][0]["content"])
            patched = {"baseRevision": before["state"]["revision"],
                       "operations": [], "rationale": "Synthetic no-op response."}
            sender = Mock(return_value={"model": "openai/gpt-4.1", "provider": "OpenAI",
                                       "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(patched)}}],
                                       "usage": {"cost": 0.001, "prompt_tokens": 900, "completion_tokens": 100}})
            with patch.dict("os.environ", {"OPENROUTER_API_KEY": "offline-test-token"}):
                call.run(report, lambda: None, authorized_protocol_sha256=report["protocol"]["sha256"],
                         sender=sender, receipt_directory=directory)
            self.assertEqual(sender.call_count, 1)
            self.assertEqual(report["inspection"]["status"], "no-change-in-isolated-copy")
            inspection = report["inspection"]["inspection"]
            self.assertEqual(inspection["scope_impact"]["lost_active_scopes"], [])
            self.assertEqual(inspection["scope_impact"]["added_active_scopes"], [])
            self.assertEqual(inspection["recovery"], {"status": "not-exercised-no-change"})
            self.assertEqual(inspection["proposal"], patched)
            self.assertEqual(inspection["request"]["patch"], {**patched, "accounting": {}})
            self.assertEqual(inbox.snapshot(db), before)
            self.assertFalse(report["canonical_acceptance"])

    def test_overlap_adds_only_comparison_metadata_to_the_same_checkpoint(self):
        archive = wb.ROOT / "experiments/workbench/results/second-inbox-maintenance.json.gz"
        previous = json.loads(gzip.decompress(archive.read_bytes()))["protocol"]["frozen"]
        for append_only, expected in ((False, 1), (True, 7)):
            state = proposer.prepare(append_only=append_only)["protocol"]["frozen"]["before"]
            snapshot = {"state": state, "reconciliation_position": len(state["journal"])}
            before = copy.deepcopy(snapshot)
            prepared = handoff.prepare_snapshot(snapshot)["preparation"]
            context = json.loads(prepared["messages"][1]["content"])
            context.pop("replacement_source_coverage")
            overlap = context.pop("evidence_overlap")
            reply_context = context.pop("reply_context")
            self.assertEqual(overlap["status"], "complete")
            self.assertEqual(overlap["matching_pairs"], expected)
            self.assertEqual(snapshot, before)
            if append_only:
                self.assertEqual(snapshot, previous["checkpoint"]["snapshot"])
                self.assertEqual(context, json.loads(previous["operation"]["payload"]["messages"][1]["content"]))
                self.assertTrue(reply_context.keys().isdisjoint(context["sources"]))
                self.assertIn("proposal", context["sources"])
                by_ref = prepared["claim_refs"]["existing"]
                self.assertEqual({by_ref[ref] for ref in overlap["pairs"][0]["claims"]},
                                 {"notification-exception", "retry-safety-scoped"})

    def test_closure_case_keeps_authored_control_outside_the_frozen_request(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "closure.sqlite"
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                report = call.prepare_inbox(db, "closure")
            frozen = call.check(report)
            self.assertEqual(frozen["operation"]["sample"], "synthetic-inbox-closure")
            prepared = frozen["checkpoint"]["prepared"]["preparation"]
            payload = frozen["operation"]["payload"]
            self.assertEqual(payload["messages"], prepared["messages"])
            context = json.loads(payload["messages"][1]["content"])
            self.assertEqual(len(context["current_claims"]), 3)
            self.assertEqual(set(context["sources"]), {"note", "west"})
            self.assertEqual(context["evidence_overlap"]["matching_pairs"], 1)
            refs = {key: ref for ref, key in prepared["claim_refs"]["existing"].items()}
            merged = {**context["current_claims"][0], "id": "new-1",
                      "text": "At evening closure, latch the vent and leave the circulation fan running."}
            proposal = {"baseRevision": context["current_revision"], "rationale": "Authored comparison only.",
                        "operations": [{"op": "add", "assertion": merged}, *[
                            {"op": "retire", "id": refs[key], "replacement": "new-1", "reason": "Combine the east instructions."}
                            for key in ("east-fan", "east-vent")]]}
            self.assertNotIn(merged["text"], json.dumps(payload))
            before = inbox.snapshot(db)["state"]
            physical = db.read_bytes()
            inspected = call.inbox_trial.inspect(frozen["checkpoint"], json.dumps(proposal).encode())
            self.assertEqual(inspected["status"], "applicable-in-isolated-copy")
            self.assertEqual(inspected["inspection"]["scope_impact"]["lost_active_scopes"], [])
            recovery = {"status": "exercised-in-isolated-copy", "target_prefix": 1, "replayed_position": 2}
            self.assertEqual(inspected["inspection"]["recovery"], recovery)
            inverted = copy.deepcopy(proposal)
            inverted["operations"][0]["assertion"]["text"] = "At evening closure, latch the vent and turn the circulation fan off."
            east_scope = merged["scope"]
            comparison_query = "circulation fan"
            counterexample = handoff.inspect(db, json.dumps(inverted).encode(), prepared=frozen["checkpoint"]["prepared"],
                                             query=comparison_query, scope=east_scope)
            self.assertEqual(counterexample["inspection"]["recovery"], recovery)
            self.assertEqual(counterexample["semantic_judgment"], "not-evaluated")
            comparison = counterexample["inspection"]["reader_comparison"]
            self.assertEqual(comparison["exact_scope"], east_scope)
            self.assertEqual([hit["claim"]["id"] for hit in comparison["before"]["hits"]], ["east-fan"])
            bad_hit, = comparison["after"]["hits"]
            self.assertIn("fan off", bad_hit["claim"]["text"])
            self.assertEqual(bad_hit["sources"], {"note": context["sources"]["note"]["anchor"]})
            self.assertIn("leave the circulation fan running", bad_hit["claim"]["evidence"][0]["quote"])
            self.assertNotIn(json.dumps(comparison_query), payload["messages"][1]["content"])
            self.assertEqual(db.read_bytes(), physical)
            handoff.apply(db, "authored-control", inspected, inspection_sha256=inspected["inspection_sha256"])
            after = inbox.snapshot(db)["state"]
            self.assertEqual(after["claims"]["west-fan"], before["claims"]["west-fan"])
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main(["--db", str(db), "source-usage", "--source-id", "note"]), 0)
            usage = json.loads(output.getvalue())
            self.assertEqual(usage["status"], "processed")
            self.assertEqual(usage["anchor"], context["sources"]["note"]["anchor"])
            self.assertEqual([row["id"] for row in usage["active"]], ["claim-slot-1"])
            self.assertEqual([row["id"] for row in usage["historical"]], ["east-fan", "east-vent"])
            earlier = inbox.source_usage(db, "note", at_position=1)
            self.assertEqual([row["id"] for row in earlier["active"]], ["east-fan", "east-vent"])
            self.assertEqual(earlier["historical"], [])
            east = inbox.discover(db, "vent fan", scope="east greenhouse evening closure")["hits"]
            self.assertEqual([hit["claim"]["text"] for hit in east], [merged["text"]])
            west = inbox.discover(db, "circulation fan", scope="west greenhouse evening closure")["hits"]
            self.assertEqual([hit["claim"]["id"] for hit in west], ["west-fan"])
            self.assertIn("turn the circulation fan off", west[0]["claim"]["evidence"][0]["quote"])
            self.assertEqual(inbox.evidence(db, east[0]["claim"]["id"])["citations"][0]["quote"],
                             context["sources"]["note"]["text"])
            for key in ("east-fan", "east-vent"):
                self.assertEqual(wb.resolve(after, key)["text"], merged["text"])
                self.assertEqual(after["history"][key], before["claims"][key])
            self.assertEqual(after["received"], before["received"])
            receipt = inbox.restore(db, "undo-control", base_position=2,
                                    request={"targetPosition": 1, "baseRevision": after["revision"], "reason": "Exercise recovery."})
            self.assertEqual(wb.material(inbox.snapshot(db)["state"]), wb.material(before))
            inbox.replay(db, "redo-control", base_position=3, journal_position=1, base_revision=receipt["revision"])
            self.assertEqual(wb.material(inbox.snapshot(db)["state"]), wb.material(after))
            events = []
            watch.poll(db, emit=events.append)
            for label, position, operation in (("Maintained", 2, "authored-control"), ("Restored", 3, "undo-control"),
                                               ("Replayed", 4, "redo-control")):
                self.assertTrue(any(line.startswith(label) and f"reconciliation {position}," in line and line.endswith(operation)
                                    for line in events))
            with self.assertRaisesRegex(ValueError, "fixed synthetic checkpoint"):
                call.operation(frozen["checkpoint"], call.inbox_plan("retry"))

    def test_returns_controls_are_offline_and_recoverable(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "returns.sqlite"
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                report = call.prepare_inbox(db, "returns")
                frozen = call.check(report)
            value = frozen["checkpoint"]
            before = value["snapshot"]["state"]
            scope = "library returns sorting"
            self.assertEqual(frozen["operation"]["sample"], "synthetic-inbox-returns")
            messages = frozen["operation"]["payload"]["messages"]
            context = json.loads(messages[1]["content"])
            self.assertEqual(set(context), {"current_revision", "current_claims", "sources", "reply_context",
                                            "new_claim_slots", "pending_count", "evidence_overlap", "replacement_source_coverage"})
            self.assertEqual(set(context["sources"]), {"card"})
            self.assertTrue(context["sources"]["card"]["anchor"].startswith("fixture://"))
            self.assertIsNone(handoff.preview_duplicates(db))  # Not an exact-record duplicate cleanup.
            refs = {key: ref for ref, key in value["prepared"]["preparation"]["claim_refs"]["existing"].items()}
            good = {"baseRevision": 1, "rationale": "Authored control, not a model result.", "operations": [
                {"op": "retire", "id": refs["standard-returns"], "replacement": refs["blue-cart"],
                 "reason": "Same routine placement and citation."}]}
            bad_exception = {**before["claims"]["oversized-returns"], "id": "new-1",
                             "text": "Oversized returns go on the blue cart."}
            bad = {**good, "operations": [*good["operations"], {"op": "add", "assertion": bad_exception},
                   {"op": "retire", "id": refs["oversized-returns"], "replacement": "new-1", "reason": "Revise wording."}]}
            self.assertNotIn(good["rationale"], json.dumps(messages))
            self.assertNotIn(bad_exception["text"], json.dumps(messages))
            physical = db.read_bytes()
            counterexample = call.inbox_trial.inspect(value, json.dumps(bad).encode())
            self.assertEqual(counterexample["status"], "applicable-in-isolated-copy")
            self.assertEqual(counterexample["inspection"]["citation_impact"]["changes"], [])
            self.assertEqual(counterexample["semantic_judgment"], "not-evaluated")
            inspected = call.inbox_trial.inspect(value, json.dumps(good).encode())
            self.assertEqual(inspected["status"], "applicable-in-isolated-copy")
            self.assertEqual(db.read_bytes(), physical)
            digest = inspected["inspection_sha256"]
            receipt = handoff.apply(db, "authored-returns", inspected, inspection_sha256=digest)
            after = inbox.snapshot(db)["state"]
            self.assertEqual(after["claims"], {key: before["claims"][key] for key in ("blue-cart", "oversized-returns")})
            self.assertEqual(inbox.browse(db, scope)["claims"], list(after["claims"].values()))
            self.assertEqual(inbox.discover(db, "side shelf", scope=scope)["hits"][0]["claim"]["id"], "oversized-returns")
            trail = inbox.evidence(db, "standard-returns", locate_quotes=True)
            self.assertEqual(trail["status"], "historical-claim")
            self.assertEqual(trail["claim"], before["claims"]["standard-returns"])
            history, = inbox.discover(db, scope_history=scope)["records"]
            self.assertEqual(history["current_reference"], {"id": "blue-cart", "scope": scope})
            self.assertEqual(inbox.verify_inspection(db, 2, inspected)["inspection_sha256"], digest)
            restored = inbox.restore(db, "undo-returns", base_position=receipt["position"], request={
                "baseRevision": receipt["revision"], "targetPosition": 1, "reason": "Rehearse recovery."})
            self.assertEqual(wb.material(inbox.snapshot(db)["state"]), wb.material(before))
            inbox.replay(db, "redo-returns", base_position=restored["position"], journal_position=1,
                         base_revision=restored["revision"])
            replayed = inbox.snapshot(db)["state"]
            self.assertEqual(wb.material(replayed), wb.material(after))
            self.assertEqual(replayed["received"], before["received"])
            self.assertEqual(replayed["history"], after["history"])
            self.assertEqual(inbox.activity(db)["positions"], (4, 1))

    def test_saved_returns_response_reproduces_the_reader_change_offline(self):
        archive = wb.ROOT / "experiments/workbench/results/first-inbox-returns.json"
        result = json.loads(archive.read_text())
        self.assertEqual((result["attempts"], result["accounted_usd"], result["unknown_billing"]), (1, 0.003378, 0))
        checkpoint = call.inbox_trial.checkpoint(call.inbox_trial.reference_snapshot("returns"))
        inspected = call.inbox_trial.inspect(checkpoint, result["response_content"].encode())
        self.assertEqual(inspected["status"], result["proposal_status"])
        self.assertFalse(result["canonical_acceptance"])
        before = checkpoint["snapshot"]["state"]
        request = inspected["inspection"]["request"]
        after = wb.maintain(before, request["patch"], request["analysis"], request["route"])
        self.assertEqual(after["history"], before["history"])
        self.assertEqual(after["received"], before["received"])
        self.assertEqual(after["claims"], {key: before["claims"][key] for key in ("blue-cart", "oversized-returns")})
        self.assertEqual(wb.resolve(after, "standard-returns"), after["claims"]["blue-cart"])
        for state, view in zip((before, after, before, after), result["reader_views"], strict=True):
            scope = view["scope"]
            self.assertEqual(sorted(wb.scoped_claims(state, scope)), view["active_ids"])
            for query, expected in view["search_hits"].items():
                self.assertEqual([hit["claim"]["id"] for hit in wb.discover(state, query, scope=scope)["hits"]], expected)
        for claim_id, recorded in result["verified_quotes_at_apply"].items():
            trail = wb.claim_evidence(after, claim_id, locate_quotes=True)
            citation, = trail["citations"]
            span, = citation["quote_locations"]["matches"]
            self.assertEqual(recorded, {"status": trail["status"], "source": citation["source"], "quote": citation["quote"], **span})

    def test_ticket_trial_freezes_both_sides_of_the_noon_boundary(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "tickets.sqlite"
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                report = call.prepare_inbox(db, "tickets")
                frozen = call.check(report)
            payload = frozen["operation"]["payload"]
            self.assertEqual(frozen["operation"]["sample"], "synthetic-inbox-tickets")
            context = json.loads(payload["messages"][1]["content"])
            pair, = context["evidence_overlap"]["pairs"]
            self.assertEqual(pair["shared_quote_count"], 1)
            scopes = {"museum ticket sorting before noon": "morning-tray",
                      "museum ticket sorting from noon onward": "later-tray"}
            for scope, claim_id in scopes.items():
                claims = inbox.browse(db, scope)["claims"]
                self.assertEqual([claim["id"] for claim in claims], [claim_id])
            self.assertNotIn("11:59", json.dumps(payload))
            self.assertNotIn("reader_tasks", context)

    def test_recorded_ticket_no_op_preserves_both_reader_paths(self):
        archive = wb.ROOT / "experiments/workbench/results/first-inbox-tickets.json"
        result = json.loads(archive.read_text())
        self.assertEqual((result["attempts"], result["known_cost_usd"], result["unknown_billing"]), (1, 0.002564, 0))
        value = call.inbox_trial.checkpoint(call.inbox_trial.reference_snapshot("tickets"))
        inspected = call.inbox_trial.inspect(value, result["response_content"].encode())
        self.assertEqual(inspected["status"], "no-change-in-isolated-copy")
        self.assertEqual(inspected["inspection"]["recovery"], {"status": "not-exercised-no-change"})
        state = value["snapshot"]["state"]
        for row in result["reader_views"]:
            claim, = wb.scope_view(state, row["scope"])["claims"]
            self.assertEqual((claim["id"], claim["text"]), (row["claim_id"], row["answer"]))
            citation, = wb.claim_evidence(state, claim["id"], locate_quotes=True)["citations"]
            self.assertEqual(citation["quote"], row["quote"])
            self.assertEqual(citation["quote_locations"]["matches"],
                             [{key: row[key] for key in ("startByte", "endByte")}])

    def test_frames_trial_keeps_both_evidence_paths_in_the_prompt(self):
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            db = Path(directory) / "frames.sqlite"
            frozen = call.check(call.prepare_inbox(db, "frames"))
            context = json.loads(frozen["operation"]["payload"]["messages"][1]["content"])
            self.assertEqual(set(context["sources"]), {"guide", "note"})
            self.assertEqual(context["evidence_overlap"]["matching_pairs"], 0)
            self.assertEqual(len(context["current_claims"]), 2)
            self.assertNotIn("reader_tasks", context)
            self.assertEqual(inbox.activity(db)["positions"], (1, 2))

    def test_recorded_frames_addition_preserves_routes_but_adds_overlap(self):
        archive = wb.ROOT / "experiments/workbench/results/first-inbox-frames.json"
        result = json.loads(archive.read_text())
        self.assertEqual((result["attempts"], result["known_cost_usd"], result["unknown_billing"]), (1, 0.003906, 0))
        value = call.inbox_trial.checkpoint(call.inbox_trial.reference_snapshot("frames"))
        inspected = call.inbox_trial.inspect(value, result["response_content"].encode())
        self.assertEqual(inspected["inspection"]["reused_active_citations"], [{
            "claim_id": "claim-slot-1", "scope": "gallery frame staging", "surviving_claim_ids": ["drying-shelf", "felt-rack"],
        }])
        self.assertEqual(inspected["status"], result["proposal_status"])
        before = value["snapshot"]["state"]
        request = inspected["inspection"]["request"]
        self.assertEqual([op["op"] for op in request["patch"]["operations"]], ["add"])
        after = wb.maintain(before, request["patch"], request["analysis"], request["route"])
        self.assertEqual({key: after["claims"][key] for key in before["claims"]}, before["claims"])
        self.assertEqual(after["received"], before["received"])
        for state, view in zip((before, after, before, after), result["reader_views"], strict=True):
            scope = view["scope"]
            self.assertEqual(sorted(wb.scoped_claims(state, scope)), view["active_ids"])
            for query, expected in view["search_hits"].items():
                self.assertEqual([hit["claim"]["id"] for hit in wb.discover(state, query, scope=scope)["hits"]], expected)
        for key, expected in result["verified_quotes_at_apply"].items():
            trail = wb.claim_evidence(after, key, locate_quotes=True)
            actual = [{"source": c["source"], "quote": c["quote"], **c["quote_locations"]["matches"][0]}
                      for c in trail["citations"]]
            self.assertEqual(actual, expected)

    def test_frames_authored_retirements_preserve_citations_and_history(self):
        archive = wb.ROOT / "experiments/workbench/results/first-inbox-frames.json"
        recorded = json.loads(archive.read_text())
        with TemporaryDirectory() as directory:
            db = Path(directory) / "frames.sqlite"
            value = call.inbox_trial.seed(db, "frames")
            before = value["snapshot"]["state"]
            prepared = value["prepared"]["preparation"]
            system, _ = prepared["messages"]
            self.assertIn("original ID, wording, scope and citations remain inspectable", system["content"])
            self.assertIn("not a substitute for active guidance", system["content"])
            candidate = json.loads(recorded["response_content"])
            addition, = candidate["operations"]
            candidate["rationale"] = "Authored counterfactual: exercise historical access after retirement."
            candidate["operations"].extend(
                {"op": "retire", "id": ref, "replacement": addition["assertion"]["id"], "reason": "Keep both evidence paths."}
                for ref in prepared["claim_refs"]["existing"])
            inspected = call.inbox_trial.inspect(value, json.dumps(candidate).encode())
            self.assertEqual(inspected["status"], "applicable-in-isolated-copy")
            self.assertEqual(inspected["inspection"]["citation_impact"]["changes"], [])
            self.assertEqual(inspected["inspection"]["reused_active_citations"], [])
            applied = handoff.apply(db, "authored-frames", inspected, inspection_sha256=inspected["inspection_sha256"])
            scope = "gallery frame staging"
            impact = inspected["inspection"]["scope_impact"]
            self.assertEqual(impact["active_membership_changes"], [{
                "scope": scope, "active_before": 2, "active_after": 1,
                "added_claim_ids": ["claim-slot-1"], "removed_claim_ids": ["drying-shelf", "felt-rack"],
            }])
            self.assertEqual(inbox.explain(db, applied["position"])["scope_impact"], impact)
            survivor, = inbox.browse(db, scope)["claims"]
            self.assertEqual(survivor["text"], addition["assertion"]["text"])
            self.assertEqual({c["source"] for c in survivor["evidence"]}, {"guide", "note"})
            after = inbox.snapshot(db)["state"]
            for key, original in before["claims"].items():
                trail = inbox.evidence(db, key, locate_quotes=True)
                self.assertEqual((trail["status"], trail["claim"]), ("historical-claim", original))
                self.assertTrue(trail["citations"][0]["quote_locations"]["matches"])
                self.assertEqual(wb.resolve(after, key), survivor)
            self.assertEqual(len(inbox.discover(db, scope_history=scope)["records"]), 2)
            undo = inbox.restore(db, "undo-authored-frames", base_position=applied["position"], request={
                "baseRevision": applied["revision"], "targetPosition": 1, "reason": "Recover both originals."})
            self.assertEqual(wb.material(inbox.snapshot(db)["state"]), wb.material(before))
            inbox.replay(db, "replay-authored-frames", base_position=undo["position"], journal_position=1,
                         base_revision=undo["revision"])
            self.assertEqual(wb.material(inbox.snapshot(db)["state"]), wb.material(after))

    def test_recorded_kits_retirement_is_rejected_for_dropping_a_source(self):
        archive = wb.ROOT / "experiments/workbench/results/first-inbox-kits.json"
        result = json.loads(archive.read_text())
        self.assertEqual((result["attempts"], result["known_cost_usd"], result["unknown_billing"]), (1, 0.003032, 0))
        with TemporaryDirectory() as directory:
            db = Path(directory) / "kits.sqlite"
            value = call.inbox_trial.seed(db, "kits")
            physical = db.read_bytes()
            proposal = json.loads(result["response_content"])
            retire, = proposal["operations"]
            refs = value["prepared"]["preparation"]["claim_refs"]["existing"]
            self.assertEqual((refs[retire["id"]], refs[retire["replacement"]]), ("desk-return", "signed-extension"))
            inspected = call.inbox_trial.inspect(value, result["response_content"].encode())
            detail = inspected.pop("missing_replacement_sources")
            self.assertEqual(detail, {"retiring_claim_id": "desk-return", "replacement_claim_id": "signed-extension",
                                      "missing_source_ids": ["desk"]})
            self.assertEqual(inspected, result["inspection"])
            claims = inbox.browse(db, "workshop kit checkout")["claims"]
            self.assertEqual([claim["id"] for claim in claims], result["active_ids"])
            self.assertEqual(inbox.activity(db)["positions"], (1, 2))
            self.assertEqual(db.read_bytes(), physical)

    def test_recorded_passes_proposal_still_drops_a_source_under_explicit_rule(self):
        archive = wb.ROOT / "experiments/workbench/results/first-inbox-passes.json"
        result = json.loads(archive.read_text())
        self.assertEqual((result["attempts"], result["known_cost_usd"], result["unknown_billing"]), (1, 0.003868, 0))
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            db = Path(directory) / "passes.sqlite"
            frozen = call.check(call.prepare_inbox(db, "passes"))
            value = frozen["checkpoint"]
            system, user = frozen["operation"]["payload"]["messages"]
            self.assertIn("Citations on the historical claim do not count", system["content"])
            self.assertEqual(set(json.loads(user["content"])["sources"]), {"access", "desk"})
            physical = db.read_bytes()
            inspected = call.inbox_trial.inspect(value, result["response_content"].encode())
            detail = inspected.pop("missing_replacement_sources")
            self.assertEqual(detail, {"retiring_claim_id": "front-desk", "replacement_claim_id": "confirmed-pickup",
                                      "missing_source_ids": ["desk"]})
            self.assertEqual(inspected, result["inspection"])
            patch_path = db.with_suffix(".patch.json")
            patch_path.write_text(result["response_content"])
            prepared_path = db.with_suffix(".prepared.json")
            prepared_path.write_text(json.dumps(value["prepared"]))
            output = db.with_suffix(".inspection.json")
            with redirect_stderr(io.StringIO()) as stderr, self.assertRaises(SystemExit) as exit_status:
                handoff.main(["--db", str(db), "inspect", "--patch", str(patch_path),
                              "--prepared", str(prepared_path), "--output", str(output)])
            self.assertEqual(exit_status.exception.code, 1)
            self.assertEqual(stderr.getvalue(), f"replacement drops source discovery paths: {json.dumps(detail)}\n")
            self.assertFalse(output.exists())
            self.assertEqual(inbox.source_usage(db, "desk")["active"],
                             [{"id": "front-desk", "scope": "reading room pass collection"}])
            self.assertEqual(inbox.activity(db)["positions"], (1, 2))
            self.assertEqual(db.read_bytes(), physical)

    def test_authored_kits_replacement_preserves_both_active_citation_paths(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "kits.sqlite"
            value = call.inbox_trial.seed(db, "kits")
            before = value["snapshot"]["state"]
            prepared = value["prepared"]["preparation"]
            prompt = prepared["messages"][0]["content"]
            self.assertIn("every source ID in the retiring claim's evidence", prompt)
            self.assertIn("Citations on the historical claim do not count", prompt)
            refs = prepared["claim_refs"]["existing"]
            qualified = before["claims"]["signed-extension"]
            replacement = {**qualified, "id": "new-1", "evidence": [
                *qualified["evidence"], *before["claims"]["desk-return"]["evidence"]]}
            control = {"baseRevision": 1, "rationale": "Authored control: preserve both source paths.", "operations": [
                {"op": "add", "assertion": replacement},
                *[{"op": "retire", "id": ref, "replacement": "new-1", "reason": "Retain both active citations."} for ref in refs],
            ]}
            self.assertNotIn(control["rationale"], json.dumps(prepared["messages"]))
            report = call.inbox_trial.inspect(value, json.dumps(control).encode())
            self.assertEqual(report["status"], "applicable-in-isolated-copy")
            self.assertEqual(report["inspection"]["citation_impact"]["changes"], [])
            applied = handoff.apply(db, "authored-kits", report, inspection_sha256=report["inspection_sha256"])
            after = inbox.snapshot(db)["state"]
            claim, = inbox.browse(db, qualified["scope"])["claims"]
            self.assertEqual(claim["text"], qualified["text"])
            self.assertEqual(claim["evidence"], replacement["evidence"])
            for source in ("desk", "loan"):
                self.assertEqual(inbox.source_usage(db, source)["active"], [{"id": claim["id"], "scope": claim["scope"]}])
            for key, original in before["claims"].items():
                self.assertEqual(inbox.evidence(db, key)["claim"], original)
                self.assertEqual(wb.resolve(after, key), claim)
            ids = {r["historical"]["id"] for r in inbox.discover(db, scope_history=claim["scope"])["records"]}
            self.assertEqual(ids, before["claims"].keys())
            undo = inbox.restore(db, "undo-authored-kits", base_position=applied["position"], request={
                "baseRevision": applied["revision"], "targetPosition": 1, "reason": "Restore the original claims."})
            self.assertEqual(wb.material(inbox.snapshot(db)["state"]), wb.material(before))
            replay = inbox.replay(db, "replay-authored-kits", base_position=undo["position"], journal_position=1,
                                 base_revision=undo["revision"])
            self.assertEqual(replay["position"], 4)
            self.assertEqual(wb.material(inbox.snapshot(db)["state"]), wb.material(after))
            self.assertEqual(inbox.activity(db)["positions"], (4, 2))

    def test_directional_source_coverage_matches_archived_rejections(self):
        for case, order in (("kits", ["desk", "loan"]), ("passes", ["access", "desk"])):
            with self.subTest(case=case):
                value = call.inbox_trial.checkpoint(call.inbox_trial.reference_snapshot(case))
                context = json.loads(value["prepared"]["preparation"]["messages"][1]["content"])
                self.assertEqual(context["evidence_overlap"]["pairs"], [])
                self.assertEqual(context["replacement_source_coverage"], {"status": "complete", "pairs": [{
                    "claims": ["existing-1", "existing-2"], "sources_only_in_first": order[:1],
                    "sources_only_in_second": order[1:],
                }]})
        tickets = handoff.prepare_snapshot(call.inbox_trial.reference_snapshot("tickets"))["preparation"]
        self.assertEqual(json.loads(tickets["messages"][1]["content"])["replacement_source_coverage"]["pairs"], [])
        claim = {"id": "one", "scope": "s", "evidence": [{"source": "card"}]}
        self.assertEqual(handoff._replacement_source_coverage([claim] * 9),
                         {"status": "skipped-claim-limit", "pairs": []})

    def test_recorded_maps_addition_preserves_sources_but_adds_overlap(self):
        result = json.loads((wb.ROOT / "experiments/workbench/results/first-inbox-maps.json").read_text())
        self.assertEqual((result["attempts"], result["known_cost_usd"], result["unknown_billing"]), (1, 0.004404, 0))
        value = call.inbox_trial.checkpoint(call.inbox_trial.reference_snapshot("maps"))
        context = json.loads(value["prepared"]["preparation"]["messages"][1]["content"])
        self.assertEqual(context["replacement_source_coverage"]["pairs"], [{
            "claims": ["existing-1", "existing-2"], "sources_only_in_first": ["sign"], "sources_only_in_second": ["card"],
        }])
        inspected = call.inbox_trial.inspect(value, result["response_content"].encode())
        self.assertEqual(inspected["inspection"]["reused_active_citations"], [{
            "claim_id": "claim-slot-1", "scope": "exhibit map returns", "surviving_claim_ids": ["sleeve-exception"],
        }])
        self.assertEqual(inspected["inspection"]["scope_impact"]["active_membership_changes"], [{
            "scope": "exhibit map returns", "active_before": 2, "active_after": 3,
            "added_claim_ids": ["claim-slot-1"], "removed_claim_ids": [],
        }])
        self.assertEqual(inspected["status"], result["proposal_status"])
        before = value["snapshot"]["state"]
        request = inspected["inspection"]["request"]
        self.assertEqual([op["op"] for op in request["patch"]["operations"]], ["add"])
        after = wb.maintain(before, request["patch"], request["analysis"], request["route"])
        self.assertEqual({key: after["claims"][key] for key in before["claims"]}, before["claims"])
        for state, view in zip((before, after, before, after), result["reader_views"], strict=True):
            scope = view["scope"]
            self.assertEqual(sorted(wb.scoped_claims(state, scope)), view["active_ids"])
            for query, expected in view["search_hits"].items():
                self.assertEqual([hit["claim"]["id"] for hit in wb.discover(state, query, scope=scope)["hits"]], expected)
        for key, expected in result["verified_quotes_at_apply"].items():
            trail = wb.claim_evidence(after, key, locate_quotes=True)
            self.assertEqual([{"source": c["source"], "quote": c["quote"], **c["quote_locations"]["matches"][0]}
                              for c in trail["citations"]], expected)

    def test_browse_closure_scopes_without_a_query(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "closure.sqlite"
            call.inbox_trial.seed(db, "closure")
            inbox.receive(db, "pending", {"kind": "conversation", "text": "Pending canary.",
                                          "anchor": "fixture://greenhouse/pending", "scope": "east greenhouse evening closure"})
            physical = db.read_bytes()
            east = "east greenhouse evening closure"
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main(["--db", str(db), "browse", "--scope", east]), 0)
            view = json.loads(output.getvalue())
            self.assertEqual([claim["id"] for claim in view["claims"]], ["east-fan", "east-vent"])
            self.assertEqual(view["source_anchors"], {"note": "fixture://greenhouse/closing-note"})
            self.assertEqual(view["pending"], ["pending"])
            self.assertNotIn("Pending canary.", output.getvalue())
            west = inbox.browse(db, "west greenhouse evening closure")
            self.assertEqual([claim["id"] for claim in west["claims"]], ["west-fan"])
            self.assertEqual(inbox.browse(db, "greenhouse")["status"], "no-matching-knowledge")
            self.assertEqual(inbox.browse(db, east, at_position=0)["claims"], [])
            self.assertIsNone(inbox.browse(db, east, at_position=1)["pending"])
            self.assertEqual(db.read_bytes(), physical)

    def test_saved_closure_response_reproduces_no_change_offline(self):
        artifact = wb.ROOT / "experiments/workbench/results/first-inbox-closure.json"
        raw = artifact.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),
                         "81988c901545993d9a20fd5f2a5ed851a5a51d80b7d55d40a51a268034bd66cb")
        result = json.loads(raw)
        self.assertEqual((result["attempts"], result["known_cost_usd"], result["unknown_billing"]), (1, 0.003128, 0))
        checkpoint = call.inbox_trial.checkpoint(call.inbox_trial.reference_snapshot("closure"))
        inspected = call.inbox_trial.inspect(checkpoint, result["response_content"].encode())
        self.assertEqual(inspected["status"], result["proposal_status"])
        self.assertEqual(inspected["semantic_judgment"], "not-evaluated")
        self.assertEqual(inspected["inspection"]["before"], inspected["inspection"]["after"])
        self.assertFalse(inspected["inspection"]["changed"])

    def test_rehashed_substitution_cannot_use_trial_route(self):
        with TemporaryDirectory() as directory:
            report = call.prepare_inbox(Path(directory) / "trial.sqlite")
        modified = copy.deepcopy(report)
        frozen = modified["protocol"]["frozen"]
        frozen["checkpoint"]["prepared"]["preparation"]["messages"][1]["content"] = "different evidence"
        modified["protocol"]["sha256"] = call.proposer.digest(frozen)
        with self.assertRaisesRegex(ValueError, "fixed synthetic checkpoint"):
            call.check(modified)
