import json
import unittest

from scripts import pattern_decision_preview as trial


class PatternDecisionPreviewTests(unittest.TestCase):
    def fixture(self):
        return json.loads(trial.FIXTURE.read_bytes())

    def test_matched_baselines_keep_same_evidence_and_review(self):
        fixture = self.fixture()
        contexts, limits = [], []
        for arm, other in (("a", "b"), ("b", "a")):
            request, baseline = trial.preview(fixture, arm)
            body = json.loads(request)
            prompt = body.pop("prompt")
            payload = prompt.split("<|im_start|>user\n", 1)[1].removesuffix("<|im_end|>\n<|im_start|>assistant\n")
            context = json.loads(payload)
            self.assertEqual(set(context), {"cutoff", "current_view", "sources", "reviewed_decision", "questions"})
            self.assertEqual(context["sources"], [*fixture["prior"], fixture["proposal"],
                                                   {**fixture["reply"], "text": fixture["arms"][arm]["text"]}])
            self.assertEqual(context["reviewed_decision"], {"status": fixture["arms"][arm]["reviewed_status"],
                                                            "proposal_id": fixture["proposal"]["id"],
                                                            "reply_id": fixture["reply"]["id"]})
            self.assertNotIn(fixture["arms"][other]["text"], prompt)
            self.assertNotIn(fixture["arms"][arm]["review_sha256"], prompt)
            append_only = json.loads(baseline)
            self.assertEqual(append_only.pop("entries"), [
                {"kind": "previous-reader-view", "text": fixture["current_view"]},
                {"kind": "appended-source", "source": fixture["proposal"]["id"]},
                {"kind": "appended-source", "source": fixture["reply"]["id"]},
            ])
            self.assertEqual(append_only, context)
            del context["reviewed_decision"]["status"], context["sources"][-1]["text"]
            contexts.append(context)
            limits.append(body)
        self.assertEqual(contexts[0], contexts[1])
        self.assertEqual(limits[0], limits[1])
        self.assertEqual(limits[0]["n_predict"], 512)

    def test_refuses_stale_review_misbound_reply_and_late_record(self):
        for key, field, value, reason in (
            ("reply", "role", "visitor", "target, role"),
            ("reply", "replyTo", "older-proposal", "target, role"),
            ("reply", "availableAt", "2026-03-06T16:00:01Z", "visible chronology"),
            ("proposal", "text", "Cancel every exception.", "authored review"),
        ):
            fixture = self.fixture()
            fixture[key][field] = value
            with self.subTest(key=key, field=field), self.assertRaisesRegex(ValueError, reason):
                trial.preview(fixture, "a")
        fixture = self.fixture()
        fixture["arms"]["b"]["reviewed_status"] = "approved"
        with self.assertRaisesRegex(ValueError, "authored review"):
            trial.preview(fixture, "b")
