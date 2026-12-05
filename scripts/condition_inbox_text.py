"""Reader-facing text for already evaluated durable timelines and comparisons."""

import json


OUTCOMES = {
    "contested": "Conflicting guidance; no route recommended",
    "unresolved-interpretation": "Unresolved interpretation; no route recommended",
    "constraint-only": "Prohibitions only; no route established",
    "not-established-in-extraction": "No guidance established in this extraction",
}
CHANGE_LABELS = {
    "outcome": "reader outcome",
    "applicable-rules": "applicable rules",
    "citations": "evidence",
    "coverage": "coverage",
    "presentation": "presentation",
}


def _literal(value):
    # Quote source content and anchors rather than letting them emit terminal controls.
    return json.dumps(value)


def _minutes(first, last):
    if last is None:
        return f"{first} or more"
    return str(first) if first == last else f"{first}–{last}"


def _heading(audience, item):
    return f"{item} / {audience} — whole minutes before closing (inclusive)"


def _outcome(view):
    if view["status"] == "candidate-guidance":
        return f"Candidate route: {view['candidate_route']}"
    return OUTCOMES[view["status"]]


def _snapshot(view):
    positions = view["positions"]
    intake = positions["intake"]
    yield f"Reconciliation position: {positions['reconciliation']}; intake position: {intake if intake is not None else 'not reconstructed'}"
    if "boundary" in view:
        yield view["boundary"]
    if pending := view.get("pending"):
        yield "Pending intake: " + ", ".join(map(_literal, pending))


def _hold(view):
    if "failure" in view:
        yield "  Extraction failure: " + _literal(view["failure"])
    for source, reason in sorted(view.get("unavailable_sources", {}).items()):
        yield f"  {source}: {reason}"
    if mismatched := view.get("mismatched_sources"):
        yield "  Changed source records: " + ", ".join(mismatched)
    if "expected_positions" in view:
        yield "  Expected positions: " + _literal(view["expected_positions"])


def _sources(view):
    for source, key in sorted(view.get("source_ids", {}).items()):
        anchor = view.get("source_anchors", {}).get(source)
        yield f"  {source}: {_literal(key)}" + (f" at {_literal(anchor)}" if anchor is not None else "")
        if view["status"] == "timeline" and (digest := view.get("source_record_sha256", {}).get(source)):
            yield f"    Record SHA-256: {digest}"


class _Evidence:
    def __init__(self, shared_sources=()):
        self.shared_sources = shared_sources
        self.spans = {}

    def details(self, view, *, side=None):
        def ref(source, span):
            # Only ignore the side when the full selected record is the same.
            key = (None if source in self.shared_sources else side, source,
                   span["startByte"], span["endByte"], span["quote"])
            number, uses = self.spans.setdefault(key, (len(self.spans) + 1, set()))
            uses.add(side)
            return f"[E{number}]"

        def contexts(source, links):
            return "; ".join(f"{kind} {ref(source, span)}" for kind, span in sorted(links.items()))

        if unresolved := view["unresolved_sources"]:
            yield "  Unresolved sources: " + ", ".join(unresolved)
        if unscoped := view["unscoped_sources"]:
            yield "  Item scope not established: " + ", ".join(unscoped)
        for row in view["rows"]:
            effect = "Use" if row["effect"] == "use" else "Do not use"
            yield f"  Source rule: {effect} {row['route']} (minutes {_minutes(row['first'], row['last'])})"
            for cite in row["citations"]:
                source = cite["source"]
                parts = [f"{source} {ref(source, cite)}"]
                if comparisons := cite["comparison_spans"]:
                    parts.append("comparison " + ", ".join(ref(source, span) for span in comparisons))
                if links := contexts(source, cite.get("context_spans", {})):
                    parts.append(links)
                yield "    " + "; ".join(parts)
        for source, headings in sorted(view["disjoint_unresolved_sources"].items()):
            scope = ", ".join(f"{h['item']} / {h['audience']} {ref(source, h)}" for h in headings)
            yield f"  {source}: unresolved, but for different scopes: {scope}"
        for field in ("overlapping_omitted_rules", "nonapplicable_omitted_rules"):
            for source, omissions in sorted(view.get(field, {}).items()):
                for rule in omissions:
                    heading = rule["heading"]
                    scope = f"{heading['item']} / {heading['audience']} {ref(source, heading)}"
                    window = _minutes(rule["first"], rule["last"])
                    links = contexts(source, rule["context_spans"])
                    span = ref(source, rule["rule"])
                    if field == "overlapping_omitted_rules":
                        message = f"omitted passage {span} overlaps this window ({scope}; minutes {window}); not used as guidance"
                    else:
                        reason = rule["reason"].replace("-", " ")
                        message = f"omitted rule {span} does not block this window ({reason}; {scope}; minutes {window})"
                    yield f"  {source}: {message}" + (f"; {links}" if links else "")

    def appendix(self):
        if self.spans:
            yield "\nLiteral evidence (byte ranges are start inclusive, end exclusive)"
        for (_, source, first, end, quote), (number, uses) in self.spans.items():
            side = "both" if len(uses) > 1 else next(iter(uses))
            label = f"{side}/{source}" if side else source
            yield f"  [E{number}] {label} [{first}:{end}] {_literal(quote)}"


