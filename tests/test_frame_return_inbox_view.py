"""Distinguish reviewed insufficiency from unreviewed inbox coverage."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import frame_return_inbox_view as reader, source_inbox as inbox


LATER_ID = "after-hours-update"
LATER = {"kind": "document", "scope": "Completed exhibition frame returns",
         "anchor": "fixture://frame-return/after-hours-update", "text": "A new after-hours procedure has been circulated."}


def reconcile(path, *keys):
    snapshot = inbox.snapshot(path)
    state = snapshot["state"]
    claims = [{"id": f"claim-{key}", "text": state["received"][key]["text"], "scope": LATER["scope"],
               "attribution": "expressed", "evidence": [{"source": key, "quote": state["received"][key]["text"]}]}
              for key in keys]
    patch = {"baseRevision": state["revision"], "rationale": "Keep the literal statements, without reviewing routing.",
             "operations": [{"op": "add", "assertion": row} for row in claims],
             "accounting": {key: {"mode": "represented", "claims": [row["id"]], "reason": "Literal statement retained."}
                            for key, row in zip(keys, claims, strict=True)}}
    return inbox.commit(path, f"commit-{keys[0]}", base_position=snapshot["reconciliation_position"], patch=patch,
                        batch=list(keys), analysis={"assertions": claims}, route={"action": "analyze"})


class FrameReturnInboxViewTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "frame.sqlite"
        self.records = reader.records()

    def seed(self):
        for source, record in self.records.items():
            inbox.receive(self.path, source, record)
        reconcile(self.path, *self.records)

    def seed_through_tagged_route(self):
        self.seed()
        for key, record in ((LATER_ID, LATER), (reader.TAGGED_ROUTE_ID, reader.TAGGED_ROUTE)):
            inbox.receive(self.path, key, record)
            reconcile(self.path, key)

    def read(self, task="route", hours="unstaffed", **kwargs):
        before = self.path.read_bytes()
        report = reader.view(self.path, task, hours, **kwargs)
        self.assertEqual(self.path.read_bytes(), before)
        return report

    def assert_hold(self, status, pending, position):
        report = self.read()
        self.assertEqual((report["status"], report["view"], report["pending_count"]), (status, None, pending))
        self.assertEqual(report["positions"], {"reconciliation": position, "intake": 3})
        self.assertNotIn("placement", report)
        self.assertNotIn("evidence", report)
        self.assertNotIn(LATER["text"], json.dumps(report))

    def test_live_coverage_changes_without_rewriting_the_pinned_answer(self):
        self.seed()
        self.assertEqual(self.read()["placement"], "insufficient-first")
        old = self.read(at_position=1)
        self.assertEqual(old["placement"], "insufficient-first")
        self.assertEqual([row["id"] for row in old["view"]["follow"]], ["current", "discussion"])
        self.assertTrue(old["historical"])
        self.assertIsNone(old["pending_count"])
        self.assertEqual(old["positions"], {"reconciliation": 1, "intake": None})

        inbox.receive(self.path, LATER_ID, LATER)
        self.assert_hold("pending-intake", 1, 1)
        reconcile(self.path, LATER_ID)
        self.assert_hold("coverage-unreviewed", 0, 2)
        state = inbox.snapshot(self.path)["state"]
        restored = inbox.restore(self.path, "restore-reviewed", base_position=2,
                                 request={"baseRevision": state["revision"], "targetPosition": 1,
                                          "reason": "Reopen the later source without dropping the receipt."})
        self.assert_hold("pending-intake", 1, 3)
        with self.assertRaisesRegex(ValueError, "only the reviewed"):
            self.read(at_position=3)
        inbox.replay(self.path, "replay-later", base_position=3, journal_position=1, base_revision=restored["revision"])
        self.assert_hold("coverage-unreviewed", 0, 4)
        self.assertEqual(self.read(at_position=1), old)
        for ref in old["evidence"].values():
            span = inbox.source_span(self.path, ref["source"], start=ref["startByte"], end=ref["endByte"],
                                     expected_source_record_sha256=ref["source_record_sha256"], at_position=1)
            self.assertEqual((span["status"], span["quote"], span["anchor"]),
                             ("source-span", ref["quote"], ref["anchor"]))

    def test_combined_task_needs_an_explicit_second_row(self):
        self.seed()
        args = ["--db", str(self.path), "--task", "both", "--hours", "unstaffed"]
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(reader.main(args), 2)
        held = json.loads(output.getvalue())
        self.assertEqual((held["status"], held["view"], held["required_rows"]), ("does-not-fit", None, 2))
        self.assertNotIn("evidence", held)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(reader.main([*args, "--row-limit", "2"]), 0)
        report = json.loads(output.getvalue())
        routing, decision = report["view"]["rows"]
        self.assertEqual(routing, {"task": "route", **self.read()["view"]["initial"]})
        self.assertNotIn("citation", routing)
        self.assertEqual(decision, {"task": "decision", **self.read(task="decision")["view"]["initial"]})
        self.assertIn("not guidance", decision["label"])
        self.assertEqual(report["view"]["follow"], self.read(task="decision")["view"]["follow"])
        for ref in report["evidence"].values():
            span = inbox.source_span(self.path, ref["source"], start=ref["startByte"], end=ref["endByte"],
                                     expected_source_record_sha256=ref["source_record_sha256"])
            self.assertEqual((span["status"], span["quote"], span["anchor"]),
                             ("source-span", ref["quote"], ref["anchor"]))
        proposed = self.read(task="both", max_rows=2, proposed_placement="discussion-first")
        self.assertEqual((proposed["status"], proposed["view"]), ("proposal-does-not-fit", None))
        self.assertEqual(self.read(task="both", hours="staffed", max_rows=2)["status"], "needs-reviewed-request")
        self.assertEqual(self.path.read_bytes(), physical)

    def test_more_rows_do_not_skip_live_coverage_review(self):
        self.seed()
        pinned = self.read(task="both", max_rows=2, at_position=1)
        inbox.receive(self.path, LATER_ID, LATER)
        pending = self.read(task="both", max_rows=2)
        self.assertEqual((pending["status"], pending["view"]), ("pending-intake", None))
        self.assertNotIn(LATER["text"], json.dumps(pending))
        reconcile(self.path, LATER_ID)
        unreviewed = self.read(task="both", max_rows=2)
        self.assertEqual((unreviewed["status"], unreviewed["view"]), ("coverage-unreviewed", None))
        reviewed = reader.compare_initial(self.path, "both", "unstaffed", review="circulation", max_rows=2)
        self.assertEqual(reviewed["before"], pinned)
        self.assertEqual(reviewed["status"], "compared")
        self.assertEqual(reviewed["changes"], {"rows_changed": False, "links_changed": True, "changed_tasks": [],
                                              "evidence_added": [LATER_ID], "evidence_removed": [], "evidence_changed": []})
        self.assertEqual(self.read(task="both", max_rows=2, at_position=1), pinned)

    def test_reviewed_tagged_route_changes_only_the_eligible_row(self):
        self.seed()
        inbox.receive(self.path, LATER_ID, LATER)
        reconcile(self.path, LATER_ID)
        earlier = self.read(task="both", max_rows=2, review="circulation", at_position=2)
        staffed = self.read(hours="staffed", review="circulation")["view"]["initial"]
        route_id = reader.TAGGED_ROUTE_ID
        self.assertEqual(self.read(review="tagged-route")["status"], "coverage-unreviewed")
        inbox.receive(self.path, route_id, reader.TAGGED_ROUTE)
        pending = self.read(task="both", max_rows=2, review="tagged-route")
        self.assertEqual((pending["status"], pending["view"]), ("pending-intake", None))
        self.assertNotIn(reader.TAGGED_ROUTE["text"], json.dumps(pending))
        committed = reconcile(self.path, route_id)
        self.assertEqual(self.read(review="circulation")["status"], "coverage-unreviewed")

        current = self.read(task="both", max_rows=2, review="tagged-route")
        route, decision = current["view"]["rows"]
        self.assertEqual(decision, earlier["view"]["rows"][1])
        self.assertIn("not guidance", decision["label"])
        self.assertEqual(self.read(hours="staffed", review="tagged-route")["view"]["initial"], staffed)
        self.assertEqual(route["id"], route_id)
        self.assertIn("with a yellow tag", route["text"])
        self.assertIn("does not decide the separate return-rack proposal", route["text"])
        self.assertIn("or establish a route for other after-hours returns", route["text"])
        self.assertEqual(current["view"]["follow"], earlier["view"]["follow"])
        self.assertEqual({k: current["evidence"][k] for k in earlier["evidence"]}, earlier["evidence"])
        ref = current["evidence"][route_id]
        opened = inbox.source_span(self.path, route_id, start=ref["startByte"], end=ref["endByte"],
                                   expected_source_record_sha256=ref["source_record_sha256"], at_position=3)
        self.assertEqual((opened["status"], opened["quote"]), ("source-span", route["text"]))
        singular = self.read(review="tagged-route")
        self.assertEqual(singular["view"]["initial"], {k: v for k, v in route.items() if k != "task"})
        stale = self.read(review="tagged-route", proposed_placement="insufficient-first")
        self.assertEqual((stale["status"], stale["view"]), ("proposal-does-not-fit", None))
        self.assertEqual(self.read(task="both", review="tagged-route")["status"], "does-not-fit")

        pinned = self.read(task="both", max_rows=2, review="tagged-route", at_position=3)
        self.assertEqual(self.read(task="both", max_rows=2, review="circulation", at_position=2), earlier)
        restored = inbox.restore(self.path, "restore-before-route", base_position=committed["position"], request={
            "baseRevision": committed["revision"], "targetPosition": 2, "reason": "Reopen the routing notice."})
        self.assertEqual(self.read(review="tagged-route")["status"], "pending-intake")
        self.assertEqual(self.read(task="both", max_rows=2, review="tagged-route", at_position=3), pinned)
        inbox.replay(self.path, "replay-tagged-route", base_position=restored["position"], journal_position=2,
                     base_revision=restored["revision"])
        self.assertEqual(self.read(task="both", max_rows=2, review="tagged-route"),
                         {**current, "positions": {"reconciliation": 5, "intake": 4}})

    def test_compare_adjacent_reviews_names_only_the_changed_task(self):
        self.seed()
        inbox.receive(self.path, LATER_ID, LATER)
        reconcile(self.path, LATER_ID)
        context = {"from_review": "circulation", "review": "tagged-route", "max_rows": 2, "tag": "unknown"}
        inbox.receive(self.path, reader.TAGGED_ROUTE_ID, reader.TAGGED_ROUTE)
        hold = reader.compare_reviews(self.path, "both", "unstaffed", **context)
        self.assertEqual((hold["status"], hold["changes"], hold["after"]["status"]), ("uncompared", None, "pending-intake"))
        self.assertNotIn(reader.TAGGED_ROUTE["text"], json.dumps(hold))
        reconcile(self.path, reader.TAGGED_ROUTE_ID)
        before = self.path.read_bytes()
        with patch.object(inbox, "_reader_state", wraps=inbox._reader_state) as load:
            result = reader.compare_reviews(self.path, "both", "unstaffed", **context)
            load.assert_called_once_with(self.path)
        self.assertEqual(result["before"]["positions"], {"reconciliation": 2, "intake": None})
        self.assertEqual(result["after"]["positions"], {"reconciliation": 3, "intake": 4})
        self.assertEqual(result["changes"], {"rows_changed": True, "links_changed": False, "changed_tasks": ["route"],
                                            "evidence_added": [reader.TAGGED_ROUTE_ID], "evidence_removed": [], "evidence_changed": [],
                                            "route_outcome_changed": True, "changed_tag_branches": ["yellow"]})
        self.assertEqual(result["before"]["view"]["rows"][0]["outcome"], "not-established")
        self.assertEqual(result["after"]["view"]["rows"][0]["outcome"], "conditional")
        self.assertNotIn("destination", result["after"]["view"]["rows"][0])
        self.assertEqual(result["before"]["view"]["rows"][1], result["after"]["view"]["rows"][1])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(reader.main(["--db", str(self.path), "--task", "both", "--hours", "unstaffed", "--row-limit", "2",
                                          "--tag", "unknown", "--from-review", "circulation", "--review", "tagged-route",
                                          "--at-position", "3"]), 0)
        pinned = json.loads(output.getvalue())
        self.assertEqual(pinned["changes"], result["changes"])
        self.assertIsNone(pinned["after"]["pending_count"])
        changed_known_tags = []
        for tag, expected in (("yellow", "established"), ("not-yellow", "not-established")):
            with self.subTest(tag=tag):
                item = reader.compare_reviews(self.path, "route", "unstaffed", **{**context, "tag": tag})
                self.assertTrue(item["changes"]["initial_changed"])
                self.assertEqual(item["changes"]["evidence_added"], [reader.TAGGED_ROUTE_ID])
                self.assertEqual(item["changes"]["route_outcome_changed"], tag == "yellow")
                self.assertEqual(item["before"]["view"]["initial"]["outcome"], "not-established")
                self.assertEqual(item["after"]["view"]["initial"]["outcome"], expected)
                self.assertNotIn("changed_tag_branches", item["changes"])
                if item["changes"]["route_outcome_changed"]:
                    changed_known_tags.append(tag)
        self.assertEqual(result["changes"]["changed_tag_branches"], changed_known_tags)
        unchanged = reader.compare_reviews(self.path, "both", "unstaffed", at_position=3,
                                           **{**context, "from_review": "tagged-route"})
        self.assertEqual(unchanged["changes"]["changed_tag_branches"], [])
        self.assertFalse(unchanged["changes"]["route_outcome_changed"])
        general = reader.compare_reviews(self.path, "both", "unstaffed", **{**context, "tag": None})
        self.assertNotIn("route_outcome_changed", general["changes"])
        self.assertNotIn("changed_tag_branches", general["changes"])
        with self.assertRaisesRegex(ValueError, "cannot follow"):
            reader.compare_reviews(self.path, "both", "unstaffed", from_review="tagged-route", review="circulation",
                                   at_position=2, max_rows=2)
        self.assertEqual(self.path.read_bytes(), before)

    def test_item_tag_does_not_broaden_the_reviewed_after_hours_route(self):
        self.seed()
        inbox.receive(self.path, LATER_ID, LATER)
        reconcile(self.path, LATER_ID)
        old = self.read(review="circulation", at_position=2, tag="yellow")
        self.assertEqual(old["view"]["initial"]["outcome"], "not-established")
        inbox.receive(self.path, reader.TAGGED_ROUTE_ID, reader.TAGGED_ROUTE)
        held = self.read(review="tagged-route", tag="unknown")
        self.assertEqual((held["status"], held["view"]), ("pending-intake", None))
        self.assertNotIn("evidence", held)
        reconcile(self.path, reader.TAGGED_ROUTE_ID)

        yes = self.read(review="tagged-route", tag="yellow")["view"]["initial"]
        no = self.read(review="tagged-route", tag="not-yellow")["view"]["initial"]
        self.assertEqual((yes["outcome"], yes["destination"]), ("established", "locked cabinet"))
        self.assertEqual(no["outcome"], "not-established")
        self.assertNotIn("destination", no)
        self.assertNotIn("locked cabinet", no["text"])
        self.assertEqual(yes["citation"], no["citation"])

        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(reader.main(["--db", str(self.path), "--task", "both", "--row-limit", "2",
                                          "--hours", "unstaffed", "--tag", "unknown", "--review", "tagged-route"]), 0)
        report = json.loads(output.getvalue())
        conditional, decision = report["view"]["rows"]
        self.assertEqual((report["tag"], conditional["outcome"]), ("unknown", "conditional"))
        self.assertNotIn("destination", conditional)
        self.assertEqual(conditional["branches"], [
            {"tag": "yellow", "outcome": "established", "destination": "locked cabinet"},
            {"tag": "not-yellow", "outcome": "not-established"},
        ])
        self.assertEqual(conditional["citation"], yes["citation"])
        self.assertEqual(decision, {"task": "decision", **self.read(task="decision", review="tagged-route")["view"]["initial"]})
        self.assertEqual(self.read(review="circulation", at_position=2, tag="yellow"), old)
        for task, hours in (("route", "staffed"), ("decision", "unstaffed")):
            with self.subTest(task=task, hours=hours), self.assertRaisesRegex(ValueError, "unstaffed routing task"):
                self.read(task=task, hours=hours, review="tagged-route", tag="yellow")

    def test_withdrawal_preserves_prohibition_and_history_without_a_fallback(self):
        self.seed_through_tagged_route()
        tagged, review = "tagged-route", "withdrawal"
        old = self.read(task="both", review=tagged, at_position=3, max_rows=2, tag="unknown")
        untagged = self.read(review=tagged, tag="not-yellow")["view"]["initial"]
        staffed = self.read(hours="staffed", review=tagged)["view"]["initial"]
        self.assertEqual(self.read(review=tagged, tag="yellow")["view"]["initial"]["destination"], "locked cabinet")
        self.assertEqual(self.read(review=review)["status"], "coverage-unreviewed")

        notice = reader.WITHDRAWAL_ID
        inbox.receive(self.path, notice, reader.WITHDRAWAL)
        options = {"from_review": tagged, "review": review, "max_rows": 2, "tag": "unknown"}
        held = reader.compare_reviews(self.path, "both", "unstaffed", **options)
        self.assertEqual((held["status"], held["after"]["status"], held["changes"]), ("uncompared", "pending-intake", None))
        self.assertNotIn(reader.WITHDRAWAL["text"], json.dumps(held))
        committed = reconcile(self.path, notice)
        self.assertEqual(self.read(review=tagged)["status"], "coverage-unreviewed")

        result = reader.compare_reviews(self.path, "both", "unstaffed", **options)
        self.assertEqual(result["before"], old)
        self.assertEqual(result["changes"], {"rows_changed": True, "links_changed": True, "changed_tasks": ["route"],
                                            "evidence_added": [notice], "evidence_removed": [], "evidence_changed": [],
                                            "route_outcome_changed": True, "changed_tag_branches": ["yellow"]})
        live = result["after"]
        condition, decision = live["view"]["rows"]
        self.assertEqual(decision, old["view"]["rows"][1])
        self.assertEqual(self.read(hours="staffed", review=review)["view"]["initial"], staffed)
        self.assertEqual(self.read(review=review, tag="not-yellow")["view"]["initial"], untagged)
        self.assertEqual((condition["outcome"], condition["citation"]["source"]), ("conditional", notice))
        self.assertNotIn("destination", condition)
        self.assertNotIn("prohibited_destination", condition)  # Unknown tag cannot inherit either action.
        self.assertEqual(condition["branches"], [
            {"tag": "yellow", "outcome": "withdrawn", "prohibited_destination": "locked cabinet"},
            {"tag": "not-yellow", "outcome": "not-established"},
        ])
        yellow = self.read(review=review, tag="yellow")["view"]["initial"]
        self.assertEqual((yellow["outcome"], yellow["prohibited_destination"]), ("withdrawn", "locked cabinet"))
        self.assertNotIn("destination", yellow)
        self.assertIn("No replacement route is established", yellow["text"])
        self.assertIn({"id": reader.TAGGED_ROUTE_ID, "label": reader.HISTORICAL_ROUTE_LABEL}, live["view"]["follow"])
        # Before approval and after withdrawal there is no destination, but only the latter rules out the cabinet.
        earlier = reader.compare_reviews(self.path, "route", "unstaffed", from_review="circulation", review=review, tag="yellow")
        self.assertTrue(earlier["changes"]["route_outcome_changed"])
        self.assertNotIn("destination", earlier["before"]["view"]["initial"])
        self.assertNotIn("prohibited_destination", earlier["before"]["view"]["initial"])
        self.assertEqual(earlier["after"]["view"]["initial"], yellow)

        # Neither evidence nor a more recent scope is borrowed by an older view.
        for key in (reader.TAGGED_ROUTE_ID, notice):
            ref = live["evidence"][key]
            opened = inbox.source_span(self.path, key, start=ref["startByte"], end=ref["endByte"],
                                       expected_source_record_sha256=ref["source_record_sha256"], at_position=4)
            self.assertEqual((opened["status"], opened["quote"]), ("source-span", ref["quote"]))
        self.assertNotIn(notice, old["evidence"])
        pinned = self.read(task="both", review=review, at_position=4, max_rows=2, tag="unknown")
        restored = inbox.restore(self.path, "reopen-withdrawal", base_position=committed["position"], request={
            "baseRevision": committed["revision"], "targetPosition": 3, "reason": "Reopen the withdrawal notice."})
        self.assertEqual(self.read(review=review, tag="yellow")["status"], "pending-intake")
        self.assertEqual(self.read(task="both", review=review, at_position=4, max_rows=2, tag="unknown"), pinned)
        inbox.replay(self.path, "replay-withdrawal", base_position=restored["position"], journal_position=3,
                     base_revision=restored["revision"])
        self.assertEqual(self.read(task="both", review=review, max_rows=2, tag="unknown"),
                         {**live, "positions": {"reconciliation": 6, "intake": 5}})
        self.assertEqual(self.read(task="both", review=tagged, at_position=3, max_rows=2, tag="unknown"), old)

    def test_withdrawal_review_cannot_attach_to_a_matching_copy_at_another_anchor(self):
        self.seed_through_tagged_route()
        notice = reader.WITHDRAWAL_ID
        inbox.receive(self.path, notice, {**reader.WITHDRAWAL, "anchor": "fixture://elsewhere/withdrawal"})
        reconcile(self.path, notice)
        result = self.read(review="withdrawal", tag="yellow")
        self.assertEqual((result["status"], result["view"]), ("source-record-mismatch", None))
        self.assertNotIn("evidence", result)

    def test_same_proposal_passes_decision_but_not_either_routing_task(self):
        self.seed()
        proposed = "discussion-first"
        decision = self.read(task="decision", proposed_placement=proposed)
        self.assertEqual(decision["view"], self.read(task="decision")["view"])
        self.assertEqual(decision["placement"], proposed)
        for hours in ("staffed", "unstaffed"):
            with self.subTest(hours=hours):
                report = self.read(hours=hours, proposed_placement=proposed)
                self.assertEqual((report["status"], report["view"]), ("proposal-does-not-fit", None))
                self.assertEqual(report["proposed_placement"], proposed)
                self.assertNotIn("placement", report)
                self.assertNotIn("evidence", report)
        with self.assertRaisesRegex(ValueError, "unknown proposed"):
            self.read(proposed_placement="use-rack")

    def test_correct_proposal_cannot_bypass_live_coverage_hold(self):
        self.seed()
        proposed = "insufficient-first"
        pinned = self.read(at_position=1, proposed_placement=proposed)
        self.assertEqual(pinned["placement"], proposed)
        inbox.receive(self.path, LATER_ID, LATER)
        for wanted in ("insufficient-first", "discussion-first"):
            held = self.read(proposed_placement=wanted)
            self.assertEqual((held["status"], held["view"]), ("pending-intake", None))
            self.assertNotIn("evidence", held)
            self.assertNotIn(LATER["text"], json.dumps(held))
        reconcile(self.path, LATER_ID)
        held = self.read(proposed_placement=proposed)
        self.assertEqual((held["status"], held["view"]), ("coverage-unreviewed", None))
        self.assertNotIn("evidence", held)
        reviewed = self.read(review="circulation", proposed_placement=proposed)
        self.assertEqual(reviewed["view"]["initial"], pinned["view"]["initial"])
        self.assertIn(LATER_ID, reviewed["evidence"])
        self.assertEqual(self.read(at_position=1, proposed_placement=proposed), pinned)

    def test_processing_an_exact_echo_does_not_expand_reviewed_coverage(self):
        self.seed()
        pinned = self.read(at_position=1)
        card = self.records["staffed-guide"]
        echo = "guide-echo"
        inbox.receive(self.path, echo, {**card, "kind": "projection", "anchor": "fixture://frame-return/echo",
                                       "derivedFrom": ["staffed-guide"]})
        self.assert_hold("pending-intake", 1, 1)
        reviewed_state = inbox.snapshot(self.path)["state"]
        selection = inbox.preview_projection_echoes(self.path, [echo])
        self.assertEqual(selection["eligible_ids"], [echo])
        inspection = selection["inspection"]
        applied = inbox.apply_batch(self.path, "process-echo", inspection,
                                    inspection_sha256=inspection["inspection_sha256"])
        self.assertEqual(applied["revision"], reviewed_state["revision"])
        self.assertEqual(inbox.snapshot(self.path)["state"]["claims"], reviewed_state["claims"])
        self.assert_hold("coverage-unreviewed", 0, 2)
        usage = inbox.source_usage(self.path, echo, processing_history=True)
        self.assertEqual((usage["active"], usage["historical"]), ([], []))
        processing = usage["effective_processing"]
        self.assertEqual(processing["mode"], "dependent-no-op")
        basis, = processing["basis"]["citations"]
        offsets, = basis["quote_locations"]["matches"]
        span = inbox.source_span(self.path, basis["source_id"], start=offsets["startByte"], end=offsets["endByte"],
                                 expected_source_record_sha256=basis["source_record_sha256"])
        self.assertEqual((span["status"], span["quote"], span["anchor"]), ("source-span", card["text"], card["anchor"]))

        restored = inbox.restore(self.path, "restore-before-echo", base_position=applied["position"], request={
            "baseRevision": applied["revision"], "targetPosition": 1, "reason": "Reopen the echo receipt."})
        self.assert_hold("pending-intake", 1, 3)
        self.assertIsNone(inbox.source_usage(self.path, echo, processing_history=True)["effective_processing"])
        inbox.replay(self.path, "replay-echo", base_position=restored["position"], journal_position=1,
                     base_revision=restored["revision"])
        self.assert_hold("coverage-unreviewed", 0, 4)
        replayed = inbox.source_usage(self.path, echo, processing_history=True)["effective_processing"]
        self.assertEqual(replayed["basis"], processing["basis"])
        self.assertEqual(self.read(at_position=1), pinned)

    def test_circulation_review_reopens_view_without_turning_notice_into_guidance(self):
        self.seed()
        original = self.read()
        original_staffed = self.read(hours="staffed")
        original_decision = self.read(task="decision")
        self.assertEqual(self.read(review="circulation")["status"], "coverage-unreviewed")

        inbox.receive(self.path, LATER_ID, LATER)
        self.assertEqual(self.read(review="circulation")["status"], "pending-intake")
        reconcile(self.path, LATER_ID)
        self.assert_hold("coverage-unreviewed", 0, 2)
        reviewed = self.read(review="circulation")
        self.assertEqual(reviewed["view"]["initial"], original["view"]["initial"])
        self.assertEqual(reviewed["view"]["follow"], original["view"]["follow"] + [
            {"id": LATER_ID, "label": "Circulation notice — does not state a route"}])
        self.assertEqual(self.read(hours="staffed", review="circulation")["view"]["initial"],
                         original_staffed["view"]["initial"])
        self.assertEqual(self.read(task="decision", review="circulation")["view"]["initial"],
                         original_decision["view"]["initial"])
        self.assertEqual({k: reviewed["evidence"][k] for k in original["evidence"]}, original["evidence"])
        ref = reviewed["evidence"][LATER_ID]
        span = inbox.source_span(self.path, LATER_ID, start=ref["startByte"], end=ref["endByte"],
                                 expected_source_record_sha256=ref["source_record_sha256"], at_position=2)
        self.assertEqual((span["status"], span["quote"], span["anchor"]), ("source-span", LATER["text"], LATER["anchor"]))
        pinned = self.read(review="circulation", at_position=2)
        self.assertTrue(pinned["historical"])
        self.assertIsNone(pinned["pending_count"])
        with self.assertRaisesRegex(ValueError, "only the reviewed"):
            self.read(at_position=2)

        state = inbox.snapshot(self.path)["state"]
        restored = inbox.restore(self.path, "restore-initial-coverage", base_position=2,
                                 request={"baseRevision": state["revision"], "targetPosition": 1,
                                          "reason": "Reopen the circulation notice."})
        self.assertEqual(self.read(review="circulation")["status"], "pending-intake")
        self.assertEqual(self.read(review="circulation", at_position=2), pinned)
        inbox.replay(self.path, "replay-circulation", base_position=3, journal_position=1, base_revision=restored["revision"])
        self.assert_hold("coverage-unreviewed", 0, 4)
        self.assertEqual(self.read(review="circulation"), {**reviewed, "positions": {"reconciliation": 4, "intake": 3}})

    def test_comparison_distinguishes_added_evidence_from_a_changed_answer(self):
        self.seed()
        inbox.receive(self.path, LATER_ID, LATER)
        pending = reader.compare_initial(self.path, "route", "unstaffed", review="circulation")
        self.assertEqual((pending["status"], pending["changes"]), ("uncompared", None))
        self.assertEqual(pending["after"]["status"], "pending-intake")
        self.assertEqual(pending["before"]["placement"], "insufficient-first")
        self.assertIsNone(pending["before"]["pending_count"])
        self.assertNotIn("evidence", pending["after"])

        reconcile(self.path, LATER_ID)
        unreviewed = reader.compare_initial(self.path, "route", "unstaffed")
        self.assertEqual((unreviewed["status"], unreviewed["after"]["status"], unreviewed["changes"]),
                         ("uncompared", "coverage-unreviewed", None))
        before_db = self.path.read_bytes()
        with patch.object(inbox, "_reader_state", wraps=inbox._reader_state) as load:
            reviewed = reader.compare_initial(self.path, "route", "unstaffed", review="circulation")
            load.assert_called_once_with(self.path)
        self.assertEqual(self.path.read_bytes(), before_db)
        self.assertEqual(reviewed["status"], "compared")
        self.assertEqual(reviewed["changes"], {"initial_changed": False, "links_changed": True,
                                               "evidence_added": [LATER_ID], "evidence_removed": [], "evidence_changed": []})
        self.assertEqual(reviewed["after"]["evidence"][LATER_ID]["quote"], LATER["text"])
        self.assertNotIn(LATER_ID, reviewed["before"]["evidence"])
        pinned = reader.compare_initial(self.path, "route", "unstaffed", review="circulation", at_position=2)
        self.assertEqual(pinned["changes"], reviewed["changes"])
        self.assertIsNone(pinned["after"]["pending_count"])

    def test_comparison_does_not_fabricate_an_unrecorded_prefix(self):
        source, record = next(iter(self.records.items()))
        inbox.receive(self.path, source, record)
        result = reader.compare_initial(self.path, "route", "unstaffed", review="circulation", at_position=2)
        self.assertEqual((result["status"], result["changes"]), ("uncompared", None))
        for side, position in (("before", 1), ("after", 2)):
            self.assertEqual(result[side], {"status": "prefix-not-recorded", "requested_position": position, "view": None})

    def test_circulation_review_cannot_be_reused_for_matching_text_at_another_anchor(self):
        self.seed()
        inbox.receive(self.path, LATER_ID, {**LATER, "anchor": "fixture://other/circulation"})
        reconcile(self.path, LATER_ID)
        report = self.read(review="circulation")
        self.assertEqual((report["status"], report["view"]), ("source-record-mismatch", None))
        self.assertNotIn("evidence", report)

    def test_same_source_id_and_text_at_another_anchor_is_not_reviewed(self):
        self.records["after-hours-note"]["anchor"] = "fixture://other/note"
        self.seed()
        for options in ({}, {"at_position": 1}):
            report = self.read(**options)
            self.assertEqual((report["status"], report["view"]), ("source-record-mismatch", None))
            self.assertNotIn("evidence", report)


if __name__ == "__main__":
    unittest.main()
