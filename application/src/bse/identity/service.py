from __future__ import annotations

import base64
import hmac
import os
import secrets
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .audit import IdentityAuditLogger
from .crypto import PasswordHasher, decrypt_text, encrypt_text, keyed_hash, totp_verify
from .errors import CodedIdentityError, ERROR_CATALOG, retry_recoverable


class ReauthenticationRequired(CodedIdentityError):
    def __init__(self, internal_detail: str = ""):
        super().__init__("E-UI-SESSION", internal_detail)


class IdentityError(CodedIdentityError):
    def __init__(self, internal_detail: str = "", code: str = "E-APP-AUTH"):
        super().__init__(code if code in ERROR_CATALOG else "E-APP-AUTH", internal_detail)


class SensitiveOperation(str, Enum):
    MFA_CHANGE = "mfa_change"
    CONTACT_CHANGE = "contact_change"
    PASSWORD_CHANGE = "password_change"
    RECOVERY_CHANGE = "recovery_change"
    ACCOUNT_LOCK_CHANGE = "account_lock_change"
    AUTHENTICATOR_CHANGE = "authenticator_change"
    RECOVERY_CODES_CHANGE = "recovery_codes_change"
    ACCOUNT_DELETE = "account_delete"


DEFAULT_SENSITIVE_OPERATIONS = frozenset(op.value for op in SensitiveOperation)


@dataclass(frozen=True)
class IdentityPolicy:
    max_failed_attempts: int = 3
    session_seconds: int = 300
    proof_seconds: int = 120
    sensitive_operations: frozenset[str] = DEFAULT_SENSITIVE_OPERATIONS

    def __post_init__(self) -> None:
        if not 1 <= self.max_failed_attempts:
            raise ValueError("max_failed_attempts must be positive")
        if not 1 <= self.session_seconds <= 300:
            raise ValueError("session_seconds must be between 1 and 300")
        if not 1 <= self.proof_seconds:
            raise ValueError("proof_seconds must be positive")


@dataclass(frozen=True)
class ProfileInference:
    city: str
    region: str
    country: str
    confidence: float
    provider: str
    is_proxy: bool = False


class GeoProvider(Protocol):
    def infer(self, ip: str) -> ProfileInference:
        ...


@dataclass
class _User:
    user_id: str
    email_lookup: str
    phone_lookup: str
    email_encrypted: str
    phone_encrypted: str
    password_hash: str
    totp_encrypted: str | None
    default_mfa: str
    methods: set[str]
    failed_attempts: int = 0
    locked: bool = False
    profile_confirmed: bool = False
    profile_inference: ProfileInference | None = None


@dataclass
class _Session:
    session_id: str
    user_id: str
    expires_at: float
    revoked: bool = False


@dataclass
class _Proof:
    proof_id: str
    user_id: str
    operation: str
    target: str
    session_id: str
    expires_at: float
    consumed: bool = False


@dataclass
class _Challenge:
    code_hash: str
    expires_at: float


