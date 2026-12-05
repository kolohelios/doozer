"""No network inputs: test publication scope and literal evidence bindings."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import wcag_focus_replay as wcag


def fixture(directory):
    variants = [(("2.4.11", "Focus Appearance (Minimum)", "AA"),),
                (("2.4.11", "Focus Appearance", "AA"), ("2.4.12", "Focus Not Obscured (Minimum)", "AA")),
                (("2.4.11", "Focus Not Obscured (Minimum)", "AA"), ("2.4.13", "Focus Appearance", "AAA"))]
    artifacts = []
    for key, headings, stage in zip(wcag.ANSWERS, variants, ("working-draft", "candidate-recommendation", "recommendation"), strict=True):
        raw, criteria = b"<!-- Fixture -->\n", []
        for fragment, (number, title, level) in zip(wcag.ANSWERS[key], headings, strict=True):
            section = (f'<section id="{fragment}"><h4>Success Criterion {number} {title}</h4>'
                       f'<p class="conformance-level">(Level {level})</p><p>Synthetic passage.</p></section>').encode()
            criteria.append({"fragment": fragment, "number": number, "title": title, "level": level,
                             "startByte": len(raw), "endByte": len(raw) + len(section), "sha256": sha256(section).hexdigest()})
            raw += section
        (directory / (key + ".html")).write_bytes(raw)
        artifacts.append({"id": key, "stage": stage, "date": key[-8:], "url": f"https://example.invalid/{key}/",
                          "bytes": len(raw), "sha256": sha256(raw).hexdigest(), "criteria": criteria})
    return {"wcagFocus": {"publications": artifacts, "questions": ["Q1", "Q2"], "terms": "https://example.invalid/terms"}}


class WcagFocusReplayTests(unittest.TestCase):
    def test_reader_keeps_number_and_level_scoped_to_the_publication(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            plan = fixture(path)
            with patch.object(wcag.wb, "export_cue", return_value=plan):
                result = wcag.replay(path)
            first, second, final = result["views"]
            self.assertEqual([view["criteria"][0]["number"] for view in result["views"]], ["2.4.11"] * 3)
            self.assertNotEqual(second["criteria"][0]["title"], final["criteria"][0]["title"])
            self.assertEqual((final["criteria"][1]["number"], final["criteria"][1]["level"]), ("2.4.13", "AAA"))
            self.assertIn("do not establish", result["organization_answer"])
            for view in (first, second, final):
                raw = (path / (view["source"] + ".html")).read_bytes()
                for row in view["criteria"]:
                    cite = row["citation"]
                    self.assertEqual(cite["sha256"], sha256(raw[cite["startByte"]:cite["endByte"]]).hexdigest())
                    self.assertNotIn("quote", cite)

    def test_reads_one_publication_without_opening_the_others(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            plan = fixture(path)
            first, *later = list(wcag.ANSWERS)
            for key in later:
                (path / (key + ".html")).unlink()
            with patch.object(wcag.wb, "export_cue", return_value=plan):
                view, = wcag.replay(path, publication=first)["views"]
                self.assertEqual(view["source"], first)
                self.assertNotIn("2.4.13", str(view))
                artifact = plan["wcagFocus"]["publications"][0]
                artifact["criteria"][0]["level"] = "AAA"
                with self.assertRaisesRegex(ValueError, "criterion identity mismatch"):
                    wcag.replay(path, publication=first)
                file = path / (first + ".html")
                file.write_bytes(file.read_bytes() + b" ")
                with self.assertRaisesRegex(ValueError, "pinned original mismatch"):
                    wcag.replay(path, publication=first)
