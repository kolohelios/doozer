"""Item-scoped reader for the offline linked-condition experiment."""

import re

from scripts import condition_compile as compiler, condition_context, condition_trial as trial


HEADING = re.compile(rf"the return instructions below are for {condition_context.LABEL} ({condition_context.LABEL})s\.")


def _item(heading):
    match = HEADING.fullmatch(heading.lower())
    return match[1] if match else None


def _literal(text, location):
    start, end = location  # The scoped grammar accepts only ASCII.
    return {"quote": text[start:end], "startByte": start, "endByte": end}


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


def _nonapplicable_omissions(text, anchors, issues, *, audience, item, minutes):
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
        if (heading["audience"], heading["item"]) != (audience, item):
            reason = "different-scope"
        elif minutes < first or (last is not None and minutes > last):
            reason = "outside-window"
        else:
            return []
        omitted.append({"reason": reason, "first": first, "last": last, "heading": heading,
                        "rule": _literal(text, location),
                        "context_spans": {key: _literal(text, span) for key, span in anchor["links"].items()
                                          if key != "audience-heading"}})
    return omitted


def read(case, value, raw, *, audience, minutes, item=None):
    """Bind an explicit item query to headings the frozen linker verified."""
    if audience not in value["audiences"]:
        raise ValueError("query requires an exact audience label")
    if type(minutes) is not int or not 0 <= minutes <= trial.MAX_MINUTES:
        raise ValueError("minutes outside the whole-minute trial domain")
    if item is not None and (not isinstance(item, str) or not re.fullmatch(condition_context.LABEL, item)):
        raise ValueError("query requires an exact singular item label")
    checked = compiler.inspect(case, value, raw, linked=True)
    if checked["status"] == "rejected-extraction":
        return {**checked, "item": item, "rows": [], "candidate_route": None, "disjoint_unresolved_sources": {},
                "nonapplicable_omitted_rules": {}}

    items = {}
    unscoped = set()
    for row in checked["rows"]:
        if row["audience"] != audience:
            continue
        heading = row.get("context_spans", {}).get("audience-heading", {}).get("quote", "")
        label = _item(heading)
        if label is None:
            unscoped.add(row["source"])
        else:
            items.setdefault(label, []).append(row)
    dispositions = checked["source_dispositions"]
    disjoint, omitted = {}, {}
    if item is None:
        view = {"status": "item-required", "rows": [], "candidate_route": None,
                "unresolved_sources": sorted({key for key, value in dispositions.items() if value == "unresolved"} | unscoped)}
    else:
        # Unscoped instructions might apply to the selected item. Do not silently discard them.
        dispositions = {**dispositions, **dict.fromkeys(unscoped, "unresolved")}
        for source, status in dispositions.items():
            if status == "unresolved" and source not in unscoped:
                text = value["sources"][source]
                anchors = condition_context.scoped_sentences(text, value["audiences"], value["routes"])
                if headings := _disjoint_headings(text, anchors, audience=audience, item=item):
                    disjoint[source] = headings
                else:
                    issues = [issue for issue in checked["issues"] if issue["source"] == source]
                    rules = _nonapplicable_omissions(text, anchors, issues, audience=audience, item=item, minutes=minutes)
                    if rules:
                        omitted[source] = rules
        relevant = {source: status for source, status in dispositions.items() if source not in disjoint and source not in omitted}
        view = trial.project(items.get(item, []), relevant, audience=audience, minutes=minutes)
    return {**view, "item": item, "available_items": sorted(items), "unscoped_sources": sorted(unscoped),
            "disjoint_unresolved_sources": disjoint, "nonapplicable_omitted_rules": omitted}
