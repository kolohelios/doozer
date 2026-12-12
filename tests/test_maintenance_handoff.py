import copy
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import maintenance_handoff as handoff, provenance, source_inbox as inbox, watch_workbench, workbench as wb
from tests.test_source_inbox import SOURCE, reconciliation


class MaintenanceHandoffTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "inbox.sqlite"
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        old = inbox.snapshot(self.path)["state"]["claims"]["claim-count-one"]
        claim = {**old, "id": "scoped-count"}
        self.patch = {"baseRevision": 1, "accounting": {}, "rationale": "Make a new scoped revision.",
                      "operations": [{"op": "add", "assertion": claim},
                                     {"op": "retire", "id": old["id"], "replacement": claim["id"], "reason": "Keep source access."}]}
        self.raw = json.dumps(self.patch, indent=2).encode()
        self.local_patch = copy.deepcopy(self.patch)
        del self.local_patch["accounting"]
        self.local_patch["operations"][0]["assertion"]["id"] = "new-1"
        self.local_patch["operations"][1].update(id="existing-1", replacement="new-1")
        self.local_raw = json.dumps(self.local_patch, indent=2).encode()

    def test_inspect_is_read_only_and_exact_apply_is_idempotent(self):
        physical = self.path.read_bytes()
        report = handoff.inspect(self.path, self.raw)
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(report["inspection"]["before"]["claims"], ["claim-count-one"])
        self.assertEqual(report["inspection"]["after"]["claims"], ["scoped-count"])
        self.assertEqual(report["semantic_judgment"], "not-evaluated")
        impact = report["inspection"]["scope_impact"]
        self.assertEqual(impact["lost_active_scopes"], [])
        self.assertEqual(impact["added_active_scopes"], [])
        digest = report["inspection_sha256"]
        receipt = handoff.apply(self.path, "maintain-one", report, inspection_sha256=digest)
        self.assertEqual(handoff.apply(self.path, "maintain-one", report, inspection_sha256=digest), receipt)
        self.assertEqual(receipt["inspection_sha256"], digest)
        self.assertEqual(inbox.explain(self.path, receipt["position"])["inspection_sha256"], digest)
        verified = inbox.verify_inspection(self.path, receipt["position"], report)
        self.assertEqual(verified["inspection_sha256"], digest)
        self.assertEqual(verified["operation_id"], "maintain-one")
        altered = {**report, "inspection": {**report["inspection"], "before": None}}
        with self.assertRaisesRegex(ValueError, "does not match"):
            inbox.verify_inspection(self.path, receipt["position"], altered)
        with self.assertRaisesRegex(ValueError, "operation identity reused with different content"):
            inbox.maintain(self.path, "maintain-one", **report["inspection"]["request"])
        snapshot = inbox.snapshot(self.path, include_inspections=True)
        saved = snapshot["state"]
        exported = provenance.project(saved, dataset_id="maintenance-fixture",
                                      inspection_hashes=snapshot["inspection_hashes"])
        marked = [node for node in exported["@graph"] if "doozer:inspectionSha256" in node]
        self.assertEqual(len(marked), 1)
        self.assertEqual(marked[0]["doozer:inspectionSha256"], digest)
        self.assertTrue(marked[0]["doozer:maintenance"])
        self.assertEqual(saved["journal"][-1]["patch"], self.patch)
        self.assertEqual(wb.resolve(saved, "claim-count-one")["id"], "scoped-count")

    def test_inspected_no_op_does_not_record_receipt(self):
        raw = json.dumps({**self.patch, "operations": [], "rationale": "Keep the existing claims."}).encode()
        report = handoff.inspect(self.path, raw)
        physical = self.path.read_bytes()
        receipt = handoff.apply(self.path, "maintain-no-op", report, inspection_sha256=report["inspection_sha256"])
        self.assertEqual(receipt["status"], "no-change")
        self.assertNotIn("inspection_sha256", receipt)
        self.assertEqual(inbox.snapshot(self.path, include_inspections=True)["inspection_hashes"], {})
        self.assertEqual(self.path.read_bytes(), physical)

    def test_inspection_reports_replaced_quote_without_losing_source_path(self):
        physical = self.path.read_bytes()
        preserved = handoff.inspect(self.path, self.raw)
        self.assertEqual(preserved["inspection"]["citation_impact"]["changes"], [])
        candidate = copy.deepcopy(self.patch)
        candidate["operations"][0]["assertion"]["evidence"][0]["quote"] = "lanterns twice"
        report = handoff.inspect(self.path, json.dumps(candidate).encode())
        self.assertEqual(report["inspection"]["citation_impact"]["changes"], [{
            "retired_claim_id": "claim-count-one", "replacement_id": "scoped-count",
            "missing_exact_citations": [{"source": "count-one", "quote": SOURCE["text"]}],
        }])
        self.assertEqual(report["semantic_judgment"], "not-evaluated")
        self.assertEqual(self.path.read_bytes(), physical)
        receipt = handoff.apply(self.path, "shorten-quote", report, inspection_sha256=report["inspection_sha256"])
        original, = inbox.evidence(self.path, "claim-count-one")["citations"]
        self.assertEqual(original["quote"], SOURCE["text"])
        inbox.restore(self.path, "undo-shortening", base_position=receipt["position"],
                      request={"baseRevision": receipt["revision"], "targetPosition": 1, "reason": "Recover original quote."})
        physical = self.path.read_bytes()
        detail = inbox.explain(self.path, receipt["position"])
        self.assertEqual(detail["citation_impact"], report["inspection"]["citation_impact"])
        self.assertEqual(detail["scope_impact"], report["inspection"]["scope_impact"])
        self.assertEqual(self.path.read_bytes(), physical)

    def test_scope_catalog_distinguishes_active_and_historical_labels(self):
        candidate = copy.deepcopy(self.patch)
        candidate["operations"][0]["assertion"]["scope"] = "storage inventory"
        report = handoff.inspect(self.path, json.dumps(candidate).encode())
        handoff.apply(self.path, "move-inventory", report, inspection_sha256=report["inspection_sha256"])
        inbox.restore(self.path, "undo-move", base_position=2,
                      request={"baseRevision": 2, "targetPosition": 1, "reason": "Recover the prior scope."})
        inbox.receive(self.path, "pending", {**SOURCE, "scope": "unprocessed source label"})
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "list-scopes", "--at-position", "2", "--limit", "1"]), 0)
        first = json.loads(output.getvalue())
        self.assertEqual(first["scopes"], [{"scope": "inventory", "active": 0, "historical": 1}])
        self.assertEqual(first["scope_count"], 2)
        self.assertEqual(first["positions"], {"reconciliation": 2, "intake": None})
        second = inbox.list_scopes(self.path, at_position=2, limit=1, offset=first["next_offset"])
        self.assertEqual(second["scopes"], [{"scope": "storage inventory", "active": 1, "historical": 0}])
        self.assertIsNone(second["next_offset"])
        self.assertEqual(inbox.list_scopes(self.path, at_position=1)["scopes"],
                         [{"scope": "inventory", "active": 1, "historical": 0}])
        self.assertEqual(inbox.list_scopes(self.path)["scopes"], [
            {"scope": "inventory", "active": 1, "historical": 0},
            {"scope": "storage inventory", "active": 0, "historical": 1},
        ])
        self.assertNotIn(SOURCE["text"], output.getvalue())
        active = {"active": 1, "historical": 0}
        retired = {"active": 0, "historical": 1}
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "compare-scopes", "--from-position", "1",
                                         "--to-position", "2", "--limit", "1"]), 0)
        delta = json.loads(output.getvalue())
        self.assertEqual(delta["changes"], [{"scope": "inventory", "before": active, "after": retired}])
        self.assertEqual(delta["change_count"], 2)
        page = inbox.compare_scopes(self.path, from_position=1, to_position=2, limit=1, offset=delta["next_offset"])
        self.assertEqual(page["changes"], [{"scope": "storage inventory", "before": None, "after": active}])
        self.assertIsNone(page["next_offset"])
        restored = inbox.compare_scopes(self.path, from_position=2, to_position=3)
        self.assertEqual(restored["changes"], [{"scope": "inventory", "before": retired, "after": active},
                                               {"scope": "storage inventory", "before": active, "after": retired}])
        absent = inbox.compare_scopes(self.path, from_position=1, to_position=3)
        self.assertEqual(absent["changes"], [{"scope": "storage inventory", "before": None, "after": retired}])
        self.assertNotIn(SOURCE["text"], output.getvalue())
        self.assertEqual(self.path.read_bytes(), physical)

    def test_scope_comparison_tracks_redirect_chain_without_membership_change(self):
        first = copy.deepcopy(self.patch)
        first["operations"][0]["assertion"]["scope"] = "storage inventory"
        report = handoff.inspect(self.path, json.dumps(first).encode())
        handoff.apply(self.path, "move-inventory", report, inspection_sha256=report["inspection_sha256"])
        target = first["operations"][0]["assertion"]
        second = {**first, "baseRevision": 2, "operations": [
            {"op": "add", "assertion": {**target, "id": "latest-count", "scope": "closing inventory",
                                         "evidence": [{"source": "count-one", "quote": "lanterns twice"}]}},
            {"op": "retire", "id": target["id"], "replacement": "latest-count", "reason": "Retain the source path."},
        ]}
        physical = self.path.read_bytes()
        report = handoff.inspect(self.path, json.dumps(second).encode(), scope="inventory")
        self.assertEqual(self.path.read_bytes(), physical)
        preview = report["inspection"]["reader_comparison"]
        change = {"claim_id": "claim-count-one", "before": {"id": "scoped-count", "scope": "storage inventory"},
                  "after": {"id": "latest-count", "scope": "closing inventory"}}
        self.assertEqual(preview["historical_reference_changes"], [change])
        handoff.apply(self.path, "move-inventory-again", report, inspection_sha256=report["inspection_sha256"])
        explanation = inbox.explain(self.path, 3, scope="inventory")
        self.assertEqual(explanation["reader_comparison"]["historical_reference_changes"], [change])
        self.assertNotIn("reader_comparison", inbox.explain(self.path, 3))
        undo_request = {"baseRevision": 3, "targetPosition": 2, "reason": "Recover the prior reference."}
        physical = self.path.read_bytes()
        undo_preview = inbox.preview_restore(self.path, base_position=3, request=undo_request)
        self.assertEqual(undo_preview["redirects_added"], {})
        self.assertEqual(undo_preview["redirects_removed"], {"scoped-count": "latest-count"})
        self.assertEqual(self.path.read_bytes(), physical)
        inbox.restore(self.path, "undo-second-move", base_position=3, request=undo_request)
        detail = inbox.explain(self.path, 4)
        reverse = {**change, "before": change["after"], "after": change["before"]}
        self.assertEqual(undo_preview["historical_reference_changes"], [reverse])
        for field in ("redirects_added", "redirects_removed", "historical_reference_changes"):
            self.assertEqual(undo_preview[field], detail[field])
        for start, end, expected in ((2, 3, [change]), (3, 4, [reverse]), (2, 4, [])):
            result = inbox.compare(self.path, scope="inventory", from_position=start, to_position=end)
            self.assertEqual(result["historical_reference_changes"], expected)
            self.assertEqual(result["removed_claim_ids"], [])
            self.assertEqual(result["added_claim_ids"], [])
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(watch_workbench.main(["--db", str(self.path), "--explain", "3", "--scope", "inventory"]), 0)
        self.assertEqual(json.loads(output.getvalue()), explanation)
        self.assertEqual(explanation["reader_comparison"],
                         inbox.compare(self.path, scope="inventory", from_position=2, to_position=3))
        restored = inbox.explain(self.path, 4, scope="inventory")["reader_comparison"]
        self.assertEqual(restored["historical_reference_changes"], [reverse])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "evidence", "--claim", "claim-count-one",
                                         "--at-position", "3", "--follow-reference", "--quote-locations"]), 0)
        followed = json.loads(output.getvalue())
        original = inbox.evidence(self.path, "claim-count-one", at_position=3, locate_quotes=True)
        self.assertEqual(followed.pop("resolved_reference"),
                         inbox.evidence(self.path, "latest-count", at_position=3, locate_quotes=True))
        self.assertEqual(followed.pop("reference_path"), ["claim-count-one", "scoped-count", "latest-count"])
        self.assertEqual(followed.pop("missing_exact_citations"), original["claim"]["evidence"])
        self.assertIn("does not establish applicability", followed.pop("reference_boundary"))
        self.assertEqual(followed, original)
        self.assertEqual(original["claim"]["scope"], "inventory")
        for position in (2, 4):
            trail = inbox.evidence(self.path, "claim-count-one", at_position=position, follow_reference=True)
            self.assertEqual(trail["resolved_reference"]["claim"]["scope"], "storage inventory")
            self.assertEqual(trail["reference_path"], ["claim-count-one", "scoped-count"])
            self.assertEqual(trail["missing_exact_citations"], [])
        for position in (0, 1):
            trail = inbox.evidence(self.path, "claim-count-one", at_position=position, follow_reference=True)
            self.assertIsNone(trail["resolved_reference"])
            self.assertEqual(trail["reference_path"], [])
            self.assertIsNone(trail["missing_exact_citations"])
        replay_request = {"base_position": 4, "journal_position": 2, "base_revision": 4}
        redo_preview = inbox.preview_replay(self.path, **replay_request)
        self.assertEqual(redo_preview["redirects_added"], {"scoped-count": "latest-count"})
        self.assertEqual(redo_preview["redirects_removed"], {})
        self.assertEqual(self.path.read_bytes(), physical)
        receipt = inbox.replay(self.path, "redo-second-move", **replay_request)
        detail = inbox.explain(self.path, receipt["position"])
        self.assertEqual(redo_preview["historical_reference_changes"], [change])
        for field in ("redirects_added", "redirects_removed", "historical_reference_changes"):
            self.assertEqual(redo_preview[field], detail[field])
        trail = inbox.evidence(self.path, "claim-count-one", follow_reference=True)
        self.assertEqual(trail["reference_path"], ["claim-count-one", "scoped-count", "latest-count"])

    def test_inspection_names_lost_scope_and_historical_access(self):
        physical = self.path.read_bytes()
        candidate = copy.deepcopy(self.local_patch)
        candidate["operations"][0]["assertion"]["scope"] = "storage inventory"
        prepared = handoff.prepare(self.path)
        patch_path = self.path.with_suffix(".patch.json")
        prepared_path = self.path.with_suffix(".prepared.json")
        output_path = self.path.with_suffix(".inspection.json")
        patch_path.write_text(json.dumps(candidate))
        prepared_path.write_text(json.dumps(prepared))
        with redirect_stdout(io.StringIO()):
            self.assertEqual(handoff.main(["--db", str(self.path), "inspect", "--patch", str(patch_path),
                                          "--prepared", str(prepared_path), "--query", "lanterns", "--scope", "inventory",
                                          "--output", str(output_path)]), 0)
        report = json.loads(output_path.read_text())
        comparison = report["inspection"]["reader_comparison"]
        self.assertEqual([hit["claim"]["id"] for hit in comparison["before"]["hits"]], ["claim-count-one"])
        self.assertEqual(comparison["after"]["hits"], [])
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(report["semantic_judgment"], "not-evaluated")
        impact = report["inspection"]["scope_impact"]
        self.assertEqual(impact["added_active_scopes"], ["storage inventory"])
        self.assertEqual(impact["lost_active_scopes"], [{"scope": "inventory", "historical_claim_ids": ["claim-count-one"]}])
        scoped = handoff.inspect(self.path, patch_path.read_bytes(), prepared=prepared, scope="inventory")
        preview = scoped["inspection"]["reader_comparison"]
        self.assertEqual(scoped["inspection"]["request"], report["inspection"]["request"])
        self.assertNotEqual(scoped["inspection_sha256"], report["inspection_sha256"])
        self.assertEqual(preview["removed_claim_ids"], ["claim-count-one"])
        self.assertEqual(preview["after"]["status"], "no-matching-knowledge")
        receipt = handoff.apply(self.path, "scope-change", scoped, inspection_sha256=scoped["inspection_sha256"])
        self.assertEqual(inbox.explain(self.path, receipt["position"])["scope_impact"], impact)
        self.assertEqual(inbox.discover(self.path, "lanterns", scope="inventory")["hits"], [])
        record, = inbox.discover(self.path, scope_history="inventory")["records"]
        self.assertEqual(record["historical"]["id"], "claim-count-one")
        self.assertEqual(record["current_reference"]["scope"], "storage inventory")
        inbox.restore(self.path, "restore-original", base_position=2,
                      request={"baseRevision": 2, "targetPosition": 1, "reason": "Recover the original scope."})
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(inbox.main(["--db", str(self.path), "compare", "--query", "lanterns", "--scope", "inventory",
                                         "--from-position", "1", "--to-position", "2"]), 0)
        lost = json.loads(stdout.getvalue())
        self.assertEqual(lost["lost_hit_ids"], ["claim-count-one"])
        self.assertEqual(lost["gained_hit_ids"], [])
        self.assertEqual(lost["after"]["hits"], [])
        self.assertEqual(lost["historical_access"], [{"claim_id": "claim-count-one", "current_reference": {
            "id": record["current_reference"]["id"], "scope": "storage inventory"}}])
        self.assertEqual(lost["before"]["positions"], {"reconciliation": 1, "intake": None})
        self.assertIsNone(lost["after"]["pending"])
        regained = inbox.compare(self.path, "lanterns", from_position=2, to_position=3, scope="inventory")
        self.assertEqual(regained["gained_hit_ids"], ["claim-count-one"])
        self.assertEqual(regained["lost_hit_ids"], [])
        rolled_back = inbox.compare(self.path, "lanterns", from_position=2, to_position=3, scope="storage inventory")
        self.assertEqual(rolled_back["after"]["hits"], [])
        self.assertEqual(rolled_back["historical_access"], [
            {"claim_id": record["current_reference"]["id"], "current_reference": None}])
        with self.assertRaisesRegex(ValueError, "increasing reconciliation positions"):
            inbox.compare(self.path, "lanterns", from_position=2, to_position=1)
        self.assertEqual(self.path.read_bytes(), physical)

    def test_modified_inspection_and_intervening_commit_rejected(self):
        report = handoff.inspect(self.path, self.raw)
        altered = copy.deepcopy(report)
        altered["inspection"]["request"]["patch"]["rationale"] = "Changed."
        digest = report["inspection_sha256"]
        with self.assertRaisesRegex(ValueError, "exact inspection hash"):
            handoff.apply(self.path, "maintain-one", altered, inspection_sha256=digest)
        inbox.receive(self.path, "count-two", SOURCE)
        inbox.commit(self.path, "apply-two", **reconciliation("count-two", base_position=1, revision=1))
        before = inbox.snapshot(self.path)
        with self.assertRaisesRegex(ValueError, "stale reconciliation position"):
            handoff.apply(self.path, "maintain-one", report, inspection_sha256=digest)
        self.assertEqual(inbox.snapshot(self.path), before)

    def test_preparation_exposes_only_active_claims_and_cited_processed_sources(self):
        inbox.receive(self.path, "count-two", {**SOURCE, "text": "pending-canary"})
        physical = self.path.read_bytes()
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            prepared = handoff.prepare(self.path)
            self.assertEqual(prepared, handoff.prepare(self.path))
        self.assertEqual(prepared["planned_calls"], 0)
        messages = prepared["preparation"]["messages"]
        context = json.loads(messages[1]["content"])
        self.assertEqual(set(context["sources"]), {"count-one"})
        self.assertEqual(context["pending_count"], 1)
        self.assertEqual([claim["id"] for claim in context["current_claims"]], ["existing-1"])
        self.assertEqual(context["new_claim_slots"], ["new-1", "new-2", "new-3", "new-4"])
        self.assertNotIn("claim-count-one", json.dumps(messages))
        self.assertNotIn("pending-canary", json.dumps(prepared))
        self.assertEqual(self.path.read_bytes(), physical)
        report = handoff.inspect(self.path, self.local_raw, prepared=prepared)
        self.assertEqual(report["inspection"]["preparation_sha256"], prepared["preparation_sha256"])
        self.assertEqual(report["inspection"]["proposal"], self.local_patch)
        lowered = copy.deepcopy(self.patch)
        lowered["operations"][0]["assertion"]["id"] = "claim-slot-1"
        lowered["operations"][1]["replacement"] = "claim-slot-1"
        self.assertEqual(report["inspection"]["request"]["patch"], lowered)
        self.assertEqual(handoff.apply(self.path, "apply-prepared", report,
                                      inspection_sha256=report["inspection_sha256"])["position"], 2)
        state = inbox.snapshot(self.path)["state"]
        self.assertEqual(state["journal"][-1]["patch"], lowered)
        self.assertEqual(wb.resolve(state, "claim-count-one")["id"], "claim-slot-1")

    def test_preparation_rejects_context_changes_and_never_trims(self):
        prepared = handoff.prepare(self.path)
        altered = copy.deepcopy(prepared)
        altered["preparation"]["messages"][0]["content"] += " tampering"
        with self.assertRaisesRegex(ValueError, "preparation no longer matches"):
            handoff.inspect(self.path, self.raw, prepared=altered)
        with patch.object(handoff, "MAX_CONTEXT_BYTES", 1), self.assertRaisesRegex(ValueError, "no evidence was trimmed"):
            handoff.prepare(self.path)
        inbox.receive(self.path, "count-two", SOURCE)
        with self.assertRaisesRegex(ValueError, "preparation no longer matches"):
            handoff.inspect(self.path, self.raw, prepared=prepared)

    def test_prepared_response_cannot_cite_unshown_processed_evidence(self):
        inbox.receive(self.path, "count-two", SOURCE)
        disposition = {"mode": "dependent-no-op", "claims": ["claim-count-one"], "reason": "Same instruction.",
                       "basis": [{"source": "count-one", "quote": SOURCE["text"]}]}
        inbox.commit(self.path, "apply-two", base_position=1, batch=["count-two"],
                     patch={"baseRevision": 1, "operations": [], "rationale": "Duplicate wording.", "accounting": {"count-two": disposition}},
                     analysis=reconciliation()["analysis"], route={"action": "analyze"})
        prepared = handoff.prepare(self.path)
        self.assertEqual(prepared["preparation"]["shown_sources"], ["count-one"])
        candidate = copy.deepcopy(self.local_patch)
        candidate["operations"][0]["assertion"]["evidence"].append({"source": "count-two", "quote": SOURCE["text"]})
        with self.assertRaisesRegex(ValueError, "outside the prepared context"):
            handoff.inspect(self.path, json.dumps(candidate).encode(), prepared=prepared)

    def test_processed_reply_parent_is_context_only(self):
        reply = {**SOURCE, "text": "No.", "replyTo": "question"}
        inbox.receive(self.path, "reply", reply)
        request = reconciliation("reply", base_position=1, revision=1)
        claim, = request["analysis"]["assertions"]
        claim.update(text="A negative reply was recorded.", evidence=[{"source": "reply", "quote": "No."}])
        inbox.commit(self.path, "apply-reply", **request)

        def prepare():
            prepared = handoff.prepare(self.path)
            return prepared, json.loads(prepared["preparation"]["messages"][1]["content"])

        self.assertEqual(prepare()[1]["reply_context"], {"question": {"status": "missing"}})
        question = {**SOURCE, "text": "Count them a third time?"}
        inbox.receive(self.path, "question", question)
        pending = prepare()[1]
        self.assertEqual(pending["reply_context"], {"question": {"status": "pending"}})
        self.assertNotIn(question["text"], json.dumps(pending))
        disposition = {"mode": "dependent-no-op", "claims": ["claim-count-one"], "reason": "Context only.",
                       "basis": [{"source": "count-one", "quote": SOURCE["text"]}]}
        inbox.commit(self.path, "apply-question", base_position=2, batch=["question"],
                     patch={"baseRevision": 2, "operations": [], "rationale": "Record coverage without adding a claim.",
                            "accounting": {"question": disposition}},
                     analysis=reconciliation()["analysis"], route={"action": "analyze"})
        physical = self.path.read_bytes()
        prepared, context = prepare()
        self.assertEqual(context["reply_context"], {"question": {"status": "processed", "anchor": question["anchor"],
                                                                  "passages": [question["text"]]}})
        self.assertNotIn("question", context["sources"])
        candidate = copy.deepcopy(self.local_patch)
        candidate["baseRevision"] = context["current_revision"]
        candidate["operations"][0]["assertion"]["evidence"].append({"source": "question", "quote": question["text"]})
        with self.assertRaisesRegex(ValueError, "outside the prepared context"):
            handoff.inspect(self.path, json.dumps(candidate).encode(), prepared=prepared)
        self.assertEqual(self.path.read_bytes(), physical)

    def test_prepared_inspection_rejects_persistent_ids_and_unused_slots(self):
        prepared = handoff.prepare(self.path)
        before = inbox.snapshot(self.path)
        persistent = {key: value for key, value in self.patch.items() if key != "accounting"}
        with self.assertRaisesRegex(ValueError, "listed new slot"):
            handoff.inspect(self.path, json.dumps(persistent).encode(), prepared=prepared)
        candidate = copy.deepcopy(self.local_patch)
        candidate["operations"][1]["replacement"] = "new-2"
        with self.assertRaisesRegex(ValueError, "declared replacement reference"):
            handoff.inspect(self.path, json.dumps(candidate).encode(), prepared=prepared)
        self.assertEqual(inbox.snapshot(self.path), before)

    def test_overlap_nominates_distinct_meanings_without_a_merge_instruction(self):
        quote = "Venue is Oak hall. Date is Friday."
        claims = [{"id": "existing-1", "text": "Venue is Oak hall.", "scope": "venue",
                   "evidence": [{"source": "note", "quote": quote}]},
                  {"id": "existing-2", "text": "Date is Friday.", "scope": "date",
                   "evidence": [{"source": "note", "quote": quote}]}]
        before = copy.deepcopy(claims)
        self.assertEqual(handoff._evidence_overlap(claims), {"status": "complete", "matching_pairs": 1,
                         "pairs": [{"claims": ["existing-1", "existing-2"],
                                    "shared_source_count": 1, "shared_quote_count": 1}]})
        self.assertEqual(claims, before)
        claims[1]["evidence"][0]["source"] = "other"
        self.assertEqual(handoff._evidence_overlap(claims)["pairs"], [])
        instructions = handoff.prepare(self.path)["preparation"]["messages"][0]["content"]
        self.assertIn("do not prove equivalent claims or independent support", instructions)

    def test_overlap_bounds_only_limit_comparison_metadata(self):
        claims = [{"id": f"existing-{i}", "evidence": [{"source": "note", "quote": "Same quote."}]}
                  for i in range(1, 34)]
        limited = handoff._evidence_overlap(claims[:5])
        self.assertEqual(limited["status"], "truncated")
        self.assertEqual(limited["matching_pairs"], 10)
        self.assertEqual(len(limited["pairs"]), 8)
        self.assertEqual(handoff._evidence_overlap(claims), {"status": "skipped-claim-limit", "pairs": []})
        with patch.object(handoff, "MAX_OVERLAP_CLAIMS", 0):
            prepared = handoff.prepare(self.path)["preparation"]
        context = json.loads(prepared["messages"][1]["content"])
        self.assertEqual(context["evidence_overlap"]["status"], "skipped-claim-limit")
        self.assertEqual(len(context["current_claims"]), 1)
        self.assertEqual(set(context["sources"]), {"count-one"})

    def test_accounting_is_owned_by_the_workbench_only_for_prepared_proposals(self):
        prepared = handoff.prepare(self.path)
        before = inbox.snapshot(self.path)
        for accounting in ({}, {"count-one": {"mode": "represented"}}):
            candidate = {**self.local_patch, "accounting": accounting}
            with self.assertRaisesRegex(ValueError, "#MaintenanceProposal"):
                handoff.inspect(self.path, json.dumps(candidate).encode(), prepared=prepared)
        canonical = {key: value for key, value in self.patch.items() if key != "accounting"}
        with self.assertRaises((ValueError, KeyError)):
            handoff.inspect(self.path, json.dumps(canonical).encode())
        self.assertEqual(inbox.snapshot(self.path), before)

    def test_duplicate_preview_preserves_near_matches_and_survives_recovery(self):
        original = inbox.snapshot(self.path)["state"]["claims"]["claim-count-one"]
        independent = {**original, "id": "independent-copy", "evidence": [{"source": "count-two", "quote": SOURCE["text"]}]}
        copies = [{**original, "id": "same-a"}, {**original, "id": "same-b"}]
        near = [{**original, "id": "other-scope", "scope": "loading inventory"},
                {**original, "id": "other-stance", "attribution": "inferred"},
                {**original, "id": "other-quote", "evidence": [{"source": "count-one", "quote": "lanterns twice"}]},
                {**original, "id": "other-wording", "text": "Count the lanterns once."}, independent]
        inbox.receive(self.path, "count-two", SOURCE)
        request = reconciliation("count-two", base_position=1, revision=1)
        request["analysis"]["assertions"] = copies + near
        request["patch"]["operations"] = [{"op": "add", "assertion": claim} for claim in copies + near]
        request["patch"]["accounting"]["count-two"]["claims"] = [independent["id"]]
        inbox.commit(self.path, "add-fixture", **request)
        before = inbox.snapshot(self.path)["state"]
        physical = self.path.read_bytes()
        artifact = self.path.with_suffix(".inspection.json")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(handoff.main(["--db", str(self.path), "duplicates", "--output", str(artifact)]), 0)
        report = json.loads(artifact.read_text())
        self.assertEqual(output.getvalue().strip(), report["inspection_sha256"])
        self.assertEqual(report, handoff.preview_duplicates(self.path))
        inspected = report["inspection"]
        self.assertEqual([(op["id"], op["replacement"]) for op in inspected["request"]["patch"]["operations"]],
                         [(copy["id"], original["id"]) for copy in copies])
        groups = inbox.discover(self.path, "lanterns", group_exact=True)["hits"]
        self.assertEqual({row["claim"]["id"] for row in groups}, {claim["id"] for claim in [original, *near]})
        matched, = (row["also_matched"] for row in groups if row["also_matched"])
        self.assertEqual([row["claim_id"] for row in matched], [claim["id"] for claim in copies])
        self.assertEqual(inspected["scope_impact"]["lost_active_scopes"], [])
        self.assertEqual(self.path.read_bytes(), physical)
        with self.assertRaisesRegex(ValueError, "exceed the supplied limit"):
            handoff.compact_duplicates(self.path, max_retirements=1)
        self.assertEqual(self.path.read_bytes(), physical)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(handoff.main(["--db", str(self.path), "compact-duplicates", "--max-retirements", "2"]), 0)
        receipt = json.loads(output.getvalue())
        self.assertEqual(receipt["status"], "committed-locally")
        self.assertEqual(receipt["retirements"], 2)
        self.assertEqual(receipt["inspection_sha256"], report["inspection_sha256"])
        after = inbox.snapshot(self.path)["state"]
        self.assertEqual(after["claims"], {claim["id"]: claim for claim in [original, *near]})
        for field in ("received", "processed", "history"):
            self.assertEqual(after[field], before[field])
        for duplicate in copies:
            self.assertEqual(wb.resolve(after, duplicate["id"]), original)
            self.assertEqual(inbox.evidence(self.path, duplicate["id"])["status"], "historical-claim")
        self.assertIsNone(handoff.preview_duplicates(self.path))
        physical = self.path.read_bytes()
        self.assertEqual(handoff.compact_duplicates(self.path, max_retirements=2), {"status": "no-change", "retirements": 0})
        self.assertEqual(self.path.read_bytes(), physical)
        restored = inbox.restore(self.path, "undo-duplicates", base_position=receipt["position"],
                                 request={"baseRevision": receipt["revision"], "targetPosition": 2, "reason": "Exercise recovery."})
        self.assertEqual(wb.material(inbox.snapshot(self.path)["state"]), wb.material(before))
        inbox.replay(self.path, "redo-duplicates", base_position=restored["position"], journal_position=2,
                     base_revision=restored["revision"])
        self.assertEqual(wb.material(inbox.snapshot(self.path)["state"]), wb.material(after))

    def test_duplicate_reader_choices_hold_on_pending_intake_and_require_bounded_queries(self):
        inbox.receive(self.path, "pending-note", {**SOURCE, "anchor": "fixture://lantern/pending"})
        physical = self.path.read_bytes()
        report = handoff.duplicate_reader_choices(self.path, [("lanterns", 2)])
        self.assertEqual((report["status"], report["pending_count"], report["choices"]), ("pending-intake", 1, []))
        self.assertEqual(self.path.read_bytes(), physical)
        for probes in ([], [("lanterns", 1)] * 17, [("", 1)], [("lanterns", 0)], [("lanterns", None)]):
            with self.subTest(probes=probes), self.assertRaises(ValueError):
                handoff.duplicate_reader_choices(self.path, probes)

    def test_duplicate_chooser_exposes_distinct_guidance_at_same_result_budget(self):
        query, scope, budget = "lanterns", "inventory", 2
        original = inbox.snapshot(self.path)["state"]["claims"]["claim-count-one"]
        duplicate = {**original, "id": "duplicate-count"}
        note = {**SOURCE, "anchor": "fixture://lantern/thread/2", "text": "Count cracked lanterns separately."}
        distinct = {**original, "id": "separate-cracks", "text": note["text"],
                    "evidence": [{"source": "cracked-note", "quote": note["text"]}]}
        inbox.receive(self.path, "cracked-note", note)
        request = reconciliation("cracked-note", base_position=1, revision=1)
        request["analysis"]["assertions"] = [duplicate, distinct]
        request["patch"]["operations"] = [{"op": "add", "assertion": claim} for claim in (duplicate, distinct)]
        request["patch"]["accounting"]["cracked-note"]["claims"] = [distinct["id"]]
        inbox.commit(self.path, "record-copies-and-exception", **request)

        physical = self.path.read_bytes()
        artifact = self.path.with_suffix(".inspection.json")
        args = ["--db", str(self.path), "duplicates", "--query", query, "--scope", scope,
                "--result-budget", str(budget), "--output", str(artifact)]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(handoff.main(args), 0)
        self.assertEqual(self.path.read_bytes(), physical)
        report = json.loads(artifact.read_bytes())
        inspection = report["inspection"]
        self.assertEqual(report["semantic_judgment"], "not-evaluated")
        self.assertEqual(inspection["request"], handoff.preview_duplicates(self.path)["inspection"]["request"])

        def prefix(view):
            return [row["claim"] for row in view["hits"][:budget]]

        comparison = inspection["reader_comparison"]
        self.assertEqual(prefix(comparison["before"]), [original, duplicate])
        self.assertEqual(comparison["before"]["hits"][2]["claim"], distinct)
        self.assertEqual(prefix(comparison["after"]), [original, distinct])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "discover", "--query", query, "--scope", scope,
                                         "--group-exact", "--match-details", "--at-position", "2", "--limit", "2"]), 0)
        grouped = json.loads(output.getvalue())
        self.assertEqual([row["claim"] for row in grouped["hits"]], prefix(comparison["after"]))
        self.assertEqual(comparison["result_budget"]["grouped_before"], {
            "hit_ids": [row["claim"]["id"] for row in grouped["hits"]], "same_ordered_records_as_after": True})
        self.assertEqual((grouped["hit_limit"], grouped["matching_hits"], grouped["truncated"],
                          grouped["ungrouped_hit_count"]), (2, 2, False, 3))
        plain = inbox.discover(self.path, query, scope=scope, limit=budget, at_position=2)
        self.assertEqual([row["claim"] for row in plain["hits"]], [original, duplicate])
        self.assertEqual((plain["matching_hits"], plain["truncated"]), (3, True))
        tight = inbox.discover(self.path, query, scope=scope, group_exact=True, limit=1, at_position=2)
        self.assertEqual(tight["hits"], inbox.discover(self.path, query, scope=scope, group_exact=True, at_position=2)["hits"][:1])
        self.assertEqual((tight["matching_hits"], tight["truncated"]), (2, True))
        matched, = grouped["hits"][0]["also_matched"]
        self.assertEqual((matched["claim_id"], matched["score"], matched["historical_matches"]), (duplicate["id"], 1, []))
        self.assertEqual(matched["match_details"]["current"]["text"], ["lanterns"])
        only_id, = inbox.discover(self.path, "duplicate", group_exact=True)["hits"]
        self.assertEqual((only_id["claim"], only_id["also_matched"]), (duplicate, []))
        self.assertEqual(inbox.evidence(self.path, duplicate["id"])["status"], "active-claim")
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(comparison["lost_hit_ids"], [duplicate["id"]])
        self.assertEqual(comparison["historical_access"], [
            {"claim_id": duplicate["id"], "current_reference": {"id": original["id"], "scope": scope}}])
        applied = handoff.apply(self.path, "apply-reader-control", report, inspection_sha256=report["inspection_sha256"])

        def check_after():
            self.assertEqual(prefix(inbox.discover(self.path, query, scope=scope)), [original, distinct])
            historical = inbox.evidence(self.path, duplicate["id"], follow_reference=True)
            self.assertEqual((historical["status"], historical["claim"], historical["reference_path"]),
                             ("historical-claim", duplicate, [duplicate["id"], original["id"]]))
            cite, = inbox.evidence(self.path, distinct["id"], locate_quotes=True)["citations"]
            self.assertEqual((cite["source"], cite["anchor"], cite["quote"]), ("cracked-note", note["anchor"], note["text"]))
            self.assertEqual(cite["quote_locations"]["matches"], [{"startByte": 0, "endByte": len(note["text"].encode())}])
            self.assertIsNone(handoff.preview_duplicates(self.path, query=query, scope=scope))

        check_after()
        restored = inbox.restore(self.path, "undo-reader-control", base_position=applied["position"], request={
            "baseRevision": applied["revision"], "targetPosition": 2, "reason": "Restore the original result list."})
        self.assertEqual(prefix(inbox.discover(self.path, query, scope=scope)), [original, duplicate])
        inbox.replay(self.path, "redo-reader-control", base_position=restored["position"], journal_position=2,
                     base_revision=restored["revision"])
        check_after()

    def test_duplicate_retirement_can_displace_a_distinct_hit_by_pooling_id_words(self):
        query, scope, budget = "lanterns one silver bronze", "inventory", 1
        original = inbox.snapshot(self.path)["state"]["claims"]["claim-count-one"]
        duplicate = {**original, "id": "silver-copy"}
        note = {**SOURCE, "anchor": "fixture://lantern/thread/bronze", "text": "Set bronze lanterns aside for inspection."}
        distinct = {**original, "id": "a-exception", "text": note["text"],
                    "evidence": [{"source": "bronze-note", "quote": note["text"]}]}
        inbox.receive(self.path, "bronze-note", note)
        request = reconciliation("bronze-note", base_position=1, revision=1)
        request["analysis"]["assertions"] = [duplicate, distinct]
        request["patch"]["operations"] = [{"op": "add", "assertion": claim} for claim in (duplicate, distinct)]
        request["patch"]["accounting"]["bronze-note"]["claims"] = [distinct["id"]]
        inbox.commit(self.path, "record-bronze-fixture", **request)

        physical = self.path.read_bytes()
        with patch.object(inbox, "snapshot", wraps=inbox.snapshot) as snapshot:
            panel = handoff.duplicate_reader_choices(self.path, [("lanterns count", 2), (query, budget), ("urns", 1)],
                                                     scope=scope)
            snapshot.assert_called_once_with(self.path)
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual((panel["status"], panel["simulated_retirements"]), ("compared", 1))
        self.assertNotIn("inspection", panel)
        gain, harm, no_match = panel["choices"]
        self.assertEqual(gain["action"], "group-exact")
        self.assertEqual(gain["ungrouped_ids"], [original["id"], duplicate["id"]])
        self.assertEqual(gain["grouped_ids"], [original["id"], distinct["id"]])
        self.assertEqual(gain["grouped_ids"], gain["retirement_ids"])
        self.assertEqual(gain["newly_visible_ids"], [distinct["id"]])
        self.assertEqual(harm["action"], "leave-unchanged")
        self.assertEqual(harm["grouped_ids"], [distinct["id"]])
        self.assertEqual(harm["retirement_ids"], [original["id"]])
        self.assertEqual(harm["grouped_records_missing_from_retired_prefix"], [distinct["id"]])
        self.assertEqual((no_match["action"], no_match["grouped_ids"], no_match["retirement_ids"]),
                         ("leave-unchanged", [], []))
        self.assertTrue(all(row["grouping_preserves_visible_records"] for row in panel["choices"]))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(handoff.main(["--db", str(self.path), "duplicate-reader-choices", "--scope", scope,
                                           "--probe", "lanterns count", "2", "--probe", query, "1",
                                           "--probe", "urns", "1"]), 0)
        self.assertEqual(json.loads(output.getvalue()), panel)
        self.assertEqual(self.path.read_bytes(), physical)

        grouped = inbox.discover(self.path, query, scope=scope, group_exact=True, limit=budget)
        hit, = grouped["hits"]
        self.assertEqual((hit["claim"], hit["score"], grouped["matching_hits"], grouped["truncated"]),
                         (distinct, 2, 2, True))
        plain = handoff.preview_duplicates(self.path, query=query, scope=scope)
        with self.assertRaisesRegex(ValueError, "requires a nonempty lexical query"):
            handoff.preview_duplicates(self.path, scope=scope, result_budget=budget)
        with self.assertRaisesRegex(ValueError, "result budget must be between 1 and 64"):
            handoff.preview_duplicates(self.path, query=query, result_budget=0)
        artifact = self.path.with_suffix(".inspection.json")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(handoff.main(["--db", str(self.path), "duplicates", "--query", query, "--scope", scope,
                                           "--result-budget", str(budget), "--output", str(artifact)]), 0)
        preview = json.loads(artifact.read_bytes())
        self.assertEqual(output.getvalue().strip(), preview["inspection_sha256"])
        self.assertEqual(preview["inspection"]["request"], plain["inspection"]["request"])
        self.assertNotEqual(preview["inspection_sha256"], plain["inspection_sha256"])
        self.assertEqual(self.path.read_bytes(), physical)
        comparison = preview["inspection"]["reader_comparison"]
        window = comparison["result_budget"]
        self.assertEqual((window["limit"], window["before_hit_ids"], window["after_hit_ids"], window["displaced_hit_ids"]),
                         (budget, [distinct["id"]], [original["id"]], [distinct["id"]]))
        self.assertEqual(window["grouped_before"], {"hit_ids": [distinct["id"]], "same_ordered_records_as_after": False})
        self.assertEqual({k: v for k, v in comparison.items() if k != "result_budget"}, plain["inspection"]["reader_comparison"])
        self.assertEqual([(row["claim"]["id"], row["score"]) for row in comparison["before"]["hits"]],
                         [(distinct["id"], 2), (original["id"], 2), (duplicate["id"], 2)])
        self.assertNotIn(distinct["id"], comparison["lost_hit_ids"])
        handoff.apply(self.path, "retire-silver-copy", preview, inspection_sha256=preview["inspection_sha256"])

        after = inbox.discover(self.path, query, scope=scope, group_exact=True, limit=budget, match_details=True)
        hit, = after["hits"]
        self.assertEqual((hit["claim"], hit["score"], after["matching_hits"], after["truncated"]),
                         (original, 3, 2, True))
        self.assertEqual(hit["match_details"]["historical"], [
            {"claim_id": duplicate["id"], "id": ["silver"], "text": ["lanterns"], "scope": []}])
        self.assertEqual(inbox.evidence(self.path, duplicate["id"], follow_reference=True)["reference_path"],
                         [duplicate["id"], original["id"]])
        trail = inbox.evidence(self.path, distinct["id"], locate_quotes=True)
        self.assertEqual((trail["status"], trail["claim"]), ("active-claim", distinct))
        self.assertEqual(trail["citations"][0]["quote"], note["text"])

    def test_citation_superset_preview_keeps_order_scope_wording_and_history(self):
        original = inbox.snapshot(self.path)["state"]["claims"]["claim-count-one"]
        extra = {"source": "count-two", "quote": SOURCE["text"]}
        combined = {**original, "id": "combined", "evidence": [*original["evidence"], extra]}
        peers = [combined, {**combined, "id": "reversed", "evidence": combined["evidence"][::-1]},
                 {**original, "id": "other-scope", "scope": "loading inventory"},
                 {**original, "id": "other-wording", "text": "Count every lantern twice."},
                 {**original, "id": "other-stance", "attribution": "inferred"}]
        inbox.receive(self.path, "count-two", SOURCE)
        request = reconciliation("count-two", base_position=1, revision=1)
        request["analysis"]["assertions"] = peers
        request["patch"]["operations"] = [{"op": "add", "assertion": claim} for claim in peers]
        request["patch"]["accounting"]["count-two"]["claims"] = ["combined", "reversed"]
        inbox.commit(self.path, "add-fixture", **request)
        before = inbox.snapshot(self.path)["state"]
        physical = self.path.read_bytes()
        self.assertIsNone(handoff.preview_duplicates(self.path))
        artifact = self.path.with_suffix(".inspection.json")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(handoff.main(["--db", str(self.path), "duplicates", "--citation-supersets",
                                           "--output", str(artifact)]), 0)
        report = json.loads(artifact.read_text())
        self.assertEqual(self.path.read_bytes(), physical)
        inspection = report["inspection"]
        self.assertEqual([(op["id"], op["replacement"]) for op in inspection["request"]["patch"]["operations"]],
                         [(original["id"], "combined")])
        self.assertEqual(inspection["citation_impact"]["changes"], [])
        receipt = handoff.apply(self.path, "apply-superset", report, inspection_sha256=report["inspection_sha256"])
        after = inbox.snapshot(self.path)["state"]
        self.assertEqual(after["claims"], {claim["id"]: claim for claim in peers})
        self.assertEqual(wb.resolve(after, original["id"]), combined)
        self.assertEqual(inbox.evidence(self.path, original["id"])["claim"], original)
        self.assertIsNone(handoff.preview_duplicates(self.path, citation_supersets=True))
        restored = inbox.restore(self.path, "undo-superset", base_position=receipt["position"],
                                 request={"baseRevision": receipt["revision"], "targetPosition": 2, "reason": "Rehearse undo."})
        self.assertEqual(wb.material(inbox.snapshot(self.path)["state"]), wb.material(before))
        inbox.replay(self.path, "redo-superset", base_position=restored["position"], journal_position=2,
                     base_revision=restored["revision"])
        self.assertEqual(wb.material(inbox.snapshot(self.path)["state"]), wb.material(after))
        self.assertEqual(inbox.activity(self.path)["positions"], (5, 2))

    def test_duplicate_preview_for_unique_claim_writes_nothing(self):
        artifact = self.path.with_suffix(".inspection.json")
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(handoff.main(["--db", str(self.path), "duplicates", "--output", str(artifact)]), 0)
        self.assertIn("no inspection file written", output.getvalue())
        self.assertFalse(artifact.exists())
        self.assertEqual(self.path.read_bytes(), physical)

    def test_new_receipt_without_revision_change_also_invalidates_inspection(self):
        report = handoff.inspect(self.path, self.raw)
        inbox.receive(self.path, "count-two", SOURCE)
        before = inbox.snapshot(self.path)
        with self.assertRaisesRegex(ValueError, "state changed since inspection"):
            handoff.apply(self.path, "maintain-one", report, inspection_sha256=report["inspection_sha256"])
        self.assertEqual(inbox.snapshot(self.path), before)
        self.assertEqual(inbox.activity(self.path)["rejections"], [])
