"""Exercise a staggered cutoff update with fixed, authored proposals."""

import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import condition_inbox_text, condition_inbox_view as durable, condition_item_view as reader, source_inbox as inbox
from test_condition_item_view import packet
from test_condition_transfer import block, cases


QUERY = {"audience": "visitor", "item": "permit", "first": 0, "last": 35}


def sequence():
    old = block("permit", "basket", "usher", 23)
    revised = block("permit", "basket", "usher", 26)
    return (packet(sign=old, guide=old), packet(sign=revised, guide=old), packet(sign=revised, guide=revised))


def receive(path, key, text):
    label = key.rsplit("-", 1)[0]
    return inbox.receive(path, key, {"kind": "document", "text": text,
                                     "anchor": f"fixture://permit/{label}", "scope": "permit returns"})


def reconcile(path, *keys):
    saved = inbox.snapshot(path)
    state = saved["state"]
    claims = [{"id": f"claim-{key}", "text": state["received"][key]["text"], "scope": "permit returns",
               "attribution": "expressed", "evidence": [{"source": key, "quote": state["received"][key]["text"]}]}
              for key in keys]
    patch = {"baseRevision": state["revision"], "rationale": "Record the supplied source versions.",
             "operations": [{"op": "add", "assertion": claim} for claim in claims],
             "accounting": {key: {"mode": "represented", "claims": [claim["id"]], "reason": "Cited."}
                            for key, claim in zip(keys, claims, strict=True)}}
    return inbox.commit(path, f"commit-{keys[0]}", base_position=saved["reconciliation_position"], patch=patch,
                        batch=list(keys), analysis={"assertions": claims}, route={"action": "analyze"})


