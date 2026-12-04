import json
import unittest
from unittest.mock import patch

from scripts import condition_compile as compiler, condition_trial as trial, maintenance_call as call


def control(case):
    data = trial.checkpoint(case)
    rubric = json.loads(trial.EVIDENCE_RUBRIC.read_text())[case]
    sources = {key: {"disposition": value, "rules": []} for key, value in rubric["dispositions"].items()}
    comparisons = {
        "slot": [("gt", 30, "more than a half hour before closing")],
        "placard": [("ge", 31, "closing is still at least thirty-one whole minutes away")],
        "host": [("le", 30, "Once the clock reaches the half-hour mark"), ("ge", 0, "until closing itself")],
        "cart": [("gt", 0, "hasn't closed yet")],
        "counter": [("le", 12, "twelve minutes or fewer left"), ("ge", 0, "including closing time")],
        "shelf": [("eq", 12, "exactly a dozen minutes left")],
    }
    for ref in rubric["rules"]:
        source = ref["source"]
        role = "placard" if source == "placard" else "host" if ref["effect"] == "do-not-use" else ref["route"]
        sources[source]["rules"].append({**{key: ref[key] for key in ("audience", "effect", "route")},
                                         "quote": data["sources"][source],
                                         "comparisons": [{"operator": op, "minutes": amount, "phrase": phrase}
                                                         for op, amount, phrase in comparisons[role]]})
    return {"sources": sources}


def inspect(case, value):
    return compiler.inspect(case, trial.checkpoint(case), json.dumps(value).encode())


