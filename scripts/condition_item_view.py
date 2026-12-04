"""Item-scoped reader for the offline linked-condition experiment."""

import argparse
import json
import re

from scripts import condition_compile as compiler, condition_context, condition_trial as trial


HEADING = re.compile(rf"the return instructions below are for {condition_context.LABEL} ({condition_context.LABEL})s\.")
INLINE_BADGE = re.compile(rf"{condition_context.LABEL} can use the (?P<item>badge) {condition_context.LABEL} if {condition_context.AWAY}\.")


def _item(heading):
    match = HEADING.fullmatch(heading.lower())
    return match[1] if match else None


def _literal(text, location):
    start, end = location  # The scoped grammar accepts only ASCII.
    return {"quote": text[start:end], "startByte": start, "endByte": end}


def _inline_item(text, anchors, row):
    """Bind the explicit item in the same verified sentence as the comparison."""
    if row["effect"] != "use" or len(row["comparison_spans"]) != 1:
        return None
    span, = row["comparison_spans"]
    for anchor in anchors:
        start, end = anchor["range"]
        lo, hi = anchor["time_range"]
        if not (row["startByte"] <= start < end <= row["endByte"] and lo <= span["startByte"] < span["endByte"] <= hi
                and (anchor["audience"], anchor["route"]) == (row["audience"], row["route"])):
            continue
        if match := INLINE_BADGE.fullmatch(text[start:end].lower()):
            left, right = match.span("item")
            return match["item"], _literal(text, (start + left, start + right))
    return None


def _heading(text, anchor):
    heading = _literal(text, anchor["links"]["audience-heading"])
    return {**heading, "audience": anchor["audience"], "item": _item(heading["quote"])}


def _disjoint_headings(text, anchors, *, audience, item):
    """Use only scope established across a complete recognized source, not its proposal."""
    headings = {}
    for anchor in anchors:
        heading = _heading(text, anchor)
        if heading["item"] is None or (heading["audience"], heading["item"]) == (audience, item):
            return []
        headings[heading["startByte"]] = heading
    return [headings[start] for start in sorted(headings)]


def _omitted_rules(text, anchors, issues, *, audience, item):
    """Only narrow a pure omission reported by the frozen compiler."""
    if len(issues) != 1 or issues[0]["reasons"] != ["recognized-sentence-not-extracted"]:
        return []
    by_range = {anchor["range"]: anchor for anchor in anchors}
    omitted = []
    for location in issues[0]["sentence_ranges"]:
        anchor = by_range.get(tuple(location))
        if anchor is None:
            return []
        heading = _heading(text, anchor)
        if heading["item"] is None or len(terms := set(anchor["terms"].values())) != 1:
            return []
        try:
            first, last = compiler.bounds(terms)
        except ValueError:
            return []
        reason = "outside-window" if (heading["audience"], heading["item"]) == (audience, item) else "different-scope"
        omitted.append({"reason": reason, "first": first, "last": last, "heading": heading,
                        "rule": _literal(text, location),
                        "context_spans": {key: _literal(text, span) for key, span in anchor["links"].items()
                                          if key != "audience-heading"}})
    return omitted


def _valid_minute(minute):
    return type(minute) is int and 0 <= minute <= trial.MAX_MINUTES


