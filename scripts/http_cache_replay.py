"""Replay an authored HTTP caching reader check against pinned, local originals."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from scripts import source_inbox as inbox, workbench as wb


INVENTORY = wb.ROOT / "corpus/standards/web-standards-inventory.cue"
HISTORY_INVENTORY = wb.ROOT / "corpus/standards/http-cache-history.cue"
EDITORIAL_CUTOFF = "2021-01-09T00:00:00Z"
DRAFT_14 = "draft-cache-14"
UPLOAD_CUTOFF = "2021-01-13T00:00:00Z"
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
READER_QUESTIONS = (
    "What guidance do the selected sources establish about no-store? Distinguish a published rule from an edit or draft.",
    "Do these sources establish what a particular deployed intermediary will do?",
)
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
    DRAFT_14: "Draft 14 recommends pairing must-understand with no-store. A cache that implements must-understand should ignore no-store only if it understands and conforms to the status code's caching requirements. The changelog links the change to compatibility with existing implementations.",
    "draft-cache-19": "Draft 19 proposes pairing must-understand with no-store and recommends ignoring no-store only for a cache that implements must-understand and understands and conforms to the status code's caching requirements.",
    "rfc9111": (
        "By default, RFC 9111 response no-store forbids both private and shared caches from storing any part of the "
        "immediate request or response, or using the response to satisfy another request. "
        "A response carrying must-understand should also carry no-store. When both are present, a cache that "
        "implements must-understand should ignore no-store if it understands and implements the status code's "
        "caching requirements. Ignoring no-store does not itself make the response cacheable; other applicable "
        "storage requirements still matter. The directive is not a reliable or sufficient privacy guarantee."
    ),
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


def _pinned(path, size, digest, key):
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    if (len(raw), sha256(raw).hexdigest()) != (size, digest):
        raise ValueError(f"pinned original mismatch: {key}")
    return raw


def _verified_span(raw, span):
    start, end = span["startByte"], span["endByte"]
    if not 0 <= start < end <= len(raw) or sha256(raw[start:end]).hexdigest() != span["sha256"]:
        raise ValueError("pinned history passage mismatch")
    return {**span, "text": raw[start:end].decode()}


def _record(artifact, excerpts, notice, cutoff, basis, inventory_sha):
    key = artifact["id"]
    return {"kind": "document", "text": "\n\n".join(row["text"] for row in excerpts), "excerpts": excerpts,
            "anchor": artifact["url"], "scope": key,
            "origin": {"artifact": key, "kind": artifact["kind"], "bodySHA256": artifact["sha256"],
                       "bodyBytes": artifact["bytes"], "captureSHA256": inventory_sha,
                       "versionNotBefore": cutoff, "availabilityBasis": basis,
                       "attribution": f"IETF HTTP Working Group / {key}", "thread": None,
                       "rights": RIGHTS, "legalNotice": notice}}


def _transition(history_dir, *, include_draft=True):
    history = wb.export_cue([HISTORY_INVENTORY])["httpCacheHistory"]
    draft, = (row for row in history["revisions"] if row["revision"] == 14)
    edit = history["editorialRecord"]
    if (history["firstInWindow"] != 14 or not draft["exceptionStated"] or draft["uploadDay"] != "2021-01-12"
            or not edit["mergeAt"] < EDITORIAL_CUTOFF < f"{draft['uploadDay']}T00:00:00Z" < UPLOAD_CUTOFF):
        raise ValueError("reviewed January transition changed")
    patch = _pinned(history_dir / "commit-b9ad0d2.patch", edit["patchBytes"], edit["patchSHA256"], "editorial patch")
    _verified_span(patch, edit["technicalSpan"])
    # The patch may contain contact metadata; only its technical locator is returned.
    editorial = {"pull": edit["pull"], "merge_at": edit["mergeAt"], "anchor": edit["patch"],
                 "original_sha256": edit["patchSHA256"], **edit["technicalSpan"],
                 "answer": "The merged edit adds a conditional no-store exception. This is an editorial change, not a draft upload or RFC publication."}
    if not include_draft:
        return None, editorial
    raw = _pinned(history_dir / "draft-ietf-httpbis-cache-14.txt", draft["bytes"], draft["sha256"], DRAFT_14)
    excerpts = [_verified_span(raw, draft[label]) for label in ("mustUnderstand", "changeLog")]
    notice = _section(raw, b"Copyright Notice", rb"^Table of Contents[ \t]*$")["text"]
    artifact = {"id": DRAFT_14, "url": history["archivePrefix"] + "14.txt", "kind": "internet-draft",
                "bytes": draft["bytes"], "sha256": draft["sha256"]}
    record = _record(artifact, excerpts, notice, UPLOAD_CUTOFF,
                     f"After the revision 14 upload date listed in {history['draftHistory']}",
                     sha256(HISTORY_INVENTORY.read_bytes()).hexdigest())
    return (artifact, raw, record), editorial


def _load(input_dir, as_of):
    scout = wb.export_cue([INVENTORY])["webStandardsScout"]
    arc, = (row for row in scout["candidates"] if row["id"] == "http-cache-must-understand")
    if [row["id"] for row in arc["artifacts"]] != list(CUTS):
        raise ValueError("HTTP caching source selection changed")
    inventory_sha = sha256(INVENTORY.read_bytes()).hexdigest()
    originals, records = {}, {}
    artifacts = []
    for artifact in arc["artifacts"]:
        key = artifact["id"]
        availability, basis = CUTS[key]
        if as_of is not None and availability > as_of:
            continue
        artifacts.append(artifact)
        raw = _pinned(input_dir / (key + ".txt"), artifact["bytes"], artifact["sha256"], key)
        originals[key] = raw
        excerpts = [_section(raw, f"{number}.  {title}".encode(), rb"^\d+(?:\.\d+)*\.  [A-Za-z]")
                    for number, title in SECTIONS[key]]
        notice = _section(raw, b"Copyright Notice", rb"^Table of Contents[ \t]*$")["text"]
        records[key] = _record(artifact, excerpts, notice, availability, basis, inventory_sha)
    return arc["questions"], artifacts, originals, records


def _commit(db, position, key, record):
    inbox.receive(db, key, record)
    claim = {"id": key + "-view", "scope": key, "text": VIEWS[key], "attribution": "inferred",
             "evidence": [{"source": key, "quote": row["text"]} for row in record["excerpts"]]}
    patch = {"baseRevision": position, "rationale": "Retain a source-scoped authored interpretation for the replay.",
             "operations": [{"op": "add", "assertion": claim}],
             "accounting": {key: {"mode": "represented", "claims": [claim["id"]], "reason": "Source-scoped interpretation."}}}
    inbox.commit(db, "replay-" + key, base_position=position, batch=[key], patch=patch,
                 analysis={"assertions": [claim]}, route={"action": "analyze"})


def _section_link(source, anchor, excerpt):
    """Add a reader link without changing the text representation used for offsets."""
    if source not in {"rfc7234", "rfc9111"} or anchor != f"https://www.rfc-editor.org/rfc/{source}.txt":
        return {}
    heading = excerpt["text"].split("\n", 1)[0].rstrip(" \t")
    for number, title in SECTIONS[source]:
        if heading == f"{number}.  {title}":
            return {"section": f"{number} {title}",
                    "section_url": f"https://www.rfc-editor.org/rfc/{source}.html#section-{number}"}
    return {}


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
        verified.append({**span, "anchor": cite["anchor"], "sha256": sha256(literal).hexdigest(),
                         **_section_link(key, cite["anchor"], excerpt)})
    return {"source": key, "kind": record["origin"]["kind"], "answer": evidence["claim"]["text"], "citations": verified}


def _prepare(input_dir, history_dir, as_of):
    if as_of in (EDITORIAL_CUTOFF, UPLOAD_CUTOFF) and history_dir is None:
        raise ValueError("January checkpoints require --history-dir")
    if as_of is not None and as_of not in {EDITORIAL_CUTOFF, UPLOAD_CUTOFF, *(cut for cut, _ in CUTS.values())}:
        raise ValueError("select a recorded UTC checkpoint")
    questions, artifacts, originals, records = _load(input_dir, as_of)
    editorial = None
    if history_dir is not None and (as_of is None or as_of >= EDITORIAL_CUTOFF):
        transition, editorial = _transition(history_dir, include_draft=as_of is None or as_of >= UPLOAD_CUTOFF)
        if transition is not None:
            artifact, originals[DRAFT_14], draft = transition
            artifacts.insert(2, artifact)
            records[DRAFT_14] = draft
            records = {row["id"]: records[row["id"]] for row in artifacts}
    return questions, artifacts, originals, records, editorial


def originals_packet(input_dir, *, as_of, history_dir=None):
    """Show the same selected passages as the authored view, without answers."""
    if as_of is None:
        raise ValueError("the originals packet requires --as-of")
    _, _, _, records, editorial = _prepare(input_dir, history_dir, as_of)
    selected = next(reversed(records))
    # The reader sees the latest selected artifact and the applicable published
    # reference, not additional sections from versions the view does not cite.
    keys = ["rfc7234", selected] if selected not in {"rfc7234", "rfc9111"} else [selected]
    sources = []
    for key in keys:
        record = records[key]
        origin = record["origin"]
        sources.append({"source": key, "kind": origin["kind"], "anchor": record["anchor"],
                        "original_sha256": origin["bodySHA256"], "available_at_checkpoint": origin["versionNotBefore"],
                        "attribution": origin["attribution"], "rights": origin["rights"],
                        "notice": origin["legalNotice"],
                        "excerpts": [{**excerpt, **_section_link(key, record["anchor"], excerpt)}
                                     for excerpt in record["excerpts"]]})
    result = {"status": "originals-reader-packet", "cutoff": as_of, "questions": list(READER_QUESTIONS),
              "sources": sources, "boundary": "Selected original passages only; no implementation evidence or reconstructed discussion."}
    if editorial is not None:
        result["editorial_locator"] = {key: value for key, value in editorial.items() if key != "answer"}
    return result


def replay(input_dir, *, history_dir=None, as_of=None):
    questions, artifacts, originals, records, editorial = _prepare(input_dir, history_dir, as_of)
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
            checkpoint = {"cutoff": records[key]["origin"]["versionNotBefore"], "position": position, "selected": selected,
                          "published_source": published, "deployment_answer": "Not established by the selected standards."}
            if key != published:
                checkpoint["published_view"] = _read(db, records[published], originals[published], published, position)
            if editorial is not None and checkpoint["cutoff"] >= UPLOAD_CUTOFF:
                checkpoint["editorial_edit"] = editorial
            checkpoints.append(checkpoint)
            if key == "draft-cache-13" and editorial is not None:
                checkpoints.append({**checkpoint, "cutoff": EDITORIAL_CUTOFF, "editorial_edit": editorial})
    boundary = ("Selected versions and one verified editorial edit only; no discussion bodies, implementation evidence or model calls."
                if editorial is not None else
                "Selected versions only; no intervening versions, discussion, implementation evidence or model calls.")
    if as_of is not None:
        checkpoint, = (row for row in checkpoints if row["cutoff"] == as_of)
        return {"status": "authored-reader-packet", "questions": list(READER_QUESTIONS),
                "originals": artifacts, "checkpoint": checkpoint, "boundary": boundary}
    return {"status": "authored-replay-not-semantic-evaluation", "questions": questions,
            "originals": artifacts, "checkpoints": checkpoints, "boundary": boundary}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    parser.add_argument("--history-dir", type=Path, help="Also check the January edit and draft 14 from pinned local inputs")
    parser.add_argument("--as-of", help="Print only the reader packet for the given recorded UTC checkpoint")
    parser.add_argument("--originals-only", action="store_true", help="With --as-of, print selected unmodified excerpts instead of the view")
    args = parser.parse_args(argv)
    try:
        render = originals_packet if args.originals_only else replay
        result = render(args.input_dir, history_dir=args.history_dir, as_of=args.as_of)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
