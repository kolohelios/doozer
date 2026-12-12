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
                                                 expected_source_record_sha256=citation["source_record_sha256"],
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

    def test_historical_card_keeps_pinned_evidence_without_answering_live_intake(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "booking.sqlite"
            inbox_trial.seed(path, "booking-a")
            state = reader.read_seed(path)
            original = reader.card(state, minutes=30)
            inbox.receive(path, "new-notice", {"kind": "document", "anchor": "fixture://booking/new-notice",
                "scope": reader.SCOPE, "text": "Pending timing correction for the desk."})
            physical = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "no answer for this snapshot"):
                reader.card(reader.read_seed(path), minutes=30)
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(reader.main(["--db", str(path), "--at-position", "1", "--minutes", "30"]), 0)
            historical = json.loads(output.getvalue())
            self.assertEqual(historical["kind"], "historical-booking-card")
            self.assertEqual(historical["positions"], {"reconciliation": 1, "intake": None})
            self.assertIn("Not current guidance", historical["position_boundary"])
            self.assertEqual(historical["rows"], original["rows"])
            self.assertEqual(historical["state_sha256"], original["state_sha256"])
            self.assertNotIn("Pending timing correction", output.getvalue())
            self.assertEqual(inbox.pending(path)["pending_count"], 1)
            self.assertEqual(path.read_bytes(), physical)
            with self.assertRaisesRegex(ValueError, "requires reconciliation position 1"):
                reader.historical_card(path, 0)

            # A later reconciliation changes active membership but not the reviewed prefix.
            entry = reader.alternative(state)["journal"][-1]
            inbox.maintain(path, "later-booking-view", base_position=1,
                           **{key: entry[key] for key in ("patch", "analysis", "route")})
            physical = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "requires reconciliation position 1"):
                reader.read_seed(path)
            self.assertEqual(reader.historical_card(path, 1, minutes=30), historical)
            citation, = historical["rows"][0]["citations"]
            span, = citation["quote_locations"]["matches"]
            args = ["--db", str(path), "source-span", "--source-id", citation["source"],
                    "--byte-range", str(span["startByte"]), str(span["endByte"]),
                    "--at-position", str(historical["positions"]["reconciliation"]), "--expected-source-record-sha256"]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main([*args, citation["source_record_sha256"]]), 0)
            quote = json.loads(output.getvalue())
            self.assertEqual((quote["status"], quote["quote"], quote["positions"]),
                             ("source-span", citation["quote"], historical["positions"]))
            wrong_hash = reader.citations(state, "portal-guide")[0]["source_record_sha256"]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main([*args, wrong_hash]), 2)
            rejected = json.loads(output.getvalue())
            self.assertEqual(rejected["status"], "source-record-mismatch")
            self.assertNotIn("quote", rejected)
            self.assertEqual(path.read_bytes(), physical)

            other = Path(directory) / "booking-b.sqlite"
            inbox_trial.seed(other, "booking-b")
            with self.assertRaisesRegex(ValueError, "no answer for this snapshot"):
                reader.historical_card(other, 1)

    def test_saved_seed_cli_and_comparison_are_read_only(self):
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            path = Path(directory) / "seed.sqlite"
            inbox_trial.seed(path, "booking-a")
            before = inbox.snapshot(path)
            physical = path.read_bytes()
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(reader.main(["--db", str(path), "--compare"]), 0)
            comparison = json.loads(output.getvalue())
            result = comparison["variants"]
            ranked, unmatched = comparison["reviewed_search"]
            self.assertEqual((ranked["action"], ranked["desk_matched"]), ("group-reviewed", True))
            self.assertEqual(set(ranked["plain_ids"]), set(reader.PORTAL))
            portal, desk = ranked["rows"]
            self.assertEqual(desk["claim"]["id"], reader.DESK)
            self.assertEqual([row["claim"]["id"] for row in portal["reviewed_matches"]], ranked["plain_ids"])
            refs = [c for row in portal["reviewed_matches"]
                    for c in reader.citations(before["state"], row["claim"]["id"])]
            self.assertEqual({c["source"] for c in refs}, {"guide", "notice"})
            for ref in refs:
                offsets, = ref["quote_locations"]["matches"]
                quote = inbox.source_span(path, ref["source"], start=offsets["startByte"], end=offsets["endByte"],
                                          expected_source_record_sha256=ref["source_record_sha256"], at_position=1)
                self.assertEqual((quote["status"], quote["quote"]), ("source-span", ref["quote"]))
            self.assertEqual((unmatched["action"], unmatched["desk_matched"]), ("leave-unchanged", False))
            self.assertEqual([row["claim"]["id"] for row in unmatched["rows"]], unmatched["plain_ids"])
            self.assertEqual(set(unmatched["plain_ids"]), set(reader.PORTAL))
            unpaid = comparison["scope_contrast"]["unpaid"]
            paid = comparison["scope_contrast"]["paid"]
            for probe in (unpaid, paid):
                self.assertEqual(probe["retrieval"]["action"], "group-reviewed")
                self.assertEqual(probe["scoped_answer"]["minutes_before_start"], 31)
            self.assertEqual([row["claim"] for row in paid["retrieval"]["rows"]],
                             [row["claim"] for row in unpaid["retrieval"]["rows"]])
            self.assertEqual(unpaid["scoped_answer"]["status"], "scoped-guidance")
            portal_only, = unpaid["scoped_answer"]["rows"]
            self.assertIn(portal_only["representative_claim_id"], reader.PORTAL)
            self.assertEqual((paid["scoped_answer"]["status"], paid["scoped_answer"]["rows"]),
                             ("not-established-in-this-snapshot", []))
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
