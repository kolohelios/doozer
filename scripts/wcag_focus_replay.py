"""Check authored WCAG focus summaries against pinned W3C publications."""

import argparse
from hashlib import sha256
import html
import json
from pathlib import Path
import re

from scripts import workbench as wb


INVENTORY = wb.ROOT / "corpus/standards/wcag-focus.cue"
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
    "wcag22-rec-20231005": {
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


def replay(input_dir, *, publication=None, compare=None):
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
    selected = compare if compare is not None else ((publication,) if publication is not None else ANSWERS)
    views = []
    for artifact in plan["publications"]:
        key = artifact["id"]
        if key not in selected:
            continue
        with (input_dir / (key + ".html")).open("rb") as stream:
            raw = stream.read(artifact["bytes"] + 1)
        views.append(_check(raw, artifact))
    result = {"status": "authored-source-check", "questions": plan["questions"], "views": views,
              "organization_answer": "The selected publications do not establish any particular organization's conformance commitment.",
              "boundary": "Selected publications and criteria only; no committee discussion, organization policy, or conformance audit.",
              "rights_reference": plan["terms"]}
    if compare is not None:
        result["comparison"] = _comparison(views)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--publication", choices=ANSWERS, help="Read just one publication without opening the others")
    selection.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="Compare topics in two selected publications")
    args = parser.parse_args(argv)
    try:
        result = replay(args.input_dir, publication=args.publication, compare=args.compare)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
