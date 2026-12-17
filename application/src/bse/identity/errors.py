from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Callable, TypeVar


T = TypeVar("T")


@dataclass(frozen=True)
class IdentityFailure:
    code: str
    description: str
    category: str
    retryable: bool = False


ERROR_CATALOG: dict[str, IdentityFailure] = {
    "E-UI-VALIDATION": IdentityFailure("E-UI-VALIDATION", "Check the entered values and try again.", "UI"),
    "E-UI-SESSION": IdentityFailure("E-UI-SESSION", "Your security session has expired or changed. Verify again.", "UI"),
    "E-APP-AUTH": IdentityFailure("E-APP-AUTH", "The sign-in details could not be verified.", "Application"),
    "E-APP-POLICY": IdentityFailure("E-APP-POLICY", "This action is not allowed by the current security policy.", "Application"),
    "E-APP-LOCKED": IdentityFailure("E-APP-LOCKED", "The account is locked. Use registered MFA to unlock it.", "Application"),
    "E-MFA-CHALLENGE": IdentityFailure("E-MFA-CHALLENGE", "Complete the additional verification and try again.", "MFA"),
    "E-MFA-CODE": IdentityFailure("E-MFA-CODE", "The verification code is invalid or has expired.", "MFA"),
    "E-MFA-PROVIDER": IdentityFailure("E-MFA-PROVIDER", "The verification provider is temporarily unavailable. Please try again.", "MFA", True),
    "E-GEO-PROVIDER": IdentityFailure("E-GEO-PROVIDER", "Location information is temporarily unavailable. Verification may be required.", "Geolocation", True),
    "E-DB-CONNECT": IdentityFailure("E-DB-CONNECT", "The service is temporarily unable to access account data. Please try again.", "Database", True),
    "E-DB-TIMEOUT": IdentityFailure("E-DB-TIMEOUT", "The request timed out. Please try again.", "Database", True),
    "E-DB-CONFLICT": IdentityFailure("E-DB-CONFLICT", "The request conflicts with current account state. Refresh and try again.", "Database"),
    "E-AUDIT-WRITE": IdentityFailure("E-AUDIT-WRITE", "Security activity could not be recorded. Please try again.", "Audit", True),
}


class CodedIdentityError(Exception):
    def __init__(self, code: str, internal_detail: str = ""):
        failure = ERROR_CATALOG.get(code)
        if failure is None:
            failure = IdentityFailure(code, "A security request could not be completed.", "Application")
        self.code = code
        self.category = failure.category
        self.description = failure.description
        self.retryable = failure.retryable
        self.internal_detail = internal_detail
        super().__init__(self.description)


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3
    base_seconds: float = 0.25
    max_seconds: float = 2.0

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("retry attempts must be positive")
        if self.base_seconds < 0 or self.max_seconds < self.base_seconds:
            raise ValueError("invalid retry timing")


def retry_recoverable(operation: Callable[[], T], policy: RetryPolicy = RetryPolicy(),
                      is_recoverable: Callable[[Exception], bool] | None = None,
                      sleep: Callable[[float], None] = time.sleep) -> T:
    for attempt in range(policy.attempts):
        try:
            return operation()
        except Exception as exc:
            recoverable = is_recoverable(exc) if is_recoverable else getattr(exc, "retryable", False)
            if not recoverable or attempt == policy.attempts - 1:
                raise
            delay = min(policy.max_seconds, policy.base_seconds * (2 ** attempt))
            sleep(delay * (0.8 + random.random() * 0.4))
    raise AssertionError("unreachable")