class ConditionCompileTests(unittest.TestCase):
    def test_operator_arithmetic_is_order_independent_and_preserves_open_ends(self):
        for terms, expected in (([("le", 30), ("ge", 0)], (0, 30)), ([("gt", 0)], (1, None)),
                                ([("gt", 30)], (31, None)), ([("lt", 30)], (0, 29)), ([("eq", 12)], (12, 12))):
            self.assertEqual(compiler.bounds(terms), expected)
            self.assertEqual(compiler.bounds(reversed(terms)), expected)
        for terms in ([("lt", 0)], [("gt", 1440)], [("gt", 30), ("le", 30)], [("ge", True)]):
            with self.assertRaises(ValueError):
                compiler.bounds(terms)

    def test_original_rubrics_accept_compiled_authored_controls(self):
        for case in trial.EVIDENCE_CASES:
            with self.subTest(case=case):
                result = inspect(case, control(case))
                self.assertEqual(result["issues"], [])
                review = result["task_review"]
                self.assertEqual(review["window_review"], [])
                self.assertTrue(review["dispositions_match"])
                self.assertTrue(all(q["matches_frozen_task"] for q in review["questions"]))
                self.assertTrue(all(not row["missing_evidence_fields"] for row in review["evidence_checks"]))
                for row in result["rows"]:
                    text = trial.checkpoint(case)["sources"][row["source"]].encode()
                    for span in row["comparison_spans"]:
                        self.assertEqual(text[span["startByte"]:span["endByte"]], span["quote"].encode())

    def test_wrong_operator_and_irrelevant_literal_span_withhold(self):
        for replacement in ({"operator": "ge", "minutes": 0, "phrase": "hasn't closed yet"},
                            {"operator": "gt", "minutes": 0, "phrase": "Members"}):
            value = control("trays")
            value["sources"]["guide"]["rules"][0]["comparisons"] = [replacement]
            result = inspect("trays", value)
            issue, = result["issues"]
            self.assertEqual(issue["reasons"], ["comparison-not-supported-by-recognized-span"])
            self.assertFalse(any(row["route"] == "cart" for row in result["rows"]))
            self.assertEqual(result["source_dispositions"]["guide"], "unresolved")
            self.assertIsNone(trial.project(result["rows"], result["source_dispositions"], audience="member", minutes=1)["candidate_route"])

    def test_quote_must_cover_comparison_and_output_cannot_supply_bounds(self):
        value = control("trays")
        rule = value["sources"]["guide"]["rules"][0]
        rule["quote"] = "Members can leave trays on the cart"
        self.assertTrue(inspect("trays", value)["issues"])
        rule["first"] = 0
        self.assertEqual(inspect("trays", value)["status"], "rejected-extraction")
        self.assertIsNone(compiler.parse_phrase("not exactly 7 minutes left"))

    def test_recorded_pair_replays_withholding_without_repair(self):
        archive = trial.DIR / "results/condition-compilation-pair.json"
        frozen = json.loads(archive.read_text())
        self.assertEqual((frozen["calls"], frozen["known_cost_usd"], frozen["unknown_billing"]), (2, 0.006730, 0))
        self.assertFalse(frozen["canonical_acceptance"])
        for case, record in frozen["cases"].items():
            with self.subTest(case=case):
                self.assertEqual(record["attempts"], 1)
                result = compiler.inspect(case, trial.checkpoint(case), record["response_content"].encode())
                obs = record["observations"]
                for key in ("status", "source_dispositions", "issues"):
                    self.assertEqual(result[key], obs[key])
                review = result["task_review"]
                for key in ("dispositions_match", "window_review", "evidence_checks"):
                    self.assertEqual(review[key], obs[key])
                for actual, expected in zip(review["questions"], obs["questions"], strict=True):
                    self.assertEqual({key: actual[key] for key in expected}, expected)
                    self.assertIsNone(actual["candidate_route"])
                    self.assertEqual(actual["status"], "unresolved-interpretation")
                if case == "trays":
                    cart, = [issue for issue in result["issues"] if issue["rule"]["route"] == "cart"]
                    term, = cart["rule"]["comparisons"]
                    self.assertEqual((term["operator"], term["minutes"]), ("gt", 0))
                else:
                    self.assertEqual(review["evidence_checks"][0]["missing_evidence_fields"], ["audience"])

    def test_contextual_replay_recovers_trays_but_does_not_guess_badge_context(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            results = compiler.replay()
        for case, variants in results.items():
            self.assertTrue(all(q["status"] == "unresolved-interpretation" for q in variants["original"]["task_review"]["questions"]))
            current = variants["contextual"]
            if case == "trays":
                self.assertEqual(current["issues"], [])
                self.assertEqual(current["task_review"]["window_review"], [])
                self.assertTrue(all(q["matches_frozen_task"] for q in current["task_review"]["questions"]))
                self.assertEqual([(r["route"], r["first"], r["last"]) for r in current["rows"]],
                                 [("cart", 1, None), ("counter", 0, 12), ("shelf", 12, 12)])
                conflict = next(q for q in current["task_review"]["questions"] if q["status"] == "contested")
                self.assertEqual({row["route"] for row in conflict["rows"]}, {"counter", "shelf"})
                self.assertTrue(all(cite["comparison_spans"] for row in conflict["rows"] for cite in row["citations"]))
            else:
                self.assertEqual(current["source_dispositions"], {"leaflet": "unresolved", "placard": "rules"})
                self.assertEqual([(r["source"], r["first"], r["last"]) for r in current["rows"]], [("placard", 31, None)])
                self.assertTrue(all(q["status"] == "unresolved-interpretation" for q in current["task_review"]["questions"]))

    def test_contextual_check_accepts_new_controlled_sentences_but_not_clipped_or_negated_ones(self):
        base = "Visitors should use the counter more than 8 minutes before closing."
        phrase = "more than 8 minutes before closing"
        for document, quote, audience, route, operator in (
            (base, base, "visitor", "counter", "gt"),
            (base, base[:-1], "visitor", "counter", "gt"),
            (base + " That instruction is no longer in force.", base, "visitor", "counter", "gt"),
            ("This is a rejected example: " + base, base, "visitor", "counter", "gt"),
            (base.replace("should use", "should not use"), phrase, "visitor", "counter", "gt"),
            (base.replace("closing.", "closing unless the desk is shut."), phrase, "visitor", "counter", "gt"),
            (base, base, "member", "counter", "gt"),
            (base, base, "visitor", "cart", "gt"),
            (base, base, "visitor", "counter", "ge"),
        ):
            with self.subTest(document=document, quote=quote, audience=audience, route=route, operator=operator):
                value = {"sources": {"guide": document}, "audiences": ["visitor", "member"], "routes": ["counter", "cart"]}
                rule = {"audience": audience, "route": route, "effect": "use", "quote": quote,
                        "comparisons": [{"operator": operator, "minutes": 8, "phrase": phrase}]}
                raw = json.dumps({"sources": {"guide": {"disposition": "rules", "rules": [rule]}}}).encode()
                result = compiler.inspect("trays", value, raw, contextual=True)
                if (document, quote, audience, route, operator) == (base, base, "visitor", "counter", "gt"):
                    row, = result["rows"]
                    self.assertEqual((row["first"], row["last"]), (9, None))
                else:
                    self.assertEqual(result["source_dispositions"], {"guide": "unresolved"})
                    self.assertEqual(result["rows"], [])

    def test_contextual_check_withholds_on_omission_and_unverified_no_rule(self):
        value = trial.checkpoint("trays")
        raw = control("trays")
        # Move the controls to the accepted contexts before deleting a recognized rule.
        raw["sources"]["guide"]["rules"].pop(1)
        result = compiler.inspect("trays", value, json.dumps(raw).encode(), contextual=True)
        self.assertEqual(result["issues"][0]["reasons"], ["recognized-sentence-not-extracted"])
        self.assertEqual(result["source_dispositions"]["guide"], "unresolved")
        value["sources"]["proposal"] = "That instruction was dropped, except when the desk is closed."
        result = compiler.inspect("trays", value, json.dumps(raw).encode(), contextual=True)
        self.assertEqual(result["issues"][-1]["reasons"], ["no-rule-disposition-not-verified"])
        self.assertEqual(result["source_dispositions"]["proposal"], "unresolved")

    def test_prepared_payload_reuses_prose_without_sending_reader_answers(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            for case in trial.EVIDENCE_CASES:
                current = call.check(call.prepare_compilation(f"{case}-compile"))
                previous = call.check(call.prepare_evidence(f"{case}-quote"))
                self.assertEqual(current["limits"], previous["limits"])
                payload = current["operation"]["payload"]
                old = previous["operation"]["payload"]
                self.assertEqual(payload["messages"][1], old["messages"][1])
                self.assertEqual({k: v for k, v in payload.items() if k not in {"messages", "response_format"}},
                                 {k: v for k, v in old.items() if k not in {"messages", "response_format"}})
                self.assertNotIn("window_review", json.dumps(payload))
                schema = payload["response_format"]["json_schema"]
                self.assertTrue(schema["strict"])
                for source in schema["schema"]["properties"]["sources"]["properties"].values():
                    fields = source["properties"]["rules"]["items"]["properties"]
                    self.assertIn("comparisons", fields)
                    self.assertNotIn("first", fields)
                    self.assertNotIn("last", fields)
