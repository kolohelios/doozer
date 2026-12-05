"""Offline controls for the version-scoped CSS wording check."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import css_cascade_replay as css


class CssCascadeReplayTests(unittest.TestCase):
    def test_formatting_is_not_a_change_and_raw_citations_remain_distinct(self):
        with TemporaryDirectory() as directory:
            result, originals = self._run(directory, b"Later wins.", b"Later\r\n <a> wins.</a>")
        self.assertEqual(result["status"], "unchanged-layer-step")
        self.assertEqual(result["rule"], css.RULE)
        first, second = result["views"]
        self.assertEqual(first["citations"], second["citations"][:1])
        self.assertEqual(len(second["citations"]), 2)
        for cite in second["citations"]:
            original = originals[cite["source"]]
            self.assertEqual(cite["sha256"], sha256(original[cite["startByte"]:cite["endByte"]]).hexdigest())
        self.assertNotEqual(*(cite["sha256"] for cite in second["citations"]))
        self.assertNotIn("Later wins.", str(result))
        self.assertIn("Not established", result["deployment_answer"])

    def test_different_or_unreviewed_wording_cannot_produce_a_shared_rule(self):
        with TemporaryDirectory() as directory:
            for before, after, status in ((b"Later wins.", b"Earlier wins.", "wording-differs"),
                                          (b"Earlier wins.", b"Earlier wins.", "wording-not-reviewed")):
                result, _ = self._run(directory, before, after)
                self.assertEqual((result["status"], result["views"]), (status, []))
                self.assertNotIn("rule", result)

    def test_modified_original_is_rejected_before_parsing(self):
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "pinned original mismatch"):
                self._run(directory, b"Later wins.", b"Later wins.", changed=True)

    def _run(self, directory, before, after, *, changed=False):
        files, artifacts = {}, []
        for key, wording in zip(css.PUBLICATIONS, (before, after), strict=True):
            raw = b'<dt id="cascade-layering"><a></a>Layers\n<dd>' + wording + b'<p class="note">Not compared.</p>'
            files[key] = raw
            artifacts.append({"id": key, "kind": "draft", "dateLabel": key, "url": f"https://example.invalid/{key}/",
                              "bytes": len(raw), "sha256": sha256(raw).hexdigest()})
            (Path(directory) / f"{key}.html").write_bytes(raw + (b" " if changed else b""))
        arc = {"id": "css-cascade-layer-order", "artifacts": artifacts, "questions": ["Q1", "Q2"],
               "reuseReference": "https://example.invalid/license/"}
        with (patch.object(css.wb, "export_cue", return_value={"webStandardsScout": {"candidates": [arc]}}),
              patch.object(css, "REVIEWED_WORDING_SHA256", sha256(b"Later wins.").hexdigest())):
            return css.replay(Path(directory)), files
