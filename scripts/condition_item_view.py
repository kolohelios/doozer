"""Item-scoped reader for the offline linked-condition experiment."""

import re

from scripts import condition_compile as compiler, condition_context, condition_trial as trial


HEADING = re.compile(rf"the return instructions below are for {condition_context.LABEL} ({condition_context.LABEL})s\.")


def _item(heading):
    match = HEADING.fullmatch(heading.lower())
    return match[1] if match else None


def _disjoint_headings(text, audiences, routes, *, audience, item):
    """Use only scope established across a complete recognized source, not its proposal."""
    anchors = condition_context.scoped_sentences(text, audiences, routes)
    headings = []
    scopes = {(anchor["links"]["audience-heading"], anchor["audience"]) for anchor in anchors}
    for (start, end), label_audience in sorted(scopes):
        quote = text[start:end]  # The scoped grammar accepts only ASCII.
        label_item = _item(quote)
        if label_item is None or (label_audience, label_item) == (audience, item):
            return []
        headings.append({"audience": label_audience, "item": label_item, "quote": quote, "startByte": start, "endByte": end})
    return headings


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
        return {**checked, "item": item, "rows": [], "candidate_route": None, "disjoint_unresolved_sources": {}}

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
    disjoint = {}
    if item is None:
        view = {"status": "item-required", "rows": [], "candidate_route": None,
                "unresolved_sources": sorted({key for key, value in dispositions.items() if value == "unresolved"} | unscoped)}
    else:
        # Unscoped instructions might apply to the selected item. Do not silently discard them.
        dispositions = {**dispositions, **dict.fromkeys(unscoped, "unresolved")}
        for source, status in dispositions.items():
            if status == "unresolved" and source not in unscoped:
                headings = _disjoint_headings(value["sources"][source], value["audiences"], value["routes"],
                                              audience=audience, item=item)
                if headings:
                    disjoint[source] = headings
        relevant = {source: status for source, status in dispositions.items() if source not in disjoint}
        view = trial.project(items.get(item, []), relevant, audience=audience, minutes=minutes)
    return {**view, "item": item, "available_items": sorted(items), "unscoped_sources": sorted(unscoped),
            "disjoint_unresolved_sources": disjoint}
