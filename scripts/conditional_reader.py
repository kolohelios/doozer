"""Read-only experiment for a narrow, controlled language of time-scoped instructions."""

import argparse
from dataclasses import dataclass
import json
import re

from scripts import source_inbox as inbox, workbench as wb


# Deliberately full-match: partial interpretation could hide an exception or a negation.
WINDOW = r"(at least|fewer than|exactly|more than|at most) (0|[1-9][0-9]{0,5}) minutes remain before closing"
ROUTE = r"([a-z]+(?:-[a-z]+){0,4})"
CONDITION_FIRST = re.compile(rf"When {WINDOW}, use the {ROUTE}\.")
ROUTE_FIRST = re.compile(rf"Use the {ROUTE} when {WINDOW}\.")
MAX_SCOPED_CLAIMS = 32


@dataclass(frozen=True)
class Rule:
    first: int
    last: int | None
    route: str

    def matches(self, minutes):
        return minutes >= self.first and (self.last is None or minutes <= self.last)


def parse(text):
    if match := CONDITION_FIRST.fullmatch(text):
        comparison, number, route = match.groups()
    elif match := ROUTE_FIRST.fullmatch(text):
        route, comparison, number = match.groups()
    else:
        return None
    n = int(number)
    first, last = {"at least": (n, None), "fewer than": (0, n - 1), "exactly": (n, n),
                   "more than": (n + 1, None), "at most": (0, n)}[comparison]
    return Rule(first, last, route) if last is None or first <= last else None


def _supported_rule(state, claim):
    rule = parse(claim["text"])
    citations = wb.claim_evidence(state, claim["id"], locate_quotes=True)["citations"]
    if rule is None or claim["attribution"] != "expressed":
        return None, "uninterpreted-claim", citations
    if not citations:
        return None, "unsupported-source-context", citations
    for c in citations:
        source = state["received"][c["source"]]
        if (c["coverage"] != "processed" or source["kind"] != "document" or source.get("scope") != claim["scope"]
                or source.keys() & {"excerpts", "replyTo", "derivedFrom"}
                or source["text"] != c["quote"] or parse(c["quote"]) != rule):
            return None, "unsupported-source-context", citations
    return rule, None, citations


def read(state, *, scope, minutes):
    if type(minutes) is not int or minutes < 0:
        raise ValueError("minutes must be a nonnegative whole number")
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("choose an exact reader scope")
    scoped = wb.scoped_claims(state, scope)
    pending = sorted(state["received"].keys() - set(state["processed"]))
    result = {"kind": "controlled-language-reader-projection", "scope": scope, "minutes_before_closing": minutes,
              "revision": state["revision"], "pending_sources": pending, "rows": [], "blockers": [],
              "decision": None}
    if len(scoped) > MAX_SCOPED_CLAIMS:
        return {**result, "status": "claim-limit", "scoped_claim_count": len(scoped)}
    groups = {}
    for key, claim in sorted(scoped.items()):
        rule, reason, citations = _supported_rule(state, claim)
        if reason:
            result["blockers"].append({"claim_id": key, "text": claim["text"], "reason": reason,
                                       "citations": citations})
        elif rule.matches(minutes):
            groups.setdefault(rule, []).append({"claim_id": key, "text": claim["text"], "citations": citations})
    for rule, members in groups.items():
        result["rows"].append({"route": rule.route, "first_minute_inclusive": rule.first,
                               "last_minute_inclusive": rule.last, "members": members})
    routes = {rule.route for rule in groups}
    # Keep known conflicts visible even if some other evidence has not yet been reconciled.
    if len(routes) > 1:
        return {**result, "status": "contested"}
    if pending:
        return {**result, "status": "pending-intake"}
    if result["blockers"]:
        return {**result, "status": "unresolved-interpretation"}
    if not routes:
        return {**result, "status": "not-established-in-this-snapshot"}
    return {**result, "status": "scoped-guidance", "decision": next(iter(routes))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("--scope", required=True, help="Exact scope, not a lexical query")
    parser.add_argument("--minutes", required=True, type=int, help="Whole minutes before closing")
    args = parser.parse_args(argv)
    saved = inbox.snapshot(args.db)
    try:
        result = read(saved["state"], scope=args.scope, minutes=args.minutes)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({**result, "reconciliation_position": saved["reconciliation_position"],
                      "state_sha256": inbox.state_digest(saved["state"])}, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
