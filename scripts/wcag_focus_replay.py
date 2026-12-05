"""Check authored WCAG focus summaries against pinned W3C publications."""

import argparse
from datetime import date, datetime, timezone
from hashlib import sha256
import html
import json
from pathlib import Path
import re

from scripts import workbench as wb


INVENTORY = wb.ROOT / "corpus/standards/wcag-focus.cue"
RECOMMENDATION = "wcag22-rec-20231005"
ANSWERS = {
    "wcag22-wd-20210521": {
        "focus-appearance-minimum": (
            "The draft requires a focus-indicator area with at least 3:1 contrast between focused and unfocused states. "
            "It specifies minimum area and thickness for the permitted shapes, requires 3:1 adjacent contrast or at least "
            "two CSS pixels of thickness, and says author-created content must not fully hide the focused item."
        ),
    },
    "wcag22-cr-20220906": {
        "focus-appearance": "The at-risk draft criterion gives two ways to meet focus-indicator size and contrast requirements, with exceptions for certain user-agent or unmodified indicators.",
        "focus-not-obscured-minimum": "The draft separately requires that author-created content not entirely hide a component when it receives keyboard focus.",
        "focus-not-obscured-enhanced": "The draft says that when a component receives keyboard focus, author-created content must not hide any part of the focus indicator.",
    },
    RECOMMENDATION: {
        "focus-not-obscured-minimum": (
            "Author-created content must not entirely hide a component when it receives keyboard focus. In a configurable "
            "interface, test only the initial positions of content the user can move. User-opened content does not count as "
            "author-created obscuration if the user can reveal the focused component without advancing focus."
        ),
        "focus-not-obscured-enhanced": "When a component receives keyboard focus, author-created content must not hide any part of the component.",
        "focus-appearance": (
            "The visible indicator needs an area at least equivalent to a two-CSS-pixel perimeter of the unfocused "
            "component or sub-component and 3:1 contrast between the same pixels in the two states. Exceptions apply "
            "if the user agent determines the indicator and the author cannot adjust it, or if the author modifies neither "
            "the indicator nor its background color."
        ),
    },
}


# Authored topic associations for these publications, not inferred equivalence.
TOPICS = {
    "focus appearance": ("focus-appearance-minimum", "focus-appearance", "focus-appearance"),
    "minimum obscuration": ("focus-appearance-minimum", "focus-not-obscured-minimum", "focus-not-obscured-minimum"),
    "enhanced obscuration": (None, "focus-not-obscured-enhanced", "focus-not-obscured-enhanced"),
}


def _visible(raw):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", raw.decode())).split())


def _check(raw, artifact):
    key = artifact["id"]
    if (len(raw), sha256(raw).hexdigest()) != (artifact["bytes"], artifact["sha256"]):
        raise ValueError(f"pinned original mismatch: {key}")
    criteria = artifact["criteria"]
    if ([row["fragment"] for row in criteria] != list(ANSWERS[key])
            or len({row["number"] for row in criteria}) != len(criteria)):
        raise ValueError(f"reviewed criterion selection changed: {key}")
    results = []
    for row in criteria:
        fragment, number, title, level = (row[field] for field in ("fragment", "number", "title", "level"))
        start, end = row["startByte"], row["endByte"]
        passage = raw[start:end]
        if not 0 <= start < end <= len(raw) or sha256(passage).hexdigest() != row["sha256"]:
            raise ValueError(f"criterion range mismatch: {key}/{fragment}")
        section = re.match(rb'<section\b[^>]*\bid="' + re.escape(fragment.encode()) + rb'"[^>]*>', passage)
        heading = re.search(rb"<h4\b[^>]*>(.*?)</h4>", passage, re.DOTALL)
        conformance = re.search(rb'<p\b[^>]*\bclass="conformance-level"[^>]*>(.*?)</p>', passage, re.DOTALL)
        label = _visible(heading[1]).removesuffix(" §") if heading else None
        if (not section or not passage.endswith(b"</section>") or label != f"Success Criterion {number} {title}"
                or not conformance or _visible(conformance[1]) != f"(Level {level})"):
            raise ValueError(f"criterion identity mismatch: {key}/{fragment}")
        results.append({"fragment": fragment, "number": number, "title": title, "level": level, "answer": ANSWERS[key][fragment],
                        "citation": {"anchor": f"{artifact['url']}#{fragment}", "startByte": start,
                                     "endByte": end, "sha256": row["sha256"]}})
    return {"source": key, "stage": artifact["stage"], "publication_date": artifact["date"], "criteria": results}


