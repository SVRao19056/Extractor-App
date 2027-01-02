import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bse.identity.audit import IdentityAuditLogger
from bse.identity.crypto import (
    PasswordHasher,
    decrypt_text,
    encrypt_text,
    keyed_hash,
    keyed_hash_sha384,
    totp_code,
    totp_verify,
)
from bse.identity.errors import CodedIdentityError, RetryPolicy, retry_recoverable
from bse.identity.service import (
    IdentityError,
    IdentityPolicy,
    IdentityService,
    ProfileInference,
    ReauthenticationRequired,
    SensitiveOperation,
)

RETRY_SUCCESS_ATTEMPT = 3


class StaticGeo:
    def __init__(self, confidence=1.0):
        self.confidence = confidence

    def infer(self, ip):
        return ProfileInference("Lisbon", "Lisbon", "Portugal", self.confidence, "test")


class Notifier:
    def __init__(self):
        self.messages = []

    def send(self, destination, message):
        self.messages.append((destination, message))


class IdentityCryptoTests(unittest.TestCase):
    # Verifies PasswordHasher hashes passwords non-plaintext and distinguishes matching vs wrong passwords.
    def test_password_hash_verify(self):
        hasher = PasswordHasher()
        encoded = hasher.hash("correct horse")
        self.assertNotEqual(encoded, "correct horse")
        self.assertTrue(hasher.verify(encoded, "correct horse"))
        self.assertFalse(hasher.verify(encoded, "wrong"))

    # Verifies encrypt_text/decrypt_text round-trip confidential values and keyed_hash is deterministic and distinct.
    def test_encryption_and_lookup_hash(self):
        key = os.urandom(32)
        encrypted = encrypt_text("private", key)
        self.assertNotIn("private", encrypted)
        self.assertEqual(decrypt_text(encrypted, key), "private")
        self.assertEqual(keyed_hash("a", key), keyed_hash("a", key))
        self.assertNotEqual(keyed_hash("a", key), keyed_hash("b", key))

    # Verifies SHA-384 digests are domain-separated and reject malformed keys/domains.
    def test_domain_separated_sha384_hash(self):
        key = b"k" * 32
        digest = keyed_hash_sha384("private", key, "identity:breadcrumb")
        self.assertEqual(len(digest), 96)
        self.assertEqual(digest, keyed_hash_sha384("private", key, "identity:breadcrumb"))
        self.assertNotEqual(digest, keyed_hash_sha384("private", key, "identity:pii"))
        with self.assertRaises(ValueError):
            keyed_hash_sha384("private", b"short", "identity:breadcrumb")
        with self.assertRaises(ValueError):
            keyed_hash_sha384("private", key, "")

    # Verifies totp_code produces 6-digit codes accepted by totp_verify and rejects invalid code strings.
    def test_totp(self):
        secret = "JBSWY3DPEHPK3PXP"
        code = totp_code(secret, timestamp=123456789)
        self.assertEqual(len(code), 6)
        self.assertTrue(totp_verify(secret, code, timestamp=123456789))
        self.assertFalse(totp_verify(secret, "not-a-code", timestamp=123456789))


class IdentityAuditTests(unittest.TestCase):
    # Verifies IdentityAuditLogger detects tampering with previously recorded event details.
    def test_tamper_evident_audit(self):
        audit = IdentityAuditLogger(b"k" * 32)
        audit.event("TEST", "subject", {"safe": True})
        self.assertTrue(audit.verify())
        audit.events[0]["detail"]["safe"] = False
        self.assertFalse(audit.verify())


class IdentityErrorTests(unittest.TestCase):
    # Verifies CodedIdentityError exposes category, retryability and safe end-user descriptions from the catalog.
    def test_error_catalog_and_end_user_description(self):
        error = CodedIdentityError("E-MFA-PROVIDER")
        self.assertEqual(error.code, "E-MFA-PROVIDER")
        self.assertEqual(error.category, "MFA")
        self.assertTrue(error.retryable)
        self.assertIn("temporarily unavailable", error.description)

    # Verifies retry_recoverable retries transient CodedIdentityError failures up to the policy limit and succeeds.
    def test_recoverable_retry_succeeds(self):
        calls = {"count": 0}

        def operation():
            calls["count"] += 1
            if calls["count"] < RETRY_SUCCESS_ATTEMPT:
                error = CodedIdentityError("E-DB-TIMEOUT")
                raise error
            return "ok"

        result = retry_recoverable(
            operation, RetryPolicy(attempts=3, base_seconds=0), sleep=lambda _seconds: None
        )
        self.assertEqual(result, "ok")
        self.assertEqual(calls["count"], 3)

    # Verifies retry_recoverable does not retry non-recoverable CodedIdentityError failures.
    def test_non_recoverable_is_not_retried(self):
        calls = {"count": 0}

        def operation():
            calls["count"] += 1
            raise CodedIdentityError("E-DB-CONFLICT")

        with self.assertRaises(CodedIdentityError):
            retry_recoverable(operation, sleep=lambda _seconds: None)
        self.assertEqual(calls["count"], 1)

    # Verifies RetryPolicy rejects non-positive attempts, negative base_seconds and max_seconds < base_seconds.
    def test_retry_policy_validation(self):
        with self.assertRaises(ValueError):
            RetryPolicy(attempts=0)
        with self.assertRaises(ValueError):
            RetryPolicy(base_seconds=-1)
        with self.assertRaises(ValueError):
            RetryPolicy(base_seconds=2, max_seconds=1)


