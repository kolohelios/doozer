"""Describe or explicitly authorize one frozen public-standards proposal call."""

import argparse
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import re

from scripts import deadline_transport, maintenance_proposer as proposer
from scripts import standards_maintenance as loop, standards_narrow_trial as trial, standards_request as request
from scripts.jev_probe import is_number


BODY_SHA256 = "b2ce05df2eb0aac4412884ceaede52cf17e5c34ed359b74fb3c5075c65cffa8e"
BATCH_SHA256 = "2f233f5d9e6a79d9a881ce75006ac49fb15ce01d7052f223d7d81ed181038a21"
ATTEMPTS = loop.wb.ROOT / "runs/standards-narrow-attempts"
DIRECT_WORKER = partial(deadline_transport._worker, direct=True)


def describe(preview):
    """Bind the exact serialized body, limits, route, and isolated inspection."""
    batch = preview["private_batch"]
    payload = preview["payload"]
    bounds = trial._bounds(payload)
    expected = trial._payload(batch)  # Also checks the saved inspection batch and implementation.
    if (preview["status"] != "offline-preview-not-executable" or preview["endpoint"] != request.CHAT_ENDPOINT
            or trial._raw(preview["limits"]) != trial._raw(trial.LIMITS)
            or trial._raw(payload) != trial._raw(expected) or bounds != preview["request"]
            or bounds["sha256"] != BODY_SHA256 or batch["protocol"]["sha256"] != BATCH_SHA256):
        raise ValueError("not the frozen narrow request and limits")
    frozen = {"version": "standards-narrow-call-v1", "endpoint": request.CHAT_ENDPOINT,
              "model": payload["model"], "provider": payload["provider"], "request": bounds,
              "limits": dict(trial.LIMITS), "batch_sha256": batch["protocol"]["sha256"],
              "implementation_sha256": {path.name: sha256(path.read_bytes()).hexdigest() for path in
                                         map(Path, (__file__, deadline_transport.__file__))}}
    return {"sha256": proposer.digest(frozen), "frozen": frozen}


def _authorize(binding, approved_sha256, review):
    if approved_sha256 != binding["sha256"]:
        raise ValueError("explicit approval of this execution binding is required")
    if not isinstance(review, dict) or review.get("binding_sha256") != binding["sha256"]:
        raise ValueError("local review must match this execution binding")
    for key in ("transmission_rights", "provider_controls"):
        entry = review.get(key)
        if (not isinstance(entry, dict) or entry.get("verified") is not True
                or not isinstance(entry.get("reference"), str) or not entry["reference"].strip()):
            raise ValueError(f"missing operator attestation and evidence reference: {key}")


def _sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _save(directory, report):
    temporary = directory / "result.partial"
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(directory / "result.json")
    _sync_directory(directory)


def _redact(value, token):
    if isinstance(value, str):
        return value.replace(token, "[REDACTED]")
    if isinstance(value, list):
        return [_redact(item, token) for item in value]
    if isinstance(value, dict):
        return {_redact(key, token): _redact(item, token) for key, item in value.items()}
    return value


def _usage(response):
    usage = response.get("usage") if isinstance(response, dict) else None
    if not isinstance(usage, dict) or usage.get("is_byok"):
        return None
    try:
        if not is_number(usage.get("cost")):
            return None
    except OverflowError:
        return None
    counts = {name: usage.get(name) for name in ("prompt_tokens", "completion_tokens")}
    if any(type(value) is not int or value < 0 for value in counts.values()):
        return None
    return {"reported_cost_usd": usage["cost"], **counts}


def _proposal(response, model, provider):
    served = response.get("model", "")
    route = response.get("provider")
    if ("error" in response or not isinstance(route, str) or route.casefold() != provider
            or not isinstance(served, str) or not re.fullmatch(re.escape(model) + r"(?:-\d{4}-\d{2}-\d{2})?", served)):
        raise ValueError("unexpected or unreported model/provider, or provider error")
    choices = response["choices"]
    if not isinstance(choices, list) or len(choices) != 1 or choices[0]["finish_reason"] != "stop":
        raise ValueError("expected one completed response")
    message = choices[0]["message"]
    if (message.get("role") != "assistant" or message.get("refusal") or message.get("tool_calls")
            or message.get("function_call") or not isinstance(message.get("content"), str)):
        raise ValueError("expected an unrefused text proposal")
    return message["content"].encode("utf-8")


