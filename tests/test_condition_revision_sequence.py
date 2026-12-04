"""Exercise a staggered cutoff update with fixed, authored proposals."""

import unittest
from unittest.mock import patch

from scripts import condition_item_view as reader
from test_condition_item_view import packet
from test_condition_transfer import block


QUERY = {"audience": "visitor", "item": "permit", "first": 0, "last": 35}


def sequence():
    old = block("permit", "basket", "usher", 23)
    revised = block("permit", "basket", "usher", 26)
    return (packet(sign=old, guide=old), packet(sign=revised, guide=old), packet(sign=revised, guide=revised))


class ConditionRevisionSequenceTests(unittest.TestCase):
    def assert_literal_citations(self, view, sources):
        for row in view["rows"]:
            for cite in row["citations"]:
                raw = sources[cite["source"]].encode()
                for span in (cite, *cite["comparison_spans"], *cite["context_spans"].values()):
                    self.assertEqual(raw[span["startByte"]:span["endByte"]], span["quote"].encode())

    def test_staggered_update_localizes_disagreement_and_convergence(self):
        snapshots = sequence()
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            timelines = [reader.timeline("badges", *snapshot, **QUERY) for snapshot in snapshots]
            self.assertEqual([[(s["first"], s["last"], s["view"]["status"], s["view"]["candidate_route"])
                               for s in timeline["segments"]] for timeline in timelines], [
                [(0, 23, "candidate-guidance", "usher"), (24, 35, "candidate-guidance", "basket")],
                [(0, 23, "candidate-guidance", "usher"), (24, 26, "contested", None), (27, 35, "candidate-guidance", "basket")],
                [(0, 26, "candidate-guidance", "usher"), (27, 35, "candidate-guidance", "basket")],
            ])
            conflict = timelines[1]["segments"][1]["view"]
            self.assertEqual({r["route"]: {c["source"] for c in r["citations"]} for r in conflict["rows"]},
                             {"basket": {"guide"}, "usher": {"sign"}})
            for timeline, (value, _) in zip(timelines, snapshots, strict=True):
                for segment in timeline["segments"]:
                    self.assert_literal_citations(segment["view"], value["sources"])
            for before, after, changed_source in zip(snapshots[:-1], snapshots[1:], ("sign", "guide"), strict=True):
                inputs = ("badges", *before, *after)
                diff = reader.compare_source_revisions(*inputs, **QUERY)
                self.assertEqual(diff["changed_sources"], [changed_source])
                self.assertEqual([(r["first"], r["last"]) for r in diff["changes"] if "outcome" in r["kinds"]], [(24, 26)])
                receipt = reader.comparison_receipt(*inputs, **QUERY)
                replay = reader.comparison_receipt(*inputs, **QUERY, expected=receipt)
                self.assertEqual((replay["comparison_receipt"], replay["changes"]), ("matched", diff["changes"]))

    def test_uninterpreted_revision_does_not_pass_as_agreement(self):
        _, previous, converged = sequence()
        value, proposal = converged
        withdrawn = {**value, "sources": {**value["sources"], "guide": value["sources"]["guide"] + " These instructions have been withdrawn."}}
        result = reader.timeline("badges", withdrawn, proposal, **QUERY)
        for segment in result["segments"]:
            view = segment["view"]
            self.assertEqual((view["status"], view["candidate_route"], view["unresolved_sources"]),
                             ("unresolved-interpretation", None, ["guide"]))
            self.assertEqual({c["source"] for row in view["rows"] for c in row["citations"]}, {"sign"})
        receipt = reader.comparison_receipt("badges", *previous, *converged, **QUERY)
        replay = reader.comparison_receipt("badges", *previous, withdrawn, proposal, **QUERY, expected=receipt)
        self.assertEqual((replay["status"], replay["reason"], replay["changes"]),
                         ("comparison-unavailable", "receipt-input-mismatch", []))
