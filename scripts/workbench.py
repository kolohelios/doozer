"""A fixture-driven local reconciliation experiment, not a durable ingest service."""

import argparse
import copy
import functools
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from scripts.jev_probe import export_cue


ROOT = Path(__file__).resolve().parents[1]
CONTRACTS = ROOT / "experiments/workbench/contracts.cue"
SOURCE_FIELDS = ("kind", "text", "anchor", "saidAt", "scope", "replyTo", "derivedFrom", "attributedTo", "excerpts", "origin")


@functools.lru_cache(maxsize=512)
def _validate(definition, encoded):
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "value.json"
        path.write_text(encoded)
        result = subprocess.run(
            ["cue", "vet", "-c", str(CONTRACTS), str(path), "-d", definition],
            capture_output=True, text=True,
        )
    if result.returncode:
        raise ValueError(f"{definition} contract rejected; payload suppressed")


def validate(definition, value):
    _validate(definition, json.dumps(value, sort_keys=True, allow_nan=False))


class MissingReplacementSources(ValueError):
    def __init__(self, claim_id, replacement_id, missing_source_ids):
        super().__init__("replacement drops source discovery paths")
        self.detail = {"retiring_claim_id": claim_id, "replacement_claim_id": replacement_id,
                       "missing_source_ids": sorted(missing_source_ids)}


def new_state():
    return {
        "revision": 0, "received": {}, "processed": [], "claims": {},
        "history": {}, "redirects": {}, "journal": [],
    }


def receive(state, source_id, source):
    value = {key: copy.deepcopy(source[key]) for key in SOURCE_FIELDS if key in source}
    if "excerpts" in value:
        citation_passages(value)
    if "origin" in value:
        validate("#SourceOrigin", value["origin"])
        if value["origin"]["artifact"] != source_id:
            raise ValueError("source identity disagrees with recorded origin")
    if source_id in state["received"] and state["received"][source_id] != value:
        raise ValueError("source identity reused with different content")
    state["received"][source_id] = value


def citation_passages(source):
    """Discontinuous excerpts share an artifact, but a citation cannot cross their gaps."""
    if "excerpts" not in source:
        return (source["text"],)
    validate("#SourceExcerpts", source["excerpts"])
    previous, passages = 0, []
    for excerpt in source["excerpts"]:
        raw = excerpt["text"].encode()
        if (not previous <= excerpt["startByte"] < excerpt["endByte"]
                or len(raw) != excerpt["endByte"] - excerpt["startByte"]
                or hashlib.sha256(raw).hexdigest() != excerpt["sha256"]
                or ("origin" in source and excerpt["endByte"] > source["origin"]["bodyBytes"])):
            raise ValueError("invalid source excerpt range or digest")
        previous = excerpt["endByte"]
        passages.append(excerpt["text"])
    if source["text"] != "\n\n".join(passages):
        raise ValueError("source index text disagrees with retained excerpts")
    return tuple(passages)


def check_evidence(assertion, sources, *, canonical):
    seen = set()
    for citation in assertion["evidence"]:
        source_id, quote = citation["source"], citation["quote"]
        if source_id not in sources or not any(quote in text for text in citation_passages(sources[source_id])):
            raise ValueError("unavailable source or fabricated quotation")
        if canonical and sources[source_id]["kind"] == "projection":
            raise ValueError("derived projections cannot corroborate canonical claims")
        if (source_id, quote) in seen:
            raise ValueError("duplicate citation")
        seen.add((source_id, quote))


def retrieval(state, analysis):
    query = " ".join(item["text"] + " " + item["scope"] for item in analysis["assertions"])
    terms = set(re.findall(r"[a-z0-9]+", query.lower()))
    cited = {c["source"] for item in analysis["assertions"] for c in item["evidence"]}
    scores = []
    for claim_id, claim in state["claims"].items():
        words = set(re.findall(r"[a-z0-9]+", (claim["text"] + " " + claim["scope"]).lower()))
        linked = any(c["source"] in cited for c in claim["evidence"])
        score = len(terms & words) + 10 * linked
        if score:
            scores.append((score, claim_id))
    result = {
        "method": "lexical-and-links", "revision": state["revision"],
        "candidates": [key for _, key in sorted(scores, key=lambda x: (-x[0], x[1]))],
        "protected": copy.deepcopy(list(state["claims"].values())),
    }
    validate("#Retrieval", result)
    return result


