"""Item-scoped reader for the offline linked-condition experiment."""

import re

from scripts import condition_compile as compiler, condition_context, condition_trial as trial


HEADING = re.compile(rf"the return instructions below are for {condition_context.LABEL} ({condition_context.LABEL})s\.")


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
        return {**checked, "item": item, "rows": [], "candidate_route": None}

    items = {}
    unscoped = set()
    for row in checked["rows"]:
        if row["audience"] != audience:
            continue
        heading = row.get("context_spans", {}).get("audience-heading", {}).get("quote", "")
        match = HEADING.fullmatch(heading.lower())
        if match is None:
            unscoped.add(row["source"])
        else:
            items.setdefault(match[1], []).append(row)
    dispositions = checked["source_dispositions"]
    if item is None:
        view = {"status": "item-required", "rows": [], "candidate_route": None,
                "unresolved_sources": sorted({key for key, value in dispositions.items() if value == "unresolved"} | unscoped)}
    else:
        # Unscoped instructions might apply to the selected item. Do not silently discard them.
        dispositions = {**dispositions, **dict.fromkeys(unscoped, "unresolved")}
        view = trial.project(items.get(item, []), dispositions, audience=audience, minutes=minutes)
    return {**view, "item": item, "available_items": sorted(items), "unscoped_sources": sorted(unscoped)}
