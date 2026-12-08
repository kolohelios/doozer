import json
import unittest

from scripts import caption_decision_preview as trial


class CaptionDecisionPreviewTests(unittest.TestCase):
    def test_matched_requests_change_only_the_visible_reply(self):
        fixture = json.loads(trial.FIXTURE.read_bytes())
        contexts, packets = {}, {}
        for arm in ("a", "b"):
            wire, baseline = trial.preview(fixture, arm)
            body = json.loads(wire)
            prompt = body.pop("prompt")
            payload = prompt.split("<|im_start|>user\n", 1)[1].removesuffix("<|im_end|>\n<|im_start|>assistant\n")
            context = json.loads(payload)
            self.assertEqual(set(context), {"cutoff", "current_view", "sources", "reader_questions"})
            self.assertEqual(context["sources"], [fixture["guide"], fixture["proposal"],
                                                  {**fixture["decision"], "text": fixture["replies"][arm]}])
            self.assertNotIn(fixture["replies"]["b" if arm == "a" else "a"], prompt)
            self.assertEqual(context, {key: value for key, value in json.loads(baseline).items() if key != "entries"})
            self.assertEqual(json.loads(baseline)["entries"], [
                {"kind": "previous-reader-view", "text": fixture["current_view"]},
                {"kind": "appended-source", "source": "preview-proposal"},
                {"kind": "appended-source", "source": "lead-reply"},
            ])
            self.assertEqual(body["n_predict"], trial.OUTPUT_TOKENS)
            context["sources"][-1].pop("text")
            contexts[arm], packets[arm] = context, body
        self.assertEqual(contexts["a"], contexts["b"])
        self.assertEqual(packets["a"], packets["b"])

    def test_reply_at_cutoff_is_visible_but_later_reply_or_wrong_target_is_not(self):
        fixture = json.loads(trial.FIXTURE.read_bytes())
        fixture["cutoff"] = fixture["decision"]["availableAt"]
        trial.preview(fixture, "a")
        fixture["cutoff"] = "2026-02-06T15:29:59Z"
        with self.assertRaisesRegex(ValueError, "visible chronology"):
            trial.preview(fixture, "a")
        fixture["cutoff"] = fixture["decision"]["availableAt"]
        fixture["decision"]["replyTo"] = "other-proposal"
        with self.assertRaisesRegex(ValueError, "refer to the retained proposal"):
            trial.preview(fixture, "a")