def _comparison(views):
    indexes = [list(ANSWERS).index(view["source"]) for view in views]
    criteria = [{row["fragment"]: row for row in view["criteria"]} for view in views]
    topics, owners = {}, [{}, {}]
    for topic, fragments in TOPICS.items():
        left, right = (side[fragment] if (fragment := fragments[index]) is not None else None
                       for side, index in zip(criteria, indexes, strict=True))
        if left is None and right is None:
            continue
        comparable = left is not None and right is not None
        topics[topic] = {"before": left["fragment"] if left is not None else None,
                         "after": right["fragment"] if right is not None else None,
                         "number_changed": left["number"] != right["number"] if comparable else None,
                         "level_changed": left["level"] != right["level"] if comparable else None}
        for side, row in zip(owners, (left, right), strict=True):
            if row is not None:
                side.setdefault(row["number"], []).append(topic)
    old_topics, new_topics = owners
    changed_coverage = [{"number": number, "before_topics": old_topics[number], "after_topics": new_topics[number]}
                        for number in sorted(old_topics.keys() & new_topics.keys())
                        if old_topics[number] != new_topics[number]]
    return {"topics": topics, "numbers_with_changed_topic_coverage": changed_coverage,
            "boundary": "Authored links between selected criteria, not equivalence or supersession. Null means no selected criterion or no comparison, not universal absence."}


def _obscuration_example(raw, artifact, view):
    """One authored application of the cited criteria, not a page audit."""
    section = artifact.get("conformance")
    if section is None:
        raise ValueError("missing conformance evidence")
    start, end = section["startByte"], section["endByte"]
    passage = raw[start:end]
    if (not 0 <= start < end <= len(raw) or sha256(passage).hexdigest() != section["sha256"]
            or not passage.startswith(b'<section id="cc1">') or not passage.endswith(b"</section>")):
        raise ValueError("conformance range mismatch")
    rows = {row["fragment"]: row for row in view["criteria"]}
    minimum = rows["focus-not-obscured-minimum"]
    enhanced = rows["focus-not-obscured-enhanced"]
    return {
        "scenario": "A fixed author-created overlay hides part, but not all, of a keyboard-focused component. "
                    "The user did not open the overlay, and there is no conforming alternate version.",
        "criteria": [
            {"number": minimum["number"], "level": minimum["level"], "assessment": "met-in-this-example",
             "reason": "The component is not entirely hidden.", "citation": minimum["citation"]},
            {"number": enhanced["number"], "level": enhanced["level"], "assessment": "not-met-in-this-example",
             "reason": "Author-created content hides part of the component.", "citation": enhanced["citation"]},
        ],
        "conformance": {
            "AA": "Not established. Meeting 2.4.11 does not show that the page meets all A and AA criteria and the other conformance requirements.",
            "AAA": "Not met under the stated assumptions: 2.4.12 is a required AAA criterion and there is no conforming alternate version.",
            "citation": {"anchor": artifact["url"] + "#cc1", **section},
        },
        "boundary": "Authored example only; the publications do not establish how any particular page behaves or what an organization committed to.",
    }


def replay(input_dir, *, publication=None, compare=None, partial_obscuration_example=False):
    plan = wb.export_cue([INVENTORY])["wcagFocus"]
    if [row["id"] for row in plan["publications"]] != list(ANSWERS):
        raise ValueError("WCAG publication selection changed")
    if publication is not None and publication not in ANSWERS:
        raise ValueError("unknown WCAG publication")
    if compare is not None:
        order = list(ANSWERS)
        if (publication is not None or len(compare) != 2 or any(key not in ANSWERS for key in compare)
                or order.index(compare[0]) >= order.index(compare[1])):
            raise ValueError("select two distinct WCAG publications in chronological order")
    if partial_obscuration_example and (publication is not None or compare is not None):
        raise ValueError("the partial obscuration example uses only the pinned Recommendation")
    selected = compare if compare is not None else ((publication,) if publication is not None else ANSWERS)
    if partial_obscuration_example:
        selected = (RECOMMENDATION,)
    views = []
    example = None
    for artifact in plan["publications"]:
        key = artifact["id"]
        if key not in selected:
            continue
        with (input_dir / (key + ".html")).open("rb") as stream:
            raw = stream.read(artifact["bytes"] + 1)
        view = _check(raw, artifact)
        views.append(view)
        if partial_obscuration_example:
            example = _obscuration_example(raw, artifact, view)
    result = {"status": "authored-source-check", "questions": plan["questions"], "views": views,
              "organization_answer": "The selected publications do not establish any particular organization's conformance commitment.",
              "boundary": "Selected publications and criteria only; no committee discussion, organization policy, or conformance audit.",
              "rights_reference": plan["terms"]}
    if compare is not None:
        result["comparison"] = _comparison(views)
    if example is not None:
        result["questions"] = ["Does partial obscuration meet the minimum and enhanced criteria?",
                               "What does that establish about AA and AAA conformance?"]
        result["example"] = example
    return result


