"""Regression tests for bse.identity.errors (SEC-MED-02)."""

from __future__ import annotations

import inspect
import unittest

from bse.identity import CodedIdentityError, RetryPolicy, retry_recoverable
from bse.identity import errors as identity_errors

TRANSIENT_FAILURE_COUNT = 3  # Number of failures used to prove retry recovery.


class IdentityErrorsTests(unittest.TestCase):
    def test_retry_jitter_uses_csprng_and_stays_in_bounds(self) -> None:
        # Verify retry_recoverable uses secrets.SystemRandom and jitters delays within [0.8, 1.2].
        src = inspect.getsource(identity_errors.retry_recoverable)
        self.assertIn("secrets.SystemRandom", src)
        self.assertNotIn("import random", inspect.getsource(identity_errors))

        delays: list[float] = []
        attempts = 0

        def flaky() -> str:
            nonlocal attempts
            attempts += 1
            if attempts < TRANSIENT_FAILURE_COUNT:
                raise CodedIdentityError("E-MFA-PROVIDER", "transient")
            return "ok"

        result = retry_recoverable(
            flaky,
            policy=RetryPolicy(attempts=3, base_seconds=1.0, max_seconds=4.0),
            sleep=delays.append,
        )
        self.assertEqual(result, "ok")
        self.assertEqual(len(delays), 2)
        self.assertGreaterEqual(delays[0], 0.8)
        self.assertLessEqual(delays[0], 1.2)
        self.assertGreaterEqual(delays[1], 1.6)
        self.assertLessEqual(delays[1], 2.4)
