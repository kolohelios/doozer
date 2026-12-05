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
    },
    "wcag22-rec-20231005": {
        "focus-not-obscured-minimum": (
            "Author-created content must not entirely hide a component when it receives keyboard focus. In a configurable "
            "interface, test only the initial positions of content the user can move. User-opened content does not count as "
            "author-created obscuration if the user can reveal the focused component without advancing focus."
        ),
        "focus-appearance": (
            "The visible indicator needs an area at least equivalent to a two-CSS-pixel perimeter of the unfocused "
            "component or sub-component and 3:1 contrast between the same pixels in the two states. Exceptions apply "
            "if the user agent determines the indicator and the author cannot adjust it, or if the author modifies neither "
            "the indicator nor its background color."
        ),
    },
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
        results.append({"number": number, "title": title, "level": level, "answer": ANSWERS[key][fragment],
                        "citation": {"anchor": f"{artifact['url']}#{fragment}", "startByte": start,
                                     "endByte": end, "sha256": row["sha256"]}})
    return {"source": key, "stage": artifact["stage"], "publication_date": artifact["date"], "criteria": results}


def replay(input_dir, *, publication=None):
    plan = wb.export_cue([INVENTORY])["wcagFocus"]
    if [row["id"] for row in plan["publications"]] != list(ANSWERS):
        raise ValueError("WCAG publication selection changed")
    if publication is not None and publication not in ANSWERS:
        raise ValueError("unknown WCAG publication")
    views = []
    for artifact in plan["publications"]:
        key = artifact["id"]
        if publication is not None and key != publication:
            continue
        with (input_dir / (key + ".html")).open("rb") as stream:
            raw = stream.read(artifact["bytes"] + 1)
        views.append(_check(raw, artifact))
    return {"status": "authored-source-check", "questions": plan["questions"], "views": views,
            "organization_answer": "The selected publications do not establish any particular organization's conformance commitment.",
            "boundary": "Selected publications and criteria only; no committee discussion, organization policy, or conformance audit.",
            "rights_reference": plan["terms"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, required=True)
    parser.add_argument("--publication", choices=ANSWERS, help="Read just one publication without opening the others")
    args = parser.parse_args(argv)
    try:
        result = replay(args.input_dir, publication=args.publication)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