def commit(state, patch, batch, analysis, route, *, replay_of=None, maintenance=False):
    """Validate against a copy; publish all canonical effects or none."""
    if type(maintenance) is not bool:
        raise ValueError("maintenance mode must be explicit boolean")
    validate("#Patch", patch)
    validate("#Analysis", analysis)
    validate("#Route", route)
    if patch["baseRevision"] != state["revision"]:
        raise ValueError("stale neighborhood revision")
    if maintenance and batch:
        raise ValueError("maintenance cannot pretend to ingest new evidence")
    if (not batch and not maintenance) or len(batch) != len(set(batch)) or set(batch) & set(state["processed"]):
        raise ValueError("processing batch must contain distinct, not-yet-processed sources")
    if not set(batch) <= state["received"].keys():
        raise ValueError("unreceived processing batch")
    available_ids = set(state["processed"]) | set(batch)
    available = {key: state["received"][key] for key in available_ids}
    for assertion in analysis["assertions"]:
        check_evidence(assertion, available, canonical=False)
    if replay_of is not None:
        original = replay_record(state, replay_of)
        expected = copy.deepcopy(original["patch"])
        expected["baseRevision"] = state["revision"]
        if (patch != expected or batch != original["batch"] or maintenance != original.get("maintenance", False)
                or analysis != original["analysis"] or route != original["route"]
                or material(state) != material(historical_view(state, replay_of))):
            raise ValueError("replay requires the exact accepted patch and original material preconditions")
    proposed = copy.deepcopy(state)
    additions, retirements = {}, {}
    for operation in patch["operations"]:
        if operation["op"] == "add":
            assertion = operation["assertion"]
            claim_id = assertion["id"]
            if (claim_id in additions or claim_id in state["claims"]
                    or (claim_id in state["history"] and (replay_of is None or state["history"][claim_id] != assertion))):
                raise ValueError("claim identity already exists; use an explicit new revision")
            check_evidence(assertion, available, canonical=True)
            additions[claim_id] = copy.deepcopy(assertion)
        else:
            claim_id = operation["id"]
            if claim_id not in state["claims"] or claim_id in retirements:
                raise ValueError("retirement must name one active claim exactly once")
            retirements[claim_id] = operation
    active = copy.deepcopy(state["claims"])
    active.update(additions)
    for claim_id, retirement in retirements.items():
        replacement = retirement["replacement"]
        if replacement not in active or replacement in retirements or replacement == claim_id:
            raise ValueError("retirement requires a surviving replacement")
        old_evidence = {c["source"] for c in active[claim_id]["evidence"]}
        new_evidence = {c["source"] for c in active[replacement]["evidence"]}
        if not old_evidence <= new_evidence:
            raise MissingReplacementSources(claim_id, replacement, old_evidence - new_evidence)
        proposed["redirects"][claim_id] = replacement
        del active[claim_id]
    if set(patch["accounting"]) != set(batch):
        raise ValueError("unaccounted or extraneous incoming source")
    for source_id, disposition in patch["accounting"].items():
        claim_ids = disposition["claims"]
        if not set(claim_ids) <= active.keys():
            raise ValueError("source accounting must name surviving claims")
        cited = {c["source"] for claim_id in claim_ids for c in active[claim_id]["evidence"]}
        if disposition["mode"] == "represented":
            if source_id not in cited:
                raise ValueError("incoming source is not represented by its declared claims")
        else:
            basis = disposition["basis"]
            check_evidence({"evidence": basis},
                           {key: state["received"][key] for key in state["processed"]}, canonical=True)
            if not {item["source"] for item in basis} <= cited:
                raise ValueError("dependent no-op basis must support the declared claims")
    # No old active claim can disappear without an explicit retirement record.
    proposed["claims"] = active
    proposed["history"].update(copy.deepcopy(additions))
    proposed["processed"] = sorted(available_ids)
    if patch["operations"]:
        proposed["revision"] += 1
    if maintenance and not patch["operations"]:
        return copy.deepcopy(state)  # No source processing or semantic effect to journal.
    proposed["journal"].append({
        "kind": "patch", "maintenance": maintenance, "revision": proposed["revision"], "batch": list(batch),
        **before_record(state), "replayOf": replay_of, "patch": copy.deepcopy(patch),
        "analysis": copy.deepcopy(analysis), "route": copy.deepcopy(route),
    })
    # Projection construction must succeed before publishing the new state.
    project(proposed)
    return proposed


def maintain(state, patch, analysis, route):
    """Source-free local maintenance; only already-processed evidence is eligible."""
    return commit(state, patch, [], analysis, route, maintenance=True)


def material(state):
    """Operational knowledge/processing view, not natural-language equivalence."""
    return {key: copy.deepcopy(state[key]) for key in ("claims", "redirects", "processed")}


def before_record(state):
    return {"before": copy.deepcopy(state["claims"]), "beforeRedirects": copy.deepcopy(state["redirects"]),
            "beforeProcessed": list(state["processed"]), "beforeRevision": state["revision"]}


def historical_view(state, position):
    """View after a journal prefix; positions include processing-only no-ops."""
    if type(position) is not int or not 0 <= position <= len(state["journal"]):
        raise ValueError("invalid historical journal position")
    if position == len(state["journal"]):
        return {"revision": state["revision"], **material(state)}
    record = state["journal"][position]
    if not {"before", "beforeRedirects", "beforeProcessed", "beforeRevision"} <= record.keys():
        raise ValueError("legacy journal lacks recovery metadata; no inferred repair")
    return {"revision": record["beforeRevision"], "claims": copy.deepcopy(record["before"]),
            "redirects": copy.deepcopy(record["beforeRedirects"]), "processed": list(record["beforeProcessed"])}


