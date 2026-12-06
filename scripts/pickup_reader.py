"""Read-only pickup fixture: preserve routes outside an unresolved class."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from scripts import reviewed_scope_join as join
from scripts.workbench import ROOT


FIXTURE = ROOT / "experiments/workbench/pickup-fact-extraction.json"
FIXTURE_SHA256 = "558e74465e440add87904ef5f7e8d44238781b17161d4e2ffd95f9764cb99866"
STAGES = ("unreviewed", "notice", "both")
SOURCE_IDS = ("route-notice", "pickup-key")
SOURCE_LIMIT = 8192
REPLACEMENT_KEY = (
    "At the library counter a printed token is enough for a verified pickup, whether or not it is signed. "
    "A handwritten token does not qualify there. At the mobile booth, only printed tokens signed by the booth lead "
    "qualify as verified pickups. Handwritten tokens do not qualify at the mobile booth."
)
REPLACEMENT_KEY_SHA256 = "f9d52015e99228f7055214912e57fd372659e93390c3b334eb6fdf74548449ec"


def _project(raw, query, *, stage, current=None):
    if sha256(raw).hexdigest() != FIXTURE_SHA256:
        raise ValueError("pickup fixture changed; no source review transfers")
    if stage not in STAGES:
        raise ValueError("unknown review stage")
    data = json.loads(raw)
    axes = data["axes"]
    # Omitting a query axis means unknown, not that the rule ignores it.
    cases = join._expand(axes, {k: [v] for k, v in query.items()})
    pinned = {row["id"]: row["text"].encode() for row in data["sources"]}
    blobs = pinned if current is None else current
    if set(blobs) - set(SOURCE_IDS):
        raise ValueError("unknown pickup source")
    selected = {"unreviewed": (), "notice": ("route-notice",), "both": SOURCE_IDS}[stage]
    replacement = REPLACEMENT_KEY.encode()
    if sha256(replacement).hexdigest() != REPLACEMENT_KEY_SHA256:
        raise ValueError("replacement key changed; no source review transfers")
    known_bodies = {"route-notice": (pinned["route-notice"],),
                    "pickup-key": (pinned["pickup-key"], replacement)}
    statuses, sources = {}, {}
    for id_ in SOURCE_IDS:
        body = blobs.get(id_)
        if body is None:
            statuses[id_] = "unavailable"
            continue
        if not isinstance(body, bytes) or not 0 < len(body) <= SOURCE_LIMIT:
            raise ValueError("invalid pickup source bytes or size")
        sources[id_] = body.decode("utf-8")
        statuses[id_] = ("changed" if body not in known_bodies[id_] else "reviewed" if id_ in selected else "not-reviewed")

    def cite(id_, quote=None):
        ref = join._span(sources, {"source": id_, "quote": sources[id_] if quote is None else quote})
        return {**ref, "source_status": statuses[id_]}

    context = [cite(id_) for id_ in SOURCE_IDS if id_ in sources]
    notice_reviewed = statuses["route-notice"] == "reviewed"
    key_reviewed = statuses["pickup-key"] == "reviewed"
    if notice_reviewed:
        before = cite("route-notice", "Until the closing chime, keep using the service counter.")
        after = cite("route-notice", "Pickups that have not been verified still go to the service counter.")
        exception = cite("route-notice", "Once it sounds, collect verified pickups from the reserve shelf. This applies at both locations.")
    if key_reviewed:
        key = cite("pickup-key")
    # Independent interpretations of this exact synthetic fixture. These are
    # selected as review controls, never promoted from a saved model response.
    in_window = join._expand(axes, {"phase": ["after-chime"]})
    members = set()
    if key_reviewed:
        # Separate authored readings of the two exact keys. Never use the
        # old class for a changed key or treat processing as a new review.
        mobile_token = "printed" if sources["pickup-key"] == REPLACEMENT_KEY else "handwritten"
        members = (join._expand(axes, {"location": ["library"], "token": ["printed"]})
                   | join._expand(axes, {"location": ["mobile"], "token": [mobile_token], "endorsement": ["lead-signed"]}))
    branches = []
    for case in sorted(cases):
        when = dict(zip(axes, case, strict=True))
        if not notice_reviewed:
            answer = {"status": "unresolved", "reason": "routing-not-reviewed", "evidence": context}
        elif case not in in_window:
            answer = {"status": "routed", "destination": "service counter", "evidence": [before]}
        elif not key_reviewed:
            answer = {"status": "unresolved", "reason": "classification-not-reviewed",
                      "evidence": [exception, *(ref for ref in context if ref["source"] == "pickup-key")]}
        elif case in members:
            answer = {"status": "routed", "destination": "reserve shelf", "evidence": [exception, key]}
        else:
            answer = {"status": "routed", "destination": "service counter", "evidence": [after, key]}
        branches.append({"when": when, **answer})
    return {"stage": stage, "fixture_sha256": FIXTURE_SHA256, "conditional": len(branches) > 1,
            "source_status": statuses, "branches": branches, "canonical_acceptance": False,
            "boundary": "Fixture-only source review control; unresolved evidence is not guidance."}


def project(query, *, stage="unreviewed", current=None):
    """Use pinned originals by default; explicit current bytes never fall back."""
    return _project(FIXTURE.read_bytes(), query, stage=stage, current=current)


def _read_sources(directory):
    snapshots = {}
    for id_ in SOURCE_IDS:
        try:
            with (directory / (id_ + ".txt")).open("rb") as stream:
                snapshots[id_] = stream.read(SOURCE_LIMIT + 1)
        except FileNotFoundError:
            continue
    return snapshots


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=STAGES, default="unreviewed", help="Select an authored review control (default: no reviewed facts)")
    parser.add_argument("--source-dir", type=Path, help="Use current .txt source snapshots; missing files are unavailable")
    for axis, values in json.loads(FIXTURE.read_bytes())["axes"].items():
        parser.add_argument("--" + axis, choices=values, help="Omit if unknown")
    args = vars(parser.parse_args(argv))
    stage, directory = args.pop("stage"), args.pop("source_dir")
    try:
        current = None if directory is None else _read_sources(directory)
        report = project({k: v for k, v in args.items() if v is not None}, stage=stage, current=current)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
