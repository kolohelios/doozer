import json
import unittest

from scripts import pattern_decision_preview as trial, pattern_decision_reader as reader


class PatternDecisionReaderTests(unittest.TestCase):
    def fixture(self):
        return json.loads(trial.FIXTURE.read_bytes())

    def test_action_and_routes_share_one_reviewed_decision(self):
        fixture = self.fixture()
        for arm, status, action, clipped, history in (
            ("a", "approved", "update-current", "materials desk", "previous"),
            ("b", "undecided", "leave-current", "blue shelf", "in-force"),
        ):
            with self.subTest(arm=arm):
                _, raw = trial.preview(fixture, arm)
                result = reader.card(raw, arm)
                self.assertEqual(result["reviewed_decision"]["status"], status)
                self.assertEqual(result["action"], action)
                self.assertEqual(result["routes"], {
                    "workshop_clipped": clipped, "workshop_unclipped": "materials desk",
                    "workshop_clip_unknown": ({"route": "materials desk"} if arm == "a" else
                                              {"if_clipped": "blue shelf", "if_unclipped": "materials desk"}),
                    "outside_workshop": "materials desk", "incomplete": None,
                })
                self.assertEqual(result["earlier_notice"], {
                    "source": "approved-shelf-notice", "clipped_route": "blue shelf", "status": history,
                })
                self.assertEqual(result["citations"], [{"source": row["id"], "quote": row["text"]}
                                                       for row in json.loads(raw)["sources"]])

    def test_full_binding_refuses_changed_premises_even_with_same_review_pin(self):
        for index in (0, 1):
            fixture = self.fixture()
            fixture["prior"][index]["text"] += " This is a different retained record."
            _, raw = trial.preview(fixture, "a")
            self.assertEqual(json.loads(raw)["reviewed_decision"]["status"], "approved")
            with self.assertRaisesRegex(ValueError, "full reviewed baseline"):
                reader.card(raw, "a")
        _, raw = trial.preview(self.fixture(), "a")
        with self.assertRaisesRegex(ValueError, "full reviewed baseline"):
            reader.card(raw, "b")
