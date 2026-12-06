import itertools
import json
import unittest
from hashlib import sha256

from scripts import pickup_reader


class PickupReaderTests(unittest.TestCase):
    def setUp(self):
        self.raw = pickup_reader.FIXTURE.read_bytes()
        self.fixture = json.loads(self.raw)
        self.sources = {row['id']: row['text'].encode() for row in self.fixture['sources']}

    def test_review_stages_only_route_supported_branches(self):
        axes = self.fixture['axes']
        for values in itertools.product(*axes.values()):
            q = dict(zip(axes, values, strict=True))
            eligible = ((q['location'] == 'library' and q['token'] == 'printed') or
                        (q['location'] == 'mobile' and q['token'] == 'handwritten' and q['endorsement'] == 'lead-signed'))
            for stage in pickup_reader.STAGES:
                with self.subTest(stage=stage, query=q):
                    result = pickup_reader.project(q, stage=stage)
                    branch, = result['branches']
                    self.assertFalse(result['conditional'] or result['canonical_acceptance'])
                    self.assertEqual(branch['when'], q)
                    if stage == 'unreviewed' or (stage == 'notice' and q['phase'] == 'after-chime'):
                        self.assertEqual(branch['status'], 'unresolved')
                        self.assertNotIn('destination', branch)
                    else:
                        self.assertEqual(branch['status'], 'routed')
                        expected = 'reserve shelf' if q['phase'] == 'after-chime' and eligible else 'service counter'
                        self.assertEqual(branch['destination'], expected)
                    self.assertTrue(branch['evidence'])
                    for ref in branch['evidence']:
                        body = self.sources[ref['source']]
                        self.assertEqual(ref['source_sha256'], sha256(body).hexdigest())
                        self.assertEqual(body[ref['start_byte']:ref['end_byte']], ref['quote'].encode())

    def test_unknown_phase_preserves_resolved_and_unresolved_branches(self):
        result = pickup_reader.project({'location': 'mobile', 'token': 'handwritten', 'endorsement': 'lead-signed'}, stage='notice')
        phases = {b['when']['phase']: b for b in result['branches']}
        self.assertTrue(result['conditional'])
        self.assertEqual(phases['before-chime']['destination'], 'service counter')
        self.assertNotIn('destination', phases['after-chime'])
        self.assertEqual(phases['after-chime']['reason'], 'classification-not-reviewed')
        self.assertEqual({r['source'] for r in phases['after-chime']['evidence']}, {'pickup-key', 'route-notice'})

    def test_unknown_endorsement_keeps_distinct_after_chime_routes(self):
        result = pickup_reader.project({'location': 'mobile', 'token': 'handwritten', 'phase': 'after-chime'}, stage='both')
        self.assertTrue(result['conditional'])
        self.assertEqual({b['when']['endorsement']: b['destination'] for b in result['branches']},
                         {'lead-signed': 'reserve shelf', 'not-lead-signed': 'service counter'})

    def test_unknown_axis_value_and_changed_fixture_cannot_use_review(self):
        with self.assertRaisesRegex(ValueError, 'fixture changed'):
            pickup_reader._project(self.raw + b'\n', {}, stage='both')
        with self.assertRaises(ValueError):
            pickup_reader.project({'phase': 'any'}, stage='notice')
