import copy
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from rdflib import Graph, Namespace

from scripts import provenance, source_inbox as inbox, standards_maintenance as loop, workbench as wb


def proposal(prepared, *, claim_id="draft-four-field", text="Draft 04 defines a Problem HTTP field.", evidence=None, retire=None):
    frozen = prepared["protocol"]["frozen"]
    source = frozen["batch"][0]
    quote = "4.  The Problem HTTP Field" if source == "draft-04" else "1.  Introduction"
    evidence = evidence or [{"source": source, "quote": quote}]
    claim = {"id": claim_id, "text": text, "scope": "Specific supplied working-draft version; not a released requirement or universal rule",
             "attribution": "expressed", "evidence": evidence}
    operations = [{"op": "add", "assertion": claim}]
    if retire:
        operations.append({"op": "retire", "id": retire, "replacement": claim_id, "reason": "Authored mechanical integration exercise; preserve version scope and historical access."})
    return {"baseRevision": frozen["before"]["revision"], "accounting": {source: {"mode": "represented", "claims": [claim_id], "reason": "Authored saved-response fixture, not model evidence."}},
            "operations": operations, "rationale": "Authored test patch; reference validity is not a semantic grade."}


def inspect(prepared, value):
    return loop.inspect_proposal(prepared, json.dumps(value).encode())


class StandardsMaintenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            cls.first = loop.prepare("checkpoint-02", source_id="draft-04")
            cls.applied = inspect(cls.first, proposal(cls.first))

    def test_longitudinal_reader_keeps_draft_discussion_and_release_distinct(self):
        def apply(db, cutoff, source, claim_id, scope, text, quote):
            prepared = loop.prepare(cutoff, from_db=db, source_id=source)
            candidate = proposal(prepared, claim_id=claim_id, text=text, evidence=[{"source": source, "quote": quote}])
            candidate["operations"][0]["assertion"]["scope"] = scope
            report = inspect(prepared, candidate)
            self.assertEqual(report["status"], "applied-in-isolated-copy")
            inbox.commit(db, claim_id, **report["durable_request"])
            self.assertEqual(inbox.snapshot(db)["state"], report["state"])

        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            draft, discussion, release = (Path(directory) / f"{name}.sqlite" for name in ("draft", "discussion", "release"))
            loop.stage_inbox("checkpoint-02", draft)
            apply(draft, "checkpoint-02", "draft-04", "draft-field", "Draft 04",
                  "Draft 04 defines a Problem HTTP field.", "4.  The Problem HTTP Field")
            draft_claim = inbox.evidence(draft, "draft-field", locate_quotes=True)
            draft_bytes = draft.read_bytes()

            loop.stage_inbox("checkpoint-04", discussion, from_db=draft)
            apply(discussion, "checkpoint-04", "g67-c-1402805495", "removal-proposal", "Issue 67 discussion",
                  "A participant proposes removing the field, leaving open separate reintroduction.",
                  "we can always reintroduce it separately.")
            apply(discussion, "checkpoint-04", "g67-c-1403213007", "reluctant-response", "Issue 67 discussion",
                  "A respondent is reluctantly willing to remove the field if it is the only publication blocker.",
                  "If this is the only thing holding publication back")
            readers = loop.compare_readers("checkpoint-02", draft, "checkpoint-04", discussion, scope="Issue 67 discussion")
            self.assertEqual(readers["added_claim_ids"], ["reluctant-response", "removal-proposal"])
            self.assertEqual(readers["before"]["claims"], [])
            self.assertNotIn("rfc9457", inbox.snapshot(discussion)["state"]["received"])
            discussion_bytes = discussion.read_bytes()

            loop.stage_inbox("checkpoint-07", release, from_db=discussion)
            readers = loop.compare_readers("checkpoint-04", discussion, "checkpoint-07", release, scope="RFC 9457")
            self.assertIn("rfc9457", readers["after"]["pending"])
            self.assertEqual(readers["added_claim_ids"], [])
            apply(release, "checkpoint-07", "rfc9457", "release-media-type", "RFC 9457",
                  "RFC 9457 identifies application/problem+json as the media type for JSON problem details.",
                  "that format is identified with\n   the \"application/problem+json\" media type.")
            readers = loop.compare_readers("checkpoint-04", discussion, "checkpoint-07", release, scope="RFC 9457")
            self.assertEqual(readers["added_claim_ids"], ["release-media-type"])
            self.assertEqual(set(readers["after"]["source_anchors"]), {"rfc9457"})
            self.assertNotIn("rfc9457", readers["after"]["pending"])
            self.assertTrue({"draft-05", "rfc7807"} <= set(readers["after"]["pending"]))
            readers = loop.compare_readers("checkpoint-04", discussion, "checkpoint-07", release, scope="Issue 67 discussion")
            self.assertEqual(readers["before"]["claims"], readers["after"]["claims"])
            retained = inbox.evidence(release, "draft-field", locate_quotes=True)
            self.assertEqual(retained["claim"], draft_claim["claim"])
            self.assertEqual(retained["citations"], draft_claim["citations"])
            self.assertEqual(draft.read_bytes(), draft_bytes)
            self.assertEqual(discussion.read_bytes(), discussion_bytes)

    def test_draft_example_search_opens_exact_bytes_without_extending_claim_scope(self):
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            earlier, later, release = (Path(directory) / f"{phase}.sqlite" for phase in ("earlier", "later", "release"))
            loop.stage_inbox("checkpoint-02", earlier)
            entry, = self.applied["state"]["journal"]
            inbox.commit(earlier, "draft-four", base_position=0,
                         **{key: entry[key] for key in ("patch", "batch", "analysis", "route")})
            loop.stage_inbox("checkpoint-06", later, from_db=earlier)
            physical = later.read_bytes()
            self.assertEqual(inbox.discover(later, "credit_left")["hits"], [])
            self.assertEqual(inbox.show_source(later, "draft-05")["status"], "pending")
            for position, status in ((None, "pending"), (1, "not-in-prefix")):
                selected = inbox.search_sources(later, "Problem Types", source_id="draft-05", at_position=position,
                                                with_usage=True, locate_literal=True)
                self.assertEqual((selected["selected_source"], selected["hits"], selected["matching_sources"]),
                                 ({"id": "draft-05", "status": status}, [], 0))
            reports = [inbox.search_sources(later, "credit_left", with_usage=True, locate_literal=True,
                                            at_position=position) for position in (None, 1)]
            current, pinned = reports
            self.assertGreater(current["pending_count"], 0)
            self.assertIsNone(pinned["pending_count"])
            self.assertEqual(pinned["positions"], {"reconciliation": 1, "intake": None})
            self.assertEqual(current["hits"], pinned["hits"])
            hit, = pinned["hits"]
            self.assertEqual(hit["source_id"], "draft-04")
            claim, = hit["usage"]["active"]["claims"]
            self.assertEqual(claim["quote_match_terms"], [])
            evidence = inbox.evidence(later, claim["id"], at_position=1, locate_quotes=True)
            self.assertEqual(evidence["claim"]["scope"], claim["scope"])
            self.assertIn("not a released requirement", claim["scope"])
            citation, = evidence["citations"]
            self.assertEqual(citation["source_record_sha256"], hit["source_record_sha256"])
            self.assertEqual(citation["quote_locations"]["basis"], "recorded-source-bytes")
            heading, = citation["quote_locations"]["matches"]
            reopened = inbox.source_span(later, citation["source"], start=heading["startByte"], end=heading["endByte"],
                                         expected_source_record_sha256=citation["source_record_sha256"],
                                         at_position=evidence["positions"]["reconciliation"])
            self.assertEqual((reopened["status"], reopened["quote"]), ("source-span", citation["quote"]))
            self.assertEqual(citation["quote"], "4.  The Problem HTTP Field")
            location, = hit["literal_locations"]["matches"]
            self.assertEqual(location, {"startByte": 20601, "endByte": 20612})

            def open_span(start, end):
                return inbox.source_span(later, hit["source_id"], start=start, end=end,
                                         expected_source_record_sha256=hit["source_record_sha256"], at_position=1)

            span = open_span(location["startByte"], location["endByte"])
            self.assertEqual((span["status"], span["quote"], span["anchor"]), ("source-span", "credit_left", hit["anchor"]))
            first, second = self.first["protocol"]["frozen"]["before"]["received"]["draft-04"]["excerpts"]
            self.assertEqual(span["excerpt"]["sha256"], second["sha256"])
            gap = open_span(first["endByte"] - 1, second["startByte"] + 1)
            self.assertEqual(gap["status"], "range-not-retained")
            self.assertNotIn("quote", gap)
            self.assertEqual(later.read_bytes(), physical)

            draft_five = loop.prepare("checkpoint-06", from_db=later, source_id="draft-05")
            draft_report = inspect(draft_five, proposal(
                draft_five, claim_id="draft-five-types", text="Draft 05 section 4 is Defining New Problem Types.",
                evidence=[{"source": "draft-05", "quote": "4.  Defining New Problem Types"}]))
            self.assertEqual(draft_report["status"], "applied-in-isolated-copy")
            inbox.commit(later, "record-draft-five", **draft_report["durable_request"])
            draft_bytes = later.read_bytes()
            loop.stage_inbox("checkpoint-07", release, from_db=later)
            rfc = loop.prepare("checkpoint-07", from_db=release, source_id="rfc9457")
            published = proposal(rfc, claim_id="release-media-type",
                                 text="RFC 9457 uses application/problem+json for JSON problem details.",
                                 evidence=[{"source": "rfc9457", "quote":
                                            'that format is identified with\n   the "application/problem+json" media type.'}])
            published["operations"][0]["assertion"]["scope"] = "RFC 9457"
            release_report = inspect(rfc, published)
            self.assertEqual(release_report["status"], "applied-in-isolated-copy")
            inbox.commit(release, "record-release", **release_report["durable_request"])
            self.assertEqual(later.read_bytes(), draft_bytes)
            self.assertEqual(inbox.snapshot(release)["state"]["processed"], ["draft-04", "draft-05", "rfc9457"])

            release_bytes = release.read_bytes()
            query = {"with_usage": True, "locate_literal": True}
            old_example = inbox.search_sources(release, "credit_left", **query)
            self.assertEqual(old_example["positions"]["reconciliation"], 3)
            by_source = {row["source_id"]: row for row in old_example["hits"]}
            self.assertEqual(set(by_source), {"draft-04", "draft-05", "rfc9457"})
            self.assertEqual(by_source["draft-04"], hit)
            for source in ("draft-05", "rfc9457"):
                row = by_source[source]
                self.assertEqual(row["source_match_terms"], ["credit", "left"])
                self.assertEqual(row["literal_locations"]["matches"], [])
                self.assertEqual(row["usage"]["active"]["claims"][0]["quote_match_terms"], [])
            self.assertEqual(inbox.search_sources(release, "credit_left", at_position=1, **query), pinned)
            later_span = inbox.source_span(release, hit["source_id"], start=location["startByte"], end=location["endByte"],
                                           expected_source_record_sha256=hit["source_record_sha256"])
            self.assertEqual({key: later_span[key] for key in ("quote", "excerpt", "source_record_sha256")},
                             {key: span[key] for key in ("quote", "excerpt", "source_record_sha256")})
            media = inbox.search_sources(release, "application/problem+json", **query)
            release_hit, = [row for row in media["hits"] if row["source_id"] == "rfc9457"]
            release_claim, = release_hit["usage"]["active"]["claims"]
            self.assertEqual((release_claim["id"], release_claim["scope"]), ("release-media-type", "RFC 9457"))
            self.assertEqual(release_claim["quote_match_terms"], ["application", "json", "problem"])
            self.assertTrue(release_hit["literal_locations"]["matches"])
            version_query = ["--db", str(release), "search-sources", "--query", "application/problem+json",
                             "--source-id", "rfc9457", "--with-usage", "--locate-literal"]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main(version_query), 0)
            scoped = json.loads(output.getvalue())
            self.assertEqual((scoped["selected_source"], scoped["hits"], scoped["matching_sources"], scoped["truncated"]),
                             ({"id": "rfc9457", "status": "processed"}, [release_hit], 1, False))
            miss = inbox.search_sources(release, "orchard harvest pruning", source_id="rfc9457", **query)
            self.assertEqual((miss["hits"], miss["selected_source"]["status"]), ([], "processed"))
            unknown = inbox.search_sources(release, "credit_left", source_id="unknown-version", **query)
            self.assertEqual((unknown["hits"], unknown["selected_source"]["status"]), ([], "unknown-source"))
            self.assertEqual(inbox.discover(release, "credit_left", scope="RFC 9457")["hits"], [])
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main(["--db", str(release), "search-sources", "--query", "credit_left",
                                             "--at-position", "1", "--format", "text"]), 0)
            text = output.getvalue()
            for line in ("historical intake and pending coverage are unknown", "Source words: credit, left",
                         "Literal query (original-document UTF-8 bytes): [20601, 20612)", hit["source_record_sha256"],
                         "not a released requirement", "query words in its quotes from this source: none",
                         "--byte-range START END --at-position 1"):
                self.assertIn(line, text)
            self.assertNotIn('"draft-05"', text)
            self.assertNotIn('"rfc9457"', text)
            for source_id, expected, absent in (
                ("rfc9457", "No lexical matches in the selected processed sources", "was not searchable"),
                ("unknown-version", "The selected record was not searchable", "No lexical matches"),
            ):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(inbox.main(["--db", str(release), "search-sources", "--query", "orchard pruning",
                                                 "--source-id", source_id, "--format", "text"]), 0)
                self.assertIn(expected, output.getvalue())
                self.assertNotIn(absent, output.getvalue())
            self.assertEqual(release.read_bytes(), release_bytes)

    def test_real_cutoff_intake_preserves_whole_artifacts_actor_ranges_and_rights(self):
        frozen = self.first["protocol"]["frozen"]
        self.assertEqual(frozen["batch"], ["draft-04"])
        self.assertEqual(len(frozen["before"]["received"]), 31)
        self.assertEqual(frozen["before"]["processed"], [])
        source = frozen["before"]["received"]["draft-04"]
        self.assertEqual(len(source["excerpts"]), 2)
        self.assertEqual(source["origin"]["artifact"], "draft-04")
        self.assertIn("IETF Trust", source["origin"]["legalNotice"])
        context = json.loads(frozen["messages"][1]["content"])
        self.assertNotIn("text", context["sources"]["draft-04"])
        self.assertEqual(context["sources"]["draft-04"]["excerpts"], source["excerpts"])
        self.assertEqual(context["coverage"]["pending_outside_batch"], 30)
        self.assertTrue(any("attributedTo" in s for s in frozen["before"]["received"].values()))
        self.assertFalse(self.first["canonical_acceptance"])

    def test_saved_patch_commits_projects_and_actually_round_trips(self):
        result = self.applied
        self.assertEqual(result["status"], "applied-in-isolated-copy")
        self.assertEqual(result["state"]["processed"], ["draft-04"])
        self.assertEqual(len(result["state"]["claims"]), 1)
        self.assertEqual(result["recovery"]["status"], "exercised")
        self.assertTrue(result["recovery"]["material_recovered"])
        self.assertEqual(wb.material(result["recovery"]["state"]), wb.material(result["state"]))
        self.assertEqual(result["state"]["received"], self.first["protocol"]["frozen"]["before"]["received"])
        handbook = result["after"]["projection"]["handbook"]
        self.assertTrue(handbook.startswith("# HTTP problem details\n"))
        self.assertIn("IETF Trust", handbook)
        self.assertIn("Source attribution and separate terms", handbook)
        self.assertIn("unreconciled", handbook)
        self.assertEqual(result["semantic_judgment"], "pending-human-review")
        self.assertFalse(result["canonical_acceptance"])
        self.assertNotIn("durable_request", result)
        graph = provenance.project(result["state"], dataset_id="standards-batch-test", projection_title=loop.TITLE)
        self.assertTrue(any("# HTTP problem details" in n.get("prov:value", "") for n in graph["@graph"]))

    def test_second_intake_retirement_keeps_old_payload_alias_source_paths_and_pending(self):
        before = copy.deepcopy(self.applied["state"])
        prepared = loop.prepare("checkpoint-06", state=before, source_id="draft-05")
        context = json.loads(prepared["protocol"]["frozen"]["messages"][1]["content"])
        self.assertEqual(set(context["sources"]), {"draft-04", "draft-05"})
        self.assertEqual(context["current_claims"], list(before["claims"].values()))
        evidence = [{"source": "draft-04", "quote": "4.  The Problem HTTP Field"}, {"source": "draft-05", "quote": "1.  Introduction"}]
        candidate = proposal(prepared, claim_id="draft-version-history", text="Keep the draft-version distinction and earlier field proposal recoverable.", evidence=evidence, retire="draft-four-field")
        result = inspect(prepared, candidate)
        self.assertEqual(result["status"], "applied-in-isolated-copy")
        self.assertEqual(result["state"]["processed"], ["draft-04", "draft-05"])
        self.assertEqual(len(result["state"]["claims"]), 1)
        self.assertEqual(result["state"]["history"]["draft-four-field"], before["history"]["draft-four-field"])
        self.assertEqual(wb.resolve(result["state"], "draft-four-field")["id"], "draft-version-history")
        self.assertTrue(wb.discover(result["state"], "Problem HTTP field")["hits"])
        self.assertEqual(result["recovery"]["status"], "exercised")
        self.assertEqual(result["citation_impact"]["changes"], [])
        self.assertEqual(result["scope_impact"]["lost_active_scopes"], [])

        amended = copy.deepcopy(candidate)
        replacement = amended["operations"][0]["assertion"]
        replacement["evidence"][0]["quote"] = "The Problem HTTP Field"
        replacement["scope"] = "Draft transition overview"
        inspected = inspect(prepared, amended)
        self.assertEqual(inspected["status"], "applied-in-isolated-copy")
        old = before["claims"]["draft-four-field"]
        self.assertEqual(inspected["citation_impact"]["changes"], [{
            "retired_claim_id": old["id"], "replacement_id": replacement["id"], "missing_exact_citations": old["evidence"],
        }])
        self.assertEqual(inspected["scope_impact"]["lost_active_scopes"], [{
            "scope": old["scope"], "historical_claim_ids": [old["id"]],
        }])
        self.assertEqual(inspected["scope_impact"]["added_active_scopes"], [replacement["scope"]])
        self.assertEqual(inspected["state"]["history"][old["id"]], old)
        self.assertEqual(inspected["semantic_judgment"], "pending-human-review")
        raw = json.dumps(amended).encode()
        queried = loop.inspect_proposal(prepared, raw, query="Problem HTTP field")["reader_comparison"]
        self.assertEqual(queried["lost_hit_ids"], [old["id"]])
        self.assertEqual(queried["gained_hit_ids"], [replacement["id"]])
        self.assertEqual(queried["after"]["hits"][0]["historical_matches"], [old["id"]])
        scoped = loop.inspect_proposal(prepared, raw, scope=old["scope"])["reader_comparison"]
        self.assertEqual(scoped["removed_claim_ids"], [old["id"]])
        self.assertEqual(scoped["after"]["claims"], [])
        self.assertEqual(scoped["historical_access"], [{"claim_id": old["id"], "current_reference": {
            "id": replacement["id"], "scope": replacement["scope"],
        }}])
        self.assertEqual(before, self.applied["state"])

    def test_stage_cutoff_into_new_pending_inbox(self):
        expected = self.first["protocol"]["frozen"]["before"]["received"]
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            db = Path(directory) / "cutoff.sqlite"
            args = ["--checkpoint", "checkpoint-02", "--stage-inbox", "--output", str(db)]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(loop.main(args), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["status"], "cutoff-staged-pending")
            self.assertEqual(report["positions"], {"reconciliation": 0, "intake": 31})
            self.assertEqual(report["network_calls"], 0)
            self.assertFalse(report["canonical_acceptance"])
            state = inbox.snapshot(db)["state"]
            self.assertEqual(state, {**wb.new_state(), "received": expected})
            self.assertNotIn("draft-05", state["received"])
            self.assertEqual(inbox.pending(db)["pending_count"], 31)
            self.assertEqual(inbox.check_inbox(db, expected_report=report)["positions"], report["positions"])
            batch = inbox.prepare_batch(db, ["draft-04"])
            shown = batch["incoming"]["draft-04"]
            self.assertNotIn("text", shown)
            self.assertEqual(shown["excerpts"], expected["draft-04"]["excerpts"])
            self.assertIn("IETF Trust", shown["origin"]["legalNotice"])
            physical = db.read_bytes()
            with self.assertRaises(FileExistsError):
                loop.main(args)
            self.assertEqual(db.read_bytes(), physical)

    def test_check_cutoff_reports_exact_processing_and_corpus_differences(self):
        expected = self.first["protocol"]["frozen"]["before"]["received"]
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            root = Path(directory)
            exact = root / "exact.sqlite"
            loop.stage_inbox("checkpoint-02", exact)
            entry, = self.applied["state"]["journal"]
            inbox.commit(exact, "draft-four", base_position=0, **{k: entry[k] for k in ("patch", "batch", "analysis", "route")})
            physical = exact.read_bytes()
            args = ["--check-cutoff", "--checkpoint", "checkpoint-02", "--from-db"]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(loop.main([*args, str(exact)]), 0)
            report = json.loads(output.getvalue())
            self.assertEqual(report["status"], "cutoff-matches")
            self.assertEqual(report["reconciliation_position"], 1)
            self.assertEqual(report["matching_processed"], ["draft-04"])
            self.assertEqual(report["matching_pending"], sorted(expected.keys() - {"draft-04"}))
            self.assertEqual(exact.read_bytes(), physical)

            altered = root / "altered.sqlite"
            records = copy.deepcopy(expected)
            del records["draft-03"]
            records["extra"] = {"kind": "observation", "text": "Local note.", "anchor": "fixture:extra", "scope": "Test only"}
            records["draft-04"]["origin"]["legalNotice"] = "Changed notice canary"
            inbox.receive_batch(altered, [{"source_id": key, "source": record} for key, record in records.items()])
            physical = altered.read_bytes()
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(loop.main([*args, str(altered)]), 1)
            report = json.loads(output.getvalue())
            self.assertEqual(report["status"], "cutoff-mismatch")
            self.assertEqual(report["missing"], ["draft-03"])
            self.assertEqual(report["unexpected"], ["extra"])
            self.assertEqual(report["altered"], ["draft-04"])
            self.assertEqual(report["matching_pending"], sorted(expected.keys() - {"draft-03", "draft-04"}))
            self.assertNotIn("Changed notice canary", output.getvalue())
            self.assertNotIn(expected["draft-04"]["excerpts"][0]["text"], output.getvalue())
            self.assertEqual(altered.read_bytes(), physical)

    def test_stage_later_cutoff_preserves_earlier_inbox_and_claim(self):
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            root = Path(directory)
            earlier, later = root / "earlier.sqlite", root / "later.sqlite"
            loop.stage_inbox("checkpoint-02", earlier)
            entry, = self.applied["state"]["journal"]
            request = {key: entry[key] for key in ("patch", "batch", "analysis", "route")}
            receipt = inbox.commit(earlier, "draft-four", base_position=0, **request)
            before = inbox.check_inbox(earlier)
            physical = earlier.read_bytes()
            trail = inbox.evidence(earlier, "draft-four-field", locate_quotes=True)
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(loop.main(["--stage-inbox", "--checkpoint", "checkpoint-06", "--from-db", str(earlier),
                                            "--output", str(later)]), 0)
            staged = json.loads(output.getvalue())
            self.assertGreater(staged["newly_received"], 0)
            self.assertEqual(staged["positions"], {"reconciliation": 1, "intake": 31 + staged["newly_received"]})
            self.assertEqual(staged["reconciliation_sha256"], before["reconciliation_sha256"])
            self.assertEqual(inbox.snapshot(later)["state"]["processed"], ["draft-04"])
            self.assertEqual(inbox.show_source(later, "draft-05")["status"], "pending")
            later_trail = inbox.evidence(later, "draft-four-field", locate_quotes=True)
            for field in ("claim", "citations"):
                self.assertEqual(later_trail[field], trail[field])
            self.assertEqual(inbox.commit(later, "draft-four", base_position=0, **request), receipt)
            self.assertEqual(earlier.read_bytes(), physical)
            rejected = root / "rejected.sqlite"
            with self.assertRaisesRegex(ValueError, "unavailable at this cutoff"):
                loop.stage_inbox("checkpoint-02", rejected, from_db=later)
            self.assertFalse(rejected.exists())
            comparison_args = ["--compare-readers", "--checkpoint", "checkpoint-02", "--from-db", str(earlier),
                               "--to-checkpoint", "checkpoint-06", "--to-db", str(later), "--query", "draft"]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(loop.main(comparison_args), 0)
            comparison = json.loads(output.getvalue())
            self.assertIn("draft-05", comparison["newly_received_ids"])
            self.assertNotIn("draft-05", comparison["before"]["pending"])
            self.assertIn("draft-05", comparison["after"]["pending"])
            self.assertEqual(comparison["gained_hit_ids"], [])
            self.assertEqual(comparison["lost_hit_ids"], [])
            with self.assertRaisesRegex(ValueError, "does not match checkpoint-06"):
                loop.compare_readers("checkpoint-02", earlier, "checkpoint-06", earlier, "draft")
            fork = root / "fork.sqlite"
            loop.stage_inbox("checkpoint-02", fork)
            fork_request = copy.deepcopy(request)
            fork_request["patch"]["rationale"] = "Independent authored change."
            inbox.commit(fork, "draft-four", base_position=0, **fork_request)
            with self.assertRaisesRegex(ValueError, "do not share the earlier reconciliation prefix"):
                loop.compare_readers("checkpoint-02", fork, "checkpoint-06", later, "draft")
            prepared = root / "draft-five.json"
            args = ["--checkpoint", "checkpoint-06", "--source-id", "draft-05", "--output", str(prepared)]
            with self.assertRaisesRegex(ValueError, "missing eligible sources"):
                loop.main([*args, "--from-db", str(earlier)])
            self.assertFalse(prepared.exists())
            later_physical = later.read_bytes()
            with redirect_stdout(io.StringIO()):
                self.assertEqual(loop.main([*args, "--from-db", str(later)]), 0)
            frozen = loop.check(json.loads(prepared.read_text()))
            self.assertEqual(frozen["before"], inbox.snapshot(later)["state"])
            self.assertEqual(frozen["batch"], ["draft-05"])
            self.assertEqual(set(json.loads(frozen["messages"][1]["content"])["sources"]), {"draft-04", "draft-05"})
            with self.assertRaisesRegex(ValueError, "unavailable at this cutoff"):
                loop.prepare("checkpoint-02", from_db=later)
            self.assertEqual(later.read_bytes(), later_physical)

            prepared_batch = json.loads(prepared.read_text())
            candidate = proposal(prepared_batch, claim_id="draft-five-introduction", text="Draft 05 includes an introduction.")
            new_scope = "Draft 05 only"
            candidate["operations"][0]["assertion"]["scope"] = new_scope
            invalid = copy.deepcopy(candidate)
            invalid["operations"][0]["assertion"]["evidence"] = [{"source": "draft-03", "quote": "1.  Introduction"}]
            rejection = inspect(prepared_batch, invalid)
            self.assertEqual(rejection["status"], "rejected-not-applied")
            self.assertNotIn("durable_request", rejection)
            proposal_file, report_file = root / "candidate.json", root / "inspection.json"
            proposal_file.write_text(json.dumps(candidate))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(loop.main(["--prepared", str(prepared), "--proposal", str(proposal_file),
                                            "--output", str(report_file), "--query", "draft", "--scope", new_scope]), 0)
            report = json.loads(report_file.read_text())
            self.assertEqual(report["status"], "applied-in-isolated-copy")
            self.assertEqual(report["reader_comparison"]["gained_hit_ids"], ["draft-five-introduction"])
            baseline = inspect(prepared_batch, candidate)
            self.assertNotIn("reader_comparison", baseline)
            self.assertEqual(report["durable_request"], baseline["durable_request"])
            self.assertEqual(report["protocol"], baseline["protocol"])
            self.assertEqual(later.read_bytes(), later_physical)
            request_file = root / "commit.json"
            request_file.write_text(json.dumps(report["durable_request"]))
            args = ["commit", "--operation-id", "draft-five", "--request", str(request_file)]
            stale = root / "intervening.sqlite"
            inbox.backup(later, stale)
            inbox.receive(stale, "intervening", {"kind": "observation", "anchor": "fixture:intervening",
                                                "scope": "Test only", "text": "Unrelated local intake."})
            stale_before = inbox.snapshot(stale)
            with self.assertRaisesRegex(ValueError, "inbox state changed since inspection"):
                inbox.main(["--db", str(stale), *args])
            digest = report["inspection_sha256"]
            with self.assertRaisesRegex(ValueError, "inbox state changed since inspection"):
                loop.apply_inspection(stale, "draft-five", report, inspection_sha256=digest)
            self.assertEqual(inbox.snapshot(stale), stale_before)
            self.assertEqual(inbox.inspection_receipts(stale)["receipts"], [])

            reviewed = root / "reviewed.sqlite"
            inbox.backup(later, reviewed)
            tampered = copy.deepcopy(report)
            tampered["reader_comparison"]["gained_hit_ids"] = []
            with self.assertRaisesRegex(ValueError, "exact standards inspection hash required"):
                loop.apply_inspection(reviewed, "draft-five", tampered, inspection_sha256=digest)
            changed_request = copy.deepcopy(report)
            changed_request["durable_request"]["patch"]["rationale"] = "Not the saved patch."
            for edited in (tampered, changed_request):
                edited.pop("inspection_sha256")
                edited["inspection_sha256"] = inbox.state_digest(edited)
                with self.assertRaisesRegex(ValueError, "does not match the saved patch and preview"):
                    loop.apply_inspection(reviewed, "draft-five", edited, inspection_sha256=edited["inspection_sha256"])
            self.assertEqual(inbox.snapshot(reviewed), inbox.snapshot(later))
            self.assertEqual(inbox.inspection_receipts(reviewed)["receipts"], [])
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(loop.main(["--apply-inspection", str(report_file), "--from-db", str(reviewed),
                                            "--operation-id", "draft-five", "--sha256", digest]), 0)
            receipt = json.loads(output.getvalue())
            self.assertEqual(inbox.snapshot(reviewed)["state"], report["state"])
            inbox.restore(reviewed, "undo-reviewed", base_position=2,
                          request={"baseRevision": 2, "targetPosition": 1, "reason": "Reopen the reviewed draft."})
            self.assertEqual(inbox.verify_inspection(reviewed, None, report)["position"], 2)
            self.assertEqual(loop.apply_inspection(reviewed, "draft-five", report, inspection_sha256=digest), receipt)
            self.assertEqual(inbox.snapshot(reviewed)["reconciliation_position"], 3)
            inbox.replay(reviewed, "redo-reviewed", base_position=3, journal_position=1, base_revision=3)
            exported = root / "reviewed.jsonld"
            with redirect_stdout(io.StringIO()):
                self.assertEqual(provenance.main(["--db", str(reviewed), "--dataset-id", "standards-review",
                                                  "--include-inspections", "--omit-payloads", "--output", str(exported)]), 0)
            graph = Graph().parse(exported, format="json-ld")
            rows = graph.query("""
                SELECT ?position ?hash ?reopened ?original WHERE {
                  ?snapshot prov:wasGeneratedBy ?activity ; d:reconciliationPosition ?position .
                  ?activity d:reconciliationPosition ?position ; d:eventKind ?kind .
                  OPTIONAL { ?activity d:inspectionSha256 ?hash . }
                  OPTIONAL { ?activity d:sourcesReopened/d:sourceId ?reopened . }
                  OPTIONAL { ?activity d:replayOf/d:reconciliationPosition ?original . }
                } ORDER BY ?position
            """, initNs={"d": Namespace(provenance.CONTEXT["doozer"]), "prov": Namespace(provenance.CONTEXT["prov"])})
            self.assertEqual([tuple(value.toPython() if value is not None else None for value in row) for row in rows],
                             [(1, None, None, None), (2, digest, None, None),
                              (3, None, "draft-05", None), (4, None, None, 2)])
            receipts = []
            for _ in range(2):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(inbox.main(["--db", str(later), *args]), 0)
                receipts.append(json.loads(output.getvalue()))
            self.assertEqual(*receipts)
            self.assertEqual(inbox.snapshot(later)["state"], report["state"])
            committed_bytes = later.read_bytes()
            comparison = loop.compare_readers("checkpoint-02", earlier, "checkpoint-06", later, "draft")
            self.assertEqual(comparison["gained_hit_ids"], ["draft-five-introduction"])
            self.assertEqual(comparison["lost_hit_ids"], [])
            self.assertEqual([hit["claim"]["id"] for hit in comparison["before"]["hits"]], ["draft-four-field"])
            self.assertNotIn("draft-05", comparison["after"]["pending"])
            old_scope = comparison["before"]["hits"][0]["claim"]["scope"]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(loop.main([*comparison_args[:-2], "--scope", old_scope]), 0)
            scoped = json.loads(output.getvalue())
            self.assertEqual(scoped["before"]["claims"], scoped["after"]["claims"])
            self.assertEqual(scoped["added_claim_ids"], [])
            self.assertEqual(scoped["removed_claim_ids"], [])
            scoped = loop.compare_readers("checkpoint-02", earlier, "checkpoint-06", later, scope=new_scope)
            self.assertEqual(scoped["before"]["claims"], [])
            self.assertEqual(scoped["added_claim_ids"], ["draft-five-introduction"])
            scoped_search = loop.compare_readers("checkpoint-02", earlier, "checkpoint-06", later, "draft", scope=old_scope)
            self.assertEqual(scoped_search["gained_hit_ids"], [])
            self.assertEqual(later.read_bytes(), committed_bytes)
            self.assertEqual(earlier.read_bytes(), physical)
            inbox.restore(later, "undo-draft-five", base_position=2,
                          request={"baseRevision": 2, "targetPosition": 1, "reason": "Reopen draft 05 for local review."})
            self.assertEqual(inbox.show_source(later, "draft-05")["status"], "pending")
            restored_bytes = later.read_bytes()
            verify_args = ["--db", str(later), "verify-patch-request", "--kind", "commit",
                           "--operation-id", "draft-five", "--request", str(request_file)]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(inbox.main(verify_args), 0)
            self.assertEqual(json.loads(output.getvalue()), {"status": "matches-recorded-patch-request", "kind": "commit",
                                                            "operation_id": "draft-five", "position": 2, "revision": 2})
            edited = copy.deepcopy(report["durable_request"])
            edited["patch"]["rationale"] = "Edited after commit."
            request_file.write_text(json.dumps(edited))
            with redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit) as failure:
                inbox.main(verify_args)
            self.assertEqual(failure.exception.code, 1)
            self.assertNotIn(edited["patch"]["rationale"], error.getvalue())
            self.assertEqual(later.read_bytes(), restored_bytes)

    def test_verified_backup_preserves_standard_excerpt_evidence_through_recovery(self):
        expected = self.applied["state"]
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            db = Path(directory) / "standards.sqlite"
            copy_path = db.with_name("standards-backup.sqlite")
            for source_id, source in expected["received"].items():
                inbox.receive(db, source_id, source)
            entry, = expected["journal"]
            inbox.commit(db, "draft-four", base_position=0, **{k: entry[k] for k in ("patch", "batch", "analysis", "route")})
            self.assertEqual(inbox.snapshot(db)["state"], expected)
            physical = db.read_bytes()
            report = inbox.check_inbox(db)
            saved = inbox.backup(db, copy_path, expected_report=report, audit_journal=True)
            self.assertEqual(saved["positions"], {"reconciliation": 1, "intake": 31})
            self.assertEqual(saved["journal_audit"], "rebuilt-in-memory")
            self.assertEqual(inbox.check_inbox(copy_path, expected_report=report), report)

            source = inbox.show_source(copy_path, "draft-04")["record"]
            self.assertNotIn("text", source)
            self.assertEqual(source["excerpts"], expected["received"]["draft-04"]["excerpts"])
            self.assertEqual(source["origin"], expected["received"]["draft-04"]["origin"])
            self.assertIn("IETF Trust", source["origin"]["legalNotice"])
            trail = inbox.evidence(copy_path, "draft-four-field", locate_quotes=True)
            citation, = trail["citations"]
            self.assertEqual(citation["quote_locations"]["basis"], "recorded-source-bytes")
            match, = citation["quote_locations"]["matches"]
            excerpt, = [row for row in source["excerpts"] if row["startByte"] <= match["startByte"] < match["endByte"] <= row["endByte"]]
            offset = excerpt["startByte"]
            self.assertEqual(excerpt["text"].encode()[match["startByte"] - offset:match["endByte"] - offset],
                             citation["quote"].encode())

            restored = inbox.restore(copy_path, "undo-draft-four", base_position=1,
                                     request={"baseRevision": 1, "targetPosition": 0, "reason": "Exercise backup recovery."})
            former = inbox.evidence(copy_path, "draft-four-field")
            self.assertEqual(former["status"], "historical-claim")
            self.assertEqual(former["citations"][0]["coverage"], "pending")
            self.assertEqual(inbox.pending(copy_path)["pending_count"], 31)
            inbox.replay(copy_path, "redo-draft-four", base_position=2, journal_position=0, base_revision=restored["revision"])
            replayed = inbox.evidence(copy_path, "draft-four-field", locate_quotes=True)
            self.assertEqual(replayed["claim"], trail["claim"])
            self.assertEqual(replayed["citations"], trail["citations"])
            self.assertEqual(inbox.check_inbox(copy_path, audit_journal=True)["positions"], {"reconciliation": 3, "intake": 31})
            self.assertEqual(db.read_bytes(), physical)

    def test_gap_spanning_or_changed_excerpt_is_never_accepted_as_source_prose(self):
        source = copy.deepcopy(self.first["protocol"]["frozen"]["before"]["received"]["draft-04"])
        quote = source["excerpts"][0]["text"][-80:] + "\n\n" + source["excerpts"][1]["text"][:80]
        self.assertIn(quote, source["text"])
        with self.assertRaises(ValueError):
            wb.check_evidence({"evidence": [{"source": "draft-04", "quote": quote}]}, {"draft-04": source}, canonical=True)
        source["excerpts"][0]["text"] += "changed"
        state = wb.new_state()
        with self.assertRaises(ValueError):
            wb.receive(state, "draft-04", source)
        self.assertFalse(state["received"])
        candidate = proposal(self.first, evidence=[{"source": "draft-04", "quote": quote}])
        self.assertEqual(inspect(self.first, candidate)["status"], "rejected-not-applied")

    def test_repeated_intake_future_cutoff_and_wrong_source_cannot_change_state(self):
        original = copy.deepcopy(self.applied["state"])
        a = loop.prepare("checkpoint-02", state=original)
        b = loop.prepare("checkpoint-02", state=original)
        self.assertEqual(a, b)
        self.assertEqual(a["protocol"]["frozen"]["before"], original)
        self.assertEqual(a["protocol"]["frozen"]["batch"], ["rfc7807"])
        for checkpoint, source in (("checkpoint-01", None), ("checkpoint-05", "draft-05"), ("checkpoint-02", "draft-04")):
            with self.assertRaises(ValueError):
                loop.prepare(checkpoint, state=original, source_id=source)
        self.assertEqual(original, self.applied["state"])

    def test_full_protection_and_byte_bound_failure_never_truncates_or_processes(self):
        original_export = wb.export_cue
        state = copy.deepcopy(self.applied["state"])
        def tiny(paths):
            value = original_export(paths)
            if "standardsMaintenance" in value:
                value["standardsMaintenance"]["maxPromptBytes"] = 1
            return value
        with patch.object(wb, "export_cue", side_effect=tiny), self.assertRaisesRegex(ValueError, "no source/claim truncation"):
            loop.prepare("checkpoint-06", state=state, source_id="draft-05")
        self.assertEqual(state, self.applied["state"])
        frozen = self.first["protocol"]["frozen"]
        self.assertLessEqual(len(json.dumps(frozen["messages"]).encode()), 131072)
        self.assertEqual(set(frozen["shown_sources"]), {"draft-04"})

    def test_source_free_noop_has_no_fake_intake_revision_or_recovery_claim(self):
        state = self.applied["state"]
        prepared = loop.prepare("checkpoint-02", state=state, maintenance=True)
        candidate = {"baseRevision": state["revision"], "operations": [], "accounting": {}, "rationale": "Authored no-op test, not a usefulness verdict."}
        result = inspect(prepared, candidate)
        self.assertEqual(result["status"], "no-op-in-isolated-copy")
        self.assertEqual(result["state"], state)
        self.assertEqual(result["recovery"]["status"], "not-exercised-no-change")
        self.assertEqual(prepared["protocol"]["frozen"]["batch"], [])
        with self.assertRaises(ValueError):
            loop.prepare("checkpoint-01", maintenance=True)

    def dependent(self):
        prepared = loop.prepare("checkpoint-02", state=self.applied["state"], source_id="draft-03")
        candidate = {"baseRevision": 1, "operations": [], "rationale": "Mechanical dependency-counter exercise; not a semantic dependency pass.",
                     "accounting": {"draft-03": {"mode": "dependent-no-op", "claims": ["draft-four-field"], "reason": "Authored accounting fixture.",
                                                 "basis": [{"source": "draft-04", "quote": "4.  The Problem HTTP Field"}]}}}
        return inspect(prepared, candidate)

    def test_processing_only_noop_exercises_recovery_without_claiming_semantic_change(self):
        result = self.dependent()
        self.assertEqual(result["status"], "processing-only-in-isolated-copy")
        self.assertEqual(result["state"]["revision"], 1)
        self.assertEqual(result["state"]["claims"], self.applied["state"]["claims"])
        self.assertEqual(result["state"]["processed"], ["draft-03", "draft-04"])
        self.assertEqual(result["recovery"]["status"], "exercised")
        self.assertEqual(result["recovery"]["restored"]["processed"], 1)

    def test_cannot_cite_processed_but_untransmitted_material(self):
        prepared = loop.prepare("checkpoint-02", state=self.dependent()["state"], source_id="rfc7807")
        self.assertNotIn("draft-03", prepared["protocol"]["frozen"]["shown_sources"])
        candidate = proposal(prepared, claim_id="hidden-source", evidence=[{"source": "rfc7807", "quote": "1.  Introduction"},
                                                                          {"source": "draft-03", "quote": "1.  Introduction"}])
        self.assertEqual(inspect(prepared, candidate)["status"], "rejected-not-applied")

    def test_private_full_context_approvals_and_pending_sources_do_not_leak(self):
        prepared = loop.prepare("checkpoint-06", state=self.applied["state"], source_id="draft-05")
        frozen = prepared["protocol"]["frozen"]
        self.assertEqual(loop.model_messages(prepared), frozen["messages"])
        detached = loop.model_messages(prepared)
        detached[0]["content"] = "caller mutation"
        self.assertNotEqual(detached, frozen["messages"])
        messages = json.dumps(frozen["messages"])
        self.assertNotIn("rfc9457", messages)
        self.assertNotIn("yes, seems pretty good", messages)
        for meaning in frozen["evaluation"]["original_full_context_approval"]["reviewed_meanings"].values():
            self.assertNotIn(meaning, messages)
        self.assertIn("not this partial working view", frozen["evaluation"]["boundary"])
        self.assertEqual(frozen["plan"]["plannedCalls"], 0)
        self.assertIsNone(frozen["plan"]["model"])
        self.assertIsNone(frozen["plan"]["provider"])

    def test_rejected_duplicate_nonfinite_stale_and_oversized_proposals_preserve_bytes(self):
        values = [b'{"baseRevision":0,"baseRevision":1}', b'{"x": NaN}', b'{"x": 1e999}']
        for raw in values:
            result = loop.inspect_proposal(self.first, raw)
            self.assertEqual(result["status"], "invalid-json-not-applied")
            self.assertEqual(result["state"], self.first["protocol"]["frozen"]["before"])
        candidate = proposal(self.first)
        candidate["baseRevision"] = 99
        self.assertEqual(inspect(self.first, candidate)["status"], "rejected-not-applied")
        result = loop.inspect_proposal(self.first, b"x" * (1048576 + 1))
        self.assertEqual(result["status"], "oversized-not-applied")
        self.assertFalse(result["input"]["complete"])
        changed = copy.deepcopy(self.first)
        changed["protocol"]["frozen"]["before"]["revision"] = 1
        with self.assertRaises(ValueError):
            loop.inspect_proposal(changed, b"{}")

    def test_reference_complete_false_prose_still_passes_mechanics_not_semantics(self):
        result = inspect(self.first, proposal(self.first, text="All HTTP headers are now forbidden."))
        self.assertEqual(result["status"], "applied-in-isolated-copy")
        self.assertEqual(result["recovery"]["status"], "exercised")
        self.assertFalse(result["canonical_acceptance"])
        self.assertEqual(result["semantic_judgment"], "pending-human-review")

    def test_offline_cli_saved_response_and_context_flags(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            path, raw, output = [Path(directory) / name for name in ("prepared.json", "patch.json", "inspection.json")]
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                self.assertEqual(loop.main(["--checkpoint", "checkpoint-02", "--source-id", "draft-04", "--output", str(path)]), 0)
                saved = json.loads(path.read_text())
                raw.write_text(json.dumps(proposal(saved)))
                self.assertEqual(loop.main(["--prepared", str(path), "--proposal", str(raw), "--output", str(output)]), 0)
            self.assertEqual(json.loads(output.read_text())["status"], "applied-in-isolated-copy")
            graph_path = Path(directory) / "view.jsonld"
            self.assertEqual(provenance.main(["--input", str(output), "--dataset-id", "public-cli-test",
                                              "--projection-title", loop.TITLE, "--output", str(graph_path)]), 0)
            self.assertTrue(any("# HTTP problem details" in n.get("prov:value", "")
                                for n in json.loads(graph_path.read_text())["@graph"]))
            with self.assertRaises(ValueError):
                loop.main(["--checkpoint", "checkpoint-02", "--output", str(output)])
            with self.assertRaises(SystemExit):
                loop.main(["--prepared", str(path), "--proposal", str(raw), "--checkpoint", "checkpoint-01", "--output", "not-written"])
