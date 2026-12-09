from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import booking_reader as reader, inbox_trial, source_inbox as inbox


class BookingReaderTests(unittest.TestCase):
    def test_card_groups_active_guidance_with_literal_source_ranges(self):
        state = reader.read_seed()
        before = copy.deepcopy(state)
        result = reader.card(state)
        self.assertEqual(result["scope"], "unpaid room booking changes")
        self.assertEqual(result["reconciliation_position"], 1)
        portal, desk = result["rows"]
        self.assertEqual(portal["guidance"], state["claims"]["portal-notice"]["text"])
        self.assertEqual(desk["guidance"], state["claims"]["desk-cutoff"]["text"])
        self.assertIn("Do not change it in the booking portal", desk["guidance"])
        self.assertEqual([(c["source"], c["claim_id"]) for c in portal["citations"]],
                         [("guide", "portal-guide"), ("notice", "portal-notice")])
        self.assertEqual([(c["source"], c["claim_id"]) for c in desk["citations"]], [("notice", "desk-cutoff")])
        for row in result["rows"]:
            for citation in row["citations"]:
                source = state["received"][citation["source"]]
                span, = citation["quote_locations"]["matches"]
                self.assertEqual(citation["anchor"], source["anchor"])
                self.assertEqual(source["text"].encode()[span["startByte"]:span["endByte"]], citation["quote"].encode())
        for minutes, expected in ((31, portal), (30, desk), (29, desk)):
            self.assertEqual(reader.card(state, minutes=minutes)["rows"], [expected])
        paid = reader.card(state, booking="paid", minutes=31)
        self.assertEqual(paid["status"], "not-established-in-this-snapshot")
        self.assertEqual(paid["rows"], [])
        self.assertEqual(state, before)

    def test_grouped_card_keeps_both_routes_and_disjoint_citations_at_same_budget(self):
        query, budget = "booking portal more than 30 minutes", 2
        with TemporaryDirectory() as directory:
            path = Path(directory) / "booking.sqlite"
            inbox_trial.seed(path, "booking-a")
            physical = path.read_bytes()
            plain = inbox.discover(path, query, scope=reader.SCOPE, limit=budget)
            exact = inbox.discover(path, query, scope=reader.SCOPE, group_exact=True, limit=budget)
            for result in (plain, exact):
                self.assertEqual([hit["claim"]["id"] for hit in result["hits"]], list(reader.PORTAL))
                self.assertTrue(result["truncated"])
            self.assertTrue(all(not hit["also_matched"] for hit in exact["hits"]))

            state = reader.read_seed(path)
            reviewed = reader.card(state)
            self.assertEqual(len(reviewed["rows"]), budget)
            portal, desk = reviewed["rows"]
            self.assertEqual((portal["representative_claim_id"], desk["representative_claim_id"]),
                             (reader.PORTAL[1], reader.DESK))
            self.assertEqual(reader.card(state, minutes=31)["rows"], [portal])
            self.assertEqual(reader.card(state, minutes=30)["rows"], [desk])
            self.assertIn("Do not change it in the booking portal", desk["guidance"])
            self.assertEqual(reader.card(state, booking="paid", minutes=31)["status"], "not-established-in-this-snapshot")
            for row, members in ((portal, reader.PORTAL), (desk, (reader.DESK,))):
                self.assertEqual([citation["claim_id"] for citation in row["citations"]], list(members))
                for citation, key in zip(row["citations"], members, strict=True):
                    source_id = citation["source"]
                    span, = citation["quote_locations"]["matches"]
                    original = inbox.source_span(path, source_id, start=span["startByte"], end=span["endByte"],
                                                 expected_source_record_sha256=inbox.source_record_digest(source_id, state["received"][source_id]),
                                                 at_position=reviewed["reconciliation_position"])
                    self.assertEqual((original["status"], original["quote"]), ("source-span", citation["quote"]))
                    self.assertEqual(inbox.evidence(path, key)["status"], "active-claim")
            self.assertEqual({cite["source"] for cite in portal["citations"]}, {"guide", "notice"})
            self.assertEqual(path.read_bytes(), physical)

    def test_changed_snapshot_does_not_inherit_authored_applicability(self):
        state = reader.read_seed()
        state["claims"]["desk-cutoff"]["text"] = "Use the booking portal even at the cutoff."
        with self.assertRaisesRegex(ValueError, "no answer for this snapshot"):
            reader.card(state)
        state = reader.read_seed()
        state["received"]["pending-note"] = {"text": "Unprocessed follow-up."}
        with self.assertRaisesRegex(ValueError, "no answer for this snapshot"):
            reader.card(state, booking="paid")
        with self.assertRaises(ValueError):
            reader.card(reader.read_seed(), minutes=-1)

    def test_saved_seed_cli_and_comparison_are_read_only(self):
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            path = Path(directory) / "seed.sqlite"
            inbox_trial.seed(path, "booking-a")
            before = inbox.snapshot(path)
            physical = path.read_bytes()
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(reader.main(["--db", str(path), "--compare"]), 0)
            result = json.loads(output.getvalue())["variants"]
            self.assertEqual(inbox.snapshot(path), before)
            self.assertEqual(path.read_bytes(), physical)
        keys = ("active_claims", "units_for_both_routes", "units_for_both_routes_and_explicit_prohibition",
                "units_to_reach_all_original_passages")
        self.assertEqual({name: tuple(view[k] for k in keys) for name, view in result.items()}, {
            "unchanged": (3, 2, 2, 3), "recorded-addition": (4, 1, 2, 2),
            "authored-consolidation": (2, 2, 2, 2), "reader-card": (3, 1, 1, 1)})
        scores = result["recorded-addition"]["lexical_scores"]
        for query in ("booking portal", "front desk", "paid booking"):
            self.assertEqual(scores[query][0]["claim_id"], "claim-slot-1")
            self.assertEqual(len({hit["score"] for hit in scores[query]}), 1)
