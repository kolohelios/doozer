"""Transfer the reviewed join to a different class, domain, and destination."""

from copy import deepcopy
from hashlib import sha256
import unittest

from scripts import reviewed_scope_join


class ReviewedScopeJoinTests(unittest.TestCase):
    def setUp(self):
        self.axes = {"branch": ["east", "west"], "shift": ["morning", "evening"],
                     "clip": ["plain", "striped"]}
        self.sources = {
            "sort-key": "At East all labeled bundles are review copies; at West only striped bundles count.",
            "notice": "During the morning shift at East, put review copies in the visitor tray.",
        }
        refs = {key: {"source": key, "quote": text, "source_sha256": sha256(text.encode()).hexdigest()}
                for key, text in self.sources.items()}
        self.classification = {"class": "review-copy", "rows": [{"branch": ["east"]},
                              {"branch": ["west"], "clip": ["striped"]}], "witnesses": [refs["sort-key"]]}
        self.notice = {"class": "review-copy", "scope": {"branch": ["east"], "shift": ["morning"]},
                       "destination": "visitor tray", "witnesses": [refs["notice"]]}
        self.proposal = {"action": "exception", "scope": {"branch": "east", "shift": "morning", "clip": "any"},
                         "destination": "visitor tray",
                         "citations": [{"source": k, "quote": v} for k, v in self.sources.items()]}

    def check(self, proposal=None, sources=None, notice=None):
        return reviewed_scope_join.review(self.axes, self.sources if sources is None else sources,
                                          self.classification, self.notice if notice is None else notice,
                                          self.proposal if proposal is None else proposal)

    def test_transfer_accepts_justified_wildcard(self):
        result = self.check()
        self.assertEqual(result["status"], "matches-reviewed-join")
        self.assertFalse(result["canonical_acceptance"])
        self.assertEqual(result["reviewed_cases"], [{**self.proposal["scope"], "clip": clip}
                                                   for clip in self.axes["clip"]])

    def test_exact_quotes_do_not_excuse_widening_or_narrowing(self):
        for axis, value, field in (("branch", "any", "outside_reviewed_scope"), ("clip", "striped", "missed_cases")):
            with self.subTest(axis=axis):
                changed = deepcopy(self.proposal)
                changed["scope"][axis] = value
                result = self.check(changed)
                self.assertEqual(result["status"], "exception-rejected")
                self.assertTrue(result[field])
                self.assertEqual(result["missing_support"], [])

    def test_preserved_quote_in_new_source_is_not_the_reviewed_fact(self):
        sources = {**self.sources, "sort-key": self.sources["sort-key"] + " This convention has been withdrawn."}
        result = self.check(sources=sources)
        self.assertEqual(result["status"], "source-binding-mismatch")
        self.assertNotIn("reviewed_cases", result)

    def test_unresolved_class_does_not_emit_an_exception(self):
        result = self.check(notice={**self.notice, "class": "approved-copy"})
        self.assertEqual(result["status"], "unresolved-reviewed-join")
        self.assertNotIn("reviewed_cases", result)
