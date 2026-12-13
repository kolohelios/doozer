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
            self.open_reference(sources, ref, report["as_of"])
        self.assertTrue(report["unavailable_context"])
        self.assertTrue(all("excerpts" not in row for row in report["unavailable_context"]))

    def open_reference(self, sources, ref, as_of):
        source = sources[ref["source_id"]]
        start, end = ref["startByte"], ref["endByte"]
        excerpt, = (value for value in source["excerpts"] if value["startByte"] <= start < end <= value["endByte"])
        offset = excerpt["startByte"]
        raw = excerpt["text"].encode()[start - offset:end - offset]
        self.assertEqual(sha256(raw).hexdigest(), ref["sha256"])
        self.assertEqual((ref["source_sha256"], ref["anchor"]), (source["bodySHA256"], source["anchor"]))
        self.assertLessEqual(replay.instant(ref["versionNotBefore"]), replay.instant(as_of))
        return raw.decode()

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

    def test_comparison_separates_visibility_from_an_exact_reference_moving_to_history(self):
        proposal = reader.compare("before-proposal", "proposal-visible")
        draft = reader.compare("before-draft-upload", "draft-upload")
        release = reader.compare("before-rfc-availability", "rfc-available", task="published")
        self.assertEqual(proposal["reference_changes"], [
            {"source_id": reader.PROPOSAL, "before_role": None, "after_role": "attributed-discussion",
             "exact_reference_unchanged": None},
        ])
        self.assertEqual(draft["reference_changes"], [
            {"source_id": reader.DRAFT, "before_role": "published-reference-and-working-draft",
             "after_role": "historical-working-draft", "exact_reference_unchanged": True},
            {"source_id": reader.NEXT_DRAFT, "before_role": None, "after_role": "published-reference-and-working-draft",
             "exact_reference_unchanged": None},
        ])
        self.assertEqual(release["reference_changes"], [
            {"source_id": reader.RFC, "before_role": "published-reference",
             "after_role": "historical-published-reference", "exact_reference_unchanged": True},
            {"source_id": reader.RELEASE, "before_role": None, "after_role": "published-reference",
             "exact_reference_unchanged": None},
        ])
        self.assertEqual(reader.compare("proposal-visible", "before-reply")["reference_changes"], [])

    def test_draft_upload_changes_only_the_working_draft(self):
        result = reader.compare("before-draft-upload", "draft-upload")
        self.assertFalse(result["draft_row_unchanged"])
        self.assertTrue(result["published_reference_unchanged"])
        self.assertTrue(result["discussion_row_unchanged"])
        self.assertEqual(result["added_discussion_references"], [])
        before, after = (result[side]["rows"][0] for side in ("before", "after"))
        self.assertNotIn(reader.NEXT_DRAFT, json.dumps(result["before"]))
        self.assertEqual([ref["source_id"] for ref in before["references"]], [reader.RFC, reader.DRAFT])
        self.assertEqual([ref["source_id"] for ref in after["references"]], [reader.RFC, reader.NEXT_DRAFT])
        self.assertEqual(after["historical_draft_reference"], before["references"][1])
        self.assertEqual(after["references"][1]["versionNotBefore"], result["after"]["as_of"])
        self.assertIn("standalone field proposal from draft 04 is omitted", after["text"])
        self.assertIn("not a published rule or a prohibition", after["text"])
        self.assertNotIn("rfc9457", json.dumps(result))

        capture, _ = replay.load()
        sources = {row["id"]: row for row in capture["sources"]}
        later = result["after"]["as_of"]
        old_text = self.open_reference(sources, after["historical_draft_reference"], later)
        new_text = self.open_reference(sources, after["references"][1], later)
        self.assertTrue(old_text.startswith("4.  The Problem HTTP Field\n"))
        self.assertIn("Dictionary Structured", old_text)
        self.assertTrue(new_text.startswith("3.2.  Extension Members\n"))
        self.assertEqual([line for line in new_text.splitlines() if line.startswith("4.")],
                         ["4.  Defining New Problem Types"])

    def test_open_source_preserves_the_exact_locator_and_historical_role(self):
        result = reader.compare("before-draft-upload", "draft-upload")
        earlier = reader.open_source("before-draft-upload", "both", reader.DRAFT)
        historical = reader.open_source("draft-upload", "both", reader.DRAFT)
        replacement = reader.open_source("draft-upload", "both", reader.NEXT_DRAFT)
        self.assertEqual(earlier["status"], "source-span")
        self.assertNotEqual(earlier["view_role"], historical["view_role"])
        self.assertEqual(historical["view_role"], "historical-working-draft")
        self.assertEqual(historical["quote"], earlier["quote"])
        row = result["after"]["rows"][0]
        self.assertEqual(historical["reference"], row["historical_draft_reference"])
        self.assertEqual(replacement["reference"], row["references"][1])
        for span in (earlier, historical, replacement):
            ref = span["reference"]
            raw = span["quote"].encode()
            self.assertEqual((len(raw), sha256(raw).hexdigest()), (ref["endByte"] - ref["startByte"], ref["sha256"]))
            self.assertEqual(span["notice"], result["after"]["notice"])

    def test_open_source_refuses_other_tasks_and_future_cutoffs(self):
        for cutoff, task, source in (("before-draft-upload", "both", reader.NEXT_DRAFT),
                                     ("before-reply", "discussion", reader.REPLY),
                                     ("reply-visible", "draft", reader.REPLY),
                                     ("draft-upload", "discussion", reader.DRAFT)):
            with self.subTest(cutoff=cutoff, task=task, source=source):
                result = reader.open_source(cutoff, task, source)
                self.assertEqual(result["status"], "not-in-selected-view")
                self.assertNotIn("quote", result)
                self.assertNotIn("reference", result)
        reply = reader.open_source("reply-visible", "discussion", reader.REPLY)
        self.assertEqual(reply["view_role"], "attributed-discussion")
        self.assertEqual(sha256(reply["quote"].encode()).hexdigest(), reply["reference"]["sha256"])

    def test_release_cutoff_changes_the_published_reference_only(self):
        result = reader.compare("before-rfc-availability", "rfc-available", task="published")
        self.assertFalse(result["published_reference_unchanged"])
        self.assertNotIn("draft_row_unchanged", result)
        self.assertNotIn("added_discussion_references", result)
        self.assertNotIn(reader.RELEASE, json.dumps(result["before"]))
        before, = result["before"]["rows"]
        after, = result["after"]["rows"]
        self.assertEqual(before["kind"], "published-reference")
        self.assertEqual(after["kind"], "published-reference")
        self.assertEqual(after["historical_rfc_reference"], before["references"][0])
        release, = after["references"]
        self.assertEqual(release["source_id"], reader.RELEASE)
        self.assertEqual(release["versionNotBefore"], result["after"]["as_of"])
        self.assertIn("does not establish what any implementation deploys", after["text"])

        unavailable = reader.open_source("before-rfc-availability", "published", reader.RELEASE)
        self.assertEqual(unavailable["status"], "not-in-selected-view")
        self.assertNotIn("quote", unavailable)
        old = reader.open_source("rfc-available", "published", reader.RFC)
        self.assertEqual(old["view_role"], "historical-published-reference")
        self.assertEqual(old["reference"], before["references"][0])
        opened = reader.open_source("rfc-available", "published", reader.RELEASE)
        self.assertEqual(opened["reference"], release)
        self.assertEqual(sha256(opened["quote"].encode()).hexdigest(), release["sha256"])
        self.assertTrue(opened["quote"].startswith("3.2.  Extension Members\n"))
        self.assertTrue(opened["quote"].endswith("4.  Defining New Problem Types\n"))

    def test_does_not_fall_forward_to_another_checkpoint_or_infer_latest_draft(self):
        with self.assertRaisesRegex(ValueError, "reviewed Problem Details cutoff"):
            reader.view("checkpoint-06", "both")
        with self.assertRaisesRegex(ValueError, "not the latest draft"):
            reader.view("rfc-available", "draft")


if __name__ == "__main__":
    unittest.main()
