"""Prepare one narrow draft-04 → draft-05 trial and exercise its transport offline."""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from scripts import deadline_transport, maintenance_call, maintenance_proposer as proposer
from scripts import standards_maintenance as loop, standards_request as request, workbench as wb
from scripts.split_judgment import provider


# Reviewed half-open byte ranges: both complete contents lists, draft 04's
# Problem field section, and draft 05's extension/type-definition transition.
RANGES = {
    "draft-04": ((2549, 4466, "a6a9d66573cb6db50173c91343cc9544c8f73da4e3b7a7a3e2c63c34af6d3b0b"),
                 (18788, 20617, "05a05332403a52f7ae6549b9a17e0f990da6836ad831400d0df9439fbbcb595b")),
    "draft-05": ((2537, 4381, "372dfc40ba1611a9d4bb4a9179f5c6b3aab088003a0454e87ac0a2587cfcf577"),
                 (17343, 21420, "62ba2af944030fcb3cb718e8496503df52c5601658edfb7fff2af4c95aa8c120")),
}
LIMITS = {"calls": 1, "retries": 0, "request_bytes": 32768, "response_bytes": 1048576,
          "timeout_seconds": 120, "output_tokens": 4096, "local_budget_usd": 0.16}
OFFLINE_ENDPOINT = "offline:standards-proposal-dry-run"


def _raw(payload):
    return json.dumps(payload, allow_nan=False).encode()


def _source(directory, key, origin):
    path = directory / ("doozer-" + key)
    with path.open("rb") as stream:
        raw = stream.read(origin["bodyBytes"] + 1)
    if (len(raw), sha256(raw).hexdigest()) != (origin["bodyBytes"], origin["bodySHA256"]):
        raise ValueError(f"pinned original mismatch: {key}")
    excerpts = []
    previous = 0
    for start, end, digest in RANGES[key]:
        if not 0 <= previous <= start < end <= len(raw) or sha256(raw[start:end]).hexdigest() != digest:
            raise ValueError(f"reviewed passage mismatch: {key}")
        excerpts.append({"startByte": start, "endByte": end, "sha256": digest, "text": raw[start:end].decode()})
        previous = end
    return excerpts


def _narrow(state, directory):
    if state["processed"] != ["draft-04"] or not state["claims"]:
        raise ValueError("expected the authored draft-04 view before draft-05 processing")
    batch = loop.prepare("checkpoint-06", state=state, source_id="draft-05")
    messages = loop.model_messages(batch)
    frozen = batch["protocol"]["frozen"]
    context = json.loads(messages[1]["content"])
    if frozen["batch"] != ["draft-05"] or set(context["sources"]) != set(RANGES) or "commit_binding" in frozen:
        raise ValueError("unexpected source selection or durable binding")
    capture = frozen["capture_sha256"]
    selection = proposer.digest({"parent_capture_sha256": capture, "ranges": RANGES})
    for key, public in context["sources"].items():
        record = frozen["before"]["received"][key]
        if not record["origin"].get("legalNotice") or not record["origin"].get("attribution"):
            raise ValueError(f"source notice or attribution missing: {key}")
        excerpts = _source(directory, key, record["origin"])
        record["excerpts"] = excerpts
        record["text"] = "\n\n".join(row["text"] for row in excerpts)
        record["origin"]["captureSHA256"] = selection
        public.update(excerpts=deepcopy(excerpts), origin=deepcopy(record["origin"]))
        wb.validate("#InboxSource", record)
    # Apply and recovery use the narrowed evidence too; omitted bytes are not
    # available for new citations. Do not weaken protection of the old claim.
    protected = frozen["before"]["received"]
    for claim in context["current_claims"]:
        wb.check_evidence(claim, {"draft-04": protected["draft-04"]}, canonical=True)
    context["coverage"]["boundary"] = (
        "Only selected unmodified passages from the two named working drafts are shown, not either full document. "
        "Other sources and sections are not available for interpretation. Existing claims are shown in full."
    )
    messages[1]["content"] = json.dumps(context, sort_keys=True)
    frozen.update(messages=messages, parent_capture_sha256=capture, capture_sha256=selection)
    frozen["evaluation"] = {"boundary": "No approval or reference transfers from the full-context capture."}
    batch["protocol"]["sha256"] = proposer.digest(frozen)
    loop.check(batch)
    return batch


def _payload(batch):
    return {"model": request.ROLE["model"],
            "provider": {**provider(request.ROLE), "require_parameters": True, "zdr": True},
            "temperature": 0, "max_tokens": LIMITS["output_tokens"],
            "response_format": {"type": "json_object"}, "messages": loop.model_messages(batch)}


def _bounds(payload):
    size = len(_raw(payload))
    reserve = maintenance_call.reservation({"payload": payload, "kind": "proposer"}, {"roles": {"proposer": request.ROLE}})
    if size > LIMITS["request_bytes"] or reserve > LIMITS["local_budget_usd"]:
        raise ValueError("narrow request exceeds local limits; no truncation")
    return {"bytes": size, "reservation_usd": reserve, "sha256": sha256(_raw(payload)).hexdigest()}


def _offline_worker(path, endpoint, payload, token, timeout, maximum):
    """Spawn-compatible transport fixture. Never opens a socket or returns a proposal."""
    if (endpoint, token, timeout, maximum) != (OFFLINE_ENDPOINT, "offline-fixture", LIMITS["timeout_seconds"], LIMITS["response_bytes"]):
        raise ValueError("unexpected offline transport arguments")
    Path(path).write_text(json.dumps({"status": "received", "response": {"sha256": sha256(_raw(payload)).hexdigest()}}))


def dry_run(batch, payload, expected_sha256):
    bounds = _bounds(payload)
    if payload != _payload(batch) or bounds["sha256"] != expected_sha256:
        raise ValueError("request does not match the narrow batch and exact hash")
    response = deadline_transport.request(OFFLINE_ENDPOINT, payload, "offline-fixture", LIMITS["timeout_seconds"],
                                         LIMITS["response_bytes"], LIMITS["request_bytes"], worker=_offline_worker)
    if response != {"sha256": expected_sha256}:
        raise ValueError("offline transport did not verify the exact request bytes")
    return {"status": "verified-by-offline-worker", "attempts": 1, "network_calls": 0, "model_calls": 0}


def prepare(state, directory):
    batch = _narrow(state, directory)
    payload = _payload(batch)
    bounds = _bounds(payload)
    return {"status": "offline-preview-not-executable", "endpoint": request.CHAT_ENDPOINT,
            "request": bounds, "limits": dict(LIMITS), "payload": payload, "private_batch": batch,
            "transmission_review": "pending for the exact excerpts and provider path",
            "provider_review": "request-level ZDR requested; account settings and endpoint handling not verified",
            "spending_approval": "none", "dry_run": dry_run(batch, payload, bounds["sha256"])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, required=True, help="Existing offline draft-04 inspection")
    parser.add_argument("--input-dir", type=Path, required=True, help="Pinned local originals")
    parser.add_argument("--output", type=Path, required=True, help="New private preview artifact")
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("output exists; no overwrite")
    result = prepare(loop.read_json(args.state)["state"], args.input_dir)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({key: result[key] for key in ("status", "request", "limits", "dry_run")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