def reconciliation_prefix(state, position):
    """Limit a reader to recorded reconciliation; do not reconstruct intake."""
    view = historical_view(state, position)
    known_claims = set(view["claims"]) | set(view["redirects"])
    known_sources = set(view["processed"])
    journal = state["journal"][:position]
    for entry in journal:
        if entry["kind"] == "patch":
            known_sources.update(entry["batch"])
            known_claims.update(op["assertion"]["id"] for op in entry["patch"]["operations"] if op["op"] == "add")
    history = {key: state["history"][key] for key in known_claims}
    known_sources.update(c["source"] for claim in history.values() for c in claim["evidence"])
    return {**view, "history": history, "received": {key: state["received"][key] for key in known_sources}, "journal": journal}


def restore(state, request):
    """Append a compensating local recovery event; never erase sources/history."""
    validate("#Restore", request)
    if request["baseRevision"] != state["revision"]:
        raise ValueError("stale restore revision")
    if not request["reason"].strip():
        raise ValueError("restore needs a reason")
    view = historical_view(state, request["targetPosition"])
    if material(view) == material(state):
        return copy.deepcopy(state)
    available = {key: state["received"][key] for key in view["processed"]}
    for claim_id, claim in view["claims"].items():
        if state["history"].get(claim_id) != claim:
            raise ValueError("recovery cannot rewrite immutable claim history")
        check_evidence(claim, available, canonical=True)
    proposed = copy.deepcopy(state)
    proposed.update(material(view))
    proposed["revision"] += 1  # Do not reset versions and make stale patches current again.
    proposed["journal"].append({"kind": "restore", "revision": proposed["revision"],
                                **before_record(state), "request": copy.deepcopy(request)})
    for alias in proposed["redirects"]:
        if resolve(proposed, alias) is None:
            raise ValueError("recovery contains a broken historical reference")
    project(proposed)
    return proposed


def replay_record(state, position):
    historical_view(state, position)  # Validate position and recovery metadata.
    if position == len(state["journal"]) or state["journal"][position].get("kind") != "patch":
        raise ValueError("replay requires a recorded patch, not a restore event")
    return copy.deepcopy(state["journal"][position])


def replay(state, position, *, base_revision):
    """Revalidate one exact prior local patch against its original material view."""
    if type(base_revision) is not int or base_revision != state["revision"]:
        raise ValueError("stale replay revision")
    record = replay_record(state, position)
    patch = copy.deepcopy(record["patch"])
    patch["baseRevision"] = base_revision
    return commit(state, patch, record["batch"], record["analysis"], record["route"], replay_of=position, maintenance=record.get("maintenance", False))


def audit_journal(state):
    """Rebuild recorded reconciliation under current rules, not historical intake."""
    if len(state["journal"]) > 256:
        raise ValueError("journal audit exceeds 256 entries; no partial audit performed")
    rebuilt = new_state()
    rebuilt["received"] = state["received"]
    for position, entry in enumerate(state["journal"], 1):
        try:
            if entry["kind"] == "restore":
                next_state = restore(rebuilt, entry["request"])
            elif entry["kind"] == "patch" and entry["replayOf"] is not None:
                next_state = replay(rebuilt, entry["replayOf"], base_revision=rebuilt["revision"])
            elif entry["kind"] == "patch" and type(entry["maintenance"]) is bool:
                next_state = commit(rebuilt, entry["patch"], entry["batch"], entry["analysis"], entry["route"],
                                    maintenance=entry["maintenance"])
            else:
                raise ValueError("unsupported journal entry")
            if len(next_state["journal"]) != position or next_state["journal"][-1] != entry:
                raise ValueError("rebuilt entry differs")
        except (ValueError, KeyError, TypeError, RecursionError):
            raise ValueError(f"journal audit failed at reconciliation position {position}") from None
        rebuilt = next_state
    if rebuilt != state:
        raise ValueError("journal audit rebuilt a different final state")


def rehearse_recovery(before, after):
    """Exercise the last patch in memory, including any change to processing coverage."""
    if after == before:
        return {"status": "not-exercised-no-change"}
    position = len(before["journal"])
    restored = restore(after, {"baseRevision": after["revision"], "targetPosition": position,
                               "reason": "Rehearse recovery in an isolated inspection copy."})
    replayed = replay(restored, position, base_revision=restored["revision"])
    if (material(restored) != material(before) or material(replayed) != material(after)
            or any(view[key] != after[key] for view in (restored, replayed) for key in ("received", "history"))):
        raise ValueError("isolated inspection recovery did not preserve material state and history")
    return {"status": "exercised-in-isolated-copy", "target_prefix": position,
            "replayed_position": position + 1}


def reference_path(state, claim_id):
    path, visited = [claim_id], {claim_id}
    while claim_id in state["redirects"]:
        claim_id = state["redirects"][claim_id]
        if claim_id in visited:
            raise ValueError("cyclic historical reference")
        visited.add(claim_id)
        path.append(claim_id)
    return path


