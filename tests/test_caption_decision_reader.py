import copy
import json
import unittest

from scripts import caption_decision_preview as trial, caption_decision_reader as reader


def baseline(arm):
    _, raw = trial.preview(json.loads(trial.FIXTURE.read_bytes()), arm)
    return json.loads(raw)


class CaptionDecisionReaderTests(unittest.TestCase):
    def test_approved_and_undecided_routes_differ_only_where_the_proposal_applies(self):
        contexts = {arm: baseline(arm) for arm in ('a', 'b')}
        a, b = (reader.card(contexts[arm], arm) for arm in ('a', 'b'))
        self.assertEqual((a['decision_status'], b['decision_status']), ('approved', 'undecided'))
        self.assertEqual(a['routes'], {'preview_square': 'proof drawer', 'preview_no_square': 'layout counter',
                                       'outside_preview': 'layout counter',
                                       'preview_unreadable': {'if_square_punch': 'proof drawer', 'if_no_square_punch': 'layout counter'}})
        self.assertEqual(b['routes'], {'preview_square': 'layout counter', 'preview_no_square': 'layout counter',
                                       'outside_preview': 'layout counter', 'preview_unreadable': {'route': 'layout counter'}})
        for arm, card in (('a', a), ('b', b)):
            self.assertEqual(card['citations'], [{'source': row['id'], 'quote': row['text']} for row in contexts[arm]['sources']])
            self.assertEqual(card['scope'], 'Completed Cedar Gallery caption slips only.')

    def test_missing_or_unreviewed_reply_never_activates_the_exception(self):
        missing = baseline('a')
        missing['sources'].pop()
        wrong_target, wrong_role, late = (baseline('a') for _ in range(3))
        wrong_target['sources'][-1]['replyTo'] = 'older-proposal'
        wrong_role['sources'][-1]['role'] = 'visitor'
        late['sources'][-1]['availableAt'] = '2026-02-06T16:00:01Z'
        for context, expected in ((missing, 'missing-reply'), (baseline('b'), 'unreviewed-reply'),
                                  (wrong_target, 'unreviewed-reply'), (wrong_role, 'unreviewed-reply'),
                                  (late, 'unreviewed-reply')):
            with self.subTest(status=expected, sources=context['sources']):
                original = copy.deepcopy(context)
                result = reader.card(context, 'a')
                self.assertEqual(result['decision_status'], expected)
                self.assertEqual(result['routes'], {'preview_square': None, 'preview_no_square': 'layout counter',
                                                    'outside_preview': 'layout counter',
                                                    'preview_unreadable': {'if_square_punch': None, 'if_no_square_punch': 'layout counter'}})
                self.assertEqual([row['source'] for row in result['citations']], ['layout-guide', 'preview-proposal'])
                self.assertEqual(context, original)
        self.assertEqual(reader.card(baseline('a'), 'b')['decision_status'], 'unreviewed-reply')

    def test_review_cannot_transfer_to_changed_proposal_or_cutoff(self):
        changed_proposal = baseline('a')
        changed_proposal['sources'][1]['text'] += ' Also apply this on Sunday.'
        moved_cutoff = {**baseline('a'), 'cutoff': '2026-02-06T15:00:00Z'}
        for context in (changed_proposal, moved_cutoff):
            with self.assertRaisesRegex(ValueError, 'guide, proposal, or cutoff does not match'):
                reader.card(context, 'a')