def render(result, *, audience, item):
    """Keep windows and coverage intact; factor out only identical literal spans."""
    lines = [_heading(audience, item), *_snapshot(result)]
    evidence = _Evidence()
    if result["status"] != "timeline":
        lines.extend([f"\nNo timeline: {result['status']}", *_hold(result)])
    for segment in result["segments"]:
        view = segment["view"]
        lines.append(f"\n{_minutes(segment['first'], segment['last'])}: {_outcome(view)}")
        lines.extend(evidence.details(view))
    if result.get("source_ids"):
        lines.extend(["\nSelected source records", *_sources(result)])
    return "\n".join([*lines, *evidence.appendix()])


def _compare_records(sides):
    before, after = (sides[side]["source_record_sha256"] for side in ("before", "after"))
    shared = {label for label in before.keys() & after.keys() if before[label] == after[label]}
    return shared, sorted((before.keys() | after.keys()) - shared)


def _change_labels(change):
    def windows(view):
        bounds = {}
        for row in view["rows"]:
            bounds.setdefault((row["effect"], row["route"]), set()).add((row["first"], row["last"]))
        return bounds

    before, after = (windows(change[side]) for side in ("before", "after"))
    retimed = any(before[rule] != after[rule] for rule in before.keys() & after.keys())
    labels = [CHANGE_LABELS[kind] for kind in change["kinds"]]
    if retimed:
        # Preserve the structured diff and receipts; this is a text annotation.
        index = next((i for i, label in enumerate(labels) if label in {"evidence", "coverage", "presentation"}), len(labels))
        labels.insert(index, "source rule windows")
    return ", ".join(labels)


def _outcome_windows(changes):
    """Combine adjacent changes only when their reader outcomes move the same way."""
    windows = []
    for change in changes:
        if "outcome" not in change["kinds"]:
            continue
        transition = tuple(_outcome(change[side]) for side in ("before", "after"))
        first, last = change["first"], change["last"]
        if windows and windows[-1][1] + 1 == first and windows[-1][2] == transition:
            windows[-1] = (windows[-1][0], last, transition)
        else:
            windows.append((first, last, transition))
    return windows


def render_comparison(result):
    """Lead with reader outcomes, keeping the complete change details below."""
    lines = [_heading(result["audience"], result["item"]),
             f"Compared window: {_minutes(result['first'], result['last'])} minutes"]
    sides = result.get("sides", {})
    unavailable = result["status"] == "comparison-unavailable"
    shared, changed = ((), []) if unavailable else _compare_records(sides)
    evidence = _Evidence(shared)
    if unavailable:
        lines.append("Comparison unavailable; no diff")
        if "reason" in result:
            lines.append(f"  {result['reason']}")
    else:
        changes = result["changes"]
        outcomes = _outcome_windows(changes)
        if outcomes:
            lines.append("\nReader outcome changes (before → after)")
            for first, last, (before, after) in outcomes:
                lines.append(f"  {_minutes(first, last)}: {before} → {after}")
        elif changes:
            lines.append("Reader outcomes unchanged; see other changes below")
        else:
            lines.append("No rendered timeline changes in this window")
        if changed:
            lines.append("Selected source records changed: " + ", ".join(changed))
        if result.get("comparison_receipt") == "matched":
            lines.append("Comparison receipt matched")
        if changes:
            lines.append("\nChange details")
        for change in changes:
            window = _minutes(change["first"], change["last"])
            lines.append(f"\n{window}: Changed {_change_labels(change)}")
            for side in ("before", "after"):
                lines.append(f"  {side.capitalize()}: {_outcome(change[side])}")
                lines.extend("  " + line for line in evidence.details(change[side], side=side))
    for side, view in sides.items():
        lines.append(f"\n{side.capitalize()} selection")
        lines.extend(_snapshot(view))
        if view["status"] != "timeline":
            lines.extend([f"  Status: {view['status']}", *_hold(view)])
        lines.extend(_sources(view))
    return "\n".join([*lines, *evidence.appendix()])