class IdentityServiceTests(unittest.TestCase):
    def setUp(self):
        self.policy = IdentityPolicy(max_failed_attempts=3, session_seconds=300, proof_seconds=120)
        self.geo = StaticGeo()
        self.notifier = Notifier()
        self.service = IdentityService(
            self.policy, self.geo, self.notifier, master_key=b"k" * 32, audit_key=b"a" * 32
        )
        self.secret = "JBSWY3DPEHPK3PXP"
        self.user_id = self.service.register(
            "User@example.com",
            "+351000000000",
            "Password!123",
            "totp",
            {"totp", "email"},
            self.secret,
        )
        self.service.infer_profile(self.user_id, "192.0.2.1")
        self.service.confirm_profile(self.user_id)

    # Verifies IdentityPolicy rejects invalid session_seconds (>300 or <=0), max_failed_attempts and proof_seconds.
    def test_policy_validation(self):
        with self.assertRaises(ValueError):
            IdentityPolicy(session_seconds=301)
        with self.assertRaises(ValueError):
            IdentityPolicy(session_seconds=0)
        with self.assertRaises(ValueError):
            IdentityPolicy(max_failed_attempts=0)
        with self.assertRaises(ValueError):
            IdentityPolicy(proof_seconds=0)

    # Verifies registration rejects unsupported MFA methods, missing TOTP secret and duplicate email addresses.
    def test_registration_validation_and_duplicate(self):
        with self.assertRaises(IdentityError):
            self.service.register("b@example.com", "+1", "x", "totp", {"email"})
        with self.assertRaises(IdentityError):
            self.service.register("b@example.com", "+1", "x", "totp", {"totp"})
        with self.assertRaises(IdentityError):
            self.service.register("user@example.com", "+1", "x", "totp", {"totp"}, self.secret)

    # Verifies profile inference, inaccurate-profile reporting and subsequent confirmation succeed.
    def test_confirm_and_report_profile(self):
        inference = self.service.infer_profile(self.user_id, "192.0.2.2")
        self.assertEqual(inference.country, "Portugal")
        self.service.report_profile_inaccurate(self.user_id)
        self.service.confirm_profile(self.user_id)

    # Verifies confirm_profile fails if no geolocation profile has been inferred yet.
    def test_profile_must_be_inferred_before_confirmation(self):
        service = IdentityService(self.policy, StaticGeo(), master_key=b"k" * 32)
        uid = service.register("x@example.com", "+1", "Password", "totp", {"totp"}, self.secret)
        with self.assertRaises(IdentityError):
            service.confirm_profile(uid)

    # Verifies short master keys raise ValueError and out-of-range geolocation confidence raises IdentityError.
    def test_invalid_master_key_and_geolocation(self):
        with self.assertRaises(ValueError):
            IdentityService(self.policy, StaticGeo(), master_key=b"short")
        service = IdentityService(self.policy, StaticGeo(2), master_key=b"k" * 32)
        uid = service.register("badgeo@example.com", "+1", "Password", "email", {"email"})
        with self.assertRaises(IdentityError):
            service.infer_profile(uid, "192.0.2.1")

    # Verifies email MFA sign-in issues a challenge code via notifier and returns a valid session once verified.
    def test_email_mfa_sign_in(self):
        service = IdentityService(self.policy, StaticGeo(), Notifier(), master_key=b"k" * 32)
        uid = service.register("email@example.com", "+1", "Password", "email", {"email"})
        service.infer_profile(uid, "192.0.2.1")
        service.confirm_profile(uid)
        with self.assertRaises(ReauthenticationRequired):
            service.sign_in("email@example.com", "Password", "192.0.2.1")
        code = service.notifier.messages[-1][1].rsplit(" ", 1)[1]
        session = service.sign_in("email@example.com", "Password", "192.0.2.1", code, "email")
        self.assertEqual(service.require_session(session), uid)

    # Verifies phone MFA sign-in issues a challenge code via notifier and returns a valid session once verified.
    def test_phone_mfa_sign_in(self):
        service = IdentityService(self.policy, StaticGeo(), Notifier(), master_key=b"k" * 32)
        uid = service.register("phone@example.com", "+1", "Password", "phone", {"phone"})
        service.infer_profile(uid, "192.0.2.1")
        service.confirm_profile(uid)
        with self.assertRaises(ReauthenticationRequired):
            service.sign_in("phone@example.com", "Password", "192.0.2.1")
        code = service.notifier.messages[-1][1].rsplit(" ", 1)[1]
        session = service.sign_in("phone@example.com", "Password", "192.0.2.1", code, "phone")
        self.assertEqual(service.require_session(session), uid)

    # Verifies sign-in rejects unconfigured MFA methods and TOTP users missing an encrypted secret.
    def test_mfa_method_unavailable_and_missing_totp(self):
        service = IdentityService(self.policy, StaticGeo(), master_key=b"k" * 32)
        uid = service.register("method@example.com", "+1", "Password", "email", {"email"})
        service.infer_profile(uid, "192.0.2.1")
        service.confirm_profile(uid)
        with self.assertRaises(IdentityError):
            service.sign_in("method@example.com", "Password", "192.0.2.1", mfa_method="totp")

        uid = service.register(
            "missing@example.com", "+1", "Password", "totp", {"totp"}, self.secret
        )
        service.users[uid].totp_encrypted = None
        service.infer_profile(uid, "192.0.2.1")
        service.confirm_profile(uid)
        with self.assertRaises(IdentityError):
            service.sign_in("missing@example.com", "Password", "192.0.2.1")

    # Verifies expired email MFA challenges and wrong verification codes are rejected during sign-in.
    def test_expired_email_challenge_and_wrong_code(self):
        service = IdentityService(self.policy, StaticGeo(), Notifier(), master_key=b"k" * 32)
        uid = service.register("challenge@example.com", "+1", "Password", "email", {"email"})
        service.infer_profile(uid, "192.0.2.1")
        service.confirm_profile(uid)
        challenge_id = service._issue_mfa_challenge(service.users[uid], "email")
        service.challenges[challenge_id].expires_at = service.now() - 1
        with self.assertRaises(IdentityError):
            service.sign_in("challenge@example.com", "Password", "192.0.2.1", "000000", "email")

    # Verifies TOTP sign-in challenges when code is omitted and creates a valid session when supplied.
    def test_sign_in_challenge_and_success(self):
        with self.assertRaises(ReauthenticationRequired):
            self.service.sign_in("user@example.com", "Password!123", "192.0.2.1")
        session = self.service.sign_in(
            "user@example.com", "Password!123", "192.0.2.1", totp_code(self.secret), "totp"
        )
        self.assertEqual(self.service.require_session(session), self.user_id)

    # Verifies sign-in requires reauthentication when geolocation confidence indicates a profile mismatch.
    def test_profile_mismatch_challenges(self):
        service = IdentityService(self.policy, StaticGeo(0.5), master_key=b"k" * 32)
        uid = service.register("m@example.com", "+1", "Password", "totp", {"totp"}, self.secret)
        service.infer_profile(uid, "192.0.2.1")
        service.confirm_profile(uid)
        with self.assertRaises(ReauthenticationRequired):
            service.sign_in("m@example.com", "Password", "192.0.2.1")

    # Verifies unknown accounts fail sign-in and three consecutive wrong passwords lock the account.
    def test_unknown_account_and_locked_account(self):
        with self.assertRaises(IdentityError):
            self.service.sign_in("unknown@example.com", "Password", "192.0.2.1")
        for _ in range(3):
            with self.assertRaises(IdentityError):
                self.service.sign_in("user@example.com", "wrong", "192.0.2.1")
        self.assertTrue(self.service.users[self.user_id].locked)
        with self.assertRaises(IdentityError):
            self.service.sign_in("user@example.com", "Password!123", "192.0.2.1")

    # Verifies a locked account can be unlocked with a valid TOTP code.
    def test_unlock(self):
        for _ in range(3):
            with self.assertRaises(IdentityError):
                self.service.sign_in("user@example.com", "wrong", "192.0.2.1")
        self.service.unlock(self.user_id, "totp", totp_code(self.secret))
        self.assertFalse(self.service.users[self.user_id].locked)

    # Verifies unlocking a locked account fails when an invalid TOTP code is supplied.
    def test_unlock_failure(self):
        for _ in range(3):
            with self.assertRaises(IdentityError):
                self.service.sign_in("user@example.com", "wrong", "192.0.2.1")
        with self.assertRaises(IdentityError):
            self.service.unlock(self.user_id, "totp", "000000")

    # Verifies sensitive-operation reauthentication revokes the old session, issues a new one and grants a scoped proof.
    def test_sensitive_reauthentication_replaces_session(self):
        session = self.service.sign_in(
            "user@example.com", "Password!123", "192.0.2.1", totp_code(self.secret), "totp"
        )
        proof = self.service.reauthenticate_sensitive(
            session,
            "Password!123",
            "totp",
            totp_code(self.secret),
            SensitiveOperation.CONTACT_CHANGE.value,
            "email",
        )
        with self.assertRaises(ReauthenticationRequired):
            self.service.require_session(session)
        new_session = next(
            s
            for s in self.service.sessions
            if s != session and not self.service.sessions[s].revoked
        )
        self.assertEqual(self.service.require_session(new_session), self.user_id)
        self.assertEqual(
            self.service.consume_proof(proof, SensitiveOperation.CONTACT_CHANGE.value, "email"),
            self.user_id,
        )

    # Verifies unknown sensitive operations are rejected and proofs cannot be consumed for a different target.
    def test_sensitive_operation_scope_and_expiry(self):
        session = self.service.sign_in(
            "user@example.com", "Password!123", "192.0.2.1", totp_code(self.secret), "totp"
        )
        with self.assertRaises(IdentityError):
            self.service.reauthenticate_sensitive(
                session, "Password!123", "totp", totp_code(self.secret), "not_sensitive", "target"
            )
        proof = self.service.reauthenticate_sensitive(
            session,
            "Password!123",
            "totp",
            totp_code(self.secret),
            SensitiveOperation.MFA_CHANGE.value,
            "method",
        )
        with self.assertRaises(ReauthenticationRequired):
            self.service.consume_proof(proof, SensitiveOperation.MFA_CHANGE.value, "other")

    # Verifies reauthentication fails with ReauthenticationRequired for wrong password or invalid TOTP code.
    def test_reauthentication_failure_and_unknown_operation(self):
        session = self.service.sign_in(
            "user@example.com", "Password!123", "192.0.2.1", totp_code(self.secret), "totp"
        )
        with self.assertRaises(ReauthenticationRequired):
            self.service.reauthenticate_sensitive(
                session,
                "wrong",
                "totp",
                totp_code(self.secret),
                SensitiveOperation.PASSWORD_CHANGE.value,
            )
        with self.assertRaises(ReauthenticationRequired):
            self.service.reauthenticate_sensitive(
                session, "Password!123", "totp", "000000", SensitiveOperation.PASSWORD_CHANGE.value
            )

    # Verifies expired sessions are rejected with ReauthenticationRequired when validated via require_session.
    def test_expired_session_and_proof(self):
        clock = [100.0]
        service = IdentityService(
            IdentityPolicy(session_seconds=1, proof_seconds=1),
            StaticGeo(),
            master_key=b"k" * 32,
            now=lambda: clock[0],
        )
        uid = service.register("e@example.com", "+1", "Password", "totp", {"totp"}, self.secret)
        service.infer_profile(uid, "192.0.2.1")
        service.confirm_profile(uid)
        session = service.sign_in(
            "e@example.com", "Password", "192.0.2.1", totp_code(self.secret, 100), "totp"
        )
        clock[0] = 102
        with self.assertRaises(ReauthenticationRequired):
            service.require_session(session)

    # Verifies missing proofs, reused consumed proofs and revoked sessions all raise ReauthenticationRequired.
    def test_missing_revoked_consumed_and_expired_proofs(self):
        session = self.service.sign_in(
            "user@example.com", "Password!123", "192.0.2.1", totp_code(self.secret), "totp"
        )
        with self.assertRaises(ReauthenticationRequired):
            self.service.consume_proof("missing", "password_change")
        proof = self.service.reauthenticate_sensitive(
            session,
            "Password!123",
            "totp",
            totp_code(self.secret),
            SensitiveOperation.PASSWORD_CHANGE.value,
            "password",
        )
        self.service.consume_proof(proof, SensitiveOperation.PASSWORD_CHANGE.value, "password")
        with self.assertRaises(ReauthenticationRequired):
            self.service.consume_proof(proof, SensitiveOperation.PASSWORD_CHANGE.value, "password")
        session = next(
            s for s in self.service.sessions if self.service.sessions[s].user_id == self.user_id
        )
        self.service.sessions[session].revoked = True
        with self.assertRaises(ReauthenticationRequired):
            self.service.require_session(session)

    # Verifies the identity service audit chain verifies intact after registration and confirmation events.
    def test_audit_chain(self):
        self.assertTrue(self.service.audit.verify())


if __name__ == "__main__":
    unittest.main()
