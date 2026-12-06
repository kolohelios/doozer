"""Exercise the pickup projection against a disposable inbox lifecycle."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from scripts import pickup_inbox_view as reader, source_inbox as inbox


QUERY = {"location": "mobile", "token": "handwritten", "endorsement": "lead-signed"}


def reconcile(path, *keys):
    snapshot = inbox.snapshot(path)
    state = snapshot["state"]
    claims = [{"id": f"claim-{key}", "text": state["received"][key]["text"], "scope": "library pickup",
               "attribution": "expressed", "evidence": [{"source": key, "quote": state["received"][key]["text"]}]}
              for key in keys]
    patch = {"baseRevision": state["revision"], "rationale": "Record the fixture documents, not a routing interpretation.",
             "operations": [{"op": "add", "assertion": claim} for claim in claims],
             "accounting": {key: {"mode": "represented", "claims": [claim["id"]], "reason": "Literal source retained."}
                            for key, claim in zip(keys, claims, strict=True)}}
    return inbox.commit(path, f"commit-{keys[0]}", base_position=snapshot["reconciliation_position"], patch=patch,
                        batch=list(keys), analysis={"assertions": claims}, route={"action": "analyze"})


class PickupInboxViewTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "pickup.sqlite"
        self.records = reader.records()
        for key in (reader.NOTICE, reader.KEYS[0]):
            inbox.receive(self.path, key, self.records[key])
        reconcile(self.path, reader.NOTICE, reader.KEYS[0])

    def render(self, version, *, query=None, **options):
        before = self.path.read_bytes()
        result = reader.view(self.path, QUERY if query is None else query, key_version=version, **options)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse(result["canonical_acceptance"])
        return result

    def assert_routes(self, report, after):
        self.assertEqual(report["status"], "pickup-view")
        branches = {row["when"]["phase"]: row for row in report["branches"]}
        self.assertEqual(branches["before-chime"]["destination"], "service counter")
        if after is None:
            self.assertEqual(branches["after-chime"]["reason"], "classification-not-reviewed")
            self.assertNotIn("destination", branches["after-chime"])
        else:
            self.assertEqual(branches["after-chime"]["destination"], after)

    def test_pending_restore_replay_and_pinned_evidence(self):
        old, revised, _ = reader.KEYS
        historical = self.render(old, at_position=1)
        self.assert_routes(historical, "reserve shelf")
        self.assertEqual(historical["positions"], {"reconciliation": 1, "intake": None})
        self.assertIsNone(historical["pending"])

        inbox.receive(self.path, revised, self.records[revised])
        pending = self.render(revised)
        self.assert_routes(pending, None)
        self.assertEqual(pending["pending"], [revised])
        self.assertEqual(pending["positions"], {"reconciliation": 1, "intake": 3})
        self.assertEqual(pending["source_availability"]["pickup-key"], "not-processed")
        self.assertNotIn(self.records[revised]["text"], json.dumps(pending))
        self.assertEqual(self.render(old)["status"], "pending-intake")
        self.assertEqual(self.render(old, at_position=1), historical)
        self.assertEqual(self.render(revised, at_position=1)["source_availability"]["pickup-key"], "not-in-prefix")

        reconcile(self.path, revised)
        processed = self.render(revised)
        self.assert_routes(processed, None)
        self.assertEqual(processed["source_status"]["pickup-key"], "changed")
        self.assertEqual(processed["source_availability"]["pickup-key"], "processed")
        self.assertEqual(processed["positions"], {"reconciliation": 2, "intake": 3})
        for report, cutoff in ((historical, 1), (processed, 2)):
            for row in report["branches"]:
                for ref in row["evidence"]:
                    exact = inbox.source_span(self.path, ref["source_id"], at_position=cutoff,
                                              start=ref["start_byte"], end=ref["end_byte"],
                                              expected_source_record_sha256=ref["source_record_sha256"])
                    self.assertEqual(exact["status"], "source-span")
                    self.assertEqual((exact["quote"], exact["anchor"]), (ref["quote"], ref["anchor"]))
        current = inbox.snapshot(self.path)["state"]
        restored = inbox.restore(self.path, "restore-base", base_position=2,
                                 request={"baseRevision": current["revision"], "targetPosition": 1,
                                          "reason": "Reopen the revision without dropping its receipt."})
        view = self.render(revised)
        self.assert_routes(view, None)
        self.assertEqual(view["branches"], pending["branches"])
        self.assertEqual(view["positions"], {"reconciliation": 3, "intake": 3})
        self.assertEqual(self.render(old, at_position=1), historical)
        replayed = inbox.replay(self.path, "replay-revision", base_position=3, journal_position=1,
                               base_revision=restored["revision"])
        self.assertEqual(replayed["position"], 4)
        self.assertEqual(self.render(revised), {**processed, "positions": {"reconciliation": 4, "intake": 3}})

    def test_reviewed_replacement_changes_only_the_two_affected_routes(self):
        old, withdrawn, replacement = reader.KEYS
        original = self.render(old, query={}, at_position=1)
        for key in (withdrawn, replacement):
            inbox.receive(self.path, key, self.records[key])
            self.assert_routes(self.render(key), None)
            reconcile(self.path, key)
            if key == withdrawn:
                self.assert_routes(self.render(key), None)
        revised = self.render(replacement, query={})
        self.assertEqual(revised["source_status"], {"route-notice": "reviewed", "pickup-key": "reviewed"})
        changed, evidence_only, identical = [], [], []
        for a, b in zip(original["branches"], revised["branches"], strict=True):
            self.assertEqual(a["when"], b["when"])
            when = a["when"]
            if a["destination"] != b["destination"]:
                changed.append((when, a["destination"], b["destination"]))
            elif a["evidence"] != b["evidence"]:
                evidence_only.append(when)
            else:
                self.assertEqual(a, b)
                identical.append(when)
            if when["phase"] == "before-chime":
                self.assertEqual(a, b)
            else:
                self.assertIn(old, {ref["source_id"] for ref in a["evidence"]})
                self.assertIn(replacement, {ref["source_id"] for ref in b["evidence"]})
                for ref in b["evidence"]:
                    exact = inbox.source_span(self.path, ref["source_id"], at_position=3,
                                              start=ref["start_byte"], end=ref["end_byte"],
                                              expected_source_record_sha256=ref["source_record_sha256"])
                    self.assertEqual((exact["status"], exact["quote"]), ("source-span", ref["quote"]))
        base = {"location": "mobile", "phase": "after-chime", "endorsement": "lead-signed"}
        self.assertEqual(changed, [({**base, "token": "handwritten"}, "reserve shelf", "service counter"),
                                   ({**base, "token": "printed"}, "service counter", "reserve shelf")])
        self.assertEqual(evidence_only, [b["when"] for b in original["branches"]
                                         if b["when"]["phase"] == "after-chime" and b["when"] not in [row[0] for row in changed]])
        self.assertEqual(identical, [b["when"] for b in original["branches"] if b["when"]["phase"] == "before-chime"])
        self.assertEqual(self.render(old, query={}, at_position=1), original)
        current = inbox.snapshot(self.path)["state"]
        restored = inbox.restore(self.path, "restore-withdrawal", base_position=3,
                                 request={"baseRevision": current["revision"], "targetPosition": 2,
                                          "reason": "Check the hold while the replacement is pending again."})
        self.assert_routes(self.render(replacement), None)
        self.assertEqual(self.render(replacement, at_position=4)["source_availability"]["pickup-key"], "not-processed")
        inbox.replay(self.path, "replay-replacement", base_position=4, journal_position=2,
                     base_revision=restored["revision"])
        self.assertEqual(self.render(replacement, query={}), {**revised, "positions": {"reconciliation": 5, "intake": 4}})
        self.assertEqual(self.render(old, query={}, at_position=1), original)

    def test_record_mismatch_cannot_use_scoped_pending_policy(self):
        revised = reader.KEYS[1]
        inbox.receive(self.path, revised, {**self.records[revised], "anchor": "fixture://other/key"})
        held = self.render(revised)
        self.assertEqual((held["status"], held["branches"]), ("pending-intake", []))
        reconcile(self.path, revised)
        mismatched = self.render(revised)
        self.assertEqual((mismatched["status"], mismatched["branches"]), ("source-record-mismatch", []))
        self.assertEqual(mismatched["source_availability"]["pickup-key"], "source-record-mismatch")
        self.assertNotIn(self.records[revised]["text"], json.dumps(mismatched))

    def test_unassigned_pending_intake_still_blocks_globally(self):
        revised = reader.KEYS[1]
        inbox.receive(self.path, revised, self.records[revised])
        inbox.receive(self.path, "unknown-note", {"kind": "document", "text": "Hold all pickups.",
                                                 "anchor": "fixture://pickup/unknown-note", "scope": "library pickup"})
        held = self.render(revised)
        self.assertEqual((held["status"], held["branches"]), ("pending-intake", []))
        self.assertNotIn("Hold all pickups", json.dumps(held))
        self.assert_routes(self.render(reader.KEYS[0], at_position=1), "reserve shelf")
