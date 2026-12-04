import copy
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from scripts import condition_trial as trial, maintenance_call as call


def report_for(case):
    """Authored control, kept out of the extraction request."""
    data = trial.checkpoint(case)

    def rule(source, audience, route, first, last, effect="use"):
        return {"audience": audience, "route": route, "first": first, "last": last,
                "effect": effect, "quote": data["sources"][source]}

    if case == "lockers":
        entries = {"handbook": [rule("handbook", "unpaid", "kiosk", 16, None),
                                rule("handbook", "unpaid", "attendant", 0, 15),
                                rule("handbook", "unpaid", "kiosk", 0, 15, "do-not-use")],
                   "sign": [rule("sign", "unpaid", "kiosk", 16, None)]}
    else:
        entries = {"collection-guide": [rule("collection-guide", "walk-in", "intake-desk", 1, None),
                                        rule("collection-guide", "class", "loading-door", 0, 10)],
                   "class-note": [rule("class-note", "class", "reception", 10, 10)], "proposal": []}
    return {"sources": {key: {"disposition": "rules" if rows else "no-rule", "rules": rows} for key, rows in entries.items()}}


def inspect(case, report):
    return trial.inspect(case, trial.checkpoint(case), json.dumps(report).encode())


class ConditionTrialTests(unittest.TestCase):
    def test_structured_requests_change_only_the_transmitted_response_format(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            for case in trial.VERSIONS:
                original = call.check(call.prepare_condition(case))["operation"]["payload"]
                upgraded = call.check(call.prepare_condition(case, structured=True))["operation"]["payload"]
                self.assertEqual(original.pop("response_format"), {"type": "json_object"})
                fmt = upgraded.pop("response_format")
                self.assertEqual(original, upgraded)
                self.assertEqual(fmt["type"], "json_schema")
                self.assertIs(fmt["json_schema"]["strict"], True)
                schema = fmt["json_schema"]["schema"]
                self.assertEqual(schema["required"], ["sources"])
                sources = schema["properties"]["sources"]
                self.assertEqual(sources["required"], sorted(trial.checkpoint(case)["sources"]))
                for entry in sources["properties"].values():
                    rule = entry["properties"]["rules"]["items"]
                    self.assertEqual(set(rule["required"]), set(rule["properties"]))
                    self.assertEqual(rule["properties"]["last"]["type"], ["integer", "null"])
                    self.assertTrue(all(not target["additionalProperties"] for target in (schema, sources, entry, rule)))

    def test_structured_review_checks_closing_and_full_windows_without_repair(self):
        def check(case, value):
            return trial.inspect(case, trial.checkpoint(case), json.dumps(value).encode(), structured=True)

        lockers = report_for("lockers")
        self.assertEqual(check("lockers", lockers)["window_review"], [])
        lockers["sources"]["sign"]["rules"][0]["last"] = 1440
        result = check("lockers", lockers)
        self.assertTrue(all(task["matches_frozen_task"] for task in result["task_review"]["tasks"]))
        self.assertEqual(result["window_review"], [{"source": "sign", "audience": "unpaid", "effect": "use",
                                                    "route": "kiosk", "expected": [[16, None]], "observed": [[16, 1440]]}])
        kits = report_for("kits")
        walk_in, loading = kits["sources"]["collection-guide"]["rules"]
        kits["sources"]["collection-guide"]["rules"] = [walk_in, {**loading, "last": 9}, {**loading, "first": 10}]
        result = check("kits", kits)
        self.assertEqual(result["window_review"], [])
        self.assertTrue(result["closing_review"]["matches_frozen_task"])
        walk_in["first"] = 0
        result = check("kits", kits)
        self.assertTrue(all(task["matches_frozen_task"] for task in result["task_review"]["tasks"]))
        self.assertFalse(result["closing_review"]["matches_frozen_task"])
        self.assertEqual(result["window_review"][0]["observed"], [[0, None]])
        self.assertEqual(check("kits", kits["sources"])["status"], "rejected-extraction")

    def test_recorded_structured_pair_replays_format_success_and_reader_failures(self):
        archive = trial.DIR / "results/condition-extraction-structured-pair.json"
        result = json.loads(archive.read_text())
        self.assertEqual((result["calls"], result["known_cost_usd"], result["unknown_billing"]), (2, 0.006910, 0))
        self.assertFalse(result["canonical_acceptance"])
        for case, record in result["cases"].items():
            with self.subTest(case=case):
                self.assertEqual(record["attempts"], 1)
                raw = record["response_content"].encode()
                self.assertEqual(set(json.loads(raw)), {"sources"})
                replay = trial.inspect(case, trial.checkpoint(case), raw, structured=True)
                self.assertEqual(replay["status"], record["inspection_status"])
                self.assertEqual(replay["status"], "read-only-extraction-candidate")
                obs = record["observations"]
                self.assertEqual(replay["window_review"], obs["window_review"])
                self.assertTrue(replay["window_review"])
                self.assertEqual(replay["task_review"]["dispositions_match"], obs["source_dispositions_match"])
                for actual, saved in zip(replay["task_review"]["tasks"], obs["tasks"], strict=True):
                    self.assertEqual({key: actual[key] for key in saved}, saved)
                if case == "kits":
                    self.assertEqual({key: replay["closing_review"][key] for key in obs["closing_review"]},
                                     obs["closing_review"])
                    self.assertFalse(replay["closing_review"]["matches_frozen_task"])
                else:
                    self.assertEqual([task["minutes"] for task in obs["tasks"] if task["missing_quote_context"]], [15, 0])

    def test_recorded_pair_stays_rejected_and_wrapper_only_diagnostic_exposes_limits(self):
        archive = trial.DIR / "results/condition-extraction-pair.json"
        result = json.loads(archive.read_text())
        self.assertEqual((result["calls"], result["known_cost_usd"], result["unknown_billing"]), (2, 0.007438, 0))
        self.assertFalse(result["canonical_acceptance"])
        diagnostics = {}
        for case, record in result["cases"].items():
            raw = record["response_content"]
            replay = trial.inspect(case, trial.checkpoint(case), raw.encode())
            self.assertEqual(replay, record["inspection"])
            self.assertEqual(replay["status"], "rejected-extraction")
            self.assertNotIn("task_review", replay)
            diagnostics[case] = inspect(case, {"sources": json.loads(raw)})
        lockers = diagnostics["lockers"]
        self.assertEqual([t["matches_frozen_task"] for t in lockers["task_review"]["tasks"]], [True, False, False, True, True])
        self.assertEqual({r["last"] for r in lockers["rows"] if r["first"] == 16}, {1440})
        for task in lockers["task_review"]["tasks"][1:3]:
            self.assertEqual(task["missing_quote_context"], [["use", "attendant", "handbook"], ["do-not-use", "kiosk", "handbook"]])
        kits = diagnostics["kits"]
        self.assertTrue(all(task["matches_frozen_task"] for task in kits["task_review"]["tasks"]))
        extra = trial.project(kits["rows"], kits["source_dispositions"], audience="walk-in", minutes=0)
        self.assertEqual(extra["candidate_route"], "intake-desk")  # This is outside the frozen tasks.

    def test_hand_authored_controls_group_and_conflict_without_losing_byte_ranges(self):
        for case in trial.VERSIONS:
            with self.subTest(case=case):
                data = trial.checkpoint(case)
                result = inspect(case, report_for(case))
                self.assertEqual(result["semantic_judgment"], "not-evaluated")
                self.assertTrue(result["task_review"]["dispositions_match"])
                tasks = result["task_review"]["tasks"]
                self.assertTrue(all(t["matches_frozen_task"] for t in tasks))
                for row in result["rows"]:
                    original = data["sources"][row["source"]].encode()
                    self.assertEqual(original[row["startByte"]:row["endByte"]], row["quote"].encode())
                if case == "lockers":
                    group, = tasks[0]["rows"]
                    self.assertEqual({c["source"] for c in group["citations"]}, {"handbook", "sign"})
                else:
                    disputed = next(t for t in tasks if t["status"] == "contested")
                    self.assertIsNone(disputed["candidate_route"])
                    self.assertEqual({r["route"] for r in disputed["rows"]}, {"reception", "loading-door"})

    def test_literal_quotes_do_not_prove_semantics(self):
        case = "lockers"
        base = report_for(case)
        wrong_cutoff = copy.deepcopy(base)
        wrong_cutoff["sources"]["handbook"]["rules"][0]["first"] = 15
        dropped_prohibition = copy.deepcopy(base)
        dropped_prohibition["sources"]["handbook"]["rules"].pop()
        wrong_scope = copy.deepcopy(base)
        wrong_scope["sources"]["handbook"]["rules"][0]["audience"] = "paid"
        partial_quote = copy.deepcopy(base)
        partial_quote["sources"]["handbook"]["rules"][1]["quote"] = "return the key to the attendant instead."
        for proposal in (wrong_cutoff, dropped_prohibition, wrong_scope, partial_quote):
            result = inspect(case, proposal)
            self.assertEqual(result["status"], "read-only-extraction-candidate")
            self.assertFalse(all(t["matches_frozen_task"] for t in result["task_review"]["tasks"]))
        missing_conflict = report_for("kits")
        missing_conflict["sources"]["class-note"] = {"disposition": "no-rule", "rules": []}
        judged = inspect("kits", missing_conflict)["task_review"]
        self.assertFalse(judged["dispositions_match"])
        self.assertFalse(next(t for t in judged["tasks"] if t["audience"] == "class" and t["minutes"] == 10)["matches_frozen_task"])

    def test_gate_rejects_unknown_labels_nonliteral_quotes_and_inverted_window(self):
        for field, value in (("route", "other"), ("quote", "paraphrased"), ("last", 15), ("first", True)):
            with self.subTest(field=field):
                proposal = report_for("lockers")
                proposal["sources"]["sign"]["rules"][0][field] = value
                self.assertEqual(inspect("lockers", proposal)["status"], "rejected-extraction")
        omitted = report_for("lockers")
        del omitted["sources"]["sign"]
        self.assertEqual(inspect("lockers", omitted)["status"], "rejected-extraction")

    def test_project_withholds_unresolved_and_keeps_explicit_same_route_conflict(self):
        report = report_for("kits")
        report["sources"]["proposal"]["disposition"] = "unresolved"
        result = inspect("kits", report)
        task = next(t for t in result["task_review"]["tasks"] if t["audience"] == "class" and t["minutes"] == 9)
        self.assertEqual(task["status"], "unresolved-interpretation")
        proposal = report_for("lockers")
        row = copy.deepcopy(proposal["sources"]["handbook"]["rules"][2])
        row["route"] = "attendant"
        proposal["sources"]["handbook"]["rules"].append(row)
        task = inspect("lockers", proposal)["task_review"]["tasks"][1]
        self.assertEqual(task["status"], "contested")
        self.assertIsNone(task["candidate_route"])

    def test_preparation_and_mocked_call_keep_reference_answers_out_of_requests(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            reports = [call.prepare_condition(case) for case in trial.VERSIONS]
            a, b = (call.check(r) for r in reports)
            for case, frozen in zip(trial.VERSIONS, (a, b), strict=True):
                payload = frozen["operation"]["payload"]
                self.assertEqual(json.loads(payload["messages"][1]["content"]), trial.checkpoint(case))
                self.assertNotIn("matches_frozen_task", json.dumps(payload))
                self.assertNotIn("references", json.dumps(payload))
                self.assertEqual(frozen["limits"], {"budget_usd": 0.10, "max_calls": 1, "retries": 0})
            self.assertEqual(a["operation"]["payload"]["messages"][0], b["operation"]["payload"]["messages"][0])
            native = {"model": "openai/gpt-4.1", "choices": [{"finish_reason": "stop", "message": {
                "content": json.dumps(report_for("lockers"))}}], "usage": {"cost": 0.001, "prompt_tokens": 100, "completion_tokens": 100}}
            sender = Mock(return_value=native)
            report = call.prepare_condition("lockers", structured=True)
            with TemporaryDirectory() as directory, patch.dict("os.environ", {"OPENROUTER_API_KEY": "offline-test-token"}):
                with self.assertRaisesRegex(ValueError, "exact-hash"):
                    call.run(report, lambda: None, authorized_protocol_sha256="wrong", sender=sender, receipt_directory=directory)
                sender.assert_not_called()
                call.run(report, lambda: None, authorized_protocol_sha256=report["protocol"]["sha256"], sender=sender,
                         receipt_directory=directory)
            sender.assert_called_once()
            self.assertEqual(report["inspection"]["status"], "read-only-extraction-candidate")
            self.assertEqual(report["inspection"]["window_review"], [])
            self.assertFalse(report["canonical_acceptance"])
