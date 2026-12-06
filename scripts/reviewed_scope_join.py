"""Compare one proposed exception with two independently reviewed source facts."""

from hashlib import sha256
from itertools import product
from math import prod


MAX_CASES = 256


def _span(sources, ref):
    source, quote = ref["source"], ref["quote"]
    body, part = sources[source].encode(), quote.encode()
    start = body.find(part)
    if not part.strip() or start < 0 or body.find(part, start + 1) >= 0:
        raise ValueError("quotation missing or ambiguous")
    return {"source": source, "quote": quote, "start_byte": start, "end_byte": start + len(part),
            "source_sha256": sha256(body).hexdigest()}


def _expand(axes, scope):
    if not isinstance(scope, dict) or set(scope) - set(axes):
        raise ValueError("unknown selector")
    groups = []
    for axis, domain in axes.items():
        values = scope.get(axis, domain)
        if (not isinstance(values, list) or not values
                or any(not isinstance(v, str) or v not in domain for v in values)
                or len(values) != len(set(values))):
            raise ValueError("invalid selector values")
        groups.append(values)
    return set(product(*groups))


def review(axes, sources, classification, notice, proposal):
    """Join trusted, complete facts for a closed fixture; never infer facts from quotes.

    A classification is a union of selector rows for one named class. A notice
    targets that class with an additional selector and a destination. A proposal
    uses the studio-style exact-or-`any` selector; no repair or write follows.
    """
    if not axes or any(not isinstance(v, list) or not v or
                       any(not isinstance(x, str) or not x or x == "any" for x in v)
                       or len(set(v)) != len(v) for v in axes.values()):
        raise ValueError("invalid closed domain")
    if prod(map(len, axes.values())) > MAX_CASES:
        raise ValueError("case bound exceeded")
    base = {"canonical_acceptance": False}
    if (not classification["class"] or classification["class"] != notice["class"]
            or not classification["rows"] or not notice["destination"]):
        return {**base, "status": "unresolved-reviewed-join"}
    required = []
    for fact in (classification, notice):
        if not fact["witnesses"]:
            raise ValueError("reviewed fact has no source witness")
        for ref in fact["witnesses"]:
            # A repeated quote in a changed whole source does not renew a review.
            if ref["source"] not in sources or sha256(sources[ref["source"]].encode()).hexdigest() != ref["source_sha256"]:
                return {**base, "status": "source-binding-mismatch", "source": ref["source"]}
            required.append(_span(sources, ref))
    members = set().union(*(_expand(axes, row) for row in classification["rows"]))
    supported = members & _expand(axes, notice["scope"])
    if not supported:
        return {**base, "status": "unresolved-reviewed-join"}
    if proposal["action"] != "exception":
        return {**base, "status": "action-not-reviewed"}
    scope = proposal["scope"]
    if not isinstance(scope, dict) or set(scope) != set(axes):
        raise ValueError("proposal must name every axis")
    affected = _expand(axes, {key: [value] for key, value in scope.items() if value != "any"})
    if not isinstance(proposal["citations"], list) or not proposal["citations"]:
        raise ValueError("missing citations")
    citations = []
    for ref in proposal["citations"]:
        if (not isinstance(ref, dict) or set(ref) != {"source", "quote"}
                or not isinstance(ref["source"], str) or ref["source"] not in sources
                or not isinstance(ref["quote"], str)):
            raise ValueError("invalid proposal citation")
        citations.append(_span(sources, ref))
    missing = [r for r in required if not any(
        c["source"] == r["source"] and c["start_byte"] <= r["start_byte"] and c["end_byte"] >= r["end_byte"]
        for c in citations)]
    extra, omitted = affected - supported, supported - affected
    wrong = notice["destination"] != proposal["destination"]

    def rows(cases):
        return [dict(zip(axes, row, strict=True)) for row in sorted(cases)]

    return {**base, "status": "exception-rejected" if missing or extra or omitted or wrong else "matches-reviewed-join",
            "reviewed_cases": rows(supported), "outside_reviewed_scope": rows(extra), "missed_cases": rows(omitted),
            "missing_support": missing, "wrong_destination": wrong, "reviewed_witnesses": required}