def resolve(state, claim_id):
    return copy.deepcopy(state["claims"].get(reference_path(state, claim_id)[-1]))


def _check_scope(scope):
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("scope must be a nonempty exact label")


def scoped_claims(state, scope):
    if scope is None:
        return state["claims"]
    _check_scope(scope)
    return {key: claim for key, claim in state["claims"].items() if claim["scope"] == scope}


def project(state, *, title="Retry safety", scope=None, reconciliation_only=False):
    claims = scoped_claims(state, scope)
    claim_ids = sorted(claims)
    lines = []
    for key in claim_ids:
        claim = claims[key]
        refs = ", ".join(
            f"[{c['source']}]({state['received'][c['source']]['anchor']})"
            for c in claim["evidence"]
        )
        lines.append(f"- **{claim['scope']}** ({claim['attribution']}): {claim['text']} Sources: {refs}")
    body = "\n".join(lines) or ("No reconciled claims yet." if scope is None else "No reconciled claims match the requested scope.")
    if reconciliation_only:
        coverage = f"Recorded reconciliation prefix: {len(state['processed'])} processed sources. Historical intake and pending coverage are unknown."
    else:
        coverage = f"Processed source snapshot: {len(state['processed'])} of {len(state['received'])} locally received sources."
        if set(state["received"]) - set(state["processed"]):
            coverage += " Received evidence remains unreconciled; this view does not include all received material."
    if scope is not None:
        coverage += " Exact scope selection only; it does not determine which guidance is current or complete."
    cited = sorted({c["source"] for claim in claims.values() for c in claim["evidence"]})
    notices = []
    for key in cited:
        origin = state["received"][key].get("origin")
        if origin:
            notices.append(origin["attribution"] + "\n\n" + origin["rights"] + "\n\n" + origin.get("legalNotice", ""))
    if notices:
        body += "\n\n## Source attribution and separate terms\n\n" + "\n\n".join(notices)
    result = {
        "revision": state["revision"], "claims": claim_ids,
        "handbook": "# " + title + "\n\n" + coverage + "\n\n" + body,
        "agentContext": "# Scoped evidence context\n\nApply only within each stated scope; this context is not unconditional authorization.\n\n" + coverage + "\n\n" + body,
    }
    validate("#Projection", result)
    return result


def discovery_terms(query):
    return set(re.findall(r"[a-z0-9]+", query.lower())) - {
        "the", "a", "an", "is", "are", "can", "i", "we", "what", "of", "to", "for", "in",
    }


def discover_scopes(state, query):
    """Nominate stored scope labels, without deciding applicability."""
    terms = discovery_terms(query)
    matches = {}
    for claim_id, claim in state["claims"].items():
        words = set(re.findall(r"[a-z0-9]+", (claim["text"] + " " + claim["scope"]).lower()))
        if terms & words:
            matches.setdefault(claim["scope"], []).append(claim_id)
    return {
        "revision": state["revision"],
        "pending": sorted(set(state["received"]) - set(state["processed"])),
        "status": "scope-options" if matches else "no-matching-scopes",
        "coverage": {"processed_sources": list(state["processed"]),
                     "boundary": "Lexical matches in active claims only, not historical aliases. No scope is selected or inferred applicable. No match does not establish global absence."},
        "options": [{"scope": scope, "matched_claim_ids": sorted(ids)} for scope, ids in sorted(matches.items())],
    }


def recorded_reply_context(received, processed, parent):
    """Distinguish a visible parent from pending intake and missing context."""
    if parent not in processed:
        return {"status": "pending" if parent in received else "missing"}
    record = received[parent]
    return {"status": "processed", "anchor": record["anchor"], "passages": list(citation_passages(record))}


def quote_locations(source, quote):
    """Locate literal UTF-8 matches without choosing an intended occurrence."""
    if not quote:
        raise ValueError("quotation must be nonempty")
    passages = citation_passages(source)
    offsets = [row["startByte"] for row in source["excerpts"]] if "excerpts" in source else [0]
    needle = quote.encode()
    result = {"basis": "recorded-source-bytes" if "excerpts" in source else "retained-text-utf8",
              "matches": [], "truncated": False}
    for offset, passage in zip(offsets, passages):
        raw = passage.encode()
        start = raw.find(needle)
        while start >= 0:
            if len(result["matches"]) == 8:
                result["truncated"] = True
                return result
            result["matches"].append({"startByte": offset + start, "endByte": offset + start + len(needle)})
            start = raw.find(needle, start + 1)
    return result


MAX_LINEAGE_SOURCES = 32


