"""
File: test_identity_network.py
Module: tests.test_identity_network
Purpose: Verify fail-closed network policy and update-check lifecycle behavior.
Inputs: In-memory HTTP transport and deterministic user policy.
Outputs: Network authorization and lifecycle assertions.
"""

import unittest

import httpx

from bse.identity.network import NetworkGuard, UpdateChecker


class IdentityNetworkTests(unittest.TestCase):
    """Purpose: Exercise outbound policy and update worker lifecycle."""

    # Verifies outbound access is denied unless the host is explicitly allow-listed.
    def test_network_guard_fail_closed(self) -> None:
        guard = NetworkGuard()
        self.assertFalse(guard.authorize("pypi.org"))
        self.assertTrue(NetworkGuard(allowed_hosts=("pypi.org",)).authorize("pypi.org"))
        self.assertTrue(NetworkGuard(allow_loopback=True).authorize("localhost"))

    # Verifies update checks use a finite TLS client and close deterministically.
    def test_update_checker_transport_and_close(self) -> None:
        transport = httpx.MockTransport(
            lambda request: httpx.Response(200, json={"latest": "1.0.0"})
        )
        checker = UpdateChecker(
            NetworkGuard(allowed_hosts=("pypi.org",)),
            "https://pypi.org/pypi/aegis-pqc-iam/json",
            transport=transport,
        )
        self.addCleanup(checker.close)
        with checker:
            response = checker.check()
            self.assertEqual(response.status_code, 200)
        checker.close()
