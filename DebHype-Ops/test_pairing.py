import base64
from pathlib import Path
import tempfile
import unittest

from pairing import PairingStore, READINESS_SCOPE


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.clock = [1000.0]
        self.directory = tempfile.TemporaryDirectory()
        self.store = PairingStore(Path(self.directory.name) / "pairings.json", now=lambda: self.clock[0])
        self.key = base64.urlsafe_b64encode(bytes(32)).decode().rstrip("=")

    def tearDown(self):
        self.directory.cleanup()

    def test_begin_is_short_lived_and_does_not_enable_transport(self):
        first = self.store.begin("Demo Mac")
        self.assertEqual(READINESS_SCOPE, first["scope"])
        self.assertEqual("not_enabled", first["station"]["transport"])
        self.assertEqual(1300.0, first["expires_at"])
        self.assertTrue(first["station"]["fingerprint"].startswith("SHA256:"))

    def test_completion_is_single_use_and_readiness_only(self):
        start = self.store.begin("Demo Mac")
        device = self.store.complete(start["pairing_id"], start["code"], "Demo Mac", self.key)
        self.assertEqual(READINESS_SCOPE, device["scope"])
        with self.assertRaises(ValueError):
            self.store.complete(start["pairing_id"], start["code"], "Demo Mac", self.key)

    def test_expiry_and_revocation_fail_closed(self):
        start = self.store.begin("Demo iPad")
        self.clock[0] += 301
        with self.assertRaises(ValueError):
            self.store.complete(start["pairing_id"], start["code"], "Demo iPad", self.key)
        start = self.store.begin("Demo iPad")
        device = self.store.complete(start["pairing_id"], start["code"], "Demo iPad", self.key)
        revoked = self.store.revoke(device["id"])
        self.assertEqual(self.clock[0], revoked["revoked_at"])

    def test_invalid_public_key_is_refused(self):
        start = self.store.begin("Demo Mac")
        with self.assertRaises(ValueError):
            self.store.complete(start["pairing_id"], start["code"], "Demo Mac", "short")
