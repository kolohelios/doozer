from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import conditional_reader as reader, inbox_trial, source_inbox as inbox, workbench as wb


SCOPE = "ceramics drop-off"
EARLY = "When more than 20 minutes remain before closing, use the intake-desk."
EARLY_OTHER_WORD_ORDER = "Use the intake-desk when at least 21 minutes remain before closing."
LATE = "When at most 20 minutes remain before closing, use the return-slot."


def fixture(entries):
    state = wb.new_state()
    claims = []
    for key, scope, text, quote, document in entries:
        wb.receive(state, key, {"kind": "document", "anchor": f"fixture://conditional-reader/{key}",
                                "scope": scope, "text": document})
        claims.append({"id": key, "scope": scope, "text": text, "attribution": "expressed",
                       "evidence": [{"source": key, "quote": quote}]})
    patch = {"baseRevision": 0, "operations": [{"op": "add", "assertion": claim} for claim in claims],
             "accounting": {claim["id"]: {"mode": "represented", "claims": [claim["id"]], "reason": "Retain the instruction."}
                            for claim in claims}, "rationale": "Seed a synthetic reader case."}
    return wb.commit(state, patch, sorted(state["received"]), {"assertions": claims}, {"action": "analyze"})


def standalone(key, text, scope=SCOPE):
    return key, scope, text, text, text


