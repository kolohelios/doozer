"""Test the one-use fence and output handling with a fake sender only."""

from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import standards_narrow_call as call, standards_narrow_trial as trial


class NarrowCallTests(unittest.TestCase):
    def setUp(self):
        self.batch = {"protocol": {"sha256": "synthetic-batch"}}
        with patch.object(trial.loop, "model_messages", return_value=[{"role": "user", "content": "synthetic"}]):
            self.payload = trial._payload(self.batch)
        self.bounds = trial._bounds(self.payload)
        self.preview = {"private_batch": self.batch, "payload": self.payload,
                        "status": "offline-preview-not-executable", "endpoint": call.request.CHAT_ENDPOINT,
                        "request": self.bounds, "limits": dict(trial.LIMITS)}
        self.enterContext(patch.object(trial, "_payload", return_value=deepcopy(self.payload)))
        self.enterContext(patch.object(call, "BODY_SHA256", self.bounds["sha256"]))
        self.enterContext(patch.object(call, "BATCH_SHA256", self.batch["protocol"]["sha256"]))
        self.enterContext(patch.dict(os.environ, {"OPENROUTER_API_KEY": "offline-test-credential"}))
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.attempts = self.temp / "attempts"
        self.receipt = self.attempts / self.bounds["sha256"] / "result.json"
        self.approval = call.describe(self.preview)["sha256"]
        self.review = {"binding_sha256": self.approval,
                       "transmission_rights": {"verified": True, "reference": "offline test only"},
                       "provider_controls": {"verified": True, "reference": "offline test only"}}

    def test_changes_and_missing_attestations_block_before_credentials_or_attempt(self):
        changes = [({}, self.approval, None), ({}, None, self.review), ({}, "0" * 64, self.review),
                   ({}, self.approval, {**self.review, "binding_sha256": "old"}),
                   ({}, self.approval, {**self.review, "transmission_rights": {"verified": False, "reference": "pending"}}),
                   ({}, self.approval, {**self.review, "provider_controls": {"verified": True, "reference": ""}}),
                   ({"endpoint": "https://example.invalid"}, self.approval, self.review),
                   ({"limits": {**trial.LIMITS, "calls": True}}, self.approval, self.review),
                   ({"payload": dict(reversed(tuple(self.payload.items())))}, self.approval, self.review),
                   ({"private_batch": {"protocol": {"sha256": "different-batch"}}}, self.approval, self.review)]
        for overrides, approval, review in changes:
            with self.subTest(overrides=overrides, approval=approval, review=review), patch.object(call.os, "environ", None):
                with self.assertRaises(ValueError):
                    call._execute({**self.preview, **overrides}, approval, review, self.attempts, send=self.no_send)
        self.assertFalse(self.attempts.exists())

    def no_send(self, *args, **kwargs):
        self.fail("unexpected send")

    def response(self):
        return {"model": "openai/gpt-4.1-2025-04-14", "provider": "OpenAI",
                "usage": {"cost": 0.011, "prompt_tokens": 3841, "completion_tokens": 102},
                "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": '{ "test": true }'}}]}

    def run_fake(self, send):
        return call._execute(self.preview, self.approval, self.review, self.attempts, send=send)

    def test_bound_send_and_response_saved_before_inspection(self):
        response = self.response()

        def send(endpoint, payload, token, timeout, maximum, max_request_bytes, *, worker):
            self.assertEqual(endpoint, call.request.CHAT_ENDPOINT)
            self.assertEqual(trial._raw(payload), trial._raw(self.payload))
            self.assertEqual(token, "offline-test-credential")
            self.assertEqual((timeout, maximum, max_request_bytes), (120, 1048576, 32768))
            self.assertIs(worker, call.DIRECT_WORKER)
            report = json.loads(self.receipt.read_text())
            self.assertEqual(report["status"], "claimed-before-send")
            self.assertEqual(report["accounted_or_reserved_usd"], self.bounds["reservation_usd"])
            with self.assertRaisesRegex(ValueError, "already claimed"):
                self.run_fake(self.no_send)
            return response

        def inspect(batch, raw):
            report = json.loads(self.receipt.read_text())
            self.assertEqual(report["response"], response)
            self.assertEqual(report["accounted_or_reserved_usd"], 0.011)
            self.assertEqual(batch, self.batch)
            self.assertEqual(raw, b'{ "test": true }')
            return {"status": "rejected-not-applied", "semantic_judgment": "not-evaluated"}

        with patch.object(call.loop, "inspect_proposal", side_effect=inspect) as inspector:
            self.assertEqual(self.run_fake(send)[1], "inspected-in-isolation")
        inspector.assert_called_once()
        report = json.loads(self.receipt.read_text())
        self.assertFalse(report["canonical_acceptance"])
        self.assertEqual(report["inspection"]["status"], "rejected-not-applied")
        with self.assertRaisesRegex(ValueError, "already claimed"):
            self.run_fake(self.no_send)

    def test_failure_and_crash_never_release_the_receipt(self):
        failure = call.deadline_transport.TransportFailure("deadline-expired", {"possibly_billed": True},
                                                          {"error": "offline-test-credential"}, True)
        with patch.object(call.loop, "inspect_proposal", side_effect=AssertionError("not inspectable")):
            with patch.object(call.deadline_transport, "request", side_effect=failure) as sender:
                self.assertEqual(self.run_fake(sender)[1], "transport-stopped-no-retry")
            sender.assert_called_once()
        report = json.loads(self.receipt.read_text())
        self.assertEqual(report["response"], {"error": "[REDACTED]"})
        self.assertEqual(report["billing"], "unknown")
        self.assertEqual(report["accounted_or_reserved_usd"], self.bounds["reservation_usd"])
        with self.assertRaisesRegex(ValueError, "already claimed"):
            self.run_fake(self.no_send)
        self.attempts = self.temp / "crash-attempts"
        with patch.object(call.deadline_transport, "request", side_effect=KeyboardInterrupt) as sender:
            with self.assertRaises(KeyboardInterrupt):
                self.run_fake(sender)
        with self.assertRaisesRegex(ValueError, "already claimed"):
            self.run_fake(self.no_send)

    def test_unknown_billing_overruns_and_unexpected_route_do_not_inspect(self):
        for i, (overrides, status) in enumerate([
            ({"usage": {}}, "unknown-accounting-no-retry"),
            ({"usage": {"cost": 10**500, "prompt_tokens": 1, "completion_tokens": 1}}, "unknown-accounting-no-retry"),
            ({"usage": {"cost": 0.17, "prompt_tokens": 4000, "completion_tokens": 300}}, "reported-limit-exceeded-no-retry"),
            ({"usage": {"cost": 0.01, "prompt_tokens": 4000, "completion_tokens": 4097}}, "reported-limit-exceeded-no-retry"),
            ({"provider": None}, "invalid-native-output-no-retry"),
            ({"provider": "Test fallback"}, "invalid-native-output-no-retry"),
            ({"choices": [{"finish_reason": "length"}]}, "invalid-native-output-no-retry"),
            ({"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "offline-test-credential"}}]}, "invalid-native-output-no-retry"),
        ]):
            with self.subTest(overrides=overrides), patch.object(call.loop, "inspect_proposal", side_effect=AssertionError("not inspectable")):
                self.attempts = self.temp / f"attempt-case-{i}"
                self.assertEqual(self.run_fake(lambda *args, **kwargs: {**self.response(), **overrides})[1], status)
                self.assertNotIn("offline-test-credential", (self.attempts / self.bounds["sha256"] / "result.json").read_text())
                with self.assertRaisesRegex(ValueError, "already claimed"):
                    self.run_fake(self.no_send)
