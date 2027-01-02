"""
File: service.py
Module: bse.identity.service
Purpose: Core identity registration, dual-channel Okta PQC enrollment bridge, risk-adaptive
         sign-in, MFA verification, and step-up reauthentication service.
Inputs: IdentityPolicy, GeoProvider, optional notifier, cryptographic keys, and OktaBridgeConfig.
Outputs: User IDs, session tokens, step-up proofs, and LinkedAuthenticator attestations.
"""

from __future__ import annotations

import hmac
import os
import secrets
import time
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from aegis_pqc_iam.models import (
    AuthenticatorType,
    LinkedAuthenticator,
    PendingEnrollmentSession,
    RegisteredUser,
)

from .audit import IdentityAuditLogger
from .crypto import PasswordHasher, decrypt_text, encrypt_text, keyed_hash, totp_verify
from .errors import ERROR_CATALOG, CodedIdentityError, retry_recoverable
from .okta_bridge import AegisOktaBridge

MAX_SESSION_SECONDS = 300  # Maximum lifetime accepted for an interactive identity session.
KEY_BYTES = 32  # Number of bytes required for the master cryptographic key.
PROFILE_MISMATCH_THRESHOLD = 0.7  # Confidence below which a profile mismatch requires a challenge.
NOTIFIER_ARG_INDEX = 0  # Position of notifier in legacy positional constructor arguments.
MASTER_KEY_ARG_INDEX = 1  # Position of master key in legacy positional constructor arguments.
AUDIT_KEY_ARG_INDEX = 2  # Position of audit key in legacy positional constructor arguments.
NOW_ARG_INDEX = 3  # Position of clock in legacy positional constructor arguments.
OKTA_CONFIG_ARG_INDEX = (
    4  # Position of Okta configuration in legacy positional constructor arguments.
)
OKTA_TRANSPORT_ARG_INDEX = (
    5  # Position of Okta transport in legacy positional constructor arguments.
)
TOTP_SECRET_ARG_INDEX = 5  # Position of optional TOTP secret in registration arguments.
FIRST_NAME_ARG_INDEX = 6  # Position of optional first name in registration arguments.
LAST_NAME_ARG_INDEX = 7  # Position of optional last name in registration arguments.
TARGET_ARG_INDEX = 5  # Position of optional sensitive-operation target.
EMAIL_ARG_INDEX = 0  # Position of email in registration arguments.
PHONE_ARG_INDEX = 1  # Position of phone in registration arguments.
PASSWORD_ARG_INDEX = 2  # Position of password in registration arguments.
DEFAULT_MFA_ARG_INDEX = 3  # Position of default MFA method in registration arguments.
METHODS_ARG_INDEX = 4  # Position of configured MFA methods in registration arguments.
SESSION_ID_ARG_INDEX = 0  # Position of session ID in reauthentication arguments.
REAUTH_PASSWORD_ARG_INDEX = 1  # Position of password in reauthentication arguments.
MFA_METHOD_ARG_INDEX = 2  # Position of MFA method in reauthentication arguments.
MFA_CODE_ARG_INDEX = 3  # Position of MFA code in reauthentication arguments.
OPERATION_ARG_INDEX = 4  # Position of sensitive operation in reauthentication arguments.


class ReauthenticationRequired(CodedIdentityError):
    """
    Purpose: Signals that interactive MFA or step-up reauthentication is required.
    Inputs: internal_detail (str).
    Outputs: CodedIdentityError with code E-UI-SESSION.
    """

    def __init__(self, internal_detail: str = "") -> None:
        super().__init__("E-UI-SESSION", internal_detail)


class IdentityError(CodedIdentityError):
    """
    Purpose: General identity policy or authentication failure mapped to ERROR_CATALOG.
    Inputs: internal_detail (str), code (str, defaults to E-APP-AUTH).
    Outputs: CodedIdentityError instance.
    """

    def __init__(self, internal_detail: str = "", code: str = "E-APP-AUTH") -> None:
        super().__init__(code if code in ERROR_CATALOG else "E-APP-AUTH", internal_detail)