def declared_lineage(state, source_ids):
    """Trace declared inputs breadth-first without opening unprocessed records."""
    received, processed = state["received"], set(state["processed"])
    queue, known, sources = [], set(), {}
    truncated = False

    def admit(key):
        nonlocal truncated
        if key not in known:
            if len(known) >= MAX_LINEAGE_SOURCES:
                truncated = True
                return False
            known.add(key)
            queue.append(key)
        return True

    roots = list(dict.fromkeys(key for key in source_ids if admit(key)))
    for key in queue:
        if key not in processed:
            sources[key] = {"status": "pending" if key in received else "missing"}
            continue
        source = received[key]
        parents = [parent for parent in dict.fromkeys(source.get("derivedFrom", [])) if admit(parent)]
        sources[key] = {"status": "processed", "anchor": source["anchor"], "kind": source["kind"],
                        "declared_derived_from": parents}
    return {"roots": roots, "sources": sources, "truncated": truncated,
            "boundary": "Declared derivation only. Pending or missing records are not expanded. "
                        "Shared lineage is not additional support; absent links do not establish independence."}


def claim_evidence(state, claim_id, *, locate_quotes=False, lineage=False):
    """Read literal citations and one hop of recorded reply context for an exact claim ID."""
    active = claim_id in state["claims"]
    claim = state["claims"].get(claim_id) if active else state["history"].get(claim_id)
    result = {"revision": state["revision"], "status": "active-claim" if active else "historical-claim" if claim else "unknown-claim",
              "claim": copy.deepcopy(claim), "citations": [], "reply_context": {}, "derivation_inputs": {},
              "boundary": "Recorded citations are not entailment verdicts. Reply context and declared lineage are not additional support; "
                          "an absent derivation link does not establish independence."}
    if lineage:
        result["declared_lineage"] = declared_lineage(state, (row["source"] for row in claim["evidence"]) if claim else ())
    if claim is None:
        return result
    received, processed = state["received"], set(state["processed"])
    for citation in claim["evidence"]:
        key = citation["source"]
        source = received[key]
        entry = {**citation, "anchor": source["anchor"], "coverage": "processed" if key in processed else "pending"}
        if locate_quotes and key in processed:
            entry["quote_locations"] = quote_locations(source, citation["quote"])
        if "replyTo" in source:
            parent = source["replyTo"]
            entry["reply_to"] = parent
            if parent not in result["reply_context"]:
                result["reply_context"][parent] = recorded_reply_context(received, processed, parent)
        if source.get("derivedFrom"):
            entry["declared_derived_from"] = list(source["derivedFrom"])
            for parent in entry["declared_derived_from"]:
                result["derivation_inputs"][parent] = (
                    {"status": "processed", "anchor": received[parent]["anchor"], "kind": received[parent]["kind"]}
                    if parent in processed else {"status": "pending" if parent in received else "missing"})
        result["citations"].append(entry)
    return result


def _current_reference(state, claim_id):
    target = resolve(state, claim_id)
    return {"id": target["id"], "scope": target["scope"]} if target else None


def discover_scope_history(state, scope):
    """Find inactive assertions by their original exact scope, not as current guidance."""
    _check_scope(scope)
    records = []
    for ref, historical in sorted(state["history"].items()):
        if ref in state["claims"] or historical["scope"] != scope:
            continue
        records.append({"historical": copy.deepcopy(historical),
                        "sources": {c["source"]: state["received"][c["source"]]["anchor"] for c in historical["evidence"]},
                        "current_reference": _current_reference(state, ref)})
    return {"revision": state["revision"], "exact_scope": scope, "records": records,
            "status": "historical-matches" if records else "no-matching-history",
            "pending": sorted(set(state["received"]) - set(state["processed"])),
            "boundary": "Inactive assertions only. A current reference does not establish applicability to the historical scope."}


def claim_record_key(claim, *, ignore_evidence=False):
    excluded = {"id", "evidence"} if ignore_evidence else {"id"}
    return json.dumps({key: value for key, value in claim.items() if key not in excluded},
                      sort_keys=True, separators=(",", ":"), allow_nan=False)


def group_exact_hits(hits):
    """Group already-ranked exact hits without pooling scores or reordering groups."""
    groups = {}
    for hit in hits:
        key = claim_record_key(hit["claim"])
        if key not in groups:
            groups[key] = {**hit, "also_matched": []}
        else:
            groups[key]["also_matched"].append({"claim_id": hit["claim"]["id"],
                                                 **{k: v for k, v in hit.items() if k not in {"claim", "sources"}}})
    return list(groups.values())


