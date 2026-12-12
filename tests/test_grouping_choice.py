import json
import unittest
from hashlib import sha256

from scripts import grouping_choice as trial


class GroupingChoiceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(trial.FIXTURE.read_bytes())

    def test_two_rows_trade_route_coverage_for_side_by_side_originals(self):
        visible = {action: [row["id"] for row in trial.render(self.fixture, action)["rows"]]
                   for action in trial.ACTIONS}
        self.assertEqual(visible, {"leave-unchanged": ["guide", "notice"],
                                   "group-reviewed": ["guide", "exception"]})

    def test_both_layouts_keep_exact_originals_reachable(self):
        for action in trial.ACTIONS:
            with self.subTest(action=action):
                view = trial.render(self.fixture, action)
                self.assertEqual(view["scope"], self.fixture["scope"])
                rows = view["rows"]
                links = view["follow"] + [link for row in rows for link in row.get("follow", [])]
                self.assertEqual(sorted([row["id"] for row in rows] + [link["id"] for link in links]),
                                 sorted(self.fixture["bundles"]))
                for link in links:
                    exact = trial.bundle(self.fixture, link["id"])
                    self.assertEqual(link["label"], exact["label"])
                    rows = rows + [exact]
                for row in rows:
                    ref = row["citation"]
                    original = self.fixture["sources"][ref["source"]].encode()
                    self.assertEqual(ref["sha256"], sha256(original).hexdigest())
                    self.assertEqual(row["text"].encode(), original[ref["startByte"]:ref["endByte"]])

    def test_only_the_question_varies_and_only_action_is_allowed(self):
        common = None
        for arm in trial.ARMS:
            request = json.loads(trial.preview(self.fixture, arm))
            schema = request["json_schema"]
            self.assertEqual(schema, {"type": "object", "properties": {"action": {
                "type": "string", "enum": list(trial.ACTIONS)}}, "required": ["action"], "additionalProperties": False})
            body = request.pop("prompt").split("<|im_start|>user\n", 1)[1].split("<|im_end|>", 1)[0]
            context = json.loads(body)
            self.assertEqual(context.pop("question"), self.fixture["questions"][arm])
            other, = (question for key, question in self.fixture["questions"].items() if key != arm)
            self.assertNotIn(other, body)
            self.assertEqual(context, {"layouts": {key: trial.render(self.fixture, key) for key in trial.ACTIONS}})
            if common is None:
                common = request
            self.assertEqual(request, common)


if __name__ == "__main__":
    unittest.main()