class SensitiveOperation(str, Enum):
    """
    Purpose: Enumerates high-risk account operations requiring fresh step-up reauthentication.
    Inputs: String enum members.
    Outputs: Canonical operation identifiers.
    """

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
    """
    Purpose: Security policy bounds for lockout thresholds, session TTL, and proof TTL.
    Inputs: max_failed_attempts (int), session_seconds (1..300), proof_seconds (int), sensitive_operations.
    Outputs: Validated IdentityPolicy configuration.
    """

    max_failed_attempts: int = 3
    session_seconds: int = 300
    proof_seconds: int = 120
    sensitive_operations: frozenset[str] = DEFAULT_SENSITIVE_OPERATIONS

    def __post_init__(self) -> None:
        if self.max_failed_attempts < 1:
            raise ValueError("max_failed_attempts must be positive")
        if self.session_seconds < 1 or self.session_seconds > MAX_SESSION_SECONDS:
            raise ValueError("session_seconds must be between 1 and 300")
        if self.proof_seconds < 1:
            raise ValueError("proof_seconds must be positive")


@dataclass(frozen=True)
class ProfileInference:
    """
    Purpose: Geolocation risk inference snapshot for adaptive MFA evaluation.
    Inputs: city, region, country, confidence (0.0..1.0), provider, is_proxy.
    Outputs: Immutable ProfileInference record.
    """

    city: str
    region: str
    country: str
    confidence: float
    provider: str
    is_proxy: bool = False


