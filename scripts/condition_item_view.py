"""Item-scoped reader for the offline linked-condition experiment."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from scripts import condition_compile as compiler, condition_context, condition_trial as trial, maintenance_proposer as proposer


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
    outside, overlapping = {}, {}
    for source, rules in prepared["omissions"].items():
        active = [{**rule, "reason": "overlaps-window"} for rule in rules
                  if rule["reason"] == "outside-window" and rule["first"] <= minutes
                  and (rule["last"] is None or minutes <= rule["last"])]
        if active:
            overlapping[source] = active
        else:
            outside[source] = rules
    relevant = {source: status for source, status in prepared["dispositions"].items() if source not in outside}
    view = trial.project(prepared["rows"], relevant, audience=prepared["audience"], minutes=minutes)
    result = {**view, **prepared["common"], "nonapplicable_omitted_rules": outside}
    if overlapping:
        result["overlapping_omitted_rules"] = overlapping
    return result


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


def _change_kinds(before, after):
    def rules(view):
        return {(row["effect"], row["route"]) for row in view["rows"]}

    def evidence(view):
        return {(row["effect"], row["route"], json.dumps(cite, sort_keys=True))
                for row in view["rows"] for cite in row["citations"]}

    kinds = []
    if (before["status"], before["candidate_route"]) != (after["status"], after["candidate_route"]):
        kinds.append("outcome")
    if rules(before) != rules(after):
        kinds.append("applicable-rules")
    if evidence(before) != evidence(after):
        kinds.append("citations")
    if any(before.get(key) != after.get(key) for key in ("unresolved_sources", "unscoped_sources", "available_items",
                                                        "disjoint_unresolved_sources", "nonapplicable_omitted_rules",
                                                        "overlapping_omitted_rules")):
        kinds.append("coverage")
    return kinds or ["presentation"]


def compare_timelines(case, value, before, after, *, audience, item=None, first=0, last=trial.MAX_MINUTES):
    """Compare two proposals against the same retained source text."""
    return _compare_timelines(case, value, before, value, after, audience=audience, item=item, first=first, last=last)


def compare_source_revisions(case, before_value, before, after_value, after, *, audience, item=None,
                             first=0, last=trial.MAX_MINUTES):
    """Compare proposal views on separately supplied source versions, not on inferred supersession."""
    if any(before_value[key] != after_value[key] for key in ("audiences", "routes")):
        raise ValueError("source revision comparison requires the same audience and route labels")
    old, new = _source_hashes(before_value), _source_hashes(after_value)
    revisions = {"before": old, "after": new}
    changed = [key for key in sorted(old.keys() | new.keys()) if old.get(key) != new.get(key)]
    result = _compare_timelines(case, before_value, before, after_value, after,
                                audience=audience, item=item, first=first, last=last)
    return {**result, "source_sha256": revisions, "changed_sources": changed}


def _compare_timelines(case, before_value, before, after_value, after, *, audience, item, first, last):
    query = {"audience": audience, "item": item, "first": first, "last": last}
    views = _render_pair(case, before_value, before, after_value, after, query)
    return _diff_timelines(*views, **query)


def _render_pair(case, before_value, before, after_value, after, query):
    return tuple(timeline(case, value, raw, **query) for value, raw in ((before_value, before), (after_value, after)))


def _diff_timelines(before, after, *, audience, item, first, last):
    result = {"audience": audience, "item": item, "first": first, "last": last, "changes": []}
    if before["status"] != "timeline" or after["status"] != "timeline":
        return {**result, "status": "comparison-unavailable",
                "unavailable": {side: {key: view[key] for key in ("status", "failure", "available_items") if key in view}
                                for side, view in (("before", before), ("after", after)) if view["status"] != "timeline"}}
    left, right = before["segments"], after["segments"]
    i = j = 0
    while i < len(left) and j < len(right):
        a, b = left[i], right[j]
        lo, hi = max(a["first"], b["first"]), min(a["last"], b["last"])
        if a["view"] != b["view"]:
            result["changes"].append({"first": lo, "last": hi, "kinds": _change_kinds(a["view"], b["view"]),
                                      "before": a["view"], "after": b["view"]})
        i += a["last"] == hi
        j += b["last"] == hi
    return {**result, "status": "changed" if result["changes"] else "unchanged"}


def _source_hashes(value):
    sources = value["sources"]
    if not isinstance(sources, dict) or any(not isinstance(key, str) or not re.fullmatch(condition_context.LABEL, key)
                                            or not isinstance(text, str) for key, text in sources.items()):
        raise ValueError("source revisions must map source IDs to literal text")
    return {key: sha256(text.encode()).hexdigest() for key, text in sorted(sources.items())}


def _binding(case, value, raw):
    return {"version": "conditional-proposal-binding-v1", "case": case, "proposal_sha256": sha256(raw).hexdigest(),
            "source_sha256": _source_hashes(value), "labels_sha256": proposer.digest({key: value[key] for key in ("audiences", "routes")})}


def bind_proposal(case, value, raw):
    """Record exact inputs only after the linked compiler's structural and literal-span checks."""
    binding = _binding(case, value, raw)
    checked = compiler.inspect(case, value, raw, linked=True)
    if checked["status"] == "rejected-extraction":
        raise ValueError(f"cannot bind rejected extraction: {checked['failure']}")
    return binding


