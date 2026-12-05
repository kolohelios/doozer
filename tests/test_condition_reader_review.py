"""Verify the exercise material, not a reader's performance."""

import json
import re
import unittest

from scripts import condition_reader_review as review


def sections(packet, format_name):
    return re.findall(rf"^## Task (\d+)\n\n([^\n]+)\n\n```{format_name}\n(.*?)\n```$", packet, re.DOTALL | re.MULTILINE)


class ConditionReaderReviewTests(unittest.TestCase):
    def test_formats_present_the_same_questions_and_frozen_cases(self):
        machine = sections(review.packet("json"), "json")
        rendered = sections(review.packet("text"), "text")
        self.assertEqual([section[:2] for section in machine], [section[:2] for section in rendered])
        self.assertEqual([section[0] for section in machine], ["1", "2", "3"])
        timeline, hold, comparison = (json.loads(display) for _, _, display in machine)
        first, last = timeline["segments"]
        self.assertEqual((first["first"], first["last"], first["view"]["candidate_route"]), (0, 23, "usher"))
        self.assertEqual(last["view"]["candidate_route"], "basket")
        ban, = (row for row in first["view"]["rows"] if row["effect"] == "do-not-use")
        self.assertEqual((ban["route"], ban["first"], ban["last"]), ("basket", 0, 23))
        self.assertEqual({cite["source"] for cite in ban["citations"]}, {"guide", "sign"})
        for cite in ban["citations"]:
            self.assertIn("during that stretch", cite["quote"])
            self.assertIn("23-minute mark", cite["context_spans"]["window-antecedent"]["quote"])
        self.assertEqual((hold["status"], hold["segments"], hold["pending"]), ("pending-intake", [], ["doc-c"]))
        self.assertNotIn("doc-c", hold["source_ids"].values())
        at_cutoff, conflict, later = comparison["changes"]
        self.assertEqual((at_cutoff["first"], at_cutoff["last"], at_cutoff["kinds"]), (0, 23, ["citations"]))
        self.assertEqual((conflict["first"], conflict["last"], conflict["before"]["candidate_route"]), (24, 26, "basket"))
        self.assertEqual((conflict["after"]["status"], conflict["after"]["candidate_route"]), ("contested", None))
        self.assertNotIn("outcome", later["kinds"])

        first_text, pending_text, comparison_text = (display for _, _, display in rendered)
        self.assertIn("Do not use basket", first_text)
        self.assertIn("window-antecedent", first_text)
        self.assertIn('Pending intake: "doc-c"', pending_text)
        self.assertNotIn("Candidate route", pending_text)
        self.assertIn("0–23: Changed source rule windows, evidence", comparison_text)
        self.assertIn("Source rule: Do not use basket (minutes 0–26)", comparison_text)
        self.assertIn("24–26: Changed reader outcome", comparison_text)
        self.assertIn('sign: "doc-c" at "fixture://reader-review/doc-c"', comparison_text)

    def test_packet_is_repeatable_without_embedding_the_review_key(self):
        packet = review.packet("text")
        self.assertNotIn("Reviewer key", packet)
        self.assertNotIn("doozer-reader-review-", packet)
        self.assertEqual(packet, review.packet("text"))
