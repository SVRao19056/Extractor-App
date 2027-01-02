"""
File: ports.py
Module: bse.identity.ports
Purpose: Defines the version-resilient identity provider boundary used by bse.
Inputs: RegisteredUser, PendingEnrollmentSession, AuthenticatorType, and
        LinkedAuthenticator values supplied by identity provider implementations.
Outputs: A capability-negotiating abstract provider contract and offline adapter.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from aegis_pqc_iam.models import (
    AuthenticatorType,
    LinkedAuthenticator,
    PendingEnrollmentSession,
    RegisteredUser,
)


class IdentityProviderPort(ABC):
    """
    Purpose: Decouple identity-domain orchestration from concrete provider SDK types.
    Inputs: Provider capability and enrollment operations.
    Outputs: Provider-neutral lifecycle contracts for provisioning and factor enrollment.
    """

    PROTOCOL_VERSION = "1.0"

    @classmethod
    def protocol_version(cls) -> str:
        """
        Purpose: Return the provider contract version supported by this implementation.
        Inputs: None.
        Outputs: Semantic protocol version string.
        """
        return cls.PROTOCOL_VERSION

    @abstractmethod
    def provision_user(
        self,
        *,
        email: str,
        phone: str,
        first_name: str,
        last_name: str,
    ) -> RegisteredUser:
        """Purpose: Provision an opaque identity. Inputs: canonical identity fields. Outputs: RegisteredUser."""

    @abstractmethod
    def initiate_dual_enrollment(
        self,
        *,
        user: RegisteredUser,
        authenticator_type: AuthenticatorType,
        authenticator_label: str,
    ) -> PendingEnrollmentSession:
        """Purpose: Start dual-channel enrollment. Inputs: user and authenticator. Outputs: pending session."""

    @abstractmethod
    def verify_enrollment_channel(
        self,
        *,
        session: PendingEnrollmentSession,
        channel: str,
        otp_code: str,
    ) -> PendingEnrollmentSession:
        """Purpose: Verify one enrollment channel. Inputs: session, channel, OTP. Outputs: updated session."""

    @abstractmethod
    def complete_dual_enrollment(
        self,
        *,
        session: PendingEnrollmentSession,
    ) -> LinkedAuthenticator:
        """Purpose: Complete attested enrollment. Inputs: verified session. Outputs: linked authenticator."""

    @abstractmethod
    def close(self) -> None:
        """Purpose: Release provider resources. Inputs: None. Outputs: None."""


class OfflineLocalAdapter(IdentityProviderPort):
    """
    Purpose: Provide a fail-closed, no-network identity provider for air-gapped operation.
    Inputs: Provider operations requested by bse identity orchestration.
    Outputs: Explicit unsupported-operation errors with no external I/O.
    """

    def __init__(self) -> None:
        self._closed = False

    def __enter__(self) -> OfflineLocalAdapter:
        """
        Purpose: Enter the adapter context while preserving explicit lifecycle ownership.
        Inputs: None.
        Outputs: This adapter instance.
        """
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """
        Purpose: Deterministically close the adapter on context exit.
        Inputs: Exception type, value, and traceback supplied by the context manager.
        Outputs: None.
        """
        self.close()

    def provision_user(
        self,
        *,
        email: str,
        phone: str,
        first_name: str,
        last_name: str,
    ) -> RegisteredUser:
        """Purpose: Reject provider provisioning in offline mode. Inputs: identity fields. Outputs: never."""
        del email, phone, first_name, last_name
        raise RuntimeError("Offline identity enrollment requires a local identity service")

    def initiate_dual_enrollment(
        self,
        *,
        user: RegisteredUser,
        authenticator_type: AuthenticatorType,
        authenticator_label: str,
    ) -> PendingEnrollmentSession:
        """Purpose: Reject remote dual enrollment. Inputs: enrollment values. Outputs: never."""
        del user, authenticator_type, authenticator_label
        raise RuntimeError("Offline identity enrollment is not provider-backed")

    def verify_enrollment_channel(
        self,
        *,
        session: PendingEnrollmentSession,
        channel: str,
        otp_code: str,
    ) -> PendingEnrollmentSession:
        """Purpose: Reject remote channel verification. Inputs: enrollment values. Outputs: never."""
        del session, channel, otp_code
        raise RuntimeError("Offline identity enrollment is not provider-backed")

    def complete_dual_enrollment(
        self,
        *,
        session: PendingEnrollmentSession,
    ) -> LinkedAuthenticator:
        """Purpose: Reject remote attestation completion. Inputs: verified session. Outputs: never."""
        del session
        raise RuntimeError("Offline identity enrollment is not provider-backed")

    def close(self) -> None:
        """Purpose: Close the adapter deterministically. Inputs: None. Outputs: None."""
        self._closed = True