def discover(state, query, *, scope=None, match_details=False, group_exact=False, limit=None):
    if limit is not None and (type(limit) is not int or not 1 <= limit <= 64):
        raise ValueError("claim search limit must be between 1 and 64")
    terms = discovery_terms(query)

    def matching_fields(key, claim):
        return {field: terms.intersection(re.findall(r"[a-z0-9]+", value.lower()))
                for field, value in (("id", key), ("text", claim["text"]), ("scope", claim["scope"]))}

    hits = []
    for claim_id, claim in scoped_claims(state, scope).items():
        current = matching_fields(claim_id, claim)
        former = {key: matching_fields(key, state["history"][key]) for key in state["redirects"]
                  if (scope is None or state["history"][key]["scope"] == scope) and resolve(state, key)["id"] == claim_id}
        current_words = set().union(*current.values())
        score = len(current_words.union(*(words for fields in former.values() for words in fields.values())))
        if score:
            hit = {
                "score": score, "claim": copy.deepcopy(claim),
                "historical_matches": [key for key, fields in former.items() if fields["text"] or fields["scope"]],
                "sources": {c["source"]: state["received"][c["source"]]["anchor"] for c in claim["evidence"]},
            }
            if match_details:
                hit["match_details"] = {
                    "current": {field: sorted(words) for field, words in current.items()},
                    "historical": [{"claim_id": key, **{field: sorted(words) for field, words in fields.items()}}
                                   for key, fields in former.items() if any(fields.values())],
                    "historical_only": not current_words,
                }
            hits.append(hit)
    ranked = sorted(hits, key=lambda item: (-item["score"], item["claim"]["id"]))
    rows = group_exact_hits(ranked) if group_exact else ranked
    return {
        "revision": state["revision"],
        "pending": sorted(set(state["received"]) - set(state["processed"])),
        "status": "matches" if ranked else "no-matching-knowledge",
        "coverage": {"processed_sources": list(state["processed"]),
                     "boundary": "Bounded local lexical search; no match does not establish global absence.",
                     **({"match_boundary": "Matching words and redirects are navigation, not evidence of support or applicability."}
                        if match_details else {}),
                     **({"exact_scope": scope, "scope_boundary": "Scope selection does not infer applicability or supersession."}
                        if scope is not None else {})},
        "hits": rows[:limit],
        **({"hit_limit": limit, "matching_hits": len(rows), "truncated": len(rows) > limit}
           if limit is not None else {}),
        **({"ungrouped_hit_count": len(ranked),
            "grouping_boundary": "Only matched records identical apart from ID are grouped. No records were retired."}
           if group_exact else {}),
    }


def scope_impact(before, after):
    """Report label and active membership changes, separately from history."""
    def membership(state):
        groups = {}
        for key, claim in state["claims"].items():
            groups.setdefault(claim["scope"], set()).add(key)
        return groups

    previous, current = membership(before), membership(after)
    changes = []
    for scope in sorted(previous.keys() | current.keys()):
        old, new = previous.get(scope, set()), current.get(scope, set())
        if old != new:
            changes.append({"scope": scope, "active_before": len(old), "active_after": len(new),
                            "added_claim_ids": sorted(new - old), "removed_claim_ids": sorted(old - new)})
    return {"added_active_scopes": sorted(current.keys() - previous.keys()),
            "lost_active_scopes": [{"scope": scope, "historical_claim_ids": sorted(previous[scope] & after["history"].keys())}
                                   for scope in sorted(previous.keys() - current.keys())],
            "active_membership_changes": changes,
            "boundary": "Exact labels and membership only, not reader usefulness. Historical access does not restore active scope or establish applicability."}


def missing_exact_citations(original, target):
    carried = {(c["source"], c["quote"]) for c in target["evidence"]}
    return [copy.deepcopy(c) for c in original["evidence"] if (c["source"], c["quote"]) not in carried]


def citation_impact(before, after):
    """Report exact quotations not carried to a retired claim's replacement."""
    losses = []
    for key in sorted(before["claims"].keys() - after["claims"].keys()):
        replacement = resolve(after, key)
        if replacement is None:
            continue
        missing = missing_exact_citations(before["claims"][key], replacement)
        if missing:
            losses.append({"retired_claim_id": key, "replacement_id": replacement["id"], "missing_exact_citations": missing})
    return {"changes": losses,
            "boundary": "Exact citations on the replacement only; history retains the original citations. Not a semantic verdict."}


def reused_active_citations(before, after):
    """Find additions whose exact citations are already present on surviving peers."""
    additions = after["claims"].keys() - before["claims"].keys()
    if not additions:
        return []
    by_scope = {}
    for key in sorted(before["claims"].keys() & after["claims"].keys()):
        claim = after["claims"][key]
        index = by_scope.setdefault(claim["scope"], {})
        for c in claim["evidence"]:
            index.setdefault((c["source"], c["quote"]), set()).add(key)
    matches = []
    for key in sorted(additions):
        claim = after["claims"][key]
        index = by_scope.get(claim["scope"], {})
        citations = {(c["source"], c["quote"]) for c in claim["evidence"]}
        if citations and citations <= index.keys():
            matches.append({"claim_id": key, "scope": claim["scope"],
                            "surviving_claim_ids": sorted(set().union(*(index[c] for c in citations)))})
    return matches


def scope_view(state, scope):
    if scope is None:
        raise ValueError("browse requires an exact scope")
    claims = scoped_claims(state, scope)
    received = state["received"]
    sources = sorted({citation["source"] for claim in claims.values() for citation in claim["evidence"]})
    return {"revision": state["revision"], "exact_scope": scope,
            "status": "matches" if claims else "no-matching-knowledge",
            "claims": [claims[key] for key in sorted(claims)],
            "source_anchors": {key: received[key]["anchor"] for key in sources},
            "pending": sorted(received.keys() - set(state["processed"])),
            "boundary": "Exact active scope only; no inference about applicability or completeness."}