class ConditionRevisionSequenceTests(unittest.TestCase):
    def assert_durable_segments(self, view, value, raw):
        expected = reader.timeline("badges", value, raw, **QUERY)["segments"]
        for segment in expected:
            for row in segment["view"]["rows"]:
                for cite in row["citations"]:
                    self.assertEqual(cite.pop("anchor"), f"fixture://condition-extraction/{cite['source']}")
                    self.assertIn(cite["source"], view["source_ids"])
                    self.assertIn(cite["source"], view["source_anchors"])
        self.assertEqual(view["segments"], expected)

    def test_durable_revisions_distinguish_receipt_from_processing_and_keep_prefixes(self):
        snapshots = sequence()
        selections = ({"sign": "sign-old", "guide": "guide-old"}, {"sign": "sign-new", "guide": "guide-old"},
                      {"sign": "sign-new", "guide": "guide-new"})
        with TemporaryDirectory() as directory:
            path = Path(directory) / "inbox.sqlite"

            def render(step, **options):
                before = path.read_bytes()
                labels = {key: snapshots[step][0][key] for key in ("audiences", "routes")}
                result = durable.timeline(path, "badges", selections[step], snapshots[step][1], **labels, **QUERY, **options)
                self.assertEqual(path.read_bytes(), before)
                return result

            first = snapshots[0][0]["sources"]
            for label, key in selections[0].items():
                receive(path, key, first[label])
            reconcile(path, *selections[0].values())
            old = render(0)
            self.assertEqual((old["status"], old["pending"]), ("timeline", []))
            self.assertEqual(old["positions"], {"reconciliation": 1, "intake": 2})
            self.assert_durable_segments(old, *snapshots[0])
            for step, label in ((1, "sign"), (2, "guide")):
                key = selections[step][label]
                text = snapshots[step][0]["sources"][label]
                receipt = receive(path, key, text)
                self.assertEqual(receive(path, key, text), receipt)
                with patch.object(durable.reader, "timeline", side_effect=AssertionError("pending data reached compiler")):
                    pending = render(step)
                    self.assertEqual(pending["status"], "source-selection-unavailable")
                    self.assertEqual(pending["unavailable_sources"], {label: "not-processed"})
                    self.assertEqual(pending["pending"], [key])
                    self.assertEqual(pending["positions"], {"reconciliation": step, "intake": step + 2})
                    past = render(step - 1)
                    self.assertEqual((past["status"], past["segments"]), ("pending-intake", []))
                    unavailable = render(step, at_position=step)
                    self.assertEqual(unavailable["unavailable_sources"], {label: "not-in-prefix"})
                self.assertNotIn(text, json.dumps(pending))
                reconcile(path, key)
                current = render(step)
                self.assertEqual(current["reconciliation_position"], step + 1)
                self.assertEqual(current["positions"], {"reconciliation": step + 1, "intake": step + 2})
                self.assertEqual(current["source_ids"], selections[step])
                self.assertEqual(current["source_anchors"], {"sign": "fixture://permit/sign", "guide": "fixture://permit/guide"})
                self.assertEqual(current["status"], "timeline", current.get("failure"))
                self.assert_durable_segments(current, *snapshots[step])
                for segment in current["segments"]:
                    self.assert_literal_citations(segment["view"], snapshots[step][0]["sources"])
            for step in range(3):
                historical = render(step, at_position=step + 1)
                self.assertIsNone(historical["pending"])
                self.assertEqual(historical["positions"], {"reconciliation": step + 1, "intake": None})
                self.assert_durable_segments(historical, *snapshots[step])
            self.assertEqual(render(0, at_position=1)["source_sha256"], old["source_sha256"])

            # Restore the conflict without deleting the guide's later receipt.
            conflict = render(1, at_position=2)
            agreed = render(2)
            common = {"case": "badges", **QUERY, **{key: snapshots[0][0][key] for key in ("audiences", "routes")}}
            before = {**common, "selected": selections[1], "at_position": 2}
            after = {**common, "selected": selections[2]}

            def compare(after_request, **options):
                return durable.compare(path, before, snapshots[1][1], after_request, snapshots[2][1], **options)

            pinned = {**after, "at_position": 3}
            historical_receipt = compare(pinned, emit_receipt=True)
            current_receipt = compare(after, emit_receipt=True)
            self.assertEqual(compare(after, expected_receipt=current_receipt)["comparison_receipt"], "matched")
            saved = inbox.snapshot(path)
            request = {"baseRevision": saved["state"]["revision"], "targetPosition": 2,
                       "reason": "Restore the contested cutoff for recovery testing."}
            restored = inbox.restore(path, "restore-conflict", base_position=3, request=request,
                                     expected_state_sha256=inbox.state_digest(saved["state"]))
            self.assertEqual(restored["position"], 4)
            with patch.object(durable.reader, "timeline", side_effect=AssertionError("reopened revision reached compiler")):
                pending = render(2)
                self.assertEqual((pending["status"], pending["pending"], pending["unavailable_sources"], pending["segments"]),
                                 ("source-selection-unavailable", ["guide-new"], {"guide": "not-processed"}, []))
                self.assertEqual(pending["positions"], {"reconciliation": 4, "intake": 4})
                self.assertEqual(render(1)["status"], "pending-intake")
                held = compare(after, expected_receipt=current_receipt)
                self.assertEqual((held["status"], held["changes"]), ("comparison-unavailable", []))
                self.assertEqual(held["sides"]["after"]["pending"], ["guide-new"])
                stale = render(2, expected_positions=agreed["positions"])
                self.assertEqual(stale, {"status": "position-mismatch", "positions": {"reconciliation": 4, "intake": 4},
                                         "expected_positions": agreed["positions"], "segments": []})
            self.assertEqual(render(1, at_position=4)["segments"], conflict["segments"])
            self.assertEqual(render(2, at_position=3)["segments"], agreed["segments"])
            self.assertEqual(render(2, at_position=4)["unavailable_sources"], {"guide": "not-processed"})

            recovery_base = inbox.snapshot(path)["state"]
            replay_request = {"base_position": 4, "journal_position": 2, "base_revision": restored["revision"],
                              "expected_state_sha256": inbox.state_digest(recovery_base)}
            replayed = inbox.replay(path, "replay-agreement", **replay_request)
            self.assertEqual(replayed["position"], 5)
            self.assertEqual(inbox.replay(path, "replay-agreement", **replay_request), replayed)
            current = render(2)
            self.assertEqual(current["pending"], [])
            self.assertEqual(current["segments"], agreed["segments"])
            self.assertEqual(current["source_sha256"], agreed["source_sha256"])
            self.assertEqual(current["positions"], {"reconciliation": 5, "intake": 4})
            self.assertEqual(render(2, expected_positions=current["positions"]), current)
            self.assertEqual(render(2, at_position=3, expected_positions={"reconciliation": 3, "intake": None})["segments"],
                             agreed["segments"])
            self.assertEqual(compare(pinned, expected_receipt=historical_receipt)["comparison_receipt"], "matched")
            mismatch = compare(after, expected_receipt=current_receipt)
            self.assertEqual((mismatch["reason"], mismatch["changes"]), ("receipt-input-mismatch", []))
            self.assertEqual(inbox.activity(path)["positions"], (5, 4))
            self.assertEqual(inbox.check_inbox(path, audit_journal=True)["journal_audit"], "rebuilt-in-memory")

    def test_durable_cli_compares_two_checked_views_from_one_snapshot(self):
        old, revised, _ = sequence()
        selection = {"sign": "sign-old", "guide": "guide-old"}
        before = {"case": "badges", "selected": selection, "at_position": 1, **QUERY,
                  **{key: old[0][key] for key in ("audiences", "routes")}}
        after = {key: value for key, value in before.items() if key != "at_position"}
        after["selected"] = {**selection, "sign": "sign-new"}
        with TemporaryDirectory() as directory:
            db, left, left_raw, right, right_raw = (Path(directory) / name for name in
                                                    ("inbox.sqlite", "before.json", "before-proposal.json",
                                                     "after.json", "after-proposal.json"))
            for label, key in selection.items():
                receive(db, key, old[0]["sources"][label])
            reconcile(db, *selection.values())
            receive(db, "sign-new", revised[0]["sources"]["sign"])
            with patch.object(durable.reader, "timeline", side_effect=AssertionError("rendered an unavailable comparison")):
                unavailable = durable.compare(db, before, old[1], after, revised[1])
            self.assertEqual((unavailable["status"], unavailable["changes"]), ("comparison-unavailable", []))
            self.assertEqual(unavailable["sides"]["before"]["status"], "not-rendered")
            self.assertEqual(unavailable["sides"]["after"]["unavailable_sources"], {"sign": "not-processed"})
            self.assertNotIn(revised[0]["sources"]["sign"], json.dumps(unavailable))

            reconcile(db, "sign-new")
            after["expected_positions"] = {"reconciliation": 2, "intake": 3}
            with patch.object(inbox, "_reader_state", wraps=inbox._reader_state) as snapshot:
                result = durable.compare(db, before, old[1], after, revised[1])
            snapshot.assert_called_once_with(db)
            self.assertEqual(result["status"], "changed")
            self.assertEqual(result["sides"]["before"]["positions"], {"reconciliation": 1, "intake": None})
            self.assertEqual(result["sides"]["after"]["positions"], after["expected_positions"])
            self.assertEqual(result["sides"]["after"]["source_ids"], after["selected"])
            changes = [row for row in result["changes"] if "outcome" in row["kinds"]]
            change, = changes
            self.assertEqual((change["first"], change["last"], change["after"]["status"]), (24, 26, "contested"))
            self.assertIsNone(change["after"]["candidate_route"])
            physical = db.read_bytes()
            for side in ("before", "after"):
                metadata = result["sides"][side]
                for row in change[side]["rows"]:
                    for cite in row["citations"]:
                        label = cite["source"]
                        span = inbox.source_span(db, metadata["source_ids"][label], start=cite["startByte"], end=cite["endByte"],
                                                 expected_source_record_sha256=metadata["source_record_sha256"][label],
                                                 at_position=metadata["positions"]["reconciliation"])
                        self.assertEqual((span["status"], span["anchor"], span["quote"]),
                                         ("source-span", metadata["source_anchors"][label], cite["quote"]))
            self.assertEqual(db.read_bytes(), physical)
            with patch.object(durable.reader, "timeline", side_effect=AssertionError("rendered a stale comparison")):
                stale = durable.compare(db, before, old[1], {**after, "expected_positions": {"reconciliation": 1, "intake": 3}},
                                        revised[1])
            self.assertEqual((stale["sides"]["after"]["status"], stale["changes"]), ("position-mismatch", []))
            invalid = durable.compare(db, before, old[1], after, old[1], emit_receipt=True)
            self.assertEqual((invalid["sides"]["after"]["status"], invalid["changes"]), ("rejected-extraction", []))
            with self.assertRaisesRegex(ValueError, "same case, query, and label lists"):
                durable.compare(db, before, old[1], {**after, "last": 36}, revised[1])

            left.write_text(json.dumps(before))
            left_raw.write_bytes(old[1])
            right.write_text(json.dumps(after))
            right_raw.write_bytes(revised[1])
            paths = (db, left, left_raw, right, right_raw)
            originals = [path.read_bytes() for path in paths]
            command = [sys.executable, "-m", "scripts.condition_inbox_view", "--db", str(db), "--request", str(right),
                       "--proposal", str(right_raw), "--before-request", str(left), "--before-proposal", str(left_raw)]
            replay = subprocess.run(command, capture_output=True, text=True, timeout=15)
            self.assertEqual(replay.returncode, 0, replay.stderr)
            self.assertEqual(json.loads(replay.stdout), result)
            emitted = subprocess.run([*command, "--emit-comparison-receipt"], capture_output=True, text=True, timeout=15)
            self.assertEqual(emitted.returncode, 0, emitted.stderr)
            receipt = Path(directory) / "receipt.json"
            receipt.write_text(emitted.stdout)
            verified = subprocess.run([*command, "--comparison-receipt", str(receipt)],
                                      capture_output=True, text=True, timeout=15)
            self.assertEqual(verified.returncode, 0, verified.stderr)
            self.assertEqual(json.loads(verified.stdout), {**result, "comparison_receipt": "matched"})
            text_command = [*command, "--format", "text", "--comparison-receipt", str(receipt)]
            text_verified = subprocess.run(text_command, capture_output=True, text=True, timeout=15)
            self.assertEqual(text_verified.returncode, 0, text_verified.stderr)
            self.assertIn("Comparison receipt matched", text_verified.stdout)
            self.assertEqual(receipt.read_text(), emitted.stdout)
            self.assertEqual([path.read_bytes() for path in paths], originals)
            right_raw.write_bytes(revised[1] + b"\n")
            mismatch = subprocess.run([*command, "--comparison-receipt", str(receipt)],
                                      capture_output=True, text=True, timeout=15)
            self.assertEqual(mismatch.returncode, 2, mismatch.stderr)
            self.assertEqual(json.loads(mismatch.stdout), {**QUERY, "status": "comparison-unavailable", "changes": [],
                                                          "reason": "receipt-input-mismatch"})
            text_mismatch = subprocess.run(text_command, capture_output=True, text=True, timeout=15)
            self.assertEqual(text_mismatch.returncode, 2, text_mismatch.stderr)
            self.assertIn("receipt-input-mismatch", text_mismatch.stdout)
            self.assertNotIn("Literal evidence", text_mismatch.stdout)

    def test_compact_comparison_separates_outcomes_evidence_and_pending_intake(self):
        old, revised, _ = sequence()
        with TemporaryDirectory() as directory:
            db, left, left_raw, right, right_raw = (Path(directory) / name for name in
                                                    ("inbox.sqlite", "before.json", "before-proposal.json",
                                                     "after.json", "after-proposal.json"))
            selection = {"sign": "sign-old", "guide": "guide-old"}
            for label, key in selection.items():
                receive(db, key, old[0]["sources"][label])
            reconcile(db, *selection.values())
            receive(db, "sign-new", revised[0]["sources"]["sign"])
            before = {"case": "badges", **QUERY, "selected": selection, "at_position": 1,
                      **{key: old[0][key] for key in ("audiences", "routes")}}
            after = {key: value for key, value in before.items() if key != "at_position"}
            after["selected"] = {**selection, "sign": "sign-new"}
            left_raw.write_bytes(old[1])
            right_raw.write_bytes(revised[1])
            command = [sys.executable, "-m", "scripts.condition_inbox_view", "--db", str(db), "--request", str(right),
                       "--proposal", str(right_raw), "--before-request", str(left), "--before-proposal", str(left_raw), "--format", "text"]

            def run(*, last=35, code=0):
                left.write_text(json.dumps({**before, "last": last}))
                right.write_text(json.dumps({**after, "last": last}))
                paths = (db, left, left_raw, right, right_raw)
                originals = [path.read_bytes() for path in paths]
                result = subprocess.run(command, capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, code, result.stderr)
                self.assertEqual([path.read_bytes() for path in paths], originals)
                return result.stdout

            held = run(code=2)
            self.assertIn("Comparison unavailable; no diff", held)
            self.assertNotIn("Reader outcome changes", held)
            self.assertIn('Pending intake: "sign-new"', held)
            self.assertIn("sign: not-processed", held)
            self.assertNotIn("Candidate route", held)
            self.assertNotIn("Literal evidence", held)
            self.assertNotIn("Record SHA-256", held)
            reconcile(db, "sign-new")
            output = run()
            summary, details = output.split("\nChange details", 1)
            self.assertIn("  24–26: Candidate route: basket → Conflicting guidance; no route recommended", summary)
            self.assertEqual(re.findall(r"^([\d–]+): Changed .*reader outcome.*$", details, re.MULTILINE), ["24–26"])
            self.assertIn("Before: Candidate route: basket", output)
            self.assertIn("After: Conflicting guidance; no route recommended", output)
            self.assertIn("Selected source records changed: sign", output)
            self.assertIn("Historical intake and pending coverage are not reconstructed", output)
            self.assertIn('sign: "sign-new" at "fixture://permit/sign"', output)

            def check_evidence(rendered):
                details, evidence = rendered.split("\nLiteral evidence ", 1)
                spans = re.findall(r"^  \[E(\d+)\] (before|after|both)/(\S+) \[(\d+):(\d+)\] (.*)$", evidence, re.MULTILINE)
                self.assertEqual(set(re.findall(r"\[E(\d+)\]", details)), {number for number, *_ in spans})
                selections = re.split(r"\n(?:Before|After) selection\n", details)[1:]
                metadata = {}
                for side, selection in zip(("before", "after"), selections, strict=True):
                    position = int(re.search(r"^Reconciliation position: (\d+);", selection, re.MULTILINE)[1])
                    records = re.findall(r"^  (\S+): (.+) at (.+)\n    Record SHA-256: ([0-9a-f]{64})$", selection, re.MULTILINE)
                    self.assertEqual({label for label, *_ in records}, {"guide", "sign"})
                    metadata[side] = {label: (json.loads(key), json.loads(anchor), digest, position)
                                      for label, key, anchor, digest in records}
                guides = {}
                for number, side, source, first, end, quote in spans:
                    for owner in ("before", "after") if side == "both" else (side,):
                        key, anchor, digest, position = metadata[owner][source]
                        checked = inbox.source_span(db, key, start=int(first), end=int(end),
                                                    expected_source_record_sha256=digest, at_position=position)
                        self.assertEqual((checked["status"], checked["anchor"], checked["quote"]),
                                         ("source-span", anchor, json.loads(quote)))
                    if source == "guide":
                        self.assertNotIn((first, end, quote), guides.setdefault(side, {}))
                        guides[side][first, end, quote] = number
                return guides

            shared = check_evidence(output)
            self.assertEqual(set(shared), {"both"})
            self.assertTrue(shared["both"])
            same_outcome = run(last=23)
            self.assertIn("Reader outcomes unchanged; see other changes below", same_outcome)
            self.assertIn("0–23: Changed source rule windows, evidence", same_outcome)
            self.assertIn("Source rule: Use usher (minutes 0–26)", same_outcome)
            self.assertNotIn("Changed reader outcome", same_outcome)

            inbox.receive(db, "guide-copy", {"kind": "document", "text": revised[0]["sources"]["guide"],
                                              "anchor": "fixture://reissued/guide", "scope": "permit returns"})
            reconcile(db, "guide-copy")
            after["selected"]["guide"] = "guide-copy"
            reissued = run()
            self.assertIn("Selected source records changed: guide, sign", reissued)
            separate = check_evidence(reissued)
            self.assertEqual(set(separate), {"before", "after"})
            self.assertEqual(separate["before"].keys(), shared["both"].keys())
            self.assertEqual(separate["after"].keys(), shared["both"].keys())
            self.assertTrue(set(separate["before"].values()).isdisjoint(separate["after"].values()))

    def test_compact_comparison_groups_adjacent_outcomes_but_keeps_evidence_windows(self):
        old, sign, middle = (block("permit", "basket", "usher", cutoff) for cutoff in (23, 26, 25))
        value, before = packet(sign=old, guide=old, notice=old)
        revised, after = packet(sign=sign, guide=old, notice=middle)
        request = {"case": "badges", **QUERY, **{key: value[key] for key in ("audiences", "routes")}}
        selected = {label: f"{label}-old" for label in value["sources"]}
        updated = {**selected, "sign": "sign-new", "notice": "notice-new"}
        with TemporaryDirectory() as directory:
            db = Path(directory) / "inbox.sqlite"
            for label, key in selected.items():
                receive(db, key, value["sources"][label])
            reconcile(db, *selected.values())
            for label in ("sign", "notice"):
                receive(db, updated[label], revised["sources"][label])
            reconcile(db, "sign-new", "notice-new")
            result = durable.compare(db, {**request, "selected": selected, "at_position": 1}, before,
                                     {**request, "selected": updated}, after)
        output = condition_inbox_text.render_comparison(result)
        summary, details = output.split("\nChange details", 1)
        self.assertEqual(re.findall(r"^  (\d+–\d+): Candidate route: basket → Conflicting guidance", summary, re.MULTILINE),
                         ["24–26"])
        self.assertIn("24–25: Changed reader outcome", details)
        self.assertIn("26: Changed reader outcome", details)
        self.assertIn("after/notice", details)

    def test_compact_summary_does_not_join_across_an_unchanged_outcome(self):
        basket = {"status": "candidate-guidance", "candidate_route": "basket"}
        conflict = {"status": "contested", "candidate_route": None}
        changes = [{"first": 24, "last": 24, "kinds": ["outcome"], "before": basket, "after": conflict},
                   {"first": 25, "last": 25, "kinds": ["citations"], "before": basket, "after": basket},
                   {"first": 26, "last": 26, "kinds": ["outcome"], "before": basket, "after": conflict},
                   {"first": 27, "last": 27, "kinds": ["outcome"], "before": conflict, "after": basket}]
        windows = condition_inbox_text._outcome_windows(changes)
        self.assertEqual([window[:2] for window in windows], [(24, 24), (26, 26), (27, 27)])

    def test_compact_comparison_keeps_quote_only_changes_distinct(self):
        document, rules = block("permit", "basket", "usher", 23)
        value, before = packet(sign=(document, rules))
        _, after = packet(sign=(document, [{**rules[0], "quote": document}, rules[1]]))
        request = {"case": "badges", "selected": {"sign": "sign-old"}, **QUERY,
                   **{key: value[key] for key in ("audiences", "routes")}}
        with TemporaryDirectory() as directory:
            db = Path(directory) / "inbox.sqlite"
            receive(db, "sign-old", document)
            reconcile(db, "sign-old")
            result = durable.compare(db, request, before, request, after)
        change, = result["changes"]
        self.assertEqual(change["kinds"], ["citations"])
        output = condition_inbox_text.render_comparison(result)
        self.assertIn("24–35: Changed evidence", output)
        self.assertNotIn("source rule windows", output)
        self.assertIn("before/sign", output)
        self.assertIn("after/sign", output)
        self.assertIn("both/sign", output)

    def test_compact_comparison_reports_replaced_record_without_a_guidance_change(self):
        (value, raw), _, _ = sequence()
        selection = {"sign": "sign-old", "guide": "guide-old"}
        before = {"case": "badges", "selected": selection, "at_position": 1, **QUERY,
                  **{key: value[key] for key in ("audiences", "routes")}}
        after = {key: option for key, option in before.items() if key != "at_position"}
        after["selected"] = {**selection, "sign": "sign-copy"}
        with TemporaryDirectory() as directory:
            db = Path(directory) / "inbox.sqlite"
            for label, key in selection.items():
                receive(db, key, value["sources"][label])
            reconcile(db, *selection.values())
            inbox.receive(db, "sign-copy", {"kind": "document", "text": value["sources"]["sign"],
                                             "anchor": "fixture://reissued/sign", "scope": "permit returns"})
            reconcile(db, "sign-copy")
            result = durable.compare(db, before, raw, after, raw)
            self.assertEqual((result["status"], result["changes"]), ("unchanged", []))
            output = condition_inbox_text.render_comparison(result)
            self.assertIn("No rendered timeline changes in this window", output)
            self.assertIn("Selected source records changed: sign", output)
            self.assertIn('sign: "sign-old" at "fixture://permit/sign"', output)
            self.assertIn('sign: "sign-copy" at "fixture://reissued/sign"', output)

    def test_durable_receipt_detects_drift_when_diff_stays_empty(self):
        (value, raw), _, _ = sequence()
        selected = {"sign": "sign-old", "guide": "guide-old"}
        request = {"case": "badges", "selected": selected, **QUERY,
                   **{key: value[key] for key in ("audiences", "routes")}}
        with TemporaryDirectory() as directory:
            db, other = (Path(directory) / name for name in ("inbox.sqlite", "other.sqlite"))
            for path, anchor in ((db, "fixture://permit/"), (other, "fixture://different/")):
                for label, key in selected.items():
                    inbox.receive(path, key, {"kind": "document", "text": value["sources"][label],
                                              "anchor": anchor + label, "scope": "permit returns"})
                reconcile(path, *selected.values())
                view = durable.compare(path, request, raw, request, raw)
                self.assertEqual((view["status"], view["changes"]), ("unchanged", []))
            saved = durable.compare(db, request, raw, request, raw, emit_receipt=True)
            with patch.object(durable.reader, "timeline", side_effect=AssertionError("mismatched inputs reached renderer")):
                mismatch = durable.compare(other, request, raw, request, raw, expected_receipt=saved)
            self.assertEqual((mismatch["reason"], mismatch["changes"]), ("receipt-input-mismatch", []))

            original = durable.reader.timeline

            def drift(*args, **kwargs):
                view = original(*args, **kwargs)
                for segment in view["segments"]:
                    segment["view"]["notice"] = "Different rendering on both sides."
                return view

            with patch.object(durable.reader, "timeline", side_effect=drift):
                changed_view = durable.compare(db, request, raw, request, raw)
                self.assertEqual((changed_view["status"], changed_view["changes"]), ("unchanged", []))
                mismatch = durable.compare(db, request, raw, request, raw, expected_receipt=saved)
            self.assertEqual((mismatch["reason"], mismatch["changes"]), ("receipt-view-mismatch", []))

    def test_compact_cli_preserves_conflict_windows_and_literal_evidence(self):
        value, raw = sequence()[1]
        selected = {"sign": "sign-new", "guide": "guide-old"}
        request = {"case": "badges", "selected": selected, **QUERY,
                   **{key: value[key] for key in ("audiences", "routes")}}
        with TemporaryDirectory() as directory:
            db, query, proposal = (Path(directory) / name for name in ("inbox.sqlite", "query.json", "proposal.json"))
            for label, key in selected.items():
                receive(db, key, value["sources"][label])
            reconcile(db, *selected.values())
            query.write_text(json.dumps(request))
            proposal.write_bytes(raw)
            paths = (db, query, proposal)
            originals = [path.read_bytes() for path in paths]
            command = [sys.executable, "-m", "scripts.condition_inbox_view", "--db", str(db), "--request", str(query),
                       "--proposal", str(proposal), "--format", "text"]
            result = subprocess.run(command, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual([path.read_bytes() for path in paths], originals)
            findings, evidence = result.stdout.split("\nLiteral evidence ", 1)
            self.assertTrue(findings.startswith("permit / visitor — whole minutes before closing (inclusive)"))
            early, conflict, late = re.split(r"\n(?=24–26:|27–35:)", findings)
            self.assertIn("0–23: Candidate route: usher", early)
            self.assertTrue(conflict.startswith("24–26: Conflicting guidance; no route recommended"))
            self.assertIn("Source rule: Use basket", conflict)
            self.assertIn("Source rule: Use usher", conflict)
            self.assertNotIn("Candidate route", conflict)
            self.assertTrue(late.startswith("27–35: Candidate route: basket"))
            self.assertIn('sign: "sign-new" at "fixture://permit/sign"', findings)
            refs = re.findall(r"\[E(\d+)\]", findings)
            spans = re.findall(r"^  \[E(\d+)\] (\S+) \[(\d+):(\d+)\] (.*)$", evidence, re.MULTILINE)
            self.assertEqual(set(refs), {number for number, *_ in spans})
            self.assertGreater(len(refs), len(spans))
            self.assertEqual(len(spans), len({tuple(span[1:]) for span in spans}))
            for _, source, first, end, quote in spans:
                literal = value["sources"][source].encode()[int(first):int(end)]
                self.assertEqual(json.loads(quote).encode(), literal)

            receive(db, "guide-new", sequence()[2][0]["sources"]["guide"])
            held = subprocess.run(command, capture_output=True, text=True, timeout=15)
            self.assertEqual(held.returncode, 2, held.stderr)
            self.assertIn('Pending intake: "guide-new"', held.stdout)
            self.assertIn("No timeline: pending-intake", held.stdout)
            self.assertNotIn("Candidate route", held.stdout)
            self.assertNotIn("Literal evidence", held.stdout)

    def test_compact_view_keeps_query_specific_omissions_and_scope(self):
        _, text, rules, _, _, _ = next(case for case in cases() if case[0] == "new-cutoff-exact")
        tokens, token_rules = block("token", "tray", "steward", 17)
        value, raw = packet(sign=(text, rules[:-1]), guide=(tokens, token_rules[1:]))
        selected = {"sign": "sign-old", "guide": "guide-old"}
        with TemporaryDirectory() as directory:
            db = Path(directory) / "inbox.sqlite"
            for label, key in selected.items():
                receive(db, key, value["sources"][label])
            reconcile(db, *selected.values())
            view = durable.timeline(db, "badges", selected, raw, audiences=value["audiences"], routes=value["routes"],
                                    **QUERY, at_position=1)
            rendered = condition_inbox_text.render(view, audience="visitor", item="permit")
            self.assertIn("Historical intake and pending coverage are not reconstructed", rendered)
            blocked, answered = rendered.split("\n24–35: ")
            self.assertIn("0–23: Unresolved interpretation; no route recommended", blocked)
            self.assertIn("Unresolved sources: sign", blocked)
            self.assertRegex(blocked, r"sign: omitted passage \[E\d+\] overlaps this window")
            self.assertRegex(blocked, r"guide: unresolved, but for different scopes: token / visitor \[E\d+\]")
            self.assertTrue(answered.startswith("Candidate route: basket"))
            self.assertRegex(answered, r"sign: omitted rule \[E\d+\] does not block this window \(outside window; permit / visitor")
            self.assertIn("window-antecedent", answered)
            self.assertNotIn("Unresolved sources: sign", answered)

            exact = durable.timeline(db, "badges", selected, raw, audiences=value["audiences"], routes=value["routes"],
                                     **{**QUERY, "first": 23, "last": 23}, at_position=1)
            exact_text = condition_inbox_text.render(exact, audience="visitor", item="permit")
            self.assertIn("23: Unresolved interpretation; no route recommended", exact_text)
            self.assertRegex(exact_text, r"sign: omitted passage \[E\d+\] overlaps this window .*; not used as guidance")
            self.assertIn("Keep permits out of the basket during that stretch.", exact_text)
            self.assertIn("Once the clock reaches the 23-minute mark", exact_text)
            self.assertNotIn("Candidate route", exact_text)
            self.assertNotIn("Source rule: Do not use basket", exact_text)

            _, complete = packet(sign=(text, rules), guide=(tokens, token_rules[1:]))
            view = durable.timeline(db, "badges", selected, complete, audiences=value["audiences"], routes=value["routes"], **QUERY)
            rendered = condition_inbox_text.render(view, audience="visitor", item="permit")
            early, late = rendered.split("\n24–35: ")
            self.assertIn("0–23: Candidate route: usher", early)
            self.assertIn("Source rule: Do not use basket", early)
            self.assertTrue(late.startswith("Candidate route: basket"))
            self.assertNotIn("Source rule: Do not use basket", late)

    def test_durable_cli_reads_current_hold_and_historical_view_from_saved_files(self):
        snapshots = sequence()
        value, proposal = snapshots[0]
        selection = {"sign": "sign-old", "guide": "guide-old"}
        request = {"case": "badges", "selected": selection, **QUERY,
                   **{key: value[key] for key in ("audiences", "routes")}}
        with TemporaryDirectory() as directory:
            db, query, raw = (Path(directory) / name for name in ("inbox.sqlite", "query.json", "proposal.json"))
            for label, key in selection.items():
                receive(db, key, value["sources"][label])
            reconcile(db, *selection.values())
            pending = snapshots[1][0]["sources"]["sign"]
            receive(db, "sign-new", pending)
            original = db.read_bytes()
            raw.write_bytes(proposal)

            def run(payload):
                query.write_text(payload)
                result = subprocess.run([sys.executable, "-m", "scripts.condition_inbox_view", "--db", str(db),
                                         "--request", str(query), "--proposal", str(raw)], capture_output=True, text=True, timeout=15)
                self.assertEqual(db.read_bytes(), original)
                self.assertEqual(raw.read_bytes(), proposal)
                self.assertEqual(query.read_text(), payload)
                return result

            current = run(json.dumps(request))
            self.assertEqual(current.returncode, 2, current.stderr)
            view = json.loads(current.stdout)
            self.assertEqual((view["status"], view["pending"], view["segments"]), ("pending-intake", ["sign-new"], []))
            self.assertEqual(view["positions"], {"reconciliation": 1, "intake": 3})
            self.assertNotIn(pending, current.stdout)
            expected = {"reconciliation": 1, "intake": 2}
            stale = run(json.dumps({**request, "expected_positions": expected}))
            self.assertEqual(stale.returncode, 2, stale.stderr)
            self.assertEqual(json.loads(stale.stdout), {"status": "position-mismatch", "expected_positions": expected,
                                                       "positions": {"reconciliation": 1, "intake": 3}, "segments": []})
            self.assertNotIn(pending, stale.stdout)
            matching = run(json.dumps({**request, "expected_positions": {"reconciliation": 1, "intake": 3}}))
            self.assertEqual(matching.returncode, 2, matching.stderr)
            self.assertEqual(json.loads(matching.stdout)["status"], "pending-intake")
            pinned = run(json.dumps({**request, "at_position": 1,
                                     "expected_positions": {"reconciliation": 1, "intake": None}}))
            self.assertEqual(pinned.returncode, 0, pinned.stderr)
            view = json.loads(pinned.stdout)
            self.assertIsNone(view["pending"])
            self.assertEqual(view["positions"], {"reconciliation": 1, "intake": None})
            self.assertEqual(view["source_ids"], selection)
            self.assert_durable_segments(view, value, proposal)
            hashes = view["source_record_sha256"]
            guarded = {**request, "at_position": 1, "expected_source_record_sha256": hashes}
            self.assertEqual(json.loads(run(json.dumps(guarded)).stdout), view)
            wrong = {**hashes, "sign": "0" * 64}
            mismatch = run(json.dumps({**guarded, "expected_source_record_sha256": wrong}))
            self.assertEqual(mismatch.returncode, 2, mismatch.stderr)
            self.assertEqual(json.loads(mismatch.stdout)["status"], "source-record-mismatch")
            pending_guarded = run(json.dumps({**request, "expected_source_record_sha256": wrong}))
            pending_view = json.loads(pending_guarded.stdout)
            self.assertEqual(pending_view["status"], "pending-intake")
            self.assertNotIn("source_record_sha256", pending_view)
            for payload, message in ((json.dumps({**request, "at_position": True}), "nonnegative reconciliation position"),
                                     (json.dumps({**request, "last": -1}), "invalid inclusive timeline range"),
                                     (json.dumps({**request, "expected_positions": {"reconciliation": True, "intake": 3}}),
                                      "expected_positions requires"),
                                     (json.dumps({**request, "at_position": 1, "expected_positions": expected}), "null intake"),
                                     (json.dumps({**request, "expected_positions": None}), "must be a JSON object"),
                                     (json.dumps({**request, "expected_source_record_sha256": {"sign": "0" * 64}}),
                                      "one lowercase SHA-256 per selected label"),
                                     (json.dumps({**request, "expected_source_record_sha256": {**hashes, "sign": "Z" * 64}}),
                                      "one lowercase SHA-256 per selected label"),
                                     ('{"case":"badges","case":"badges"}', "duplicate JSON")):
                error = run(payload)
                self.assertEqual(error.returncode, 2)
                self.assertEqual(error.stdout, "")
                self.assertIn(message, error.stderr)

    def test_source_record_guard_distinguishes_same_text_and_positions_in_two_inboxes(self):
        value, proposal = sequence()[0]
        selection = {"sign": "sign-old", "guide": "guide-old"}
        request = {"case": "badges", "selected": selection, **QUERY,
                   **{key: value[key] for key in ("audiences", "routes")}}
        with TemporaryDirectory() as directory:
            first, second = (Path(directory) / name for name in ("first.sqlite", "second.sqlite"))
            for path, sign_anchor in ((first, "fixture://permit/sign"), (second, "fixture://permit/other-sign")):
                inbox.receive(path, "sign-old", {"kind": "document", "text": value["sources"]["sign"],
                                                 "anchor": sign_anchor, "scope": "permit returns"})
                receive(path, "guide-old", value["sources"]["guide"])
                reconcile(path, *selection.values())
            originals = {path: path.read_bytes() for path in (first, second)}
            left = durable.timeline(first, raw=proposal, **request)
            right = durable.timeline(second, raw=proposal, **request)
            self.assertEqual(left["status"], "timeline")
            self.assertEqual(right["status"], "timeline")
            self.assertEqual(left["positions"], right["positions"])
            self.assertEqual(left["source_sha256"], right["source_sha256"])
            self.assertEqual(left["source_record_sha256"]["guide"], right["source_record_sha256"]["guide"])
            self.assertNotEqual(left["source_record_sha256"]["sign"], right["source_record_sha256"]["sign"])
            guarded = {**request, "expected_positions": left["positions"],
                       "expected_source_record_sha256": left["source_record_sha256"]}
            self.assertEqual(durable.timeline(first, raw=proposal, **guarded), left)
            with patch.object(durable.reader, "timeline", side_effect=AssertionError("mismatched records reached the reader")):
                mismatch = durable.timeline(second, raw=proposal, **guarded)
            self.assertEqual((mismatch["status"], mismatch["mismatched_sources"], mismatch["segments"]),
                             ("source-record-mismatch", ["sign"], []))
            self.assertEqual(mismatch["source_record_sha256"], right["source_record_sha256"])
            self.assertEqual({path: path.read_bytes() for path in (first, second)}, originals)

    def assert_literal_citations(self, view, sources):
        for row in view["rows"]:
            for cite in row["citations"]:
                raw = sources[cite["source"]].encode()
                for span in (cite, *cite["comparison_spans"], *cite["context_spans"].values()):
                    self.assertEqual(raw[span["startByte"]:span["endByte"]], span["quote"].encode())

    def test_durable_reader_rejects_non_document_context_before_compilation(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "inbox.sqlite"
            inbox.receive(path, "conversation", {"kind": "conversation", "text": "This is not a standalone document.",
                                                 "scope": "permit returns", "anchor": "fixture://permit/discussion"})
            reconcile(path, "conversation")
            with patch.object(durable.reader, "timeline", side_effect=AssertionError("unsupported source reached compiler")):
                result = durable.timeline(path, "badges", {"notice": "conversation"}, b"{}",
                                          audiences=["visitor"], routes=["basket"], **QUERY)
            self.assertEqual((result["status"], result["unavailable_sources"], result["segments"]),
                             ("source-selection-unavailable", {"notice": "unsupported-source-context"}, []))

    def test_staggered_update_localizes_disagreement_and_convergence(self):
        snapshots = sequence()
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            timelines = [reader.timeline("badges", *snapshot, **QUERY) for snapshot in snapshots]
            self.assertEqual([[(s["first"], s["last"], s["view"]["status"], s["view"]["candidate_route"])
                               for s in timeline["segments"]] for timeline in timelines], [
                [(0, 23, "candidate-guidance", "usher"), (24, 35, "candidate-guidance", "basket")],
                [(0, 23, "candidate-guidance", "usher"), (24, 26, "contested", None), (27, 35, "candidate-guidance", "basket")],
                [(0, 26, "candidate-guidance", "usher"), (27, 35, "candidate-guidance", "basket")],
            ])
            conflict = timelines[1]["segments"][1]["view"]
            self.assertEqual({r["route"]: {c["source"] for c in r["citations"]} for r in conflict["rows"]},
                             {"basket": {"guide"}, "usher": {"sign"}})
            for timeline, (value, _) in zip(timelines, snapshots, strict=True):
                for segment in timeline["segments"]:
                    self.assert_literal_citations(segment["view"], value["sources"])
            for before, after, changed_source in zip(snapshots[:-1], snapshots[1:], ("sign", "guide"), strict=True):
                inputs = ("badges", *before, *after)
                diff = reader.compare_source_revisions(*inputs, **QUERY)
                self.assertEqual(diff["changed_sources"], [changed_source])
                self.assertEqual([(r["first"], r["last"]) for r in diff["changes"] if "outcome" in r["kinds"]], [(24, 26)])
                receipt = reader.comparison_receipt(*inputs, **QUERY)
                replay = reader.comparison_receipt(*inputs, **QUERY, expected=receipt)
                self.assertEqual((replay["comparison_receipt"], replay["changes"]), ("matched", diff["changes"]))

    def test_uninterpreted_revision_does_not_pass_as_agreement(self):
        _, previous, converged = sequence()
        value, proposal = converged
        withdrawn = {**value, "sources": {**value["sources"], "guide": value["sources"]["guide"] + " These instructions have been withdrawn."}}
        result = reader.timeline("badges", withdrawn, proposal, **QUERY)
        for segment in result["segments"]:
            view = segment["view"]
            self.assertEqual((view["status"], view["candidate_route"], view["unresolved_sources"]),
                             ("unresolved-interpretation", None, ["guide"]))
            self.assertEqual({c["source"] for row in view["rows"] for c in row["citations"]}, {"sign"})
        receipt = reader.comparison_receipt("badges", *previous, *converged, **QUERY)
        replay = reader.comparison_receipt("badges", *previous, withdrawn, proposal, **QUERY, expected=receipt)
        self.assertEqual((replay["status"], replay["reason"], replay["changes"]),
                         ("comparison-unavailable", "receipt-input-mismatch", []))
