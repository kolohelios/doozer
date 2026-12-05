"""Reader-facing text for an already evaluated durable timeline."""

import json


OUTCOMES = {
    "contested": "Conflicting guidance; no route recommended",
    "unresolved-interpretation": "Unresolved interpretation; no route recommended",
    "constraint-only": "Prohibitions only; no route established",
    "not-established-in-extraction": "No guidance established in this extraction",
}


def _literal(value):
    # Quote source content and anchors rather than letting them emit terminal controls.
    return json.dumps(value)


def _minutes(first, last):
    if last is None:
        return f"{first} or more"
    return str(first) if first == last else f"{first}–{last}"


def render(result, *, audience, item):
    """Keep windows and coverage intact; factor out only identical literal spans."""
    lines = [f"{item} / {audience} — whole minutes before closing (inclusive)"]
    positions = result["positions"]
    intake = positions["intake"]
    lines.append(f"Reconciliation position: {positions['reconciliation']}; intake position: {intake if intake is not None else 'not reconstructed'}")
    if "boundary" in result:
        lines.append(result["boundary"])
    if pending := result.get("pending"):
        lines.append("Pending intake: " + ", ".join(map(_literal, pending)))

    spans = {}

    def ref(source, span):
        key = (source, span["startByte"], span["endByte"], span["quote"])
        return f"[E{spans.setdefault(key, len(spans) + 1)}]"

    def contexts(source, links):
        return "; ".join(f"{kind} {ref(source, span)}" for kind, span in sorted(links.items()))

    if result["status"] != "timeline":
        lines.append(f"\nNo timeline: {result['status']}")
        if "failure" in result:
            lines.append("  Extraction failure: " + _literal(result["failure"]))
        for source, reason in sorted(result.get("unavailable_sources", {}).items()):
            lines.append(f"  {source}: {reason}")
        if mismatched := result.get("mismatched_sources"):
            lines.append("  Changed source records: " + ", ".join(mismatched))
        if "expected_positions" in result:
            lines.append("  Expected positions: " + _literal(result["expected_positions"]))
    for segment in result["segments"]:
        view = segment["view"]
        status = view["status"]
        outcome = (f"Candidate route: {view['candidate_route']}" if status == "candidate-guidance" else OUTCOMES[status])
        lines.append(f"\n{_minutes(segment['first'], segment['last'])}: {outcome}")
        if unresolved := view["unresolved_sources"]:
            lines.append("  Unresolved sources: " + ", ".join(unresolved))
        if unscoped := view["unscoped_sources"]:
            lines.append("  Item scope not established: " + ", ".join(unscoped))
        for row in view["rows"]:
            effect = "Use" if row["effect"] == "use" else "Do not use"
            lines.append(f"  Source rule: {effect} {row['route']} (minutes {_minutes(row['first'], row['last'])})")
            for cite in row["citations"]:
                source = cite["source"]
                parts = [f"{source} {ref(source, cite)}"]
                if comparisons := cite["comparison_spans"]:
                    parts.append("comparison " + ", ".join(ref(source, span) for span in comparisons))
                if links := contexts(source, cite.get("context_spans", {})):
                    parts.append(links)
                lines.append("    " + "; ".join(parts))
        for source, headings in sorted(view["disjoint_unresolved_sources"].items()):
            scope = ", ".join(f"{h['item']} / {h['audience']} {ref(source, h)}" for h in headings)
            lines.append(f"  {source}: unresolved, but for different scopes: {scope}")
        for source, omissions in sorted(view["nonapplicable_omitted_rules"].items()):
            for rule in omissions:
                heading = rule["heading"]
                reason = rule["reason"].replace("-", " ")
                scope = f"{heading['item']} / {heading['audience']} {ref(source, heading)}"
                window = _minutes(rule["first"], rule["last"])
                links = contexts(source, rule["context_spans"])
                lines.append(f"  {source}: omitted rule {ref(source, rule['rule'])} does not block this window ({reason}; {scope}; minutes {window})"
                             + (f"; {links}" if links else ""))
    if selected := result.get("source_ids"):
        lines.append("\nSelected source records")
        for source, key in sorted(selected.items()):
            anchor = result.get("source_anchors", {}).get(source)
            lines.append(f"  {source}: {_literal(key)}" + (f" at {_literal(anchor)}" if anchor is not None else ""))
    if spans:
        lines.append("\nLiteral evidence (byte ranges are start inclusive, end exclusive)")
        for (source, first, end, quote), number in spans.items():
            lines.append(f"  [E{number}] {source} [{first}:{end}] {_literal(quote)}")
    return "\n".join(lines)
