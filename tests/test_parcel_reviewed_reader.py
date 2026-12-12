"""A reviewed read-only grouping is bounded by its evidence and active membership."""

import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import inbox_trial, maintenance_handoff, parcel_reviewed_reader as reader, source_inbox as inbox, workbench


QUERY = "sealed parcels no priority tag"


class ParcelReviewedReaderTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "parcel.sqlite"
        self.checkpoint = inbox_trial.seed(self.path, "parcel-a")

    def test_group_surfaces_exception_without_losing_either_match_or_quote(self):
        physical = self.path.read_bytes()
        plain = inbox.discover(self.path, QUERY, scope=reader.SCOPE, limit=2, match_details=True)["hits"]
        report = reader.view(self.path, QUERY, limit=2)
        grouped, exception = report["rows"]
        self.assertEqual((report["status"], report["action"]), ("parcel-view", "group-reviewed"))
        self.assertEqual(grouped["reviewed_matches"], plain)
        self.assertEqual({row["claim"]["id"] for row in grouped["reviewed_matches"]}, {"green-rack", "sealed-parcels"})
        self.assertEqual({k: v for k, v in grouped.items() if k != "reviewed_matches"}, plain[0])
        self.assertEqual(exception["claim"]["id"], "priority-handoff")
        self.assertNotIn("reviewed_matches", exception)
        for key in ("green-rack", "sealed-parcels", "priority-handoff"):
            trail = inbox.evidence(self.path, key, locate_quotes=True)
            self.assertEqual(trail["status"], "active-claim")
            cite, = trail["citations"]
            offsets, = cite["quote_locations"]["matches"]
            span = inbox.source_span(self.path, cite["source"], start=offsets["startByte"], end=offsets["endByte"],
                                     expected_source_record_sha256=cite["source_record_sha256"])
            self.assertEqual((span["status"], span["quote"], span["anchor"]),
                             ("source-span", cite["quote"], cite["anchor"]))
        self.assertEqual(self.path.read_bytes(), physical)

    def test_unchanged_if_no_access_gain_or_only_one_member_matches(self):
        for query, limit in ((QUERY, 3), ("place", 1), ("desk attendant", 1), ("orchard pruning", 2)):
            with self.subTest(query=query, limit=limit):
                report = reader.view(self.path, query, limit=limit)
                self.assertEqual(report["action"], "leave-unchanged")
                self.assertEqual(report["rows"], inbox.discover(self.path, query, scope=reader.SCOPE,
                                                                limit=limit, match_details=True)["hits"])

    def test_pending_and_record_mismatch_do_not_use_review(self):
        state, positions = inbox._reader_state(self.path)
        changed = copy.deepcopy(state)
        changed["received"]["card"]["anchor"] = "fixture://parcel/reissued-card"
        with patch.object(inbox, "_reader_state", return_value=(changed, positions)):
            report = reader.view(self.path, QUERY, limit=2)
        self.assertEqual((report["status"], report["rows"]), ("reviewed-source-mismatch", []))
        inbox.receive(self.path, "new-card", {**state["received"]["card"], "anchor": "fixture://parcel/new-card"})
        report = reader.view(self.path, QUERY, limit=2)
        self.assertEqual((report["status"], report["rows"]), ("pending-intake", []))

    def test_review_requires_active_members_across_restore_and_replay(self):
        archive = workbench.ROOT / "experiments/workbench/results/parcel-maintenance-pair.json"
        raw = json.loads(archive.read_bytes())["cases"]["parcel-a"]["response_content"].encode()
        report = inbox_trial.inspect(self.checkpoint, raw)
        retired = maintenance_handoff.apply(self.path, "retire-copy", report, inspection_sha256=report["inspection_sha256"])
        self.assertEqual(reader.view(self.path, QUERY, limit=2)["status"], "reviewed-claim-mismatch")
        restored = inbox.restore(self.path, "restore-copy", base_position=retired["position"], request={
            "baseRevision": retired["revision"], "targetPosition": 1, "reason": "Restore exact reviewed members."})
        self.assertEqual(reader.view(self.path, QUERY, limit=2)["action"], "group-reviewed")
        inbox.replay(self.path, "replay-retirement", base_position=restored["position"], journal_position=1,
                     base_revision=restored["revision"])
        refused = reader.view(self.path, QUERY, limit=2)
        self.assertEqual((refused["status"], refused["rows"]), ("reviewed-claim-mismatch", []))


if __name__ == "__main__":
    unittest.main()
