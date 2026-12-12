from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import inbox_trial, maintenance_call as call, maintenance_handoff as handoff, source_inbox as inbox, workbench as wb


SCOPE = "parcel desk staffed intake"


def retire(checkpoint, source, target):
    refs = {key: ref for ref, key in checkpoint["prepared"]["preparation"]["claim_refs"]["existing"].items()}
    proposal = {"baseRevision": checkpoint["snapshot"]["state"]["revision"], "rationale": "Authored control only.",
                "operations": [{"op": "retire", "id": refs[source], "replacement": refs[target], "reason": "Test reader access."}]}
    return inbox_trial.inspect(checkpoint, json.dumps(proposal).encode())


class ParcelTrialTests(unittest.TestCase):
    def test_prepared_pair_changes_only_active_representation_and_its_hints(self):
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            a, b = (call.check(call.prepare_inbox(Path(directory) / f"{case}.sqlite", case))
                    for case in ("parcel-a", "parcel-b"))
        expected_limits = {"budget_usd": 0.10, "max_calls": 1, "retries": 0}
        self.assertEqual(a["limits"], b["limits"])
        self.assertEqual(a["limits"], expected_limits)
        states = [row["checkpoint"]["snapshot"]["state"] for row in (a, b)]
        for key in ("received", "processed", "revision", "redirects"):
            self.assertEqual(states[0][key], states[1][key])
        payloads = [row["operation"]["payload"] for row in (a, b)]
        self.assertEqual({k: v for k, v in payloads[0].items() if k != "messages"},
                         {k: v for k, v in payloads[1].items() if k != "messages"})
        self.assertEqual(payloads[0]["messages"][0], payloads[1]["messages"][0])
        contexts = [json.loads(row["messages"][1]["content"]) for row in payloads]
        excluded = {"current_claims", "evidence_overlap", "replacement_source_coverage"}
        self.assertEqual(set(contexts[0]), excluded | {"current_revision", "sources", "reply_context", "new_claim_slots", "pending_count"})
        self.assertEqual({k: v for k, v in contexts[0].items() if k not in excluded},
                         {k: v for k, v in contexts[1].items() if k not in excluded})
        self.assertEqual(contexts[0]["current_claims"][:-1], contexts[1]["current_claims"])
        self.assertEqual(contexts[0]["current_claims"][-1]["text"], states[0]["claims"]["sealed-parcels"]["text"])
        for ctx, count in zip(contexts, (3, 1), strict=True):
            self.assertEqual(ctx["evidence_overlap"]["matching_pairs"], count)
            self.assertTrue(all(pair["shared_quote_count"] == 1 for pair in ctx["evidence_overlap"]["pairs"]))
            self.assertEqual(ctx["pending_count"], 0)

    def test_authored_retirement_improves_access_and_recovers_without_mutating_seed(self):
        with TemporaryDirectory() as directory:
            seed = Path(directory) / "a.sqlite"
            checkpoint = inbox_trial.seed(seed, "parcel-a")
            review = Path(directory) / "review.sqlite"
            inbox.backup(seed, review, audit_journal=True)
            self.assertIsNone(handoff.preview_duplicates(review))
            before = inbox.snapshot(seed)
            old_id = "sealed-parcels"
            inspected = retire(checkpoint, old_id, "green-rack")
            self.assertEqual(inspected["status"], "applicable-in-isolated-copy")
            digest = inspected["inspection_sha256"]
            applied = handoff.apply(review, "authored-control", inspected, inspection_sha256=digest)
            after = inbox.snapshot(review)
            self.assertEqual(inbox.verify_inspection(review, 2, inspected)["inspection_sha256"], digest)
            self.assertEqual(inbox.browse(review, SCOPE)["claims"],
                             inbox.browse(seed, SCOPE)["claims"][:2])

            def hits(db, query):
                return [row["claim"]["id"] for row in inbox.discover(db, query, scope=SCOPE)["hits"]]

            for query in ("green rack", "desk attendant"):
                self.assertEqual(hits(review, query), [hit for hit in hits(seed, query) if hit != old_id])
            self.assertEqual(hits(review, "desk attendant")[0], "priority-handoff")
            card = before["state"]["received"]["card"]
            for claim_id in ("green-rack", "priority-handoff", old_id):
                trail = inbox.evidence(review, claim_id, locate_quotes=True, follow_reference=True)
                citation, = trail["citations"]
                match, = citation["quote_locations"]["matches"]
                self.assertEqual(citation["anchor"], card["anchor"])
                self.assertEqual(card["text"].encode()[match["startByte"]:match["endByte"]], citation["quote"].encode())
                self.assertEqual(trail["claim"], before["state"]["claims"][claim_id])
                if claim_id == old_id:
                    self.assertEqual(trail["status"], "historical-claim")
                    self.assertEqual(trail["reference_path"], [old_id, "green-rack"])
                    self.assertEqual(trail["missing_exact_citations"], [])
                else:
                    self.assertEqual(trail["status"], "active-claim")
            restored = inbox.restore(review, "restore-control", base_position=applied["position"], request={
                "baseRevision": applied["revision"], "targetPosition": 1, "reason": "Rehearse trial recovery."})
            self.assertEqual(wb.material(inbox.snapshot(review)["state"]), wb.material(before["state"]))
            replayed = inbox.replay(review, "replay-control", base_position=restored["position"], journal_position=1,
                                    base_revision=restored["revision"])
            self.assertEqual(wb.material(inbox.snapshot(review)["state"]), wb.material(after["state"]))
            self.assertEqual((applied["position"], restored["position"], replayed["position"]), (2, 3, 4))
            self.assertEqual(inbox.activity(review)["positions"], (4, 1))
            self.assertEqual(inbox.snapshot(seed), before)

    def test_recorded_pair_reproduces_reader_views_without_network(self):
        archive = wb.ROOT / "experiments/workbench/results/parcel-maintenance-pair.json"
        result = json.loads(archive.read_text())
        self.assertEqual((result["attempts"], result["known_cost_usd"], result["unknown_billing"]), (2, 0.007250, 0))
        self.assertFalse(result["canonical_acceptance"])
        self.assertEqual(result["scope"], SCOPE)
        coherent = inbox_trial.reference_snapshot("parcel-b")["state"]
        for case, record in result["cases"].items():
            with self.subTest(case=case):
                snapshot = inbox_trial.reference_snapshot(case)
                seed = snapshot["state"]
                inspected = inbox_trial.inspect(inbox_trial.checkpoint(snapshot), record["response_content"].encode())
                self.assertEqual(inspected["status"], record["proposal_status"])
                request = inspected["inspection"]["request"]
                after = wb.maintain(seed, request["patch"], request["analysis"], request["route"])
                self.assertEqual(after["claims"], coherent["claims"])
                self.assertEqual(after["received"], seed["received"])
                states = [seed]
                if case == "parcel-a":
                    restored = wb.restore(after, {"baseRevision": after["revision"], "targetPosition": 1, "reason": "Verify replay."})
                    replayed = wb.replay(restored, 1, base_revision=restored["revision"])
                    self.assertEqual(wb.material(restored), wb.material(seed))
                    self.assertEqual(wb.material(replayed), wb.material(after))
                    states.extend((after, restored, replayed))
                else:
                    self.assertEqual(after, seed)
                for state, view in zip(states, record["reader_views"], strict=True):
                    self.assertEqual(len(state["journal"]), view["position"])
                    self.assertEqual(sorted(wb.scoped_claims(state, SCOPE)), view["active_ids"])
                    for query, hits in view["search_hits"].items():
                        self.assertEqual([hit["claim"]["id"] for hit in wb.discover(state, query, scope=SCOPE)["hits"]], hits)
                for claim_id, expected in record["verified_claims"].items():
                    trail = wb.claim_evidence(after, claim_id, locate_quotes=True)
                    self.assertEqual(trail["status"], expected["status"])
                    if expected["reference_path"]:
                        self.assertEqual(wb.reference_path(after, claim_id), expected["reference_path"])
                    citation, = trail["citations"]
                    span, = citation["quote_locations"]["matches"]
                    self.assertEqual({key: citation[key] for key in ("source", "anchor", "quote")} | span,
                                     result["exact_shared_citation"])

    def test_recorded_retirement_keeps_old_wording_and_exception_discoverable(self):
        archive = wb.ROOT / "experiments/workbench/results/parcel-maintenance-pair.json"
        saved = json.loads(archive.read_bytes())["cases"]["parcel-a"]["response_content"].encode()
        with TemporaryDirectory() as directory, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            db = Path(directory) / "parcel.sqlite"
            checkpoint = inbox_trial.seed(db, "parcel-a")
            before = inbox.snapshot(db)["state"]
            route_query = "sealed parcels no priority tag"
            physical = db.read_bytes()
            self.assertIsNone(handoff.preview_duplicates(db))
            grouped = inbox.discover(db, route_query, scope=SCOPE, group_exact=True, limit=2)
            self.assertEqual([(hit["claim"]["id"], hit["also_matched"]) for hit in grouped["hits"]],
                             [("sealed-parcels", []), ("green-rack", [])])
            self.assertEqual((grouped["ungrouped_hit_count"], grouped["matching_hits"], grouped["truncated"]), (3, 3, True))
            probes = [(route_query, 2), ("desk attendant", 1), ("place", 1), ("orchard pruning", 2)]
            choices = handoff.duplicate_reader_choices(db, probes, scope=SCOPE)
            self.assertEqual((choices["status"], choices["simulated_retirements"]), ("compared", 0))
            self.assertEqual([row["grouped_ids"] for row in choices["choices"]],
                             [["sealed-parcels", "green-rack"], ["priority-handoff"], ["sealed-parcels"], []])
            for row in choices["choices"]:
                self.assertEqual(row["action"], "leave-unchanged")
                self.assertEqual(row["ungrouped_ids"], row["grouped_ids"])
                self.assertIsNone(row["retirement_ids"])
                self.assertIsNone(row["grouped_records_missing_from_retired_prefix"])
                self.assertEqual(row["newly_visible_ids"], [])
            self.assertEqual(db.read_bytes(), physical)
            inspected = inbox_trial.inspect(checkpoint, saved)
            self.assertEqual(inspected["status"], "applicable-in-isolated-copy")
            receipt = handoff.apply(db, "replay-saved-parcel", inspected, inspection_sha256=inspected["inspection_sha256"])
            self.assertEqual(receipt["position"], 2)

            def read_trail():
                physical = db.read_bytes()
                both_routes = inbox.discover(db, route_query, scope=SCOPE, limit=2)
                self.assertEqual([hit["claim"] for hit in both_routes["hits"]],
                                 [before["claims"][key] for key in ("green-rack", "priority-handoff")])
                self.assertFalse(both_routes["truncated"])
                # “Place” only occurs in the retired paraphrase, not in the card.
                args = ["--db", str(db), "discover", "--query", "place", "--scope", SCOPE, "--match-details"]
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(inbox.main(args), 0)
                report = json.loads(output.getvalue())
                self.assertIn("not evidence of support or applicability", report["coverage"]["match_boundary"])
                hit, = report["hits"]
                self.assertEqual(hit["claim"], before["claims"]["green-rack"])
                self.assertEqual(hit["historical_matches"], ["sealed-parcels"])
                self.assertEqual(hit["match_details"], {
                    "current": {"id": [], "text": [], "scope": []},
                    "historical": [{"claim_id": "sealed-parcels", "id": [], "text": ["place"], "scope": []}],
                    "historical_only": True,
                })
                self.assertEqual(inbox.discover(db, "place", scope=SCOPE)["hits"],
                                 [{k: v for k, v in hit.items() if k != "match_details"}])
                pinned_hit, = inbox.discover(db, "place", at_position=1, match_details=True)["hits"]
                self.assertEqual(pinned_hit["claim"]["id"], "sealed-parcels")
                self.assertEqual(pinned_hit["match_details"], {
                    "current": {"id": [], "text": ["place"], "scope": []}, "historical": [], "historical_only": False,
                })
                self.assertEqual(inbox.search_sources(db, "place")["hits"], [])
                historic = inbox.evidence(db, "sealed-parcels", locate_quotes=True, follow_reference=True)
                self.assertEqual(historic["status"], "historical-claim")
                self.assertEqual(historic["claim"], before["claims"]["sealed-parcels"])
                self.assertEqual(historic["reference_path"], ["sealed-parcels", "green-rack"])
                self.assertEqual(historic["resolved_reference"]["claim"], hit["claim"])
                pinned = inbox.evidence(db, "sealed-parcels", at_position=1)
                self.assertEqual((pinned["status"], pinned["claim"]), ("active-claim", historic["claim"]))

                query = "even if they are sealed"
                source, = inbox.search_sources(db, query, with_usage=True, locate_literal=True)["hits"]
                self.assertEqual(source["source_id"], "card")
                self.assertEqual([r["id"] for r in source["usage"]["active"]["claims"]], ["green-rack", "priority-handoff"])
                self.assertEqual([r["id"] for r in source["usage"]["historical"]["claims"]], ["sealed-parcels"])
                location, = source["literal_locations"]["matches"]
                span = inbox.source_span(db, source["source_id"], start=location["startByte"], end=location["endByte"],
                                         expected_source_record_sha256=source["source_record_sha256"],
                                         at_position=historic["positions"]["reconciliation"])
                self.assertEqual((span["status"], span["quote"]), ("source-span", query))
                priority = inbox.evidence(db, "priority-handoff")
                self.assertEqual((priority["status"], priority["claim"]), ("active-claim", before["claims"]["priority-handoff"]))
                self.assertIn("without a priority tag", hit["claim"]["text"])
                self.assertIn("even if they are sealed", priority["claim"]["text"])
                self.assertEqual(db.read_bytes(), physical)
                return hit, source

            condensed = read_trail()
            restored = inbox.restore(db, "undo-saved-parcel", base_position=2, request={
                "baseRevision": receipt["revision"], "targetPosition": 1, "reason": "Verify access after recovery."})
            self.assertEqual(inbox.evidence(db, "sealed-parcels")["status"], "active-claim")
            inbox.replay(db, "redo-saved-parcel", base_position=3, journal_position=1, base_revision=restored["revision"])
            self.assertEqual(read_trail(), condensed)

    def test_same_quote_wrong_retirement_passes_inspection_but_hides_priority_guidance(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "contrast.sqlite"
            checkpoint = inbox_trial.seed(db, "parcel-b")
            hit = inbox.discover(db, "desk attendant", scope=SCOPE)["hits"][0]
            self.assertEqual(hit["claim"]["id"], "priority-handoff")
            self.assertIsNone(handoff.preview_duplicates(db))
            inspected = retire(checkpoint, "priority-handoff", "green-rack")
            self.assertEqual(inspected["status"], "applicable-in-isolated-copy")
            self.assertEqual(inspected["semantic_judgment"], "not-evaluated")
            detail = inspected["inspection"]
            self.assertEqual(detail["citation_impact"]["changes"], [])
            request = detail["request"]
            after = wb.maintain(checkpoint["snapshot"]["state"], request["patch"], request["analysis"], request["route"])
            hit, = wb.discover(after, "desk attendant", scope=SCOPE, match_details=True)["hits"]
            self.assertEqual(hit["historical_matches"], ["priority-handoff"])
            self.assertEqual(hit["claim"]["id"], "green-rack")
            self.assertNotIn("desk attendant", hit["claim"]["text"])
            self.assertEqual(hit["score"], 2)  # “desk” overlaps in multiple fields but counts once.
            self.assertEqual(hit["match_details"], {
                "current": {"id": [], "text": [], "scope": ["desk"]},
                "historical": [{"claim_id": "priority-handoff", "id": [],
                                "text": ["attendant", "desk"], "scope": ["desk"]}],
                "historical_only": False,
            })
            hit, = wb.discover(after, "handoff", scope=SCOPE, match_details=True)["hits"]
            self.assertEqual(hit["historical_matches"], [])  # Legacy field excludes ID-only matches.
            self.assertEqual(hit["match_details"], {
                "current": {"id": [], "text": [], "scope": []},
                "historical": [{"claim_id": "priority-handoff", "id": ["handoff"], "text": [], "scope": []}],
                "historical_only": True,
            })
