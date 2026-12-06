"""Check saved exceptions against the reviewed print-studio fixture, offline."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts import maintenance_proposer as proposer, reviewed_scope_join
from scripts.workbench import ROOT


FIXTURE = ROOT / "experiments/workbench/studio-scope-choice.json"
FIXTURE_SHA256 = "a91b573b1650a85b9633aa33425c673ac30452bcdf2dfde5b988c011d4c92b3f"
MAX_BYTES = 8192
# Independent authored source reading. This is not a parser or an entailment
# model. Refuse a changed fixture instead of transferring the interpretation.
REQUIRED = {
    "handling-note": ("At the weekend print lab, once the final bell has sounded, keep proofs awaiting sign-off "
                      "in the drying cabinet instead. Keep the usual route for all other sleeves.",),
    "lab-key": ("Only yellow-tab sleeves without a release stamp count as proofs awaiting sign-off in the weekend lab.",
                "A release stamp takes precedence over any colored tab."),
}


def digest(raw):
    return sha256(raw).hexdigest()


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
    sources = {row["id"]: row["text"] for row in [*fixture["prior"], fixture["incoming"]]}

    def witnesses(source):
        return [{"source": source, "source_sha256": digest(sources[source].encode()), "quote": phrase}
                for phrase in REQUIRED[source]]

    classification = {"class": "proof-awaiting-signoff", "rows": [
        {"session": ["weekend-lab"], "tab": ["yellow"], "stamp": ["not-stamped"]}], "witnesses": witnesses("lab-key")}
    notice = {"class": "proof-awaiting-signoff", "scope": {"session": ["weekend-lab"], "phase": ["after-bell"]},
              "destination": "drying cabinet", "witnesses": witnesses("handling-note")}
    result = reviewed_scope_join.review(axes, sources, classification, notice, p)
    if result["status"] == "matches-reviewed-join":
        result["status"] = "matches-reviewed-fixture"
    return {**base, **result, "misses_reviewed_scope": bool(result.get("missed_cases"))}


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
