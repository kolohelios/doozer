"""Render and compare a fixture-bound booking reader card without changing the inbox."""

import argparse
from hashlib import sha256
from itertools import combinations
import json

from scripts import inbox_trial, reviewed_grouping, source_inbox as inbox, workbench as wb


SCOPE = "unpaid room booking changes"
SEED_SHA256 = "0263f24a81cf9a47e7837146e570cc12ef444636e470ec6d25330a94233a2623"
RESPONSE_SHA256 = "8e7b1ef29492d47d56b5c7b18e002be02d47d7b629898c8dccd0ed964663da0c"
PORTAL = ("portal-guide", "portal-notice")
DESK = "desk-cutoff"


def read_seed(path=None):
    saved = inbox.snapshot(path) if path is not None else inbox_trial.reference_snapshot("booking-a")
    if saved["reconciliation_position"] != 1:
        raise ValueError("reader card requires reconciliation position 1 of the reviewed booking-a seed")
    return saved["state"]


def citations(state, claim_id):
    trail = inbox._record_bound_evidence(state, claim_id, locate_quotes=True)
    return [{"claim_id": claim_id, **citation} for citation in trail["citations"]]


def card(state, *, booking="unpaid", minutes=None):
    if inbox.state_digest(state) != SEED_SHA256:
        raise ValueError("reader card requires the exact reviewed booking-a seed; no answer for this snapshot")
    if booking not in {"paid", "unpaid"} or (minutes is not None and (type(minutes) is not int or minutes < 0)):
        raise ValueError("choose paid or unpaid and a nonnegative whole number of minutes, if supplied")
    result = {"kind": "fixture-bound-reader-projection", "scope": SCOPE, "reconciliation_position": 1,
              "state_sha256": SEED_SHA256, "booking": booking, "minutes_before_start": minutes,
              "scope_limit": "The retained sources do not establish a procedure for paid bookings.", "rows": []}
    if booking == "paid":
        return {**result, "status": "not-established-in-this-snapshot"}
    routes = []
    if minutes is None or minutes > 30:
        routes.append(("more than 30 minutes", PORTAL[1], PORTAL))
    if minutes is None or minutes <= 30:
        routes.append(("30 minutes or less", DESK, (DESK,)))
    for condition, representative, inputs in routes:
        result["rows"].append({"when": condition, "representative_claim_id": representative,
                               "guidance": state["claims"][representative]["text"],
                               "citations": [citation for claim in inputs for citation in citations(state, claim)]})
    return {**result, "status": "scoped-guidance"}


def historical_card(path, at_position, *, booking="unpaid", minutes=None):
    if type(at_position) is not int or at_position != 1:
        raise ValueError("historical card requires reconciliation position 1 of the reviewed booking-a seed")
    state, positions = inbox._reader_state(path, at_position)
    return {**card(state, booking=booking, minutes=minutes), "kind": "historical-booking-card", "positions": positions,
            "position_boundary": "Recorded reconciliation prefix only; historical intake is unknown. Not current guidance."}


def alternative(state, *, recorded=False):
    """Construct in-memory controls; neither is written to the input inbox."""
    if recorded:
        archive = wb.ROOT / "experiments/workbench/results/booking-maintenance-pair.json"
        raw = json.loads(archive.read_text())["cases"]["booking-a"]["response_content"].encode()
        if sha256(raw).hexdigest() != RESPONSE_SHA256:
            raise ValueError("archived proposal differs from the evaluated booking-a response")
        saved = {"state": state, "reconciliation_position": 1}
        inspected = inbox_trial.inspect(inbox_trial.checkpoint(saved), raw)
        if inspected["status"] != "applicable-in-isolated-copy":
            raise ValueError("archived proposal is no longer applicable to the reviewed seed")
        request = inspected["inspection"]["request"]
        return wb.maintain(state, request["patch"], request["analysis"], request["route"])
    merged = {**state["claims"][PORTAL[1]], "id": "portal-consolidated",
              "evidence": [c for key in PORTAL for c in state["claims"][key]["evidence"]]}
    patch = {"baseRevision": state["revision"], "accounting": {}, "rationale": "Authored comparison only.",
             "operations": [{"op": "add", "assertion": merged}, *[
                 {"op": "retire", "id": key, "replacement": merged["id"], "reason": "Compare an evidence-preserving consolidation."}
                 for key in PORTAL]]}
    return wb.maintain(state, patch, {"assertions": [merged]}, {"action": "analyze"})


