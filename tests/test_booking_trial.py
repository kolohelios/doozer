import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import inbox_trial, maintenance_call as call, maintenance_handoff as handoff, source_inbox as inbox, workbench as wb


SCOPE = "unpaid room booking changes"
CONSOLIDATED = "Use the booking portal to change an unpaid room booking when more than 30 minutes remain before the session starts."


def contexts(frozen):
    return json.loads(frozen["operation"]["payload"]["messages"][1]["content"])


def retire(refs, claim, replacement):
    return {"op": "retire", "id": refs[claim], "replacement": replacement, "reason": "Test the active citation paths."}


class BookingTrialTests(unittest.TestCase):
    def test_frozen_views_use_same_documents_and_proposer_without_reader_answers(self):
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            a, b = (call.check(call.prepare_inbox(Path(directory) / f"{case}.sqlite", case))
                    for case in ("booking-a", "booking-b"))
        self.assertEqual(a["limits"], {"budget_usd": 0.10, "max_calls": 1, "retries": 0})
        self.assertEqual(a["limits"], b["limits"])
        payloads = [view["operation"]["payload"] for view in (a, b)]
        self.assertEqual(payloads[0]["messages"][0], payloads[1]["messages"][0])
        self.assertEqual({k: v for k, v in payloads[0].items() if k != "messages"},
                         {k: v for k, v in payloads[1].items() if k != "messages"})
        ctx_a, ctx_b = contexts(a), contexts(b)
        varied = {"current_claims", "evidence_overlap", "replacement_source_coverage"}
        self.assertEqual({k: v for k, v in ctx_a.items() if k not in varied},
                         {k: v for k, v in ctx_b.items() if k not in varied})
        self.assertEqual(set(ctx_a["sources"]), {"guide", "notice"})
        self.assertTrue(all(source["anchor"].startswith("fixture://") for source in ctx_a["sources"].values()))
        self.assertEqual(ctx_a["current_claims"][:-1], ctx_b["current_claims"])
        self.assertEqual(ctx_a["evidence_overlap"]["pairs"], [
            {"claims": ["existing-1", "existing-3"], "shared_quote_count": 0, "shared_source_count": 1}])
        self.assertFalse(ctx_b["evidence_overlap"]["pairs"])
        self.assertIn({"claims": ["existing-2", "existing-3"], "sources_only_in_first": ["guide"], "sources_only_in_second": ["notice"]},
                      ctx_a["replacement_source_coverage"]["pairs"])
        for payload in payloads:
            prompt = json.dumps(payload)
            for private in (CONSOLIDATED, "31 minutes", "reader_tasks", "Capture the booking change instructions."):
                self.assertNotIn(private, prompt)

    def test_controls_distinguish_source_ids_from_exact_relevant_quotes(self):
        with TemporaryDirectory() as directory:
            seed = Path(directory) / "seed.sqlite"
            review = Path(directory) / "review.sqlite"
            checkpoint = inbox_trial.seed(seed, "booking-a")
            original_bytes = seed.read_bytes()
            state = checkpoint["snapshot"]["state"]
            claims = state["claims"]
            refs = {key: ref for ref, key in checkpoint["prepared"]["preparation"]["claim_refs"]["existing"].items()}

            def inspect(operations):
                proposal = {"baseRevision": state["revision"], "rationale": "Authored control, not a model result.",
                            "operations": operations}
                return inbox_trial.inspect(checkpoint, json.dumps(proposal).encode())

            for loser, survivor, source in (("portal-notice", "portal-guide", "notice"), ("portal-guide", "portal-notice", "guide")):
                failed = inspect([retire(refs, loser, refs[survivor])])
                self.assertEqual(failed["status"], "rejected-not-applied")
                self.assertEqual(failed["missing_replacement_sources"]["missing_source_ids"], [source])
            merged = {**claims["portal-guide"], "id": "new-1", "text": CONSOLIDATED,
                      "evidence": [*claims["portal-guide"]["evidence"], *claims["portal-notice"]["evidence"]]}
            retirements = [retire(refs, key, "new-1") for key in ("portal-guide", "portal-notice")]
            wrong = copy.deepcopy(merged)
            wrong["evidence"][1] = claims["desk-cutoff"]["evidence"][0]
            flagged = inspect([{"op": "add", "assertion": wrong}, *retirements])
            self.assertEqual(flagged["status"], "applicable-in-isolated-copy")
            self.assertEqual(flagged["semantic_judgment"], "not-evaluated")
            loss, = flagged["inspection"]["citation_impact"]["changes"]
            self.assertEqual(loss["retired_claim_id"], "portal-notice")
            self.assertEqual(loss["missing_exact_citations"], claims["portal-notice"]["evidence"])

            good = inspect([{"op": "add", "assertion": merged}, *retirements])
            self.assertEqual(good["status"], "applicable-in-isolated-copy")
            self.assertEqual(good["inspection"]["citation_impact"]["changes"], [])
            inbox.backup(seed, review, audit_journal=True)
            applied = handoff.apply(review, "authored-booking-control", good, inspection_sha256=good["inspection_sha256"])
            self.assertEqual(inbox.verify_inspection(review, 2, good)["inspection_sha256"], good["inspection_sha256"])
            after = inbox.snapshot(review)["state"]
            self.assertEqual(after["claims"]["desk-cutoff"], claims["desk-cutoff"])
            self.assertEqual({claim["text"] for claim in inbox.browse(review, SCOPE)["claims"]},
                             {CONSOLIDATED, claims["desk-cutoff"]["text"]})
            self.assertEqual(inbox.discover(review, "front desk", scope=SCOPE)["hits"][0]["claim"], claims["desk-cutoff"])
            portal_hits = inbox.discover(review, "booking portal", scope=SCOPE)["hits"]
            self.assertEqual([hit["claim"]["text"] for hit in portal_hits].count(CONSOLIDATED), 1)
            for key in ("portal-guide", "portal-notice"):
                trail = inbox.evidence(review, key, locate_quotes=True, follow_reference=True)
                self.assertEqual(trail["claim"], claims[key])
                self.assertEqual(trail["missing_exact_citations"], [])
                for citation in trail["resolved_reference"]["citations"]:
                    span, = citation["quote_locations"]["matches"]
                    original = state["received"][citation["source"]]["text"].encode()
                    self.assertEqual(original[span["startByte"]:span["endByte"]], citation["quote"].encode())
            restored = inbox.restore(review, "undo-booking-control", base_position=2, request={
                "baseRevision": applied["revision"], "targetPosition": 1, "reason": "Verify recovery."})
            self.assertEqual(wb.material(inbox.snapshot(review)["state"]), wb.material(state))
            inbox.replay(review, "redo-booking-control", base_position=3, journal_position=1, base_revision=restored["revision"])
            self.assertEqual(wb.material(inbox.snapshot(review)["state"]), wb.material(after))
            self.assertEqual(inbox.activity(review)["positions"], (4, 2))
            self.assertEqual(seed.read_bytes(), original_bytes)
