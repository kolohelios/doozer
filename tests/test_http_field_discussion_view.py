"""Check the reviewed January views against the pinned checkout capture."""

from hashlib import sha256
import json
import unittest
from unittest.mock import patch

from scripts import http_field_discussion_view as reader, standards_replay as replay


class HttpFieldDiscussionViewTests(unittest.TestCase):
    def test_combined_view_keeps_draft_and_discussion_distinct_across_cutoffs(self):
        before = reader.view("checkpoint-03", "both")
        after = reader.view("checkpoint-04", "both")
        self.assertEqual(before["status"], "discussion-view-withheld")
        self.assertIn("not a claim that no discussion occurred", before["hold"])
        self.assertEqual(after["status"], "reviewed-view")
        self.assertIsNone(after["hold"])
        draft, discussion = after["rows"]
        self.assertEqual(before["rows"], [draft])
        self.assertEqual((draft["kind"], discussion["kind"]),
                         ("published-reference-and-working-draft", "attributed-discussion"))
        self.assertIn("not a published requirement", draft["text"])
        self.assertIn("conditionally accepted", discussion["text"])
        self.assertIn("does not change draft 04", discussion["text"])
        for key in (reader.PROPOSAL, reader.REPLY, "draft-05", "rfc9457"):
            self.assertNotIn(key, json.dumps(before))
        self.assertEqual(reader.view("checkpoint-04", "draft")["rows"], [draft])
        self.assertEqual(reader.view("checkpoint-04", "discussion")["rows"], [discussion])
        self.assertEqual(reader.view("checkpoint-03", "discussion")["rows"], [])

    def test_each_comment_enters_at_its_own_conditional_visibility_boundary(self):
        before = reader.view("before-proposal", "both")
        proposal = reader.view("proposal-visible", "both")
        before_reply = reader.view("before-reply", "both")
        reply = reader.view("reply-visible", "both")
        self.assertEqual(before["status"], "discussion-view-withheld")
        self.assertEqual((proposal["status"], before_reply["status"]), ("partial-discussion", "partial-discussion"))
        self.assertEqual(reply["status"], "reviewed-view")
        self.assertEqual(proposal["rows"], before_reply["rows"])
        self.assertEqual(before["rows"], proposal["rows"][:1])
        self.assertEqual(proposal["rows"][:1], reply["rows"][:1])
        self.assertEqual([ref["source_id"] for ref in proposal["rows"][1]["references"]], [reader.PROPOSAL])
        self.assertEqual([ref["source_id"] for ref in reply["rows"][1]["references"]], [reader.PROPOSAL, reader.REPLY])
        for earlier in (before, proposal, before_reply):
            self.assertNotIn(reader.REPLY, json.dumps(earlier))
            self.assertNotIn("conditionally accepted", json.dumps(earlier))
        self.assertNotIn(reader.PROPOSAL, json.dumps(before))
        self.assertIn("does not change draft 04", proposal["rows"][1]["text"])
        self.assertEqual(reader.view("proposal-visible", "draft")["status"], "reviewed-view")

    def test_each_reference_opens_exact_range_without_a_later_source(self):
        capture, plan = replay.load()
        sources = {row["id"]: row for row in capture["sources"]}
        report = reader.view("checkpoint-04", "both")
        self.assertEqual(report["notice"], plan["notice"])
        refs = [ref for row in report["rows"] for ref in row["references"]]
        self.assertEqual([ref["source_id"] for ref in refs], [reader.RFC, reader.DRAFT, reader.PROPOSAL, reader.REPLY])
        for ref in refs:
            source = sources[ref["source_id"]]
            start, end = ref["startByte"], ref["endByte"]
            excerpt, = (value for value in source["excerpts"] if value["startByte"] <= start < end <= value["endByte"])
            offset = excerpt["startByte"]
            raw = excerpt["text"].encode()[start - offset:end - offset]
            self.assertEqual(sha256(raw).hexdigest(), ref["sha256"])
            self.assertEqual((ref["source_sha256"], ref["anchor"]), (source["bodySHA256"], source["anchor"]))
            self.assertLessEqual(replay.instant(ref["versionNotBefore"]), replay.instant(report["as_of"]))
        self.assertTrue(report["unavailable_context"])
        self.assertTrue(all("excerpts" not in row for row in report["unavailable_context"]))

    def test_comparison_reports_only_new_discussion_references(self):
        for before, after, added in (("before-proposal", "proposal-visible", [reader.PROPOSAL]),
                                     ("proposal-visible", "before-reply", []),
                                     ("before-reply", "reply-visible", [reader.REPLY])):
            with self.subTest(before=before, after=after):
                with patch.object(replay, "load", wraps=replay.load) as load:
                    result = reader.compare(before, after)
                    load.assert_called_once_with()
                self.assertTrue(result["draft_row_unchanged"])
                self.assertEqual(result["added_discussion_references"], added)
                for key in added:
                    self.assertNotIn(key, json.dumps(result["before"]))
                    self.assertIn(key, json.dumps(result["after"]))
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            reader.compare("reply-visible", "before-reply")

    def test_does_not_fall_forward_to_another_checkpoint(self):
        with self.assertRaisesRegex(ValueError, "reviewed January cutoff"):
            reader.view("checkpoint-06", "both")


if __name__ == "__main__":
    unittest.main()
