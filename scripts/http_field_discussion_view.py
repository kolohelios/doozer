"""Read reviewed Problem Details cutoffs without generation or intake."""

import argparse
from hashlib import sha256
import json

from scripts import standards_replay as replay


CAPTURE = "3bf70034dc78e227d076ef234062161a5906b184928c9f1882efd87a71b8ff58"
CUTOFFS = {"checkpoint-03": "2023-01-24T12:00:00Z", "checkpoint-04": "2023-01-25T12:00:00Z"}
BOUNDARIES = {"before-proposal": "2023-01-24T23:06:19Z", "proposal-visible": "2023-01-24T23:06:20Z",
              "before-reply": "2023-01-25T07:42:01Z", "reply-visible": "2023-01-25T07:42:02Z",
              "before-draft-upload": "2023-01-27T02:05:41Z", "draft-upload": "2023-01-27T02:05:42Z"}
RELEASE_CUTOFFS = {"before-rfc-availability": "2023-08-01T04:38:03Z", "rfc-available": "2023-08-01T04:38:04Z"}
DRAFT, NEXT_DRAFT, RFC, RELEASE = "draft-04", "draft-05", "rfc7807", "rfc9457"
PROPOSAL, REPLY = "g67-c-1402805495", "g67-c-1403213007"
# Exact retained ranges from the reviewed placement and draft transition.
RANGES = {
    RFC: (6896, 12599, "2985de83e31481ea037496ad3785614654e07495bcb3897c425d78809e03e671"),
    RELEASE: (14974, 15921, "b73b022fa130d43d8900c9c7ba62e1f82ce488dddd915445c202e40325a535b0"),
    DRAFT: (18788, 20617, "05a05332403a52f7ae6549b9a17e0f990da6836ad831400d0df9439fbbcb595b"),
    NEXT_DRAFT: (17343, 21420, "62ba2af944030fcb3cb718e8496503df52c5601658edfb7fff2af4c95aa8c120"),
    PROPOSAL: (0, 70, "caf3620fec6a153ca900bd758932fa4b0fe6d4d803a7a22665c6cb4a62e737df"),
    REPLY: (0, 2325, "84d555c6d11e1e4ba1e5e82eeb771b54ace77b7f5b47f792d462f76e009c5845"),
}
TASKS = ("draft", "discussion", "both", "published")
REVIEWED_CUTOFFS = CUTOFFS | BOUNDARIES | RELEASE_CUTOFFS


def _retained_bytes(source, start, end, digest):
    for excerpt in source["excerpts"]:
        offset = excerpt["startByte"]
        if offset <= start < end <= excerpt["endByte"]:
            raw = excerpt["text"].encode()[start - offset:end - offset]
            if sha256(raw).hexdigest() == digest:
                return raw
    raise ValueError("reviewed source range not retained at this cutoff")


def _reference(source, meta, key):
    start, end, digest = RANGES[key]
    _retained_bytes(source, start, end, digest)
    return {"source_id": key, "source_sha256": meta["bodySHA256"], "startByte": start,
            "endByte": end, "sha256": digest,
            **{k: source[k] for k in ("anchor", "attribution", "versionNotBefore", "availabilityBasis")}}


def _load_reviewed():
    capture, plan = replay.load()
    if plan["captureSHA256"] != CAPTURE:
        raise ValueError("reviewed Problem Details capture changed")
    return capture, plan


def _check_task(checkpoint_id, task):
    if checkpoint_id not in REVIEWED_CUTOFFS or task not in TASKS:
        raise ValueError("requires a reviewed Problem Details cutoff and task")
    if checkpoint_id in RELEASE_CUTOFFS and task != "published":
        raise ValueError("release cutoffs only review the published reference, not the latest draft or discussion")


def _view(capture, plan, checkpoint_id, task):
    _check_task(checkpoint_id, task)
    as_of = REVIEWED_CUTOFFS[checkpoint_id]
    if checkpoint_id in CUTOFFS:
        checkpoint, = [row for row in plan["checkpoints"] if row["id"] == checkpoint_id]
        if checkpoint["asOf"] != as_of:
            raise ValueError("reviewed cutoff changed")
    sources, gaps, _ = replay.select_sources(capture, as_of)
    originals = {row["id"]: row for row in capture["sources"]}

    def references(*keys):
        return [_reference(sources[key], originals[key], key) for key in keys]

    rows = []
    if task == "published":
        if RELEASE in sources:
            rows.append({"kind": "published-reference", "text":
                         "RFC 9457 is the published reference in this view. Its section 3.2 leads into section 4 without "
                         "the standalone Problem HTTP field definition proposed in the earlier draft. "
                         "This does not establish what any implementation deploys.",
                         "references": references(RELEASE), "historical_rfc_reference": references(RFC)[0]})
        else:
            rows.append({"kind": "published-reference", "text":
                         "RFC 7807 is the published reference in this view. It does not define the proposed Problem HTTP field.",
                         "references": references(RFC)})
    if task in ("draft", "both"):
        if NEXT_DRAFT in sources:
            rows.append({"kind": "published-reference-and-working-draft", "text":
                         "RFC 7807 does not define the proposed Problem HTTP field. In draft 05, section 3.2 leads "
                         "into section 4, Defining New Problem Types; the standalone field proposal from draft 04 is omitted. "
                         "This is a working-draft change, not a published rule or a prohibition on headers or trailers.",
                         "references": references(RFC, NEXT_DRAFT), "historical_draft_reference": references(DRAFT)[0]})
        else:
            rows.append({"kind": "published-reference-and-working-draft", "text":
                         "RFC 7807 does not define the proposed Problem HTTP field. Draft 04 §4 proposes a limited "
                         "Dictionary Structured Field for problem details in HTTP headers or trailers; it is not a published requirement.",
                         "references": references(RFC, DRAFT)})
    status, hold = "reviewed-view", None
    if task in ("discussion", "both"):
        if PROPOSAL not in sources:
            status = "discussion-view-withheld"
            hold = "The selected discussion view is not supported at this cutoff. This is not a claim that no discussion occurred."
        elif REPLY not in sources:
            rows.append({"kind": "attributed-discussion", "text":
                         "One participant proposed removal and possible separate reintroduction. "
                         "The proposal does not change draft 04 or establish consensus or an adopted replacement.",
                         "references": references(PROPOSAL)})
            status = "partial-discussion"
            hold = "The selected excerpts support the proposal, not a response to it at this cutoff."
        else:
            rows.append({"kind": "attributed-discussion", "text":
                         "One participant proposed removal and possible separate reintroduction. Another conditionally accepted "
                         "removal if it was the only thing holding up publication, expressed disappointment, and discussed Link header syntax. "
                         "This does not change draft 04 or establish consensus, an adopted replacement, or the actual reason for publication timing.",
                         "references": references(PROPOSAL, REPLY)})
    return {"as_of": as_of, "task": task, "rows": rows, "status": status, "hold": hold,
            "unavailable_context": gaps, "notice": plan["notice"],
            "boundary": "Selected retained excerpts only. Historical visibility is conditional; discussion is not guidance."}