def _execute(preview, approved_sha256, review, attempts, *, send=deadline_transport.request):
    binding = describe(preview)
    _authorize(binding, approved_sha256, review)
    frozen = binding["frozen"]
    limits = frozen["limits"]
    token = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not token:
        raise ValueError("missing OpenRouter token; nothing submitted")

    # Claim by body hash, not approval hash or filename. A crash or timeout
    # never releases the claim. This is a local fence, not a provider receipt.
    attempts.mkdir(mode=0o700, exist_ok=True, parents=True)
    directory = attempts / frozen["request"]["sha256"]
    try:
        directory.mkdir(mode=0o700)
    except FileExistsError:
        raise ValueError("request already claimed locally; no retry or resume") from None
    _sync_directory(attempts.parent)
    _sync_directory(attempts)
    report = {"status": "claimed-before-send", "binding": binding, "review_sha256": proposer.digest(review),
              "accounted_or_reserved_usd": frozen["request"]["reservation_usd"],
              "billing": "unknown", "canonical_acceptance": False, "semantic_judgment": "not-evaluated"}
    _save(directory, report)
    try:
        response = send(frozen["endpoint"], preview["payload"], token, limits["timeout_seconds"],
                        limits["response_bytes"], limits["request_bytes"], worker=DIRECT_WORKER)
    except deadline_transport.TransportFailure as failure:
        report.update(status="transport-stopped-no-retry", transport=failure.diagnostic)
        if failure.diagnostic["response_available"]:
            report["response"] = _redact(failure.response, token)
        _save(directory, report)
        return directory, report["status"]
    except (ValueError, OSError):
        report.update(status="transport-stopped-no-retry")
        _save(directory, report)
        return directory, report["status"]

    native = _redact(response, token)
    usage = _usage(response)
    report.update(status="response-saved", response=native)
    if usage is not None:
        report.update(usage=usage, accounted_or_reserved_usd=usage["reported_cost_usd"], billing="provider-reported")
    _save(directory, report)  # Retain output before interpreting it.
    if usage is None:
        report.update(status="unknown-accounting-no-retry")
    elif usage["reported_cost_usd"] > limits["local_budget_usd"] or usage["completion_tokens"] > limits["output_tokens"]:
        report.update(status="reported-limit-exceeded-no-retry")
    else:
        try:
            if native != response:
                raise ValueError("response requires credential redaction")
            raw = _proposal(native, frozen["model"], frozen["provider"]["only"][0])
        except (ValueError, KeyError, TypeError, AttributeError, IndexError):
            report.update(status="invalid-native-output-no-retry")
        else:
            try:
                report["inspection"] = loop.inspect_proposal(preview["private_batch"], raw)
            except (ValueError, KeyError, TypeError, OSError, OverflowError, RecursionError):
                report.update(status="inspection-failed-response-retained")
            else:
                report.update(status="inspected-in-isolation", semantic_judgment=report["inspection"]["semantic_judgment"])
    _save(directory, report)
    return directory, report["status"]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=Path, required=True, help="Exact local narrow preview")
    parser.add_argument("--review", type=Path, help="Local operator attestations for both transmission and provider controls")
    parser.add_argument("--approve-execution-sha256", help="Explicit approval of the displayed body, route and limits")
    args = parser.parse_args(argv)
    if bool(args.review) != bool(args.approve_execution_sha256):
        parser.error("live execution requires both --review and --approve-execution-sha256")
    try:
        preview = loop.read_json(args.preview)
        if not args.approve_execution_sha256:
            print(json.dumps(describe(preview), indent=2))
            return 0
        directory, status = _execute(preview, args.approve_execution_sha256, loop.read_json(args.review), ATTEMPTS)
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        parser.exit(2, "Narrow call blocked or stopped; check exact preview, review, approval, credential and local attempt records. No retry.\n")
    print(json.dumps({"status": status, "local_result": str(directory / "result.json")}))
    return 0 if status == "inspected-in-isolation" else 2


if __name__ == "__main__":
    raise SystemExit(main())
