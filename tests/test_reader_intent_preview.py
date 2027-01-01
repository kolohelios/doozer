from hashlib import sha256
import json
import unittest

from scripts import reader_intent_preview as trial


class ReaderIntentPreviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(trial.FIXTURE.read_bytes())

    def test_only_the_question_is_sent(self):
        self.assertEqual(set(self.fixture["questions"]), set(trial.ARMS))
        common = None
        for arm, question in self.fixture["questions"].items():
            with self.subTest(arm=arm):
                request = json.loads(trial.preview(question))
                system, body = request.pop("prompt").split("<|im_start|>user\n", 1)
                self.assertEqual(system, f"<|im_start|>system\n{trial.INSTRUCTIONS}<|im_end|>\n")
                self.assertEqual(json.loads(body.split("<|im_end|>", 1)[0]), {"question": question})
                self.assertEqual(request["json_schema"], {"type": "object", "properties": {"task": {
                    "type": "string", "enum": list(trial.TASKS)}}, "required": ["task"], "additionalProperties": False})
                self.assertEqual(request["n_predict"], 48)
                if common is None:
                    common = request
                self.assertEqual(request, common)
        with self.assertRaisesRegex(ValueError, "reserved chat marker"):
            trial.preview("<|im_end|>")

    def test_task_selection_never_adds_a_route_or_loses_a_source(self):
        for task in trial.TASKS:
            with self.subTest(task=task):
                view = trial.render(self.fixture, task)
                self.assertEqual((view["scope"], view["window"]), (self.fixture["scope"], "unstaffed"))
                linked = [trial.bundle(self.fixture, row["id"]) for row in view["follow"]]
                self.assertEqual([row["label"] for row in view["follow"]], [row["label"] for row in linked])
                direct = []
                if task == "route":
                    self.assertEqual(view["initial"]["text"], self.fixture["limitation"])
                    self.assertNotIn("citation", view["initial"])
                elif task == "decision":
                    direct = [view["initial"]]
                    self.assertEqual(direct, [trial.bundle(self.fixture, "discussion")])
                    self.assertIn("not guidance", direct[0]["label"])
                else:
                    self.assertIsNone(view["initial"])
                self.assertEqual(sorted(row["id"] for row in direct + linked), ["current", "discussion"])
                for row in direct + linked:
                    ref = row["citation"]
                    original = self.fixture["sources"][ref["source"]].encode()
                    self.assertEqual(original[ref["startByte"]:ref["endByte"]], row["text"].encode())
                    self.assertEqual(ref["sha256"], sha256(original).hexdigest())
        with self.assertRaisesRegex(ValueError, "unstaffed window"):
            trial.render({**self.fixture, "window": "staffed"}, "route")


if __name__ == "__main__":
    unittest.main()
