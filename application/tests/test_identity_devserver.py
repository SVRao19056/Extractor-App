import http.client
import os
import sys
import threading
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import bse.identity_devserver as devserver


class IdentityDevelopmentServerTests(unittest.TestCase):
    def setUp(self):
        devserver.SERVICE.users.clear()
        devserver.SERVICE.sessions.clear()
        devserver.SERVICE.challenges.clear()
        devserver.SERVICE.proofs.clear()
        self.server = devserver.DevHTTPServer(("127.0.0.1", 0), devserver.Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, method, path, fields=None):
        body = urlencode(fields or {}).encode("utf-8")
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        headers = (
            {"Content-Type": "application/x-www-form-urlencoded"} if fields is not None else {}
        )
        connection.request(method, path, body=body if fields is not None else None, headers=headers)
        response = connection.getresponse()
        content = response.read().decode("utf-8")
        status = response.status
        connection.close()
        return status, content

    # Verifies the loopback identity dev server handles GET /, POST /register, /confirm-profile and TOTP /signin.
    def test_registration_profile_confirmation_and_sign_in(self):
        status, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Register synthetic user", body)

        status, body = self.request(
            "POST",
            "/register",
            {
                "email": "dev@example.com",
                "phone": "+351000000000",
                "password": "Password!123",
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("Read-only IP-derived profile", body)
        self.assertIn("Registration succeeded.", body)

        status, body = self.request("POST", "/confirm-profile")
        self.assertEqual(status, 200)
        self.assertIn("Profile confirmation succeeded.", body)

        status, signin = self.request("GET", "/signin")
        self.assertEqual(status, 200)
        self.assertIn("Sign in", signin)

        secret = devserver.SERVICE.users[self.server.current_user].totp_encrypted
        self.assertIsNotNone(secret)
        plaintext = devserver.SERVICE.master_key
        from bse.identity.crypto import decrypt_text

        totp_secret = decrypt_text(secret, plaintext)
        code = devserver.totp_code(totp_secret)

        status, body = self.request(
            "POST",
            "/signin",
            {
                "email": "dev@example.com",
                "password": "Password!123",
                "code": code,
            },
        )
        self.assertEqual(status, 200)
        self.assertIn("Sign-in succeeded.", body)
        self.assertIsNotNone(self.server.current_session)

    # Verifies unknown GET/POST routes return 404/400 and duplicate registration returns HTTP 400.
    def test_unknown_routes_and_invalid_registration(self):
        status, body = self.request("GET", "/missing")
        self.assertEqual(status, 404)
        self.assertIn("Not found.", body)

        fields = {
            "email": "duplicate@example.com",
            "phone": "+351000000001",
            "password": "Password!123",
        }
        self.request("POST", "/register", fields)
        status, body = self.request("POST", "/register", fields)
        self.assertEqual(status, 400)
        self.assertIn("Registration failed:", body)

        status, body = self.request("POST", "/unknown")
        self.assertEqual(status, 400)
        self.assertIn("Bad request", body)

    # Verifies DevelopmentGeoProvider classifies loopback vs external IPs and main exits cleanly on KeyboardInterrupt.
    def test_development_geo_provider_and_main_keyboard_interrupt(self):
        provider = devserver.DevelopmentGeoProvider()
        loopback = provider.infer("127.0.0.1")
        external = provider.infer("198.51.100.2")
        self.assertEqual(loopback.city, "Local Development")
        self.assertFalse(loopback.is_proxy)
        self.assertEqual(external.city, "Unknown (development)")
        self.assertTrue(external.is_proxy)

        class FakeServer:
            def __init__(self, *_args):
                pass

            def serve_forever(self):
                raise KeyboardInterrupt

            def server_close(self):
                pass

        with (
            patch.object(devserver, "DevHTTPServer", FakeServer),
            patch.dict(os.environ, {"BSE_IDENTITY_DEV_PORT": "0"}),
        ):
            self.assertEqual(devserver.main(), 0)


if __name__ == "__main__":
    unittest.main()
