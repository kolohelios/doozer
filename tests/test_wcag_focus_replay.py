"""No network inputs: test publication scope and literal evidence bindings."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import wcag_focus_replay as wcag


def fixture(directory):
    enhanced = "Focus Not Obscured (Enhanced)"
    variants = [(("2.4.11", "Focus Appearance (Minimum)", "AA"),),
                (("2.4.11", "Focus Appearance", "AA"), ("2.4.12", "Focus Not Obscured (Minimum)", "AA"),
                 ("2.4.13", enhanced, "AAA")),
                (("2.4.11", "Focus Not Obscured (Minimum)", "AA"), ("2.4.12", enhanced, "AAA"),
                 ("2.4.13", "Focus Appearance", "AAA"))]
    artifacts = []
    for key, headings, stage in zip(wcag.ANSWERS, variants, ("working-draft", "candidate-recommendation", "recommendation"), strict=True):
        raw, criteria = b"<!-- Fixture -->\n", []
        for fragment, (number, title, level) in zip(wcag.ANSWERS[key], headings, strict=True):
            section = (f'<section id="{fragment}"><h4>Success Criterion {number} {title}</h4>'
                       f'<p class="conformance-level">(Level {level})</p><p>Synthetic passage.</p></section>').encode()
            criteria.append({"fragment": fragment, "number": number, "title": title, "level": level,
                             "startByte": len(raw), "endByte": len(raw) + len(section), "sha256": sha256(section).hexdigest()})
            raw += section
        extra = {}
        if key == wcag.RECOMMENDATION:
            conformance = b'<section id="cc1"><p>Synthetic conformance passage.</p></section>'
            extra["conformance"] = {"startByte": len(raw), "endByte": len(raw) + len(conformance),
                                    "sha256": sha256(conformance).hexdigest()}
            raw += conformance
        (directory / (key + ".html")).write_bytes(raw)
        artifacts.append({"id": key, "stage": stage, "date": key[-8:], "url": f"https://example.invalid/{key}/",
                          "bytes": len(raw), "sha256": sha256(raw).hexdigest(), "criteria": criteria, **extra})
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
            self.assertEqual([(row["number"], row["level"]) for row in final["criteria"]],
                             [("2.4.11", "AA"), ("2.4.12", "AAA"), ("2.4.13", "AAA")])
            self.assertIn("any part of the focus indicator", second["criteria"][2]["answer"])
            self.assertIn("any part of the component", final["criteria"][1]["answer"])
            self.assertIn("do not establish", result["organization_answer"])
            for view in (first, second, final):
                raw = (path / (view["source"] + ".html")).read_bytes()
                for row in view["criteria"]:
                    cite = row["citation"]
                    self.assertEqual(cite["sha256"], sha256(raw[cite["startByte"]:cite["endByte"]]).hexdigest())
                    self.assertNotIn("quote", cite)

    def test_follows_topics_instead_of_matching_criterion_numbers(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            plan = fixture(path)
            first, second, final = wcag.ANSWERS
            with patch.object(wcag.wb, "export_cue", return_value=plan):
                initial = wcag.replay(path, compare=(first, second))["comparison"]
                self.assertTrue(initial["topics"]["minimum obscuration"]["number_changed"])
                self.assertFalse(initial["topics"]["focus appearance"]["number_changed"])
                self.assertEqual(initial["topics"]["enhanced obscuration"],
                                 {"before": None, "after": "focus-not-obscured-enhanced",
                                  "number_changed": None, "level_changed": None})
                (path / (first + ".html")).unlink()
                result = wcag.replay(path, compare=(second, final))
                self.assertEqual([view["source"] for view in result["views"]], [second, final])
                transition = result["comparison"]
                self.assertEqual(transition["numbers_with_changed_topic_coverage"], [
                    {"number": "2.4.11", "before_topics": ["focus appearance"], "after_topics": ["minimum obscuration"]},
                    {"number": "2.4.12", "before_topics": ["minimum obscuration"], "after_topics": ["enhanced obscuration"]},
                    {"number": "2.4.13", "before_topics": ["enhanced obscuration"], "after_topics": ["focus appearance"]},
                ])
                self.assertTrue(transition["topics"]["enhanced obscuration"]["number_changed"])
                self.assertFalse(transition["topics"]["enhanced obscuration"]["level_changed"])
                self.assertTrue(transition["topics"]["focus appearance"]["level_changed"])
                self.assertFalse(transition["topics"]["minimum obscuration"]["level_changed"])
                for topic, link in transition["topics"].items():
                    for side, view in zip(("before", "after"), result["views"], strict=True):
                        criterion, = (row for row in view["criteria"] if row["fragment"] == link[side])
                        self.assertTrue(criterion["citation"]["anchor"].endswith("#" + link[side]), topic)
                with self.assertRaisesRegex(ValueError, "two distinct WCAG publications in chronological order"):
                    wcag.replay(path, compare=(final, second))

    def test_decision_history_reports_evidence_roles_without_implying_visibility(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            plan, originals = {}, {}
            dates = {"before": "2023-01-25", "meeting": "2023-03-21", "after": "2023-05-17"}
            for key, filename, kind, statements in wcag.DECISION_STEPS:
                raw, spans = b"<!-- fixture -->\n", {}
                tag = "p" if key == "meeting" else "section"
                for fragment in statements:
                    payload = f'<{tag} id="{fragment}">Unpublished fixture text.</{tag}>'.encode()
                    spans[fragment] = {"startByte": len(raw), "endByte": len(raw) + len(payload),
                                       "sha256": sha256(payload).hexdigest()}
                    raw += payload
                (path / filename).write_bytes(raw)
                originals[key] = raw
                plan[key] = {"kind": kind, "url": f"https://example.invalid/{key}", "date": dates[key],
                             "bytes": len(raw), "sha256": sha256(raw).hexdigest(), "spans": spans}
            with patch.object(wcag.wb, "export_cue", return_value={"wcagFocusDecision": plan}):
                result = wcag.decision_history(path)
                before, meeting, after = result["sources"]
                self.assertEqual(meeting["meeting_date"], "2023-03-21")
                self.assertIsNone(meeting["minutes_publication_date"])
                self.assertNotIn("publication_date", meeting)
                self.assertEqual([entry["role"] for entry in meeting["entries"]],
                                 ["reported-concern", "resolution", "resolution-to-explore"])
                self.assertIn("Level AA.", before["entries"][0]["answer"])
                self.assertIn("Level AAA.", after["entries"][0]["answer"])
                self.assertNotIn("Unpublished fixture text", str(result))
                for key, source in zip(originals, result["sources"], strict=True):
                    for entry in source["entries"]:
                        cite = entry["citation"]
                        self.assertEqual(cite["sha256"], sha256(originals[key][cite["startByte"]:cite["endByte"]]).hexdigest())
                plan["meeting"]["spans"]["r02"] = plan["meeting"]["spans"]["r01"]
                with self.assertRaisesRegex(ValueError, "decision passage mismatch: meeting/r02"):
                    wcag.decision_history(path)
                (path / "march-minutes.html").write_bytes(originals["meeting"] + b" ")
                with self.assertRaisesRegex(ValueError, "pinned original mismatch: march-minutes.html"):
                    wcag.decision_history(path)

                # The corrupt minutes must not be opened even after the May draft appears.
                dated = wcag.decision_history(path, as_of="2023-05-17")
                self.assertEqual(dated["status"], "authored-dated-draft-view")
                self.assertEqual(dated["sources"], [before, after])
                self.assertIn("Not established", dated["decision_rationale"])
                for value in (meeting["source"], "#r01", "#r02", "meeting_date", "resolution-to-explore"):
                    self.assertNotIn(value, str(dated))
                (path / "CRD-WCAG22-20230517.html").unlink()
                march = wcag.decision_history(path, as_of="2023-03-21")
                self.assertEqual(march["sources"], [before])
                self.assertNotIn("Level AAA", str(march))
                self.assertEqual(wcag.decision_history(path, as_of="2023-01-25")["sources"], [before])
                self.assertEqual(wcag.decision_history(path, as_of="2023-01-24")["status"], "no-eligible-drafts")
                # A date alone cannot place a draft at midnight or any other instant that day.
                same_day = wcag.decision_history(path, as_of="2023-05-17T23:59:59Z")
                self.assertEqual(same_day["sources"], [before])
                self.assertEqual(same_day["through_utc"], "2023-05-17T23:59:59Z")
                self.assertNotIn("through_date", same_day)
                for invalid in ("2023-02-30", "20230321", "2023-03-29T12:00:00", "2023-03-29T24:00:00Z"):
                    with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                        wcag.decision_history(path, as_of=invalid)

    def test_archive_announcement_does_not_make_target_text_eligible(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            key, filename, kind, _ = wcag.DECISION_STEPS[0]
            draft = b'<section id="focus-appearance">Draft fixture.</section>'
            (path / filename).write_bytes(draft)
            plan = {key: {"kind": kind, "date": "2023-01-25", "url": "https://example.invalid/draft",
                          "bytes": len(draft), "sha256": sha256(draft).hexdigest(),
                          "spans": {"focus-appearance": {"startByte": 0, "endByte": len(draft), "sha256": sha256(draft).hexdigest()}}},
                    "meeting": {}, "after": {"date": "2023-05-17"}}
            target = "https://example.invalid/minutes"
            link = f'<a href="{target}">Meeting minutes</a>'.encode()
            receipt = b"<p>Received on Tuesday, 21 March 2023 17:06:20 UTC</p>"
            raw = link + receipt
            announcement = {"kind": "mailing-list-announcement", "url": "https://example.invalid/archive", "target": target,
                            "receivedAt": "2023-03-21T17:06:20Z", "bytes": len(raw), "sha256": sha256(raw).hexdigest(),
                            "spans": {"announcement": {"startByte": 0, "endByte": len(link), "sha256": sha256(link).hexdigest()},
                                      "receipt": {"startByte": len(link), "endByte": len(raw), "sha256": sha256(receipt).hexdigest()}}}
            with patch.object(wcag.wb, "export_cue", return_value={"wcagFocusDecision": plan,
                                                                   "wcagMinutesAnnouncement": announcement}):
                early = wcag.decision_history(path, as_of="2023-03-20", with_announcement=True)
                self.assertNotIn("announcement", early)
                self.assertNotIn(target, str(early))
                (path / "0310.html").write_bytes(raw)
                dated = wcag.decision_history(path, as_of="2023-03-21", with_announcement=True)
                just_before = wcag.decision_history(path, as_of="2023-03-21T17:06:19Z", with_announcement=True)
                self.assertNotIn("announcement", just_before)
                at_receipt = wcag.decision_history(path, as_of="2023-03-21T17:06:20Z", with_announcement=True)
                self.assertEqual(at_receipt["announcement"], dated["announcement"])
                self.assertEqual(dated["sources"], early["sources"])
                self.assertEqual(dated["decision_rationale"], early["decision_rationale"])
                shown = dated["announcement"]
                self.assertEqual((shown["kind"], shown["archive_received_at"], shown["target"]),
                                 ("mailing-list-announcement", "2023-03-21T17:06:20Z", target))
                self.assertNotIn("Level AAA", str(dated))
                for cite in shown["citations"].values():
                    self.assertEqual(cite["sha256"], sha256(raw[cite["startByte"]:cite["endByte"]]).hexdigest())
                announcement["receivedAt"] = "2023-03-21T17:06:21Z"
                with self.assertRaisesRegex(ValueError, "archive receipt mismatch: 0310.html"):
                    wcag.decision_history(path, as_of="2023-03-21", with_announcement=True)
                (path / "0310.html").write_bytes(raw + b" ")
                with self.assertRaisesRegex(ValueError, "pinned original mismatch: 0310.html"):
                    wcag.decision_history(path, as_of="2023-03-21", with_announcement=True)

    def test_dated_exchange_binds_individual_agreement_to_its_parent(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            rows = []
            when = [("08:25:36", "0390.html"), ("13:54:01", "0399.html")]
            for index, (time, filename) in enumerate(when):
                pieces = {"statement": b"Synthetic technical statement.",
                          "receipt": f"<p>Received on Wednesday, 29 March 2023 {time} UTC</p>".encode()}
                if index:
                    pieces["reply"] = b'<li><a href="0390.html">In reply to</a></li>'
                raw, spans = b"", {}
                for kind, payload in pieces.items():
                    spans[kind] = {"startByte": len(raw), "endByte": len(raw) + len(payload),
                                   "sha256": sha256(payload).hexdigest()}
                    raw += payload
                rows.append({"filename": filename, "receivedAt": f"2023-03-29T{time}Z",
                             "url": f"https://example.invalid/{filename}", "bytes": len(raw),
                             "sha256": sha256(raw).hexdigest(), "spans": spans})
                (path / filename).write_bytes(raw)
            with patch.object(wcag.wb, "export_cue", return_value={"wcagFocusDecision": {
                    "before": {"date": "2023-04-01"}, "meeting": {}, "after": {"date": "2023-05-17"}},
                    "wcagFocusDiscussion": rows}):
                with patch.object(Path, "open", side_effect=AssertionError("ineligible file opened")):
                    early = wcag.decision_history(path, as_of="2023-03-28", with_discussion=True)
                self.assertNotIn("discussion", early)
                reply_file = path / "0399.html"
                reply_bytes = reply_file.read_bytes()
                reply_file.unlink()
                before_reply = wcag.decision_history(path, as_of="2023-03-29T13:54:00Z", with_discussion=True)
                self.assertEqual([row["role"] for row in before_reply["discussion"]], ["attributed-proposal-rationale"])
                self.assertNotIn("0399.html", str(before_reply))
                reply_file.write_bytes(reply_bytes)
                dated = wcag.decision_history(path, as_of="2023-03-29", with_discussion=True)
                at_reply = wcag.decision_history(path, as_of="2023-03-29T13:54:01Z", with_discussion=True)
                self.assertEqual(at_reply["discussion"], dated["discussion"])
                proposal, reply = at_reply["discussion"]
                self.assertEqual(proposal["role"], "attributed-proposal-rationale")
                self.assertEqual(reply["role"], "individual-agreement")
                self.assertEqual(reply["reply_to"], proposal["citations"]["statement"]["anchor"])
                self.assertEqual(dated["decision_rationale"], early["decision_rationale"])
                self.assertNotIn("Synthetic technical statement", str(dated))
                rows[1]["spans"]["reply"] = rows[1]["spans"]["statement"]
                with self.assertRaisesRegex(ValueError, "archive reply target mismatch"):
                    wcag.decision_history(path, as_of="2023-03-29", with_discussion=True)

    def test_partial_obscuration_distinguishes_criterion_from_conformance(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            plan = fixture(path)
            for key in wcag.ANSWERS:
                if key != wcag.RECOMMENDATION:
                    (path / (key + ".html")).unlink()
            with patch.object(wcag.wb, "export_cue", return_value=plan):
                result = wcag.replay(path, partial_obscuration_example=True)
                view, = result["views"]
                self.assertEqual(view["source"], wcag.RECOMMENDATION)
                example = result["example"]
                minimum, enhanced = example["criteria"]
                self.assertEqual((minimum["number"], minimum["level"], minimum["assessment"]),
                                 ("2.4.11", "AA", "met-in-this-example"))
                self.assertEqual((enhanced["number"], enhanced["level"], enhanced["assessment"]),
                                 ("2.4.12", "AAA", "not-met-in-this-example"))
                self.assertTrue(example["conformance"]["AA"].startswith("Not established."))
                self.assertIn("no conforming alternate version", example["conformance"]["AAA"])
                raw = (path / (wcag.RECOMMENDATION + ".html")).read_bytes()
                for row, fragment in zip((minimum, enhanced, example["conformance"]),
                                         ("focus-not-obscured-minimum", "focus-not-obscured-enhanced", "cc1"), strict=True):
                    cite = row["citation"]
                    self.assertTrue(cite["anchor"].endswith("#" + fragment))
                    self.assertEqual(cite["sha256"], sha256(raw[cite["startByte"]:cite["endByte"]]).hexdigest())
                self.assertNotIn("example", wcag.replay(path, publication=wcag.RECOMMENDATION))
                plan["wcagFocus"]["publications"][-1]["conformance"]["startByte"] += 1
                with self.assertRaisesRegex(ValueError, "conformance range mismatch"):
                    wcag.replay(path, partial_obscuration_example=True)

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
