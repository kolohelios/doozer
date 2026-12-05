"""Synthetic guards for the authored public-source replay; no network inputs in CI."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import http_cache_replay as pilot


class HttpCacheReplayTests(unittest.TestCase):
    def test_exact_sections_and_duplicate_headings(self):
        original = "é\n   5.2.2.3.  no-store\n5.2.2.3.  no-store\n\n   Example.\n\n5.2.2.4.  next\n".encode()
        excerpt = pilot._section(original, b"5.2.2.3.  no-store", rb"^5\.2\.2\.4\.")
        self.assertEqual(excerpt["text"], "5.2.2.3.  no-store\n\n   Example.")
        literal = original[excerpt["startByte"]:excerpt["endByte"]]
        self.assertEqual(excerpt["sha256"], sha256(literal).hexdigest())
        self.assertEqual(literal.decode(), excerpt["text"])
        with self.assertRaisesRegex(ValueError, "one exact heading"):
            pilot._section(original + b"5.2.2.3.  no-store\n", b"5.2.2.3.  no-store", rb"^5\.2\.2\.4\.")

    def test_section_links_do_not_replace_the_byte_range_anchor(self):
        raw = b"5.2.2.3.  must-understand\n\nSynthetic rule.\n\n5.2.2.4.  no-cache\n"
        excerpt = pilot._section(raw, b"5.2.2.3.  must-understand", rb"^5\.2\.2\.4\.")
        anchor = "https://www.rfc-editor.org/rfc/rfc9111.txt"
        metadata = pilot._section_link("rfc9111", anchor, excerpt)
        self.assertEqual(metadata, {"section": "5.2.2.3 must-understand",
                                    "section_url": "https://www.rfc-editor.org/rfc/rfc9111.html#section-5.2.2.3"})
        self.assertEqual(pilot._section_link("rfc7234", anchor, excerpt), {})
        self.assertEqual(pilot._section_link("rfc7234", anchor.replace("9111", "7234"), excerpt), {})
        self.assertEqual(raw[excerpt["startByte"]:excerpt["endByte"]], excerpt["text"].encode())

    def test_january_transition_keeps_the_editorial_edit_out_of_older_checkpoints(self):
        with TemporaryDirectory() as directory:
            inputs = Path(directory)
            artifacts = []
            for key, sections in pilot.SECTIONS.items():
                raw = ("Copyright Notice\n\n   Synthetic fixture.\n\nTable of Contents\n\n"
                       + "\n\n".join(f"{number}.  {title}\n\n   Synthetic section {number}." for number, title in sections)
                       + "\n\n7.  End\n").encode()
                (inputs / f"{key}.txt").write_bytes(raw)
                artifacts.append({"id": key, "url": f"https://example.invalid/{key}", "bytes": len(raw),
                                  "sha256": sha256(raw).hexdigest(), "kind": "internet-draft" if key.startswith("draft") else "published-rfc"})
            draft_bytes = b"Copyright Notice\n\nSynthetic fixture.\n\nTable of Contents\n\nDirective passage.\n\nChange log.\n"
            patch_bytes = b"Metadata (do not emit).\nTechnical passage.\n"
            (inputs / "draft-ietf-httpbis-cache-14.txt").write_bytes(draft_bytes)
            patch_file = inputs / "commit-b9ad0d2.patch"
            patch_file.write_bytes(patch_bytes)

            def span(data, quote):
                start = data.index(quote)
                return {"startByte": start, "endByte": start + len(quote), "sha256": sha256(quote).hexdigest()}

            history = {"firstInWindow": 14, "draftHistory": pilot.HISTORY, "archivePrefix": "https://example.invalid/draft-",
                       "revisions": [{"revision": 14, "uploadDay": "2021-01-12", "exceptionStated": True,
                                      "bytes": len(draft_bytes), "sha256": sha256(draft_bytes).hexdigest(),
                                      "mustUnderstand": span(draft_bytes, b"Directive passage."),
                                      "changeLog": span(draft_bytes, b"Change log.")}],
                       "editorialRecord": {"pull": "https://example.invalid/pull", "patch": "https://example.invalid/patch",
                                           "mergeAt": "2021-01-08T19:32:49Z", "patchBytes": len(patch_bytes),
                                           "patchSHA256": sha256(patch_bytes).hexdigest(),
                                           "technicalSpan": span(patch_bytes, b"Technical passage.")}}
            arc = {"id": "http-cache-must-understand", "artifacts": artifacts, "questions": ["Q1", "Q2"]}
            with patch.object(pilot.wb, "export_cue", return_value={"httpCacheHistory": history,
                                                                    "webStandardsScout": {"candidates": [arc]}}):
                result = pilot.replay(inputs, history_dir=inputs)
                original, before, merged, uploaded, later, published = result["checkpoints"]
                self.assertNotIn("editorial_edit", original)
                self.assertNotIn("editorial_edit", before)
                self.assertEqual(merged["cutoff"], pilot.EDITORIAL_CUTOFF)
                self.assertEqual((merged["selected"], merged["position"]), (before["selected"], before["position"]))
                self.assertNotIn(pilot.DRAFT_14, str(merged))
                self.assertEqual(uploaded["selected"]["source"], pilot.DRAFT_14)
                self.assertEqual(uploaded["selected"]["kind"], "internet-draft")
                self.assertEqual(merged["editorial_edit"], uploaded["editorial_edit"])
                self.assertEqual([c["published_source"] for c in (before, merged, uploaded, later, published)],
                                 ["rfc7234"] * 4 + ["rfc9111"])
                self.assertNotIn("Metadata", str(result))
                self.assertNotIn("Technical passage", str(result))
                self.assertNotIn("Change log.", str(result))
                for cite in uploaded["selected"]["citations"]:
                    self.assertEqual(cite["sha256"], sha256(draft_bytes[cite["startByte"]:cite["endByte"]]).hexdigest())
                # The isolated January packet needs only files visible at that cutoff.
                for name in ("draft-cache-19.txt", "rfc9111.txt", "draft-ietf-httpbis-cache-14.txt"):
                    (inputs / name).unlink()
                packet = pilot.replay(inputs, history_dir=inputs, as_of=pilot.EDITORIAL_CUTOFF)
                self.assertEqual(packet["checkpoint"], merged)
                self.assertEqual([row["id"] for row in packet["originals"]], ["rfc7234", "draft-cache-13"])
                with patch.object(pilot.inbox, "receive", side_effect=AssertionError("originals entered an inbox")):
                    baseline = pilot.originals_packet(inputs, history_dir=inputs, as_of=pilot.EDITORIAL_CUTOFF)
                self.assertEqual(baseline["cutoff"], packet["checkpoint"]["cutoff"])
                self.assertEqual(baseline["questions"], packet["questions"])
                self.assertNotIn("answer", str(baseline))
                self.assertNotIn("Metadata (do not emit)", str(baseline))
                self.assertNotIn("Technical passage", str(baseline))
                self.assertEqual(baseline["editorial_locator"], {k: v for k, v in merged["editorial_edit"].items() if k != "answer"})
                for source, view in zip(baseline["sources"], (merged["published_view"], merged["selected"]), strict=True):
                    self.assertEqual(source["source"], view["source"])
                    self.assertIn("Copyright Notice", source["notice"])
                    self.assertEqual(source["rights"], pilot.RIGHTS)
                    raw = (inputs / f"{source['source']}.txt").read_bytes()
                    for excerpt, cite in zip(source["excerpts"], view["citations"], strict=True):
                        start, end = cite["startByte"], cite["endByte"]
                        self.assertEqual((excerpt["startByte"], excerpt["endByte"], excerpt["sha256"]), (start, end, cite["sha256"]))
                        self.assertEqual(excerpt["text"].encode(), raw[start:end])
                        self.assertEqual(source["anchor"], cite["anchor"])
                for later_id in (pilot.DRAFT_14, "draft-cache-19", "rfc9111", "RFC 9111"):
                    self.assertNotIn(later_id, str(packet))
                    self.assertNotIn(later_id, str(baseline))
                with self.assertRaisesRegex(ValueError, "originals packet requires --as-of"):
                    pilot.originals_packet(inputs, as_of=None)
                with self.assertRaisesRegex(ValueError, "January checkpoints require --history-dir"):
                    pilot.replay(inputs, as_of=pilot.EDITORIAL_CUTOFF)
                with self.assertRaisesRegex(ValueError, "select a recorded UTC checkpoint"):
                    pilot.replay(inputs, as_of="2021-01-10T00:00:00Z")
                patch_file.write_bytes(patch_bytes.replace(b"Technical", b"Different"))
                with patch.object(pilot.inbox, "receive", side_effect=AssertionError("changed patch reached inbox")):
                    with self.assertRaisesRegex(ValueError, "pinned original mismatch: editorial patch"):
                        pilot.replay(inputs, history_dir=inputs, as_of=pilot.EDITORIAL_CUTOFF)
                early = pilot.replay(inputs, history_dir=inputs, as_of=before["cutoff"])
                self.assertEqual(early["checkpoint"], before)
                self.assertNotIn("editorial_edit", str(early))

    def test_replay_preserves_selected_and_published_scope_and_rejects_changed_inputs(self):
        with TemporaryDirectory() as directory:
            inputs = Path(directory)
            artifacts = []
            for key, sections in pilot.SECTIONS.items():
                raw = ("Copyright Notice\n\n   Synthetic fixture.\n\nTable of Contents\n\n"
                       + "\n\n".join(f"{number}.  {title}\n\n   Synthetic section {number}." for number, title in sections)
                       + "\n\n7.  End\n").encode()
                (inputs / f"{key}.txt").write_bytes(raw)
                url = f"https://www.rfc-editor.org/rfc/{key}.txt" if key.startswith("rfc") else f"https://example.invalid/{key}"
                artifacts.append({"id": key, "url": url, "bytes": len(raw),
                                  "sha256": sha256(raw).hexdigest(), "kind": "internet-draft" if key.startswith("draft") else "published-rfc"})
            arc = {"id": "http-cache-must-understand", "artifacts": artifacts, "questions": ["Q1", "Q2"]}
            with patch.object(pilot.wb, "export_cue", return_value={"webStandardsScout": {"candidates": [arc]}}):
                replay = pilot.replay(inputs)
                self.assertEqual(replay, pilot.replay(inputs))
                final = replay["checkpoints"][-1]
                packet = pilot.replay(inputs, as_of=final["cutoff"])
                self.assertEqual(packet["checkpoint"], final)
                answer = final["selected"]["answer"]
                self.assertIn("both private and shared caches", answer)
                self.assertIn("storing any part of the immediate request or response", answer)
                self.assertIn("using the response to satisfy another request", answer)
                self.assertIn("When both are present", answer)
                self.assertIn("implements must-understand should ignore no-store if it understands and implements", answer)
                self.assertIn("does not itself make the response cacheable", answer)
                self.assertIn("not a reliable or sufficient privacy guarantee", answer)
                baseline = pilot.originals_packet(inputs, as_of=final["cutoff"])
                source, = baseline["sources"]
                self.assertEqual(source["source"], "rfc9111")
                for (number, title), cite, excerpt in zip(pilot.SECTIONS["rfc9111"], final["selected"]["citations"],
                                                          source["excerpts"], strict=True):
                    self.assertEqual(cite["anchor"], source["anchor"])
                    self.assertEqual(cite["section"], f"{number} {title}")
                    self.assertEqual(cite["section_url"], f"https://www.rfc-editor.org/rfc/rfc9111.html#section-{number}")
                    self.assertEqual((cite["section"], cite["section_url"]), (excerpt["section"], excerpt["section_url"]))
                    self.assertEqual(cite["sha256"], excerpt["sha256"])
                self.assertNotIn("section_url", replay["checkpoints"][1]["selected"]["citations"][0])
                self.assertNotIn("editorial_locator", baseline)
                self.assertNotIn(final["deployment_answer"], str(baseline))
                self.assertEqual([c["published_source"] for c in replay["checkpoints"]], ["rfc7234"] * 3 + ["rfc9111"])
                for checkpoint in replay["checkpoints"]:
                    self.assertEqual(checkpoint["deployment_answer"], "Not established by the selected standards.")
                    for view in [checkpoint["selected"], *([checkpoint["published_view"]] if "published_view" in checkpoint else [])]:
                        source = (inputs / f"{view['source']}.txt").read_bytes()
                        for span in view["citations"]:
                            self.assertEqual(sha256(source[span["startByte"]:span["endByte"]]).hexdigest(), span["sha256"])
                            self.assertNotIn("quote", span)
                file = inputs / "rfc9111.txt"
                file.write_bytes(file.read_bytes().replace(b"fixture", b"changed"))
                with patch.object(pilot.inbox, "receive", side_effect=AssertionError("changed input reached inbox")):
                    with self.assertRaisesRegex(ValueError, "pinned original mismatch: rfc9111"):
                        pilot.replay(inputs)
