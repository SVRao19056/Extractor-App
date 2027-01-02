"""
File: okta_bridge.py
Module: bse.identity.okta_bridge
Purpose: Integrates aegis_pqc_iam (OktaIdentityAdapter, IdentityEnrollmentService, and
         NIST FIPS 204 ML-DSA-87 attestations) into bse.identity with deterministic HTTP
         lifecycle management and zero-PII audit recording.
Inputs: OktaBridgeConfig, IdentityAuditLogger, optional notifier, httpx transport, and clock.
Outputs: Provisioned RegisteredUser, PendingEnrollmentSession, and LinkedAuthenticator models.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

import httpx
from aegis_pqc_iam.crypto import AES256_KEY_BYTES
from aegis_pqc_iam.exceptions import AegisIAMError, IdentityProviderError
from aegis_pqc_iam.models import (
    AuthenticatorType,
    LinkedAuthenticator,
    PendingEnrollmentSession,
    RegisteredUser,
)
from aegis_pqc_iam.okta_adapter import OktaConfig, OktaIdentityAdapter
from aegis_pqc_iam.service import IdentityEnrollmentService
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import mldsa

from .audit import IdentityAuditLogger
from .crypto import keyed_hash
from .errors import map_aegis_error, retry_recoverable
from .ports import IdentityProviderPort


@dataclass(frozen=True)
class OktaBridgeConfig:
    """
    Purpose: Fail-closed configuration for the Okta PQC IAM bridge with credential redaction.
    Inputs: org_url (str), api_token (str), enabled (bool), challenge_ttl_seconds (int),
            otp_pepper (32-byte key | None), attestation_signing_key (MLDSA87PrivateKey | None).
    Outputs: Immutable OktaBridgeConfig instance whose __repr__ redacts api_token.
    """

    org_url: str
    api_token: str
    enabled: bool = True
    challenge_ttl_seconds: int = 300
    otp_pepper: bytes | None = None
    attestation_signing_key: mldsa.MLDSA87PrivateKey | None = None

    def __repr__(self) -> str:
        return (
            f"OktaBridgeConfig(org_url={self.org_url!r}, api_token='***REDACTED***', "
            f"enabled={self.enabled!r}, challenge_ttl_seconds={self.challenge_ttl_seconds!r})"
        )


class _BseNotifierAdapter:
    """
    Purpose: Adapts bse's .send(destination, body) notifier to aegis_pqc_iam's
             NotificationDispatcherPort protocol.
    Inputs: notifier (object implementing .send(str, str) or None).
    Outputs: Dispatches email and phone OTP messages out-of-band without logging PII.
    """

    def __init__(self, notifier) -> None:
        self._notifier = notifier

    def send_email_otp(self, *, recipient_email: str, otp_code: str, session_id: str) -> None:
        if self._notifier is not None:
            self._notifier.send(recipient_email, f"Security code: {otp_code}")

    def send_phone_otp(self, *, recipient_phone: str, otp_code: str, session_id: str) -> None:
        if self._notifier is not None:
            self._notifier.send(recipient_phone, f"Security code: {otp_code}")


class AegisOktaBridge(IdentityProviderPort):
    """
    Purpose: Owns OktaIdentityAdapter and IdentityEnrollmentService lifecycles, translates
             AegisIAMError to CodedIdentityError, and writes non-PII attestation hashes to audit.
    Inputs: config (OktaBridgeConfig), audit (IdentityAuditLogger), notifier, transport, clock.
    Outputs: Context-managed bridge exposing provision_user and dual-channel enrollment methods.
    """

    def __init__(
        self,
        config: OktaBridgeConfig,
        audit: IdentityAuditLogger,
        notifier=None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], int] | None = None,
    ) -> None:
        self._audit = audit
        self._closed = False
        try:
            okta_cfg = OktaConfig(org_url=config.org_url, api_token=config.api_token)
            self._adapter = OktaIdentityAdapter(config=okta_cfg, transport=transport)
        except AegisIAMError as exc:
            raise map_aegis_error(exc) from exc

        try:
            pepper = (
                config.otp_pepper if config.otp_pepper is not None else os.urandom(AES256_KEY_BYTES)
            )
            signing_key = (
                config.attestation_signing_key
                if config.attestation_signing_key is not None
                else mldsa.MLDSA87PrivateKey.generate()
            )
            self._enrollment = IdentityEnrollmentService(
                idp=self._adapter,
                dispatcher=_BseNotifierAdapter(notifier),
                otp_pepper=pepper,
                attestation_signing_key=signing_key,
                challenge_ttl_seconds=config.challenge_ttl_seconds,
                clock=clock,
            )
            self._signing_public_key_bytes = signing_key.public_key().public_bytes(
                serialization.Encoding.Raw,
                serialization.PublicFormat.Raw,
            )
        except Exception as exc:
            self._adapter.close()
            if isinstance(exc, AegisIAMError):
                raise map_aegis_error(exc) from exc
            raise

    @property
    def signing_public_key_bytes(self) -> bytes:
        """
        Purpose: Expose raw ML-DSA-87 public key bytes for cryptographic attestation verification.
        Inputs: None.
        Outputs: Raw ML-DSA-87 public key bytes.
        """
        return self._signing_public_key_bytes

    def __enter__(self) -> AegisOktaBridge:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    def close(self) -> None:
        """
        Purpose: Deterministically close the underlying OktaIdentityAdapter HTTP client.
        Inputs: None.
        Outputs: None (idempotent).
        """
        if not self._closed:
            self._closed = True
            self._adapter.close()

    def provision_user(
        self,
        *,
        email: str,
        phone: str,
        first_name: str,
        last_name: str,
    ) -> RegisteredUser:
        """
        Purpose: Provision a user in Okta with retryable backoff on transient provider failures.
        Inputs: email (str), phone (str), first_name (str), last_name (str).
        Outputs: RegisteredUser with opaque Okta user_id; appends non-PII OKTA_USER_PROVISIONED event.
        """
        try:
            user = retry_recoverable(
                lambda: self._enrollment.register_user(
                    email=email,
                    phone=phone,
                    first_name=first_name,
                    last_name=last_name,
                ),
                is_recoverable=lambda e: isinstance(e, IdentityProviderError),
            )
        except AegisIAMError as exc:
            raise map_aegis_error(exc) from exc

        self._audit.event(
            "OKTA_USER_PROVISIONED",
            user.user_id,
            {"status": user.status},
        )
        return user

    def initiate_dual_enrollment(
        self,
        *,
        user: RegisteredUser,
        authenticator_type: AuthenticatorType,
        authenticator_label: str,
    ) -> PendingEnrollmentSession:
        """
        Purpose: Start dual-channel (email + phone) OTP enrollment for a verified authenticator.
        Inputs: user (RegisteredUser), authenticator_type (AuthenticatorType), authenticator_label (str).
        Outputs: PendingEnrollmentSession; appends non-PII OKTA_ENROLLMENT_INITIATED audit record.
        """
        try:
            session = self._enrollment.initiate_authenticator_enrollment(
                user=user,
                authenticator_type=authenticator_type,
                authenticator_label=authenticator_label,
            )
        except AegisIAMError as exc:
            raise map_aegis_error(exc) from exc

        self._audit.event(
            "OKTA_ENROLLMENT_INITIATED",
            user.user_id,
            {
                "session_prefix": session.session_id[:8],
                "authenticator_type": authenticator_type.value,
            },
        )
        return session

    def verify_enrollment_channel(
        self,
        *,
        session: PendingEnrollmentSession,
        channel: str,
        otp_code: str,
    ) -> PendingEnrollmentSession:
        """
        Purpose: Verify either the 'email' or 'phone' OTP challenge for an enrollment session.
        Inputs: session (PendingEnrollmentSession), channel ('email'|'phone'), otp_code (str).
        Outputs: Updated PendingEnrollmentSession; logs non-PII OKTA_CHANNEL_VERIFIED event.
        """
        try:
            updated = self._enrollment.verify_channel_otp(
                session=session,
                channel=channel,
                otp_code=otp_code,
            )
        except AegisIAMError as exc:
            raise map_aegis_error(exc) from exc

        self._audit.event(
            "OKTA_CHANNEL_VERIFIED",
            updated.user.user_id,
            {
                "session_prefix": updated.session_id[:8],
                "channel": channel,
                "fully_verified": updated.is_fully_verified,
            },
        )
        return updated

    def complete_dual_enrollment(
        self,
        *,
        session: PendingEnrollmentSession,
    ) -> LinkedAuthenticator:
        """
        Purpose: Sign ML-DSA-87 attestation and link the verified authenticator factor in Okta.
        Inputs: session (fully verified PendingEnrollmentSession).
        Outputs: LinkedAuthenticator; logs SHA-256 signature and public-key hashes to audit trail.
        """
        try:
            linked = retry_recoverable(
                lambda: self._enrollment.complete_authenticator_enrollment(session=session),
                is_recoverable=lambda e: isinstance(e, IdentityProviderError),
            )
        except AegisIAMError as exc:
            raise map_aegis_error(exc) from exc

        sig_sha256 = keyed_hash(linked.attestation_signature.hex(), self._audit.key)
        pub_sha256 = keyed_hash(self._signing_public_key_bytes.hex(), self._audit.key)
        self._audit.event(
            "OKTA_AUTHENTICATOR_ATTESTED",
            session.user.user_id,
            {
                "session_prefix": session.session_id[:8],
                "factor_id": linked.factor_id,
                "status": linked.status.value,
                "mldsa87_sig_hmac": sig_sha256,
                "mldsa87_pub_hmac": pub_sha256,
            },
        )
        return linked


AegisOktaAdapter = AegisOktaBridge
