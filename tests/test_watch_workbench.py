from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import source_inbox as inbox, watch_workbench as watch
from tests.test_source_inbox import SOURCE, reconciliation


class WatchWorkbenchTests(unittest.TestCase):
    def test_playback_shows_real_receipts_commits_and_projection_diffs(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "watch.sqlite"
            lines, pauses = [], []
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                status = watch.play(path, emit=lines.append, pause=lambda: pauses.append(len(lines)))
            snapshot = inbox.snapshot(path)
            projection = inbox.projection(path)
        self.assertEqual(status, 0)
        self.assertEqual(len(pauses), 7)
        commits = [line.strip() for line in lines if line.startswith("  Committed")]
        self.assertEqual(len(commits), len(snapshot["state"]["journal"]))
        for position, (line, record) in enumerate(zip(commits, snapshot["state"]["journal"]), 1):
            self.assertEqual(line, f"Committed · position {position}, revision {record['revision']}")
        self.assertTrue(any(line.startswith("  Received · no #") and line.endswith('"No."') for line in lines))
        self.assertIn("  Pending   · incident", lines)
        self.assertIn("  No commit · receipt only", lines)
        self.assertIn("  No commit · batch already processed", lines)
        self.assertTrue(any(line.startswith("  Redelivery · incident #") for line in lines))
        self.assertTrue(any(line.startswith("    +") and "automatic-retr" in line for line in lines))
        self.assertTrue(any(line.startswith("    -") and "fixture://" in line for line in lines))
        self.assertEqual(projection["status"], "caught-up")

    def test_maintenance_playback_shows_consolidation_noop_and_recovery(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "watch.sqlite"
            lines, checkpoints = [], []

            def pause():
                checkpoints.append((inbox.snapshot(path), inbox.projection(path)))

            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                self.assertEqual(watch.play(path, emit=lines.append, pause=pause, maintenance=True), 0)
            final, projection = inbox.snapshot(path), inbox.projection(path)
        before, inspected, consolidated, no_change, restored = checkpoints[-5:]
        self.assertEqual([item[0]["reconciliation_position"] for item in checkpoints[-5:]], [6, 6, 7, 7, 8])
        self.assertEqual(inspected, before)
        self.assertIn("  Inspected · 3 → 2 active claims in a copy; not committed", lines)
        notice = "    Exact-scope search · 2 active labels would disappear; see history separately"
        self.assertEqual(lines.count(notice), 1)
        maintained = lines.index("  Maintained · position 7, revision 6")
        history = "  History   · 2 inactive records found by former exact scope; not active guidance"
        self.assertLess(lines.index(notice), maintained)
        rehearsal = "    Recovery  · restore and exact replay checked in a copy"
        self.assertEqual(lines.count(rehearsal), 1)
        self.assertLess(lines.index(rehearsal), maintained)
        self.assertEqual(lines.count(history), 1)
        self.assertLess(maintained, lines.index(history))
        self.assertLess(lines.index(history), lines.index("\nMaintenance · recorded no-op"))
        self.assertIn("    new-1 → claim-slot-1", lines)
        self.assertIn("claim-slot-1", consolidated[0]["state"]["claims"])
        self.assertEqual(no_change, consolidated)
        self.assertEqual(restored[0]["state"]["claims"], before[0]["state"]["claims"])
        self.assertEqual(final["state"]["claims"], consolidated[0]["state"]["claims"])
        self.assertEqual(final["state"]["received"], before[0]["state"]["received"])
        self.assertEqual(final["state"]["processed"], before[0]["state"]["processed"])
        self.assertEqual(final["state"]["journal"][-1]["replayOf"], 6)
        self.assertEqual([len(item[1]["projection"]["claims"]) for item in (before, consolidated, restored)], [3, 2, 3])
        self.assertEqual(projection["projection"]["handbook"], consolidated[1]["projection"]["handbook"])
        self.assertEqual(projection["status"], "caught-up")
        self.assertIn("  No commit · position 7, revision 6", lines)
        self.assertIn("\nComplete · 9 durable commits, no model calls.", lines)

    def test_exact_duplicate_demo_shows_only_real_cleanup_and_recovery(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "duplicates.sqlite"
            lines, checkpoints = [], []
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                self.assertEqual(watch.play_exact_duplicates(path, emit=lines.append,
                                 pause=lambda: checkpoints.append(inbox.snapshot(path))), 0)
            activity = inbox.activity(path)
            self.assertEqual([row["kind"] for row in activity["commits"]],
                             ["patch", "maintenance", "maintenance", "restore", "replay"])
            self.assertEqual([row["reconciliation_position"] for row in checkpoints], [2, 3, 4, 5])
            for index, entry in enumerate(checkpoints):
                claims = entry["state"]["claims"]
                self.assertEqual("east-vent-copy" in claims, index in (0, 2))
                self.assertIn("west-fan", claims)
            self.assertEqual([line for line in lines if line.startswith("Repeat")], ["Repeat    · no-change; 0 retirements"])
            self.assertEqual(sum(line.startswith(("Committed", "Maintained", "Restored", "Replayed")) for line in lines), 5)
            self.assertEqual(inbox.projection(path)["status"], "caught-up")
            physical = path.read_bytes()
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main(["--db", str(path), "claim-timeline", "--claim", "east-vent-copy"]), 0)
            timeline = json.loads(output.getvalue())
            self.assertEqual(timeline["reconciliation_position"], 5)
            self.assertEqual([(row["position"], row["kind"], row["after"]) for row in timeline["events"]], [
                (2, "maintenance", {"active": True, "resolves_to": "east-vent-copy"}),
                (3, "maintenance", {"active": False, "resolves_to": "east-vent"}),
                (4, "restore", {"active": True, "resolves_to": "east-vent-copy"}),
                (5, "replay", {"active": False, "resolves_to": "east-vent"}),
            ])
            self.assertEqual([row["position"] for row in inbox.claim_timeline(path, "west-fan")["events"]], [1])
            self.assertEqual(inbox.claim_timeline(path, "unknown")["status"], "unknown-claim")
            self.assertEqual(path.read_bytes(), physical)

    def test_prepared_batch_demo_does_not_commit_before_apply(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "batch.sqlite"
            lines, pauses = [], []

            def pause():
                pauses.append((path.read_bytes(), inbox.pending(path), inbox.snapshot(path)))

            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                self.assertEqual(watch.play_prepared_batch(path, emit=lines.append, pause=pause), 0)
            before, inspected, applied, restored = pauses
            self.assertEqual(before, inspected)
            self.assertEqual(inspected[1]["pending_count"], 2)
            self.assertEqual(inspected[2]["state"]["claims"], {})
            self.assertEqual(applied[1]["pending_count"], 0)
            self.assertEqual(restored[1]["pending_count"], 2)
            self.assertEqual(restored[2]["state"]["claims"], {})
            self.assertEqual(inbox.pending(path)["pending_count"], 0)
            current = inbox.projection(path)
            self.assertEqual(current["status"], "caught-up")
            self.assertEqual(current["projection"]["claims"], ["east-fan", "east-vent", "west-fan"])
            final = inbox.snapshot(path)["state"]
            self.assertEqual(final["claims"], applied[2]["state"]["claims"])
            self.assertEqual(final["processed"], applied[2]["state"]["processed"])
            self.assertEqual(final["received"], before[2]["state"]["received"])
            activity = inbox.activity(path)
            self.assertEqual(activity["positions"], (3, 2))
            self.assertEqual([row["kind"] for row in activity["commits"]], ["patch", "restore", "replay"])
        self.assertEqual([line for line in lines if line.startswith("Pending")], [
            "Pending   · 2 sources", "Pending   · 0 sources; 3 active claims",
            "Pending   · 2 sources; 0 active claims", "Pending   · 0 sources; 3 active claims",
        ])
        preview = lines.index("Inspected · 0 → 3 active claims in a copy; not committed")
        commit, = [i for i, line in enumerate(lines) if line.startswith("Committed")]
        rehearsal = lines.index("Recovery  · restore and exact replay checked in a copy")
        self.assertLess(preview, rehearsal)
        self.assertLess(rehearsal, commit)
        self.assertNotIn("circulation fan", "\n".join(lines))

    def test_markdown_revision_changes_active_guidance_only_after_apply(self):
        anchor = "fixture://lantern/closing-notes"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "markdown.sqlite"
            lines, checkpoints = [], []

            def pause():
                checkpoints.append((inbox.browse(path, "inventory"), inbox.source_versions(path, anchor, with_usage=True)))

            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                self.assertEqual(watch.play_markdown_revision(path, emit=lines.append, pause=pause), 0)
            first, pending, applied, restored = checkpoints
            self.assertEqual(pending[0]["claims"], first[0]["claims"])
            self.assertEqual([row["status"] for row in pending[1]["versions"]], ["processed", "pending"])
            self.assertEqual([row["id"] for row in applied[0]["claims"]], ["closure-2"])
            self.assertEqual(restored[0]["claims"], first[0]["claims"])
            self.assertEqual(inbox.browse(path, "inventory")["claims"], applied[0]["claims"])
            replayed = inbox.source_versions(path, anchor, with_usage=True)
            self.assertEqual(replayed["versions"], applied[1]["versions"])
            for view, statuses, counts in (
                (pending[1], ["processed", "pending"], [(1, 0), (0, 0)]),
                (applied[1], ["processed", "processed"], [(1, 1), (1, 0)]),
                (restored[1], ["processed", "pending"], [(1, 1), (0, 1)]),
            ):
                self.assertEqual([v["status"] for v in view["versions"]], statuses)
                self.assertEqual([v["citing_claim_counts"] for v in view["versions"]],
                                 [{"active": a, "historical": h} for a, h in counts])
                self.assertEqual(view["positions"]["intake"], 2)
            self.assertEqual(inbox.activity(path)["positions"], (4, 2))
            self.assertEqual(inbox.evidence(path, "closure-1")["status"], "historical-claim")
            original = inbox.explain(path, 2)
            self.assertRegex(original["inspection_sha256"], r"^[0-9a-f]{64}$")
            self.assertNotIn("inspection_sha256", inbox.explain(path, 3))
            replay = inbox.explain(path, 4)
            self.assertEqual(replay["replayed_position"], 2)
            self.assertNotIn("inspection_sha256", replay)
            first_id, second_id = [v["source_id"] for v in replayed["versions"]]
            inbox.receive(path, "never-reconciled", {"kind": "document", "anchor": anchor,
                                                      "scope": "inventory", "text": "Unprocessed third revision."})
            physical = path.read_bytes()
            for position, expected in (
                (0, {}),
                (1, {first_id: ("processed", 1, 0)}),
                (2, {first_id: ("processed", 1, 1), second_id: ("processed", 1, 0)}),
                (3, {first_id: ("processed", 1, 1), second_id: ("not-processed", 0, 1)}),
                (4, {first_id: ("processed", 1, 1), second_id: ("processed", 1, 0)}),
            ):
                prefix = inbox.source_versions(path, anchor, with_usage=True, at_position=position)
                self.assertEqual(prefix["positions"], {"reconciliation": position, "intake": None})
                self.assertEqual(prefix["version_count"], len(expected))
                self.assertEqual([row["source_id"] for row in prefix["versions"]], sorted(expected))
                for row in prefix["versions"]:
                    status, active, historical = expected[row["source_id"]]
                    self.assertIsNone(row["intake_position"])
                    self.assertEqual(row["status"], status)
                    self.assertEqual(row["citing_claim_counts"], {"active": active, "historical": historical})
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main(["--db", str(path), "compare-source-usage", "--anchor", anchor,
                                             "--from-position", "1", "--to-position", "2"]), 0)
            comparison = json.loads(output.getvalue())
            self.assertEqual(comparison["change_count"], 3)
            self.assertFalse(comparison["truncated"])
            self.assertEqual({(row["source_id"], row["claim_id"], row["change"]) for row in comparison["changes"]},
                             {(first_id, "closure-1", "removed"), (first_id, "closure-2", "added"),
                              (second_id, "closure-2", "added")})
            self.assertTrue(all(row["scope"] == "inventory" for row in comparison["changes"]))
            self.assertNotIn("Count the lanterns", output.getvalue())
            self.assertNotIn("never-reconciled", output.getvalue())
            limited = inbox.compare_source_usage(path, anchor, from_position=1, to_position=2, limit=1)
            self.assertTrue(limited["truncated"])
            self.assertEqual(limited["changes"], comparison["changes"][:1])
            undone = inbox.compare_source_usage(path, anchor, from_position=2, to_position=3)
            invert = {"added": "removed", "removed": "added"}
            self.assertEqual(undone["changes"], [{**row, "change": invert[row["change"]]} for row in comparison["changes"]])
            net = inbox.compare_source_usage(path, anchor, from_position=2, to_position=4)
            self.assertEqual(net["changes"], [])
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main(["--db", str(path), "compare", "--scope", "inventory",
                                             "--from-position", "1", "--to-position", "2"]), 0)
            scoped = json.loads(output.getvalue())
            self.assertEqual(scoped["removed_claim_ids"], ["closure-1"])
            self.assertEqual(scoped["added_claim_ids"], ["closure-2"])
            for side, position in (("before", 1), ("after", 2)):
                self.assertEqual(scoped[side], inbox.browse(path, "inventory", at_position=position))
                self.assertIsNone(scoped[side]["pending"])
            self.assertNotIn("never-reconciled", output.getvalue())
            for start, end, removed, added in ((2, 3, ["closure-2"], ["closure-1"]), (2, 4, [], [])):
                delta = inbox.compare(path, scope="inventory", from_position=start, to_position=end)
                self.assertEqual((delta["removed_claim_ids"], delta["added_claim_ids"]), (removed, added))
                self.assertEqual(delta["historical_access"], [{"claim_id": key, "current_reference": None}
                                                              for key in removed])
            self.assertEqual(scoped["historical_access"], [{"claim_id": "closure-1",
                                                            "current_reference": {"id": "closure-2", "scope": "inventory"}}])
            self.assertEqual(path.read_bytes(), physical)
        self.assertIn("Versions  · 1: processed, 2: pending", lines)
        self.assertIn("Claim use · 1: 1 active, 1 historical; 2: 0 active, 1 historical", lines)
        self.assertIn("    -Count the lanterns twice.", lines)
        self.assertIn("    +Count the lanterns once.", lines)
        preview = lines.index("Inspected · authored replacement not yet committed")
        commit = next(i for i, line in enumerate(lines) if line.endswith(": authored-markdown-2"))
        self.assertLess(lines.index("    +Count the lanterns once."), preview)
        self.assertLess(lines.index("Quote check · closure-1 (inventory): 1/1 absent verbatim in pending version"), preview)
        active_links = [line for line in lines[:preview] if line.startswith("Active link ·")]
        self.assertCountEqual(active_links, [
            f"Active link · {row['change']}: {row['claim_id']} ({row['scope']}) → {row['source_id']}"
            for row in comparison["changes"]
        ])
        self.assertLess(preview, commit)
        self.assertTrue(any(line.startswith("Replayed  · reconciliation 4,") for line in lines))

    def test_keep_markdown_demo_preserves_verifiable_reports_without_overwrite(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            output = Path(directory) / "saved"
            db = output / "watch.sqlite"
            revision = output / "inspection-2.json"
            args = ["--markdown-revision", "--keep-demo", str(output)]
            pauses = []
            recovery = {}

            def step(_prompt):
                if revision.exists():
                    pauses.append(inbox.activity(db)["positions"])
                for name in ("restore", "replay"):
                    artifact = output / f"{name}-bound.json"
                    if name not in recovery and artifact.exists():
                        state = inbox.snapshot(db)
                        bound = json.loads(artifact.read_text())
                        self.assertEqual(bound["base_position"], state["reconciliation_position"])
                        self.assertEqual(bound["expected_state_sha256"], inbox.state_digest(state["state"]))
                        recovery[name] = bound
                return ""

            with patch("builtins.input", side_effect=step):
                self.assertEqual(watch.main([*args, "--step"]), 0)
            self.assertEqual(pauses[0], (1, 2))  # Report is present before its commit.
            self.assertEqual(inbox.activity(db)["positions"], (4, 2))
            self.assertEqual(sorted(p.name for p in output.iterdir()),
                             ["inspection-1.json", "inspection-2.json", "replay-bound.json", "restore-bound.json", "watch.sqlite"])
            self.assertEqual({name: bound["base_position"] for name, bound in recovery.items()}, {"restore": 2, "replay": 3})
            for name, apply, op in (("restore", inbox.restore, "undo-markdown-revision"),
                                    ("replay", inbox.replay, "redo-markdown-revision")):
                receipt = apply(db, op, **recovery[name])
                self.assertEqual(receipt["position"], recovery[name]["base_position"] + 1)
            before = {p.name: p.read_bytes() for p in output.iterdir()}
            with redirect_stdout(io.StringIO()) as listing:
                self.assertEqual(inbox.main(["--db", str(db), "inspection-receipts", "--limit", "1"]), 0)
            first = json.loads(listing.getvalue())
            self.assertEqual(first["next_after"], 1)
            second = inbox.inspection_receipts(db, after=first["next_after"], limit=1)
            self.assertIsNone(second["next_after"])
            self.assertEqual(inbox.inspection_receipts(db, after=2), {"receipts": [], "next_after": None})
            for position, row in enumerate(first["receipts"] + second["receipts"], 1):
                report = json.loads(before[f"inspection-{position}.json"])
                verified = inbox.verify_inspection(db, position, report)
                self.assertEqual(row, {"position": position, "revision": position,
                                       "operation_id": verified["operation_id"],
                                       "inspection_sha256": report["inspection_sha256"]})
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                watch.main(args)
            self.assertEqual(error.exception.code, 2)
            self.assertEqual({p.name: p.read_bytes() for p in output.iterdir()}, before)

    def test_kept_markdown_demo_can_stop_before_replay_and_resume_explicitly(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "saved"
            db = output / "watch.sqlite"
            request = output / "replay-bound.json"

            def step(_prompt):
                if request.exists():
                    raise KeyboardInterrupt
                return ""

            with patch("builtins.input", side_effect=step), redirect_stdout(io.StringIO()) as log:
                self.assertEqual(watch.main(["--markdown-revision", "--keep-demo", str(output), "--step"]), 130)
            self.assertIn("Preview replay", log.getvalue())
            self.assertIn("Playback stopped.", log.getvalue())
            self.assertNotIn("Replayed", log.getvalue())
            self.assertEqual(inbox.activity(db)["positions"], (3, 2))
            self.assertEqual([c["id"] for c in inbox.browse(db, "inventory")["claims"]], ["closure-1"])
            copy = Path(directory) / "backup.sqlite"
            original = db.read_bytes()
            with redirect_stdout(io.StringIO()) as report:
                self.assertEqual(inbox.main(["--db", str(db), "backup", "--output", str(copy), "--audit-journal"]), 0)
            backup = json.loads(report.getvalue())
            original_fingerprints = inbox.check_inbox(db)
            for field in ("intake_sha256", "reconciliation_sha256"):
                self.assertEqual(backup.pop(field), original_fingerprints[field])
            self.assertEqual(backup, {
                "status": "backup-created", "positions": {"reconciliation": 3, "intake": 2},
                "journal_audit": "rebuilt-in-memory",
            })
            saved = request.read_bytes()
            copied = copy.read_bytes()
            with self.assertRaises(FileExistsError):
                inbox.backup(db, copy)
            self.assertEqual(copy.read_bytes(), copied)
            self.assertEqual(inbox.evidence(db, "closure-2"), inbox.evidence(copy, "closure-2"))
            inspection = json.loads((output / "inspection-2.json").read_text())
            self.assertEqual(inbox.verify_inspection(copy, 2, inspection), inbox.verify_inspection(db, 2, inspection))
            self.assertEqual(inbox.replay(copy, "redo-markdown-revision", **json.loads(saved))["position"], 4)
            self.assertEqual(inbox.activity(copy)["positions"], (4, 2))
            self.assertEqual([c["id"] for c in inbox.browse(copy, "inventory")["claims"]], ["closure-2"])
            self.assertEqual(inbox.activity(db)["positions"], (3, 2))
            self.assertEqual(db.read_bytes(), original)
            common = ["--operation-id", "redo-markdown-revision", "--request", str(request)]
            verify_args = ["--db", str(db), "verify-recovery", "--kind", "replay", *common]
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as missing:
                inbox.main(verify_args)
            self.assertEqual(missing.exception.code, 1)
            args = ["--db", str(db), "replay", *common]
            receipts = []
            for _ in range(2):
                with redirect_stdout(io.StringIO()) as receipt:
                    self.assertEqual(inbox.main(args), 0)
                receipts.append(json.loads(receipt.getvalue()))
            self.assertEqual(receipts[0], receipts[1])
            self.assertEqual(receipts[0]["position"], 4)
            self.assertEqual(inbox.activity(db)["positions"], (4, 2))
            self.assertEqual([c["id"] for c in inbox.browse(db, "inventory")["claims"]], ["closure-2"])
            self.assertEqual(inbox.explain(db, 4)["replayed_position"], 2)
            physical = db.read_bytes()
            with redirect_stdout(io.StringIO()) as output_stream:
                self.assertEqual(inbox.main(verify_args), 0)
            self.assertEqual(json.loads(output_stream.getvalue()), {
                "status": "matches-recorded-recovery", "kind": "replay", "operation_id": "redo-markdown-revision",
                "position": 4, "revision": 4,
            })
            restored = json.loads((output / "restore-bound.json").read_text())
            self.assertEqual(inbox.verify_recovery(db, "undo-markdown-revision", "restore", restored)["position"], 3)
            with self.assertRaisesRegex(ValueError, "does not match"):
                inbox.verify_recovery(db, "undo-markdown-revision", "restore", {**restored, "expected_state_sha256": None})
            with self.assertRaisesRegex(ValueError, "does not match"):
                inbox.verify_recovery(db, "redo-markdown-revision", "replay", {**json.loads(saved), "journal_position": 0})
            self.assertEqual(db.read_bytes(), physical)
            self.assertEqual(request.read_bytes(), saved)

    def test_contextual_reply_demo_restores_and_replays_scoped_discovery(self):
        scope = "automatic-retries"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "reply.sqlite"
            lines, views = [], []

            def pause():
                views.append(inbox.browse(path, scope))

            self.assertEqual(watch.play_prepared_batch(path, emit=lines.append, pause=pause, contextual_reply=True), 0)
            self.assertEqual([len(view["claims"]) for view in views], [0, 0, 1, 0])
            self.assertEqual([view["positions"]["intake"] for view in views], [9] * 4)
            final = inbox.browse(path, scope)
            self.assertEqual(final["claims"], views[2]["claims"])
            self.assertEqual(final["positions"], {"reconciliation": 7, "intake": 9})
            evidence = inbox.evidence(path, "automatic-retry-boundary")
            self.assertEqual({row["source"]: row["reply_to"] for row in evidence["citations"] if "reply_to" in row},
                             {"no": "proposal"})
            self.assertIn("no recoverable referent", inbox.evidence(path, "detached-stop")["claim"]["text"])
        self.assertIn("Context   · no replies to proposal; both selected in the batch", lines)
        self.assertIn("Search    · automatic-retries scope would gain: automatic-retry-boundary", lines)

    def test_existing_inbox_watch_reports_durable_changes_only(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "watch.sqlite"
            lines = []
            inbox.receive(path, "count-one", SOURCE)
            previous = watch.poll(path, emit=lines.append)
            self.assertEqual(lines[0], "Received  · intake 1: count-one")
            self.assertIn("Reader    · missing", lines[1])
            self.assertNotIn(SOURCE["text"], "\n".join(lines))
            lines.clear()
            before = inbox.snapshot(path)
            cached = inbox.projection(path)
            inbox.receive(path, "count-one", SOURCE)
            invalid = reconciliation()
            invalid["patch"]["accounting"] = {}
            invalid["patch"]["rationale"] = "synthetic-body-not-retained"
            with self.assertRaises(ValueError):
                inbox.commit(path, "invalid", **invalid)
            previous = watch.poll(path, emit=lines.append, previous=previous)
            self.assertEqual(lines, ["Rejected  · attempt 1 at reconciliation 0: invalid (patch not applied)"])
            self.assertEqual(inbox.snapshot(path), before)
            self.assertEqual(inbox.projection(path), cached)
            self.assertNotIn(b"synthetic-body-not-retained", path.read_bytes())
            lines.clear()
            previous = watch.poll(path, emit=lines.append, previous=previous)
            self.assertEqual(lines, [])

            inbox.commit(path, "apply-one", **reconciliation())
            inbox.refresh_projection(path)
            inbox.restore(path, "undo-one", base_position=1,
                          request={"baseRevision": 1, "targetPosition": 0, "reason": "Undo."})
            previous = watch.poll(path, emit=lines.append, previous=previous)
            self.assertEqual(lines[:2], ["Committed · reconciliation 1, revision 1: apply-one",
                                         "Restored  · reconciliation 2, revision 2: undo-one"])
            self.assertIn("behind", lines[-1])
            lines.clear()
            inbox.replay(path, "redo-one", base_position=2, journal_position=0, base_revision=2)
            previous = watch.poll(path, emit=lines.append, previous=previous)
            self.assertEqual(lines[0], "Replayed  · reconciliation 3, revision 3: redo-one")
            lines.clear()
            inbox.refresh_projection(path)
            watch.poll(path, emit=lines.append, previous=previous)
            self.assertEqual(len(lines), 1)
            self.assertIn("caught-up", lines[0])

    def test_explain_reads_original_effects_after_restore_and_replay(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "watch.sqlite"
            inbox.receive(path, "count-one", SOURCE)
            inbox.commit(path, "apply-one", **reconciliation())
            original = inbox.explain(path, 1)
            inbox.receive(path, "count-two", SOURCE)
            inbox.restore(path, "undo-one", base_position=1,
                          request={"baseRevision": 1, "targetPosition": 0, "reason": "Undo."})
            inbox.replay(path, "redo-one", base_position=2, journal_position=0, base_revision=2)
            before = path.read_bytes()
            self.assertEqual(inbox.explain(path, 1), original)
            self.assertEqual(original["processed"], ["count-one"])
            self.assertEqual(original["source_anchors"], {"count-one": SOURCE["anchor"]})
            self.assertEqual(original["added_claims"]["claim-count-one"]["evidence"][0]["quote"], SOURCE["text"])
            restored = inbox.explain(path, 2)
            self.assertEqual(restored["reason"], "Undo.")
            self.assertEqual(restored["target_prefix"], 0)
            self.assertEqual(restored["returned_to_pending"], ["count-one"])
            self.assertEqual(restored["removed_claims"], original["added_claims"])
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(watch.main(["--db", str(path), "--explain", "3"]), 0)
            replayed = json.loads(output.getvalue())
            self.assertEqual(replayed["replayed_position"], 1)
            self.assertEqual(replayed["added_claims"], original["added_claims"])
            with self.assertRaisesRegex(ValueError, "unknown reconciliation position"):
                inbox.explain(path, 4)
            self.assertEqual(path.read_bytes(), before)

    def test_rejected_commit_is_not_reported_as_applied(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "watch.sqlite"
            lines = []
            with patch.object(inbox, "commit", side_effect=ValueError("test rejection")):
                self.assertEqual(watch.play(path, emit=lines.append), 2)
            snapshot = inbox.snapshot(path)
        self.assertTrue(any(line.startswith("  Proposed") for line in lines))
        self.assertIn("  Rejected  · test rejection", lines)
        self.assertFalse(any(line.startswith(("  Committed", "  Refreshed", "\nComplete")) for line in lines))
        self.assertEqual(set(snapshot["state"]["received"]), {"guide", "retry"})
        self.assertEqual(snapshot["reconciliation_position"], 0)
