"""
File: errors.py
Module: bse.identity.errors
Purpose: Defines structured identity failure codes, retryable backoff policies,
         and fail-closed exception mapping from aegis_pqc_iam to bse.identity.
Inputs: Error codes, internal detail strings, AegisIAMError subclasses, and callables.
Outputs: CodedIdentityError instances and retried operation return values.
"""

from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from typing import Callable, TypeVar

from aegis_pqc_iam.exceptions import (
    AegisIAMError,
    CryptographicError,
    IdentityProviderError,
    ValidationError,
    VerificationError,
)

T = TypeVar("T")


@dataclass(frozen=True)
class IdentityFailure:
    """
    Purpose: Immutable catalog entry describing a coded identity failure.
    Inputs: code (str), description (str), category (str), retryable (bool).
    Outputs: Frozen IdentityFailure value object.
    """

    code: str
    description: str
    category: str
    retryable: bool = False


ERROR_CATALOG: dict[str, IdentityFailure] = {
    "E-UI-VALIDATION": IdentityFailure(
        "E-UI-VALIDATION", "Check the entered values and try again.", "UI"
    ),
    "E-UI-SESSION": IdentityFailure(
        "E-UI-SESSION", "Your security session has expired or changed. Verify again.", "UI"
    ),
    "E-APP-AUTH": IdentityFailure(
        "E-APP-AUTH", "The sign-in details could not be verified.", "Application"
    ),
    "E-APP-POLICY": IdentityFailure(
        "E-APP-POLICY", "This action is not allowed by the current security policy.", "Application"
    ),
    "E-APP-LOCKED": IdentityFailure(
        "E-APP-LOCKED", "The account is locked. Use registered MFA to unlock it.", "Application"
    ),
    "E-MFA-CHALLENGE": IdentityFailure(
        "E-MFA-CHALLENGE", "Complete the additional verification and try again.", "MFA"
    ),
    "E-MFA-CODE": IdentityFailure(
        "E-MFA-CODE", "The verification code is invalid or has expired.", "MFA"
    ),
    "E-MFA-PROVIDER": IdentityFailure(
        "E-MFA-PROVIDER",
        "The verification provider is temporarily unavailable. Please try again.",
        "MFA",
        True,
    ),
    "E-GEO-PROVIDER": IdentityFailure(
        "E-GEO-PROVIDER",
        "Location information is temporarily unavailable. Verification may be required.",
        "Geolocation",
        True,
    ),
    "E-DB-CONNECT": IdentityFailure(
        "E-DB-CONNECT",
        "The service is temporarily unable to access account data. Please try again.",
        "Database",
        True,
    ),
    "E-DB-TIMEOUT": IdentityFailure(
        "E-DB-TIMEOUT", "The request timed out. Please try again.", "Database", True
    ),
    "E-DB-CONFLICT": IdentityFailure(
        "E-DB-CONFLICT",
        "The request conflicts with current account state. Refresh and try again.",
        "Database",
    ),
    "E-AUDIT-WRITE": IdentityFailure(
        "E-AUDIT-WRITE", "Security activity could not be recorded. Please try again.", "Audit", True
    ),
}


class CodedIdentityError(Exception):
    """
    Purpose: Domain exception carrying a user-safe catalog message and non-PII internal detail.
    Inputs: code (str), internal_detail (str).
    Outputs: Exception instance with .code, .category, .description, .retryable attributes.
    """

    def __init__(self, code: str, internal_detail: str = "") -> None:
        failure = ERROR_CATALOG.get(code)
        if failure is None:
            failure = IdentityFailure(
                code, "A security request could not be completed.", "Application"
            )
        self.code = code
        self.category = failure.category
        self.description = failure.description
        self.retryable = failure.retryable
        self.internal_detail = internal_detail
        super().__init__(self.description)


def map_aegis_error(exc: AegisIAMError) -> CodedIdentityError:
    """
    Purpose: Translate an aegis_pqc_iam exception into a coded bse identity error without leaking PII.
    Inputs: exc (AegisIAMError subclass instance).
    Outputs: CodedIdentityError mapped to E-UI-VALIDATION, E-MFA-CODE, E-MFA-PROVIDER, or E-APP-POLICY.
    """
    detail = type(exc).__name__
    if isinstance(exc, ValidationError):
        return CodedIdentityError("E-UI-VALIDATION", detail)
    if isinstance(exc, VerificationError):
        return CodedIdentityError("E-MFA-CODE", detail)
    if isinstance(exc, IdentityProviderError):
        return CodedIdentityError("E-MFA-PROVIDER", detail)
    if isinstance(exc, CryptographicError):
        return CodedIdentityError("E-APP-POLICY", detail)
    return CodedIdentityError("E-APP-POLICY", detail)


@dataclass(frozen=True)
class RetryPolicy:
    """
    Purpose: Exponential backoff parameters for transient provider failures.
    Inputs: attempts (int >= 1), base_seconds (float >= 0), max_seconds (float >= base_seconds).
    Outputs: Validated RetryPolicy configuration.
    """

    attempts: int = 3
    base_seconds: float = 0.25
    max_seconds: float = 2.0

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("retry attempts must be positive")
        if self.base_seconds < 0 or self.max_seconds < self.base_seconds:
            raise ValueError("invalid retry timing")


def retry_recoverable(
    operation: Callable[[], T],
    policy: RetryPolicy = RetryPolicy(),
    is_recoverable: Callable[[Exception], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """
    Purpose: Execute a callable with jittered exponential backoff on retryable exceptions.
    Inputs: operation (zero-arg callable), policy (RetryPolicy), is_recoverable (predicate), sleep (delay fn).
    Outputs: Return value of operation() on success; re-raises last exception if exhausted or non-retryable.
    """
    for attempt in range(policy.attempts):
        try:
            return operation()
        except Exception as exc:
            recoverable = (
                is_recoverable(exc) if is_recoverable else getattr(exc, "retryable", False)
            )
            if not recoverable or attempt == policy.attempts - 1:
                raise
            delay = min(policy.max_seconds, policy.base_seconds * (2**attempt))
            sleep(delay * (0.8 + secrets.SystemRandom().random() * 0.4))
    raise AssertionError("unreachable")