DECISION_STEPS = (
    ("before", "CRD-WCAG22-20230125.html", "candidate-recommendation-draft", {
        "focus-appearance": ("draft-rule", "The January draft lists Focus Appearance as 2.4.11, Level AA."),
    }),
    ("meeting", "march-minutes.html", "working-group-minutes", {
        "x223": ("reported-concern", "The discussion raises complexity. It does not establish a single agreed reason for the move."),
        "r01": ("resolution", "The working group resolves to move Focus Appearance to Level AAA."),
        "r02": ("resolution-to-explore", "The working group resolves to explore removing the first part and strengthening the second, not to adopt final wording."),
    }),
    ("after", "CRD-WCAG22-20230517.html", "candidate-recommendation-draft", {
        "focus-appearance": ("draft-rule", "The May draft lists Focus Appearance as 2.4.13, Level AAA."),
    }),
)


def _calendar_day(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("expected a calendar date in YYYY-MM-DD form")
    return date.fromisoformat(value)


def _utc_instant(value):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", value):
        raise ValueError("expected a UTC timestamp in YYYY-MM-DDTHH:MM:SSZ form")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _draft_eligible(published, cutoff):
    day = _calendar_day(published)
    # A publication day does not establish visibility at any instant that day.
    return day < cutoff.date() if isinstance(cutoff, datetime) else day <= cutoff


def _archive_evidence(input_dir, source, cutoff, filename, keys):
    received = _utc_instant(source["receivedAt"])
    visible_by = received if isinstance(cutoff, datetime) else received.date()
    if visible_by > cutoff:
        return None
    with (input_dir / filename).open("rb") as stream:
        raw = stream.read(source["bytes"] + 1)
    if (len(raw), sha256(raw).hexdigest()) != (source["bytes"], source["sha256"]):
        raise ValueError(f"pinned original mismatch: {filename}")
    evidence, passages = {}, {}
    for key in (*keys, "receipt"):
        span = source["spans"][key]
        start, end = span["startByte"], span["endByte"]
        passage = raw[start:end]
        if not 0 <= start < end <= len(raw) or sha256(passage).hexdigest() != span["sha256"]:
            raise ValueError(f"archive passage mismatch: {filename}/{key}")
        evidence[key] = {"anchor": source["url"], **span}
        passages[key] = passage
    notice = _visible(passages["receipt"])
    stamp = datetime.strptime(notice, "Received on %A, %d %B %Y %H:%M:%S UTC").replace(tzinfo=timezone.utc)
    if stamp != received:
        raise ValueError(f"archive receipt mismatch: {filename}")
    return evidence, passages


def _minutes_announcement(input_dir, source, cutoff):
    checked = _archive_evidence(input_dir, source, cutoff, "0310.html", ("announcement",))
    if checked is None:
        return None
    evidence, passages = checked
    if f'href="{source["target"]}"'.encode() not in passages["announcement"]:
        raise ValueError("minutes announcement target mismatch")
    return {"kind": source["kind"], "archive_received_at": source["receivedAt"], "target": source["target"],
            "source_sha256": source["sha256"], "citations": evidence,
            "answer": "The archive records an announcement linking to the minutes. It does not establish which wording the link served at the time."}


def _focus_discussion(input_dir, sources, cutoff):
    if [row["filename"] for row in sources] != ["0390.html", "0399.html"]:
        raise ValueError("reviewed discussion selection changed")
    proposal, reply = sources
    if _utc_instant(proposal["receivedAt"]) >= _utc_instant(reply["receivedAt"]):
        raise ValueError("discussion receipt order changed")
    entries = []
    for source, role, answer in (
        (proposal, "attributed-proposal-rationale", "The sender describes the AAA proposal as simpler but less flexible and doubts that this version would have worked at AA."),
        (reply, "individual-agreement", "The reply expresses agreement with the prior message. It is not a working-group resolution or an independent implementation result."),
    ):
        keys = ("statement", "reply") if source is reply else ("statement",)
        checked = _archive_evidence(input_dir, source, cutoff, source["filename"], keys)
        if checked is None:
            continue
        evidence, passages = checked
        entry = {"role": role, "archive_received_at": source["receivedAt"], "source_sha256": source["sha256"],
                 "answer": answer, "citations": evidence}
        if source is reply:
            if b'<a href="0390.html">In reply to</a>' not in passages["reply"]:
                raise ValueError("archive reply target mismatch: 0399.html")
            entry["reply_to"] = proposal["url"]
        entries.append(entry)
    return entries


def decision_history(input_dir, *, as_of=None, with_announcement=False, with_discussion=False):
    """Report the retrospective trail or evidence eligible by publication day."""
    if (with_announcement or with_discussion) and as_of is None:
        raise ValueError("archive evidence requires --decision-as-of")
    cutoff = None
    if as_of is not None:
        cutoff = _utc_instant(as_of) if "T" in as_of else _calendar_day(as_of)
    inventory = wb.export_cue([INVENTORY])
    plan = inventory["wcagFocusDecision"]
    sources = []
    for key, filename, kind, statements in DECISION_STEPS:
        source = plan[key]
        if cutoff is not None and (key == "meeting" or not _draft_eligible(source["date"], cutoff)):
            continue
        if source["kind"] != kind or source["spans"].keys() != statements.keys():
            raise ValueError(f"reviewed decision selection changed: {key}")
        with (input_dir / filename).open("rb") as stream:
            raw = stream.read(source["bytes"] + 1)
        if (len(raw), sha256(raw).hexdigest()) != (source["bytes"], source["sha256"]):
            raise ValueError(f"pinned original mismatch: {filename}")
        entries = []
        for fragment, (role, answer) in statements.items():
            span = source["spans"][fragment]
            start, end = span["startByte"], span["endByte"]
            passage = raw[start:end]
            tag = b"p" if key == "meeting" else b"section"
            opening = rb"<" + tag + rb'\b[^>]*\bid=(?:"' + re.escape(fragment.encode()) + rb'"|' + re.escape(fragment.encode()) + rb'(?=[\s>]))[^>]*>'
            if (not 0 <= start < end <= len(raw) or sha256(passage).hexdigest() != span["sha256"]
                    or not re.match(opening, passage) or not passage.endswith(b"</" + tag + b">")):
                raise ValueError(f"decision passage mismatch: {key}/{fragment}")
            entries.append({"role": role, "answer": answer, "citation": {"anchor": source["url"] + "#" + fragment, **span}})
        reader = {"source": source["url"], "kind": kind, "source_sha256": source["sha256"], "entries": entries}
        if key == "meeting":
            reader.update(meeting_date=source["date"], minutes_publication_date=None)
        else:
            reader["publication_date"] = source["date"]
        sources.append(reader)
    if cutoff is not None:
        exact = isinstance(cutoff, datetime)
        boundary = ("Selected drafts from earlier publication days only; their time of publication is unknown. Archive evidence uses recorded UTC receipt times."
                    if exact else "Selected drafts through the stated publication day only.")
        result = {"status": "authored-dated-draft-view" if sources else "no-eligible-drafts",
                  "through_utc" if exact else "through_date": as_of, "sources": sources,
                  "decision_rationale": "Not established by the eligible draft passages.",
                  "boundary": boundary + " Records with unverified public availability are excluded; absence here does not establish what had been decided."}
        if with_announcement and (announcement := _minutes_announcement(input_dir, inventory["wcagMinutesAnnouncement"], cutoff)):
            result["announcement"] = announcement
            result["boundary"] += " The archive announcement is separate evidence; its target was not opened."
        if with_discussion and (entries := _focus_discussion(input_dir, inventory["wcagFocusDiscussion"], cutoff)):
            result["discussion"] = entries
            result["boundary"] += " The selected messages record participant positions, not an agreed rationale."
        return result
    return {"status": "authored-retrospective-decision-history", "sources": sources,
            "boundary": "Selected drafts and retrospective minutes. The meeting date does not establish when these minutes became public. No final Recommendation, complete rationale, or historical visibility is inferred."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--publication", choices=ANSWERS, help="Read just one publication without opening the others")
    selection.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="Compare topics in two selected publications")
    selection.add_argument("--partial-obscuration-example", action="store_true",
                           help="Show the scoped example and its conformance limits from the Recommendation")
    selection.add_argument("--decision-history", action="store_true", help="Verify and report the January–May decision trail")
    selection.add_argument("--decision-as-of", metavar="DAY_OR_UTC_TIMESTAMP",
                           help="Show eligible evidence through a day or exact UTC time, excluding undated minutes")
    parser.add_argument("--with-announcement", action="store_true", help="Include the pinned March archive notice in a dated read")
    parser.add_argument("--with-discussion", action="store_true", help="Include the pinned March 29 exchange in a dated read")
    args = parser.parse_args(argv)
    if (args.with_announcement or args.with_discussion) and args.decision_as_of is None:
        parser.error("archive evidence requires --decision-as-of")
    try:
        if args.decision_history or args.decision_as_of is not None:
            result = decision_history(args.input_dir, as_of=args.decision_as_of, with_announcement=args.with_announcement,
                                      with_discussion=args.with_discussion)
        else:
            result = replay(args.input_dir, publication=args.publication, compare=args.compare,
                            partial_obscuration_example=args.partial_obscuration_example)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
