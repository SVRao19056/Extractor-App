"""
File: test_identity_ports.py
Module: tests.test_identity_ports
Purpose: Verify identity provider negotiation and deterministic offline lifecycle behavior.
Inputs: In-memory provider adapters and unittest lifecycle.
Outputs: Provider contract and lifecycle assertions.
"""

import unittest

from bse.identity.okta_bridge import AegisOktaAdapter
from bse.identity.ports import IdentityProviderPort, OfflineLocalAdapter


class IdentityProviderPortTests(unittest.TestCase):
    """Purpose: Verify the identity provider contract and offline adapter lifecycle."""

    # Verifies protocol negotiation is stable and adapters advertise the requested port.
    def test_protocol_negotiation_and_offline_lifecycle(self) -> None:
        self.assertEqual(IdentityProviderPort.protocol_version(), "1.0")
        adapter = OfflineLocalAdapter()
        self.addCleanup(adapter.close)
        self.assertIsInstance(adapter, IdentityProviderPort)
        with adapter as entered:
            self.assertIs(entered, adapter)
        adapter.close()
        adapter.close()

    # Verifies the Okta adapter remains a concrete implementation of the provider port.
    def test_okta_adapter_implements_port(self) -> None:
        self.assertTrue(issubclass(AegisOktaAdapter, IdentityProviderPort))

    # Verifies every offline provider operation fails closed before any network or PII I/O.
    def test_offline_operations_fail_closed(self) -> None:
        adapter = OfflineLocalAdapter()
        self.addCleanup(adapter.close)
        with self.assertRaises(RuntimeError):
            adapter.provision_user(email="x", phone="y", first_name="a", last_name="b")
        with self.assertRaises(RuntimeError):
            adapter.initiate_dual_enrollment(
                user=None,
                authenticator_type=None,
                authenticator_label="test",
            )
        with self.assertRaises(RuntimeError):
            adapter.verify_enrollment_channel(
                session=None,
                channel="email",
                otp_code="000000",
            )
        with self.assertRaises(RuntimeError):
            adapter.complete_dual_enrollment(session=None)
