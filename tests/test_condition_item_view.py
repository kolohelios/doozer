from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import condition_item_view as reader
from test_condition_transfer import block, cases


def packet(*, audiences=("visitor",), **documents):
    inputs = {"audiences": list(audiences), "routes": ["basket", "usher", "tray", "steward"],
              "sources": {key: text for key, (text, _) in documents.items()}}
    proposed = {"sources": {key: {"disposition": "rules", "rules": rules} for key, (_, rules) in documents.items()}}
    return inputs, json.dumps(proposed).encode()


def view(packet_args, item, minutes=24, *, audience="visitor"):
    return reader.read("badges", *packet_args, audience=audience, item=item, minutes=minutes)


def staff_permit():
    text, rules = block("permit", "tray", "steward", 19)
    return text.replace("visitor", "staff"), [{**rule, "audience": "staff"} for rule in rules]


class ConditionItemViewTests(unittest.TestCase):
    def test_frozen_false_conflict_resolves_only_with_an_explicit_item(self):
        _, document, rules, minutes, expected, _ = next(case for case in cases() if case[0] == "permit-query-with-token-block")
        args = packet(notice=(document, rules))
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            self.assertEqual(view(args, None)["status"], "item-required")
            self.assertEqual(view(args, None)["available_items"], ["permit", "token"])
            self.assertIsNone(view(args, None)["candidate_route"])
            permit = view(args, "permit", minutes)
            self.assertEqual((permit["status"], permit["candidate_route"]), expected)
            self.assertEqual(view(args, "token", minutes)["candidate_route"], "tray")
            self.assertEqual(view(args, "receipt", minutes)["status"], "not-established-in-extraction")
        cite, = permit["rows"][0]["citations"]
        heading = cite["context_spans"]["audience-heading"]
        self.assertIn("visitor permits", heading["quote"])
        self.assertEqual(document.encode()[heading["startByte"]:heading["endByte"]], heading["quote"].encode())
        late = view(args, "permit", 23)
        self.assertEqual(late["candidate_route"], "usher")
        self.assertEqual({(r["effect"], r["route"]) for r in late["rows"]}, {("use", "usher"), ("do-not-use", "basket")})

    def test_conflicting_routes_for_the_same_item_stay_visible(self):
        args = packet(sign=block("permit", "basket", "usher", 23), guide=block("permit", "tray", "steward", 23),
                      other=block("token", "tray", "steward", 17))
        result = view(args, "permit")
        self.assertEqual((result["status"], result["candidate_route"]), ("contested", None))
        self.assertEqual({r["route"]: {c["source"] for c in r["citations"]} for r in result["rows"]},
                         {"basket": {"sign"}, "tray": {"guide"}})

    def test_token_only_source_does_not_block_permit_but_stays_unresolved_for_tokens(self):
        permit = block("permit", "basket", "usher", 23)
        tokens, proposals = block("token", "tray", "steward", 17)
        # Deliberately misleading source ID; prove scope from the document.
        args = packet(sign=permit, **{"permit-guide": (tokens, proposals[1:])})
        result = view(args, "permit")
        self.assertEqual((result["status"], result["candidate_route"]), ("candidate-guidance", "basket"))
        self.assertEqual(result["unresolved_sources"], [])
        heading, = result["disjoint_unresolved_sources"]["permit-guide"]
        self.assertEqual(heading["item"], "token")
        self.assertEqual(tokens.encode()[heading["startByte"]:heading["endByte"]], heading["quote"].encode())
        self.assertEqual(view(args, None)["unresolved_sources"], ["permit-guide"])
        result = view(args, "token")
        self.assertEqual((result["status"], result["candidate_route"]), ("unresolved-interpretation", None))
        self.assertEqual(result["unresolved_sources"], ["permit-guide"])
        self.assertEqual(result["disjoint_unresolved_sources"], {})

    def test_unresolved_sources_are_disjoint_only_when_no_heading_matches_both_labels(self):
        permit = block("permit", "basket", "usher", 23)
        staff, staff_rules = staff_permit()
        tokens, token_rules = block("token", "tray", "steward", 17)
        mixed = f"{staff} {tokens}"
        args = packet(audiences=("visitor", "staff"), sign=permit, mixed=(mixed, [staff_rules[1], token_rules[1]]))
        result = view(args, "permit")
        self.assertEqual((result["status"], result["candidate_route"]), ("candidate-guidance", "basket"))
        self.assertEqual(result["unresolved_sources"], [])
        headings = result["disjoint_unresolved_sources"]["mixed"]
        self.assertEqual([(h["audience"], h["item"]) for h in headings], [("staff", "permit"), ("visitor", "token")])
        for heading in headings:
            self.assertEqual(mixed.encode()[heading["startByte"]:heading["endByte"]], heading["quote"].encode())
        for audience, item in (("staff", "permit"), ("visitor", "token")):
            with self.subTest(audience=audience, item=item):
                result = view(args, item, audience=audience)
                self.assertEqual((result["status"], result["candidate_route"]), ("unresolved-interpretation", None))
                self.assertEqual(result["unresolved_sources"], ["mixed"])
                self.assertEqual(result["disjoint_unresolved_sources"], {})

    def test_relevant_or_unrecognized_tail_prevents_exclusion(self):
        permit, permit_rules = block("permit", "basket", "usher", 23)
        tokens, token_rules = block("token", "tray", "steward", 17)
        # The model proposes only the token rules, but the whole document matters.
        for tail in (permit, "Permits are subject to the same instructions."):
            with self.subTest(tail=tail):
                args = packet(sign=(permit, permit_rules), tokens=(f"{tokens} {tail}", token_rules))
                result = view(args, "permit")
                self.assertEqual((result["status"], result["candidate_route"]), ("unresolved-interpretation", None))
                self.assertEqual(result["unresolved_sources"], ["tokens"])
                self.assertEqual(result["disjoint_unresolved_sources"], {})

    def test_omitted_late_prohibition_only_blocks_applicable_minutes(self):
        _, document, rules, _, _, _ = next(row for row in cases() if row[0] == "new-cutoff-exact")
        args = packet(notice=(document, rules[:-1]))
        result = view(args, "permit", 24)
        self.assertEqual((result["status"], result["candidate_route"]), ("candidate-guidance", "basket"))
        self.assertEqual(result["unresolved_sources"], [])
        self.assertNotIn("overlapping_omitted_rules", result)
        notice, = result["nonapplicable_omitted_rules"]["notice"]
        self.assertEqual((notice["reason"], notice["first"], notice["last"]), ("outside-window", 0, 23))
        for span in (notice["rule"], notice["heading"], *notice["context_spans"].values()):
            self.assertEqual(document.encode()[span["startByte"]:span["endByte"]], span["quote"].encode())
        self.assertIn("during that stretch", notice["rule"]["quote"])
        self.assertIn("23-minute mark", notice["context_spans"]["window-antecedent"]["quote"])
        for minute in (23, 0):
            with self.subTest(minute=minute):
                result = view(args, "permit", minute)
                self.assertEqual((result["status"], result["candidate_route"]), ("unresolved-interpretation", None))
                self.assertEqual(result["unresolved_sources"], ["notice"])
                self.assertEqual(result["nonapplicable_omitted_rules"], {})
                omitted, = result["overlapping_omitted_rules"]["notice"]
                self.assertEqual(omitted, {**notice, "reason": "overlaps-window"})
                self.assertFalse(any(row["effect"] == "do-not-use" for row in result["rows"]))

    def test_all_omissions_must_be_disjoint_and_other_diagnostics_keep_the_hold(self):
        document, rules = block("permit", "basket", "usher", 23)
        tokens, token_rules = block("token", "tray", "steward", 17)
        result = view(packet(notice=(f"{document} {tokens}", rules[:1])), "permit")
        self.assertEqual(result["candidate_route"], "basket")
        self.assertEqual([r["reason"] for r in result["nonapplicable_omitted_rules"]["notice"]],
                         ["outside-window", "different-scope", "different-scope"])
        valid = block("permit", "basket", "usher", 31)
        incomplete = packet(sign=valid, notice=(document, rules[1:]))
        result = view(incomplete, "permit", 24)
        self.assertEqual((result["status"], result["candidate_route"]), ("unresolved-interpretation", None))
        wrong_late = {**rules[1], "comparisons": [{**rules[1]["comparisons"][0], "minutes": 22}]}
        result = view(packet(notice=(document, [rules[0], wrong_late])), "permit", 24)
        self.assertEqual((result["status"], result["candidate_route"]), ("unresolved-interpretation", None))
        self.assertEqual(result["nonapplicable_omitted_rules"], {})
        self.assertNotIn("overlapping_omitted_rules", result)

    def test_timeline_partitions_inclusive_minutes_and_inspects_once(self):
        _, document, rules, _, _, _ = next(row for row in cases() if row[0] == "new-cutoff-exact")
        args = packet(notice=(document, rules[:-1]), other=block("token", "tray", "steward", 17))
        with patch.object(reader.compiler, "inspect", wraps=reader.compiler.inspect) as inspect:
            timeline = reader.timeline("badges", *args, audience="visitor", item="permit", first=0, last=30)
        inspect.assert_called_once()
        segments = timeline["segments"]
        self.assertEqual([(s["first"], s["last"], s["view"]["status"]) for s in segments],
                         [(0, 23, "unresolved-interpretation"), (24, 30, "candidate-guidance")])
        for segment in segments:
            for minute in (segment["first"], segment["last"]):
                self.assertEqual(segment["view"], view(args, "permit", minute))
        self.assertIn("notice", segments[1]["view"]["nonapplicable_omitted_rules"])
        narrowed = reader.timeline("badges", *args, audience="visitor", item="permit", first=23, last=23)
        self.assertEqual(narrowed["segments"], [{"first": 23, "last": 23, "view": view(args, "permit", 23)}])
        for lo, hi in ((0, True), (2, 1), (-1, 3), (0, 1441)):
            with self.assertRaises(ValueError):
                reader.timeline("badges", *args, audience="visitor", item="permit", first=lo, last=hi)
        self.assertEqual(reader.timeline("badges", *args, audience="visitor")["segments"], [])
        rejected = reader.timeline("badges", args[0], b"{}", audience="visitor", item="permit")
        self.assertEqual((rejected["status"], rejected["segments"]), ("rejected-extraction", []))

    def test_timeline_comparison_distinguishes_guidance_and_coverage_changes(self):
        _, document, rules, _, _, _ = next(row for row in cases() if row[0] == "new-cutoff-exact")
        inputs, before = packet(notice=(document, rules[:-1]))
        _, after = packet(notice=(document, rules))
        query = {"audience": "visitor", "item": "permit", "first": 0, "last": 30}
        with patch.object(reader.compiler, "inspect", wraps=reader.compiler.inspect) as inspect:
            result = reader.compare_timelines("badges", inputs, before, after, **query)
        self.assertEqual(inspect.call_count, 2)
        self.assertEqual(result["status"], "changed")
        early, late = result["changes"]
        self.assertEqual((early["first"], early["last"]), (0, 23))
        self.assertEqual(early["kinds"], ["outcome", "applicable-rules", "citations", "coverage"])
        self.assertEqual(early["before"]["status"], "unresolved-interpretation")
        self.assertEqual(early["after"]["candidate_route"], "usher")
        self.assertEqual((late["first"], late["last"], late["kinds"]), (24, 30, ["coverage"]))
        self.assertEqual(late["before"]["candidate_route"], late["after"]["candidate_route"])
        for change in result["changes"]:
            for minute in (change["first"], change["last"]):
                self.assertEqual(change["before"], view((inputs, before), "permit", minute))
                self.assertEqual(change["after"], view((inputs, after), "permit", minute))

    def test_timeline_comparison_can_report_a_citation_only_change(self):
        document, rules = block("permit", "basket", "usher", 23)
        inputs, before = packet(notice=(document, rules))
        expanded = {**rules[0], "quote": document}
        _, after = packet(notice=(document, [expanded, rules[1]]))
        query = {"audience": "visitor", "item": "permit", "last": 30}
        result = reader.compare_timelines("badges", inputs, before, after, **query)
        change, = result["changes"]
        self.assertEqual((change["first"], change["last"], change["kinds"]), (24, 30, ["citations"]))
        self.assertEqual(change["before"]["candidate_route"], "basket")
        self.assertEqual(change["after"]["candidate_route"], "basket")
        unchanged = reader.compare_timelines("badges", inputs, before, before, **query)
        self.assertEqual((unchanged["status"], unchanged["changes"]), ("unchanged", []))

    def test_revised_cutoff_changes_outcome_only_in_the_shifted_window(self):
        before, proposal = packet(notice=block("permit", "basket", "usher", 23))
        after, revised = packet(notice=block("permit", "basket", "usher", 26))
        query = {"audience": "visitor", "item": "permit", "last": 30}
        result = reader.compare_source_revisions("badges", before, proposal, after, revised, **query)
        self.assertEqual(result["status"], "changed")
        self.assertEqual(result["changed_sources"], ["notice"])
        self.assertNotEqual(result["source_sha256"]["before"], result["source_sha256"]["after"])
        self.assertEqual([(row["first"], row["last"]) for row in result["changes"]], [(0, 23), (24, 26), (27, 30)])
        early, shifted, late = result["changes"]
        self.assertEqual((early["kinds"], late["kinds"]), (["citations"], ["citations"]))
        self.assertEqual((shifted["before"]["candidate_route"], shifted["after"]["candidate_route"]), ("basket", "usher"))
        self.assertIn("outcome", shifted["kinds"])
        for change in result["changes"]:
            for side, inputs in (("before", before), ("after", after)):
                text = inputs["sources"]["notice"].encode()
                cite, = change[side]["rows"][0]["citations"]
                self.assertEqual(text[cite["startByte"]:cite["endByte"]], cite["quote"].encode())
                self.assertEqual(result["source_sha256"][side]["notice"], reader.sha256(text).hexdigest())
        stale = reader.compare_source_revisions("badges", before, proposal, after, proposal, **query)
        self.assertEqual((stale["status"], stale["changes"]), ("comparison-unavailable", []))
        self.assertEqual(stale["unavailable"]["after"]["status"], "rejected-extraction")
        with self.assertRaisesRegex(ValueError, "same audience and route labels"):
            reader.compare_source_revisions("badges", before, proposal, {**after, "audiences": []}, revised, **query)

    def test_compare_cli_tracks_changed_documents_even_when_the_view_is_identical(self):
        trial = reader.trial
        archive = trial.DIR / "results/condition-compilation-pair.json"
        response = json.loads(archive.read_text())["cases"]["badges"]["response_content"]
        sources = trial.checkpoint("badges")["sources"]
        revised = {**sources, "leaflet": sources["leaflet"] + "\n"}
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as output:
            proposal, documents = (Path(directory) / name for name in ("proposal.json", "documents.json"))
            proposal.write_text(response)
            documents.write_text(json.dumps(revised))
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                self.assertEqual(reader.main(["--audience", "visitor", "--item", "badge", "--last", "35",
                                              "--compare-proposal", str(proposal), "--compare-sources", str(documents)]), 0)
            self.assertEqual(proposal.read_text(), response)
            self.assertEqual(json.loads(documents.read_text()), revised)
        result = json.loads(output.getvalue())
        self.assertEqual((result["status"], result["changes"]), ("unchanged", []))
        self.assertEqual(result["changed_sources"], ["leaflet"])
        before, after = (result["source_sha256"][side] for side in ("before", "after"))
        self.assertEqual(before["placard"], after["placard"])
        self.assertNotEqual(before["leaflet"], after["leaflet"])

    def test_binding_detects_source_and_proposal_drift_before_comparison(self):
        trial = reader.trial
        archive = trial.DIR / "results/condition-compilation-pair.json"
        response = json.loads(archive.read_text())["cases"]["badges"]["response_content"]
        sources = trial.checkpoint("badges")["sources"]
        with TemporaryDirectory() as directory:
            proposal, documents, manifest = (Path(directory) / name for name in ("proposal.json", "documents.json", "binding.json"))
            proposal.write_text(response)
            base = ["--audience", "visitor", "--item", "badge", "--last", "35", "--compare-proposal", str(proposal)]

            def run(*args):
                with redirect_stdout(io.StringIO()) as output:
                    status = reader.main([*base, *args])
                return status, json.loads(output.getvalue())

            status, binding = run("--emit-proposal-binding")
            self.assertEqual(status, 0)
            self.assertEqual(binding["proposal_sha256"], reader.sha256(response.encode()).hexdigest())
            manifest.write_text(json.dumps(binding))
            option = ("--proposal-binding", str(manifest))
            status, result = run(*option)
            self.assertEqual((status, result["status"], result["proposal_binding"]), (0, "unchanged", "matched"))
            # Quotes and views still match after touching bytes outside the cited text.
            documents.write_text(json.dumps({**sources, "leaflet": sources["leaflet"] + "\n"}))
            revision = ("--compare-sources", str(documents))
            self.assertEqual(run(*revision)[1]["status"], "unchanged")
            with patch.object(reader, "compare_source_revisions", side_effect=AssertionError("stale input reached comparison")):
                status, result = run(*option, *revision)
            self.assertEqual((status, result["status"], result["changes"]), (2, "comparison-unavailable", []))
            self.assertEqual(result["unavailable"]["after"]["status"], "proposal-binding-mismatch")
            proposal.write_text(response + "\n")
            self.assertEqual(run(*option)[0], 2)
            self.assertEqual(json.loads(manifest.read_text()), binding)

    def test_comparison_receipt_detects_common_view_drift_even_when_diff_stays_empty(self):
        value, proposal = packet(notice=block("permit", "basket", "usher", 23))
        query = {"audience": "visitor", "item": "permit", "last": 30}
        args = ("badges", value, proposal, value, proposal)
        receipt = reader.comparison_receipt(*args, **query)
        verified = reader.comparison_receipt(*args, **query, expected=receipt)
        self.assertEqual((verified["status"], verified["comparison_receipt"]), ("unchanged", "matched"))
        with patch.object(reader, "timeline", side_effect=AssertionError("mismatched inputs reached reader")):
            for changed_args, changed_query in ((args, {**query, "last": 31}),
                                                ((*args[:-1], proposal + b"\n"), query),
                                                ((args[0], {**value, "sources": {"notice": value["sources"]["notice"] + "\n"}},
                                                  *args[2:]), query)):
                result = reader.comparison_receipt(*changed_args, **changed_query, expected=receipt)
                self.assertEqual((result["status"], result["reason"], result["changes"]),
                                 ("comparison-unavailable", "receipt-input-mismatch", []))

        original = reader.timeline

        def drifted(*args, **kwargs):
            view = original(*args, **kwargs)
            for segment in view["segments"]:
                segment["view"]["candidate_route"] = None
            return view

        with patch.object(reader, "timeline", side_effect=drifted):
            self.assertEqual(reader.compare_timelines("badges", value, proposal, proposal, **query)["status"], "unchanged")
            result = reader.comparison_receipt(*args, **query, expected=receipt)
        self.assertEqual((result["status"], result["reason"], result["changes"]),
                         ("comparison-unavailable", "receipt-view-mismatch", []))

    def test_comparison_receipt_cli_round_trip_and_rejects_unavailable_view(self):
        trial = reader.trial
        archive = trial.DIR / "results/condition-compilation-pair.json"
        response = json.loads(archive.read_text())["cases"]["badges"]["response_content"]
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            proposal = Path(directory) / "proposal.json"
            proposal.write_text(response)
            args = ["--audience", "visitor", "--item", "badge", "--last", "35", "--compare-proposal", str(proposal)]
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(reader.main([*args, "--emit-comparison-receipt"]), 0)
            receipt = Path(directory) / "receipt.json"
            receipt.write_text(output.getvalue())
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(reader.main([*args, "--comparison-receipt", str(receipt)]), 0)
            self.assertEqual(json.loads(output.getvalue())["comparison_receipt"], "matched")
            proposal.write_text("{}")
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(reader.main([*args, "--emit-comparison-receipt"]), 2)
            result = json.loads(output.getvalue())
            self.assertEqual(result["status"], "comparison-unavailable")
            self.assertNotIn("view_sha256", result)

    def test_binding_rejects_unlocatable_quotes_and_includes_exact_labels(self):
        inputs, proposal = packet(notice=block("permit", "basket", "usher", 23))
        binding = reader.bind_proposal("badges", inputs, proposal)
        extra = reader.bind_proposal("badges", {**inputs, "audiences": ["visitor", "staff"]}, proposal)
        self.assertNotEqual(binding["labels_sha256"], extra["labels_sha256"])
        new, _ = packet(notice=block("permit", "basket", "usher", 26))
        with self.assertRaisesRegex(ValueError, "cannot bind rejected extraction"):
            reader.bind_proposal("badges", new, proposal)

    def test_compare_cli_reports_rejection_without_a_fabricated_after_view(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as output:
            proposal = Path(directory) / "candidate.json"
            proposal.write_text("{}")
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                self.assertEqual(reader.main(["--audience", "visitor", "--item", "badge", "--last", "35",
                                              "--compare-proposal", str(proposal)]), 2)
            self.assertEqual(proposal.read_text(), "{}")
        result = json.loads(output.getvalue())
        self.assertEqual((result["status"], result["changes"]), ("comparison-unavailable", []))
        self.assertEqual(result["unavailable"]["after"]["status"], "rejected-extraction")
        self.assertNotIn("before", result["unavailable"])

    def test_adjacent_conflicts_with_different_citations_do_not_merge(self):
        args = packet(sign=block("permit", "basket", "usher", 23),
                      guide=block("permit", "usher", "basket", 23),
                      card=block("permit", "basket", "usher", 17))
        timeline = reader.timeline("badges", *args, audience="visitor", item="permit")
        segments = timeline["segments"]
        self.assertEqual([(s["first"], s["last"]) for s in segments], [(0, 17), (18, 23), (24, 1440)])
        for segment in segments:
            result = segment["view"]
            self.assertEqual((result["status"], result["candidate_route"]), ("contested", None))
            self.assertEqual({r["route"] for r in result["rows"]}, {"basket", "usher"})
            self.assertEqual(result, view(args, "permit", segment["first"]))
        self.assertNotEqual(segments[0]["view"]["rows"], segments[1]["view"]["rows"])

    def test_inline_item_is_bound_to_the_same_verified_sentence(self):
        badge = "Visitors can use the badge tray if closing is still at least 19 whole minutes away."
        generic = "Visitors should use the tray at least 18 minutes before closing."
        rules = [
            {"audience": "visitor", "route": "tray", "effect": "use", "quote": badge,
             "comparisons": [{"operator": "ge", "minutes": 19, "phrase": "at least 19 whole minutes away"}]},
            {"audience": "visitor", "route": "tray", "effect": "use", "quote": f"{badge} {generic}",
             "comparisons": [{"operator": "ge", "minutes": 18, "phrase": "at least 18 minutes before closing"}]},
        ]
        result = view(packet(notice=(f"{badge} {generic}", rules)), "badge", 20)
        self.assertEqual((result["status"], result["candidate_route"]), ("unresolved-interpretation", None))
        self.assertEqual(result["unscoped_sources"], ["notice"])
        row, = result["rows"]
        self.assertEqual(row["first"], 19)
        self.assertEqual(view(packet(notice=(badge, rules[:1])), "permit")["status"], "not-established-in-extraction")
        for text in (badge.replace("can use", "cannot use"), f"{badge} This is withdrawn."):
            with self.subTest(text=text):
                candidate = {**rules[0], "quote": text}
                result = view(packet(notice=(text, [candidate])), "badge")
                self.assertEqual((result["status"], result["rows"]), ("unresolved-interpretation", []))

    def test_saved_badge_timeline_cli_is_offline(self):
        with redirect_stdout(io.StringIO()) as output, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            self.assertEqual(reader.main(["--audience", "visitor", "--item", "badge", "--last", "35"]), 0)
        segments = json.loads(output.getvalue())["segments"]
        self.assertEqual([(s["first"], s["last"]) for s in segments], [(0, 30), (31, 35)])
        self.assertEqual([s["view"]["candidate_route"] for s in segments], ["host", "slot"])
        self.assertTrue(all(s["view"]["status"] == "candidate-guidance" and not s["view"]["unscoped_sources"] for s in segments))
        self.assertEqual({(r["effect"], r["route"]) for r in segments[0]["view"]["rows"]},
                         {("use", "host"), ("do-not-use", "slot")})
        slot, = segments[1]["view"]["rows"]
        self.assertEqual({cite["source"] for cite in slot["citations"]}, {"leaflet", "placard"})
        inline = next(cite for cite in slot["citations"] if cite["source"] == "placard")["context_spans"]["item-mention"]
        source = reader.trial.checkpoint("badges")["sources"]["placard"].encode()
        self.assertEqual(source[inline["startByte"]:inline["endByte"]], b"badge")
        self.assertEqual(inline["quote"], "badge")

    def test_unscoped_or_unresolved_source_withholds_instead_of_silently_disappearing(self):
        permit = block("permit", "basket", "usher", 23)
        text = "Visitors should use the tray more than 8 minutes before closing."
        rule = {"audience": "visitor", "route": "tray", "effect": "use", "quote": text,
                "comparisons": [{"operator": "gt", "minutes": 8, "phrase": "more than 8 minutes before closing"}]}
        args = packet(sign=permit, guide=(text, [rule]))
        result = view(args, "permit")
        self.assertEqual((result["status"], result["candidate_route"]), ("unresolved-interpretation", None))
        self.assertEqual(result["unscoped_sources"], ["guide"])
        self.assertEqual(result["unresolved_sources"], ["guide"])
        args = packet(sign=permit, token=(text + " This is withdrawn.", [rule]))
        result = view(args, "permit")
        self.assertEqual(result["status"], "unresolved-interpretation")
        self.assertEqual(result["unresolved_sources"], ["token"])