def historical_reference_changes(before, after, *, scope=None):
    """Compare resolved targets of claims already inactive in both views."""
    changes = []
    for key in sorted(before["redirects"].keys() | after["redirects"].keys()):
        if key in before["claims"] or key in after["claims"] or key not in before["history"] or key not in after["history"]:
            continue
        if scope is not None and before["history"][key]["scope"] != scope:
            continue
        old_ref, new_ref = (_current_reference(state, key) for state in (before, after))
        if old_ref != new_ref:
            changes.append({"claim_id": key, "before": old_ref, "after": new_ref})
    return changes


def _historical_access(state, removed_ids):
    return {"historical_access": [{"claim_id": key, "current_reference": _current_reference(state, key)}
                                  for key in removed_ids if key in state["history"] and key not in state["claims"]],
            "historical_boundary": "Use the original claim ID to inspect history. A reference does not establish applicability to the earlier scope."}


def compare_reader_views(before, after, query=None, *, scope=None):
    if query is not None:
        return compare_discovery(before, after, query, scope=scope)
    earlier, later = (scope_view(state, scope) for state in (before, after))
    old_ids = {claim["id"] for claim in earlier["claims"]}
    new_ids = {claim["id"] for claim in later["claims"]}
    removed = sorted(old_ids - new_ids)
    return {"exact_scope": scope, "before": earlier, "after": later,
            "removed_claim_ids": removed, "added_claim_ids": sorted(new_ids - old_ids),
            "historical_reference_changes": historical_reference_changes(before, after, scope=scope),
            **_historical_access(after, removed)}


def compare_discovery(before, after, query, *, scope=None):
    """Compare lexical access without inferring a change in meaning."""
    if not discovery_terms(query):
        raise ValueError("reader comparison requires a nonempty lexical query")
    earlier = discover(before, query, scope=scope)
    later = discover(after, query, scope=scope)
    old_ids = {hit["claim"]["id"] for hit in earlier["hits"]}
    new_ids = {hit["claim"]["id"] for hit in later["hits"]}
    lost = sorted(old_ids - new_ids)
    return {"query": query, "exact_scope": scope, "before": earlier, "after": later,
            "lost_hit_ids": lost, "gained_hit_ids": sorted(new_ids - old_ids),
            **_historical_access(after, lost)}


def process_batch(state, batch, backend, step_id):
    available = set(state["processed"]) | set(batch)
    if not available <= state["received"].keys():
        raise ValueError("corpus schedule processes unreceived evidence")
    context = {
        "sources": {key: copy.deepcopy(state["received"][key]) for key in sorted(available)},
        "incoming": batch, "already_processed": list(state["processed"]),
        "currentRevision": state["revision"],
        "current": copy.deepcopy(list(state["claims"].values())),
    }
    route = backend.route(step_id, copy.deepcopy(context))
    validate("#Route", route)
    # Routing cannot silently discard a newly received source or authorize a write.
    disposition = "analyze" if route["action"] == "no-op" else route["action"]
    context["route"] = {"action": disposition}
    analysis = backend.analyze(step_id, copy.deepcopy(context))
    validate("#Analysis", analysis)
    ids = [item["id"] for item in analysis["assertions"]]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate analysis assertion identity")
    for assertion in analysis["assertions"]:
        check_evidence(assertion, context["sources"], canonical=False)
    context["analysis"] = analysis
    context["retrieval"] = retrieval(state, analysis)
    patch = backend.reason(step_id, copy.deepcopy(context))
    return commit(state, patch, batch, analysis, route), disposition


def run(scenario, backend, *, through=None, checkpoint=None):
    state, snapshots = new_state(), []
    step_ids = {step["id"] for step in scenario["steps"]}
    if through is not None and through not in step_ids:
        raise ValueError("unknown stopping checkpoint")
    for step in scenario["steps"]:
        for source_id in step["receive"]:
            receive(state, source_id, scenario["sources"][source_id])
        # Capture receipt before model work; this local artifact is not an ingest ACK.
        if checkpoint:
            checkpoint(state, snapshots, backend.trace)
        batch = sorted(set(step["reconcile"]) - set(state["processed"]))
        disposition = "received-only" if not step["reconcile"] else "exact-replay"
        if batch:
            try:
                state, disposition = process_batch(state, batch, backend, step["id"])
            except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError):
                if checkpoint:
                    checkpoint(state, snapshots, backend.trace)
                raise
        snapshots.append({
            "step": step["id"], "disposition": disposition,
            "revision": state["revision"],
            "pending": sorted(set(state["received"]) - set(state["processed"])),
            "projection": project(state),
            "discovery": discover(state, "notifications"),
        })
        if checkpoint:
            checkpoint(state, snapshots, backend.trace)
        if step["id"] == through:
            break
    return {"state": state, "snapshots": snapshots, "trace": backend.trace}


