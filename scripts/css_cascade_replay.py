"""Check the scoped cascade-layer rule across two pinned W3C publications."""

import argparse
from hashlib import sha256
import html
import json
from pathlib import Path
import re

from scripts import workbench as wb


INVENTORY = wb.ROOT / "corpus/standards/web-standards-inventory.cue"
PUBLICATIONS = ("css-cascade-5-wd-20210119", "css-cascade-5-cr-20220113")
# Narrow to the Layers step, not the whole CSS cascade or the entire publication.
STEP = re.compile(rb'<dt id="cascade-layering">[^<]*<a[^>]*></a>Layers\s*<dd>(?P<body>.*?)(?=<p class="note"|<dt\b|</dl>)', re.DOTALL)
REVIEWED_WORDING_SHA256 = "5fe08fd7eba8bc89ef07614381cfa012843484810dee3ab98d584aa028c84297"
SCOPE = "Competing declarations in different cascade layers at the same origin and context, when the layer step decides."
RULE = {"normal": "The later layer wins.", "important": "The earlier layer wins."}


def _passage(raw, artifact):
    if (len(raw), sha256(raw).hexdigest()) != (artifact["bytes"], artifact["sha256"]):
        raise ValueError(f"pinned original mismatch: {artifact['id']}")
    matches = list(STEP.finditer(raw))
    if len(matches) != 1:
        raise ValueError(f"expected one Layers step: {artifact['id']}")
    match = matches[0]
    payload = match[0].rstrip()
    body = match["body"].decode()
    if re.search(r"<(?!/?(?:a|span|p)(?:[\s>/]))", body):
        raise ValueError(f"unexpected markup in Layers step: {artifact['id']}")
    # Compare visible wording only. Keep the exact HTML byte ranges as evidence.
    visible = " ".join(html.unescape(re.sub(r"<[^>]+>", "", body)).split())
    return visible, {"source": artifact["id"], "kind": artifact["kind"], "date": artifact["dateLabel"],
                     "anchor": artifact["url"] + "#cascade-layering", "startByte": match.start(),
                     "endByte": match.start() + len(payload), "sha256": sha256(payload).hexdigest()}


def replay(input_dir):
    inventory = wb.export_cue([INVENTORY])["webStandardsScout"]
    arc, = (candidate for candidate in inventory["candidates"] if candidate["id"] == "css-cascade-layer-order")
    if tuple(artifact["id"] for artifact in arc["artifacts"]) != PUBLICATIONS:
        raise ValueError("CSS publication selection changed")
    publications = []
    for artifact in arc["artifacts"]:
        with (input_dir / (artifact["id"] + ".html")).open("rb") as stream:
            raw = stream.read(artifact["bytes"] + 1)
        publications.append(_passage(raw, artifact))
    (old_text, first), (new_text, second) = publications
    result = {"questions": arc["questions"], "originals": arc["artifacts"], "rights_reference": arc["reuseReference"],
              "deployment_answer": "Not established by the selected publications.",
              "boundary": "Only the selected Layers step was compared; no browser testing or evidence about other CSS rules."}
    if old_text != new_text:
        return {**result, "status": "wording-differs", "views": [], "citations_to_review": [first, second]}
    if sha256(old_text.encode()).hexdigest() != REVIEWED_WORDING_SHA256:
        return {**result, "status": "wording-not-reviewed", "views": [], "citations_to_review": [first, second]}
    return {**result, "status": "unchanged-layer-step", "scope": SCOPE, "rule": dict(RULE),
            "views": [{"publication": first["source"], "citations": [first]},
                      {"publication": second["source"], "citations": [first, second]}]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        result = replay(args.input_dir)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "unchanged-layer-step" else 2


if __name__ == "__main__":
    raise SystemExit(main())
