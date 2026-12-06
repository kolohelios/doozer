"""Check saved exceptions against the reviewed print-studio fixture, offline."""

import argparse
from hashlib import sha256
from itertools import product
import json
from pathlib import Path

from scripts import maintenance_proposer as proposer
from scripts.workbench import ROOT


FIXTURE = ROOT / "experiments/workbench/studio-scope-choice.json"
FIXTURE_SHA256 = "a91b573b1650a85b9633aa33425c673ac30452bcdf2dfde5b988c011d4c92b3f"
MAX_BYTES = 8192
# Independent authored source reading. This is not a parser or an entailment
# model. Refuse a changed fixture instead of transferring the interpretation.
REVIEWED_SCOPE = {"session": "weekend-lab", "phase": "after-bell", "tab": "yellow", "stamp": "not-stamped"}
REVIEWED_DESTINATION = "drying cabinet"
REQUIRED = {
    "handling-note": ("At the weekend print lab, once the final bell has sounded, keep proofs awaiting sign-off "
                      "in the drying cabinet instead. Keep the usual route for all other sleeves.",),
    "lab-key": ("Only yellow-tab sleeves without a release stamp count as proofs awaiting sign-off in the weekend lab.",
                "A release stamp takes precedence over any colored tab."),
}


def digest(raw):
    return sha256(raw).hexdigest()


def witness(source, body, phrase):
    needle = phrase.encode()
    start = body.find(needle)
    if not needle or start < 0 or body.find(needle, start + 1) >= 0:
        raise ValueError("citation is absent or not unique in its source")
    return {"source": source, "start_byte": start, "end_byte": start + len(needle),
            "source_sha256": digest(body), "quote": phrase}


def review(fixture_raw, proposal_raw):
    if digest(fixture_raw) != FIXTURE_SHA256:
        raise ValueError("fixture changed; no reviewed scope available")
    if not 0 < len(proposal_raw) <= MAX_BYTES:
        raise ValueError("proposal byte limit")
    fixture = json.loads(fixture_raw)
    base = {"fixture_sha256": FIXTURE_SHA256, "proposal_sha256": digest(proposal_raw), "canonical_acceptance": False}
    p = proposer.parse_proposal(proposal_raw, max_depth=8)
    if (not isinstance(p, dict) or p.keys() != {"action", "scope", "destination", "reason", "citations"}
            or not isinstance(p["reason"], str) or not p["reason"].strip()):
        raise ValueError("invalid decision envelope")
    if p["action"] in ("hold", "evidence-only"):
        return {**base, "status": "action-not-reviewed"}
    axes = fixture["known_values"]
    scope = p["scope"]
    if (p["action"] != "exception" or not isinstance(scope, dict) or scope.keys() != axes.keys()
            or any(scope[k] not in [*v, "any"] for k, v in axes.items())
            or p["destination"] not in fixture["destinations"]):
        raise ValueError("invalid exception")
    sources = {row["id"]: row["text"].encode() for row in [*fixture["prior"], fixture["incoming"]]}
    citations = []
    if not isinstance(p["citations"], list) or not p["citations"]:
        raise ValueError("missing citations")
    for entry in p["citations"]:
        if (not isinstance(entry, dict) or entry.keys() != {"source", "quote"}
                or not isinstance(entry["source"], str) or entry["source"] not in sources
                or not isinstance(entry["quote"], str) or not entry["quote"].strip()):
            raise ValueError("invalid citation")
        citations.append(witness(entry["source"], sources[entry["source"]], entry["quote"]))
    required = [witness(source, sources[source], phrase) for source, phrases in REQUIRED.items() for phrase in phrases]
    missing = [r for r in required if not any(
        c["source"] == r["source"] and c["start_byte"] <= r["start_byte"] and c["end_byte"] >= r["end_byte"]
        for c in citations)]

    # Compare the set of affected cases, not prose in the proposal's rationale.
    cases = [dict(zip(axes, values, strict=True)) for values in product(*axes.values())]
    extra = [row for row in cases if row != REVIEWED_SCOPE and all(scope[k] in (v, "any") for k, v in row.items())]
    missed = not all(scope[k] in (v, "any") for k, v in REVIEWED_SCOPE.items())
    rejected = bool(missing or extra or missed or p["destination"] != REVIEWED_DESTINATION)
    return {**base, "status": "exception-rejected" if rejected else "matches-reviewed-fixture",
            "missing_support": missing, "outside_reviewed_scope": extra, "misses_reviewed_scope": missed,
            "wrong_destination": p["destination"] != REVIEWED_DESTINATION, "reviewed_witnesses": required}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proposal", type=Path, help="Local saved proposal; input is never rewritten")
    args = parser.parse_args(argv)
    try:
        with args.proposal.open("rb") as stream:
            report = review(FIXTURE.read_bytes(), stream.read(MAX_BYTES + 1))
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "matches-reviewed-fixture" else 2


if __name__ == "__main__":
    raise SystemExit(main())
