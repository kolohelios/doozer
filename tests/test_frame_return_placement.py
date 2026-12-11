import json
import unittest
from hashlib import sha256

from scripts import frame_return_placement as trial


class FrameReturnPlacementTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(trial.FIXTURE.read_bytes())

    def test_requests_differ_only_by_question(self):
        common = None
        for arm in trial.ARMS:
            request = json.loads(trial.preview(self.fixture, arm))
            schema = request["json_schema"]
            self.assertEqual(schema["properties"], {"placement": {"type": "string", "enum": list(trial.PLACEMENTS)}})
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(schema["required"], ["placement"])
            body = request.pop("prompt").split("<|im_start|>user\n", 1)[1].split("<|im_end|>", 1)[0]
            context = json.loads(body)
            self.assertEqual(context.pop("question"), self.fixture["questions"][arm])
            for other, question in self.fixture["questions"].items():
                if other != arm:
                    self.assertNotIn(question, body)
            self.assertEqual(set(context), {"scope", "placements", "bundles", "limitation"})
            if common is None:
                common = request, context
            self.assertEqual((request, context), common)

    def test_exact_originals_are_reachable_in_each_layout(self):
        for placement in trial.PLACEMENTS:
            with self.subTest(placement=placement):
                view = trial.render(self.fixture, placement)
                seen = {}
                if view["initial"]["id"] in self.fixture["bundles"]:
                    seen[view["initial"]["id"]] = view["initial"]
                for link in view["follow"]:
                    self.assertNotIn(link["id"], seen)
                    target = trial.render(self.fixture, link["id"] + "-first")["initial"]
                    self.assertEqual(link["label"], target["label"])
                    seen[link["id"]] = target
                self.assertEqual(set(seen), {"current", "discussion"})
                for record in seen.values():
                    cite = record["citation"]
                    source = self.fixture["sources"][cite["source"]].encode()
                    self.assertEqual(sha256(source).hexdigest(), cite["sha256"])
                    self.assertEqual(source[cite["startByte"]:cite["endByte"]], record["text"].encode())
                self.assertIn("staffed hours only", seen["current"]["label"])
                self.assertIn("not guidance", seen["discussion"]["label"])

    def test_limitation_is_scoped_and_does_not_create_a_citation(self):
        first = trial.render(self.fixture, "insufficient-first")["initial"]
        self.assertEqual(first, {"id": "insufficient", "label": "Unstaffed route not established",
                                 "text": "These sources do not establish a route for completed frame returns during unstaffed hours."})
        with self.assertRaisesRegex(ValueError, "unknown placement"):
            trial.render(self.fixture, "recommend-a-route")


if __name__ == "__main__":
    unittest.main()
