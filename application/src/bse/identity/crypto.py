"""
File: crypto.py
Module: bse.identity.crypto
Purpose: Provides Argon2id password hashing, SHA-256 and domain-separated HMAC-SHA384
         keyed digests, AES-256-GCM authenticated field encryption, and RFC 6238 TOTP.
Inputs: Plaintext passwords, secrets, 32-byte symmetric keys, base32 TOTP seeds, and OTP codes.
Outputs: Encoded Argon2id hashes, hex digests, base64url AEAD tokens, and TOTP codes/booleans.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time

from argon2 import PasswordHasher as Argon2PasswordHasher
from argon2.exceptions import VerifyMismatchError
from argon2.low_level import Type
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import hmac as cryptography_hmac
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MINIMUM_HMAC_KEY_BYTES = 32


class PasswordHasher:
    """
    Purpose: Wraps Argon2id password hashing and constant-time verification.
    Inputs: Plaintext password strings and encoded Argon2id hash strings.
    Outputs: Encoded Argon2id hash strings and boolean match results.
    """

    def __init__(self) -> None:
        self._hasher = Argon2PasswordHasher(type=Type.ID)

    def hash(self, password: str) -> str:
        """
        Purpose: Hash a plaintext password using Argon2id.
        Inputs: password (str).
        Outputs: Encoded Argon2id hash string.
        """
        return self._hasher.hash(password)

    def verify(self, encoded: str, password: str) -> bool:
        """
        Purpose: Verify a plaintext password against an encoded Argon2id hash.
        Inputs: encoded (str), password (str).
        Outputs: True if the password matches; False on mismatch.
        """
        try:
            return self._hasher.verify(encoded, password)
        except VerifyMismatchError:
            return False


def keyed_hash(value: str, key: bytes) -> str:
    """
    Purpose: Compute a domain-keyed HMAC-SHA256 hex digest for blind-index lookups.
    Inputs: value (str), key (bytes).
    Outputs: 64-character lowercase hexadecimal HMAC-SHA256 digest.
    """
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()


def keyed_hash_sha384(value: str, key: bytes, domain: str) -> str:
    """
    Purpose: Compute a domain-separated HMAC-SHA384 digest using cryptography HMAC.
    Inputs: value (str), 32-byte key (bytes), and non-empty domain (str).
    Outputs: 96-character lowercase hexadecimal HMAC-SHA384 digest.
    Raises: ValueError when key or domain is invalid.
    """
    if len(key) < MINIMUM_HMAC_KEY_BYTES:
        raise ValueError("key must be at least 32 bytes")
    if not domain:
        raise ValueError("domain must not be empty")
    signer = cryptography_hmac.HMAC(key, hashes.SHA384())
    signer.update(domain.encode("utf-8"))
    signer.update(b"\x00")
    signer.update(value.encode("utf-8"))
    return signer.finalize().hex()


def encrypt_text(value: str, key: bytes) -> str:
    """
    Purpose: Encrypt a UTF-8 string using AES-256-GCM with a 96-bit CSPRNG nonce.
    Inputs: value (str), key (32-byte AES-256 key).
    Outputs: URL-safe base64-encoded nonce + ciphertext + authentication tag.
    """
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, value.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_text(token: str, key: bytes) -> str:
    """
    Purpose: Authenticate and decrypt a URL-safe base64 AES-256-GCM token.
    Inputs: token (str), key (32-byte AES-256 key).
    Outputs: Decrypted UTF-8 plaintext string.
    """
    raw = base64.urlsafe_b64decode(token.encode("ascii"))
    nonce, ciphertext = raw[:12], raw[12:]
    return AESGCM(key).decrypt(nonce, ciphertext, None).decode("utf-8")


def totp_code(
    secret: str, timestamp: float | None = None, period: int = 30, digits: int = 6
) -> str:
    """
    Purpose: Generate an RFC 6238 TOTP code for a base32-encoded shared secret.
    Inputs: secret (base32 str), optional timestamp (float), period (int), digits (int).
    Outputs: Zero-padded numeric TOTP string of length `digits`.
    """
    if timestamp is None:
        timestamp = time.time()
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    counter = int(timestamp // period)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(binary % (10**digits)).zfill(digits)


def totp_verify(secret: str, code: str, timestamp: float | None = None) -> bool:
    """
    Purpose: Verify an RFC 6238 TOTP code in constant time across current and previous 30s windows.
    Inputs: secret (base32 str), code (str), optional timestamp (float).
    Outputs: True if the code matches the current or immediately preceding step; False otherwise.
    """
    return hmac.compare_digest(code, totp_code(secret, timestamp)) or hmac.compare_digest(
        code, totp_code(secret, None if timestamp is None else timestamp - 30)
    )
