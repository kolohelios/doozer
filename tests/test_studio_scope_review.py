import copy
import json
import unittest

from scripts import studio_scope_review as review


class StudioScopeReviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture = review.FIXTURE.read_bytes()
        data = json.loads(self.fixture)
        self.note = data["incoming"]
        self.key = data["prior"][1]
        self.proposal = {
            "action": "exception",
            "scope": {"session": "weekend-lab", "phase": "after-bell", "tab": "yellow", "stamp": "not-stamped"},
            "destination": "drying cabinet",
            "reason": "Apply the notice within the class defined by the key.",
            "citations": [{"source": row["id"], "quote": row["text"]} for row in (self.note, self.key)],
        }

    def run_review(self, proposal):
        return review.review(self.fixture, json.dumps(proposal).encode())

    def test_exact_narrow_exception_matches_review(self):
        result = self.run_review(self.proposal)
        self.assertEqual(result["status"], "matches-reviewed-fixture")
        self.assertFalse(result["canonical_acceptance"])
        self.assertEqual(result["outside_reviewed_scope"], [])
        self.assertEqual(result["missing_support"], [])
        text = {row["id"]: row["text"].encode() for row in (self.note, self.key)}
        for ref in result["reviewed_witnesses"]:
            body = text[ref["source"]]
            self.assertEqual(body[ref["start_byte"]:ref["end_byte"]], ref["quote"].encode())
            self.assertEqual(review.digest(body), ref["source_sha256"])

    def test_extra_citation_does_not_make_widening_supported(self):
        broad = copy.deepcopy(self.proposal)
        broad["scope"]["stamp"] = "any"
        missing = self.run_review({**broad, "citations": broad["citations"][:1]})
        cited = self.run_review(broad)
        for result in (missing, cited):
            self.assertEqual(result["status"], "exception-rejected")
            self.assertEqual(result["outside_reviewed_scope"], [{**self.proposal["scope"], "stamp": "released"}])
        self.assertEqual({r["source"] for r in missing["missing_support"]}, {"lab-key"})
        self.assertEqual(cited["missing_support"], [])

    def test_exact_but_unrelated_key_quote_does_not_cover_restriction(self):
        clipped = copy.deepcopy(self.proposal)
        clipped["citations"][1]["quote"] = "The weekend print lab is a print-studio session."
        result = self.run_review(clipped)
        self.assertEqual(result["status"], "exception-rejected")
        self.assertEqual(len(result["missing_support"]), 2)

    def test_wrong_destination_and_changed_fixture_do_not_pass(self):
        self.assertTrue(self.run_review({**self.proposal, "destination": "workbench"})["wrong_destination"])
        with self.assertRaisesRegex(ValueError, "fixture changed"):
            review.review(self.fixture + b"\n", json.dumps(self.proposal).encode())

    def test_no_op_or_hold_not_certified(self):
        for action in ("hold", "evidence-only"):
            result = self.run_review({**self.proposal, "action": action, "destination": None})
            self.assertEqual(result["status"], "action-not-reviewed")
            self.assertFalse(result["canonical_acceptance"])