class GeoProvider(Protocol):
    """
    Purpose: Structural protocol for IP geolocation risk inference providers.
    Inputs: ip (str).
    Outputs: ProfileInference instance.
    """

    def infer(self, ip: str) -> ProfileInference: ...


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
    okta_user: RegisteredUser | None = None
    linked_authenticators: list[LinkedAuthenticator] | None = None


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
    """
    Purpose: Orchestrates user registration, optional Okta PQC dual-channel enrollment,
             local offline fallback, session lifecycle, and tamper-evident audit logging.
    Inputs: policy (IdentityPolicy), geo (GeoProvider), notifier, master_key, audit_key,
            now (clock callable), okta_config (OktaBridgeConfig | None), okta_transport.
    Outputs: Context-managed IdentityService instance with deterministic .close().
    """

    def __init__(self, policy: IdentityPolicy, geo: GeoProvider, *args, **options) -> None:
        notifier = (
            args[NOTIFIER_ARG_INDEX] if len(args) > NOTIFIER_ARG_INDEX else options.get("notifier")
        )
        master_key = (
            args[MASTER_KEY_ARG_INDEX]
            if len(args) > MASTER_KEY_ARG_INDEX
            else options.get("master_key")
        )
        audit_key = (
            args[AUDIT_KEY_ARG_INDEX]
            if len(args) > AUDIT_KEY_ARG_INDEX
            else options.get("audit_key")
        )
        now = args[NOW_ARG_INDEX] if len(args) > NOW_ARG_INDEX else options.get("now")
        okta_config = (
            args[OKTA_CONFIG_ARG_INDEX]
            if len(args) > OKTA_CONFIG_ARG_INDEX
            else options.get("okta_config")
        )
        okta_transport = (
            args[OKTA_TRANSPORT_ARG_INDEX]
            if len(args) > OKTA_TRANSPORT_ARG_INDEX
            else options.get("okta_transport")
        )
        if master_key is None:
            master_key = os.urandom(KEY_BYTES)
        if len(master_key) != KEY_BYTES:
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
        self._okta_bridge: AegisOktaBridge | None = None
        if okta_config is not None and okta_config.enabled:
            self._okta_bridge = AegisOktaBridge(
                config=okta_config,
                audit=self.audit,
                notifier=notifier,
                transport=okta_transport,
                clock=lambda: int(self.now()),
            )

    @property
    def okta_enabled(self) -> bool:
        return self._okta_bridge is not None

    @property
    def okta_bridge(self) -> AegisOktaBridge | None:
        return self._okta_bridge

    def __enter__(self) -> IdentityService:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def close(self) -> None:
        """
        Purpose: Release any active Okta HTTP client resources deterministically.
        Inputs: None.
        Outputs: None.
        """
        if self._okta_bridge is not None:
            self._okta_bridge.close()

    def register(self, *args, **options) -> str:
        """
        Purpose: Register an account locally and, when Okta is enabled, provision it in Okta.
        Inputs: email, phone, password, default_mfa, methods, optional totp_secret, first/last name.
        Outputs: Opaque user_id (Okta user ID when enabled, CSPRNG token when offline).
        """
        email = args[EMAIL_ARG_INDEX] if len(args) > EMAIL_ARG_INDEX else options.get("email")
        phone = args[PHONE_ARG_INDEX] if len(args) > PHONE_ARG_INDEX else options.get("phone")
        password = (
            args[PASSWORD_ARG_INDEX] if len(args) > PASSWORD_ARG_INDEX else options.get("password")
        )
        default_mfa = (
            args[DEFAULT_MFA_ARG_INDEX]
            if len(args) > DEFAULT_MFA_ARG_INDEX
            else options.get("default_mfa")
        )
        methods = (
            args[METHODS_ARG_INDEX] if len(args) > METHODS_ARG_INDEX else options.get("methods")
        )
        totp_secret = (
            args[TOTP_SECRET_ARG_INDEX]
            if len(args) > TOTP_SECRET_ARG_INDEX
            else options.get("totp_secret")
        )
        first_name = (
            args[FIRST_NAME_ARG_INDEX]
            if len(args) > FIRST_NAME_ARG_INDEX
            else options.get("first_name", "User")
        )
        last_name = (
            args[LAST_NAME_ARG_INDEX]
            if len(args) > LAST_NAME_ARG_INDEX
            else options.get("last_name", "Account")
        )
        if default_mfa not in methods:
            raise IdentityError("default MFA must be a registered method")
        if "totp" in methods and not totp_secret:
            raise IdentityError("authenticator enrollment requires a TOTP secret")
        email_lookup = keyed_hash(email.lower(), self.lookup_key)
        phone_lookup = keyed_hash(phone, self.lookup_key)
        if any(u.email_lookup == email_lookup for u in self.users.values()):
            raise IdentityError("account already exists")

        okta_user: RegisteredUser | None = None
        if self._okta_bridge is not None:
            okta_user = self._okta_bridge.provision_user(
                email=email,
                phone=phone,
                first_name=first_name,
                last_name=last_name,
            )
            user_id = okta_user.user_id
        else:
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
            okta_user=okta_user,
            linked_authenticators=[],
        )
        self.users[user_id] = user
        self.audit.event("REGISTERED", user_id, {"mode": "okta" if okta_user else "offline"})
        return user_id

    def initiate_pqc_authenticator_enrollment(
        self,
        user_id: str,
        authenticator_type: AuthenticatorType,
        authenticator_label: str,
    ) -> PendingEnrollmentSession:
        """
        Purpose: Initiate dual-channel OTP verification for PQC-attested Okta factor enrollment.
        Inputs: user_id (str), authenticator_type (AuthenticatorType), authenticator_label (str).
        Outputs: PendingEnrollmentSession; raises IdentityError(E-APP-POLICY) if Okta is disabled.
        """
        if self._okta_bridge is None:
            raise IdentityError("Okta PQC enrollment is disabled", code="E-APP-POLICY")
        user = self.users.get(user_id)
        if user is None or user.okta_user is None:
            raise IdentityError("Okta user profile unavailable", code="E-APP-POLICY")
        return self._okta_bridge.initiate_dual_enrollment(
            user=user.okta_user,
            authenticator_type=authenticator_type,
            authenticator_label=authenticator_label,
        )

    def verify_pqc_enrollment_channel(
        self,
        session: PendingEnrollmentSession,
        channel: str,
        otp_code: str,
    ) -> PendingEnrollmentSession:
        """
        Purpose: Verify an individual OTP channel ('email' or 'phone') during Okta enrollment.
        Inputs: session (PendingEnrollmentSession), channel (str), otp_code (str).
        Outputs: Updated PendingEnrollmentSession.
        """
        if self._okta_bridge is None:
            raise IdentityError("Okta PQC enrollment is disabled", code="E-APP-POLICY")
        return self._okta_bridge.verify_enrollment_channel(
            session=session,
            channel=channel,
            otp_code=otp_code,
        )

    def complete_pqc_authenticator_enrollment(
        self,
        session: PendingEnrollmentSession,
    ) -> LinkedAuthenticator:
        """
        Purpose: Finalize dual-channel enrollment, sign ML-DSA-87 attestation, and link Okta factor.
        Inputs: session (PendingEnrollmentSession).
        Outputs: LinkedAuthenticator persisted on the local _User record.
        """
        if self._okta_bridge is None:
            raise IdentityError("Okta PQC enrollment is disabled", code="E-APP-POLICY")
        linked = self._okta_bridge.complete_dual_enrollment(session=session)
        user = self.users.get(session.user.user_id)
        if user is not None:
            if user.linked_authenticators is None:
                user.linked_authenticators = []
            user.linked_authenticators.append(linked)
        return linked

    def infer_profile(self, user_id: str, ip: str) -> ProfileInference:
        """
        Purpose: Query GeoProvider with retryable backoff and store profile risk inference.
        Inputs: user_id (str), ip (str).
        Outputs: ProfileInference; raises CodedIdentityError(E-GEO-PROVIDER) on transient failure.
        """
        try:
            inference = retry_recoverable(lambda: self.geo.infer(ip))
        except Exception as exc:
            if getattr(exc, "retryable", False):
                raise CodedIdentityError("E-GEO-PROVIDER", type(exc).__name__) from exc
            raise
        if inference.confidence < 0 or inference.confidence > 1:
            raise IdentityError("invalid geolocation confidence")
        user = self.users[user_id]
        user.profile_inference = inference
        self.audit.event(
            "PROFILE_INFERRED",
            user_id,
            {"provider": inference.provider, "confidence": inference.confidence},
        )
        return inference

    def confirm_profile(self, user_id: str) -> None:
        """
        Purpose: Mark the user's inferred geolocation profile as confirmed.
        Inputs: user_id (str).
        Outputs: None.
        """
        user = self.users[user_id]
        if user.profile_inference is None:
            raise IdentityError("profile inference unavailable")
        user.profile_confirmed = True
        self.audit.event("PROFILE_CONFIRMED", user_id)

    def report_profile_inaccurate(self, user_id: str) -> None:
        """
        Purpose: Clear profile confirmation flag when a user disputes location inference.
        Inputs: user_id (str).
        Outputs: None.
        """
        self.users[user_id].profile_confirmed = False
        self.audit.event("PROFILE_REPORTED_INACCURATE", user_id)

    def sign_in(
        self,
        email: str,
        password: str,
        ip: str,
        mfa_code: str | None = None,
        mfa_method: str | None = None,
    ) -> str:
        """
        Purpose: Authenticate credentials, evaluate profile risk, verify MFA, and issue session.
        Inputs: email (str), password (str), ip (str), optional mfa_code and mfa_method.
        Outputs: Opaque session_id token; raises ReauthenticationRequired or IdentityError.
        """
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
        profile_mismatch = (
            not user.profile_confirmed or inference.confidence < PROFILE_MISMATCH_THRESHOLD
        )
        challenge_required = profile_mismatch or mfa_method is not None
        method = mfa_method or user.default_mfa
        if method not in user.methods:
            raise IdentityError("MFA method unavailable")
        if (challenge_required or mfa_code is None) and mfa_code is None:
            self._issue_mfa_challenge(user, method)
            raise ReauthenticationRequired("MFA challenge required")
        if not self._verify_mfa(user, method, mfa_code):
            self._failed(user)
            raise IdentityError("authentication failed")
        user.failed_attempts = 0
        session_id = secrets.token_urlsafe(32)
        self.sessions[session_id] = _Session(
            session_id, user.user_id, self.now() + self.policy.session_seconds
        )
        self.audit.event("SIGNED_IN", user.user_id)
        return session_id

    def _failed(self, user: _User) -> None:
        user.failed_attempts += 1
        self.audit.event("SIGN_IN_FAILED", user.user_id, {"failed_attempts": user.failed_attempts})
        if user.failed_attempts >= self.policy.max_failed_attempts:
            user.locked = True
            self.audit.event("ACCOUNT_LOCKED", user.user_id)
            if self.notifier:
                self.notifier.send(
                    decrypt_text(user.email_encrypted, self.master_key),
                    "Account locked; use registered MFA to unlock.",
                )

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
        self.challenges[challenge_id] = _Challenge(self._code_hash(code), self.now() + 300)
        destination = decrypt_text(
            user.email_encrypted if method == "email" else user.phone_encrypted,
            self.master_key,
        )
        if self.notifier:
            try:
                retry_recoverable(lambda: self.notifier.send(destination, f"Security code: {code}"))
            except Exception as exc:
                raise CodedIdentityError("E-MFA-PROVIDER", type(exc).__name__) from exc
        self.audit.event("MFA_CHALLENGE_ISSUED", user.user_id, {"method": method})
        return challenge_id

    def _verify_mfa(self, user: _User, method: str, code: str) -> bool:
        if method == "totp":
            secret = (
                decrypt_text(user.totp_encrypted, self.master_key) if user.totp_encrypted else ""
            )
            return totp_verify(secret, code, self.now())
        for challenge_id, challenge in list(self.challenges.items()):
            if self.now() > challenge.expires_at:
                del self.challenges[challenge_id]
                continue
            if hmac.compare_digest(challenge.code_hash, self._code_hash(code)):
                del self.challenges[challenge_id]
                return True
        return False

    def unlock(self, user_id: str, method: str, code: str) -> None:
        """
        Purpose: Unlock a locked account upon valid registered MFA verification.
        Inputs: user_id (str), method (str), code (str).
        Outputs: None.
        """
        user = self.users[user_id]
        if method not in user.methods or not self._verify_mfa(user, method, code):
            self._failed(user)
            raise IdentityError("unlock failed")
        user.locked = False
        user.failed_attempts = 0
        self.audit.event("ACCOUNT_UNLOCKED", user_id)

    def require_session(self, session_id: str) -> str:
        """
        Purpose: Validate that a session token exists, is unrevoked, and has not expired.
        Inputs: session_id (str).
        Outputs: Authenticated user_id (str); raises ReauthenticationRequired if invalid.
        """
        session = self.sessions.get(session_id)
        if session is None or session.revoked or self.now() > session.expires_at:
            raise ReauthenticationRequired("security session expired")
        return session.user_id

    def reauthenticate_sensitive(self, *args, **options) -> str:
        """
        Purpose: Rotate active session and issue a scoped, single-use proof for sensitive operations.
        Inputs: session_id, password, mfa_method, mfa_code, operation, target.
        Outputs: Single-use proof_id token.
        """
        session_id = args[SESSION_ID_ARG_INDEX]
        password = args[REAUTH_PASSWORD_ARG_INDEX]
        mfa_method = args[MFA_METHOD_ARG_INDEX]
        mfa_code = args[MFA_CODE_ARG_INDEX]
        operation = args[OPERATION_ARG_INDEX]
        target = (
            args[TARGET_ARG_INDEX] if len(args) > TARGET_ARG_INDEX else options.get("target", "")
        )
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
        self.sessions[new_session_id] = _Session(
            new_session_id, user_id, self.now() + self.policy.session_seconds
        )
        proof_id = secrets.token_urlsafe(32)
        self.proofs[proof_id] = _Proof(
            proof_id,
            user_id,
            operation,
            target,
            new_session_id,
            self.now() + self.policy.proof_seconds,
        )
        self.audit.event(
            "SESSION_REPLACED",
            user_id,
            {
                "operation": operation,
                "old_session": old.session_id[:8],
                "new_session": new_session_id[:8],
            },
        )
        self.audit.event("OPERATION_PROOF_ISSUED", user_id, {"operation": operation})
        return proof_id

    def consume_proof(self, proof_id: str, operation: str, target: str = "") -> str:
        """
        Purpose: Consume and verify a single-use step-up proof for an exact operation and target.
        Inputs: proof_id (str), operation (str), target (str).
        Outputs: Authorized user_id (str).
        """
        proof = self.proofs.get(proof_id)
        if proof is None or proof.consumed or self.now() > proof.expires_at:
            raise ReauthenticationRequired("operation proof expired")
        if proof.operation != operation or proof.target != target:
            raise ReauthenticationRequired("operation proof scope mismatch")
        proof.consumed = True
        self.require_session(proof.session_id)
        self.audit.event("OPERATION_PROOF_CONSUMED", proof.user_id, {"operation": operation})
        return proof.user_id
