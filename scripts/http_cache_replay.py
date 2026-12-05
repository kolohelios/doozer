"""Replay an authored HTTP caching reader check against pinned, local originals."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from scripts import source_inbox as inbox, workbench as wb


INVENTORY = wb.ROOT / "corpus/standards/web-standards-inventory.cue"
HISTORY = "https://datatracker.ietf.org/doc/draft-ietf-httpbis-cache/history/"
RIGHTS = "IETF Trust Legal Provisions 5.0 §3.c.iii, unmodified portions; https://trustee.ietf.org/documents/trust-legal-provisions/tlp-5/"
DEPLOYED = "Behavior of a particular deployed HTTP intermediary"
# Conservative day/month bounds, not asserted publication instants.
CUTS = {
    "rfc7234": ("2014-07-01T00:00:00Z", "After the RFC Editor's June 2014 publication month"),
    "draft-cache-13": ("2020-12-15T00:00:00Z", f"After the revision 13 upload date listed in {HISTORY}"),
    "draft-cache-19": ("2021-09-13T00:00:00Z", f"After the revision 19 upload date listed in {HISTORY}"),
    "rfc9111": ("2022-07-01T00:00:00Z", "After the RFC Editor's June 2022 publication month"),
}
SECTIONS = {
    "rfc7234": (("5.2.2.3", "no-store"),),
    "draft-cache-13": (("5.2.2.2", "must-understand"), ("5.2.2.4", "no-store")),
    "draft-cache-19": (("5.2.2.3", "must-understand"), ("5.2.2.5", "no-store")),
    "rfc9111": (("3", "Storing Responses in Caches"), ("5.2.2.3", "must-understand"), ("5.2.2.5", "no-store")),
}
# Authored interpretations for this development run, not automatically extracted rules.
VIEWS = {
    "rfc7234": "RFC 7234 prohibits storage of the immediate request or response under response no-store, for both private and shared caches. Its no-store section does not state a must-understand exception.",
    "draft-cache-13": "Draft 13 proposes limiting storage to caches that understand and conform to the status code's requirements. It does not state the exception to no-store in the selected sections.",
    "draft-cache-19": "Draft 19 proposes pairing must-understand with no-store and recommends ignoring no-store only for a cache that implements must-understand and understands and conforms to the status code's caching requirements.",
    "rfc9111": "RFC 9111 recommends sending no-store with must-understand. A cache implementing must-understand should ignore no-store when it understands and implements the response status code's caching requirements. Ignoring no-store does not itself establish that the response can be stored; other applicable requirements still matter.",
}


def _section(data, heading, next_heading):
    hits = list(re.finditer(rb"(?m)^" + re.escape(heading) + rb"[ \t]*$", data))
    if len(hits) != 1:
        raise ValueError(f"expected one exact heading: {heading.decode()}")
    start = hits[0].start()
    remainder = data[hits[0].end():]
    end = re.search(next_heading, remainder, re.MULTILINE)
    if end is None:
        raise ValueError(f"no ending heading after {heading.decode()}")
    payload = data[start:hits[0].end() + end.start()].rstrip(b"\r\n")
    return {"startByte": start, "endByte": start + len(payload), "sha256": sha256(payload).hexdigest(), "text": payload.decode()}


def _load(input_dir):
    scout = wb.export_cue([INVENTORY])["webStandardsScout"]
    arc, = (row for row in scout["candidates"] if row["id"] == "http-cache-must-understand")
    if [row["id"] for row in arc["artifacts"]] != list(CUTS):
        raise ValueError("HTTP caching source selection changed")
    inventory_sha = sha256(INVENTORY.read_bytes()).hexdigest()
    originals, records = {}, {}
    for artifact in arc["artifacts"]:
        key = artifact["id"]
        with (input_dir / (key + ".txt")).open("rb") as stream:
            raw = stream.read(artifact["bytes"] + 1)
        if (len(raw), sha256(raw).hexdigest()) != (artifact["bytes"], artifact["sha256"]):
            raise ValueError(f"pinned original mismatch: {key}")
        originals[key] = raw
        excerpts = [_section(raw, f"{number}.  {title}".encode(), rb"^\d+(?:\.\d+)*\.  [A-Za-z]")
                    for number, title in SECTIONS[key]]
        notice = _section(raw, b"Copyright Notice", rb"^Table of Contents[ \t]*$")["text"]
        availability, basis = CUTS[key]
        records[key] = {"kind": "document", "text": "\n\n".join(row["text"] for row in excerpts), "excerpts": excerpts,
                        "anchor": artifact["url"], "scope": key,
                        "origin": {"artifact": key, "kind": artifact["kind"], "bodySHA256": artifact["sha256"],
                                   "bodyBytes": artifact["bytes"], "captureSHA256": inventory_sha,
                                   "versionNotBefore": availability, "availabilityBasis": basis,
                                   "attribution": f"IETF HTTP Working Group / {key}", "thread": None,
                                   "rights": RIGHTS, "legalNotice": notice}}
    return arc, originals, records


def _commit(db, position, key, record):
    inbox.receive(db, key, record)
    claim = {"id": key + "-view", "scope": key, "text": VIEWS[key], "attribution": "inferred",
             "evidence": [{"source": key, "quote": row["text"]} for row in record["excerpts"]]}
    patch = {"baseRevision": position, "rationale": "Retain a source-scoped authored interpretation for the replay.",
             "operations": [{"op": "add", "assertion": claim}],
             "accounting": {key: {"mode": "represented", "claims": [claim["id"]], "reason": "Source-scoped interpretation."}}}
    inbox.commit(db, "replay-" + key, base_position=position, batch=[key], patch=patch,
                 analysis={"assertions": [claim]}, route={"action": "analyze"})


def _read(db, record, raw, key, position):
    evidence = inbox.evidence(db, key + "-view", at_position=position, locate_quotes=True)
    if evidence["status"] != "active-claim" or evidence["claim"]["scope"] != key:
        raise ValueError(f"reader lost source scope: {key}")
    verified = []
    for cite, excerpt in zip(evidence["citations"], record["excerpts"], strict=True):
        span = {field: excerpt[field] for field in ("startByte", "endByte")}
        literal = raw[span["startByte"]:span["endByte"]]
        if (cite["source"] != key or cite["anchor"] != record["anchor"] or cite["coverage"] != "processed"
                or cite["quote_locations"]["matches"] != [span] or cite["quote"].encode() != literal):
            raise ValueError(f"citation failed direct verification: {key}")
        verified.append({**span, "anchor": cite["anchor"], "sha256": sha256(literal).hexdigest()})
    return {"source": key, "kind": record["origin"]["kind"], "answer": evidence["claim"]["text"], "citations": verified}


def replay(input_dir):
    arc, originals, records = _load(input_dir)
    checkpoints = []
    with TemporaryDirectory(prefix="doozer-http-cache-") as directory:
        db = Path(directory) / "inbox.sqlite"
        for position, (key, record) in enumerate(records.items()):
            _commit(db, position, key, record)
        for position, key in enumerate(records, start=1):
            future = list(records)[position:]
            if any(inbox.show_source(db, later, at_position=position)["status"] != "not-in-prefix"
                   or inbox.evidence(db, later + "-view", at_position=position)["status"] != "unknown-claim"
                   for later in future):
                raise ValueError(f"future source or guidance visible at {key}")
            selected = _read(db, records[key], originals[key], key, position)
            published = "rfc9111" if key == "rfc9111" else "rfc7234"
            absent = inbox.browse(db, DEPLOYED, at_position=position)
            if absent["status"] != "no-matching-knowledge" or absent["claims"]:
                raise ValueError(f"unexpected deployment claim at {key}")
            checkpoint = {"cutoff": CUTS[key][0], "position": position, "selected": selected,
                          "published_source": published, "deployment_answer": "Not established by the selected standards."}
            if key != published:
                checkpoint["published_view"] = _read(db, records[published], originals[published], published, position)
            checkpoints.append(checkpoint)
    return {"status": "authored-replay-not-semantic-evaluation", "questions": arc["questions"],
            "originals": arc["artifacts"], "checkpoints": checkpoints,
            "boundary": "Selected versions only; no intervening versions, discussion, implementation evidence or model calls."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    print(json.dumps(replay(args.input_dir), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
