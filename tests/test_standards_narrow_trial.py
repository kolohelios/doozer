"""Exercise narrow-source and offline-transport guards without provider access."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import standards_narrow_trial as trial


class NarrowStandardsTrialTests(unittest.TestCase):
    def test_source_requires_original_and_exact_nonoverlapping_ranges(self):
        data = b"alpha OMITTED omega"
        origin = {"bodyBytes": len(data), "bodySHA256": sha256(data).hexdigest()}
        bounds = ((0, 5, sha256(b"alpha").hexdigest()), (14, 19, sha256(b"omega").hexdigest()))
        with TemporaryDirectory() as directory:
            path = Path(directory)
            source = path / "doozer-draft-04"
            source.write_bytes(data)
            with patch.object(trial, "RANGES", {"draft-04": bounds}):
                excerpts = trial._source(path, "draft-04", origin)
                self.assertEqual([e["text"] for e in excerpts], ["alpha", "omega"])
                source.write_bytes(data.replace(b"OMITTED", b"CHANGED"))
                with self.assertRaisesRegex(ValueError, "pinned original mismatch"):
                    trial._source(path, "draft-04", origin)
            source.write_bytes(data)
            with patch.object(trial, "RANGES", {"draft-04": tuple(reversed(bounds))}):
                with self.assertRaisesRegex(ValueError, "reviewed passage mismatch"):
                    trial._source(path, "draft-04", origin)

    def test_offline_transport_binds_messages_route_and_exact_hash(self):
        messages = [{"role": "user", "content": "Synthetic context"}]
        with patch.object(trial.loop, "model_messages", return_value=messages):
            payload = trial._payload({})
            digest = sha256(trial._raw(payload)).hexdigest()
            self.assertEqual(payload["provider"]["only"], ["openai"])
            self.assertFalse(payload["provider"]["allow_fallbacks"])
            self.assertTrue(payload["provider"]["zdr"])
            self.assertEqual(trial.dry_run({}, payload, digest),
                             {"status": "verified-by-offline-worker", "attempts": 1, "network_calls": 0, "model_calls": 0})
            with patch.object(trial.deadline_transport, "request", side_effect=AssertionError("transport should not be reached")):
                with self.assertRaisesRegex(ValueError, "does not match"):
                    trial.dry_run({}, payload, "0" * 64)
                changed = {**payload, "temperature": 1}
                with self.assertRaisesRegex(ValueError, "does not match"):
                    trial.dry_run({}, changed, sha256(trial._raw(changed)).hexdigest())
                for limits in ({"request_bytes": 1}, {"local_budget_usd": 0}):
                    with self.subTest(limits=limits), patch.dict(trial.LIMITS, limits):
                        with self.assertRaisesRegex(ValueError, "exceeds local limits"):
                            trial.dry_run({}, payload, digest)

    def test_limits_do_not_fall_back_on_transport_failure(self):
        with patch.object(trial.loop, "model_messages", return_value=[]):
            payload = trial._payload({})
            failure = trial.deadline_transport.TransportFailure("deadline-expired", {"possibly_billed": False})
            with patch.object(trial.deadline_transport, "request", side_effect=failure) as sender:
                with self.assertRaisesRegex(ValueError, "deadline-expired"):
                    trial.dry_run({}, payload, sha256(trial._raw(payload)).hexdigest())
            sender.assert_called_once()
