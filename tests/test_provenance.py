import copy
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.compare import isomorphic

from scripts import provenance as prov, retry_maintenance, workbench as wb


P = Namespace(prov.CONTEXT["prov"])
D = Namespace(prov.CONTEXT["doozer"])


class ProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            cls.experiment = retry_maintenance.run()
        cls.state = cls.experiment["policies"]["maintained"]["state"]

    def export(self, state=None):
        return prov.project(self.state if state is None else state, dataset_id="synthetic-retry-development")

    def nodes(self, result, kind):
        return [n for n in result["@graph"] if n.get("doozer:representationKind") == kind]

    def test_inbox_export_matches_snapshot_without_refreshing_projection(self):
        from scripts import source_inbox as inbox
        from tests.test_source_inbox import SOURCE, reconciliation

        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            db = root / "inbox.sqlite"
            inbox.receive(db, "count-one", SOURCE)
            inbox.commit(db, "apply-one", **reconciliation())
            inbox.refresh_projection(db)
            inbox.restore(db, "undo-one", base_position=1,
                          request={"baseRevision": 1, "targetPosition": 0, "reason": "Return to pending."})
            before = db.read_bytes()
            cached = inbox.projection(db)
            self.assertEqual(cached["status"], "behind")
            artifact = root / "snapshot.json"
            artifact.write_text(json.dumps(inbox.snapshot(db)))
            outputs = []
            for option, source in (("--db", db), ("--input", artifact)):
                output = root / f"{option[2:]}.jsonld"
                with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                    self.assertEqual(prov.main([option, str(source), "--dataset-id", "synthetic-inbox", "--output", str(output)]), 0)
                outputs.append(output.read_bytes())
            self.assertEqual(outputs[0], outputs[1])
            graph = Graph().parse(data=outputs[0].decode(), format="json-ld")
            self.assertEqual(len(set(graph.subjects(RDF.type, P.Activity))), 2)
            self.assertEqual(inbox.projection(db), cached)
            self.assertEqual(db.read_bytes(), before)

    def test_omit_payloads_preserves_graph_identities_and_links(self):
        state = copy.deepcopy(self.experiment["recovery"]["state"])
        state["received"]["incident"]["attributedTo"] = {
            "id": "fixture-actor-canary", "label": "Fixture actor label canary", "basis": "Fixture attribution canary",
        }
        omitted = {"prov:value", "doozer:recordJSON", "doozer:reason", "doozer:recordedIdentity",
                   "doozer:label", "doozer:attributionBasis"}
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            artifact, output = root / "state.json", root / "metadata.jsonld"
            artifact.write_text(json.dumps({"state": state}))
            self.assertEqual(prov.main(["--input", str(artifact), "--output", str(output),
                                        "--dataset-id", "synthetic-retry-development", "--omit-payloads"]), 0)
            raw = output.read_text()
        complete = self.export(state)
        self.assertEqual({key for node in complete["@graph"] for key in node} & omitted, omitted)
        self.assertEqual(json.loads(raw)["@graph"], [
            {key: value for key, value in node.items() if key not in omitted} for node in complete["@graph"]
        ])
        self.assertNotIn("fixture-actor-canary", raw)
        self.assertNotIn("Stop.", raw)
        graph = Graph().parse(data=raw, format="json-ld")
        self.assertTrue(list(graph.subject_objects(P.wasQuotedFrom)))
        self.assertTrue(list(graph.subject_objects(D.claimRedirects)))
        self.assertTrue(list(graph.subject_objects(D.replayOf)))
        self.assertFalse(list(graph.subject_objects(P.value)))

    def test_processing_deltas_match_durable_no_op_restore_and_replay(self):
        from scripts import source_inbox as inbox
        from tests.test_source_inbox import SOURCE, reconciliation

        with TemporaryDirectory() as directory:
            db = Path(directory) / "inbox.sqlite"
            inbox.receive(db, "count-one", SOURCE)
            request = reconciliation()
            initial = inbox.commit(db, "apply-one", **request)
            inbox.receive(db, "echo", SOURCE)
            inbox.commit(db, "process-echo", base_position=1, batch=["echo"],
                         analysis=request["analysis"], route=request["route"],
                         patch={"baseRevision": initial["revision"], "operations": [], "rationale": "Record coverage.",
                                "accounting": {"echo": {"mode": "dependent-no-op", "claims": ["claim-count-one"],
                                                       "reason": "Repeated wording.",
                                                       "basis": [{"source": "count-one", "quote": SOURCE["text"]}]}}})
            restored = inbox.restore(db, "undo-echo", base_position=2,
                                     request={"baseRevision": initial["revision"], "targetPosition": 1,
                                              "reason": "Reopen the echo for processing."})
            inbox.replay(db, "redo-echo", base_position=3, journal_position=1, base_revision=restored["revision"])
            physical = db.read_bytes()
            state = inbox.snapshot(db)["state"]
            graph = Graph().parse(data=json.dumps(self.export(state)), format="json-ld")
            for position, processed, reopened in ((2, ["echo"], []), (3, [], ["echo"]), (4, ["echo"], [])):
                snapshot, = (node for node in graph.subjects(D.journalPosition, Literal(position))
                             if (node, RDF.type, P.Collection) in graph)
                activity = graph.value(snapshot, P.wasGeneratedBy)
                detail = inbox.explain(db, position)
                for predicate, expected, field in ((D.sourcesProcessed, processed, "processed"),
                                                   (D.sourcesReopened, reopened, "returned_to_pending")):
                    ids = sorted(str(graph.value(source, D.sourceId)) for source in graph.objects(activity, predicate))
                    self.assertEqual(ids, expected)
                    self.assertEqual(ids, detail[field])
                self.assertFalse(list(graph.objects(activity, D.activeClaimsAdded)))
                self.assertFalse(list(graph.objects(activity, D.activeClaimsRemoved)))
            self.assertEqual(inbox.activity(db)["positions"], (4, 2))
            self.assertEqual(db.read_bytes(), physical)

    def test_opt_in_inspection_hash_is_attached_only_to_original_commit(self):
        from scripts import source_inbox as inbox
        from tests.test_source_inbox import SOURCE, reconciliation

        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory)
            db = root / "inbox.sqlite"
            inbox.receive(db, "count-one", SOURCE)
            request = reconciliation()
            proposal = {key: request[key] for key in ("patch", "analysis", "route")}
            report = inbox.inspect_batch(db, inbox.prepare_batch(db, ["count-one"]), proposal)
            digest = report["inspection_sha256"]
            inbox.apply_batch(db, "apply-one", report, inspection_sha256=digest)
            inbox.restore(db, "undo-one", base_position=1,
                          request={"baseRevision": 1, "targetPosition": 0, "reason": "Return to pending."})
            inbox.replay(db, "redo-one", base_position=2, journal_position=0, base_revision=2)
            before = db.read_bytes()

            def export(name, *options):
                output = root / f"{name}.jsonld"
                self.assertEqual(prov.main(["--db", str(db), "--dataset-id", "inspection-fixture",
                                            "--output", str(output), *options]), 0)
                return Graph().parse(data=output.read_text(), format="json-ld")

            default = export("default")
            annotated = export("annotated", "--include-inspections")
            marks = list(annotated.subject_objects(D.inspectionSha256))
            self.assertEqual(len(marks), 1)
            commit, value = marks[0]
            self.assertEqual(value, Literal(digest))
            self.assertIn((commit, RDF.type, P.Activity), default)
            self.assertEqual(len(list(annotated.subjects(D.replayOf, commit))), 1)
            annotated.remove((commit, D.inspectionSha256, value))
            self.assertTrue(isomorphic(annotated, default))
            for position in (0, 1):
                prefix = export(f"prefix-{position}", "--include-inspections", "--at-position", str(position))
                self.assertEqual(list(prefix.subject_objects(D.inspectionSha256)), marks if position else [])
            self.assertEqual(db.read_bytes(), before)

    def test_prefix_export_omits_later_payloads_and_keeps_record_ids(self):
        from scripts import source_inbox as inbox
        from tests.test_source_inbox import SOURCE, reconciliation

        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()) as stdout:
            root = Path(directory)
            db = root / "inbox.sqlite"
            for position, key in enumerate(("count-one", "count-two")):
                inbox.receive(db, key, {**SOURCE, "anchor": f"fixture://lantern/{key}"})
                inbox.commit(db, f"apply-{key}", **reconciliation(key, base_position=position, revision=position))
            inbox.receive(db, "pending", {**SOURCE, "text": "Unprocessed payload canary."})
            before = db.read_bytes()
            state = inbox.snapshot(db)["state"]
            full = self.export(state)
            path = root / "prefix.jsonld"
            self.assertEqual(prov.main(["--db", str(db), "--at-position", "1", "--output", str(path),
                                        "--dataset-id", "synthetic-retry-development"]), 0)
            raw = path.read_text()
            prefix = json.loads(raw)
            self.assertEqual(json.loads(stdout.getvalue())["reconciliation_position"], 1)
            self.assertIsNone(json.loads(stdout.getvalue())["historical_intake"])
            for node in self.nodes(prefix, "projection"):
                self.assertIn("Historical intake and pending coverage are unknown", node["prov:value"])
            for absent in ("count-two", "Unprocessed payload canary."):
                self.assertNotIn(absent, raw)
            retained = {n["@id"]: n for n in full["@graph"]}
            for kind in ("source-record", "assertion-record", "knowledge-snapshot"):
                for node in self.nodes(prefix, kind):
                    self.assertEqual(node, retained[node["@id"]])
            graph = Graph().parse(data=raw, format="json-ld")
            self.assertEqual(len(set(graph.subjects(RDF.type, P.Activity))), 1)
            self.assertEqual(db.read_bytes(), before)

    def test_repeated_quotation_exports_alternative_byte_ranges_in_rdf(self):
        from tests.test_source_inbox import SOURCE, reconciliation

        state = wb.new_state()
        text = SOURCE["text"]
        prefix = "é "
        wb.receive(state, "count-one", {**SOURCE, "text": prefix + text + " " + text})
        request = reconciliation()
        state = wb.commit(state, request["patch"], request["batch"], request["analysis"], request["route"])
        result = self.export(state)
        quote, = self.nodes(result, "quotation")
        assertion, = self.nodes(result, "assertion-record")
        graph = Graph().parse(data=json.dumps(result), format="json-ld")
        quote_id = URIRef(quote["@id"])
        matches = {(int(graph.value(node, D.startByte)), int(graph.value(node, D.endByte)))
                   for node in graph.objects(quote_id, D.quoteByteMatches)}
        start = len(prefix.encode())
        width = len(text.encode())
        self.assertEqual(matches, {(start, start + width), (start + width + 1, start + 2 * width + 1)})
        self.assertEqual(graph.value(quote_id, D.quoteOffsetBasis), Literal("retained-text-utf8"))
        self.assertEqual(graph.value(quote_id, D.quoteMatchesTruncated), Literal(False))
        self.assertIn((URIRef(assertion["@id"]), D.cites, quote_id), graph)
        self.assertIsNone(graph.value(URIRef(assertion["@id"]), P.wasQuotedFrom))

    def test_actual_jsonld_parses_as_rdf_without_remote_context(self):
        result = self.export()
        with patch("urllib.request.urlopen", side_effect=AssertionError("no remote context")):
            graph = Graph().parse(data=json.dumps(result), format="json-ld")
        self.assertEqual(len(set(graph.subjects(RDF.type, P.Activity))), len(self.state["journal"]))
        self.assertEqual(len(set(graph.subjects(RDF.type, P.Collection))), len(self.state["journal"]) + 1)
        self.assertFalse(list(graph.subjects(RDF.type, P.Agent)))
        final = [n for n in self.nodes(result, "knowledge-snapshot") if n["doozer:journalPosition"] == len(self.state["journal"])][0]
        self.assertEqual(len(list(graph.objects(URIRef(final["@id"]), P.hadMember))), len(self.state["claims"]))
        self.assertIn((URIRef(final["@id"]), D.localRevision, Literal(self.state["revision"])), graph)

    def test_read_only_deterministic_dataset_scoped_and_closed_references(self):
        before = copy.deepcopy(self.state)
        result = self.export()
        self.assertEqual(result, self.export())
        self.assertEqual(self.state, before)
        changed_scope = prov.project(self.state, dataset_id="other-development-dataset")
        ids = {n["@id"] for n in result["@graph"]}
        self.assertFalse(ids & {n["@id"] for n in changed_scope["@graph"]})
        def check(value):
            if isinstance(value, dict):
                if "@id" in value:
                    self.assertIn(value["@id"], ids)
                for child in value.values():
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)
        check(result["@graph"])
        result["@context"]["prov"] = "caller mutation"
        self.assertEqual(prov.CONTEXT["prov"], str(P))

    def test_sources_assertions_quotations_and_projections_are_distinct_records(self):
        result = self.export()
        source_nodes = self.nodes(result, "source-record")
        claims = self.nodes(result, "assertion-record")
        self.assertEqual(len(source_nodes), len(self.state["received"]))
        self.assertEqual(len(claims), len(self.state["history"]))
        self.assertEqual(len(self.nodes(result, "projection")), 2)
        lookup = {n["@id"]: n for n in result["@graph"]}
        for node in claims:
            self.assertEqual(json.loads(node["doozer:recordJSON"]), self.state["history"][node["doozer:claimId"]])
            self.assertNotIn("prov:wasQuotedFrom", node)
            self.assertNotIn("prov:wasDerivedFrom", node)  # Mere citation is not verified derivation.
            for citation in node["doozer:cites"]:
                quote = lookup[citation["@id"]]
                original = lookup[quote["prov:wasQuotedFrom"]["@id"]]
                self.assertEqual(original["doozer:representationKind"], "source-record")
                self.assertIn(quote["prov:value"], json.loads(original["doozer:recordJSON"])["text"])
        for node in self.nodes(result, "projection"):
            self.assertEqual(node["doozer:sourceKind"], "projection")
            self.assertEqual(lookup[node["prov:wasDerivedFrom"]["@id"]]["doozer:representationKind"], "knowledge-snapshot")

    def test_retelling_disposition_links_to_prior_basis_without_new_support(self):
        result = self.export(self.experiment["recovery"]["state"])
        graph = Graph().parse(data=json.dumps(result), format="json-ld")
        echo = URIRef(next(n["@id"] for n in self.nodes(result, "source-record") if n["doozer:sourceId"] == "echo"))
        incident = URIRef(next(n["@id"] for n in self.nodes(result, "source-record") if n["doozer:sourceId"] == "incident"))
        target = URIRef(next(n["@id"] for n in self.nodes(result, "assertion-record") if n["doozer:claimId"] == "retry-safety-scoped"))
        dispositions = list(graph.subjects(D.processedSource, echo))
        self.assertEqual(len(dispositions), 2)
        activities = []
        for disposition in dispositions:
            activity = graph.value(disposition, P.wasGeneratedBy)
            activities.append(activity)
            self.assertIn((activity, D.sourceDispositions, disposition), graph)
            self.assertEqual(graph.value(disposition, D.dispositionMode), Literal("dependent-no-op"))
            self.assertEqual(graph.value(disposition, D.dispositionClaims), target)
            basis = graph.value(disposition, D.dispositionBasis)
            self.assertEqual(graph.value(basis, P.wasQuotedFrom), incident)
        self.assertEqual(sum(graph.value(activity, D.replayOf) in activities for activity in activities), 1)
        self.assertFalse(list(graph.subjects(P.wasQuotedFrom, echo)))

    def test_contextual_no_is_not_agreement_or_derivation_and_stop_is_retained(self):
        result = self.export()
        sources = {n["doozer:sourceId"]: n for n in self.nodes(result, "source-record")}
        self.assertEqual(sources["no"]["doozer:replyTo"], {"@id": sources["proposal"]["@id"]})
        self.assertNotIn("prov:wasDerivedFrom", sources["no"])
        self.assertIn("Stop.", sources["ambiguous"]["doozer:recordJSON"])
        self.assertTrue(sources["handbook"]["prov:wasDerivedFrom"])
        self.assertEqual(sources["handbook"]["doozer:sourceKind"], "projection")

    def test_receipt_generation_effective_times_and_authors_are_not_invented(self):
        result = self.export()
        self.assertTrue(any("doozer:statementTime" in n for n in self.nodes(result, "source-record")))
        for node in result["@graph"]:
            self.assertNotIn("prov:generatedAtTime", node)
            self.assertNotIn("prov:startedAtTime", node)
            self.assertNotIn("prov:invalidatedAtTime", node)
            self.assertNotIn("prov:wasAttributedTo", node)
            self.assertNotIn("prov:wasAssociatedWith", node)

    def test_every_prefix_has_exact_active_membership_and_retired_entities_survive(self):
        state = self.experiment["recovery"]["state"]
        result = self.export(state)
        claims = {n["doozer:claimId"]: n["@id"] for n in self.nodes(result, "assertion-record")}
        snapshots = sorted(self.nodes(result, "knowledge-snapshot"), key=lambda n: n["doozer:journalPosition"])
        graph = Graph().parse(data=json.dumps(result), format="json-ld")
        scopes = {claim["scope"] for claim in state["history"].values()}
        for key, claim in state["history"].items():
            self.assertEqual(list(graph.objects(URIRef(claims[key]), D.claimScope)), [Literal(claim["scope"])])
        for position, node in enumerate(snapshots):
            view = wb.historical_view(state, position)
            redirects = list(graph.objects(URIRef(node["@id"]), D.claimRedirects))
            self.assertEqual({(str(graph.value(link, D.redirectFrom)), str(graph.value(link, D.redirectTo)))
                              for link in redirects}, {(claims[a], claims[b]) for a, b in view["redirects"].items()})
            self.assertTrue(all((link, RDF.type, P.Entity) in graph for link in redirects))
            self.assertEqual({r["@id"] for r in node["prov:hadMember"]}, {claims[key] for key in view["claims"]})
            members = set(graph.objects(URIRef(node["@id"]), P.hadMember))
            for scope in scopes:
                scoped = members.intersection(graph.subjects(D.claimScope, Literal(scope)))
                self.assertEqual({str(member) for member in scoped},
                                 {claims[key] for key in wb.scoped_claims(view, scope)})
            self.assertEqual(json.loads(node["doozer:aliasesJSON"]), view["redirects"])
            if position:
                previous = URIRef(snapshots[position - 1]["@id"])
                self.assertEqual(node["prov:wasRevisionOf"], {"@id": str(previous)})
                activity = graph.value(URIRef(node["@id"]), P.wasGeneratedBy)
                old_members = {URIRef(claims[key]) for key in wb.historical_view(state, position - 1)["claims"]}
                self.assertEqual(set(graph.objects(activity, D.activeClaimsAdded)), members - old_members)
                self.assertEqual(set(graph.objects(activity, D.activeClaimsRemoved)), old_members - members)
        retired = set(state["history"]) - set(state["claims"])
        self.assertTrue(retired)
        self.assertGreater(len({json.dumps(node["doozer:aliasesJSON"]) for node in snapshots}), 1)
        self.assertTrue(any("doozer:claimRedirects" not in node for node in snapshots))
        self.assertTrue(all(claims[key] not in {r["@id"] for r in snapshots[-1]["prov:hadMember"]} for key in retired))
        self.assertTrue(all("prov:wasInvalidatedBy" not in n for n in result["@graph"]))

    def test_sparql_follows_scoped_snapshot_members_to_source_anchors(self):
        state = self.experiment["recovery"]["state"]
        graph = Graph().parse(data=json.dumps(self.export(state)), format="json-ld")
        query = """
            PREFIX prov: <http://www.w3.org/ns/prov#>
            PREFIX d: <urn:doozer:vocab:>
            SELECT DISTINCT ?claimId ?sourceId ?anchor ?quote WHERE {
              ?snapshot a prov:Collection ; d:journalPosition ?position ; prov:hadMember ?claim .
              ?claim d:claimScope ?scope ; d:claimId ?claimId ; d:cites ?quotation .
              ?quotation prov:value ?quote ; prov:wasQuotedFrom ?source .
              ?source d:sourceId ?sourceId ; d:sourceAnchor ?anchor .
            }
        """
        for position in range(len(state["journal"]) + 1):
            view = wb.historical_view(state, position)
            for scope in {claim["scope"] for claim in state["history"].values()}:
                expected = {(key, c["source"], state["received"][c["source"]]["anchor"], c["quote"])
                            for key, claim in wb.scoped_claims(view, scope).items() for c in claim["evidence"]}
                rows = graph.query(query, initBindings={"position": Literal(position), "scope": Literal(scope)})
                self.assertEqual({tuple(map(str, row)) for row in rows}, expected, (position, scope))

    def test_restore_and_replay_reuse_immutable_assertions_without_second_generation(self):
        state = self.experiment["recovery"]["state"]
        result = self.export(state)
        originals = {n["doozer:claimId"]: n for n in self.nodes(self.export(), "assertion-record")}
        for node in self.nodes(result, "assertion-record"):
            self.assertEqual(node, originals[node["doozer:claimId"]])
        activities = {n["doozer:journalPosition"]: n for n in result["@graph"] if n["@type"] == "prov:Activity"}
        self.assertTrue(any("doozer:replayOf" in n for n in activities.values()))
        for index, record in enumerate(state["journal"]):
            if record["kind"] == "restore":
                snapshots = {n["doozer:journalPosition"]: n for n in self.nodes(result, "knowledge-snapshot")}
                target = snapshots[record["request"]["targetPosition"]]["@id"]
                self.assertIn({"@id": target}, activities[index]["prov:used"])
                self.assertEqual(snapshots[index + 1]["prov:wasDerivedFrom"], [{"@id": target}])

    def test_processing_noop_is_an_activity_source_free_noop_is_not_new_history(self):
        result = self.export()
        snapshots = sorted(self.nodes(result, "knowledge-snapshot"), key=lambda n: n["doozer:journalPosition"])
        self.assertTrue(any(a["doozer:localRevision"] == b["doozer:localRevision"] and a["@id"] != b["@id"] for a, b in zip(snapshots, snapshots[1:])))
        settings = self.experiment["settings"]["consolidation"]
        unchanged = wb.maintain(self.state, settings["repeatPatch"], settings["analysis"], settings["route"])
        self.assertEqual(result, self.export(unchanged))

    def test_unknown_parent_ids_are_preserved_without_fabricated_entities(self):
        state = wb.new_state()
        wb.receive(state, "reply", {"kind": "conversation", "text": "No.", "replyTo": "missing", "derivedFrom": ["other-missing"], "anchor": "fixture://reply"})
        result = self.export(state)
        source = self.nodes(result, "source-record")[0]
        self.assertEqual(source["doozer:replyToSourceId"], "missing")
        self.assertNotIn("doozer:replyTo", source)
        self.assertEqual(json.loads(source["doozer:declaredDerivationSourceIdsJSON"]), ["other-missing"])
        self.assertEqual(source["prov:wasDerivedFrom"], [])
        self.assertEqual(len(self.nodes(result, "source-record")), 1)

    def test_legacy_history_fabrication_and_projection_corroboration_rejected(self):
        for defect in ("legacy", "claim", "quote", "projection"):
            state = copy.deepcopy(self.state)
            if defect == "legacy":
                del state["journal"][0]["before"]
            elif defect == "claim":
                state["claims"][next(iter(state["claims"]))]["text"] = "rewritten history"
            elif defect == "quote":
                state["history"][next(iter(state["history"]))]["evidence"][0]["quote"] = "fabrication"
            else:
                state["received"]["guide"]["kind"] = "projection"
            before = copy.deepcopy(state)
            with self.assertRaises(ValueError):
                self.export(state)
            self.assertEqual(state, before)
        with self.assertRaises(ValueError):
            prov.project(wb.new_state(), dataset_id=" ")

    def test_malformed_source_metadata_cannot_become_jsonld_objects(self):
        for field, value in (("kind", {"@id": "https://example.invalid/agent"}), ("saidAt", 42), ("replyTo", []), ("derivedFrom", "not-a-list")):
            state = copy.deepcopy(self.state)
            state["received"]["guide"][field] = value
            before = copy.deepcopy(state)
            with self.assertRaises(ValueError):
                self.export(state)
            self.assertEqual(state, before)

    def test_cli_exports_only_state_never_trace_or_evaluator_and_refuses_overwrite(self):
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            source, output = Path(directory) / "input.json", Path(directory) / "output.jsonld"
            source.write_text(json.dumps({"state": self.state, "trace": "PRIVATE_TRACE_CANARY", "evaluation": "PRIVATE_EVAL_CANARY"}))
            args = ["--input", str(source), "--output", str(output), "--dataset-id", "synthetic-retry-development"]
            with patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
                self.assertEqual(prov.main(args), 0)
            self.assertNotIn("CANARY", output.read_text())
            self.assertEqual(json.loads(output.read_text()), self.export())
            with self.assertRaises(ValueError):
                prov.main(args)
            output.unlink()
            source.write_text('{"state": {}, "state": {}}')
            with self.assertRaisesRegex(ValueError, "duplicate"):
                prov.main(args)
            self.assertFalse(output.exists())