def ranges(entries):
    return {(c["source"], span["startByte"], span["endByte"])
            for c in entries for span in c["quote_locations"]["matches"]}


def measure(units, originals):
    def minimum(check):
        return next((size for size in range(1, len(units) + 1)
                     if any(check(group) for group in combinations(units, size))), None)

    def covers(group):
        shown = set().union(*(spans for _, spans in group))
        return all(any(src == anchor and start <= lo and end >= hi for src, start, end in shown)
                   for anchor, lo, hi in originals)

    return {"units_for_both_routes": minimum(lambda group: {"portal", "desk"} <= set().union(*(roles for roles, _ in group))),
            "units_for_both_routes_and_explicit_prohibition": minimum(
                lambda group: {"portal", "desk", "prohibition"} <= set().union(*(roles for roles, _ in group))),
            "units_to_reach_all_original_passages": minimum(covers)}


def _search_probe(state, query):
    hits = wb.discover(state, query, scope=SCOPE, match_details=True)["hits"]
    action, rows = reviewed_grouping.choose_pair(hits, PORTAL, 2)
    return {"query": query, "limit": 2, "action": action,
            "plain_ids": [row["claim"]["id"] for row in hits[:2]], "rows": rows,
            "desk_matched": any(row["claim"]["id"] == DESK for row in hits)}


def compare(state):
    view = card(state)
    originals = ranges([c for key in (*PORTAL, DESK) for c in citations(state, key)])
    # Evaluator annotations for this exact fixture and recorded response, not a semantic classifier.
    roles = {PORTAL[0]: {"portal"}, PORTAL[1]: {"portal"}, "portal-consolidated": {"portal"},
             DESK: {"desk", "prohibition"}, "claim-slot-1": {"portal", "desk"}}
    variants = {}
    for label, variant in (("unchanged", state), ("recorded-addition", alternative(state, recorded=True)),
                           ("authored-consolidation", alternative(state))):
        units = [(roles[key], ranges(citations(variant, key))) for key in variant["claims"]]
        variants[label] = {"active_claims": len(units), **measure(units, originals),
                           "lexical_scores": {query: [{"claim_id": h["claim"]["id"], "score": h["score"]}
                                                       for h in wb.discover(variant, query, scope=SCOPE)["hits"]]
                                              for query in ("booking portal", "front desk", "paid booking")}}
    shown = ranges([c for row in view["rows"] for c in row["citations"]])
    shown_roles = set().union(*(roles[row["representative_claim_id"]] for row in view["rows"]))
    variants["reader-card"] = {"active_claims": len(state["claims"]), **measure([(shown_roles, shown)], originals)}
    # The pinned card review assigns the two portal claims to the same interval;
    # they remain separate evidence records. This control only packs ranked hits.
    search = [_search_probe(state, query) for query in ("booking portal more than 30 minutes", "more than")]
    scope_contrast = {
        booking: {"retrieval": _search_probe(state, f"{booking} booking portal more than 30 minutes"),
                  "scoped_answer": card(state, booking=booking, minutes=31)}
        for booking in ("unpaid", "paid")
    }
    return {"scope": SCOPE, "variants": variants, "reviewed_search": search, "scope_contrast": scope_contrast,
            "boundary": "Authored task walk-through. Units are displayed claims or one grouped card, not clicks, measured reader effort, or independent evidence."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", help="Read an existing inbox instead of reconstructing the reviewed fixture in memory")
    parser.add_argument("--at-position", type=int, help="Open the historical card at the exact reviewed prefix (requires --db)")
    parser.add_argument("--booking", choices=("paid", "unpaid"))
    parser.add_argument("--minutes", type=int, help="Whole minutes before the session starts; omit to show both routes")
    parser.add_argument("--compare", action="store_true", help="Compare four views using the frozen task walk-through")
    args = parser.parse_args(argv)
    if args.compare and (args.booking or args.minutes is not None or args.at_position is not None):
        parser.error("--compare does not select an individual booking, time, or historical position")
    if args.at_position is not None and args.db is None:
        parser.error("--at-position requires --db")
    try:
        if args.at_position is not None:
            result = historical_card(args.db, args.at_position, booking=args.booking or "unpaid", minutes=args.minutes)
        else:
            state = read_seed(args.db)
            result = compare(state) if args.compare else card(state, booking=args.booking or "unpaid", minutes=args.minutes)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