def comparison_receipt(case, before_value, before, after_value, after, *, audience, item=None,
                       first=0, last=trial.MAX_MINUTES, expected=None):
    """Emit or verify a receipt for both full views, including unchanged windows."""
    if any(before_value[key] != after_value[key] for key in ("audiences", "routes")):
        raise ValueError("comparison receipt requires the same audience and route labels")
    query = {"audience": audience, "item": item, "first": first, "last": last}
    inputs = {"version": "conditional-comparison-receipt-v1", "query": query,
              "before": _binding(case, before_value, before), "after": _binding(case, after_value, after)}
    if expected is not None and (not isinstance(expected, dict) or set(expected) != {*inputs, "view_sha256"}
                                 or any(expected[key] != value for key, value in inputs.items())):
        return {"status": "comparison-unavailable", "changes": [], "reason": "receipt-input-mismatch"}
    views = _render_pair(case, before_value, before, after_value, after, query)
    result = _diff_timelines(*views, **query)
    if result["status"] == "comparison-unavailable":
        if expected is not None:
            result["reason"] = "receipt-view-mismatch"
        return result
    receipt = {**inputs, "view_sha256": proposer.digest({"before": views[0], "after": views[1], "comparison": result})}
    if expected is None:
        return receipt
    if receipt != expected:
        return {"status": "comparison-unavailable", "changes": [], "reason": "receipt-view-mismatch"}
    return {**result, "comparison_receipt": "matched"}


def _read_comparison_input(path):
    maximum = 1024 * 1024
    with path.open("rb") as stream:
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("comparison input exceeds 1 MiB")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="Replay an item timeline from the saved comparison trial.")
    parser.add_argument("--case", default="badges", choices=trial.EVIDENCE_CASES)
    parser.add_argument("--audience", required=True)
    parser.add_argument("--item", required=True)
    parser.add_argument("--first", type=int, default=0)
    parser.add_argument("--last", type=int, default=trial.MAX_MINUTES)
    parser.add_argument("--compare-proposal", type=Path, help="Compare the saved trial with a local proposal")
    parser.add_argument("--compare-sources", type=Path, help="Optional revised source-ID to text JSON map for the local proposal")
    bindings = parser.add_mutually_exclusive_group()
    bindings.add_argument("--emit-proposal-binding", action="store_true", help="Print a binding instead of comparing")
    bindings.add_argument("--proposal-binding", type=Path, help="Require the local proposal and source packet to match this binding")
    bindings.add_argument("--emit-comparison-receipt", action="store_true", help="Print a receipt for the comparison and both views")
    bindings.add_argument("--comparison-receipt", type=Path, help="Require the comparison to match this receipt")
    args = parser.parse_args(argv)
    if args.compare_proposal is None and (args.compare_sources is not None or args.emit_proposal_binding
                                          or args.proposal_binding is not None or args.emit_comparison_receipt
                                          or args.comparison_receipt is not None):
        parser.error("revised sources, bindings, and receipts require --compare-proposal")
    archive = trial.DIR / "results/condition-compilation-pair.json"
    raw = json.loads(archive.read_text())["cases"][args.case]["response_content"].encode()
    try:
        value = trial.checkpoint(args.case)
        query = {"audience": args.audience, "item": args.item, "first": args.first, "last": args.last}
        if args.compare_proposal is None:
            result = timeline(args.case, value, raw, **query)
        else:
            candidate = _read_comparison_input(args.compare_proposal)
            revised = value
            if args.compare_sources is not None:
                sources = proposer.parse_proposal(_read_comparison_input(args.compare_sources), max_depth=2)
                revised = {**value, "sources": sources}
            if args.emit_proposal_binding:
                result = bind_proposal(args.case, revised, candidate)
            elif args.emit_comparison_receipt or args.comparison_receipt is not None:
                expected = None
                if args.comparison_receipt is not None:
                    expected = proposer.parse_proposal(_read_comparison_input(args.comparison_receipt), max_depth=4)
                    if not isinstance(expected, dict):
                        raise ValueError("comparison receipt must be a JSON object")
                result = comparison_receipt(args.case, value, raw, revised, candidate, expected=expected, **query)
            else:
                if args.proposal_binding is not None:
                    binding = proposer.parse_proposal(_read_comparison_input(args.proposal_binding), max_depth=4)
                    if binding != _binding(args.case, revised, candidate):
                        print(json.dumps({"status": "comparison-unavailable", "changes": [],
                                          "unavailable": {"after": {"status": "proposal-binding-mismatch"}}}, indent=2))
                        return 2
                if args.compare_sources is None:
                    result = compare_timelines(args.case, value, raw, candidate, **query)
                else:
                    result = compare_source_revisions(args.case, value, raw, revised, candidate, **query)
                if args.proposal_binding is not None:
                    result["proposal_binding"] = "matched"
    except (OSError, ValueError, RecursionError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))
    return 2 if result.get("status") == "comparison-unavailable" else 0


if __name__ == "__main__":
    raise SystemExit(main())
