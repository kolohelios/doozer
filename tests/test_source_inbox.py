from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import source_inbox as inbox, workbench as wb


SOURCE = {"kind": "conversation", "text": "Count the lanterns twice.",
          "anchor": "fixture://lantern/thread/1", "scope": "inventory"}


def reconciliation(source_id="count-one", *, base_position=0, revision=0):
    claim = {"id": "claim-" + source_id, "text": SOURCE["text"], "scope": "inventory",
             "attribution": "expressed", "evidence": [{"source": source_id, "quote": SOURCE["text"]}]}
    return {"base_position": base_position, "batch": [source_id], "analysis": {"assertions": [claim]},
            "route": {"action": "analyze"}, "patch": {"baseRevision": revision, "rationale": "Record the instruction.",
            "operations": [{"op": "add", "assertion": claim}], "accounting": {
                source_id: {"mode": "represented", "claims": [claim["id"]], "reason": "Cited."}}}}


class SourceInboxTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "inbox.sqlite"

    def test_receipt_reopens_as_pending_and_redelivery_reuses_position(self):
        ack = inbox.receive(self.path, "count-one", SOURCE)
        self.assertEqual(ack, {"source_id": "count-one", "position": 1, "status": "received-pending"})
        self.assertEqual(inbox.receive(self.path, "count-one", dict(reversed(list(SOURCE.items())))), ack)
        state = inbox.snapshot(self.path)["state"]
        self.assertEqual(state["received"], {"count-one": SOURCE})
        self.assertEqual(wb.discover(state, "lanterns")["pending"], ["count-one"])
        self.assertEqual(state["processed"], [])
        self.assertEqual(state["journal"], [])
        self.assertEqual(state["revision"], 0)
        self.assertIn("unreconciled", wb.project(state)["handbook"])

    def test_declared_lineage_follows_processed_links_without_counting_them_as_citations(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        middle = {**SOURCE, "text": "Summary canary.", "anchor": "fixture://summary/2",
                  "derivedFrom": ["count-one", "digest", "unknown-input"]}
        leaf = {**SOURCE, "anchor": "fixture://digest/3", "derivedFrom": ["summary"]}
        inbox.receive(self.path, "summary", middle)
        inbox.receive(self.path, "digest", leaf)
        request = reconciliation("digest", base_position=1, revision=1)
        claim, = request["analysis"]["assertions"]
        claim["evidence"].append({"source": "count-one", "quote": SOURCE["text"]})
        inbox.commit(self.path, "apply-digest", **request)
        self.assertNotIn("declared_lineage", inbox.evidence(self.path, claim["id"]))
        pending = inbox.evidence(self.path, claim["id"], lineage=True)["declared_lineage"]
        self.assertEqual(pending["sources"]["summary"], {"status": "pending"})
        self.assertNotIn(middle["text"], json.dumps(pending))
        self.assertNotIn(middle["anchor"], json.dumps(pending))
        self.assertNotIn("unknown-input", pending["sources"])
        pinned = inbox.evidence(self.path, claim["id"], at_position=2, lineage=True)["declared_lineage"]
        self.assertEqual(pinned["sources"]["summary"], {"status": "not-in-prefix"})

        request = reconciliation("summary", base_position=2, revision=2)
        summary, = request["analysis"]["assertions"]
        summary.update(text=middle["text"], evidence=[{"source": "summary", "quote": middle["text"]}])
        inbox.commit(self.path, "process-summary", **request)
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "evidence", "--claim", claim["id"], "--lineage"]), 0)
        result = json.loads(output.getvalue())
        lineage = result["declared_lineage"]
        self.assertEqual([row["source"] for row in result["citations"]], ["digest", "count-one"])
        self.assertEqual(lineage["roots"], ["digest", "count-one"])
        self.assertEqual(lineage["sources"]["digest"]["declared_derived_from"], ["summary"])
        self.assertEqual(lineage["sources"]["summary"]["declared_derived_from"], ["count-one", "digest", "unknown-input"])
        self.assertEqual(lineage["sources"]["unknown-input"], {"status": "missing"})
        self.assertFalse(lineage["truncated"])  # The cycle visits the digest only once.
        self.assertEqual(len(lineage["sources"]), 4)
        self.assertIn("do not establish independence", lineage["boundary"])
        with patch.object(wb, "MAX_LINEAGE_SOURCES", 2):
            capped = inbox.evidence(self.path, claim["id"], lineage=True)["declared_lineage"]
        self.assertTrue(capped["truncated"])
        self.assertEqual(set(capped["sources"]), {"digest", "count-one"})
        self.assertEqual(capped["sources"]["digest"]["declared_derived_from"], [])
        self.assertEqual(self.path.read_bytes(), physical)

        restored = inbox.restore(self.path, "undo-summary", base_position=3, request={
            "baseRevision": 3, "targetPosition": 2, "reason": "Check lineage across incomplete processing."})
        self.assertEqual(inbox.evidence(self.path, claim["id"], lineage=True)["declared_lineage"], pending)
        inbox.replay(self.path, "redo-summary", base_position=restored["position"], journal_position=2,
                     base_revision=restored["revision"])
        self.assertEqual(inbox.evidence(self.path, claim["id"], lineage=True)["declared_lineage"], lineage)
        self.assertEqual(inbox.evidence(self.path, claim["id"], at_position=2, lineage=True)["declared_lineage"], pinned)

    def test_discover_reads_committed_state_and_pending_coverage_without_refresh(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.refresh_projection(self.path)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "pending-note", {**SOURCE, "text": "Pending-only canary."})
        cached = inbox.projection(self.path)
        self.assertEqual(cached["status"], "behind")
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "discover", "--query", "lanterns",
                                         "--scope", "inventory"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["positions"], {"reconciliation": 1, "intake": 2})
        self.assertEqual(result["pending"], ["pending-note"])
        hit, = result["hits"]
        self.assertEqual(hit["claim"]["id"], "claim-count-one")
        self.assertEqual(hit["sources"], {"count-one": SOURCE["anchor"]})
        self.assertEqual(inbox.discover(self.path, "canary")["hits"], [])
        miss = inbox.discover(self.path, "canary", match_details=True, limit=1)
        self.assertEqual((miss["status"], miss["hits"], miss["pending"]),
                         ("no-matching-knowledge", [], ["pending-note"]))
        self.assertEqual((miss["matching_hits"], miss["truncated"]), (0, False))
        for invalid in (0, 65, True):
            with self.assertRaisesRegex(ValueError, "limit must be between 1 and 64"):
                inbox.discover(self.path, "lanterns", limit=invalid)
        with self.assertRaisesRegex(ValueError, "hit limit requires claim search"):
            inbox.discover(self.path, scope_history="inventory", limit=1)
        with self.assertRaisesRegex(ValueError, "match details require claim search"):
            inbox.discover(self.path, "lanterns", find_scopes=True, match_details=True)
        self.assertEqual(inbox.discover(self.path, "lanterns", find_scopes=True)["options"],
                         [{"scope": "inventory", "matched_claim_ids": ["claim-count-one"]}])
        self.assertEqual(inbox.discover(self.path, scope_history="inventory")["records"], [])
        self.assertEqual(inbox.projection(self.path), cached)
        self.assertEqual(self.path.read_bytes(), physical)

        inbox.restore(self.path, "undo-one", base_position=1,
                      request={"baseRevision": 1, "targetPosition": 0, "reason": "Restore before processing."})
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "discover", "--scope-history", "inventory"]), 0)
        history = json.loads(output.getvalue())
        self.assertEqual(history["positions"], {"reconciliation": 2, "intake": 2})
        self.assertEqual(history["pending"], ["count-one", "pending-note"])
        record, = history["records"]
        self.assertEqual(record["historical"], hit["claim"])
        self.assertIsNone(record["current_reference"])
        self.assertEqual(inbox.discover(self.path, "lanterns", scope="inventory")["hits"], [])
        self.assertEqual(self.path.read_bytes(), physical)

    def test_evidence_keeps_reply_context_separate_and_hides_pending_text(self):
        reply = {**SOURCE, "text": "No.", "replyTo": "question",
                 "derivedFrom": ["question", "pending-input", "unknown-input"]}
        parent = {**SOURCE, "text": "Count them a third time?", "anchor": "fixture://lantern/thread/question",
                  "replyTo": "earlier"}

        def commit_source(key, source, position):
            request = reconciliation(key, base_position=position, revision=position)
            assertion, = request["analysis"]["assertions"]
            assertion.update(text=source["text"], evidence=[{"source": key, "quote": source["text"]}])
            inbox.commit(self.path, f"apply-{key}", **request)

        inbox.receive(self.path, "reply", reply)
        commit_source("reply", reply, 0)
        self.assertEqual(inbox.evidence(self.path, "claim-reply")["reply_context"], {"question": {"status": "missing"}})
        inbox.receive(self.path, "question", parent)
        pending = inbox.evidence(self.path, "claim-reply")
        self.assertEqual(pending["reply_context"], {"question": {"status": "pending"}})
        self.assertNotIn(parent["text"], json.dumps(pending))
        pending_usage = inbox.source_usage(self.path, "question")
        self.assertEqual((pending_usage["status"], pending_usage["anchor"], pending_usage["active"]), ("pending", None, []))
        self.assertEqual(inbox.source_usage(self.path, "not-received")["status"], "unknown-source")
        self.assertEqual(inbox.source_usage(self.path, "question", at_position=1)["status"], "not-in-prefix")
        commit_source("question", parent, 1)
        inbox.receive(self.path, "pending-input", {**SOURCE, "text": "Unreconciled derivation canary."})
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "evidence", "--claim", "claim-reply"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["positions"], {"reconciliation": 2, "intake": 3})
        self.assertEqual(result["status"], "active-claim")
        self.assertEqual(result["citations"], [{"source": "reply", "quote": "No.", "anchor": reply["anchor"],
                                                "coverage": "processed", "reply_to": "question",
                                                "declared_derived_from": reply["derivedFrom"]}])
        self.assertEqual(result["derivation_inputs"], {
            "question": {"status": "processed", "anchor": parent["anchor"], "kind": parent["kind"]},
            "pending-input": {"status": "pending"}, "unknown-input": {"status": "missing"}})
        self.assertNotIn("Unreconciled derivation canary.", json.dumps(result))
        self.assertIn("does not establish independence", result["boundary"])
        self.assertEqual(result["reply_context"], {"question": {"status": "processed", "anchor": parent["anchor"],
                                                                 "passages": [parent["text"]]}})
        self.assertEqual(inbox.evidence(self.path, "unknown")["status"], "unknown-claim")
        self.assertEqual(inbox.source_usage(self.path, "question")["active"], [{"id": "claim-question", "scope": "inventory"}])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "evidence", "--claim", "claim-reply", "--at-position", "1"]), 0)
        earlier = json.loads(output.getvalue())
        self.assertEqual(earlier["positions"], {"reconciliation": 1, "intake": None})
        self.assertEqual(earlier["reply_context"], {"question": {"status": "not-in-prefix"}})
        self.assertNotIn(parent["text"], json.dumps(earlier))
        self.assertEqual(inbox.evidence(self.path, "claim-question", at_position=1)["status"], "unknown-claim")
        self.assertEqual(inbox.evidence(self.path, "claim-question", at_position=2)["status"], "active-claim")
        self.assertEqual(self.path.read_bytes(), physical)

        inbox.restore(self.path, "undo-replies", base_position=2,
                      request={"baseRevision": 2, "targetPosition": 0, "reason": "Restore before processing."})
        historical = inbox.evidence(self.path, "claim-reply", locate_quotes=True)
        self.assertEqual(historical["status"], "historical-claim")
        self.assertEqual(historical["citations"][0]["coverage"], "pending")
        self.assertNotIn("source_record_sha256", historical["citations"][0])
        self.assertNotIn("quote_locations", historical["citations"][0])
        self.assertEqual(historical["reply_context"], {"question": {"status": "pending"}})
        self.assertEqual(historical["derivation_inputs"]["question"], {"status": "pending"})
        physical = self.path.read_bytes()
        for position, expected in ((0, []), (1, ["claim-reply"]), (3, [])):
            result = inbox.discover(self.path, "No.", at_position=position)
            self.assertEqual([hit["claim"]["id"] for hit in result["hits"]], expected)
            self.assertIsNone(result["pending"])
            self.assertIsNone(result["positions"]["intake"])
        self.assertEqual(inbox.discover(self.path, "third", at_position=1)["hits"], [])
        records = inbox.discover(self.path, scope_history="inventory", at_position=3)["records"]
        self.assertEqual({r["historical"]["id"] for r in records}, {"claim-reply", "claim-question"})
        self.assertEqual(inbox.discover(self.path, scope_history="inventory", at_position=1)["records"], [])
        for position in (-1, 4, True):
            with self.assertRaisesRegex(ValueError, "invalid historical journal position"):
                inbox.discover(self.path, "No.", at_position=position)
        self.assertEqual(self.path.read_bytes(), physical)

    def test_old_renderer_is_stale_even_when_positions_match(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        current = inbox.refresh_projection(self.path)
        old = {**current["projection"], "handbook": "Old renderer output."}
        for payload in (old, {"renderer_version": 0, "projection": old}):
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("UPDATE reader_projection SET payload = ?", (json.dumps(payload),))
            physical = self.path.read_bytes()
            stale = inbox.projection(self.path)
            self.assertEqual(stale["available"], stale["projected"])
            self.assertEqual(stale["projection"], old)
            self.assertEqual(stale["status"], "behind")
            self.assertEqual(inbox.activity(self.path)["projection_status"], "behind")
            self.assertEqual(self.path.read_bytes(), physical)
            snapshot = inbox.snapshot(self.path)
            self.assertEqual(inbox.refresh_projection(self.path), current)
            self.assertEqual(inbox.snapshot(self.path), snapshot)

    def test_projection_order_is_stable_across_state_serialization(self):
        for position, key in enumerate(("count-two", "count-one")):
            inbox.receive(self.path, key, SOURCE)
            inbox.commit(self.path, f"apply-{key}", **reconciliation(key, base_position=position, revision=position))
        state = inbox.snapshot(self.path)["state"]
        ordered = wb.project(state)
        state["claims"] = dict(reversed(list(state["claims"].items())))
        self.assertEqual(ordered["claims"], ["claim-count-one", "claim-count-two"])
        self.assertEqual(wb.project(state), ordered)
        self.assertEqual(inbox.refresh_projection(self.path)["projection"], ordered)

    def test_markdown_intake_preserves_exact_bytes_and_immutable_versions(self):
        markdown = self.path.with_suffix(".md")
        raw = "# Closing notes\r\n\r\nCount the lanterns twice. Café.\r\n".encode()
        markdown.write_bytes(raw)
        args = ["--db", str(self.path), "receive-markdown", "--file", str(markdown),
                "--anchor", "fixture://lantern/closing-notes", "--scope", "inventory"]
        with self.assertRaises(SystemExit), patch("sys.stderr", new_callable=io.StringIO):
            inbox.main(args)
        self.assertFalse(self.path.exists())

        def receive():
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main([*args, "--original"]), 0)
            return json.loads(output.getvalue())

        first = receive()
        self.assertEqual(receive(), first)
        self.assertEqual(first["content_sha256"], hashlib.sha256(raw).hexdigest())
        revised = raw.replace(b"twice", b"once")
        markdown.write_bytes(revised)
        second = receive()
        self.assertNotEqual(second["source_id"], first["source_id"])
        self.assertEqual([first["position"], second["position"]], [1, 2])
        prepared = inbox.prepare_batch(self.path, [first["source_id"], second["source_id"]])
        self.assertEqual([record["text"].encode() for record in prepared["incoming"].values()], [raw, revised])
        self.assertEqual(prepared["base_revision"], 0)
        request = reconciliation(first["source_id"])
        inbox.commit(self.path, "first-document", **request)
        self.assertEqual(inbox.show_source(self.path, first["source_id"])["record"]["text"].encode(), raw)
        self.assertEqual(inbox.show_source(self.path, second["source_id"])["status"], "pending")
        physical = self.path.read_bytes()
        anchor = "fixture://lantern/closing-notes"
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "source-versions", "--anchor", anchor]), 0)
        versions = json.loads(output.getvalue())
        self.assertEqual(versions["versions"], [
            {"source_id": first["source_id"], "intake_position": 1, "status": "processed"},
            {"source_id": second["source_id"], "intake_position": 2, "status": "pending"},
        ])
        self.assertEqual(versions["positions"], {"reconciliation": 1, "intake": 2})
        self.assertNotIn("Café", output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "source-versions", "--anchor", anchor, "--with-usage"]), 0)
        counted = json.loads(output.getvalue())
        self.assertNotIn("Café", output.getvalue())
        for row, expected in zip(counted["versions"], ({"active": 1, "historical": 0}, {"active": 0, "historical": 0})):
            usage = inbox.source_usage(self.path, row["source_id"])
            self.assertEqual(row["citing_claim_counts"], expected)
            self.assertEqual(row["citing_claim_counts"], {k: len(usage[k]) for k in expected})
        limited = inbox.source_versions(self.path, anchor, limit=1)
        self.assertEqual(limited["version_count"], 2)
        self.assertTrue(limited["truncated"])
        self.assertEqual(limited["versions"], versions["versions"][:1])
        self.assertEqual(inbox.source_versions(self.path, anchor + "/other")["versions"], [])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "source-versions", "--anchor", anchor,
                                         "--with-usage", "--at-position", "1"]), 0)
        prefix = json.loads(output.getvalue())
        self.assertEqual(prefix["positions"], {"reconciliation": 1, "intake": None})
        self.assertEqual(prefix["versions"], [{**counted["versions"][0], "intake_position": None}])
        self.assertNotIn(second["source_id"], output.getvalue())
        self.assertNotIn("Café", output.getvalue())
        self.assertEqual(self.path.read_bytes(), physical)
        markdown.write_bytes(b"\xff")
        with self.assertRaisesRegex(ValueError, "must be UTF-8"):
            inbox.receive_markdown(self.path, markdown, anchor="fixture://lantern/closing-notes", scope="inventory")
        self.assertEqual(self.path.read_bytes(), physical)

    def test_compare_sources_shows_only_processed_whole_text_at_same_anchor(self):
        before_id, after_id = "old-note", "new-note"
        anchor = "fixture://lantern/notes"
        retained_quote = "Inventory closes at dusk."
        first = {**SOURCE, "anchor": anchor, "text": SOURCE["text"] + " " + retained_quote}
        second_text = retained_quote + " " + SOURCE["text"].replace("twice", "once")
        second = {**first, "text": second_text}
        inbox.receive(self.path, before_id, first)
        old_request = reconciliation(before_id)
        old_request["analysis"]["assertions"][0]["evidence"].append({"source": before_id, "quote": retained_quote})
        inbox.commit(self.path, "apply-old", **old_request)
        inbox.receive(self.path, after_id, second)
        with self.assertRaisesRegex(ValueError, "requires two processed sources"):
            inbox.compare_sources(self.path, before_id, after_id)
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "compare-sources", "--before-id", before_id,
                                         "--after-id", after_id, "--pending-after", "--check-citations"]), 0)
        pending = json.loads(output.getvalue())
        self.assertEqual((pending["before_status"], pending["after_status"]), ("processed", "pending"))
        self.assertEqual(pending["diff"][-2:], ["-" + first["text"], "+" + second_text])
        check = pending["version_quote_check"]
        self.assertFalse(check["truncated"])
        self.assertNotIn("after_source_record_sha256", check)
        self.assertEqual(check["claims"], [{"claim_id": "claim-old-note", "scope": "inventory",
                                            "checked_quotes": 2, "missing_quotes": 1}])
        with patch.object(inbox, "MAX_VERSION_QUOTE_CHECKS", 1):
            bounded = inbox.compare_sources(self.path, before_id, after_id, pending_after=True, check_citations=True)
        self.assertTrue(bounded["version_quote_check"]["truncated"])
        self.assertEqual(bounded["version_quote_check"]["claims"][0]["checked_quotes"], 1)
        self.assertEqual(self.path.read_bytes(), physical)
        with self.assertRaisesRegex(ValueError, "not a reconciliation prefix"):
            inbox.compare_sources(self.path, before_id, after_id, at_position=1, pending_after=True)
        with self.assertRaisesRegex(ValueError, "requires a processed before source"):
            inbox.compare_sources(self.path, after_id, before_id, pending_after=True)
        request = reconciliation(after_id, base_position=1, revision=1)
        claim, = request["analysis"]["assertions"]
        claim.update(text=second_text, evidence=[{"source": after_id, "quote": second_text}])
        plain = inbox.prepare_batch(self.path, [after_id])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "prepare-batch", "--source-id", after_id,
                                         "--compare-versions", before_id, after_id]), 0)
        compared = json.loads(output.getvalue())
        self.assertEqual(compared.pop("source_comparison")["diff"], pending["diff"])
        self.assertEqual(compared, plain)
        prepared = inbox.prepare_batch(self.path, [after_id], compare_pair=(before_id, after_id))
        proposal = {key: request[key] for key in ("patch", "analysis", "route")}
        report = inbox.inspect_batch(self.path, prepared, proposal)
        self.assertEqual(report["request"], inbox.inspect_batch(self.path, plain, proposal)["request"])
        self.assertEqual(report["source_comparison"], prepared["source_comparison"])
        self.assertEqual(report["version_quote_check"], check)
        edited = {**report, "source_comparison": {**report["source_comparison"], "diff": ["changed"]}}
        with self.assertRaisesRegex(ValueError, "exact batch inspection hash required"):
            inbox.apply_batch(self.path, "edited-diff", edited, inspection_sha256=report["inspection_sha256"])
        tampered = {**prepared, "source_comparison": edited["source_comparison"]}
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            inbox.inspect_batch(self.path, tampered, proposal)
        self.assertEqual(self.path.read_bytes(), physical)
        usage = report["source_usage_impact"]
        self.assertEqual(usage["changes"], [{"source_id": after_id, "claim_id": "claim-new-note",
                                             "scope": "inventory", "change": "added"}])
        self.assertNotIn("source_usage_impact", inbox.inspect_batch(self.path, plain, proposal))
        inbox.apply_batch(self.path, "apply-new", report, inspection_sha256=report["inspection_sha256"])
        recorded = inbox.compare_source_usage(self.path, anchor, from_position=1, to_position=2)
        self.assertEqual(usage, {key: recorded[key] for key in usage})
        inbox.receive(self.path, "other-note", SOURCE)
        inbox.commit(self.path, "apply-other", **reconciliation("other-note", base_position=2, revision=2))
        physical = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "same exact anchor"):
            inbox.compare_sources(self.path, before_id, "other-note")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "compare-sources", "--before-id", before_id,
                                         "--after-id", after_id]), 0)
        diff = json.loads(output.getvalue())
        self.assertEqual(diff["anchor"], anchor)
        self.assertEqual(diff["diff"], pending["diff"])
        self.assertNotIn("version_quote_check", diff)
        self.assertIn("does not establish supersession", diff["boundary"])

        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "compare-sources", "--before-id", before_id,
                                         "--after-id", after_id, "--check-citations", "--at-position", "2"]), 0)
        processed = json.loads(output.getvalue())
        later_check = processed["version_quote_check"]
        row, = later_check["claims"]
        self.assertEqual({key: row[key] for key in check["claims"][0]}, check["claims"][0])
        location, = row["after_quote_locations"]
        self.assertEqual(location["quote_sha256"], hashlib.sha256(retained_quote.encode()).hexdigest())
        match, = location["matches"]
        self.assertEqual(match, {"startByte": 0, "endByte": len(retained_quote.encode())})
        span = inbox.source_span(self.path, processed["after_id"], start=match["startByte"], end=match["endByte"],
                                 expected_source_record_sha256=later_check["after_source_record_sha256"],
                                 at_position=processed["positions"]["reconciliation"])
        self.assertEqual((span["status"], span["quote"]), ("source-span", retained_quote))
        wrong = inbox.source_span(self.path, before_id, start=match["startByte"], end=match["endByte"],
                                 expected_source_record_sha256=later_check["after_source_record_sha256"], at_position=2)
        self.assertEqual(wrong["status"], "source-record-mismatch")
        self.assertNotIn("quote", wrong)
        self.assertEqual({cite["source"] for cite in inbox.evidence(self.path, "claim-old-note")["citations"]}, {before_id})
        with self.assertRaisesRegex(ValueError, "requires two processed sources"):
            inbox.compare_sources(self.path, before_id, after_id, at_position=1)
        self.assertEqual(self.path.read_bytes(), physical)

    def test_citation_only_version_comparison_does_not_stitch_excerpts(self):
        retained = "Inventory closes at dusk."
        across_gap = "Split\n\nphrase"
        before = {**SOURCE, "text": retained + "\n" + across_gap}
        inbox.receive(self.path, "count-one", before)
        request = reconciliation()
        claim, = request["analysis"]["assertions"]
        claim.update(text=retained, evidence=[{"source": "count-one", "quote": quote} for quote in (retained, across_gap)])
        inbox.commit(self.path, "apply-before", **request)

        parts = [(0, "é Split"), (128, "phrase " + retained)]
        after = {**before, "text": "\n\n".join(text for _, text in parts), "excerpts": [
            {"startByte": start, "endByte": start + len(text.encode()), "text": text,
             "sha256": hashlib.sha256(text.encode()).hexdigest()} for start, text in parts]}
        self.assertIn(across_gap, after["text"])  # The joined search index contains the fabricated match.
        inbox.receive(self.path, "count-two", after)
        pending = inbox.compare_sources(self.path, "count-one", "count-two", pending_after=True, citations_only=True)
        self.assertNotIn("diff", pending)
        self.assertNotIn(retained, json.dumps(pending))
        observed = pending["version_quote_check"]
        self.assertEqual(observed["after_coverage"], "retained-excerpts")
        self.assertNotIn("after_source_record_sha256", observed)
        self.assertEqual(observed["claims"], [{"claim_id": "claim-count-one", "scope": "inventory",
                                              "checked_quotes": 2, "not_observed_quotes": 1}])

        request = reconciliation("count-two", base_position=1, revision=1)
        claim, = request["analysis"]["assertions"]
        claim.update(text=retained, evidence=[{"source": "count-two", "quote": retained}])
        physical = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "requires a version pair"):
            inbox.prepare_batch(self.path, ["count-two"], citations_only=True)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "prepare-batch", "--source-id", "count-two",
                                         "--compare-versions", "count-one", "count-two", "--citations-only"]), 0)
        prepared = json.loads(output.getvalue())
        plain = inbox.prepare_batch(self.path, ["count-two"])
        self.assertEqual({k: v for k, v in prepared.items() if k != "source_comparison"}, plain)
        self.assertEqual(prepared["source_comparison"], {k: v for k, v in pending.items()
                                                         if k not in {"version_quote_check", "positions"}})
        proposal = {key: request[key] for key in ("patch", "analysis", "route")}
        report = inbox.inspect_batch(self.path, prepared, proposal)
        self.assertEqual(report["request"], inbox.inspect_batch(self.path, plain, proposal)["request"])
        self.assertEqual(report["version_quote_check"], observed)
        forged = {**prepared, "source_comparison": {**prepared["source_comparison"], "diff": []}}
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            inbox.inspect_batch(self.path, forged, proposal)
        self.assertEqual(self.path.read_bytes(), physical)
        inbox.apply_batch(self.path, "apply-after", report, inspection_sha256=report["inspection_sha256"])
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "compare-sources", "--before-id", "count-one",
                                         "--after-id", "count-two", "--citations-only", "--at-position", "2"]), 0)
        result = json.loads(output.getvalue())
        self.assertNotIn("diff", result)
        check = result["version_quote_check"]
        self.assertIn("does not establish absence", check["coverage_boundary"])
        row, = check["claims"]
        self.assertEqual(row["not_observed_quotes"], 1)
        location, = row["after_quote_locations"]
        self.assertEqual(location["basis"], "recorded-source-bytes")
        match, = location["matches"]
        self.assertEqual(match["startByte"], 135)
        span = inbox.source_span(self.path, result["after_id"], start=match["startByte"], end=match["endByte"],
                                 expected_source_record_sha256=check["after_source_record_sha256"],
                                 at_position=result["positions"]["reconciliation"])
        self.assertEqual((span["status"], span["quote"]), ("source-span", retained))
        with self.assertRaisesRegex(ValueError, "requires whole retained text"):
            inbox.compare_sources(self.path, "count-one", "count-two", check_citations=True)
        self.assertEqual(self.path.read_bytes(), physical)

    def test_retained_quote_does_not_establish_unchanged_scope(self):
        sentence = "Use the east counter."
        original = {**SOURCE, "text": "For all returned frames:\n" + sentence}
        revised_text = "For yellow-labelled returns only:\n" + sentence + "\nAll other returns go to the workroom."
        revised_bytes = revised_text.encode()
        revised = {**original, "text": revised_text, "excerpts": [
            {"startByte": 128, "endByte": 128 + len(revised_bytes), "text": revised_text,
             "sha256": hashlib.sha256(revised_bytes).hexdigest()}]}
        inbox.receive(self.path, "old-route", original)
        request = reconciliation("old-route")
        claim, = request["analysis"]["assertions"]
        claim.update(text="All returned frames go to the east counter.", evidence=[{"source": "old-route", "quote": sentence}])
        inbox.commit(self.path, "record-old-route", **request)
        inbox.receive(self.path, "new-route", revised)
        physical = self.path.read_bytes()
        comparison = inbox.compare_sources(self.path, "old-route", "new-route", citations_only=True, pending_after=True)
        check = comparison["version_quote_check"]
        row, = check["claims"]
        self.assertEqual((row["checked_quotes"], row["not_observed_quotes"]), (1, 0))
        self.assertIn("not support or supersession", check["boundary"])
        self.assertNotIn("after_source_record_sha256", check)

        # The exact sentence passes a citation check even for the unsupported, broader reading.
        wrong = reconciliation("new-route", base_position=1, revision=1)
        broad, = wrong["analysis"]["assertions"]
        broad.update(text=claim["text"], evidence=[{"source": "new-route", "quote": sentence}])
        prepared = inbox.prepare_batch(self.path, ["new-route"])
        inspected = inbox.inspect_batch(self.path, prepared, {key: wrong[key] for key in ("patch", "analysis", "route")})
        self.assertEqual(inspected["status"], "inspected-in-isolated-copy")
        self.assertEqual(inspected["semantic_judgment"], "not-evaluated")
        # Never apply the control: the retained qualifier excludes an unlabelled frame.
        self.assertEqual(inbox.browse(self.path, "inventory")["claims"], [claim])
        self.assertEqual(inbox.source_usage(self.path, "new-route")["status"], "pending")
        self.assertEqual(inbox.evidence(self.path, claim["id"])["citations"][0]["source"], "old-route")
        self.assertEqual(self.path.read_bytes(), physical)

        # Review the retained context, not just the matching sentence.
        yellow_quote = revised_text.rsplit("\n", 1)[0]
        yellow = {**claim, "id": "yellow-route", "text": yellow_quote, "scope": "yellow-labelled frame returns",
                  "evidence": [{"source": "new-route", "quote": yellow_quote}, *claim["evidence"]]}
        other = {**claim, "id": "other-route", "text": "Returned frames without a yellow label go to the workroom.",
                 "scope": "frame returns without yellow labels", "evidence": [{"source": "new-route", "quote": revised_text}]}
        reviewed = {"route": {"action": "analyze"}, "analysis": {"assertions": [yellow, other]},
                    "patch": {"baseRevision": 1, "rationale": "Distinguish the two routes in the revised notice.",
                              "operations": [{"op": "add", "assertion": row} for row in (yellow, other)] + [
                                  {"op": "retire", "id": claim["id"], "replacement": yellow["id"],
                                   "reason": "Retain access to the old wording without extending the new rule."}],
                              "accounting": {"new-route": {"mode": "represented", "claims": [yellow["id"], other["id"]],
                                                           "reason": "Both routes cite the revised passage."}}}}
        report = inbox.inspect_batch(self.path, prepared, reviewed)
        applied = inbox.apply_batch(self.path, "record-scoped-correction", report, inspection_sha256=report["inspection_sha256"])
        self.assertEqual(inbox.browse(self.path, "inventory")["claims"], [])
        self.assertEqual(inbox.browse(self.path, yellow["scope"])["claims"], [yellow])
        self.assertEqual(inbox.browse(self.path, other["scope"])["claims"], [other])
        self.assertEqual(inbox.browse(self.path, "inventory", at_position=1)["claims"], [claim])
        self.assertEqual(inbox.discover(self.path, "east counter", scope="inventory")["hits"], [])
        trail = inbox.evidence(self.path, claim["id"], locate_quotes=True, follow_reference=True)
        self.assertEqual((trail["status"], trail["claim"]), ("historical-claim", claim))
        self.assertEqual(trail["reference_path"], [claim["id"], yellow["id"]])
        self.assertEqual(trail["resolved_reference"]["claim"], yellow)
        for result, expected in ((trail, sentence), (trail["resolved_reference"], yellow_quote),
                                 (inbox.evidence(self.path, other["id"], locate_quotes=True), revised_text)):
            citation = result["citations"][0]
            location, = citation["quote_locations"]["matches"]
            span = inbox.source_span(self.path, citation["source"], start=location["startByte"], end=location["endByte"],
                                     expected_source_record_sha256=citation["source_record_sha256"], at_position=applied["position"])
            self.assertEqual((span["status"], span["quote"]), ("source-span", expected))

        citation = trail["resolved_reference"]["citations"][0]
        location, = citation["quote_locations"]["matches"]

        def open_qualifier(position=None):
            return inbox.source_span(self.path, citation["source"], start=location["startByte"], end=location["endByte"],
                                     expected_source_record_sha256=citation["source_record_sha256"], at_position=position)

        restored = inbox.restore(self.path, "undo-scoped-correction", base_position=applied["position"], request={
            "baseRevision": applied["revision"], "targetPosition": 1, "reason": "Check recovery of the original scope."})
        live = inbox.browse(self.path, "inventory")
        self.assertEqual((live["claims"], live["pending"]), ([claim], ["new-route"]))
        self.assertEqual(inbox.browse(self.path, yellow["scope"])["claims"], [])
        self.assertEqual(inbox.browse(self.path, other["scope"])["claims"], [])
        held = open_qualifier()
        self.assertEqual(held["status"], "pending")
        self.assertNotIn("quote", held)
        pinned = open_qualifier(applied["position"])
        self.assertEqual((pinned["status"], pinned["quote"]), ("source-span", yellow_quote))
        self.assertIsNone(pinned["positions"]["intake"])
        pending_check = inbox.compare_sources(self.path, "old-route", "new-route", citations_only=True, pending_after=True)
        self.assertEqual(pending_check["version_quote_check"], check)

        inbox.replay(self.path, "replay-scoped-correction", base_position=restored["position"], journal_position=1,
                     base_revision=restored["revision"])
        self.assertEqual(inbox.browse(self.path, "inventory")["claims"], [])
        self.assertEqual(inbox.browse(self.path, yellow["scope"])["claims"], [yellow])
        self.assertEqual(inbox.browse(self.path, other["scope"])["claims"], [other])
        replayed = inbox.evidence(self.path, claim["id"], locate_quotes=True, follow_reference=True)
        self.assertEqual((replayed["claim"], replayed["reference_path"], replayed["citations"]),
                         (claim, trail["reference_path"], trail["citations"]))
        reopened = open_qualifier()
        self.assertEqual((reopened["status"], reopened["quote"]), ("source-span", yellow_quote))
        self.assertEqual(open_qualifier(applied["position"]), pinned)
        self.assertEqual(inbox.evidence(self.path, broad["id"])["status"], "unknown-claim")

    def test_batch_receipts_survive_lost_acknowledgment_and_redelivery(self):
        records = [{"source_id": key, "source": SOURCE} for key in ("later", "earlier")]
        artifact = self.path.with_suffix(".json")
        artifact.write_text(json.dumps(records))
        with patch.object(inbox, "_sync_directory", side_effect=OSError("lost acknowledgment")):
            with self.assertRaisesRegex(OSError, "lost acknowledgment"):
                inbox.receive_batch(self.path, records)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "receive-batch", "--sources", str(artifact)]), 0)
        self.assertEqual(json.loads(output.getvalue()), [
            {"source_id": "later", "position": 1, "status": "received-pending"},
            {"source_id": "earlier", "position": 2, "status": "received-pending"},
        ])
        saved = inbox.snapshot(self.path)
        self.assertEqual(saved["reconciliation_position"], 0)
        self.assertEqual(list(saved["state"]["received"]), ["later", "earlier"])
        self.assertEqual(saved["state"]["processed"], [])
        self.assertEqual(inbox.activity(self.path)["positions"], (0, 2))

    def test_pending_tracks_reconciliation_not_projection(self):
        inbox.receive_batch(self.path, [{"source_id": key, "source": SOURCE} for key in ("count-two", "count-one")])
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "pending", "--limit", "1"]), 0)
        limited = json.loads(output.getvalue())
        self.assertEqual(limited, {"positions": {"reconciliation": 0, "intake": 2},
                                   "pending_count": 2, "pending": [{"position": 1, "source_id": "count-two"}],
                                   "truncated": True})
        self.assertNotIn(SOURCE["text"], output.getvalue())
        self.assertEqual(self.path.read_bytes(), physical)
        inbox.refresh_projection(self.path)
        self.assertEqual(inbox.pending(self.path, limit=1), limited)
        inbox.commit(self.path, "apply-two", **reconciliation("count-two"))
        self.assertEqual(inbox.projection(self.path)["status"], "behind")
        self.assertEqual(inbox.pending(self.path), {"positions": {"reconciliation": 1, "intake": 2},
                                                  "pending_count": 1, "pending": [{"position": 2, "source_id": "count-one"}],
                                                  "truncated": False})
        inbox.restore(self.path, "undo-two", base_position=1,
                      request={"baseRevision": 1, "targetPosition": 0, "reason": "Return to pending."})
        self.assertEqual(inbox.pending(self.path)["pending_count"], 2)
        with self.assertRaisesRegex(ValueError, "between 1 and 256"):
            inbox.pending(self.path, limit=0)

    def test_prepare_batch_withholds_other_pending_text_and_fences_commit(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive_batch(self.path, [
            {"source_id": "count-two", "source": SOURCE},
            {"source_id": "unselected", "source": {**SOURCE, "text": "Unselected pending canary."}},
        ])
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "prepare-batch", "--source-id", "count-two"]), 0)
        preview = json.loads(output.getvalue())
        self.assertNotIn("Unselected pending canary.", output.getvalue())
        self.assertEqual(preview["incoming"], {"count-two": SOURCE})
        self.assertEqual(preview["cited_sources"], {"count-one": SOURCE})
        self.assertEqual(preview["other_pending_count"], 1)
        self.assertEqual(preview["base_revision"], 1)
        self.assertEqual(self.path.read_bytes(), physical)
        for ids in (["count-one"], ["unknown"], ["count-two", "count-two"]):
            with self.assertRaises(ValueError):
                inbox.prepare_batch(self.path, ids)
        with patch.object(inbox, "MAX_PREPARATION_BYTES", 1), self.assertRaisesRegex(ValueError, "no evidence was trimmed"):
            inbox.prepare_batch(self.path, ["count-two"])

        def request(prepared):
            return {**reconciliation("count-two", base_position=1, revision=1), **prepared["commit_binding"]}

        inbox.receive(self.path, "late", SOURCE)
        with self.assertRaisesRegex(ValueError, "state changed since inspection"):
            inbox.commit(self.path, "apply-two", **request(preview))
        self.assertEqual(inbox.activity(self.path)["rejections"], [])
        fresh = request(inbox.prepare_batch(self.path, ["count-two"]))
        receipt = inbox.commit(self.path, "apply-two", **fresh)
        self.assertEqual(inbox.commit(self.path, "apply-two", **fresh), receipt)
        self.assertEqual([row["source_id"] for row in inbox.pending(self.path)["pending"]], ["unselected", "late"])

    def test_inspect_batch_previews_exact_request_without_writing(self):
        inbox.receive(self.path, "count-one", SOURCE)
        prepared = inbox.prepare_batch(self.path, ["count-one"])
        proposal = {key: value for key, value in reconciliation().items() if key in {"patch", "analysis", "route"}}
        paths = [self.path.with_suffix(suffix) for suffix in (".prepared.json", ".proposal.json")]
        for path, value in zip(paths, (prepared, proposal)):
            path.write_text(json.dumps(value))
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "inspect-batch", "--prepared", str(paths[0]),
                                         "--proposal", str(paths[1])]), 0)
        inspected = json.loads(output.getvalue())
        self.assertEqual(inspected["before"]["claims"], [])
        self.assertEqual(inspected["after"]["claims"], ["claim-count-one"])
        self.assertEqual(inspected["semantic_judgment"], "not-evaluated")
        self.assertEqual(inspected["request"], {**prepared["commit_binding"], **proposal})
        tampered = {**prepared, "current_claims": ["changed"]}
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            inbox.inspect_batch(self.path, tampered, proposal)
        self.assertEqual(self.path.read_bytes(), physical)
        digest = inspected["inspection_sha256"]
        fingerprints = inspected["validator_sha256"]
        self.assertIn("experiments/workbench/contracts.cue", fingerprints)
        changed = {**fingerprints, "scripts/workbench.py": "0" * 64}
        with patch.object(inbox, "_batch_validator_fingerprints", return_value=changed):
            with self.assertRaisesRegex(ValueError, "batch validator changed since inspection"):
                inbox.apply_batch(self.path, "apply-one", inspected, inspection_sha256=digest)
        self.assertEqual(self.path.read_bytes(), physical)
        edited = {**inspected, "after": {**inspected["after"], "claims": []}}
        with self.assertRaisesRegex(ValueError, "exact batch inspection hash"):
            inbox.apply_batch(self.path, "apply-one", edited, inspection_sha256=digest)
        with self.assertRaisesRegex(ValueError, "exact batch inspection hash"):
            inbox.apply_batch(self.path, "apply-one", inspected, inspection_sha256="wrong")
        self.assertEqual(self.path.read_bytes(), physical)
        inbox.receive(self.path, "late", SOURCE)
        with self.assertRaisesRegex(ValueError, "state changed since inspection"):
            inbox.apply_batch(self.path, "apply-one", inspected, inspection_sha256=digest)
        self.assertEqual(inbox.snapshot(self.path)["reconciliation_position"], 0)
        self.assertEqual(inbox.activity(self.path)["rejections"], [])
        prepared = inbox.prepare_batch(self.path, ["count-one"])
        inspected = inbox.inspect_batch(self.path, prepared, proposal)
        alternative = inbox.inspect_batch(self.path, prepared, proposal, query="lanterns")
        self.assertEqual(inspected["request"], alternative["request"])
        digest = inspected["inspection_sha256"]
        self.assertNotEqual(digest, alternative["inspection_sha256"])
        artifact = self.path.with_suffix(".inspection.json")
        artifact.write_text(json.dumps(inspected, indent=2))
        with patch.object(inbox, "_sync_directory", side_effect=OSError("lost acknowledgment")):
            with self.assertRaisesRegex(OSError, "lost acknowledgment"):
                inbox.apply_batch(self.path, "apply-one", inspected, inspection_sha256=digest)
        self.assertEqual(inbox.explain(self.path, 1)["inspection_sha256"], digest)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "apply-batch", "--inspection", str(artifact),
                                         "--sha256", digest, "--operation-id", "apply-one"]), 0)
        receipt = json.loads(output.getvalue())
        self.assertEqual(wb.project(inbox.snapshot(self.path)["state"]), inspected["after"])
        self.assertEqual(receipt["inspection_sha256"], digest)
        self.assertEqual(inbox.explain(self.path, 1)["inspection_sha256"], digest)
        physical = self.path.read_bytes()
        expected = {"status": "matches-recorded-inspection", "position": 1,
                    "operation_id": "apply-one", "inspection_sha256": digest}
        for selection in ([], ["--position", "1"]):
            with redirect_stdout(io.StringIO()) as verified:
                self.assertEqual(inbox.main(["--db", str(self.path), "verify-inspection", "--inspection",
                                             str(artifact), *selection]), 0)
            self.assertEqual(json.loads(verified.getvalue()), expected)
        with self.assertRaisesRegex(ValueError, "no inspection recorded"):
            inbox.verify_inspection(self.path, None, alternative)
        with self.assertRaisesRegex(ValueError, "does not match"):
            inbox.verify_inspection(self.path, None, {**inspected, "after": None})
        with self.assertRaisesRegex(ValueError, "does not match"):
            inbox.verify_inspection(self.path, 1, {**inspected, "after": None})
        with self.assertRaisesRegex(ValueError, "no inspection recorded"):
            inbox.verify_inspection(self.path, 2, inspected)
        self.assertEqual(inbox.apply_batch(self.path, "apply-one", inspected, inspection_sha256=digest), receipt)
        with self.assertRaisesRegex(ValueError, "operation identity reused with different content"):
            inbox.apply_batch(self.path, "apply-one", alternative, inspection_sha256=alternative["inspection_sha256"])
        with self.assertRaisesRegex(ValueError, "operation identity reused with different content"):
            inbox.commit(self.path, "apply-one", **inspected["request"])
        self.assertEqual(self.path.read_bytes(), physical)

    def test_inspect_batch_reports_reader_scope_loss_without_changing_request(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "count-two", SOURCE)
        prepared = inbox.prepare_batch(self.path, ["count-two"])
        request = reconciliation("count-two", base_position=1, revision=1)
        claim, = request["analysis"]["assertions"]
        claim["scope"] = "storage inventory"
        claim["evidence"].append({"source": "count-one", "quote": "lanterns twice"})
        request["patch"]["operations"].append({"op": "retire", "id": "claim-count-one",
                                                "replacement": claim["id"], "reason": "Replace the scoped entry."})
        proposal = {key: request[key] for key in ("patch", "analysis", "route")}
        physical = self.path.read_bytes()
        plain = inbox.inspect_batch(self.path, prepared, proposal)
        compared = inbox.inspect_batch(self.path, prepared, proposal, query="lanterns", scope="inventory")
        self.assertEqual(compared["request"], plain["request"])
        self.assertNotEqual(compared["inspection_sha256"], plain["inspection_sha256"])
        self.assertEqual(compared["scope_impact"]["added_active_scopes"], ["storage inventory"])
        self.assertEqual(compared["scope_impact"]["lost_active_scopes"],
                         [{"scope": "inventory", "historical_claim_ids": ["claim-count-one"]}])
        self.assertEqual(compared["citation_impact"]["changes"], [{
            "retired_claim_id": "claim-count-one", "replacement_id": "claim-count-two",
            "missing_exact_citations": [{"source": "count-one", "quote": SOURCE["text"]}],
        }])
        comparison = compared["reader_comparison"]
        self.assertEqual(comparison["lost_hit_ids"], ["claim-count-one"])
        self.assertEqual(comparison["after"]["hits"], [])
        self.assertEqual(compared["semantic_judgment"], "not-evaluated")
        scoped = inbox.inspect_batch(self.path, prepared, proposal, scope="inventory")
        self.assertEqual(scoped["request"], plain["request"])
        self.assertNotEqual(scoped["inspection_sha256"], plain["inspection_sha256"])
        preview = scoped["reader_comparison"]
        self.assertEqual(preview["removed_claim_ids"], ["claim-count-one"])
        self.assertEqual(preview["added_claim_ids"], [])
        self.assertEqual(preview["after"]["claims"], [])
        self.assertEqual(self.path.read_bytes(), physical)
        receipt = inbox.apply_batch(self.path, "scope-change", scoped, inspection_sha256=scoped["inspection_sha256"])
        recorded = inbox.compare(self.path, scope="inventory", from_position=1, to_position=receipt["position"])
        for side in ("before", "after"):
            self.assertIsNone(recorded[side]["pending"])
            self.assertEqual({k: v for k, v in recorded[side].items() if k in preview[side] and k != "pending"},
                             {k: v for k, v in preview[side].items() if k != "pending"})
        for key in ("removed_claim_ids", "added_claim_ids", "historical_access"):
            self.assertEqual(recorded[key], preview[key])
        historical, = inbox.discover(self.path, scope_history="inventory", at_position=receipt["position"])["records"]
        self.assertEqual(preview["historical_access"], [{"claim_id": historical["historical"]["id"],
                                                         "current_reference": historical["current_reference"]}])
        self.assertEqual(historical["current_reference"], {"id": "claim-count-two", "scope": "storage inventory"})

    def test_projection_echo_chooser_preserves_guidance_and_recovery(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        echo = {**SOURCE, "kind": "projection", "anchor": "fixture://handbook/1", "derivedFrom": ["count-one"]}
        inbox.receive(self.path, "echo", echo)
        controls = {
            "edited": {**echo, "text": "Count the lanterns once."},
            "new-scope": {**echo, "scope": "warehouse inventory"},
            "missing-parent": {**echo, "derivedFrom": ["absent-source"]},
            "new-context": {**echo, "replyTo": "count-one"},
            "another-document": {**echo, "kind": "document"},
        }
        inbox.receive_batch(self.path, [{"source_id": key, "source": source} for key, source in controls.items()])
        physical = self.path.read_bytes()
        for key in controls:
            with self.subTest(source=key):
                self.assertIsNone(inbox.preview_projection_echo(self.path, key))
        self.assertEqual(self.path.read_bytes(), physical)
        artifact = self.path.with_suffix(".inspection.json")
        args = ["--db", str(self.path), "preview-projection-echo", "--output", str(artifact), "--source-id"]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(inbox.main([*args, "edited"]), 0)
        self.assertFalse(artifact.exists())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main([*args, "echo"]), 0)
        report = json.loads(artifact.read_bytes())
        self.assertEqual(output.getvalue().strip(), report["inspection_sha256"])
        self.assertEqual(report["request"]["patch"]["operations"], [])
        self.assertEqual(report["request"]["patch"]["accounting"]["echo"]["basis"],
                         [{"source": "count-one", "quote": SOURCE["text"]}])
        self.assertEqual(self.path.read_bytes(), physical)
        before = inbox.snapshot(self.path)["state"]
        receipt = inbox.apply_batch(self.path, "process-exact-echo", report, inspection_sha256=report["inspection_sha256"])

        def check_processed():
            after = inbox.snapshot(self.path)["state"]
            self.assertEqual(after["claims"], before["claims"])
            self.assertEqual(after["history"], before["history"])
            self.assertEqual(set(after["processed"]), {"count-one", "echo"})
            self.assertEqual(set(after["received"]) - set(after["processed"]), set(controls))
            usage = inbox.source_usage(self.path, "echo", processing_history=True)
            self.assertEqual(usage["effective_processing"]["mode"], "dependent-no-op")
            self.assertEqual((usage["active"], usage["historical"]), ([], []))

        self.assertEqual(receipt["revision"], before["revision"])
        check_processed()
        restored = inbox.restore(self.path, "undo-exact-echo", base_position=receipt["position"], request={
            "baseRevision": receipt["revision"], "targetPosition": 1, "reason": "Reopen the echo."})
        self.assertEqual(inbox.source_usage(self.path, "echo")["status"], "pending")
        inbox.replay(self.path, "redo-exact-echo", base_position=restored["position"], journal_position=1,
                     base_revision=restored["revision"])
        check_processed()

    def test_projection_echo_panel_selects_only_matching_pending_sources(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        echo = {**SOURCE, "kind": "projection", "derivedFrom": ["count-one"]}
        changed_text = "Use the revised count procedure."
        for key, fields in (("echo-1", {}), ("edited", {"text": changed_text}), ("echo-2", {}),
                            ("other-scope", {"scope": "warehouse inventory"}), ("unselected", {})):
            inbox.receive(self.path, key, {**echo, "anchor": f"fixture://projection/{key}", **fields})
        physical = self.path.read_bytes()
        with patch.object(inbox, "snapshot", wraps=inbox.snapshot) as snapshot:
            result = inbox.preview_projection_echoes(self.path, ["echo-1", "edited", "echo-2", "other-scope"])
            snapshot.assert_called_once_with(self.path)
        self.assertEqual((result["eligible_ids"], result["held_ids"]), (["echo-1", "echo-2"], ["edited", "other-scope"]))
        reasons = {key: "text-or-scope-mismatch" for key in ("edited", "other-scope")}
        self.assertEqual(result["held_reasons"], reasons)
        report = result["inspection"]
        request = report["request"]
        self.assertEqual(request["batch"], ["echo-1", "echo-2"])
        self.assertEqual(request["patch"]["operations"], [])
        self.assertEqual(len(request["analysis"]["assertions"]), 1)
        self.assertEqual(set(request["patch"]["accounting"]), {"echo-1", "echo-2"})
        self.assertNotIn(changed_text, json.dumps(result))
        self.assertEqual(inbox.preview_projection_echoes(self.path, ["edited"]),
                         {"eligible_ids": [], "held_ids": ["edited"], "held_reasons": {"edited": reasons["edited"]},
                          "inspection": None})
        self.assertEqual(self.path.read_bytes(), physical)

        artifact = self.path.with_suffix(".echo-panel.json")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "preview-projection-echoes", "--source-id", "echo-1",
                                         "--source-id", "edited", "--source-id", "echo-2", "--source-id", "other-scope",
                                         "--output", str(artifact)]), 0)
        self.assertEqual(json.loads(artifact.read_bytes()), report)
        self.assertEqual(json.loads(output.getvalue()), {"eligible_ids": ["echo-1", "echo-2"],
                                                         "held_ids": ["edited", "other-scope"], "held_reasons": reasons,
                                                         "inspection_sha256": report["inspection_sha256"]})
        self.assertEqual(self.path.read_bytes(), physical)
        before = inbox.snapshot(self.path)["state"]
        applied = inbox.apply_batch(self.path, "process-echo-panel", report, inspection_sha256=report["inspection_sha256"])
        after = inbox.snapshot(self.path)["state"]
        self.assertEqual((after["revision"], after["claims"], after["history"]),
                         (before["revision"], before["claims"], before["history"]))
        self.assertEqual(set(after["processed"]), {"count-one", "echo-1", "echo-2"})
        self.assertEqual(set(after["received"]) - set(after["processed"]), {"edited", "other-scope", "unselected"})
        for key in ("echo-1", "echo-2"):
            usage = inbox.source_usage(self.path, key, processing_history=True)
            self.assertEqual(usage["effective_processing"]["mode"], "dependent-no-op")
            self.assertEqual((usage["active"], usage["historical"]), ([], []))
        restored = inbox.restore(self.path, "undo-echo-panel", base_position=applied["position"], request={
            "baseRevision": applied["revision"], "targetPosition": 1, "reason": "Reopen the two projection receipts."})
        self.assertEqual(set(inbox.snapshot(self.path)["state"]["processed"]), {"count-one"})
        inbox.replay(self.path, "redo-echo-panel", base_position=restored["position"], journal_position=1,
                     base_revision=restored["revision"])
        replayed = inbox.snapshot(self.path)["state"]
        self.assertEqual((replayed["claims"], replayed["received"], replayed["processed"]),
                         (after["claims"], after["received"], after["processed"]))

    def test_matching_retained_excerpt_does_not_qualify_as_a_whole_source_echo(self):
        raw = SOURCE["text"].encode()
        start = 128
        excerpt = {**SOURCE, "anchor": "fixture://lantern/partial", "excerpts": [
            {"startByte": start, "endByte": start + len(raw), "text": SOURCE["text"],
             "sha256": hashlib.sha256(raw).hexdigest()}]}
        for index, (key, record) in enumerate((("count-one", SOURCE), ("partial", excerpt))):
            inbox.receive(self.path, key, record)
            inbox.commit(self.path, f"record-{key}", **reconciliation(key, base_position=index, revision=index))
            inbox.receive(self.path, f"echo-{key}", {**SOURCE, "kind": "projection",
                          "anchor": f"fixture://projection/{key}", "derivedFrom": [key]})

        citation, = inbox.evidence(self.path, "claim-partial", locate_quotes=True)["citations"]
        match, = citation["quote_locations"]["matches"]
        self.assertEqual(match, {"startByte": start, "endByte": start + len(raw)})
        span = inbox.source_span(self.path, "partial", start=start, end=start + len(raw),
                                 expected_source_record_sha256=citation["source_record_sha256"])
        self.assertEqual((span["status"], span["quote"]), ("source-span", SOURCE["text"]))
        physical = self.path.read_bytes()
        result = inbox.preview_projection_echoes(self.path, ["echo-partial", "echo-count-one"])
        self.assertEqual(result["eligible_ids"], ["echo-count-one"])
        self.assertEqual(result["held_reasons"], {"echo-partial": "input-not-a-whole-source"})
        report = result["inspection"]
        self.assertEqual(report["request"]["batch"], ["echo-count-one"])
        self.assertEqual(report["request"]["patch"]["accounting"]["echo-count-one"]["basis"],
                         [{"source": "count-one", "quote": SOURCE["text"]}])
        self.assertEqual(self.path.read_bytes(), physical)
        inbox.apply_batch(self.path, "account-for-whole-echo", report, inspection_sha256=report["inspection_sha256"])
        self.assertEqual(inbox.source_usage(self.path, "echo-partial")["status"], "pending")
        self.assertEqual(inbox.source_usage(self.path, "echo-count-one")["active"], [])
        self.assertEqual(inbox.evidence(self.path, "claim-partial", locate_quotes=True)["citations"], [citation])

    def test_echo_preview_prepares_only_the_matching_subset(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        echo = {**SOURCE, "kind": "projection", "derivedFrom": ["count-one"]}
        inbox.receive(self.path, "echo", {**echo, "anchor": "fixture://projection/echo"})
        marker = "Revised handbook paragraph."
        text = marker + "x" * inbox.MAX_PREPARATION_BYTES
        inbox.receive(self.path, "long-edit", {**echo, "anchor": "fixture://projection/long-edit", "text": text})
        physical = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "batch preparation exceeds local byte bound"):
            inbox.prepare_batch(self.path, ["echo", "long-edit"])

        mixed = inbox.preview_projection_echoes(self.path, ["long-edit", "echo"])
        self.assertEqual(mixed["eligible_ids"], ["echo"])
        self.assertEqual(mixed["held_reasons"], {"long-edit": "text-or-scope-mismatch"})
        self.assertEqual(mixed["inspection"], inbox.preview_projection_echo(self.path, "echo"))
        self.assertNotIn(marker, json.dumps(mixed))
        self.assertIsNone(inbox.preview_projection_echo(self.path, "long-edit"))
        with patch.object(inbox, "MAX_PREPARATION_BYTES", 1), self.assertRaisesRegex(ValueError, "no evidence was trimmed"):
            inbox.preview_projection_echoes(self.path, ["long-edit", "echo"])
        self.assertEqual(self.path.read_bytes(), physical)

    def test_accounting_for_one_echo_preserves_both_sides_of_a_disagreement(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        objection = {**SOURCE, "anchor": "fixture://lantern/objection", "text": "Count the lanterns once, not twice."}
        inbox.receive(self.path, "objection", objection)
        request = reconciliation("objection", base_position=1, revision=1)
        other, = request["analysis"]["assertions"]
        other.update(text=objection["text"], evidence=[{"source": "objection", "quote": objection["text"]}])
        inbox.commit(self.path, "record-objection", **request)
        inbox.receive(self.path, "echo", {**SOURCE, "kind": "projection", "anchor": "fixture://projection/disputed",
                                        "derivedFrom": ["count-one"]})
        prior = inbox.snapshot(self.path)["state"]
        before = inbox.discover(self.path, "lanterns", scope="inventory", match_details=True)["hits"]
        self.assertEqual({row["claim"]["id"] for row in before}, {"claim-count-one", "claim-objection"})

        selection = inbox.preview_projection_echoes(self.path, ["echo"])
        self.assertEqual(selection["eligible_ids"], ["echo"])
        report = selection["inspection"]
        self.assertEqual(report["request"]["patch"]["operations"], [])
        inbox.apply_batch(self.path, "account-for-echo", report, inspection_sha256=report["inspection_sha256"])
        after = inbox.snapshot(self.path)["state"]
        for field in ("claims", "history", "redirects", "revision"):
            self.assertEqual(after[field], prior[field])
        self.assertEqual(inbox.discover(self.path, "lanterns", scope="inventory", match_details=True)["hits"], before)
        usage = inbox.source_usage(self.path, "echo", processing_history=True)
        self.assertEqual((usage["active"], usage["historical"]), ([], []))
        disposition = usage["effective_processing"]
        self.assertEqual(disposition["mode"], "dependent-no-op")
        basis, = disposition["basis"]["citations"]
        self.assertEqual(basis["source_id"], "count-one")

    def test_echo_basis_keeps_original_claim_across_retirement_restore_and_replay(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "echo", {**SOURCE, "kind": "projection", "anchor": "fixture://projection/basis",
                                        "derivedFrom": ["count-one"]})
        report = inbox.preview_projection_echo(self.path, "echo")
        inbox.apply_batch(self.path, "process-echo", report, inspection_sha256=report["inspection_sha256"])

        def read_basis(membership, **options):
            physical = self.path.read_bytes()
            usage = inbox.source_usage(self.path, "echo", processing_history=True, **options)
            self.assertEqual((usage["status"], usage["active"], usage["historical"]), ("processed", [], []))
            self.assertEqual(usage["effective_processing"]["position"], 2)
            basis = usage["effective_processing"]["basis"]
            self.assertEqual(basis["recorded_claims"], [{"id": "claim-count-one", "membership": membership}])
            self.assertFalse(basis["recorded_claims_truncated"])
            self.assertEqual(self.path.read_bytes(), physical)
            return basis["citations"]

        original = read_basis("active")
        edit = {**SOURCE, "text": "Count the lanterns once, not twice.", "anchor": "fixture://lantern/correction"}
        inbox.receive(self.path, "correction", edit)
        request = reconciliation("correction", base_position=2, revision=1)
        updated, = request["analysis"]["assertions"]
        updated.update(text=edit["text"], evidence=[{"source": "correction", "quote": edit["text"]},
                                                   {"source": "count-one", "quote": SOURCE["text"]}])
        request["patch"]["operations"].append({"op": "retire", "id": "claim-count-one", "replacement": updated["id"],
                                                 "reason": "The correction changes the count."})
        corrected = inbox.commit(self.path, "record-correction", **request)
        self.assertEqual(read_basis("historical"), original)
        self.assertEqual(read_basis("active", at_position=2), original)
        citation, = original
        span, = citation["quote_locations"]["matches"]
        opened = inbox.source_span(self.path, citation["source_id"], start=span["startByte"], end=span["endByte"],
                                   expected_source_record_sha256=citation["source_record_sha256"])
        self.assertEqual((opened["status"], opened["quote"]), ("source-span", SOURCE["text"]))

        restored = inbox.restore(self.path, "undo-correction", base_position=corrected["position"], request={
            "baseRevision": corrected["revision"], "targetPosition": 2, "reason": "Restore the original active claim."})
        self.assertEqual(read_basis("active"), original)
        self.assertEqual(read_basis("historical", at_position=3), original)
        inbox.replay(self.path, "redo-correction", base_position=restored["position"], journal_position=2,
                     base_revision=restored["revision"])
        self.assertEqual(read_basis("historical"), original)

    def test_echo_inspection_is_stale_after_new_intake_without_reconciliation(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "echo", {**SOURCE, "kind": "projection", "anchor": "fixture://projection/exact",
                                        "derivedFrom": ["count-one"]})
        before = inbox.snapshot(self.path)
        old = inbox.preview_projection_echoes(self.path, ["echo"])["inspection"]
        later = {**SOURCE, "anchor": "fixture://inventory/later", "text": "A separate inventory process is under review."}
        inbox.receive(self.path, "later-note", later)
        pending = inbox.snapshot(self.path)
        self.assertEqual(pending["reconciliation_position"], before["reconciliation_position"])
        self.assertEqual(pending["state"]["revision"], before["state"]["revision"])
        physical = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "inbox state changed since inspection"):
            inbox.apply_batch(self.path, "stale-echo", old, inspection_sha256=old["inspection_sha256"])
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(inbox.source_usage(self.path, "echo")["status"], "pending")
        self.assertEqual(inbox.source_usage(self.path, "later-note")["status"], "pending")

        choice = inbox.preview_projection_echoes(self.path, ["echo"])
        self.assertEqual(choice["eligible_ids"], ["echo"])
        self.assertEqual(choice["held_ids"], [])  # The later note was not selected at all.
        fresh = choice["inspection"]
        self.assertEqual(fresh["request"]["base_position"], old["request"]["base_position"])
        self.assertNotEqual(fresh["request"]["expected_state_sha256"], old["request"]["expected_state_sha256"])
        self.assertEqual(fresh["request"]["patch"], old["request"]["patch"])
        self.assertNotIn(later["text"], json.dumps(choice))
        inbox.apply_batch(self.path, "fresh-echo", fresh, inspection_sha256=fresh["inspection_sha256"])
        after = inbox.snapshot(self.path)["state"]
        self.assertEqual(after["claims"], pending["state"]["claims"])
        self.assertEqual(after["received"], pending["state"]["received"])
        self.assertEqual(set(after["processed"]), {"count-one", "echo"})
        self.assertEqual(inbox.source_usage(self.path, "later-note")["status"], "pending")

    def test_grouped_discovery_does_not_resolve_ambiguous_echo_basis(self):
        inbox.receive(self.path, "count-one", SOURCE)
        request = reconciliation()
        original, = request["analysis"]["assertions"]
        duplicate = {**original, "id": "duplicate-count"}
        request["analysis"]["assertions"].append(duplicate)
        request["patch"]["operations"].append({"op": "add", "assertion": duplicate})
        request["patch"]["accounting"]["count-one"]["claims"].append(duplicate["id"])
        inbox.commit(self.path, "record-two-identical-claims", **request)
        inbox.receive(self.path, "echo", {**SOURCE, "kind": "projection", "anchor": "fixture://projection/ambiguous",
                                        "derivedFrom": ["count-one"]})
        physical = self.path.read_bytes()
        plain = inbox.discover(self.path, "lanterns", scope="inventory")
        grouped = inbox.discover(self.path, "lanterns", scope="inventory", group_exact=True, limit=1)
        self.assertEqual([hit["claim"]["id"] for hit in plain["hits"]], [original["id"], duplicate["id"]])
        row, = grouped["hits"]
        self.assertEqual(row["claim"], original)
        self.assertEqual([match["claim_id"] for match in row["also_matched"]], [duplicate["id"]])
        result = inbox.preview_projection_echoes(self.path, ["echo"])
        self.assertEqual(result, {"eligible_ids": [], "held_ids": ["echo"],
                                  "held_reasons": {"echo": "ambiguous-active-match"}, "inspection": None})
        artifact = self.path.with_suffix(".ambiguous.json")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(inbox.main(["--db", str(self.path), "preview-projection-echoes", "--source-id", "echo",
                                         "--output", str(artifact)]), 0)
        self.assertFalse(artifact.exists())
        self.assertEqual(inbox.source_usage(self.path, "echo")["status"], "pending")
        for claim in (original, duplicate):
            self.assertEqual(inbox.evidence(self.path, claim["id"])["status"], "active-claim")
        self.assertEqual(self.path.read_bytes(), physical)

    def test_fresh_echo_panel_excludes_a_newly_retired_claim(self):
        racks = {**SOURCE, "anchor": "fixture://rack/count", "text": "Count the display racks before opening."}
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "rack-count", racks)
        rack_request = reconciliation("rack-count", base_position=1, revision=1)
        rack_claim, = rack_request["analysis"]["assertions"]
        rack_claim.update(text=racks["text"], evidence=[{"source": "rack-count", "quote": racks["text"]}])
        inbox.commit(self.path, "apply-rack", **rack_request)
        for key, source, parent in (("lantern-echo", SOURCE, "count-one"), ("rack-echo", racks, "rack-count")):
            inbox.receive(self.path, key, {**source, "kind": "projection", "anchor": f"fixture://echo/{key}",
                                          "derivedFrom": [parent]})
        selected = ["lantern-echo", "rack-echo"]
        old = inbox.preview_projection_echoes(self.path, selected)["inspection"]
        self.assertEqual(old["request"]["batch"], selected)

        correction = {**SOURCE, "text": "Count the lanterns once, not twice.", "anchor": "fixture://lantern/thread/2"}
        inbox.receive(self.path, "correction", correction)
        request = reconciliation("correction", base_position=2, revision=2)
        updated, = request["analysis"]["assertions"]
        updated.update(text="Count the lanterns once.", evidence=[{"source": "correction", "quote": correction["text"]},
                                                                  {"source": "count-one", "quote": SOURCE["text"]}])
        request["patch"]["operations"].append({"op": "retire", "id": "claim-count-one", "replacement": updated["id"],
                                                 "reason": "Preserve the old evidence while recording the corrected count."})
        inbox.commit(self.path, "adopt-correction", **request)
        physical = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "stale reconciliation position"):
            inbox.apply_batch(self.path, "obsolete-selection", old, inspection_sha256=old["inspection_sha256"])
        fresh = inbox.preview_projection_echoes(self.path, selected)
        self.assertEqual(fresh["eligible_ids"], ["rack-echo"])
        self.assertEqual(fresh["held_reasons"], {"lantern-echo": "no-exact-active-match"})
        self.assertEqual(self.path.read_bytes(), physical)
        report = fresh["inspection"]
        self.assertEqual(report["request"]["batch"], ["rack-echo"])
        inbox.apply_batch(self.path, "fresh-selection", report, inspection_sha256=report["inspection_sha256"])
        self.assertEqual(inbox.source_usage(self.path, "lantern-echo")["status"], "pending")
        self.assertEqual(inbox.source_usage(self.path, "rack-echo")["status"], "processed")
        self.assertEqual(inbox.evidence(self.path, "claim-count-one")["status"], "historical-claim")

    def test_rendered_echo_requires_the_matching_claim_to_remain_active(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        before = inbox.snapshot(self.path)["state"]
        handbook = wb.project(before, title="Lantern inventory")["handbook"]
        line, = (line for line in handbook.splitlines() if line.startswith("- **inventory** (expressed): "))
        sentence = line.removeprefix("- **inventory** (expressed): ").split(" Sources: ", 1)[0]
        echo = {**SOURCE, "text": sentence, "kind": "projection", "anchor": "fixture://handbook/first",
                "derivedFrom": ["count-one"]}
        inbox.receive(self.path, "old-sentence", echo)
        inbox.receive(self.path, "full-handbook", {**echo, "text": handbook, "anchor": "fixture://handbook/full"})
        inspected = inbox.preview_projection_echo(self.path, "old-sentence")
        self.assertEqual(inspected["request"]["base_position"], 1)
        self.assertEqual(inspected["request"]["patch"]["operations"], [])
        self.assertIsNone(inbox.preview_projection_echo(self.path, "full-handbook"))

        correction = {**SOURCE, "text": "Count the lanterns once, not twice.", "anchor": "fixture://lantern/thread/2"}
        inbox.receive(self.path, "correction", correction)
        request = reconciliation("correction", base_position=1, revision=1)
        updated, = request["analysis"]["assertions"]
        updated.update(text="Count the lanterns once.", evidence=[{"source": "correction", "quote": correction["text"]},
                                                                  {"source": "count-one", "quote": sentence}])
        request["patch"]["operations"].append({"op": "retire", "id": "claim-count-one", "replacement": updated["id"],
                                                 "reason": "Preserve the original evidence but adopt the corrected count."})
        inbox.commit(self.path, "adopt-correction", **request)
        self.assertEqual(inbox.browse(self.path, "inventory")["claims"], [updated])
        self.assertEqual(inbox.show_source(self.path, "count-one")["status"], "processed")
        physical = self.path.read_bytes()
        self.assertIsNone(inbox.preview_projection_echo(self.path, "old-sentence"))
        with self.assertRaisesRegex(ValueError, "stale reconciliation position"):
            inbox.apply_batch(self.path, "reject-stale-echo", inspected, inspection_sha256=inspected["inspection_sha256"])
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(inbox.source_usage(self.path, "old-sentence")["status"], "pending")
        self.assertEqual(inbox.evidence(self.path, "claim-count-one")["status"], "historical-claim")

        restored = inbox.restore(self.path, "undo-correction", base_position=2, request={
            "baseRevision": 2, "targetPosition": 1, "reason": "Recover the handbook's original guidance."})
        fresh = inbox.preview_projection_echo(self.path, "old-sentence")
        self.assertEqual(fresh["request"]["base_position"], restored["position"])
        self.assertNotEqual(fresh["inspection_sha256"], inspected["inspection_sha256"])
        self.assertIsNone(inbox.preview_projection_echo(self.path, "full-handbook"))
        inbox.replay(self.path, "replay-correction", base_position=restored["position"], journal_position=1,
                     base_revision=restored["revision"])
        self.assertIsNone(inbox.preview_projection_echo(self.path, "old-sentence"))
        self.assertEqual(inbox.browse(self.path, "inventory")["claims"], [updated])

    def test_edited_projection_requires_separate_evidence_for_a_guidance_change(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        changed = "Correction: count the lanterns once, not twice."
        edited = {**SOURCE, "kind": "projection", "text": changed, "anchor": "fixture://handbook/edited",
                  "derivedFrom": ["count-one"]}
        inbox.receive(self.path, "edited-handbook", edited)
        self.assertIsNone(inbox.preview_projection_echo(self.path, "edited-handbook"))
        request = reconciliation("edited-handbook", base_position=1, revision=1)
        assertion, = request["analysis"]["assertions"]
        assertion.update(text=changed, evidence=[{"source": "edited-handbook", "quote": changed}])
        prepared = inbox.prepare_batch(self.path, ["edited-handbook"])
        physical = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "derived projections cannot corroborate canonical claims"):
            inbox.inspect_batch(self.path, prepared, {k: request[k] for k in ("patch", "analysis", "route")})
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(inbox.source_usage(self.path, "edited-handbook")["status"], "pending")
        self.assertEqual(inbox.browse(self.path, "inventory")["claims"][0]["text"], SOURCE["text"])

        # The separately received human correction is the new evidence, not the handbook.
        note = {**SOURCE, "text": changed, "anchor": "fixture://lantern/correction",
                "attributedTo": {"id": "fixture-inventory-lead", "label": "Inventory lead", "basis": "Synthetic notice author"}}
        inbox.receive(self.path, "human-correction", note)
        request = reconciliation("human-correction", base_position=1, revision=1)
        corrected, = request["analysis"]["assertions"]
        corrected.update(text=changed, evidence=[{"source": "human-correction", "quote": changed},
                                                 {"source": "count-one", "quote": SOURCE["text"]}])
        request["patch"]["operations"].append({"op": "retire", "id": "claim-count-one", "replacement": corrected["id"],
                                                 "reason": "Record the human correction and preserve the original citation."})
        reviewed = inbox.inspect_batch(self.path, inbox.prepare_batch(self.path, ["human-correction"]),
                                       {k: request[k] for k in ("patch", "analysis", "route")})
        inbox.apply_batch(self.path, "record-human-correction", reviewed, inspection_sha256=reviewed["inspection_sha256"])
        self.assertEqual(inbox.browse(self.path, "inventory")["claims"], [corrected])
        self.assertEqual(inbox.show_source(self.path, "human-correction")["record"]["attributedTo"], note["attributedTo"])
        self.assertEqual(inbox.evidence(self.path, "claim-count-one")["status"], "historical-claim")
        self.assertIsNone(inbox.preview_projection_echo(self.path, "edited-handbook"))

        # A new projection declaring the corrected source can be accounted for safely.
        inbox.receive(self.path, "fresh-copy", {**edited, "anchor": "fixture://handbook/corrected",
                                               "derivedFrom": ["human-correction"]})
        echo = inbox.preview_projection_echo(self.path, "fresh-copy")
        inbox.apply_batch(self.path, "process-fresh-copy", echo, inspection_sha256=echo["inspection_sha256"])
        self.assertEqual(inbox.browse(self.path, "inventory")["claims"], [corrected])
        copy = inbox.source_usage(self.path, "fresh-copy", processing_history=True)
        self.assertEqual((copy["active"], copy["historical"]), ([], []))
        basis, = copy["effective_processing"]["basis"]["citations"]
        self.assertEqual(basis["source_id"], "human-correction")
        self.assertEqual(inbox.source_usage(self.path, "edited-handbook")["status"], "pending")

    def test_inspect_batch_rehearses_processing_only_recovery(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "echo", SOURCE)
        prepared = inbox.prepare_batch(self.path, ["echo"])
        proposal = {"analysis": reconciliation()["analysis"], "route": {"action": "analyze"},
                    "patch": {"baseRevision": 1, "operations": [], "rationale": "Record coverage.",
                              "accounting": {"echo": {"mode": "dependent-no-op", "claims": ["claim-count-one"],
                                                      "reason": "Repeated wording.",
                                                      "basis": [{"source": "count-one", "quote": SOURCE["text"]}]}}}}
        physical = self.path.read_bytes()
        preview = inbox.inspect_batch(self.path, prepared, proposal)
        self.assertEqual(preview["before"]["claims"], preview["after"]["claims"])
        self.assertEqual(preview["before"]["revision"], preview["after"]["revision"])
        self.assertIn("unreconciled", preview["before"]["handbook"])
        self.assertNotIn("unreconciled", preview["after"]["handbook"])
        self.assertEqual(preview["recovery"], {"status": "exercised-in-isolated-copy", "target_prefix": 1,
                                               "replayed_position": 2})
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(inbox.pending(self.path)["pending_count"], 1)

    def test_source_search_disposition_follows_selected_branch_after_restore_and_replay(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "echo", SOURCE)
        inbox.commit(self.path, "apply-echo", base_position=1, batch=["echo"], analysis=reconciliation()["analysis"],
                     route={"action": "analyze"}, patch={"baseRevision": 1, "operations": [], "rationale": "Record coverage.",
                         "accounting": {"echo": {"mode": "dependent-no-op", "claims": ["claim-count-one"],
                                                 "reason": "Repeated wording.",
                                                 "basis": [{"source": "count-one", "quote": SOURCE["text"]}]}}})

        def search(position=None):
            return inbox.search_sources(self.path, "lanterns", source_id="echo", with_usage=True, at_position=position)

        first = {"position": 2, "kind": "processing-only", "mode": "dependent-no-op"}
        self.assertEqual(search()["hits"][0]["processing"], first)
        back = inbox.restore(self.path, "undo-first-accounting", base_position=2, request={
            "baseRevision": 1, "targetPosition": 1, "reason": "Reopen processing."})
        pending = search()
        self.assertEqual(pending["selected_source"]["status"], "pending")
        self.assertEqual(pending["hits"], [])
        self.assertIsNone(inbox.source_usage(self.path, "echo", processing_history=True)["effective_processing"])
        inbox.commit(self.path, "different-accounting", **reconciliation("echo", base_position=back["position"],
                                                                        revision=back["revision"]))
        represented = {"position": 4, "kind": "patch", "mode": "represented"}
        self.assertEqual(search()["hits"][0]["processing"], represented)
        self.assertEqual(inbox.source_usage(self.path, "echo", processing_history=True)["effective_processing"], represented)
        restored = inbox.restore(self.path, "return-to-first-accounting", base_position=4, request={
            "baseRevision": 3, "targetPosition": 2, "reason": "Recover the original disposition."})
        self.assertEqual(search()["hits"][0]["processing"], first)
        self.assertEqual(search()["hits"][0]["usage"]["historical"]["claims"][0]["id"], "claim-echo")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "source-usage", "--source-id", "echo",
                                         "--processing-history"]), 0)
        usage = json.loads(output.getvalue())
        basis = usage["effective_processing"]["basis"]
        citation, = basis["citations"]
        match, = citation["quote_locations"]["matches"]
        self.assertEqual(citation["source_id"], "count-one")
        self.assertEqual(citation["source_record_sha256"], inbox.source_record_digest("count-one", SOURCE))
        self.assertFalse(basis["truncated"])
        self.assertNotIn(SOURCE["text"], output.getvalue())
        span = inbox.source_span(self.path, citation["source_id"], start=match["startByte"], end=match["endByte"],
                                 expected_source_record_sha256=citation["source_record_sha256"],
                                 at_position=usage["positions"]["reconciliation"])
        self.assertEqual((span["status"], span["quote"]), ("source-span", SOURCE["text"]))
        self.assertEqual(usage["active"], [])  # An accounting basis is not a citation to echo.
        reopened = inbox.restore(self.path, "reopen-for-replay", base_position=restored["position"], request={
            "baseRevision": restored["revision"], "targetPosition": 1, "reason": "Replay the original receipt."})
        inbox.replay(self.path, "redo-first-accounting", base_position=reopened["position"], journal_position=1,
                     base_revision=reopened["revision"])
        physical = self.path.read_bytes()
        self.assertEqual(search()["hits"][0]["processing"], {**first, "kind": "replay", "position": 7})
        self.assertEqual(search(2)["hits"][0]["processing"], first)
        self.assertEqual(inbox.source_usage(self.path, "echo", processing_history=True)["effective_processing"],
                         {**first, "position": 7, "kind": "replay", "basis": basis})
        self.assertEqual(inbox.source_usage(self.path, "echo", at_position=2, processing_history=True)["effective_processing"],
                         {**first, "basis": basis})
        plain, = inbox.search_sources(self.path, "lanterns", source_id="echo")["hits"]
        self.assertNotIn("processing", plain)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "search-sources", "--source-id", "echo", "--query", "lanterns",
                                         "--format", "text", "--at-position", "2"]), 0)
        self.assertIn("Recorded disposition: dependent-no-op at position 2 (processing-only).", output.getvalue())
        self.assertIn("not current support", output.getvalue())
        self.assertEqual(self.path.read_bytes(), physical)

    def test_inspect_batch_rejects_unshown_processed_citation(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "echo", SOURCE)
        disposition = {"mode": "dependent-no-op", "claims": ["claim-count-one"], "reason": "Repeated wording.",
                       "basis": [{"source": "count-one", "quote": SOURCE["text"]}]}
        inbox.commit(self.path, "apply-echo", base_position=1, batch=["echo"], analysis=reconciliation()["analysis"],
                     route={"action": "analyze"}, patch={"baseRevision": 1, "operations": [], "rationale": "Record coverage.",
                                                          "accounting": {"echo": disposition}})
        inbox.receive(self.path, "count-two", {**SOURCE, "replyTo": "echo"})
        inbox.receive(self.path, "unselected-pending", SOURCE)
        prepared = inbox.prepare_batch(self.path, ["count-two"])
        self.assertNotIn("echo", prepared["cited_sources"])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "search-sources", "--query", "lanterns twice", "--limit", "1"]), 0)
        search = json.loads(output.getvalue())
        self.assertEqual(search["matching_sources"], 2)
        self.assertTrue(search["truncated"])
        self.assertEqual(search["hits"], [{"source_id": "count-one", "anchor": SOURCE["anchor"], "score": 2,
                                          "cited_by_active_claim": True}])
        self.assertNotIn(SOURCE["text"], output.getvalue())
        hits = inbox.search_sources(self.path, "lanterns twice")["hits"]
        self.assertEqual([(row["source_id"], row["cited_by_active_claim"]) for row in hits],
                         [("count-one", True), ("echo", False)])
        self.assertEqual([row["source_id"] for row in inbox.search_sources(self.path, "lanterns", at_position=1)["hits"]],
                         ["count-one"])
        self.assertEqual(prepared["reply_context"], {"echo": {"status": "processed", "anchor": SOURCE["anchor"],
                                                               "passages": [SOURCE["text"]]}})
        request = reconciliation("count-two", base_position=2, revision=1)
        claim, = request["analysis"]["assertions"]
        claim["evidence"].append({"source": "echo", "quote": SOURCE["text"]})
        proposal = {key: request[key] for key in ("patch", "analysis", "route")}
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "prepare-batch", "--source-id", "count-two",
                                         "--nominate-evidence"]), 0)
        nominated = json.loads(output.getvalue())
        self.assertEqual([hit["source_id"] for hit in nominated["evidence_nominations"]["hits"]], ["echo"])
        self.assertEqual(nominated["commit_binding"], prepared["commit_binding"])
        self.assertNotIn("additional_evidence", nominated)
        with self.assertRaisesRegex(ValueError, "outside the prepared batch context"):
            inbox.inspect_batch(self.path, nominated, proposal)
        with self.assertRaisesRegex(ValueError, "already be processed"):
            inbox.prepare_batch(self.path, ["count-two"], evidence_ids=["count-two"])
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "prepare-batch", "--source-id", "count-two",
                                         "--evidence-id", "echo"]), 0)
        selected = json.loads(output.getvalue())
        self.assertEqual(selected["additional_evidence"], {"echo": SOURCE})
        self.assertEqual(selected["reply_context"], {})
        self.assertEqual(selected["commit_binding"], prepared["commit_binding"])
        altered = {**selected, "additional_evidence": {"echo": {**SOURCE, "text": "Changed."}}}
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            inbox.inspect_batch(self.path, altered, proposal)
        report = inbox.inspect_batch(self.path, selected, proposal)
        self.assertEqual(report["request"]["batch"], ["count-two"])
        self.assertEqual(report["semantic_judgment"], "not-evaluated")
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(inbox.activity(self.path)["rejections"], [])
        inbox.apply_batch(self.path, "apply-two", report, inspection_sha256=report["inspection_sha256"])
        state = inbox.snapshot(self.path)["state"]
        self.assertEqual(state["journal"][-1]["batch"], ["count-two"])
        self.assertIn("echo", {c["source"] for c in state["claims"]["claim-count-two"]["evidence"]})

    def test_source_span_checks_record_and_utf8_boundaries(self):
        source = {**SOURCE, "text": "é " + SOURCE["text"]}
        inbox.receive(self.path, "count-one", source)
        digest = inbox.source_record_digest("count-one", source)

        def lookup(start, end, **options):
            return inbox.source_span(self.path, "count-one", start=start, end=end,
                                     **{"expected_source_record_sha256": digest, **options})

        pending = lookup(0, 2)
        self.assertEqual(pending["status"], "pending")
        self.assertNotIn("quote", pending)
        inbox.commit(self.path, "apply-one", **reconciliation())
        physical = self.path.read_bytes()
        command = ["--db", str(self.path), "source-span", "--source-id", "count-one",
                   "--expected-source-record-sha256", digest, "--byte-range", "0", "2", "--at-position", "1"]
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(command), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result, lookup(0, 2, at_position=1))
        self.assertEqual((result["quote"], result["anchor"], result["source_record_sha256"]), ("é", source["anchor"], digest))
        self.assertEqual(result["positions"], {"reconciliation": 1, "intake": None})
        different_record = {**source, "anchor": "fixture://lantern/elsewhere"}
        mismatch = lookup(0, 2, expected_source_record_sha256=inbox.source_record_digest("count-one", different_record))
        self.assertEqual(mismatch["status"], "source-record-mismatch")
        for failure in (mismatch, lookup(0, 99), lookup(1, 2), lookup(0, 2, at_position=0)):
            self.assertNotIn("quote", failure)
            self.assertNotIn("anchor", failure)
        self.assertEqual(lookup(0, 99)["status"], "invalid-byte-range")
        self.assertEqual(lookup(1, 2)["status"], "invalid-byte-range")
        self.assertEqual(lookup(0, 2, at_position=0)["status"], "not-in-prefix")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main([*command[:-2], "--at-position", "0"]), 2)
        self.assertEqual(json.loads(output.getvalue())["status"], "not-in-prefix")
        self.assertEqual(self.path.read_bytes(), physical)

    def test_show_source_preserves_excerpt_boundaries_and_hides_pending_text(self):
        excerpts = []
        for start, text in ((0, SOURCE["text"]), (128, "é " + SOURCE["text"])):
            data = text.encode()
            excerpts.append({"startByte": start, "endByte": start + len(data), "text": text,
                             "sha256": hashlib.sha256(data).hexdigest()})
        source = {**SOURCE, "excerpts": excerpts, "text": "\n\n".join(row["text"] for row in excerpts)}
        inbox.receive(self.path, "count-one", source)
        pending_source = inbox.show_source(self.path, "count-one")
        self.assertEqual(pending_source["status"], "pending")
        self.assertIsNone(pending_source["record"])
        self.assertNotIn("source_record_sha256", pending_source)
        digest = inbox.source_record_digest("count-one", source)

        def lookup(start, end, *, at_position=None, expected=digest):
            return inbox.source_span(self.path, "count-one", start=start, end=end,
                                     expected_source_record_sha256=expected, at_position=at_position)

        pending_span = lookup(128, 130)
        self.assertEqual(pending_span["status"], "pending")
        self.assertNotIn("quote", pending_span)
        prepared = inbox.prepare_batch(self.path, ["count-one"])
        retained = {key: value for key, value in source.items() if key != "text"}
        self.assertEqual(prepared["incoming"], {"count-one": retained})
        proposal = {key: value for key, value in reconciliation().items() if key in ("patch", "analysis", "route")}
        report = inbox.inspect_batch(self.path, prepared, proposal)
        spanning = {key: value for key, value in reconciliation().items() if key in ("patch", "analysis", "route")}
        spanning["analysis"]["assertions"][0]["evidence"][0]["quote"] = source["text"]
        with self.assertRaisesRegex(ValueError, "fabricated quotation"):
            inbox.inspect_batch(self.path, prepared, spanning)
        inbox.apply_batch(self.path, "apply-one", report, inspection_sha256=report["inspection_sha256"])
        inbox.receive(self.path, "count-two", SOURCE)
        self.assertEqual(inbox.prepare_batch(self.path, ["count-two"])["cited_sources"], {"count-one": retained})
        inbox.commit(self.path, "apply-two", **reconciliation("count-two", base_position=1, revision=1))
        with self.assertRaisesRegex(ValueError, "requires whole retained text"):
            inbox.compare_sources(self.path, "count-one", "count-two")
        physical = self.path.read_bytes()
        span = lookup(128, 130, at_position=1)
        self.assertEqual((span["status"], span["basis"], span["quote"]), ("source-span", "recorded-source-bytes", "é"))
        self.assertEqual(span["positions"], {"reconciliation": 1, "intake": None})
        self.assertEqual(span["source_record_sha256"], digest)
        self.assertEqual(span["excerpt"], {key: excerpts[1][key] for key in ("startByte", "endByte", "sha256")})
        self.assertEqual(lookup(0, 5)["quote"], "Count")
        self.assertEqual(lookup(128, excerpts[1]["endByte"])["quote"], excerpts[1]["text"])
        failures = ((lookup(0, 130), "range-not-retained"), (lookup(75, 76), "range-not-retained"),
                    (lookup(128, excerpts[1]["endByte"] + 1), "range-not-retained"),
                    (lookup(129, 130), "invalid-byte-range"), (lookup(0, 5, expected="0" * 64), "source-record-mismatch"),
                    (lookup(0, 5, at_position=0), "not-in-prefix"))
        for failure, status in failures:
            self.assertEqual(failure["status"], status)
            for field in ("quote", "excerpt", "anchor", "source_record_sha256"):
                self.assertNotIn(field, failure)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "show-source", "--source-id", "count-one"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "processed")
        self.assertEqual(result["record"], {key: value for key, value in source.items() if key != "text"})
        self.assertEqual(result["source_record_sha256"], digest)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "evidence", "--claim", "claim-count-one", "--quote-locations"]), 0)
        citation, = json.loads(output.getvalue())["citations"]
        width = len(SOURCE["text"].encode())
        self.assertEqual(citation["quote_locations"], {"basis": "recorded-source-bytes", "truncated": False,
                         "matches": [{"startByte": 0, "endByte": width}, {"startByte": 131, "endByte": 131 + width}]})
        earlier = inbox.show_source(self.path, "count-one", at_position=0)
        self.assertEqual((earlier["status"], earlier["record"]), ("not-in-prefix", None))
        self.assertEqual(inbox.show_source(self.path, "unknown")["status"], "unknown-source")
        self.assertEqual(self.path.read_bytes(), physical)

    def test_quote_locations_reports_truncation_in_retained_utf8_text(self):
        result = wb.quote_locations({"text": "é" * 10}, "é")
        self.assertEqual(result["basis"], "retained-text-utf8")
        self.assertEqual(result["matches"], [{"startByte": i, "endByte": i + 2} for i in range(0, 16, 2)])
        self.assertTrue(result["truncated"])

    def test_batch_reply_context_withholds_pending_parent_unless_selected(self):
        inbox.receive(self.path, "reply", {**SOURCE, "text": "No.", "replyTo": "question"})
        self.assertEqual(inbox.prepare_batch(self.path, ["reply"])["reply_context"], {"question": {"status": "missing"}})
        question = {**SOURCE, "text": "Count them a third time?"}
        inbox.receive(self.path, "question", question)
        physical = self.path.read_bytes()
        prepared = inbox.prepare_batch(self.path, ["reply"])
        self.assertEqual(prepared["reply_context"], {"question": {"status": "pending"}})
        self.assertNotIn(question["text"], json.dumps(prepared))
        both = inbox.prepare_batch(self.path, ["reply", "question"])
        self.assertEqual(both["incoming"]["question"], question)
        self.assertEqual(both["reply_context"], {})
        self.assertEqual(self.path.read_bytes(), physical)

    def test_batch_conflict_rolls_back_prior_insert(self):
        inbox.receive(self.path, "existing", SOURCE)
        physical = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "different content"):
            inbox.receive_batch(self.path, [{"source_id": "new", "source": SOURCE},
                                            {"source_id": "existing", "source": {**SOURCE, "text": "Changed."}}])
        self.assertEqual(self.path.read_bytes(), physical)
        self.assertEqual(inbox.receive(self.path, "new", SOURCE)["position"], 2)
        before = inbox.snapshot(self.path)
        for records in ([], [{"source_id": "new", "source": SOURCE}] * (inbox.MAX_BATCH_SOURCES + 1)):
            with self.assertRaisesRegex(ValueError, "between 1 and 64"):
                inbox.receive_batch(self.path, records)
        self.assertEqual(inbox.snapshot(self.path), before)

    def test_conflicting_redelivery_never_overwrites(self):
        inbox.receive(self.path, "count-one", SOURCE)
        with self.assertRaisesRegex(ValueError, "different content"):
            inbox.receive(self.path, "count-one", {**SOURCE, "text": "Count once."})
        self.assertEqual(inbox.snapshot(self.path)["state"]["received"], {"count-one": SOURCE})
        self.assertEqual(inbox.receive(self.path, "count-two", SOURCE)["position"], 2)

    def test_process_exit_between_commit_and_ack_is_safe_to_redeliver(self):
        script = """
import json, os, sys
from scripts import source_inbox
source_inbox._sync_directory = lambda _: os._exit(91)
source_inbox.receive(sys.argv[1], 'count-one', json.loads(sys.argv[2]))
print('ack')
"""
        process = subprocess.run([sys.executable, "-c", script, str(self.path), json.dumps(SOURCE)],
                                 cwd=wb.ROOT, capture_output=True, timeout=15)
        self.assertEqual(process.returncode, 91, process.stderr.decode())
        self.assertEqual(process.stdout, b"")
        self.assertEqual(inbox.receive(self.path, "count-one", SOURCE)["position"], 1)
        self.assertEqual(inbox.snapshot(self.path)["state"]["received"], {"count-one": SOURCE})

    def test_commit_failure_returns_no_receipt_and_does_not_leave_a_row(self):
        inbox.receive(self.path, "count-one", SOURCE)
        connect = sqlite3.connect

        def fail_commit(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_authorizer(lambda op, detail, *_: sqlite3.SQLITE_DENY
                              if op == sqlite3.SQLITE_TRANSACTION and detail == "COMMIT" else sqlite3.SQLITE_OK)
            return db

        with patch.object(sqlite3, "connect", side_effect=fail_commit), self.assertRaises(sqlite3.DatabaseError):
            inbox.receive(self.path, "count-two", SOURCE)
        self.assertEqual(inbox.snapshot(self.path)["state"]["received"], {"count-one": SOURCE})
        self.assertEqual(inbox.receive(self.path, "count-two", SOURCE)["position"], 2)

    def test_concurrent_local_redelivery_has_one_position(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            receipts = list(pool.map(lambda _: inbox.receive(self.path, "count-one", SOURCE), range(4)))
        self.assertEqual({r["position"] for r in receipts}, {1})
        self.assertEqual(inbox.snapshot(self.path)["state"]["received"], {"count-one": SOURCE})

    def test_invalid_input_creates_no_receipt(self):
        for key, value in (("Bad ID", SOURCE), ("count-one", {**SOURCE, "extra": "unknown"}),
                           ("count-one", {**SOURCE, "text": "x" * inbox.MAX_SOURCE_BYTES})):
            with self.assertRaises(ValueError):
                inbox.receive(self.path, key, value)
            self.assertFalse(self.path.exists())

    def test_reconciliation_persists_claims_and_pending_in_one_snapshot(self):
        received = inbox.receive(self.path, "count-one", SOURCE)
        inbox.receive(self.path, "count-two", SOURCE)
        request = reconciliation()
        ack = inbox.commit(self.path, "apply-one", **request)
        self.assertEqual(ack, {"operation_id": "apply-one", "position": 1, "revision": 1, "status": "committed-locally"})
        self.assertEqual(inbox.commit(self.path, "apply-one", **request), ack)
        self.assertEqual(inbox.receive(self.path, "count-one", SOURCE), received)
        saved = inbox.snapshot(self.path)
        state = saved["state"]
        self.assertEqual(saved["reconciliation_position"], 1)
        self.assertEqual(state["processed"], ["count-one"])
        self.assertEqual(len(state["journal"]), 1)
        self.assertEqual(state["history"], state["claims"])
        self.assertEqual(wb.discover(state, "lanterns")["pending"], ["count-two"])
        request["patch"]["rationale"] = "Changed request."
        with self.assertRaisesRegex(ValueError, "operation identity reused"):
            inbox.commit(self.path, "apply-one", **request)
        self.assertEqual(inbox.snapshot(self.path), saved)

    def test_guard_rejection_does_not_consume_operation_or_source(self):
        inbox.receive(self.path, "count-one", SOURCE)
        original = inbox.snapshot(self.path)
        invalid = reconciliation()
        invalid["patch"]["accounting"] = {}
        with self.assertRaisesRegex(ValueError, "unaccounted"):
            inbox.commit(self.path, "apply-one", **invalid)
        self.assertEqual(inbox.snapshot(self.path), original)
        self.assertEqual(inbox.commit(self.path, "apply-one", **reconciliation())["position"], 1)

    def test_failed_sql_commit_rolls_back_state_and_operation_receipt(self):
        inbox.receive(self.path, "count-one", SOURCE)
        original = inbox.snapshot(self.path)
        connect = sqlite3.connect

        def fail_commit(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_authorizer(lambda op, detail, *_: sqlite3.SQLITE_DENY
                              if op == sqlite3.SQLITE_TRANSACTION and detail == "COMMIT" else sqlite3.SQLITE_OK)
            return db

        with patch.object(sqlite3, "connect", side_effect=fail_commit), self.assertRaises(sqlite3.DatabaseError):
            inbox.commit(self.path, "apply-one", **reconciliation())
        self.assertEqual(inbox.snapshot(self.path), original)
        self.assertEqual(inbox.commit(self.path, "apply-one", **reconciliation())["position"], 1)

    def test_process_exit_between_reconciliation_commit_and_ack_is_idempotent(self):
        inbox.receive(self.path, "count-one", SOURCE)
        request = reconciliation()
        script = """
import json, os, sys
from scripts import source_inbox
source_inbox._sync_directory = lambda _: os._exit(92)
source_inbox.commit(sys.argv[1], 'apply-one', **json.loads(sys.argv[2]))
print('ack')
"""
        process = subprocess.run([sys.executable, "-c", script, str(self.path), json.dumps(request)],
                                 cwd=wb.ROOT, capture_output=True, timeout=15)
        self.assertEqual(process.returncode, 92, process.stderr.decode())
        self.assertEqual(process.stdout, b"")
        self.assertEqual(inbox.commit(self.path, "apply-one", **request)["position"], 1)
        saved = inbox.snapshot(self.path)
        self.assertEqual(saved["state"]["processed"], ["count-one"])
        self.assertEqual(len(saved["state"]["journal"]), 1)

    def test_processing_only_commit_advances_position_and_fences_stale_work(self):
        for key in ("count-one", "count-two", "count-three"):
            inbox.receive(self.path, key, SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        request = {"base_position": 1, "batch": ["count-two"], "analysis": {"assertions": [
            reconciliation()["analysis"]["assertions"][0]]}, "route": {"action": "analyze"},
            "patch": {"baseRevision": 1, "operations": [], "rationale": "Repeated evidence.", "accounting": {
                "count-two": {"mode": "dependent-no-op", "claims": ["claim-count-one"], "reason": "Already represented.",
                              "basis": [{"source": "count-one", "quote": SOURCE["text"]}]}}}}
        projected = inbox.refresh_projection(self.path)
        receipt = inbox.commit(self.path, "apply-two", **request)
        self.assertEqual((receipt["position"], receipt["revision"]), (2, 1))
        self.assertEqual(inbox.projection(self.path)["status"], "behind")
        refreshed = inbox.refresh_projection(self.path)
        self.assertEqual(refreshed["projection"]["revision"], projected["projection"]["revision"])
        self.assertEqual(refreshed["projected"], {"reconciliation": 2, "intake": 3})
        self.assertIn("2 of 3", refreshed["projection"]["handbook"])
        with self.assertRaisesRegex(ValueError, "stale reconciliation position"):
            inbox.commit(self.path, "apply-three", **reconciliation("count-three", base_position=1, revision=1))
        self.assertEqual(inbox.commit(self.path, "apply-one", **reconciliation())["position"], 1)
        self.assertEqual(inbox.snapshot(self.path)["state"]["processed"], ["count-one", "count-two"])

    def test_projection_catches_up_after_reopen_and_keeps_receipt_coverage(self):
        inbox.receive(self.path, "count-one", SOURCE)
        self.assertEqual(inbox.projection(self.path)["status"], "missing")
        initial = inbox.refresh_projection(self.path)
        self.assertEqual(initial["projected"], {"reconciliation": 0, "intake": 1})
        self.assertIn("0 of 1", initial["projection"]["handbook"])
        inbox.commit(self.path, "apply-one", **reconciliation())
        behind = inbox.projection(self.path)
        self.assertEqual(behind["status"], "behind")
        self.assertEqual(behind["available"], {"reconciliation": 1, "intake": 1})
        self.assertEqual(behind["projection"], initial["projection"])
        refreshed = inbox.refresh_projection(self.path)
        self.assertEqual(refreshed["status"], "caught-up")
        self.assertEqual(refreshed["projection"]["claims"], ["claim-count-one"])
        inbox.receive(self.path, "count-two", SOURCE)
        self.assertEqual(inbox.projection(self.path)["status"], "behind")
        again = inbox.refresh_projection(self.path)
        self.assertEqual(again["projected"], {"reconciliation": 1, "intake": 2})
        self.assertIn("1 of 2", again["projection"]["handbook"])
        self.assertIn("unreconciled", again["projection"]["handbook"])
        self.assertEqual(again["projection"]["revision"], 1)
        with patch.object(wb, "project", side_effect=AssertionError("must reuse caught-up projection")):
            self.assertEqual(inbox.refresh_projection(self.path), again)
        self.assertEqual(len(inbox.snapshot(self.path)["state"]["journal"]), 1)

    def test_failed_projection_transaction_preserves_previous_cache_and_cursor(self):
        inbox.receive(self.path, "count-one", SOURCE)
        old = inbox.refresh_projection(self.path)
        inbox.commit(self.path, "apply-one", **reconciliation())
        connect = sqlite3.connect

        def fail_commit(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_authorizer(lambda op, detail, *_: sqlite3.SQLITE_DENY
                              if op == sqlite3.SQLITE_TRANSACTION and detail == "COMMIT" else sqlite3.SQLITE_OK)
            return db

        with patch.object(sqlite3, "connect", side_effect=fail_commit), self.assertRaises(sqlite3.DatabaseError):
            inbox.refresh_projection(self.path)
        behind = inbox.projection(self.path)
        self.assertEqual(behind["status"], "behind")
        self.assertEqual(behind["projected"], old["projected"])
        self.assertEqual(behind["projection"], old["projection"])
        self.assertEqual(inbox.refresh_projection(self.path)["status"], "caught-up")

    def test_inbox_check_refuses_logically_inconsistent_backup(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "check-inbox"]), 0)
        result = json.loads(output.getvalue())
        for field in ("intake_sha256", "reconciliation_sha256"):
            self.assertRegex(result.pop(field), r"^[a-f0-9]{64}$")
        self.assertEqual(result, {"status": "inbox-consistent", "positions": {"reconciliation": 1, "intake": 1}})
        self.assertEqual(self.path.read_bytes(), physical)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE reconciliation_receipts SET revision = 99 WHERE position = 1")
            db.commit()
            self.assertEqual(db.execute("PRAGMA quick_check").fetchall(), [("ok",)])
        physical = self.path.read_bytes()
        output = self.path.with_suffix(".backup.sqlite")
        with self.assertRaisesRegex(ValueError, "receipt disagrees with journal"):
            inbox.check_inbox(self.path)
        with self.assertRaisesRegex(ValueError, "receipt disagrees with journal"):
            inbox.backup(self.path, output)
        self.assertFalse(output.exists())
        self.assertEqual(self.path.read_bytes(), physical)

    def test_backup_expected_report_checks_staged_copy_before_publication(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        expected = inbox.check_inbox(self.path)
        physical = self.path.read_bytes()
        report = self.path.with_suffix(".expected.json")
        report.write_text(json.dumps(expected))
        copy_path = self.path.with_suffix(".backup.sqlite")
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "backup", "--expected-report", str(report),
                                         "--output", str(copy_path), "--audit-journal"]), 0)
        self.assertEqual(json.loads(output.getvalue())["journal_audit"], "rebuilt-in-memory")
        self.assertEqual(inbox.check_inbox(copy_path, expected_report=expected), expected)
        self.assertEqual(self.path.read_bytes(), physical)
        rejected = self.path.with_suffix(".rejected.sqlite")
        for field in ("intake_sha256", "reconciliation_sha256"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "fingerprint does not match"):
                inbox.backup(copy_path, rejected, expected_report={**expected, field: "0" * 64})
            self.assertFalse(rejected.exists())
        self.assertEqual(inbox.check_inbox(copy_path), expected)

    def test_reconciliation_fingerprint_detects_changed_receipt_digest(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        expected = inbox.check_inbox(self.path)
        copy_path = self.path.with_suffix(".backup.sqlite")
        saved = inbox.backup(self.path, copy_path)
        digest = expected["reconciliation_sha256"]
        self.assertEqual(saved["reconciliation_sha256"], digest)
        report_path = self.path.with_suffix(".backup.json")
        report_path.write_text(json.dumps(saved))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(copy_path), "check-inbox", "--expected-report", str(report_path)]), 0)
        self.assertEqual(json.loads(output.getvalue()), expected)
        for field in ("positions", "intake_sha256", "reconciliation_sha256"):
            with self.subTest(missing=field), self.assertRaisesRegex(ValueError, "requires both positions and fingerprints"):
                inbox.check_inbox(copy_path, expected_report={key: value for key, value in saved.items() if key != field})
        with self.assertRaisesRegex(ValueError, "positions do not match"):
            inbox.check_inbox(copy_path, expected_report={**saved, "positions": {"intake": 0, "reconciliation": 1}})
        with self.assertRaisesRegex(ValueError, "not both"):
            inbox.check_inbox(copy_path, expected_report=saved, expected_reconciliation_sha256=digest)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(copy_path), "check-inbox",
                                         "--expected-reconciliation-sha256", digest]), 0)
        self.assertEqual(json.loads(output.getvalue()), expected)
        with closing(sqlite3.connect(copy_path)) as db:
            db.execute("UPDATE reconciliation_receipts SET request_digest = ? WHERE position = 1", ("0" * 64,))
            db.commit()
        physical = copy_path.read_bytes()
        checked = inbox.check_inbox(copy_path, audit_journal=True, expected_intake_sha256=expected["intake_sha256"])
        self.assertEqual(checked["journal_audit"], "rebuilt-in-memory")
        self.assertNotEqual(checked["reconciliation_sha256"], digest)
        with self.assertRaisesRegex(ValueError, "reconciliation fingerprint does not match"):
            inbox.check_inbox(copy_path, expected_reconciliation_sha256=digest)
        with self.assertRaisesRegex(ValueError, "reconciliation fingerprint does not match"):
            inbox.check_inbox(copy_path, expected_report=saved)
        self.assertEqual(copy_path.read_bytes(), physical)

    def test_intake_fingerprint_detects_truncated_tail_and_reordered_receipts(self):
        inbox.receive(self.path, "one", SOURCE)
        inbox.receive(self.path, "two", SOURCE)
        digest = inbox.check_inbox(self.path)["intake_sha256"]
        copy_path = self.path.with_suffix(".backup.sqlite")
        self.assertEqual(inbox.backup(self.path, copy_path)["intake_sha256"], digest)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(copy_path), "check-inbox", "--expected-intake-sha256", digest]), 0)
        self.assertEqual(json.loads(output.getvalue())["intake_sha256"], digest)
        with closing(sqlite3.connect(copy_path)) as db:
            db.execute("DELETE FROM source_inbox WHERE position = 2")
            db.commit()
        self.assertEqual(inbox.check_inbox(copy_path)["positions"]["intake"], 1)
        with self.assertRaisesRegex(ValueError, "intake fingerprint does not match"):
            inbox.check_inbox(copy_path, expected_intake_sha256=digest)
        inbox.receive(copy_path, "two", SOURCE)
        self.assertEqual(inbox.check_inbox(copy_path)["intake_sha256"], digest)
        with closing(sqlite3.connect(copy_path)) as db:
            db.execute("UPDATE source_inbox SET position = 3 WHERE position = 1")
            db.execute("UPDATE source_inbox SET position = 1 WHERE position = 2")
            db.execute("UPDATE source_inbox SET position = 2 WHERE position = 3")
            db.commit()
        self.assertEqual(inbox.check_inbox(copy_path)["positions"]["intake"], 2)
        with self.assertRaisesRegex(ValueError, "intake fingerprint does not match"):
            inbox.check_inbox(copy_path, expected_intake_sha256=digest)
        original = inbox.check_inbox(self.path)
        self.assertEqual(original["intake_sha256"], digest)
        with self.assertRaisesRegex(ValueError, "intake fingerprint does not match"):
            inbox.check_inbox(copy_path, expected_report=original)

    def test_inbox_check_rejects_noncanonical_intake_and_receipt_gaps(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.receive(self.path, "count-two", SOURCE)
        output = self.path.with_suffix(".backup.sqlite")
        for statement, parameters, error in (
            ("UPDATE source_inbox SET payload = ? WHERE position = 1",
             (inbox.provenance.encoded({**SOURCE, "unrecognized": "silent-loss-canary"}),),
             "invalid stored source payload at intake position 1"),
            ("DELETE FROM source_inbox WHERE position = 1", (), "intake receipt sequence disagrees at position 1"),
        ):
            with self.subTest(error=error):
                with closing(sqlite3.connect(self.path)) as db:
                    db.execute(statement, parameters)
                    db.commit()
                    self.assertEqual(db.execute("PRAGMA quick_check").fetchall(), [("ok",)])
                physical = self.path.read_bytes()
                with self.assertRaisesRegex(ValueError, error):
                    inbox.check_inbox(self.path)
                with self.assertRaisesRegex(ValueError, error):
                    inbox.backup(self.path, output)
                self.assertFalse(output.exists())
                self.assertEqual(self.path.read_bytes(), physical)

    def test_journal_audit_uses_pinned_state_without_holding_reader_lock(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        real_audit = wb.audit_journal
        output = self.path.with_suffix(".backup.sqlite")
        for name, check, intake in (
            ("check", lambda: inbox.check_inbox(self.path, audit_journal=True), 1),
            ("backup", lambda: inbox.backup(self.path, output, audit_journal=True), 2),
        ):
            with self.subTest(name=name):
                expected = inbox.snapshot(self.path)["state"]

                def audit(state):
                    inbox.receive(self.path, f"during-{name}", SOURCE)
                    self.assertEqual(state, expected)
                    self.assertNotIn(f"during-{name}", state["received"])
                    real_audit(state)

                with patch.object(wb, "audit_journal", side_effect=audit) as called:
                    result = check()
                called.assert_called_once()
                self.assertEqual(result["positions"], {"reconciliation": 1, "intake": intake})
                self.assertEqual(inbox.activity(self.path)["positions"], (1, intake + 1))
        self.assertEqual(inbox.snapshot(output)["state"], expected)

    def test_journal_audit_rebuilds_recovery_and_detects_bad_checkpoint(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        restored = inbox.restore(self.path, "undo-one", base_position=1,
                                 request={"baseRevision": 1, "targetPosition": 0, "reason": "Undo."})
        inbox.receive(self.path, "pending", SOURCE)
        inbox.replay(self.path, "redo-one", base_position=2, journal_position=0, base_revision=restored["revision"])
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "check-inbox", "--audit-journal"]), 0)
        result = json.loads(output.getvalue())
        for field in ("intake_sha256", "reconciliation_sha256"):
            self.assertRegex(result.pop(field), r"^[a-f0-9]{64}$")
        self.assertEqual(result, {
            "status": "inbox-consistent", "positions": {"reconciliation": 3, "intake": 2},
            "journal_audit": "rebuilt-in-memory",
        })
        self.assertEqual(self.path.read_bytes(), physical)
        with closing(sqlite3.connect(self.path)) as db:
            payload, = db.execute("SELECT payload FROM reconciliation_state").fetchone()
            material = json.loads(payload)
            material["journal"][1]["beforeRevision"] = 99
            db.execute("UPDATE reconciliation_state SET payload = ?", (json.dumps(material),))
            db.commit()
        physical = self.path.read_bytes()
        self.assertEqual(inbox.check_inbox(self.path)["status"], "inbox-consistent")
        with self.assertRaisesRegex(ValueError, "journal audit failed at reconciliation position 2"):
            inbox.check_inbox(self.path, audit_journal=True)
        output = self.path.with_suffix(".audited.sqlite")
        with self.assertRaisesRegex(ValueError, "journal audit failed at reconciliation position 2"):
            inbox.backup(self.path, output, audit_journal=True)
        self.assertFalse(output.exists())
        self.assertEqual(self.path.read_bytes(), physical)

    def test_durable_restore_keeps_history_and_rewinds_processing_not_receipt(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "count-two", SOURCE)
        before = inbox.snapshot(self.path)["state"]
        cached = inbox.refresh_projection(self.path)
        request = {"baseRevision": 1, "targetPosition": 0, "reason": "Undo the claim without losing its source."}
        artifact = self.path.with_suffix(".restore.json")
        artifact.write_text(json.dumps({"base_position": 1, "request": request}))
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "preview-restore", "--request", str(artifact)]), 0)
        preview = json.loads(output.getvalue())
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(preview["returned_to_pending"], ["count-one"])
        self.assertEqual(preview["scope_impact"]["active_membership_changes"], [{
            "scope": "inventory", "active_before": 1, "active_after": 0,
            "added_claim_ids": [], "removed_claim_ids": ["claim-count-one"],
        }])
        self.assertNotIn(SOURCE["text"], output.getvalue())
        self.assertNotIn(request["reason"], output.getvalue())
        self.assertEqual(self.path.read_bytes(), physical)
        receipt = inbox.restore(self.path, "undo-one", base_position=1, request=request)
        detail = inbox.explain(self.path, receipt["position"])
        for field in ("processed", "returned_to_pending", "scope_impact", "target_prefix", "revision_before", "revision_after"):
            self.assertEqual(preview[field], detail[field])
        with self.assertRaisesRegex(ValueError, "stale reconciliation position"):
            inbox.preview_restore(self.path, base_position=1, request=request)
        self.assertEqual(receipt, {"operation_id": "undo-one", "position": 2, "revision": 2, "status": "committed-locally"})
        self.assertEqual(inbox.restore(self.path, "undo-one", base_position=1, request=request), receipt)
        reopened = inbox.snapshot(self.path)
        state = reopened["state"]
        self.assertEqual(reopened["reconciliation_position"], 2)
        self.assertEqual(state["received"], before["received"])
        self.assertEqual(state["history"], before["history"])
        self.assertEqual(state["journal"][:-1], before["journal"])
        self.assertEqual(state["journal"][-1]["kind"], "restore")
        self.assertEqual(state["claims"], {})
        self.assertEqual(wb.discover(state, "lanterns")["pending"], ["count-one", "count-two"])
        self.assertEqual(inbox.projection(self.path)["status"], "behind")
        self.assertEqual(inbox.projection(self.path)["projection"], cached["projection"])
        refreshed = inbox.refresh_projection(self.path)
        self.assertEqual(refreshed["projected"], {"intake": 2, "reconciliation": 2})
        self.assertEqual(refreshed["projection"]["claims"], [])

    def test_restore_guards_leave_state_and_operation_identity_untouched(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        before = inbox.snapshot(self.path)
        request = {"baseRevision": 1, "targetPosition": 0, "reason": "Undo."}
        for base, operands, error in (
            (0, request, "stale reconciliation position"),
            (1, {**request, "baseRevision": 0}, "stale restore revision"),
            (1, {**request, "targetPosition": 2}, "invalid historical journal position"),
            (1, {**request, "targetPosition": 1}, "no state change"),
        ):
            with self.subTest(base=base, operands=operands), self.assertRaisesRegex(ValueError, error):
                inbox.restore(self.path, "undo-one", base_position=base, request=operands)
            self.assertEqual(inbox.snapshot(self.path), before)
        no_change = inbox.preview_restore(self.path, base_position=1, request={**request, "targetPosition": 1})
        self.assertEqual(no_change["status"], "no-change")
        self.assertEqual(no_change["returned_to_pending"], [])
        self.assertEqual(no_change["scope_impact"]["active_membership_changes"], [])
        artifact = self.path.with_suffix(".restore.json")
        artifact.write_text(json.dumps({"base_position": 1, "request": {**request, "targetPosition": 1}}))
        bound = self.path.with_suffix(".bound.json")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(inbox.main(["--db", str(self.path), "preview-restore", "--request", str(artifact),
                                         "--output", str(bound)]), 0)
        self.assertFalse(bound.exists())
        self.assertEqual(inbox.snapshot(self.path), before)
        with self.assertRaisesRegex(ValueError, "operation identity reused"):
            inbox.restore(self.path, "apply-one", base_position=1, request=request)
        self.assertEqual(inbox.restore(self.path, "undo-one", base_position=1, request=request)["position"], 2)

    def test_recovery_binding_detects_new_intake_and_allows_exact_redelivery(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        for name, preview, apply, envelope in (
            ("restore", inbox.preview_restore, inbox.restore, {"base_position": 1,
                "request": {"baseRevision": 1, "targetPosition": 0, "reason": "Undo."}}),
            ("replay", inbox.preview_replay, inbox.replay,
             {"base_position": 2, "journal_position": 0, "base_revision": 2}),
        ):
            with self.subTest(name=name):
                request_file = self.path.with_suffix(f".{name}.json")
                request_file.write_text(json.dumps(envelope))
                saved = self.path.with_suffix(f".{name}-bound.json")
                args = ["--db", str(self.path), f"preview-{name}", "--request", str(request_file), "--output", str(saved)]
                physical = self.path.read_bytes()
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(inbox.main(args), 0)
                bound = json.loads(saved.read_text())
                unscoped = json.loads(output.getvalue())
                self.assertNotIn("reader_comparison", unscoped)
                self.assertNotIn(SOURCE["text"], output.getvalue())
                self.assertEqual(bound, {**envelope, "expected_state_sha256": unscoped["expected_state_sha256"]})
                with self.assertRaises(FileExistsError):
                    inbox.main(args)
                self.assertEqual(json.loads(saved.read_text()), bound)
                self.assertEqual(self.path.read_bytes(), physical)
                inbox.receive(self.path, f"before-{name}", SOURCE)
                self.assertEqual(inbox.activity(self.path)["positions"][0], envelope["base_position"])
                physical = self.path.read_bytes()
                for operation, positional in ((preview, ()), (apply, (name,))):
                    with self.assertRaisesRegex(ValueError, "inbox state changed since inspection"):
                        operation(self.path, *positional, **bound)
                self.assertEqual(self.path.read_bytes(), physical)
                fresh = self.path.with_suffix(f".{name}-fresh.json")
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(inbox.main([*args[:-1], str(fresh), "--scope", "inventory"]), 0)
                scoped = json.loads(output.getvalue())
                self.assertEqual(json.loads(fresh.read_text()), {**envelope, "expected_state_sha256": scoped["expected_state_sha256"]})
                comparison = scoped["reader_comparison"]
                side = "before" if name == "restore" else "after"
                claim, = comparison[side]["claims"]
                self.assertEqual(claim["text"], SOURCE["text"])
                self.assertEqual(claim["evidence"], [{"source": "count-one", "quote": SOURCE["text"]}])
                apply_args = ["--db", str(self.path), name, "--operation-id", name, "--request", str(fresh)]
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(inbox.main(apply_args), 0)
                receipt = json.loads(output.getvalue())
                recorded = inbox.explain(self.path, receipt["position"], scope="inventory")["reader_comparison"]
                for side in ("before", "after"):
                    for field in ("claims", "source_anchors", "status"):
                        self.assertEqual(comparison[side][field], recorded[side][field])
                for field in ("added_claim_ids", "removed_claim_ids", "historical_reference_changes"):
                    self.assertEqual(comparison[field], recorded[field])
                inbox.receive(self.path, f"after-{name}", SOURCE)
                self.assertEqual(apply(self.path, name, **json.loads(fresh.read_text())), receipt)

    def test_restore_process_exit_before_ack_does_not_repeat_effect(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        envelope = {"base_position": 1, "request": {"baseRevision": 1, "targetPosition": 0, "reason": "Undo."}}
        script = """
import json, os, sys
from scripts import source_inbox
source_inbox._sync_directory = lambda _: os._exit(93)
source_inbox.restore(sys.argv[1], 'undo-one', **json.loads(sys.argv[2]))
print('ack')
"""
        process = subprocess.run([sys.executable, "-c", script, str(self.path), json.dumps(envelope)],
                                 cwd=wb.ROOT, capture_output=True, timeout=15)
        self.assertEqual(process.returncode, 93, process.stderr.decode())
        self.assertEqual(process.stdout, b"")
        request_path = self.path.with_name("restore.json")
        request_path.write_text(json.dumps(envelope))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "restore", "--operation-id", "undo-one",
                                         "--request", str(request_path)]), 0)
        self.assertEqual(json.loads(output.getvalue())["position"], 2)
        self.assertEqual(len(inbox.snapshot(self.path)["state"]["journal"]), 2)

    def test_replay_after_restore_recovers_exact_material_and_invalidates_projection(self):
        inbox.receive(self.path, "count-one", SOURCE)
        original_receipt = inbox.commit(self.path, "apply-one", **reconciliation())
        original = inbox.snapshot(self.path)["state"]
        inbox.receive(self.path, "count-two", SOURCE)
        inbox.restore(self.path, "undo-one", base_position=1,
                      request={"baseRevision": 1, "targetPosition": 0, "reason": "Undo."})
        cached = inbox.refresh_projection(self.path)
        self.assertEqual(inbox.commit(self.path, "apply-one", **reconciliation()), original_receipt)
        self.assertEqual(inbox.snapshot(self.path)["state"]["processed"], [])
        envelope = {"base_position": 2, "journal_position": 0, "base_revision": 2}
        artifact = self.path.with_suffix(".replay.json")
        artifact.write_text(json.dumps(envelope))
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "preview-replay", "--request", str(artifact)]), 0)
        preview = json.loads(output.getvalue())
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(preview["processed"], ["count-one"])
        self.assertNotIn(SOURCE["text"], output.getvalue())
        self.assertEqual(self.path.read_bytes(), physical)
        receipt = inbox.replay(self.path, "redo-one", **envelope)
        detail = inbox.explain(self.path, receipt["position"])
        for field in ("processed", "returned_to_pending", "scope_impact", "replayed_position", "revision_before", "revision_after"):
            self.assertEqual(preview[field], detail[field])
        self.assertEqual(receipt, {"operation_id": "redo-one", "position": 3, "revision": 3, "status": "committed-locally"})
        self.assertEqual(inbox.replay(self.path, "redo-one", **envelope), receipt)
        state = inbox.snapshot(self.path)["state"]
        self.assertEqual(wb.material(state), wb.material(original))
        self.assertEqual(state["history"], original["history"])
        self.assertEqual(wb.discover(state, "lanterns")["pending"], ["count-two"])
        self.assertEqual(len(state["journal"]), 3)
        self.assertEqual(state["journal"][-1]["replayOf"], 0)
        self.assertEqual(inbox.projection(self.path)["status"], "behind")
        self.assertEqual(inbox.projection(self.path)["projection"], cached["projection"])
        self.assertEqual(inbox.refresh_projection(self.path)["projected"], {"intake": 2, "reconciliation": 3})

    def test_replay_guards_reject_stale_divergent_and_non_patch_targets(self):
        for key in ("count-one", "count-two"):
            inbox.receive(self.path, key, SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.restore(self.path, "undo-one", base_position=1,
                      request={"baseRevision": 1, "targetPosition": 0, "reason": "Undo."})
        inbox.commit(self.path, "apply-two", **reconciliation("count-two", base_position=2, revision=2))
        divergent = inbox.snapshot(self.path)
        for base, target, revision, error in (
            (2, 0, 3, "stale reconciliation position"),
            (3, 0, 2, "stale replay revision"),
            (3, 1, 3, "not a restore event"),
            (3, 4, 3, "invalid historical journal position"),
            (3, 0, 3, "original material preconditions"),
        ):
            with self.subTest(target=target, error=error):
                with self.assertRaisesRegex(ValueError, error):
                    inbox.preview_replay(self.path, base_position=base, journal_position=target, base_revision=revision)
                with self.assertRaisesRegex(ValueError, error):
                    inbox.replay(self.path, "redo-one", base_position=base, journal_position=target, base_revision=revision)
            self.assertEqual(inbox.snapshot(self.path), divergent)
        inbox.restore(self.path, "undo-two", base_position=3,
                      request={"baseRevision": 3, "targetPosition": 0, "reason": "Return to the original prefix."})
        self.assertEqual(inbox.replay(self.path, "redo-one", base_position=4, journal_position=0, base_revision=4)["position"], 5)
        with self.assertRaisesRegex(ValueError, "operation identity reused"):
            inbox.replay(self.path, "redo-one", base_position=5, journal_position=0, base_revision=5)

    def test_replay_process_exit_before_ack_does_not_repeat_effect(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.restore(self.path, "undo-one", base_position=1,
                      request={"baseRevision": 1, "targetPosition": 0, "reason": "Undo."})
        envelope = {"base_position": 2, "journal_position": 0, "base_revision": 2}
        script = """
import json, os, sys
from scripts import source_inbox
source_inbox._sync_directory = lambda _: os._exit(94)
source_inbox.replay(sys.argv[1], 'redo-one', **json.loads(sys.argv[2]))
print('ack')
"""
        process = subprocess.run([sys.executable, "-c", script, str(self.path), json.dumps(envelope)],
                                 cwd=wb.ROOT, capture_output=True, timeout=15)
        self.assertEqual(process.returncode, 94, process.stderr.decode())
        self.assertEqual(process.stdout, b"")
        request_path = self.path.with_name("replay.json")
        request_path.write_text(json.dumps(envelope))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "replay", "--operation-id", "redo-one",
                                         "--request", str(request_path)]), 0)
        self.assertEqual(json.loads(output.getvalue())["position"], 3)
        self.assertEqual(len(inbox.snapshot(self.path)["state"]["journal"]), 3)

    def test_source_search_with_usage_finds_evidence_only_wording_across_recovery(self):
        source_text = SOURCE["text"] + " The checklist is filed under copper."
        query = "lanterns copper"
        inbox.receive(self.path, "count-one", {**SOURCE, "text": source_text})
        first = reconciliation()
        original = {**first["analysis"]["assertions"][0], "text": "Take two passes over the stock list."}
        first["analysis"]["assertions"] = [original]
        first["patch"]["operations"] = [{"op": "add", "assertion": original}]
        inbox.commit(self.path, "apply-one", **first)
        updated = {**original, "id": "count-stock", "text": "Verify the quantities in two passes."}
        inbox.maintain(self.path, "condense", base_position=1, analysis={"assertions": [updated]}, route={"action": "analyze"},
                       patch={"baseRevision": 1, "accounting": {}, "rationale": "Keep the same instruction and evidence.",
                              "operations": [{"op": "add", "assertion": updated},
                                             {"op": "retire", "id": original["id"], "replacement": updated["id"],
                                              "reason": "Equivalent instruction."}]})
        inbox.receive(self.path, "count-pending", {**SOURCE, "text": "Count the lanterns three times."})
        physical = self.path.read_bytes()
        self.assertEqual(inbox.discover(self.path, query)["hits"], [])
        with patch.object(inbox, "_reader_state", wraps=inbox._reader_state) as read_state, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "search-sources", "--query", query, "--with-usage"]), 0)
        read_state.assert_called_once_with(str(self.path), None)
        report = json.loads(output.getvalue())
        self.assertEqual(report["positions"], {"reconciliation": 2, "intake": 2})
        self.assertEqual(report["pending_count"], 1)
        hit, = report["hits"]
        self.assertEqual(hit["source_id"], "count-one")
        self.assertEqual(hit["source_match_terms"], ["copper", "lanterns"])
        active = {"id": updated["id"], "scope": "inventory", "quote_match_terms": ["lanterns"]}
        historical = {"id": original["id"], "scope": "inventory", "quote_match_terms": ["lanterns"]}
        self.assertEqual(hit["usage"], {"active": {"claims": [active], "truncated": False},
                                       "historical": {"claims": [historical], "truncated": False}})
        plain, = inbox.search_sources(self.path, query)["hits"]
        self.assertNotIn("usage", plain)
        self.assertNotIn("source_match_terms", plain)
        pending_only = inbox.search_sources(self.path, "three", with_usage=True)
        self.assertEqual((pending_only["hits"], pending_only["pending_count"]), ([], 1))
        with redirect_stdout(io.StringIO()) as text_output:
            self.assertEqual(inbox.main(["--db", str(self.path), "search-sources", "--query", query, "--format", "text"]), 0)
        text = text_output.getvalue()
        self.assertIn("1 pending (not searched)", text)
        self.assertIn("No exact literal query in a retained passage.", text)
        self.assertIn('Active citation: "count-stock"', text)
        self.assertIn('Historical citation: "claim-count-one"', text)
        self.assertIn("query words in its quotes from this source: lanterns", text)
        for text in (SOURCE["text"], original["text"], updated["text"], "Count the lanterns three times."):
            self.assertNotIn(text, output.getvalue())
        self.assertEqual(self.path.read_bytes(), physical)

        linked = inbox.evidence(self.path, original["id"], follow_reference=True, locate_quotes=True)
        self.assertEqual(linked["status"], "historical-claim")
        self.assertEqual(linked["resolved_reference"]["claim"], updated)
        source = inbox.show_source(self.path, hit["source_id"])
        self.assertEqual(source["record"]["text"], source_text)
        pinned = inbox.search_sources(self.path, query, at_position=1, with_usage=True)
        self.assertIsNone(pinned["pending_count"])
        self.assertEqual(pinned["positions"], {"reconciliation": 1, "intake": None})
        self.assertEqual(pinned["hits"][0]["usage"]["active"]["claims"], [historical])
        self.assertEqual(pinned["hits"][0]["usage"]["historical"]["claims"], [])
        inbox.restore(self.path, "undo-condense", base_position=2,
                      request={"baseRevision": 2, "targetPosition": 1, "reason": "Check discovery after restore."})
        restored = inbox.search_sources(self.path, query, with_usage=True)
        self.assertEqual(restored["hits"][0]["usage"]["active"]["claims"], [historical])
        self.assertEqual(restored["hits"][0]["usage"]["historical"]["claims"], [active])
        inbox.replay(self.path, "redo-condense", base_position=3, journal_position=1, base_revision=3)
        self.assertEqual(inbox.search_sources(self.path, query, with_usage=True)["hits"], report["hits"])
        self.assertEqual(inbox.search_sources(self.path, query, at_position=1, with_usage=True), pinned)

    def test_source_search_literal_locations_open_exact_excerpt_bytes(self):
        excerpts = []
        for start, text in ((8, "é copper"), (128, "checklist copper")):
            raw = text.encode()
            excerpts.append({"startByte": start, "endByte": start + len(raw), "text": text,
                             "sha256": hashlib.sha256(raw).hexdigest()})
        source = {**SOURCE, "text": "\n\n".join(row["text"] for row in excerpts), "excerpts": excerpts}
        inbox.receive(self.path, "count-one", source)
        self.assertEqual(inbox.search_sources(self.path, "copper", locate_literal=True)["hits"], [])
        request = reconciliation()
        claim, = request["analysis"]["assertions"]
        claim["evidence"] = [{"source": "count-one", "quote": "checklist"}]
        inbox.commit(self.path, "apply-one", **request)
        inbox.receive(self.path, "count-two", {**SOURCE, "text": "copper"})
        physical = self.path.read_bytes()
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main(["--db", str(self.path), "search-sources", "--query", "copper",
                                         "--locate-literal", "--with-usage", "--at-position", "1"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["positions"], {"reconciliation": 1, "intake": None})
        hit, = result["hits"]
        self.assertEqual(hit["source_id"], "count-one")
        self.assertEqual(hit["usage"]["active"]["claims"][0]["quote_match_terms"], [])
        self.assertEqual(hit["literal_locations"], {"basis": "recorded-source-bytes", "truncated": False,
                         "matches": [{"startByte": 11, "endByte": 17}, {"startByte": 138, "endByte": 144}]})
        for ref in hit["literal_locations"]["matches"]:
            span = inbox.source_span(self.path, hit["source_id"], start=ref["startByte"], end=ref["endByte"],
                                     expected_source_record_sha256=hit["source_record_sha256"], at_position=1)
            self.assertEqual((span["status"], span["quote"]), ("source-span", "copper"))
        for query in ("copper\n\nchecklist", "Copper"):
            lexical, = inbox.search_sources(self.path, query, locate_literal=True)["hits"]
            self.assertEqual(lexical["literal_locations"]["matches"], [])
        plain, = inbox.search_sources(self.path, "copper")["hits"]
        self.assertNotIn("literal_locations", plain)
        self.assertNotIn("source_record_sha256", plain)
        self.assertEqual(self.path.read_bytes(), physical)

    def test_source_search_usage_limit_is_separate_from_source_limit(self):
        inbox.receive(self.path, "count-one", SOURCE)
        request = reconciliation()
        original, = request["analysis"]["assertions"]
        claims = [{**original, "id": f"count-{i:02}"} for i in range(10)]
        request["analysis"]["assertions"] = claims
        request["patch"]["operations"] = [{"op": "add", "assertion": claim} for claim in claims]
        request["patch"]["accounting"]["count-one"]["claims"] = [claim["id"] for claim in claims]
        inbox.commit(self.path, "fixture-counts", **request)
        report = inbox.search_sources(self.path, "lanterns", limit=1, with_usage=True)
        self.assertFalse(report["truncated"])
        usage = report["hits"][0]["usage"]
        self.assertEqual(usage["active"], {"claims": [
            {"id": c["id"], "scope": c["scope"], "quote_match_terms": ["lanterns"]} for c in claims[:8]],
            "truncated": True})
        self.assertEqual(usage["historical"], {"claims": [], "truncated": False})

    def test_source_search_quote_matches_do_not_leak_between_cited_records(self):
        first = {**SOURCE, "text": SOURCE["text"] + " Use the copper checklist."}
        second = {**SOURCE, "text": "Copper checklist: verify two passes."}
        inbox.receive(self.path, "count-one", first)
        inbox.receive(self.path, "count-two", second)
        request = reconciliation()
        claim, = request["analysis"]["assertions"]
        claim["evidence"].append({"source": "count-two", "quote": second["text"]})
        request["batch"].append("count-two")
        request["patch"]["accounting"]["count-two"] = request["patch"]["accounting"]["count-one"]
        inbox.commit(self.path, "record-two-sources", **request)
        report = inbox.search_sources(self.path, "copper", with_usage=True)
        self.assertEqual({hit["source_id"]: hit["source_match_terms"] for hit in report["hits"]},
                         {"count-one": ["copper"], "count-two": ["copper"]})
        self.assertEqual({hit["source_id"]: hit["usage"]["active"]["claims"][0]["quote_match_terms"]
                          for hit in report["hits"]}, {"count-one": [], "count-two": ["copper"]})

    def test_durable_source_free_consolidation_preserves_history_and_replays(self):
        for key in ("count-one", "count-two", "count-three"):
            inbox.receive(self.path, key, SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.commit(self.path, "apply-two", **reconciliation("count-two", base_position=1, revision=1))
        before = inbox.snapshot(self.path)["state"]
        inbox.refresh_projection(self.path)
        claim = {**before["claims"]["claim-count-one"], "id": "combined-count", "evidence": [
            c for old in before["claims"].values() for c in old["evidence"]]}
        patch_value = {"baseRevision": 2, "accounting": {}, "rationale": "Keep one scoped instruction.",
                       "operations": [{"op": "add", "assertion": claim}, *[
                           {"op": "retire", "id": key, "replacement": claim["id"], "reason": "Same scoped instruction."}
                           for key in before["claims"]]]}
        args = {"base_position": 2, "patch": patch_value, "analysis": {"assertions": [claim]}, "route": {"action": "analyze"}}
        receipt = inbox.maintain(self.path, "combine-counts", **args)
        self.assertEqual(inbox.maintain(self.path, "combine-counts", **args), receipt)
        self.assertEqual(inbox.verify_patch_request(self.path, "combine-counts", "maintain", args)["position"], 3)
        with self.assertRaisesRegex(ValueError, "does not match a recorded receipt"):
            inbox.verify_patch_request(self.path, "combine-counts", "commit", {**args, "batch": []})
        after = inbox.snapshot(self.path)["state"]
        self.assertEqual(after["processed"], before["processed"])
        self.assertEqual(after["received"], before["received"])
        self.assertEqual(list(after["claims"]), ["combined-count"])
        for key, old in before["claims"].items():
            self.assertEqual(wb.resolve(after, key), claim)
            self.assertEqual(after["history"][key], old)
        self.assertEqual(inbox.explain(self.path, 3)["kind"], "maintenance")
        self.assertEqual(inbox.projection(self.path)["status"], "behind")
        inbox.restore(self.path, "undo-combine", base_position=3,
                      request={"baseRevision": 3, "targetPosition": 2, "reason": "Restore both earlier claims."})
        inbox.replay(self.path, "redo-combine", base_position=4, journal_position=2, base_revision=4)
        self.assertEqual(wb.material(inbox.snapshot(self.path)["state"]), wb.material(after))

    def test_source_free_no_change_and_pending_evidence_guard(self):
        inbox.receive(self.path, "count-one", SOURCE)
        inbox.commit(self.path, "apply-one", **reconciliation())
        inbox.receive(self.path, "count-two", SOURCE)
        before = inbox.snapshot(self.path)
        empty = {"base_position": 1, "patch": {"baseRevision": 1, "accounting": {}, "operations": [], "rationale": "Retain."},
                 "analysis": reconciliation()["analysis"], "route": {"action": "analyze"}}
        self.assertEqual(inbox.maintain(self.path, "maintenance-one", **empty)["status"], "no-change")
        with self.assertRaisesRegex(ValueError, "does not match a recorded receipt"):
            inbox.verify_patch_request(self.path, "maintenance-one", "maintain", empty)
        self.assertEqual(inbox.snapshot(self.path), before)
        self.assertEqual(inbox.activity(self.path)["rejections"], [])
        invalid = reconciliation("count-two", base_position=1, revision=1)
        del invalid["batch"]
        invalid["patch"]["accounting"] = {}
        with self.assertRaisesRegex(ValueError, "unavailable source"):
            inbox.maintain(self.path, "maintenance-one", **invalid)
        self.assertEqual(inbox.snapshot(self.path), before)
        self.assertEqual(inbox.activity(self.path)["rejections"], [(1, "maintenance-one", 1)])
        pending = reconciliation("count-two", base_position=1, revision=1)
        self.assertEqual(inbox.commit(self.path, "maintenance-one", **pending)["position"], 2)

    def test_cli_snapshot_is_offline_and_exclusive(self):
        source_path = self.path.with_name("source.json")
        source_path.write_text(json.dumps(SOURCE))
        report_path = self.path.with_name("report.json")
        command = ["--db", str(self.path)]
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(inbox.main([*command, "receive", "--source-id", "count-one", "--source", str(source_path)]), 0)
            self.assertEqual(json.loads(output.getvalue())["status"], "received-pending")
            request_path = self.path.with_name("request.json")
            request_path.write_text(json.dumps(reconciliation()))
            self.assertEqual(inbox.main([*command, "commit", "--operation-id", "apply-one", "--request", str(request_path)]), 0)
            self.assertEqual(inbox.main([*command, "snapshot", "--output", str(report_path)]), 0)
            with self.assertRaises(FileExistsError):
                inbox.main([*command, "snapshot", "--output", str(report_path)])
        self.assertEqual(json.loads(report_path.read_text()), inbox.snapshot(self.path))