class ConditionalReaderTests(unittest.TestCase):
    def test_groups_equivalent_windows_but_preserves_sources_boundary_and_exact_scope(self):
        state = fixture([standalone("signed-card", EARLY), standalone("desk-board", EARLY_OTHER_WORD_ORDER),
                         standalone("slot-sign", LATE), standalone("west-sign", LATE, "west ceramics drop-off")])
        original = copy.deepcopy(state)
        early = reader.read(state, scope=SCOPE, minutes=21)
        self.assertEqual((early["status"], early["decision"]), ("scoped-guidance", "intake-desk"))
        row, = early["rows"]
        self.assertEqual((row["first_minute_inclusive"], row["last_minute_inclusive"]), (21, None))
        self.assertEqual([m["claim_id"] for m in row["members"]], ["desk-board", "signed-card"])
        for member in row["members"]:
            c, = member["citations"]
            source = state["received"][c["source"]]
            span, = c["quote_locations"]["matches"]
            self.assertEqual(c["anchor"], source["anchor"])
            self.assertEqual(source["text"].encode()[span["startByte"]:span["endByte"]], c["quote"].encode())
        for minutes in (20, 19):
            late = reader.read(state, scope=SCOPE, minutes=minutes)
            self.assertEqual(late["decision"], "return-slot")
            self.assertEqual(late["rows"][0]["members"][0]["claim_id"], "slot-sign")
        absent = reader.read(state, scope="paid ceramics drop-off", minutes=20)
        self.assertEqual(absent["status"], "not-established-in-this-snapshot")
        self.assertIsNone(absent["decision"])
        self.assertEqual(state, original)

    def test_overlap_is_contested_even_against_two_matching_sources(self):
        override = "When exactly 20 minutes remain before closing, use the west-desk."
        state = fixture([standalone("posted-rule", LATE), standalone("copy-of-rule", LATE), standalone("other-rule", override)])
        result = reader.read(state, scope=SCOPE, minutes=20)
        self.assertEqual(result["status"], "contested")
        self.assertIsNone(result["decision"])
        self.assertEqual({row["route"]: len(row["members"]) for row in result["rows"]}, {"return-slot": 2, "west-desk": 1})
        self.assertEqual(reader.read(state, scope=SCOPE, minutes=19)["decision"], "return-slot")
        gap = reader.read(state, scope=SCOPE, minutes=21)
        self.assertEqual((gap["status"], gap["rows"]), ("not-established-in-this-snapshot", []))

    def test_same_route_does_not_erase_distinct_windows(self):
        exact = "When exactly 25 minutes remain before closing, use the intake-desk."
        state = fixture([standalone("broad-window", EARLY), standalone("specific-window", exact)])
        result = reader.read(state, scope=SCOPE, minutes=25)
        self.assertEqual(result["decision"], "intake-desk")
        self.assertEqual([(row["first_minute_inclusive"], row["last_minute_inclusive"]) for row in result["rows"]],
                         [(21, None), (25, 25)])

    def test_unparsed_exception_and_contextual_quotes_block_instead_of_disappearing(self):
        exception = "For staff-led classes, use the supervisor-door even if the intake desk is open."
        quoted_context = "Example from the old rules: " + EARLY + " This no longer applies."
        for entry, reason in (
            (standalone("exception", exception), "uninterpreted-claim"),
            (("withdrawn", SCOPE, EARLY, EARLY, quoted_context), "unsupported-source-context"),
            (("wrong-cutoff", SCOPE, LATE, EARLY, EARLY), "unsupported-source-context"),
        ):
            with self.subTest(entry=entry[0]):
                state = fixture([standalone("valid", EARLY), entry])
                result = reader.read(state, scope=SCOPE, minutes=21)
                self.assertEqual(result["status"], "unresolved-interpretation")
                self.assertIsNone(result["decision"])
                self.assertEqual([row["route"] for row in result["rows"]], ["intake-desk"])
                blocker, = result["blockers"]
                self.assertEqual((blocker["claim_id"], blocker["reason"]), (entry[0], reason))
                self.assertEqual(blocker["citations"][0]["quote"], entry[3])

    def test_retired_scope_member_is_not_used_as_current_guidance(self):
        state = fixture([standalone("old-route", "When at most 20 minutes remain before closing, use the west-desk.")])
        old = state["claims"]["old-route"]
        current = {**old, "id": "current-route", "text": LATE,
                   "evidence": [{"source": "old-route", "quote": old["text"]}, {"source": "updated-sign", "quote": LATE}]}
        wb.receive(state, "updated-sign", {"kind": "document", "anchor": "fixture://conditional-reader/updated-sign",
                                           "scope": SCOPE, "text": LATE})
        patch = {"baseRevision": 1, "operations": [{"op": "add", "assertion": current},
                 {"op": "retire", "id": "old-route", "replacement": "current-route", "reason": "Update the route."}],
                 "accounting": {"updated-sign": {"mode": "represented", "claims": ["current-route"],
                                                  "reason": "Retain the updated sign."}}, "rationale": "Record a route change."}
        after = wb.commit(state, patch, ["updated-sign"], {"assertions": [current]}, {"action": "analyze"})
        # The old instruction stays inspectable but not active. The replacement cites it, so the
        # narrow reader does not know which citation supersedes the other and still withholds.
        self.assertEqual(wb.claim_evidence(after, "old-route")["status"], "historical-claim")
        result = reader.read(after, scope=SCOPE, minutes=20)
        self.assertEqual(result["status"], "unresolved-interpretation")
        self.assertEqual(result["rows"], [])
        self.assertEqual([row["claim_id"] for row in result["blockers"]], ["current-route"])

    def test_natural_booking_language_is_not_a_supported_input(self):
        state = inbox_trial.reference_snapshot("booking-a")["state"]
        result = reader.read(state, scope="unpaid room booking changes", minutes=30)
        self.assertEqual(result["status"], "unresolved-interpretation")
        self.assertIsNone(result["decision"])
        self.assertEqual({row["claim_id"] for row in result["blockers"]}, set(state["claims"]))

    def test_cli_marks_pending_without_reading_it_into_guidance_or_changing_inbox(self):
        with TemporaryDirectory() as d, patch("urllib.request.urlopen", side_effect=AssertionError("offline only")):
            path = Path(d) / "reader.sqlite"
            state = fixture([standalone("posted-rule", EARLY)])
            for key, source in state["received"].items():
                inbox.receive(path, key, source)
            entry, = state["journal"]
            inbox.commit(path, "seed", base_position=0, **{key: entry[key] for key in ("patch", "batch", "analysis", "route")})
            inbox.receive(path, "new-note", {"kind": "document", "anchor": "fixture://conditional-reader/new-note",
                                            "scope": SCOPE, "text": "This route is suspended."})
            before = inbox.snapshot(path)
            physical = path.read_bytes()
            with redirect_stdout(io.StringIO()) as output:
                self.assertEqual(reader.main(["--db", str(path), "--scope", SCOPE, "--minutes", "21"]), 0)
            result = json.loads(output.getvalue())
            self.assertEqual((result["status"], result["pending_sources"], result["reconciliation_position"]),
                             ("pending-intake", ["new-note"], 1))
            self.assertIsNone(result["decision"])
            self.assertNotIn("This route is suspended", output.getvalue())
            self.assertEqual(inbox.snapshot(path), before)
            self.assertEqual(path.read_bytes(), physical)

    def test_limits_refuse_partial_results(self):
        state = fixture([standalone(f"rule-{i}", EARLY) for i in range(33)])
        result = reader.read(state, scope=SCOPE, minutes=21)
        self.assertEqual((result["status"], result["scoped_claim_count"], result["rows"]), ("claim-limit", 33, []))
        for invalid in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                reader.read(state, scope=SCOPE, minutes=invalid)
        with self.assertRaises(ValueError):
            reader.read(state, scope=None, minutes=21)
