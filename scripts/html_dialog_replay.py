"""Verify an authored closedBy comparison against pinned WHATWG source bytes."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from scripts import workbench as wb


INVENTORY = wb.ROOT / "corpus/standards/web-standards-inventory.cue"
REVISIONS = ("html-10737-merge", "html-11015-merge", "html-11326-merge")
GETTER = re.compile(rb'<p>The <dfn attribute for="HTMLDialogElement"><code\s+'
                    rb'data-x="dom-dialog-closedBy">closedBy</code></dfn>(?:(?!</?p\b).)*</p>', re.DOTALL)
COMPUTED = re.compile(rb"<p>To retrieve a dialog's <dfn>computed closed-by state</dfn>.*?\n  </ol>", re.DOTALL)
REFLECTS = "a3ff0aeac20efdb9ea9fe435132590b2cb25017914b1176b441174122714867d"
RETURNS_STATE = "185b3c41a0cb252ece378a0eddffc0738ff9fce8838c57865bc7f356d627b60a"
STATE_ALGORITHM = "57b02f3ad0b8860b3db0eccccda1c7cb4238b8712be0bdc6956f341a9ccc2b83"


def _span(raw, pattern, expected_hash, role):
    matches = list(pattern.finditer(raw))
    if len(matches) != 1 or sha256(matches[0][0]).hexdigest() != expected_hash:
        raise ValueError(f"expected one reviewed {role} passage")
    match = matches[0]
    return {"role": role, "startByte": match.start(), "endByte": match.end(), "sha256": expected_hash}


def _read(input_dir, artifact, getter_hash):
    key = artifact["id"]
    with (input_dir / (key + ".html")).open("rb") as stream:
        raw = stream.read(artifact["bytes"] + 1)
    if (len(raw), sha256(raw).hexdigest()) != (artifact["bytes"], artifact["sha256"]):
        raise ValueError(f"pinned original mismatch: {key}")
    return {"source": key, "kind": artifact["kind"], "date_label": artifact["dateLabel"], "anchor": artifact["url"],
            "citations": [_span(raw, GETTER, getter_hash, "getter"),
                          _span(raw, COMPUTED, STATE_ALGORITHM, "computed state")]}


def replay(input_dir):
    inventory = wb.export_cue([INVENTORY])["webStandardsScout"]
    arc, = (row for row in inventory["candidates"] if row["id"] == "html-dialog-closedby")
    artifacts = arc["artifacts"]
    if tuple(row["id"] for row in artifacts) != REVISIONS:
        raise ValueError("HTML merge selection changed")
    views = []
    for index, row in enumerate(artifacts):
        digest = REFLECTS if index == 0 else RETURNS_STATE
        view = _read(input_dir, row, digest)
        view["getter"] = ("Reflects the closedby content attribute, limited to known values." if index == 0 else
                          "Returns the keyword for the computed closed-by state.")
        views.append(view)
    return {"status": "authored-comparison", "questions": arc["questions"], "originals": artifacts,
            "rights_reference": arc["reuseReference"], "views": views,
            "change": {"getter": "Changes between January and February; the August passage matches February.",
                       "computed_state": "The selected algorithm is byte-identical across all three revisions."},
            "deployment_answer": "When a named browser shipped the getter is not established by these merge snapshots.",
            "boundary": "Selected source passages only. Not a comparison of actual dismissal behavior, browser tests, or release dates."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = replay(args.input_dir)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
