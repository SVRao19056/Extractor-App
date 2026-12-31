# Fix Specification: MED-02 - Cryptographically Seeded Retry Jitter

- Finding ID: MED-02
- Severity: Medium
- Affected File: application/src/bse/identity/errors.py

## Root Cause
retry_recoverable() computed exponential backoff jitter using the standard non-cryptographic Mersenne Twister (random.random()), which triggers security linter warnings (S311) and predictable backoff timings.

## Solution Implemented
1. Replaced import random with import secrets in application/src/bse/identity/errors.py.
2. Updated retry_recoverable() to use secrets.SystemRandom().random() while preserving the [0.8, 1.2] jitter envelope.
3. Added unit test coverage in application/tests/test_identity_errors.py.