def view(checkpoint_id, task):
    _check_task(checkpoint_id, task)
    return _view(*_load_reviewed(), checkpoint_id, task)


def _view_references(view):
    refs = {}
    for row in view["rows"]:
        refs.update((ref["source_id"], (row["kind"], ref)) for ref in row["references"])
        for field, role in (("historical_draft_reference", "historical-working-draft"),
                            ("historical_rfc_reference", "historical-published-reference")):
            if historical := row.get(field):
                refs[historical["source_id"]] = (role, historical)
    return refs


def _reference_changes(before, after):
    old, new = (_view_references(view) for view in (before, after))
    changes = []
    for source in sorted(old.keys() | new.keys()):
        before_role, before_ref = old.get(source, (None, None))
        after_role, after_ref = new.get(source, (None, None))
        if (before_role, before_ref) == (after_role, after_ref):
            continue
        changes.append({"source_id": source, "before_role": before_role, "after_role": after_role,
                        "exact_reference_unchanged": before_ref == after_ref if before_ref and after_ref else None})
    return changes


def open_source(checkpoint_id, task, source_id):
    """Open the exact locator on this side only, not any occurrence of the source."""
    _check_task(checkpoint_id, task)
    capture, plan = _load_reviewed()
    report = _view(capture, plan, checkpoint_id, task)
    refs = _view_references(report)
    result = {"as_of": report["as_of"], "task": task, "notice": report["notice"],
              "boundary": "Literal retained range of a selected record, not an authority judgment."}
    if source_id not in refs:
        return {**result, "status": "not-in-selected-view"}
    role, ref = refs[source_id]
    source, = (source for source in capture["sources"] if source["id"] == source_id)
    quote = _retained_bytes(source, ref["startByte"], ref["endByte"], ref["sha256"]).decode()
    return {**result, "status": "source-span", "view_role": role, "reference": ref, "quote": quote}


def compare(before_id, after_id, *, task="both"):
    """Compare the same reviewed task using a single capture."""
    if task not in ("both", "published"):
        raise ValueError("comparison requires --task both or --task published")
    for key in (before_id, after_id):
        _check_task(key, task)
    if replay.instant(REVIEWED_CUTOFFS[before_id]) >= replay.instant(REVIEWED_CUTOFFS[after_id]):
        raise ValueError("compare cutoffs in strictly increasing time order")
    capture, plan = _load_reviewed()
    before, after = (_view(capture, plan, key, task) for key in (before_id, after_id))
    result = {"status": "compared", "before": before, "after": after,
              "reference_changes": _reference_changes(before, after),
              "published_reference_unchanged": before["rows"][0]["references"][0] == after["rows"][0]["references"][0],
              "boundary": "Compares the reviewed rows and conditional excerpt visibility, not edit history or authority."}
    if task == "published":
        return result

    def discussion_refs(side):
        return {ref["source_id"]: ref for row in side["rows"] if row["kind"] == "attributed-discussion"
                for ref in row["references"]}

    old, new = discussion_refs(before), discussion_refs(after)
    return {**result, "draft_row_unchanged": before["rows"][0] == after["rows"][0],
            "discussion_row_unchanged": (before["rows"][1:] == after["rows"][1:] if old and new else None),
            "added_discussion_references": [key for key in new if key not in old]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cutoff", choices=tuple(REVIEWED_CUTOFFS), required=True)
    parser.add_argument("--task", choices=TASKS, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--from-cutoff", choices=tuple(REVIEWED_CUTOFFS), help="Compare with an earlier cutoff; use --task both or published")
    mode.add_argument("--open-source", metavar="ID", help="Open a cited retained range in the selected view")
    args = parser.parse_args(argv)
    try:
        if args.open_source is not None:
            result = open_source(args.cutoff, args.task, args.open_source)
        elif args.from_cutoff:
            result = compare(args.from_cutoff, args.cutoff, task=args.task)
        else:
            result = view(args.cutoff, args.task)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in ("compared", "reviewed-view", "source-span") else 2


if __name__ == "__main__":
    raise SystemExit(main())
