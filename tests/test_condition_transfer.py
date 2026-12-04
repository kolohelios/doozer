"""Transfer probe: fixed comparison proposals, unchanged linker, fresh source prose."""

from hashlib import sha256
import json
import unittest
from unittest.mock import patch

from scripts import condition_compile as compiler, condition_trial as trial


FROZEN = {
    "scripts/condition_context.py": "337d336ab71f6086c8c12bc6505af10109c1b49f0e89a0691f1486dfaf5deba1",
    "scripts/condition_compile.py": "8b1fe0adfcbf4f10f9da824d99b8e204d756d1275f84d6a687cc21fa73060301",
    "scripts/condition_trial.py": "487bed7f98ca8fc72f2693adbf79cea47875309a1dc9da5d37a4afee7f49fec7",
    "experiments/workbench/condition-comparison.cue": "1a48f99569f425ee47bb671bdf0c70bcfdeb37e2f3b1f607bd192bfa21fa075b",
}


def rule(route, text, phrase, op, n, *, effect="use", audience="visitor"):
    return {"route": route, "audience": audience, "effect": effect, "quote": text,
            "comparisons": [{"operator": op, "minutes": n, "phrase": phrase}]}


def block(item, early_route, late_route, cutoff):
    heading = f"The return instructions below are for visitor {item}s."
    before = f"more than {cutoff} minutes before closing"
    after = f"Once the clock reaches the {cutoff}-minute mark"
    early = f"If there are {before}, put the {item} in the {early_route}."
    late = f"{after}, hand it to the {late_route} instead; the {late_route} stays until closing itself."
    return " ".join((heading, early, late)), [rule(early_route, early, before, "gt", cutoff),
                                            rule(late_route, late, after, "le", cutoff)]


def cases():
    # The reader questions and the proposals are separate. Proposals here are
    # authored controls, not new results or evidence of extraction ability.
    signs, sign_rules = block("permit", "basket", "usher", 23)
    ban = "Keep permits out of the basket during that stretch."
    signs += " " + ban
    sign_rules.append(rule("basket", ban, "during that stretch", "le", 23, effect="do-not-use"))
    yield "new-cutoff", signs, sign_rules, 24, ("candidate-guidance", "basket"), "matches"
    yield "new-cutoff-exact", signs, sign_rules, 23, ("candidate-guidance", "usher"), "matches"
    yield "new-cutoff-closing", signs, sign_rules, 0, ("candidate-guidance", "usher"), "matches"

    paraphrased = signs.replace("The return instructions below are for visitor permits.",
                                "This section is only for people returning visitor permits.")
    yield "paraphrased-heading", paraphrased, sign_rules, 23, ("candidate-guidance", "usher"), "abstains"
    new_ban = "For the whole of that final window, don't put permits in the basket."
    paraphrased = signs.replace(ban, new_ban)
    new_rules = [*sign_rules[:-1], rule("basket", new_ban, "that final window", "le", 23, effect="do-not-use")]
    yield "paraphrased-reference", paraphrased, new_rules, 23, ("candidate-guidance", "usher"), "abstains"

    withdrawn = signs + " These instructions have been withdrawn."
    yield "withdrawn-block", withdrawn, sign_rules, 23, ("not-established-in-extraction", None), "abstains"
    yield "omitted-prohibition", signs, sign_rules[:-1], 23, ("candidate-guidance", "usher"), "abstains"
    # Ask about permits, not tokens. The reader has no item coordinate and
    # incorrectly treats the two object-scoped directions as a conflict.
    tokens, token_rules = block("token", "tray", "steward", 17)
    yield "permit-query-with-token-block", signs + " " + tokens, [*sign_rules, *token_rules], 24, ("candidate-guidance", "basket"), "wrong-view"


class ConditionTransferTests(unittest.TestCase):
    def test_linker_and_reader_are_frozen(self):
        for path, digest in FROZEN.items():
            with self.subTest(path=path):
                self.assertEqual(sha256((trial.wb.ROOT / path).read_bytes()).hexdigest(), digest)

    def test_exact_linker_transfer_and_safe_abstentions(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            for name, document, rules, minutes, expected, outcome in cases():
                with self.subTest(case=name):
                    inputs = {"audiences": ["visitor"], "routes": ["basket", "usher", "tray", "steward"],
                              "sources": {"notice": document}}
                    raw = json.dumps({"sources": {"notice": {"disposition": "rules", "rules": rules}}}).encode()
                    result = compiler.inspect("badges", inputs, raw, linked=True)
                    self.assertEqual(result["status"], "read-only-extraction-candidate", result.get("failure"))
                    view = trial.project(result["rows"], result["source_dispositions"], audience="visitor", minutes=minutes)
                    observed = (view["status"], view["candidate_route"])
                    classification = ("matches" if observed == expected else
                                      "abstains" if observed == ("unresolved-interpretation", None) else "wrong-view")
                    self.assertEqual(classification, outcome)
                    if name in {"new-cutoff-exact", "new-cutoff-closing"}:
                        self.assertEqual({(r["effect"], r["route"]) for r in view["rows"]},
                                         {("use", "usher"), ("do-not-use", "basket")})
                    if outcome == "matches":
                        self.assertFalse(result["issues"])
                        for row in result["rows"]:
                            for span in row["context_spans"].values():
                                self.assertEqual(document.encode()[span["startByte"]:span["endByte"]], span["quote"].encode())
                    if outcome == "wrong-view":
                        self.assertEqual(observed, ("contested", None))
                        self.assertEqual({r["route"] for r in view["rows"]}, {"basket", "tray"})
                    print(f"{name}: {classification} ({observed[0]}, {observed[1]})")