def _prepare(case, value, raw, *, audience, item):
    if audience not in value["audiences"]:
        raise ValueError("query requires an exact audience label")
    if item is not None and (not isinstance(item, str) or not re.fullmatch(condition_context.LABEL, item)):
        raise ValueError("query requires an exact singular item label")
    checked = compiler.inspect(case, value, raw, linked=True)
    if checked["status"] == "rejected-extraction":
        return {"fixed": {**checked, "item": item, "rows": [], "candidate_route": None,
                          "disjoint_unresolved_sources": {}, "nonapplicable_omitted_rules": {}}}

    items, sentences = {}, {}
    unscoped = set()
    for row in checked["rows"]:
        if row["audience"] != audience:
            continue
        heading = row.get("context_spans", {}).get("audience-heading", {}).get("quote", "")
        label = _item(heading)
        if label is None:
            source = row["source"]
            text = value["sources"][source]
            if source not in sentences:
                sentences[source] = condition_context.sentences(text, value["audiences"], value["routes"])
            inline = _inline_item(text, sentences[source], row)
            if inline is None:
                unscoped.add(source)
                continue
            label, span = inline
            row = {**row, "context_spans": {**row.get("context_spans", {}), "item-mention": span}}
        items.setdefault(label, []).append(row)
    # Unscoped instructions might apply to the selected item. Do not silently discard them.
    dispositions = {**checked["source_dispositions"], **dict.fromkeys(unscoped, "unresolved")}
    disjoint, omitted = {}, {}
    common = {"item": item, "available_items": sorted(items), "unscoped_sources": sorted(unscoped),
              "disjoint_unresolved_sources": disjoint}
    if item is None:
        return {"fixed": {**common, "status": "item-required", "rows": [], "candidate_route": None,
                          "nonapplicable_omitted_rules": {},
                          "unresolved_sources": sorted(key for key, status in dispositions.items() if status == "unresolved")}}
    for source, status in dispositions.items():
        if status != "unresolved" or source in unscoped:
            continue
        text = value["sources"][source]
        anchors = condition_context.scoped_sentences(text, value["audiences"], value["routes"])
        if headings := _disjoint_headings(text, anchors, audience=audience, item=item):
            disjoint[source] = headings
        else:
            issues = [issue for issue in checked["issues"] if issue["source"] == source]
            if rules := _omitted_rules(text, anchors, issues, audience=audience, item=item):
                omitted[source] = rules
    return {"common": common, "omissions": omitted, "rows": items.get(item, []), "audience": audience,
            "dispositions": {source: status for source, status in dispositions.items() if source not in disjoint}}


def _at(prepared, minutes):
    if "fixed" in prepared:
        return prepared["fixed"]
    omitted = {source: rules for source, rules in prepared["omissions"].items()
               if all(rule["reason"] == "different-scope" or minutes < rule["first"]
                      or (rule["last"] is not None and minutes > rule["last"]) for rule in rules)}
    relevant = {source: status for source, status in prepared["dispositions"].items() if source not in omitted}
    view = trial.project(prepared["rows"], relevant, audience=prepared["audience"], minutes=minutes)
    return {**view, **prepared["common"], "nonapplicable_omitted_rules": omitted}


def read(case, value, raw, *, audience, minutes, item=None):
    """Bind an explicit item query to headings the frozen linker verified."""
    if not _valid_minute(minutes):
        raise ValueError("minutes outside the whole-minute trial domain")
    return _at(_prepare(case, value, raw, audience=audience, item=item), minutes)


def timeline(case, value, raw, *, audience, item=None, first=0, last=trial.MAX_MINUTES):
    """Partition a closed whole-minute range by changes in the complete reader view."""
    if not _valid_minute(first) or not _valid_minute(last) or first > last:
        raise ValueError("invalid inclusive timeline range")
    prepared = _prepare(case, value, raw, audience=audience, item=item)
    if "fixed" in prepared:
        return {**prepared["fixed"], "audience": audience, "segments": []}
    cuts = {first, last + 1}
    windows = [*prepared["rows"], *(r for rules in prepared["omissions"].values() for r in rules
                                   if r["reason"] == "outside-window")]
    for row in windows:
        if first < row["first"] <= last:
            cuts.add(row["first"])
        if row["last"] is not None and first <= row["last"] < last:
            cuts.add(row["last"] + 1)
    segments = []
    ordered = sorted(cuts)
    for start, end in zip(ordered, ordered[1:]):
        view = _at(prepared, start)
        if segments and segments[-1]["view"] == view:
            segments[-1]["last"] = end - 1
        else:
            segments.append({"first": start, "last": end - 1, "view": view})
    return {"status": "timeline", "audience": audience, "item": item, "segments": segments}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Replay an item timeline from the saved comparison trial.")
    parser.add_argument("--case", default="badges", choices=trial.EVIDENCE_CASES)
    parser.add_argument("--audience", required=True)
    parser.add_argument("--item", required=True)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--last", type=int, default=trial.MAX_MINUTES)
    args = parser.parse_args(argv)
    archive = trial.DIR / "results/condition-compilation-pair.json"
    raw = json.loads(archive.read_text())["cases"][args.case]["response_content"].encode()
    try:
        result = timeline(args.case, trial.checkpoint(args.case), raw, audience=args.audience, item=args.item,
                          first=args.first, last=args.last)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
