import json
import unittest
from unittest.mock import patch

from scripts import condition_compile as compiler, condition_trial as trial


HEADING = "The return instructions below are for guest tokens."
EARLY = "If there are more than 18 minutes before closing, put the token in the bin."
LATE = "Once the clock reaches the 18-minute mark, hand it to the clerk instead; the clerk stays until closing itself."
PROHIBITION = "Keep tokens out of the bin during that stretch."
SECOND_HEADING = "The return instructions below are for member tokens."
SECOND_EARLY = "If there are more than 7 minutes before closing, put the token in the tray."
SECOND_LATE = "Once the clock reaches the 7-minute mark, hand it to the steward instead; the steward stays until closing itself."


def rule(audience, route, effect, quote, op, minutes, phrase):
    return {"audience": audience, "route": route, "effect": effect, "quote": quote,
            "comparisons": [{"operator": op, "minutes": minutes, "phrase": phrase}]}


def report(document, rules):
    data = {"audiences": ["guest", "member"], "routes": ["bin", "clerk", "tray", "steward"],
            "sources": {"guide": document}}
    raw = json.dumps({"sources": {"guide": {"disposition": "rules", "rules": rules}}}).encode()
    return compiler.inspect("badges", data, raw, linked=True)


def ruleset():
    return [rule("guest", "bin", "use", EARLY, "gt", 18, "more than 18 minutes before closing"),
            rule("guest", "clerk", "use", LATE, "le", 18, "Once the clock reaches the 18-minute mark"),
            rule("guest", "bin", "do-not-use", PROHIBITION, "le", 18, "during that stretch")]


class ConditionLinksTests(unittest.TestCase):
    def test_saved_replay_recovers_badges_with_separate_literal_context(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            replay = compiler.replay()
        self.assertEqual(replay["trays"]["linked"], replay["trays"]["contextual"])
        result = replay["badges"]["linked"]
        self.assertEqual(result["issues"], [])
        review = result["task_review"]
        self.assertTrue(review["dispositions_match"])
        self.assertEqual(review["window_review"], [])
        self.assertTrue(all(q["matches_frozen_task"] for q in review["questions"]))
        self.assertTrue(all(not r["missing_evidence_fields"] for r in review["evidence_checks"]))
        leaflet = trial.checkpoint("badges")["sources"]["leaflet"].encode()
        early = next(row for row in result["rows"] if row["source"] == "leaflet" and row["first"] == 31)
        self.assertNotIn("visitor", early["quote"])
        self.assertIn("for visitor badges", early["context_spans"]["audience-heading"]["quote"])
        prohibition = next(row for row in result["rows"] if row["effect"] == "do-not-use")
        self.assertEqual(set(prohibition["context_spans"]), {"audience-heading", "closing-clock", "window-antecedent"})
        for row in result["rows"]:
            for span in row.get("context_spans", {}).values():
                self.assertEqual(leaflet[span["startByte"]:span["endByte"]], span["quote"].encode())

    def test_fresh_tokens_keep_two_scopes_and_exact_boundaries(self):
        document = " ".join((HEADING, EARLY, LATE, PROHIBITION, SECOND_HEADING, SECOND_EARLY, SECOND_LATE))
        rules = ruleset() + [rule("member", "tray", "use", SECOND_EARLY, "gt", 7, "more than 7 minutes before closing"),
                             rule("member", "steward", "use", SECOND_LATE, "le", 7, "Once the clock reaches the 7-minute mark")]
        result = report(document, rules)
        self.assertEqual(result["issues"], [])
        for audience, minute, expected in (("guest", 19, "bin"), ("guest", 18, "clerk"), ("guest", 0, "clerk"),
                                            ("member", 8, "tray"), ("member", 7, "steward")):
            view = trial.project(result["rows"], result["source_dispositions"], audience=audience, minutes=minute)
            self.assertEqual(view["candidate_route"], expected)
        minutes = trial.project(result["rows"], result["source_dispositions"], audience="guest", minutes=18)
        self.assertEqual({(row["effect"], row["route"]) for row in minutes["rows"]}, {("use", "clerk"), ("do-not-use", "bin")})
        member = next(row for row in result["rows"] if row["route"] == "steward")
        self.assertEqual(member["context_spans"]["audience-heading"]["quote"], SECOND_HEADING)

    def test_shifted_or_ambiguous_references_abstain(self):
        for intervening in (SECOND_HEADING, " ".join((SECOND_HEADING, SECOND_EARLY, SECOND_LATE)),
                            "Another stretch may apply after the desk shuts.",
                            "Members can use the tray before closing."):
            rules = ruleset()
            document = " ".join((HEADING, EARLY, LATE, intervening, PROHIBITION))
            with self.subTest(intervening=intervening):
                result = report(document, rules)
                self.assertEqual(result["source_dispositions"], {"guide": "unresolved"})
                self.assertEqual(result["rows"], [])
        rules = ruleset()
        document = " ".join((HEADING, EARLY, LATE, PROHIBITION))
        for key, wrong in (("audience", "member"), ("route", "tray"), ("effect", "use")):
            with self.subTest(key=key):
                result = report(document, [*rules[:2], {**rules[2], key: wrong}])
                self.assertEqual(result["source_dispositions"], {"guide": "unresolved"})
                self.assertEqual(len(result["rows"]), 2)
        omitted = report(document, rules[:2])
        self.assertEqual(omitted["issues"][0]["reasons"], ["recognized-sentence-not-extracted"])

    def test_disagreement_about_clock_and_explicit_exclusion_withhold(self):
        changed = LATE.replace("18-minute", "19-minute")
        rules = ruleset()
        rules[1] = rule("guest", "clerk", "use", changed, "le", 19, "Once the clock reaches the 19-minute mark")
        result = report(" ".join((HEADING, EARLY, changed, PROHIBITION)), rules)
        self.assertEqual(result["source_dispositions"], {"guide": "unresolved"})
        self.assertEqual(result["rows"], [])
        result = report(" ".join((HEADING, EARLY, LATE, PROHIBITION, "Guest tokens aren't covered here.")), ruleset())
        self.assertEqual(result["source_dispositions"], {"guide": "unresolved"})
        self.assertEqual(result["rows"], [])
