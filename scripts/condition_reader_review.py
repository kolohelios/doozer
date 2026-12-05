"""Print a synthetic reader exercise in either timeline format, without its answer key."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts import condition_inbox_text as text, condition_inbox_view as durable, source_inbox as inbox


TASKS = (
    ("For a visitor returning a permit at exactly 23 minutes, what route, if any, does this view suggest? "
     "What does it prohibit? Identify the source anchor and quote the words that establish the prohibition and its time window."),
    ("Can this view suggest a route for a visitor returning a permit at exactly 23 minutes before closing? "
     "Explain why or why not, and identify any source record that matters to your answer."),
    ("At which minutes, if any, did the reader outcome change? What does each view say there? "
     "Identify the before and after sources that support or challenge the route, and quote the relevant words. "
     "At minute 23, compare both the recommendation and the time window stated by the sign."),
    ("Can this view suggest a route for a visitor returning a permit at minute 23? At minute 24? "
     "Explain any difference using the view's coverage notes, and cite the exact words and anchors that justify setting a rule or source aside."),
)
QUERY = {"audience": "visitor", "item": "permit", "first": 0, "last": 35}


def _document(cutoff, *, item="permit"):
    heading = f"The return instructions below are for visitor {item}s."
    earlier = f"more than {cutoff} minutes before closing"
    later = f"Once the clock reaches the {cutoff}-minute mark"
    rules = [
        (f"If there are {earlier}, put the {item} in the basket.", earlier, "gt", "use", "basket"),
        (f"{later}, hand it to the usher instead; the usher stays until closing itself.", later, "le", "use", "usher"),
        (f"Keep {item}s out of the basket during that stretch.", "during that stretch", "le", "do-not-use", "basket"),
    ]
    text = " ".join([heading, *(sentence for sentence, *_ in rules)])
    proposal = {"disposition": "rules", "rules": [
        {"quote": sentence, "audience": "visitor", "route": route, "effect": effect,
         "comparisons": [{"phrase": phrase, "operator": operator, "minutes": cutoff}]}
        for sentence, phrase, operator, effect, route in rules
    ]}
    return text, proposal


def _reconcile(db, *keys):
    saved = inbox.snapshot(db)
    state = saved["state"]
    claims = [{"id": f"claim-{key}", "text": state["received"][key]["text"], "scope": "permit returns",
               "attribution": "expressed", "evidence": [{"source": key, "quote": state["received"][key]["text"]}]}
              for key in keys]
    patch = {"baseRevision": state["revision"], "rationale": "Represent the supplied documents for this exercise.",
             "operations": [{"op": "add", "assertion": claim} for claim in claims],
             "accounting": {key: {"mode": "represented", "claims": [claim["id"]], "reason": "Cited."}
                            for key, claim in zip(keys, claims, strict=True)}}
    inbox.commit(db, f"commit-{keys[0]}", base_position=saved["reconciliation_position"], patch=patch,
                 batch=list(keys), analysis={"assertions": claims}, route={"action": "analyze"})


def _views(db):
    old, old_proposal = _document(23)
    revised, revised_proposal = _document(26)

    def receive(key, content):
        inbox.receive(db, key, {"kind": "document", "text": content,
                                "anchor": f"fixture://reader-review/{key}", "scope": "permit returns"})

    def proposal(sign):
        return json.dumps({"sources": {"sign": sign, "guide": old_proposal}}).encode()

    receive("doc-a", old)
    receive("doc-b", old)
    _reconcile(db, "doc-a", "doc-b")
    old_raw = proposal(old_proposal)
    initial = {"case": "badges", "selected": {"sign": "doc-a", "guide": "doc-b"},
               "audiences": ["visitor"], "routes": ["basket", "usher"], **QUERY}
    yield durable.timeline(db, raw=old_raw, **initial)
    receive("doc-c", revised)
    yield durable.timeline(db, raw=old_raw, **initial)
    _reconcile(db, "doc-c")
    after = {**initial, "selected": {"sign": "doc-c", "guide": "doc-b"}}
    yield durable.compare(db, {**initial, "at_position": 1}, old_raw, after, proposal(revised_proposal))

    tokens, token_proposal = _document(17, item="token")
    receive("doc-d", tokens)
    _reconcile(db, "doc-d")
    # The documents are processed; these authored extractions omit each prohibition.
    incomplete = {label: {**proposal, "rules": proposal["rules"][:-1]}
                  for label, proposal in (("sign", old_proposal), ("leaflet", token_proposal))}
    yield durable.timeline(db, raw=json.dumps({"sources": incomplete}).encode(),
                           **{**initial, "selected": {"sign": "doc-a", "leaflet": "doc-d"}})


def packet(format_name, *, task=None):
    if task is not None and not (type(task) is int and 1 <= task <= len(TASKS)):
        raise ValueError("unknown reader task")
    lines = ["# Permit return reader exercise", "", "Use only the view under each question. If you cannot tell, say so."]
    with TemporaryDirectory(prefix="doozer-reader-review-") as directory:
        views = _views(Path(directory) / "inbox.sqlite")
        for number, (question, view) in enumerate(zip(TASKS, views, strict=True), start=1):
            if task is not None and task != number:
                continue
            if format_name == "json":
                display = json.dumps(view, indent=2, allow_nan=False)
            elif "changes" in view:
                display = text.render_comparison(view)
            else:
                display = text.render(view, audience=QUERY["audience"], item=QUERY["item"])
            lines.extend(["", f"## Task {number}", "", question, "", f"```{format_name}", display, "```"])
            if task is not None:
                break
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", required=True, choices=("text", "json"))
    parser.add_argument("--task", type=int, choices=range(1, len(TASKS) + 1), help="Print only this numbered task")
    args = parser.parse_args(argv)
    print(packet(args.format, task=args.task))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
