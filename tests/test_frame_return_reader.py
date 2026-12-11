import json
import unittest

from scripts import frame_return_placement as trial
from scripts.frame_return_reader import read


class FrameReturnReaderTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(trial.FIXTURE.read_bytes())
        del self.fixture["questions"]  # The control must not read arm IDs, prose, or expected outputs.

    def test_explicit_task_and_hours_change_which_intact_view_is_selected(self):
        cases = [("route", "staffed", "current-first"), ("decision", "unstaffed", "discussion-first"),
                 ("route", "unstaffed", "insufficient-first")]
        for task, hours, expected in cases:
            with self.subTest(task=task, hours=hours):
                result = read(self.fixture, task, hours)
                self.assertEqual(result["status"], "reviewed-view")
                self.assertEqual(result["placement"], expected)
                self.assertEqual(result["view"], trial.render(self.fixture, expected))
                self.assertEqual(result["withheld_bundles"], [])

    def test_unknown_request_does_not_fall_back_to_a_route_or_absence(self):
        for task, hours in [("lookup", "staffed"), ("route", None), ("decision", "staffed")]:
            result = read(self.fixture, task, hours)
            self.assertEqual((result["status"], result["view"]), ("needs-reviewed-request", None))
            self.assertNotIn("placement", result)

    def test_revised_proposal_blocks_after_hours_views_but_not_staffed_guidance(self):
        self.fixture["sources"]["after-hours-note"] = "The return rack was approved for unstaffed hours."
        staffed = read(self.fixture, "route", "staffed")
        self.assertEqual(staffed["view"]["initial"], trial.bundle(self.fixture, "current"))
        self.assertEqual(staffed["view"]["follow"], [])
        self.assertEqual(staffed["withheld_bundles"], ["discussion"])
        for task in ("route", "decision"):
            result = read(self.fixture, task, "unstaffed")
            self.assertEqual((result["status"], result["view"]), ("evidence-unreviewed", None))

    def test_missing_guide_does_not_hide_independent_decision_note_or_prove_absence(self):
        del self.fixture["sources"]["staffed-guide"]
        decision = read(self.fixture, "decision", "unstaffed")
        self.assertEqual(decision["placement"], "discussion-first")
        self.assertEqual(decision["view"]["follow"], [])
        self.assertEqual(decision["withheld_bundles"], ["current"])
        for hours in ("staffed", "unstaffed"):
            result = read(self.fixture, "route", hours)
            self.assertEqual((result["status"], result["view"]), ("evidence-unreviewed", None))

    def test_scope_and_labels_are_part_of_review_not_just_quote(self):
        self.fixture["bundles"]["discussion"]["label"] = "Approved procedure"
        self.assertIsNone(read(self.fixture, "decision", "unstaffed")["view"])
        self.fixture["scope"] = "All exhibition frame returns"
        self.assertIsNone(read(self.fixture, "route", "staffed")["view"])

    def test_pending_or_unknown_source_inventory_holds_instead_of_claiming_absence(self):
        pending = read(self.fixture, "route", "unstaffed", pending=True)
        self.assertEqual((pending["status"], pending["view"]), ("coverage-unreviewed", None))
        self.fixture["sources"]["new-notice"] = "See the after-hours entrance notice."
        added = read(self.fixture, "route", "unstaffed")
        self.assertEqual((added["status"], added["view"]), ("coverage-unreviewed", None))
        self.assertNotIn("placement", added)


if __name__ == "__main__":
    unittest.main()
