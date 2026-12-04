import json
import unittest
from unittest.mock import patch

from scripts import condition_trial as trial, maintenance_call as call


class ConditionEvidenceTests(unittest.TestCase):
    def control(self, case, *, fields):
        data = trial.checkpoint(case)
        rubric = json.loads(trial.EVIDENCE_RUBRIC.read_text())[case]
        sources = {key: {"disposition": value, "rules": []} for key, value in rubric["dispositions"].items()}
        for ref in rubric["rules"]:
            source = ref["source"]
            row = {k: ref[k] for k in ("audience", "route", "effect", "first", "last")}
            row["quote"] = data["sources"][source]
            if fields:
                row["support"] = {key: ref["markers"].get(key) for key in ("audience", "first", "last")}
            sources[source]["rules"].append(row)
        return {"sources": sources}

    def examine(self, case, value, *, fields):
        return trial.inspect(case, trial.checkpoint(case), json.dumps(value).encode(), fields=fields)

    def test_both_arms_preserve_grouping_prohibition_and_contest(self):
        for case in trial.EVIDENCE_CASES:
            for fields in (False, True):
                with self.subTest(case=case, fields=fields):
                    result = self.examine(case, self.control(case, fields=fields), fields=fields)
                    self.assertEqual(result["status"], "read-only-extraction-candidate")
                    review = result["task_review"]
                    self.assertTrue(review["dispositions_match"])
                    self.assertEqual(review["window_review"], [])
                    self.assertTrue(all(q["matches_frozen_task"] for q in review["questions"]))
                    self.assertTrue(all(r["known_rule"] and not r["missing_evidence_fields"] for r in review["evidence_checks"]))
                    if case == "badges":
                        slot, = review["questions"][0]["rows"]
                        self.assertEqual({c["source"] for c in slot["citations"]}, {"leaflet", "placard"})
                        self.assertEqual({r["effect"] for r in review["questions"][1]["rows"]}, {"use", "do-not-use"})
                    if fields:
                        for row in result["rows"]:
                            text = trial.checkpoint(case)["sources"][row["source"]].encode()
                            for span in row["support"].values():
                                if span:
                                    self.assertEqual(text[span["startByte"]:span["endByte"]], span["quote"].encode())

    def test_literal_support_can_be_wrong_and_finite_bound_requires_support(self):
        value = self.control("badges", fields=True)
        early, late, _ = value["sources"]["leaflet"]["rules"]
        late["support"]["audience"] = "Staff badges aren't covered here."
        early["last"] = 1440
        self.assertEqual(self.examine("badges", value, fields=True)["status"], "rejected-extraction")
        early["support"]["last"] = "more than a half hour"
        report = self.examine("badges", value, fields=True)
        self.assertEqual(report["status"], "read-only-extraction-candidate")
        review = report["task_review"]
        self.assertTrue(review["window_review"])
        self.assertIn("audience", next(r for r in review["evidence_checks"] if r["route"] == "host")["missing_evidence_fields"])
        late["support"]["audience"] = "No such text."
        self.assertEqual(self.examine("badges", value, fields=True)["status"], "rejected-extraction")

    def test_recorded_arms_reproduce_rejections_and_semantic_differences(self):
        archive = trial.DIR / "results/condition-evidence-pair.json"
        frozen = json.loads(archive.read_text())
        self.assertEqual((frozen["calls"], frozen["known_cost_usd"], frozen["unknown_billing"]), (4, 0.016, 0))
        self.assertFalse(frozen["canonical_acceptance"])
        for name, saved in frozen["cases"].items():
            with self.subTest(name=name):
                case, arm = name.rsplit("-", 1)
                observed = saved["observations"]
                raw = saved["response_content"]
                result = trial.inspect(case, trial.checkpoint(case), raw.encode(), fields=arm == "fields")
                self.assertEqual(result["status"], observed["status"])
                if case == "badges":
                    self.assertEqual(result["failure"], observed["failure"])
                    self.assertNotIn("task_review", result)
                    self.assertEqual({(r["first"], r["last"]) for r in observed["inverted_windows"]}, {(30, 0)})
                    continue
                review = result["task_review"]
                for key in ("dispositions_match", "window_review", "evidence_checks"):
                    self.assertEqual(review[key], observed[key])
                for actual, expected in zip(review["questions"], observed["questions"], strict=True):
                    self.assertEqual({key: actual[key] for key in expected}, expected)
                failures = {(q["audience"], q["minutes"]) for q in review["questions"] if not q["matches_frozen_task"]}
                self.assertEqual(failures, {("member", 0)} if arm == "fields" else {("member", 0), ("guest", 13)})

    def test_exact_prepared_arms_share_sources_and_keep_rubric_private(self):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            for case in trial.EVIDENCE_CASES:
                a, b = (call.check(call.prepare_evidence(f"{case}-{arm}")) for arm in ("quote", "fields"))
                self.assertEqual(a["limits"], {"budget_usd": 0.10, "max_calls": 1, "retries": 0})
                self.assertEqual(a["limits"], b["limits"])
                for arm, frozen in (("quote", a), ("fields", b)):
                    payload = frozen["operation"]["payload"]
                    self.assertEqual(json.loads(payload["messages"][1]["content"]), trial.checkpoint(case))
                    self.assertNotIn("missing_evidence_fields", json.dumps(payload))
                    self.assertIn(str(trial.EVIDENCE_RUBRIC.relative_to(trial.wb.ROOT)), frozen["implementation_sha256"])
                    self.assertTrue(payload["provider"]["require_parameters"])
                    self.assertFalse(payload["provider"]["allow_fallbacks"])
                    schema = payload["response_format"]["json_schema"]
                    self.assertTrue(schema["strict"])
                    entries = schema["schema"]["properties"]["sources"]["properties"]
                    for entry in entries.values():
                        required = entry["properties"]["rules"]["items"]["required"]
                        self.assertEqual("support" in required, arm == "fields")
                self.assertEqual(a["checkpoint"], b["checkpoint"])
