import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import inbox_trial, maintenance_call as call, maintenance_handoff as handoff, source_inbox as inbox, workbench as wb


SCOPE = "parcel desk staffed intake"


def retire(checkpoint, source, target):
    refs = {key: ref for ref, key in checkpoint["prepared"]["preparation"]["claim_refs"]["existing"].items()}
    proposal = {"baseRevision": checkpoint["snapshot"]["state"]["revision"], "rationale": "Authored control only.",
                "operations": [{"op": "retire", "id": refs[source], "replacement": refs[target], "reason": "Test reader access."}]}
    return inbox_trial.inspect(checkpoint, json.dumps(proposal).encode())


class ParcelTrialTests(unittest.TestCase):
    def test_prepared_pair_changes_only_active_representation_and_its_hints(self):
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            a, b = (call.check(call.prepare_inbox(Path(directory) / f"{case}.sqlite", case))
                    for case in ("parcel-a", "parcel-b"))
        expected_limits = {"budget_usd": 0.10, "max_calls": 1, "retries": 0}
        self.assertEqual(a["limits"], b["limits"])
        self.assertEqual(a["limits"], expected_limits)
        states = [row["checkpoint"]["snapshot"]["state"] for row in (a, b)]
        for key in ("received", "processed", "revision", "redirects"):
            self.assertEqual(states[0][key], states[1][key])
        payloads = [row["operation"]["payload"] for row in (a, b)]
        self.assertEqual({k: v for k, v in payloads[0].items() if k != "messages"},
                         {k: v for k, v in payloads[1].items() if k != "messages"})
        self.assertEqual(payloads[0]["messages"][0], payloads[1]["messages"][0])
        contexts = [json.loads(row["messages"][1]["content"]) for row in payloads]
        excluded = {"current_claims", "evidence_overlap", "replacement_source_coverage"}
        self.assertEqual(set(contexts[0]), excluded | {"current_revision", "sources", "reply_context", "new_claim_slots", "pending_count"})
        self.assertEqual({k: v for k, v in contexts[0].items() if k not in excluded},
                         {k: v for k, v in contexts[1].items() if k not in excluded})
        self.assertEqual(contexts[0]["current_claims"][:-1], contexts[1]["current_claims"])
        self.assertEqual(contexts[0]["current_claims"][-1]["text"], states[0]["claims"]["sealed-parcels"]["text"])
        for ctx, count in zip(contexts, (3, 1), strict=True):
            self.assertEqual(ctx["evidence_overlap"]["matching_pairs"], count)
            self.assertTrue(all(pair["shared_quote_count"] == 1 for pair in ctx["evidence_overlap"]["pairs"]))
            self.assertEqual(ctx["pending_count"], 0)

    def test_authored_retirement_improves_access_and_recovers_without_mutating_seed(self):
        with TemporaryDirectory() as directory:
            seed = Path(directory) / "a.sqlite"
            checkpoint = inbox_trial.seed(seed, "parcel-a")
            review = Path(directory) / "review.sqlite"
            inbox.backup(seed, review, audit_journal=True)
            self.assertIsNone(handoff.preview_duplicates(review))
            before = inbox.snapshot(seed)
            old_id = "sealed-parcels"
            inspected = retire(checkpoint, old_id, "green-rack")
            self.assertEqual(inspected["status"], "applicable-in-isolated-copy")
            digest = inspected["inspection_sha256"]
            applied = handoff.apply(review, "authored-control", inspected, inspection_sha256=digest)
            after = inbox.snapshot(review)
            self.assertEqual(inbox.verify_inspection(review, 2, inspected)["inspection_sha256"], digest)
            self.assertEqual(inbox.browse(review, SCOPE)["claims"],
                             inbox.browse(seed, SCOPE)["claims"][:2])

            def hits(db, query):
                return [row["claim"]["id"] for row in inbox.discover(db, query, scope=SCOPE)["hits"]]

            for query in ("green rack", "desk attendant"):
                self.assertEqual(hits(review, query), [hit for hit in hits(seed, query) if hit != old_id])
            self.assertEqual(hits(review, "desk attendant")[0], "priority-handoff")
            card = before["state"]["received"]["card"]
            for claim_id in ("green-rack", "priority-handoff", old_id):
                trail = inbox.evidence(review, claim_id, locate_quotes=True, follow_reference=True)
                citation, = trail["citations"]
                match, = citation["quote_locations"]["matches"]
                self.assertEqual(citation["anchor"], card["anchor"])
                self.assertEqual(card["text"].encode()[match["startByte"]:match["endByte"]], citation["quote"].encode())
                self.assertEqual(trail["claim"], before["state"]["claims"][claim_id])
                if claim_id == old_id:
                    self.assertEqual(trail["status"], "historical-claim")
                    self.assertEqual(trail["reference_path"], [old_id, "green-rack"])
                    self.assertEqual(trail["missing_exact_citations"], [])
                else:
                    self.assertEqual(trail["status"], "active-claim")
            restored = inbox.restore(review, "restore-control", base_position=applied["position"], request={
                "baseRevision": applied["revision"], "targetPosition": 1, "reason": "Rehearse trial recovery."})
            self.assertEqual(wb.material(inbox.snapshot(review)["state"]), wb.material(before["state"]))
            replayed = inbox.replay(review, "replay-control", base_position=restored["position"], journal_position=1,
                                    base_revision=restored["revision"])
            self.assertEqual(wb.material(inbox.snapshot(review)["state"]), wb.material(after["state"]))
            self.assertEqual((applied["position"], restored["position"], replayed["position"]), (2, 3, 4))
            self.assertEqual(inbox.activity(review)["positions"], (4, 1))
            self.assertEqual(inbox.snapshot(seed), before)

    def test_same_quote_wrong_retirement_passes_inspection_but_hides_priority_guidance(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "contrast.sqlite"
            checkpoint = inbox_trial.seed(db, "parcel-b")
            hit = inbox.discover(db, "desk attendant", scope=SCOPE)["hits"][0]
            self.assertEqual(hit["claim"]["id"], "priority-handoff")
            self.assertIsNone(handoff.preview_duplicates(db))
            inspected = retire(checkpoint, "priority-handoff", "green-rack")
            self.assertEqual(inspected["status"], "applicable-in-isolated-copy")
            self.assertEqual(inspected["semantic_judgment"], "not-evaluated")
            detail = inspected["inspection"]
            self.assertEqual(detail["citation_impact"]["changes"], [])
            request = detail["request"]
            after = wb.maintain(checkpoint["snapshot"]["state"], request["patch"], request["analysis"], request["route"])
            hit, = wb.discover(after, "desk attendant", scope=SCOPE)["hits"]
            self.assertEqual(hit["historical_matches"], ["priority-handoff"])
            self.assertEqual(hit["claim"]["id"], "green-rack")
            self.assertNotIn("desk attendant", hit["claim"]["text"])