def review(scenario, snapshots):
    """Evaluator-side rubrics, joined only after all model stages have finished."""
    expected = {step["id"]: step["expect"] for step in scenario["steps"]}
    actual = {item["step"]: item for item in snapshots}
    result = []
    for snapshot in snapshots:
        rubric = expected[snapshot["step"]]
        structural = {"pending_matches": snapshot["pending"] == rubric["pending"]}
        if "equivalentTo" in rubric:
            old = actual[rubric["equivalentTo"]]
            structural["active_claims_unchanged"] = snapshot["projection"]["claims"] == old["projection"]["claims"]
        result.append({
            "step": snapshot["step"], "structural": structural,
            "required": rubric["must"], "forbidden": rubric["mustNot"],
            "actual": snapshot["projection"]["handbook"],
            "semantic_judgment": "pending-human-review",
        })
    return result


def save(path, state, snapshots, trace, *, evaluation=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic visibility of a local snapshot, not a claim of fsync/crash durability.
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump({"state": state, "snapshots": snapshots, "trace": trace, "evaluation": evaluation}, stream, indent=2, allow_nan=False)
    temporary.replace(path)


def main(argv=None):
    from scripts.workbench_models import LiveBackend, RecordedBackend

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--router", choices=("rules", "jev"), default="rules", help="live routing backend; default rules makes no routing API call")
    parser.add_argument("--analysis-model")
    parser.add_argument("--reasoning-model")
    parser.add_argument("--budget-usd", type=float)
    parser.add_argument("--max-calls", type=int, default=18)
    parser.add_argument("--through")
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", help="new local JSON artifact, e.g. runs/retry.json")
    files.add_argument("--inspect", help="inspect an existing artifact offline; never calls models")
    parser.add_argument("--query", default="notifications", help="lexical query for --inspect")
    parser.add_argument("--reference", help="historical claim ID to resolve with --inspect")
    scopes = parser.add_mutually_exclusive_group()
    scopes.add_argument("--scope", help="exact claim scope for offline discovery and projection")
    scopes.add_argument("--find-scopes", action="store_true", help="list candidate scopes for the query without selecting one")
    scopes.add_argument("--scope-history", help="look up inactive assertions by their original exact scope")
    scopes.add_argument("--claim-evidence", help="show citations and reply context for an exact claim ID in the saved state")
    args = parser.parse_args(argv)
    if args.live and args.inspect:
        parser.error("inspection is always offline")
    if (args.scope is not None or args.find_scopes or args.scope_history is not None or args.claim_evidence is not None) and not args.inspect:
        parser.error("reader options require --inspect")
    if (args.find_scopes or args.scope_history is not None or args.claim_evidence is not None) and args.reference:
        parser.error("resolve references separately from scope and evidence lookups")
    if args.output and Path(args.output).exists():
        parser.error("output already exists; use a new run path")
    try:
        if args.inspect:
            artifact = json.loads(Path(args.inspect).read_text())
            # Batch inspection reports nest the same saved state under inspection.
            state = artifact["state"] if "state" in artifact else artifact["inspection"]["state"]
            if args.claim_evidence is not None:
                print(json.dumps(claim_evidence(state, args.claim_evidence), indent=2))
                return 0
            if args.find_scopes:
                print(json.dumps(discover_scopes(state, args.query), indent=2))
                return 0
            if args.scope_history is not None:
                print(json.dumps(discover_scope_history(state, args.scope_history), indent=2))
                return 0
            result = {"discovery": discover(state, args.query, scope=args.scope)}
            if args.scope is not None:
                result["projection"] = project(state, scope=args.scope, title="Selected scope")
            if args.reference:
                result["historical"] = state["history"].get(args.reference)
                target = resolve(state, args.reference)
                result["current"] = target if args.scope is None or (target and target["scope"] == args.scope) else None
            print(json.dumps(result, indent=2))
            return 0
        output = Path(args.output)
        corpus = export_cue(sorted((ROOT / "corpus").glob("*.cue")))
        backend = LiveBackend(args) if args.live else RecordedBackend()
        result = run(
            corpus["scenarios"]["retry-safety"], backend, through=args.through,
            checkpoint=lambda state, snapshots, trace: save(output, state, snapshots, trace),
        )
        save(output, result["state"], result["snapshots"], backend.trace,
             evaluation=review(corpus["scenarios"]["retry-safety"], result["snapshots"]))
        print(json.dumps({
            "mode": "live" if args.live else "recorded",
            "output": str(output), "revision": result["state"]["revision"],
            "checkpoints": len(result["snapshots"]), "stage_records": len(backend.trace),
            "network_calls": sum(item["network"] for item in backend.trace),
            "semantic_accuracy": "not-automatically-scored; review against corpus rubrics",
        }, indent=2))
        return 0
    except (ValueError, KeyError, TypeError, subprocess.CalledProcessError, OSError):
        print("Workbench stopped: invalid contract, model configuration, budget, or transport. No invalid patch was committed; inspect the last local artifact.")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
