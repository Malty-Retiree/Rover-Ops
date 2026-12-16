from pathlib import Path
import tempfile
import unittest

from companion_tls import ensure_identity, fingerprint
from paired_server import state_payload


class PairedServerTests(unittest.TestCase):
    def test_tls_identity_is_stable_and_private_key_is_restricted(self):
        with tempfile.TemporaryDirectory() as directory:
            first = ensure_identity(directory, "127.0.0.1")
            second = ensure_identity(directory, "127.0.0.1")
            self.assertEqual(first["fingerprint"], second["fingerprint"])
            self.assertTrue(first["fingerprint"].startswith("SHA256:"))
            self.assertEqual(0o600, first["key"].stat().st_mode & 0o777)

    def test_readiness_payload_is_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = state_payload(Path(directory))
            self.assertTrue(payload["read_only"])
            self.assertEqual("unidentified", payload["onboarding"]["state"])
