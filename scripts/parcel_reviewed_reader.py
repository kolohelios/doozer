"""Read-only grouping for the authored parcel desk review, not inferred equivalence."""

import argparse
import json
from pathlib import Path

from scripts import source_inbox as inbox, workbench as wb


SCOPE = "parcel desk staffed intake"
# Reviewed together only for the untagged sealed-parcel route. The priority
# exception shares the card and quote, but is not part of the review.
MEMBERS = {
    "green-rack": "21af607d05389c0b5eec8a1d7c98f8a4df6f6cba841ca413727d818dc9cc7246",
    "sealed-parcels": "f2343fb86f41c38255cd3277663a0911d8698e3423d84b03332f1d1ab3a0f716",
}
SOURCES = {"card": "63c7f36294890b19edf0348d2cb785e43ee99592ac67d5592cec95cd63157bc4"}


def view(path, query, *, limit):
    if type(limit) is not int or not 1 <= limit <= 64 or not wb.discovery_terms(query):
        raise ValueError("reviewed parcel grouping requires a lexical query and a result limit of 1–64")
    state, positions = inbox._reader_state(path)
    pending = len(state["received"].keys() - set(state["processed"]))
    base = {"scope": SCOPE, "query": query, "limit": limit, "positions": positions, "pending_count": pending,
            "boundary": "Authored parcel review only; no inference, pooled ranking, or store changes."}
    if pending:
        return {**base, "status": "pending-intake", "action": None, "rows": []}
    if any(key not in state["claims"] or inbox.state_digest(state["claims"][key]) != expected
           for key, expected in MEMBERS.items()):
        return {**base, "status": "reviewed-claim-mismatch", "action": None, "rows": []}
    if any(key not in state["processed"] or inbox.source_record_digest(key, state["received"][key]) != expected
           for key, expected in SOURCES.items()):
        return {**base, "status": "reviewed-source-mismatch", "action": None, "rows": []}

    hits = wb.discover(state, query, scope=SCOPE, match_details=True)["hits"]
    plain = hits[:limit]
    matched = [hit for hit in hits if hit["claim"]["id"] in MEMBERS]
    rows, action = plain, "leave-unchanged"
    if len(matched) == len(MEMBERS):
        first, second = matched
        candidate = [{**first, "reviewed_matches": matched} if hit is first else hit
                     for hit in hits if hit is not second][:limit]
        plain_ids = {hit["claim"]["id"] for hit in plain}
        if any(hit["claim"]["id"] not in plain_ids for hit in candidate):
            rows, action = candidate, "group-reviewed"
    return {**base, "status": "parcel-view", "action": action, "rows": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--limit", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        result = view(args.db, args.query, limit=args.limit)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "parcel-view" else 2


if __name__ == "__main__":
    raise SystemExit(main())
