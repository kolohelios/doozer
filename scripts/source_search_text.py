"""Human-readable source nominations; no ranking or evidence decisions."""

import json


def render(report):
    positions = report["positions"]
    position = positions["reconciliation"]
    lines = [f"Source search — reconciliation position {position}"]
    if positions["intake"] is None:
        lines.append("Pinned read; historical intake and pending coverage are unknown.")
    else:
        lines.append(f"Intake position {positions['intake']}; {report['pending_count']} pending (not searched).")

    # Stored labels and anchors are untrusted display data, not terminal escapes.
    quote = json.dumps
    selected = report.get("selected_source")
    if selected:
        lines.append(f"Selected record: {quote(selected['id'])} ({selected['status']}). No version fallback.")
    if not report["hits"]:
        if selected and selected["status"] != "processed":
            lines.append("The selected record was not searchable at this position.")
        else:
            lines.append("No lexical matches in the selected processed sources; this does not establish absence.")
    if report["truncated"]:
        lines.append(f"Showing {len(report['hits'])} of {report['matching_sources']} matching sources.")
    for hit in report["hits"]:
        lines.extend(("", f"{quote(hit['source_id'])} — {quote(hit['anchor'])}",
                      "Source words: " + ", ".join(hit["source_match_terms"])))
        if processing := hit.get("processing"):
            lines.append(f"Recorded disposition: {processing['mode']} at position {processing['position']} ({processing['kind']}).")
        literal = hit["literal_locations"]
        if literal["matches"]:
            basis = "original-document" if literal["basis"] == "recorded-source-bytes" else "retained-text"
            ranges = ", ".join(f"[{ref['startByte']}, {ref['endByte']})" for ref in literal["matches"])
            lines.append(f"Literal query ({basis} UTF-8 bytes): {ranges}")
            if literal["truncated"]:
                lines.append("  More literal occurrences not shown.")
            lines.append(f"  Record SHA-256: {hit['source_record_sha256']}")
        else:
            lines.append("No exact literal query in a retained passage.")
        for membership in ("active", "historical"):
            group = hit["usage"][membership]
            for claim in group["claims"]:
                words = ", ".join(claim["quote_match_terms"]) or "none"
                lines.append(f"  {membership.capitalize()} citation: {quote(claim['id'])} (scope {quote(claim['scope'])}); "
                             f"query words in its quotes from this source: {words}")
            if group["truncated"]:
                lines.append(f"  More {membership} citations not shown; see source-usage.")
        if not any(group["claims"] for group in hit["usage"].values()):
            lines.append("  No recorded citing claims in this view.")
    if any(hit["literal_locations"]["matches"] for hit in report["hits"]):
        lines.extend(("", f"To open an occurrence: source-span --source-id ID --expected-source-record-sha256 HASH "
                      f"--byte-range START END --at-position {position}"))
    lines.extend(("", "Search matches are navigation, not support or applicability. Historical citations are not current guidance."))
    if any(hit.get("processing") for hit in report["hits"]):
        lines.append("Processing dispositions describe past reconciliation, not current support.")
    return "\n".join(lines)
