"""Local, fail-closed pairing records for future Companion clients.

This module creates no listening socket and never contacts a rover.  The
network transport that consumes these records must add TLS mutual
authentication before it can leave localhost.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


READINESS_SCOPE = "readiness.read"
CODE_LIFETIME_SECONDS = 300


def _now():
    return time.time()


class PairingStore:
    def __init__(self, path, now=_now):
        self.path = Path(path)
        self.now = now

    def _read(self):
        if not self.path.exists():
            return {"station_secret": secrets.token_urlsafe(32), "pending": [], "devices": [], "used_nonces": []}
        try:
            value = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("Pairing record is invalid") from error
        if set(value) == {"station_secret", "pending", "devices"}:
            value["used_nonces"] = []
        if set(value) != {"station_secret", "pending", "devices", "used_nonces"} or not isinstance(value["station_secret"], str) or not isinstance(value["pending"], list) or not isinstance(value["devices"], list) or not isinstance(value["used_nonces"], list):
            raise ValueError("Pairing record is invalid")
        return value

    def _write(self, value):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".new")
        temporary.write_text(json.dumps(value, sort_keys=True) + "\n")
        temporary.chmod(0o600)
        os.replace(temporary, self.path)

    @staticmethod
    def _clean_name(name):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or any(ord(char) < 32 for char in name):
            raise ValueError("Client name must be 1 to 80 printable characters")
        return name.strip()

    @staticmethod
    def _clean_public_key(value):
        if not isinstance(value, str):
            raise ValueError("Client public key is required")
        try:
            decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        except (ValueError, UnicodeEncodeError) as error:
            raise ValueError("Client public key is invalid") from error
        if len(decoded) != 32:
            raise ValueError("Client public key is invalid")
        return base64.urlsafe_b64encode(decoded).decode().rstrip("=")

    @staticmethod
    def _code():
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        return "".join(secrets.choice(alphabet) for _ in range(8))

    def _fingerprint(self, secret):
        return "SHA256:" + base64.b64encode(hashlib.sha256(secret.encode()).digest()).decode().rstrip("=")

    def _purge(self, record):
        current = self.now()
        record["pending"] = [item for item in record["pending"] if item["expires_at"] > current]
        record["used_nonces"] = [item for item in record["used_nonces"] if item["expires_at"] > current]

    @staticmethod
    def _decode(value):
        if not isinstance(value, str):
            raise ValueError("Paired request is invalid")
        try:
            return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        except (ValueError, UnicodeEncodeError) as error:
            raise ValueError("Paired request is invalid") from error

    def station(self):
        record = self._read()
        self._purge(record)
        self._write(record)
        return {"fingerprint": self._fingerprint(record["station_secret"]), "transport": "not_enabled", "scope": READINESS_SCOPE}

    def begin(self, client_name):
        record = self._read()
        self._purge(record)
        name = self._clean_name(client_name)
        code = self._code()
        pairing_id = secrets.token_urlsafe(18)
        expires_at = self.now() + CODE_LIFETIME_SECONDS
        code_hash = hmac.new(record["station_secret"].encode(), (pairing_id + ":" + code).encode(), hashlib.sha256).hexdigest()
        record["pending"].append({"id": pairing_id, "client_name": name, "code_hash": code_hash, "expires_at": expires_at})
        self._write(record)
        return {"pairing_id": pairing_id, "code": code, "handoff": pairing_id + ":" + code, "expires_at": expires_at, "station": {"fingerprint": self._fingerprint(record["station_secret"]), "transport": "not_enabled"}, "scope": READINESS_SCOPE}

    def complete(self, pairing_id, code, client_name, client_public_key):
        if not isinstance(pairing_id, str) or not isinstance(code, str):
            raise ValueError("Pairing code is invalid")
        record = self._read()
        self._purge(record)
        pending = next((item for item in record["pending"] if item["id"] == pairing_id), None)
        expected = hmac.new(record["station_secret"].encode(), (pairing_id + ":" + code).encode(), hashlib.sha256).hexdigest()
        if pending is None or not hmac.compare_digest(pending["code_hash"], expected):
            self._write(record)
            raise ValueError("Pairing code is invalid or expired")
        name = self._clean_name(client_name)
        key = self._clean_public_key(client_public_key)
        record["pending"] = [item for item in record["pending"] if item["id"] != pairing_id]
        device = {"id": secrets.token_urlsafe(18), "client_name": name, "client_public_key": key, "scope": READINESS_SCOPE, "created_at": self.now(), "revoked_at": None}
        record["devices"].append(device)
        self._write(record)
        return {key: value for key, value in device.items() if key != "client_public_key"}

    def devices(self):
        record = self._read()
        return [{key: value for key, value in item.items() if key != "client_public_key"} for item in record["devices"]]

    def revoke(self, device_id):
        if not isinstance(device_id, str):
            raise ValueError("Pairing device is invalid")
        record = self._read()
        device = next((item for item in record["devices"] if item["id"] == device_id), None)
        if device is None:
            raise ValueError("Unknown paired device")
        if device["revoked_at"] is None:
            device["revoked_at"] = self.now()
            self._write(record)
        return {key: value for key, value in device.items() if key != "client_public_key"}

    def authorize(self, device_id, timestamp, nonce, method, path, body, signature, required_scope=READINESS_SCOPE):
        """Verify a signed, timestamped request and consume its nonce.

        The future opt-in TLS listener uses this device authentication layer in
        addition to its pinned station certificate.
        """
        if not isinstance(device_id, str) or not isinstance(timestamp, int) or not isinstance(method, str) or not isinstance(path, str) or not isinstance(body, bytes):
            raise ValueError("Paired request is invalid")
        current = self.now()
        if abs(current - timestamp) > 60:
            raise ValueError("Paired request expired")
        nonce_bytes = self._decode(nonce)
        if not 16 <= len(nonce_bytes) <= 64:
            raise ValueError("Paired request is invalid")
        record = self._read()
        self._purge(record)
        if any(item["device_id"] == device_id and item["nonce"] == nonce for item in record["used_nonces"]):
            self._write(record)
            raise ValueError("Paired request replayed")
        device = next((item for item in record["devices"] if item["id"] == device_id), None)
        if device is None or device["revoked_at"] is not None or device["scope"] != required_scope:
            self._write(record)
            raise ValueError("Paired device is not authorized")
        message = (str(timestamp) + "\n" + nonce + "\n" + method.upper() + "\n" + path + "\n" + hashlib.sha256(body).hexdigest()).encode()
        try:
            Ed25519PublicKey.from_public_bytes(self._decode(device["client_public_key"])).verify(self._decode(signature), message)
        except (ValueError, InvalidSignature):
            self._write(record)
            raise ValueError("Paired request signature is invalid")
        record["used_nonces"].append({"device_id": device_id, "nonce": nonce, "expires_at": current + 120})
        self._write(record)
        return {key: value for key, value in device.items() if key != "client_public_key"}