class IdentityService:
    def __init__(self, policy: IdentityPolicy, geo: GeoProvider, notifier=None,
                 master_key: bytes | None = None, audit_key: bytes | None = None,
                 now=None) -> None:
        if master_key is None:
            master_key = os.urandom(32)
        if len(master_key) != 32:
            raise ValueError("master_key must be 32 bytes")
        self.policy = policy
        self.geo = geo
        self.notifier = notifier
        self.master_key = master_key
        self.lookup_key = master_key
        self.passwords = PasswordHasher()
        self.audit = IdentityAuditLogger(audit_key or os.urandom(32))
        self.now = now or time.time
        self.users: dict[str, _User] = {}
        self.sessions: dict[str, _Session] = {}
        self.proofs: dict[str, _Proof] = {}
        self.challenges: dict[str, _Challenge] = {}

    def register(self, email: str, phone: str, password: str, default_mfa: str,
                 methods: set[str], totp_secret: str | None = None) -> str:
        if default_mfa not in methods:
            raise IdentityError("default MFA must be a registered method")
        if "totp" in methods and not totp_secret:
            raise IdentityError("authenticator enrollment requires a TOTP secret")
        email_lookup = keyed_hash(email.lower(), self.lookup_key)
        phone_lookup = keyed_hash(phone, self.lookup_key)
        if any(u.email_lookup == email_lookup for u in self.users.values()):
            raise IdentityError("account already exists")
        user_id = secrets.token_urlsafe(24)
        user = _User(
            user_id=user_id,
            email_lookup=email_lookup,
            phone_lookup=phone_lookup,
            email_encrypted=encrypt_text(email, self.master_key),
            phone_encrypted=encrypt_text(phone, self.master_key),
            password_hash=self.passwords.hash(password),
            totp_encrypted=encrypt_text(totp_secret, self.master_key) if totp_secret else None,
            default_mfa=default_mfa,
            methods=set(methods),
        )
        self.users[user_id] = user
        self.audit.event("REGISTERED", user_id)
        return user_id

    def infer_profile(self, user_id: str, ip: str) -> ProfileInference:
        try:
            inference = retry_recoverable(lambda: self.geo.infer(ip))
        except Exception as exc:
            if getattr(exc, "retryable", False):
                raise CodedIdentityError("E-GEO-PROVIDER", type(exc).__name__) from exc
            raise
        if not 0 <= inference.confidence <= 1:
            raise IdentityError("invalid geolocation confidence")
        user = self.users[user_id]
        user.profile_inference = inference
        self.audit.event("PROFILE_INFERRED", user_id, {"provider": inference.provider,
                                                       "confidence": inference.confidence})
        return inference

    def confirm_profile(self, user_id: str) -> None:
        user = self.users[user_id]
        if user.profile_inference is None:
            raise IdentityError("profile inference unavailable")
        user.profile_confirmed = True
        self.audit.event("PROFILE_CONFIRMED", user_id)

    def report_profile_inaccurate(self, user_id: str) -> None:
        self.users[user_id].profile_confirmed = False
        self.audit.event("PROFILE_REPORTED_INACCURATE", user_id)

    def sign_in(self, email: str, password: str, ip: str, mfa_code: str | None = None,
                mfa_method: str | None = None) -> str:
        lookup = keyed_hash(email.lower(), self.lookup_key)
        user = next((u for u in self.users.values() if u.email_lookup == lookup), None)
        if user is None:
            self.audit.event("SIGN_IN_FAILED", detail={"reason": "unknown_account"})
            raise IdentityError("authentication failed")
        if user.locked:
            self.audit.event("SIGN_IN_LOCKED", user.user_id)
            raise IdentityError("account locked")
        if not self.passwords.verify(user.password_hash, password):
            self._failed(user)
            raise IdentityError("authentication failed")
        inference = self.infer_profile(user.user_id, ip)
        profile_mismatch = not user.profile_confirmed or inference.confidence < 0.7
        challenge_required = profile_mismatch or mfa_method is not None
        method = mfa_method or user.default_mfa
        if method not in user.methods:
            raise IdentityError("MFA method unavailable")
        if challenge_required or mfa_code is None:
            if mfa_code is None:
                self._issue_mfa_challenge(user, method)
                raise ReauthenticationRequired("MFA challenge required")
        if not self._verify_mfa(user, method, mfa_code):
            self._failed(user)
            raise IdentityError("authentication failed")
        user.failed_attempts = 0
        session_id = secrets.token_urlsafe(32)
        self.sessions[session_id] = _Session(session_id, user.user_id, self.now() + self.policy.session_seconds)
        self.audit.event("SIGNED_IN", user.user_id)
        return session_id

    def _failed(self, user: _User) -> None:
        user.failed_attempts += 1
        self.audit.event("SIGN_IN_FAILED", user.user_id, {"failed_attempts": user.failed_attempts})
        if user.failed_attempts >= self.policy.max_failed_attempts:
            user.locked = True
            self.audit.event("ACCOUNT_LOCKED", user.user_id)
            if self.notifier:
                self.notifier.send(decrypt_text(user.email_encrypted, self.master_key),
                                   "Account locked; use registered MFA to unlock.")

    def _code_hash(self, code: str) -> str:
        """Keyed, so that a stored value cannot be reversed by trying every six-digit code."""
        return keyed_hash("mfa-code\x1f" + code, self.lookup_key)

    def _issue_mfa_challenge(self, user: _User, method: str) -> str:
        if method == "totp":
            if not user.totp_encrypted:
                raise IdentityError("authenticator is not enrolled")
            return "totp"
        code = f"{secrets.randbelow(1_000_000):06d}"
        challenge_id = secrets.token_urlsafe(24)
        self.challenges[challenge_id] = _Challenge(self._code_hash(code),
                                                   self.now() + 300)
        destination = decrypt_text(user.email_encrypted if method == "email"
                                   else user.phone_encrypted, self.master_key)
        if self.notifier:
            try:
                retry_recoverable(lambda: self.notifier.send(destination, f"Security code: {code}"))
            except Exception as exc:
                raise CodedIdentityError("E-MFA-PROVIDER", type(exc).__name__) from exc
        self.audit.event("MFA_CHALLENGE_ISSUED", user.user_id, {"method": method})
        return challenge_id

    def _verify_mfa(self, user: _User, method: str, code: str) -> bool:
        if method == "totp":
            secret = decrypt_text(user.totp_encrypted, self.master_key) if user.totp_encrypted else ""
            return totp_verify(secret, code, self.now())
        for challenge_id, challenge in list(self.challenges.items()):
            if challenge.expires_at < self.now():
                del self.challenges[challenge_id]
                continue
            if hmac.compare_digest(challenge.code_hash, self._code_hash(code)):
                del self.challenges[challenge_id]
                return True
        return False

    def unlock(self, user_id: str, method: str, code: str) -> None:
        user = self.users[user_id]
        if method not in user.methods or not self._verify_mfa(user, method, code):
            self._failed(user)
            raise IdentityError("unlock failed")
        user.locked = False
        user.failed_attempts = 0
        self.audit.event("ACCOUNT_UNLOCKED", user_id)

    def require_session(self, session_id: str) -> str:
        session = self.sessions.get(session_id)
        if session is None or session.revoked or session.expires_at < self.now():
            raise ReauthenticationRequired("security session expired")
        return session.user_id

    def reauthenticate_sensitive(self, session_id: str, password: str, mfa_method: str,
                                 mfa_code: str, operation: str, target: str = "") -> str:
        user_id = self.require_session(session_id)
        if operation not in self.policy.sensitive_operations:
            raise IdentityError("operation is not configured sensitive")
        user = self.users[user_id]
        if not self.passwords.verify(user.password_hash, password):
            self._failed(user)
            raise ReauthenticationRequired("reauthentication failed")
        if mfa_method not in user.methods or not self._verify_mfa(user, mfa_method, mfa_code):
            self._failed(user)
            raise ReauthenticationRequired("reauthentication failed")
        old = self.sessions.pop(session_id)
        old.revoked = True
        new_session_id = secrets.token_urlsafe(32)
        self.sessions[new_session_id] = _Session(new_session_id, user_id,
                                                 self.now() + self.policy.session_seconds)
        proof_id = secrets.token_urlsafe(32)
        self.proofs[proof_id] = _Proof(proof_id, user_id, operation, target, new_session_id,
                                       self.now() + self.policy.proof_seconds)
        self.audit.event("SESSION_REPLACED", user_id, {"operation": operation,
                                                       "old_session": old.session_id[:8],
                                                       "new_session": new_session_id[:8]})
        self.audit.event("OPERATION_PROOF_ISSUED", user_id, {"operation": operation})
        return proof_id

    def consume_proof(self, proof_id: str, operation: str, target: str = "") -> str:
        proof = self.proofs.get(proof_id)
        if proof is None or proof.consumed or proof.expires_at < self.now():
            raise ReauthenticationRequired("operation proof expired")
        if proof.operation != operation or proof.target != target:
            raise ReauthenticationRequired("operation proof scope mismatch")
        proof.consumed = True
        self.require_session(proof.session_id)
        self.audit.event("OPERATION_PROOF_CONSUMED", proof.user_id, {"operation": operation})
        return proof.user_id
