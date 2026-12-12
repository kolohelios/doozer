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

    def test_no_fallback_for_unreviewed_fixture_or_task(self):
        changed = self.raw.replace(b"sorting tray", b"mail shelf")
        with self.assertRaisesRegex(ValueError, "exact reviewed"):
            reader.view(changed, ["routes"], limit=2)
        for tasks, limit in (([], 2), (["guess"], 2), (["routes"], 1)):
            with self.subTest(tasks=tasks, limit=limit), self.assertRaisesRegex(ValueError, "explicit reviewed task"):
                reader.view(self.raw, tasks, limit=limit)


if __name__ == "__main__":
    unittest.main()
