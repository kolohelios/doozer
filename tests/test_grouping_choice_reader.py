import json
import unittest

from scripts import grouping_choice as trial, grouping_choice_reader as reader


class GroupingChoiceReaderTests(unittest.TestCase):
    def setUp(self):
        self.raw = trial.FIXTURE.read_bytes()
        self.fixture = json.loads(self.raw)

    def test_explicit_single_tasks_select_the_original_layouts(self):
        for task, action in (("routes", "group-reviewed"), ("wording", "leave-unchanged")):
            with self.subTest(task=task):
                result = reader.view(self.raw, [task], limit=2)
                self.assertEqual((result["status"], result["action"]), ("fits", action))
                self.assertEqual(result["view"], trial.render(self.fixture, action))

    def test_combined_task_cannot_fit_but_neither_link_is_missing_evidence(self):
        result = reader.view(self.raw, ["wording", "routes"], limit=2)
        self.assertEqual((result["status"], result["minimum_rows_in_this_fixture"]), ("does-not-fit", 3))
        self.assertIsNone(result["action"])
        self.assertIsNone(result["view"])
        for action, key in (("leave-unchanged", "exception"), ("group-reviewed", "notice")):
            with self.subTest(action=action):
                alternative = result["alternatives"][action]
                self.assertEqual(alternative["required_but_linked"],
                                 [{"id": key, "label": self.fixture["bundles"][key]["label"]}])
                self.assertEqual(set(alternative["visible_ids"]) | {key}, set(result["required_originals"]))

    def test_explicit_expansion_shows_all_three_exact_originals(self):
        result = reader.view(self.raw, ["routes", "wording"], limit=3)
        self.assertEqual((result["status"], result["action"]), ("fits", "show-originals"))
        self.assertEqual(result["view"]["rows"],
                         [trial.bundle(self.fixture, key) for key in ("guide", "notice", "exception")])
        self.assertEqual(result["view"]["follow"], [])
        self.assertEqual(reader.view(self.raw, ["wording"], limit=3)["action"], "leave-unchanged")

    def test_one_valid_proposal_passes_routes_but_is_withheld_for_wording(self):
        proposed = "group-reviewed"
        routes = reader.view(self.raw, ["routes"], limit=2, proposed_action=proposed)
        self.assertEqual((routes["status"], routes["action"]), ("fits", proposed))
        self.assertEqual(routes["view"], trial.render(self.fixture, proposed))
        wording = reader.view(self.raw, ["wording"], limit=2, proposed_action=proposed)
        self.assertEqual(wording["status"], "proposal-does-not-fit")
        self.assertEqual(wording["proposed_action"], proposed)
        self.assertEqual(wording["visible_ids"], ["guide", "exception"])
        self.assertEqual(wording["required_but_linked"], [{"id": "notice", "label": "Table notice"}])
        self.assertIsNone(wording["view"])
        self.assertIsNone(wording["action"])

    def test_proposal_review_does_not_expand_even_when_budget_allows_it(self):
        for proposal, linked in (("group-reviewed", "notice"), ("leave-unchanged", "exception")):
            result = reader.view(self.raw, ["routes", "wording"], limit=3, proposed_action=proposal)
            self.assertEqual((result["status"], result["view"]), ("proposal-does-not-fit", None))
            self.assertEqual([row["id"] for row in result["required_but_linked"]], [linked])
        with self.assertRaisesRegex(ValueError, "unknown proposed grouping action"):
            reader.view(self.raw, ["routes", "wording"], limit=3, proposed_action="show-originals")

    def test_no_fallback_for_unreviewed_fixture_or_task(self):
        changed = self.raw.replace(b"sorting tray", b"mail shelf")
        with self.assertRaisesRegex(ValueError, "exact reviewed"):
            reader.view(changed, ["routes"], limit=2)
        for tasks, limit in (([], 2), (["guess"], 2), (["routes"], 1)):
            with self.subTest(tasks=tasks, limit=limit), self.assertRaisesRegex(ValueError, "explicit reviewed task"):
                reader.view(self.raw, tasks, limit=limit)


if __name__ == "__main__":
    unittest.main()
