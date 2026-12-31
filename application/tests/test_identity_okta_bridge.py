"""
File: test_identity_okta_bridge.py
Module: tests.test_identity_okta_bridge
Purpose: Unit and httpx.MockTransport integration tests verifying OktaBridgeConfig redaction,
         AegisIAMError mapping, offline fallback, dual-channel OTP verification, ML-DSA-87
         attestation signatures, zero-PII audit logs, and deterministic HTTP cleanup.
Inputs: Synthetic test identities and httpx.MockTransport handlers.
Outputs: unittest.TestCase assertions passing under -X tracemalloc -W error.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import httpx
from cryptography.hazmat.primitives.asymmetric import mldsa

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from aegis_pqc_iam.crypto import verify_attestation_mldsa87  # noqa: E402
from aegis_pqc_iam.exceptions import (  # noqa: E402
    AegisIAMError,
    CryptographicError,
    IdentityProviderError,
    ValidationError,
    VerificationError,
)
from aegis_pqc_iam.models import AuthenticatorType  # noqa: E402

from bse.identity import (  # noqa: E402
    AegisOktaBridge,
    CodedIdentityError,
    IdentityPolicy,
    IdentityService,
    OktaBridgeConfig,
    ProfileInference,
    RetryPolicy,
    map_aegis_error,
    retry_recoverable,
)
from bse.identity.audit import IdentityAuditLogger  # noqa: E402


class _FakeGeo:
    def infer(self, ip: str) -> ProfileInference:
        return ProfileInference("Lisbon", "Lisbon", "PT", 0.95, "synthetic-geo")


class _CaptureNotifier:
    def __init__(self) -> None:
        self.messages: list[tuple[str, str]] = []

    def send(self, destination: str, body: str) -> None:
        self.messages.append((destination, body))

    def latest_code_for(self, destination: str) -> str:
        for dest, body in reversed(self.messages):
            if dest == destination:
                match = re.search(r"(\d{6})", body)
                if match:
                    return match.group(1)
        raise AssertionError(f"No OTP sent to {destination}")


class _ManualClock:
    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.current = start

    def __call__(self) -> float:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += seconds


class OktaBridgeTests(unittest.TestCase):
    """
    Purpose: Verifies Okta PQC bridge behavior, offline fallback, and resource lifecycle.
    Inputs: Deterministic clock, in-memory notifier, ML-DSA-87 keypair, and MockTransport.
    Outputs: Zero-warning test execution with >= 95% branch and line coverage.
    """

    DUMMY_TOKEN = "00dummy_test_ssws_token_value"

    def setUp(self) -> None:
        self.clock = _ManualClock()
        self.notifier = _CaptureNotifier()
        self.signing_key = mldsa.MLDSA87PrivateKey.generate()

    def _config(
        self, *, enabled: bool = True, org_url: str = "https://okta.com"
    ) -> OktaBridgeConfig:
        return OktaBridgeConfig(
            org_url=org_url,
            api_token=self.DUMMY_TOKEN,
            enabled=enabled,
            attestation_signing_key=self.signing_key,
        )

    def test_config_redacts_api_token_in_repr(self) -> None:
        cfg = self._config()
        self.assertNotIn(self.DUMMY_TOKEN, repr(cfg))
        self.assertIn("***REDACTED***", repr(cfg))

    def test_exception_mapping_covers_all_aegis_subclasses(self) -> None:
        cases = [
            (ValidationError("bad email"), "E-UI-VALIDATION", False),
            (VerificationError("wrong otp"), "E-MFA-CODE", False),
            (IdentityProviderError("okta 503"), "E-MFA-PROVIDER", True),
            (CryptographicError("bad key"), "E-APP-POLICY", False),
            (AegisIAMError("generic"), "E-APP-POLICY", False),
        ]
        for exc, expected_code, expected_retryable in cases:
            mapped = map_aegis_error(exc)
            self.assertIsInstance(mapped, CodedIdentityError)
            self.assertEqual(expected_code, mapped.code)
            self.assertEqual(expected_retryable, mapped.retryable)

    def test_offline_fallback_when_okta_disabled_or_none(self) -> None:
        for cfg in (None, self._config(enabled=False)):
            with IdentityService(
                IdentityPolicy(),
                _FakeGeo(),
                notifier=self.notifier,
                now=self.clock,
                okta_config=cfg,
            ) as svc:
                self.assertFalse(svc.okta_enabled)
                self.assertIsNone(svc.okta_bridge)
                user_id = svc.register(
                    email="offline@example.test",
                    phone="+351910000001",
                    password="Synthetic-Passw0rd!",
                    default_mfa="email",
                    methods={"email"},
                )
                self.assertTrue(user_id)
                self.assertEqual("offline", svc.audit.events[-1]["detail"]["mode"])
                with self.assertRaises(CodedIdentityError) as ctx:
                    svc.initiate_pqc_authenticator_enrollment(
                        user_id, AuthenticatorType.WEBAUTHN, "Key"
                    )
                self.assertEqual("E-APP-POLICY", ctx.exception.code)

    def test_end_to_end_okta_provisioning_dual_otp_and_mldsa87_attestation(self) -> None:
        requests_seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests_seen.append(request)
            if request.url.path == "/api/v1/users":
                return httpx.Response(200, json={"id": "00u1a2b3c4d5e6f7g8h9", "status": "ACTIVE"})
            if request.url.path == "/api/v1/users/00u1a2b3c4d5e6f7g8h9/factors":
                return httpx.Response(200, json={"id": "fct9z8y7x6w5v4u3t2s1", "status": "ACTIVE"})
            return httpx.Response(404, json={"errorSummary": "Not Found"})

        transport = httpx.MockTransport(handler)
        svc = IdentityService(
            IdentityPolicy(),
            _FakeGeo(),
            notifier=self.notifier,
            now=self.clock,
            okta_config=self._config(),
            okta_transport=transport,
        )
        self.addCleanup(svc.close)

        self.assertTrue(svc.okta_enabled)
        user_id = svc.register(
            email="Alice.Analyst@Example.test",
            phone="+351912345678",
            password="Synthetic-Passw0rd!",
            default_mfa="email",
            methods={"email", "phone"},
            first_name="Alice",
            last_name="Analyst",
        )
        self.assertEqual("00u1a2b3c4d5e6f7g8h9", user_id)

        session = svc.initiate_pqc_authenticator_enrollment(
            user_id=user_id,
            authenticator_type=AuthenticatorType.WEBAUTHN,
            authenticator_label="Hardware Key",
        )
        email_otp = self.notifier.latest_code_for("alice.analyst@example.test")
        phone_otp = self.notifier.latest_code_for("+351912345678")

        session = svc.verify_pqc_enrollment_channel(session, "email", email_otp)
        session = svc.verify_pqc_enrollment_channel(session, "phone", phone_otp)
        linked = svc.complete_pqc_authenticator_enrollment(session)

        self.assertEqual("fct9z8y7x6w5v4u3t2s1", linked.factor_id)
        assert svc.okta_bridge is not None
        self.assertTrue(
            verify_attestation_mldsa87(
                public_key_bytes=svc.okta_bridge.signing_public_key_bytes,
                signature=linked.attestation_signature,
                payload=linked.attestation_payload,
                context="aegis-pqc-iam:v1:authenticator-link",
            )
        )

        factor_payload = json.loads(requests_seen[-1].content.decode("utf-8"))
        self.assertEqual(
            linked.attestation_signature.hex(),
            factor_payload["profile"]["pqcAttestationMldsa87"],
        )
        self.assertTrue(svc.audit.verify())

        audit_serialized = json.dumps(svc.audit.events)
        for forbidden in (
            "alice.analyst@example.test",
            "+351912345678",
            email_otp,
            phone_otp,
            self.DUMMY_TOKEN,
        ):
            self.assertNotIn(forbidden, audit_serialized)

        attested_event = svc.audit.events[-1]
        self.assertEqual("OKTA_AUTHENTICATOR_ATTESTED", attested_event["event_type"])
        self.assertEqual(64, len(attested_event["detail"]["mldsa87_sig_hmac"]))
        self.assertEqual(64, len(attested_event["detail"]["mldsa87_pub_hmac"]))

    def test_transient_okta_503_retries_and_recovers(self) -> None:
        attempts = {"count": 0}

        def flaky_handler(request: httpx.Request) -> httpx.Response:
            attempts["count"] += 1
            if attempts["count"] == 1:
                return httpx.Response(503, json={"errorSummary": "Service Unavailable"})
            return httpx.Response(200, json={"id": "00u_recovered_user", "status": "ACTIVE"})

        with (
            mock.patch.object(retry_recoverable, "__defaults__", (RetryPolicy(), None, mock.MagicMock())) as patched_defaults,
            IdentityService(
                IdentityPolicy(),
                _FakeGeo(),
                notifier=self.notifier,
                now=self.clock,
                okta_config=self._config(),
                okta_transport=httpx.MockTransport(flaky_handler),
            ) as svc,
        ):
            user_id = svc.register(
                email="retry@example.test",
                phone="+351912345670",
                password="Synthetic-Passw0rd!",
                default_mfa="email",
                methods={"email"},
            )
            self.assertEqual("00u_recovered_user", user_id)
            self.assertEqual(2, attempts["count"])
            patched_defaults[2].assert_called_once()

    def test_constructor_and_runtime_error_cleanup_paths(self) -> None:
        audit = IdentityAuditLogger(b"\x01" * 32)
        with self.assertRaises(CodedIdentityError) as bad_url_ctx:
            AegisOktaBridge(
                config=self._config(org_url="http://okta.com"),
                audit=audit,
            )
        self.assertEqual("E-UI-VALIDATION", bad_url_ctx.exception.code)

        bad_key_cfg = OktaBridgeConfig(
            org_url="https://okta.com",
            api_token=self.DUMMY_TOKEN,
            attestation_signing_key="not-a-valid-key",  # type: ignore[arg-type]
        )
        with self.assertRaises(CodedIdentityError) as bad_key_ctx:
            AegisOktaBridge(
                config=bad_key_cfg,
                audit=audit,
                transport=httpx.MockTransport(lambda _: httpx.Response(200, json={})),
            )
        self.assertEqual("E-APP-POLICY", bad_key_ctx.exception.code)

        with (
            mock.patch("bse.identity.errors.time.sleep"),
            IdentityService(
                IdentityPolicy(),
                _FakeGeo(),
                notifier=self.notifier,
                now=self.clock,
                okta_config=self._config(),
                okta_transport=httpx.MockTransport(lambda _: httpx.Response(401, json={})),
            ) as svc,
        ):
            with self.assertRaises(CodedIdentityError) as auth_ctx:
                svc.register(
                    email="unauth@example.test",
                    phone="+351912345679",
                    password="Synthetic-Passw0rd!",
                    default_mfa="email",
                    methods={"email"},
                )
            self.assertEqual("E-MFA-PROVIDER", auth_ctx.exception.code)

            with self.assertRaises(CodedIdentityError) as missing_user_ctx:
                svc.initiate_pqc_authenticator_enrollment(
                    "unknown-id", AuthenticatorType.TOTP, "TOTP"
                )
            self.assertEqual("E-APP-POLICY", missing_user_ctx.exception.code)

            assert svc._okta_bridge is not None
            svc._okta_bridge.close()
            svc._okta_bridge = None
            with self.assertRaises(CodedIdentityError) as disabled_verify_ctx:
                svc.verify_pqc_enrollment_channel(None, "email", "123456")  # type: ignore[arg-type]
            self.assertEqual("E-APP-POLICY", disabled_verify_ctx.exception.code)
            with self.assertRaises(CodedIdentityError) as disabled_complete_ctx:
                svc.complete_pqc_authenticator_enrollment(None)  # type: ignore[arg-type]
            self.assertEqual("E-APP-POLICY", disabled_complete_ctx.exception.code)



    def test_invalid_and_expired_pqc_enrollment_otps_fail_closed(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"id": "00u_otp_expiry_user", "status": "ACTIVE"})

        with IdentityService(
            IdentityPolicy(),
            _FakeGeo(),
            notifier=self.notifier,
            now=self.clock,
            okta_config=self._config(),
            okta_transport=httpx.MockTransport(handler),
        ) as svc:
            user_id = svc.register(
                email="otp.edge@example.test",
                phone="+351912345680",
                password="Synthetic-Passw0rd!",
                default_mfa="email",
                methods={"email", "phone"},
            )
            session = svc.initiate_pqc_authenticator_enrollment(
                user_id=user_id,
                authenticator_type=AuthenticatorType.WEBAUTHN,
                authenticator_label="Backup Key",
            )

            # Wrong OTP code maps to E-MFA-CODE
            with self.assertRaises(CodedIdentityError) as wrong_ctx:
                svc.verify_pqc_enrollment_channel(session, "email", "000000")
            self.assertEqual("E-MFA-CODE", wrong_ctx.exception.code)

            # Completing enrollment before both channels are verified maps to E-MFA-CODE
            email_otp = self.notifier.latest_code_for("otp.edge@example.test")
            partial = svc.verify_pqc_enrollment_channel(session, "email", email_otp)
            with self.assertRaises(CodedIdentityError) as partial_ctx:
                svc.complete_pqc_authenticator_enrollment(partial)
            self.assertEqual("E-MFA-CODE", partial_ctx.exception.code)

            # Advancing clock past 300s TTL expires remaining phone OTP challenge
            self.clock.advance(301)
            phone_otp = self.notifier.latest_code_for("+351912345680")
            with self.assertRaises(CodedIdentityError) as exp_ctx:
                svc.verify_pqc_enrollment_channel(partial, "phone", phone_otp)
            self.assertEqual("E-MFA-CODE", exp_ctx.exception.code)

    def test_totp_pqc_enrollment_and_direct_bridge_context_manager(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/v1/users":
                return httpx.Response(200, json={"id": "00u_totp_user", "status": "ACTIVE"})
            return httpx.Response(200, json={"id": "fct_totp_1", "status": "ACTIVE"})

        audit = IdentityAuditLogger(b"\x02" * 32)
        with AegisOktaBridge(
            config=self._config(),
            audit=audit,
            notifier=self.notifier,
            transport=httpx.MockTransport(handler),
            clock=lambda: int(self.clock()),
        ) as bridge:
            user = bridge.provision_user(
                email="totp.user@example.test",
                phone="+351912345681",
                first_name="Totp",
                last_name="User",
            )
            session = bridge.initiate_dual_enrollment(
                user=user,
                authenticator_type=AuthenticatorType.TOTP,
                authenticator_label="Authenticator App",
            )
            e_otp = self.notifier.latest_code_for("totp.user@example.test")
            p_otp = self.notifier.latest_code_for("+351912345681")
            session = bridge.verify_enrollment_channel(session=session, channel="email", otp_code=e_otp)
            session = bridge.verify_enrollment_channel(session=session, channel="phone", otp_code=p_otp)
            linked = bridge.complete_dual_enrollment(session=session)
            self.assertEqual("fct_totp_1", linked.factor_id)
            self.assertTrue(audit.verify())


    def test_invalid_and_expired_pqc_enrollment_otps_fail_closed(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"id": "00u_otp_expiry_user", "status": "ACTIVE"})

        with IdentityService(
            IdentityPolicy(),
            _FakeGeo(),
            notifier=self.notifier,
            now=self.clock,
            okta_config=self._config(),
            okta_transport=httpx.MockTransport(handler),
        ) as svc:
            user_id = svc.register(
                email="otp.edge@example.test",
                phone="+351912345680",
                password="Synthetic-Passw0rd!",
                default_mfa="email",
                methods={"email", "phone"},
            )
            session = svc.initiate_pqc_authenticator_enrollment(
                user_id=user_id,
                authenticator_type=AuthenticatorType.WEBAUTHN,
                authenticator_label="Backup Key",
            )

            with self.assertRaises(CodedIdentityError) as wrong_ctx:
                svc.verify_pqc_enrollment_channel(session, "email", "000000")
            self.assertEqual("E-MFA-CODE", wrong_ctx.exception.code)

            email_otp = self.notifier.latest_code_for("otp.edge@example.test")
            partial = svc.verify_pqc_enrollment_channel(session, "email", email_otp)

            self.clock.advance(301)
            phone_otp = self.notifier.latest_code_for("+351912345680")
            with self.assertRaises(CodedIdentityError) as exp_ctx:
                svc.verify_pqc_enrollment_channel(partial, "phone", phone_otp)
            self.assertEqual("E-MFA-CODE", exp_ctx.exception.code)

    def test_incomplete_dual_channel_enrollment_rejected(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"id": "00u_partial_user", "status": "ACTIVE"})

        with IdentityService(
            IdentityPolicy(),
            _FakeGeo(),
            notifier=self.notifier,
            now=self.clock,
            okta_config=self._config(),
            okta_transport=httpx.MockTransport(handler),
        ) as svc:
            user_id = svc.register(
                email="partial.user@example.test",
                phone="+351912345682",
                password="Synthetic-Passw0rd!",
                default_mfa="email",
                methods={"email", "phone"},
            )
            session = svc.initiate_pqc_authenticator_enrollment(
                user_id=user_id,
                authenticator_type=AuthenticatorType.WEBAUTHN,
                authenticator_label="Single Channel Key",
            )
            email_otp = self.notifier.latest_code_for("partial.user@example.test")
            partial = svc.verify_pqc_enrollment_channel(session, "email", email_otp)

            with self.assertRaises(CodedIdentityError) as partial_ctx:
                svc.complete_pqc_authenticator_enrollment(partial)
            self.assertEqual("E-MFA-CODE", partial_ctx.exception.code)

    def test_totp_pqc_enrollment_and_direct_bridge_context_manager(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/v1/users":
                return httpx.Response(200, json={"id": "00u_totp_user", "status": "ACTIVE"})
            return httpx.Response(200, json={"id": "fct_totp_1", "status": "ACTIVE"})

        audit = IdentityAuditLogger(b"\x02" * 32)
        with AegisOktaBridge(
            config=self._config(),
            audit=audit,
            notifier=self.notifier,
            transport=httpx.MockTransport(handler),
            clock=lambda: int(self.clock()),
        ) as bridge:
            user = bridge.provision_user(
                email="totp.user@example.test",
                phone="+351912345681",
                first_name="Totp",
                last_name="User",
            )
            session = bridge.initiate_dual_enrollment(
                user=user,
                authenticator_type=AuthenticatorType.TOTP,
                authenticator_label="Authenticator App",
            )
            e_otp = self.notifier.latest_code_for("totp.user@example.test")
            p_otp = self.notifier.latest_code_for("+351912345681")
            session = bridge.verify_enrollment_channel(session=session, channel="email", otp_code=e_otp)
            session = bridge.verify_enrollment_channel(session=session, channel="phone", otp_code=p_otp)
            linked = bridge.complete_dual_enrollment(session=session)
            self.assertEqual("fct_totp_1", linked.factor_id)
            self.assertTrue(audit.verify())


    def test_invalid_and_expired_pqc_enrollment_otps_fail_closed(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"id": "00u_otp_expiry_user", "status": "ACTIVE"})

        with IdentityService(
            IdentityPolicy(),
            _FakeGeo(),
            notifier=self.notifier,
            now=self.clock,
            okta_config=self._config(),
            okta_transport=httpx.MockTransport(handler),
        ) as svc:
            user_id = svc.register(
                email="otp.edge@example.test",
                phone="+351912345680",
                password="Synthetic-Passw0rd!",
                default_mfa="email",
                methods={"email", "phone"},
            )
            session = svc.initiate_pqc_authenticator_enrollment(
                user_id=user_id,
                authenticator_type=AuthenticatorType.WEBAUTHN,
                authenticator_label="Backup Key",
            )

            with self.assertRaises(CodedIdentityError) as wrong_ctx:
                svc.verify_pqc_enrollment_channel(session, "email", "000000")
            self.assertEqual("E-MFA-CODE", wrong_ctx.exception.code)

            email_otp = self.notifier.latest_code_for("otp.edge@example.test")
            partial = svc.verify_pqc_enrollment_channel(session, "email", email_otp)

            self.clock.advance(301)
            phone_otp = self.notifier.latest_code_for("+351912345680")
            with self.assertRaises(CodedIdentityError) as exp_ctx:
                svc.verify_pqc_enrollment_channel(partial, "phone", phone_otp)
            self.assertEqual("E-MFA-CODE", exp_ctx.exception.code)

    def test_incomplete_dual_channel_enrollment_rejected(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"id": "00u_partial_user", "status": "ACTIVE"})

        with IdentityService(
            IdentityPolicy(),
            _FakeGeo(),
            notifier=self.notifier,
            now=self.clock,
            okta_config=self._config(),
            okta_transport=httpx.MockTransport(handler),
        ) as svc:
            user_id = svc.register(
                email="partial.user@example.test",
                phone="+351912345682",
                password="Synthetic-Passw0rd!",
                default_mfa="email",
                methods={"email", "phone"},
            )
            session = svc.initiate_pqc_authenticator_enrollment(
                user_id=user_id,
                authenticator_type=AuthenticatorType.WEBAUTHN,
                authenticator_label="Single Channel Key",
            )
            email_otp = self.notifier.latest_code_for("partial.user@example.test")
            partial = svc.verify_pqc_enrollment_channel(session, "email", email_otp)

            with self.assertRaises(CodedIdentityError) as partial_ctx:
                svc.complete_pqc_authenticator_enrollment(partial)
            self.assertEqual("E-MFA-CODE", partial_ctx.exception.code)

    def test_totp_pqc_enrollment_and_direct_bridge_context_manager(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/v1/users":
                return httpx.Response(200, json={"id": "00u_totp_user", "status": "ACTIVE"})
            return httpx.Response(200, json={"id": "fct_totp_1", "status": "ACTIVE"})

        audit = IdentityAuditLogger(b"\x02" * 32)
        with AegisOktaBridge(
            config=self._config(),
            audit=audit,
            notifier=self.notifier,
            transport=httpx.MockTransport(handler),
            clock=lambda: int(self.clock()),
        ) as bridge:
            user = bridge.provision_user(
                email="totp.user@example.test",
                phone="+351912345681",
                first_name="Totp",
                last_name="User",
            )
            session = bridge.initiate_dual_enrollment(
                user=user,
                authenticator_type=AuthenticatorType.TOTP,
                authenticator_label="Authenticator App",
            )
            e_otp = self.notifier.latest_code_for("totp.user@example.test")
            p_otp = self.notifier.latest_code_for("+351912345681")
            session = bridge.verify_enrollment_channel(session=session, channel="email", otp_code=e_otp)
            session = bridge.verify_enrollment_channel(session=session, channel="phone", otp_code=p_otp)
            linked = bridge.complete_dual_enrollment(session=session)
            self.assertEqual("fct_totp_1", linked.factor_id)
            self.assertTrue(audit.verify())

if __name__ == "__main__":
    unittest.main()
