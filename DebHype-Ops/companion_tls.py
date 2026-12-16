"""Companion TLS identity creation for the opt-in paired-client listener."""
import base64
import datetime
import hashlib
import ipaddress
import os
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


def paths(state_directory):
    root = Path(state_directory) / "paired-tls"
    return root / "station-cert.pem", root / "station-key.pem"


def fingerprint(certificate_bytes):
    certificate = x509.load_pem_x509_certificate(certificate_bytes)
    return "SHA256:" + base64.b64encode(hashlib.sha256(certificate.public_bytes(serialization.Encoding.DER)).digest()).decode().rstrip("=")


def ensure_identity(state_directory, host="localhost"):
    cert_path, key_path = paths(state_directory)
    if cert_path.is_file() and key_path.is_file():
        return {"cert": cert_path, "key": key_path, "fingerprint": fingerprint(cert_path.read_bytes())}
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Rover Ops Companion")])
    names = [x509.DNSName("localhost")]
    try:
        names.append(x509.IPAddress(ipaddress.ip_address(host)))
    except ValueError:
        if host and host != "localhost": names.append(x509.DNSName(host))
    now = datetime.datetime.now(datetime.timezone.utc)
    certificate = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
                   .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=5))
                   # Keep the local TLS identity inside modern platform
                   # certificate-validity limits so pinned clients can apply
                   # their normal TLS policy rather than bypassing it.
                   .not_valid_after(now + datetime.timedelta(days=397))
                   .add_extension(x509.SubjectAlternativeName(names), critical=False)
                   # A paired station is a locally pinned trust anchor. macOS
                   # requires constraints and key usage before it evaluates a
                   # self-signed certificate as that anchor.
                   .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
                   .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                                                key_encipherment=True, data_encipherment=False,
                                                key_agreement=False, key_cert_sign=True,
                                                crl_sign=True, encipher_only=False,
                                                decipher_only=False), critical=True)
                   .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                   .sign(key, hashes.SHA256()))
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.chmod(0o600); cert_path.chmod(0o644)
    return {"cert": cert_path, "key": key_path, "fingerprint": fingerprint(cert_path.read_bytes())}
