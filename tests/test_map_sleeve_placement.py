from hashlib import sha256
import json
import unittest

from scripts import map_sleeve_placement as trial


class MapSleevePlacementTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(trial.FIXTURE.read_bytes())

    def test_layout_changes_order_without_changing_labels_or_citations(self):
        current, discussion = (trial.render(self.fixture, key) for key in trial.LAYOUTS)
        for first, alternate in ((current, discussion), (discussion, current)):
            followed = trial.bundle(self.fixture, first['follow']['id'])
            self.assertEqual(followed, alternate['initial'])
            self.assertEqual(first['follow']['label'], followed['label'])
            self.assertEqual(first['scope'], alternate['scope'])
            cite = first['initial']['citation']
            raw = self.fixture['sources'][cite['source']].encode()
            self.assertEqual(sha256(raw).hexdigest(), cite['sha256'])
            self.assertEqual(raw[cite['startByte']:cite['endByte']].decode(), first['initial']['text'])
        self.assertIn('green corner', current['initial']['text'])
        self.assertEqual(discussion['initial']['label'], 'Pending discussion — not guidance')

    def test_only_question_changes_between_requests(self):
        options, contexts = [], []
        for arm in ('a', 'b'):
            body = json.loads(trial.preview(self.fixture, arm))
            prompt = body.pop('prompt')
            payload = prompt.split('<|im_start|>user\n', 1)[1].removesuffix('<|im_end|>\n<|im_start|>assistant\n')
            context = json.loads(payload)
            self.assertEqual(set(context), {'scope', 'bundles', 'placements', 'question'})
            self.assertEqual(context.pop('question'), self.fixture['questions'][arm])
            self.assertEqual(body['json_schema']['properties']['placement']['enum'], list(trial.LAYOUTS))
            self.assertFalse(body['json_schema']['additionalProperties'])
            self.assertEqual(body['n_predict'], 96)
            options.append(body)
            contexts.append(context)
        self.assertEqual(options[0], options[1])
        self.assertEqual(contexts[0], contexts[1])
