"""Encryption helpers, RSA-2048 keypair generator, OCI fingerprint & config parser."""

from __future__ import annotations

import hashlib
import os
import pathlib
import re
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


class MasterKeyManager:
    """Manages Fernet symmetric encryption using PANEL_MASTER_KEY or data/.master.key."""

    def __init__(self, data_dir: pathlib.Path):
        self.data_dir = pathlib.Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.key_path = self.data_dir / ".master.key"
        self._fernet = Fernet(self._load_or_create_key())

    def _load_or_create_key(self) -> bytes:
        env_key = (os.environ.get("PANEL_MASTER_KEY") or "").strip()
        if env_key:
            return env_key.encode("ascii")
        if self.key_path.exists():
            raw = self.key_path.read_text(encoding="ascii").strip()
            if raw:
                return raw.encode("ascii")
        key = Fernet.generate_key()
        self.key_path.write_bytes(key)
        try:
            os.chmod(self.key_path, 0o600)
        except OSError:
            pass
        return key

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Failed to decrypt stored credential (check master key)") from exc


def compute_oci_fingerprint_from_key(private_key) -> str:
    """Compute OCI-compatible MD5 fingerprint (colon-separated hex) from RSA private key."""
    pub_der = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    digest = hashlib.md5(pub_der).hexdigest()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def extract_public_key_pem_from_key(private_key) -> str:
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii").strip() + "\n"


def validate_private_key_pem(pem_text: str) -> tuple[str, str, str]:
    """Validate an unencrypted RSA private key PEM. Returns (norm_priv_pem, pub_pem, fingerprint)."""
    cleaned = pem_text.replace("\r\n", "\n").strip() + "\n"
    try:
        key = serialization.load_pem_private_key(cleaned.encode("utf-8"), password=None)
    except Exception as exc:
        raise ValueError(f"Invalid RSA private key PEM: {exc}") from exc
    if not isinstance(key, rsa.RSAPrivateKey):
        raise ValueError("Only RSA private keys are supported by OCI API signing")
    fingerprint = compute_oci_fingerprint_from_key(key)
    pub_pem = extract_public_key_pem_from_key(key)
    return cleaned, pub_pem, fingerprint


def generate_rsa_keypair() -> tuple[str, str, str]:
    """Generate a new 2048-bit RSA keypair suitable for OCI API keys."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii").strip() + "\n"
    pub_pem = extract_public_key_pem_from_key(private_key)
    fingerprint = compute_oci_fingerprint_from_key(private_key)
    return priv_pem, pub_pem, fingerprint


def parse_oci_config_preview(raw_text: str) -> dict[str, Optional[str]]:
    """Extract user, fingerprint, tenancy, region, and optional private_ip_id from OCI preview text."""
    result: dict[str, Optional[str]] = {
        "user": None,
        "fingerprint": None,
        "tenancy": None,
        "region": None,
        "private_ip_id": None,
    }
    if not raw_text:
        return result

    for line in raw_text.replace("\r\n", "\n").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("["):
            pass
        elif "=" in s:
            k, v = s.split("=", 1)
            key = k.strip().lower()
            val = v.split("#", 1)[0].strip()
            if key in ("user", "fingerprint", "tenancy", "region") and val:
                result[key] = val

    # Also scan anywhere in the pasted text for a private IP OCID
    m_priv = re.search(r"ocid1\.privateip\.[a-z0-9._-]+", raw_text)
    if m_priv:
        result["private_ip_id"] = m_priv.group(0)
    if not result["user"]:
        m_u = re.search(r"ocid1\.user\.[a-z0-9._-]+", raw_text)
        if m_u:
            result["user"] = m_u.group(0)
    if not result["tenancy"]:
        m_t = re.search(r"ocid1\.tenancy\.[a-z0-9._-]+", raw_text)
        if m_t:
            result["tenancy"] = m_t.group(0)
    if not result["fingerprint"]:
        m_fp = re.search(r"\b(?:[0-9a-fA-F]{2}:){15}[0-9a-fA-F]{2}\b", raw_text)
        if m_fp:
            result["fingerprint"] = m_fp.group(0).lower()
    elif result["fingerprint"]:
        result["fingerprint"] = result["fingerprint"].lower()

    return result
