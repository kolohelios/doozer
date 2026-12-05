"""Verify the exercise material, not a reader's performance."""

import json
import re
import subprocess
import sys
import unittest
from unittest.mock import patch

from scripts import condition_reader_review as review


def sections(packet, format_name):
    return re.findall(rf"^## Task (\d+)\n\n([^\n]+)\n\n```{format_name}\n(.*?)\n```$", packet, re.DOTALL | re.MULTILINE)


class ConditionReaderReviewTests(unittest.TestCase):
    def test_formats_present_the_same_questions_and_frozen_cases(self):
        machine = sections(review.packet("json"), "json")
        rendered = sections(review.packet("text"), "text")
        self.assertEqual([section[:2] for section in machine], [section[:2] for section in rendered])
        self.assertEqual([section[0] for section in machine], ["1", "2", "3", "4"])
        timeline, hold, comparison, scoped = (json.loads(display) for _, _, display in machine)
        for _, _, display in machine:
            self.assertNotIn("fixture://condition-extraction/", display)
        for change in comparison["changes"]:
            for side in ("before", "after"):
                sources = comparison["sides"][side]
                for row in change[side]["rows"]:
                    for cite in row["citations"]:
                        label = cite["source"]
                        expected_id = ({"before": "doc-a", "after": "doc-c"}[side] if label == "sign" else "doc-b")
                        self.assertEqual(sources["source_ids"][label], expected_id)
                        self.assertEqual(sources["source_anchors"][label], f"fixture://reader-review/{expected_id}")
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

        self.assertEqual((scoped["status"], scoped["pending"]), ("timeline", []))
        before, after = scoped["segments"]
        self.assertEqual((before["first"], before["last"], before["view"]["status"], before["view"]["candidate_route"]),
                         (0, 23, "unresolved-interpretation", None))
        self.assertEqual(before["view"]["unresolved_sources"], ["sign"])
        blocking, = before["view"]["overlapping_omitted_rules"]["sign"]
        self.assertEqual((after["first"], after["last"], after["view"]["candidate_route"]), (24, 35, "basket"))
        omitted, = after["view"]["nonapplicable_omitted_rules"]["sign"]
        self.assertEqual((omitted["reason"], omitted["first"], omitted["last"]), ("outside-window", 0, 23))
        self.assertEqual(blocking, {**omitted, "reason": "overlaps-window"})
        self.assertIn("during that stretch", omitted["rule"]["quote"])
        self.assertIn("23-minute mark", omitted["context_spans"]["window-antecedent"]["quote"])
        for segment in (before, after):
            heading, = segment["view"]["disjoint_unresolved_sources"]["leaflet"]
            self.assertEqual((heading["audience"], heading["item"]), ("visitor", "token"))
            self.assertIn("visitor tokens", heading["quote"])
        first_text, pending_text, comparison_text, scoped_text = (display for _, _, display in rendered)
        self.assertIn("Do not use basket", first_text)
        self.assertIn("window-antecedent", first_text)
        self.assertIn('Pending intake: "doc-c"', pending_text)
        self.assertNotIn("Candidate route", pending_text)
        self.assertIn("0–23: Changed source rule windows, evidence", comparison_text)
        self.assertIn("Source rule: Do not use basket (minutes 0–26)", comparison_text)
        self.assertIn("24–26: Changed reader outcome", comparison_text)
        self.assertIn('sign: "doc-c" at "fixture://reader-review/doc-c"', comparison_text)
        early_text, late_text = scoped_text.split("\n24–35: ", 1)
        self.assertIn("0–23: Unresolved interpretation; no route recommended", early_text)
        self.assertRegex(early_text, r"sign: omitted passage \[E\d+\] overlaps this window .*; not used as guidance")
        self.assertNotIn("Candidate route", early_text)
        self.assertTrue(late_text.startswith("Candidate route: basket"))
        self.assertIn("outside window; permit / visitor", late_text)
        for window in (early_text, late_text):
            self.assertIn("leaflet: unresolved, but for different scopes: token / visitor", window)
        self.assertNotIn("Pending intake", scoped_text)
        self.assertIn('leaflet: "doc-d" at "fixture://reader-review/doc-d"', scoped_text)

    def test_single_task_matches_its_full_packet_section(self):
        for format_name in ("text", "json"):
            complete = sections(review.packet(format_name), format_name)
            for number, expected in enumerate(complete, start=1):
                with self.subTest(format_name=format_name, task=number):
                    single = review.packet(format_name, task=number)
                    self.assertEqual(sections(single, format_name), [expected])
                    self.assertNotIn("Reviewer key", single)
        self.assertIn("a visitor returning a permit at exactly 23 minutes before closing", complete[1][1])

    def test_cli_rejects_unknown_task_before_opening_a_fixture(self):
        with patch.object(review, "_views", side_effect=AssertionError("opened fixture for invalid task")):
            with self.assertRaisesRegex(ValueError, "unknown reader task"):
                review.packet("text", task=0)
        command = [sys.executable, "-m", "scripts.condition_reader_review", "--format", "text", "--task"]
        invalid = subprocess.run([*command, "5"], capture_output=True, text=True, timeout=15)
        self.assertEqual((invalid.returncode, invalid.stdout), (2, ""))
        self.assertIn("invalid choice", invalid.stderr)
        valid = subprocess.run([*command, "2"], capture_output=True, text=True, timeout=15)
        self.assertEqual(valid.returncode, 0, valid.stderr)
        self.assertEqual([section[0] for section in sections(valid.stdout, "text")], ["2"])
        self.assertNotIn("Do not use basket", valid.stdout)

    def test_packet_is_repeatable_without_embedding_the_review_key(self):
        packet = review.packet("text")
        self.assertNotIn("Reviewer key", packet)
        self.assertNotIn("doozer-reader-review-", packet)
        self.assertEqual(packet, review.packet("text"))
