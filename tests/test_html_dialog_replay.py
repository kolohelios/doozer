"""Offline checks for source-range verification in the HTML dialog comparison."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import html_dialog_replay as dialog


HEAD = b'<p>The <dfn attribute for="HTMLDialogElement"><code data-x="dom-dialog-closedBy">closedBy</code></dfn>'
BEFORE = HEAD + b' before.</p>'
AFTER = HEAD + b' after.</p>'
STATE = b"<p>To retrieve a dialog's <dfn>computed closed-by state</dfn>, see:\n  <ol><li>State.</li>\n  </ol>"


class HtmlDialogReplayTests(unittest.TestCase):
    def test_changes_only_the_getter_and_preserves_revision_specific_citations(self):
        with TemporaryDirectory() as directory:
            result, originals = self._run(directory)
        first, second, third = result["views"]
        self.assertNotEqual(first["getter"], second["getter"])
        self.assertEqual(second["getter"], third["getter"])
        self.assertIn("not established", result["deployment_answer"])
        self.assertIn("Not a comparison of actual dismissal behavior", result["boundary"])
        for view in result["views"]:
            for cite in view["citations"]:
                raw = originals[view["source"]]
                self.assertEqual(cite["sha256"], sha256(raw[cite["startByte"]:cite["endByte"]]).hexdigest())
                self.assertNotIn("quote", cite)
        self.assertEqual(len({v["citations"][1]["sha256"] for v in result["views"]}), 1)
        self.assertEqual(len({v["anchor"] for v in result["views"]}), 3)

    def test_rejects_drift_and_does_not_accept_a_repin_as_meaning_review(self):
        with TemporaryDirectory() as directory:
            for options, message in (({"alter_file": True}, "pinned original mismatch"),
                                     ({"duplicate": True}, "one reviewed getter passage"),
                                     ({"alter_state": True}, "one reviewed computed state passage")):
                with self.subTest(options=options), self.assertRaisesRegex(ValueError, message):
                    self._run(directory, **options)

    def _run(self, directory, *, alter_file=False, duplicate=False, alter_state=False):
        originals, artifacts = {}, []
        for index, key in enumerate(dialog.REVISIONS):
            state = STATE.replace(b"State.", b"New state.") if alter_state and index == 2 else STATE
            getter = BEFORE if index == 0 else AFTER
            raw = b" " * index + getter + (getter if duplicate and index == 1 else b"") + b"\n" + state
            artifacts.append({"id": key, "kind": "merged-source", "dateLabel": key,
                              "url": f"https://example.invalid/{key}", "bytes": len(raw), "sha256": sha256(raw).hexdigest()})
            originals[key] = raw
            (Path(directory) / (key + ".html")).write_bytes(raw + (b" " if alter_file and index == 0 else b""))
        arc = {"id": "html-dialog-closedby", "artifacts": artifacts, "questions": ["Q1", "Q2"],
               "reuseReference": "https://example.invalid/license"}
        with (patch.object(dialog.wb, "export_cue", return_value={"webStandardsScout": {"candidates": [arc]}}),
              patch.object(dialog, "REFLECTS", sha256(BEFORE).hexdigest()),
              patch.object(dialog, "RETURNS_STATE", sha256(AFTER).hexdigest()),
              patch.object(dialog, "STATE_ALGORITHM", sha256(STATE).hexdigest())):
            return dialog.replay(Path(directory)), originals
