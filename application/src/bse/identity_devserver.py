from __future__ import annotations

import os
import secrets
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

from bse.identity.crypto import totp_code
from bse.identity.service import (
    IdentityPolicy,
    IdentityService,
    ProfileInference,
    ReauthenticationRequired,
)


class DevelopmentGeoProvider:
    def infer(self, ip: str) -> ProfileInference:
        if ip in ("127.0.0.1", "::1", "localhost"):
            city = "Local Development"
            region = "Local"
            country = "Local"
        else:
            city = "Unknown (development)"
            region = "Unknown"
            country = "Unknown"
        return ProfileInference(
            city, region, country, 1.0, "development-loopback", ip not in ("127.0.0.1", "::1")
        )


SERVICE = IdentityService(
    IdentityPolicy(),
    DevelopmentGeoProvider(),
    master_key=os.environ.get("BSE_IDENTITY_DEV_KEY", "").encode("ascii").ljust(32, b"x")[:32]
    if os.environ.get("BSE_IDENTITY_DEV_KEY")
    else os.urandom(32),
)


def page(body: str, status: str = "") -> bytes:
    status_html = f'<p class="status">{escape(status)}</p>' if status else ""
    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; form-action 'self';">
<title>Identity development test</title>
<style>body{{font-family:sans-serif;max-width:780px;margin:2rem auto;padding:0 1rem}}
fieldset{{margin:1rem 0}}label{{display:block;margin:.5rem 0}}input{{width:24rem;max-width:100%}}
.status{{padding:.75rem;background:#eef}}pre{{white-space:pre-wrap}}</style></head>
<body><h1>Identity development test</h1>
<p><strong>Temporary loopback-only UI:</strong> in-memory users, synthetic geolocation, and no production providers.</p>
{status_html}{body}</body></html>"""
    return html.encode("utf-8")


def registration_form(status: str = "") -> bytes:
    return page(
        """
<fieldset><legend>Register synthetic user</legend>
<form method="post" action="/register">
<label>Email <input name="email" type="email" required></label>
<label>Phone <input name="phone" type="tel" required></label>
<label>Password <input name="password" type="password" minlength="12" required></label>
<input type="hidden" name="default_mfa" value="totp">
<button type="submit">Register with TOTP</button>
</form></fieldset>
<p>After registration, confirm the read-only IP-derived profile, then sign in.</p>
""",
        status,
    )


def base32_secret() -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
    return "".join(secrets.choice(alphabet) for _ in range(32))


class DevHTTPServer(ThreadingHTTPServer):
    """HTTP server holding ephemeral dev session state bound to the server lifecycle."""

    def __init__(
        self, server_address: tuple[str, int], handler_class: type[BaseHTTPRequestHandler]
    ) -> None:
        super().__init__(server_address, handler_class)
        self.current_user: str | None = None
        self.current_profile: ProfileInference | None = None
        self.current_session: str | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = "BseIdentityDev/1"

    def log_message(self, format: str, *args) -> None:
        return

    def send_html(self, content: bytes, status: HTTPStatus = HTTPStatus.OK) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        if self.path not in ("/", "/signin"):
            self.send_html(page("<p>Not found.</p>", "404"), HTTPStatus.NOT_FOUND)
            return
        if self.path == "/signin":
            self.send_html(
                page("""
<fieldset><legend>Sign in</legend>
<form method="post" action="/signin">
<label>Email <input name="email" type="email" required></label>
<label>Password <input name="password" type="password" required></label>
<label>TOTP code <input name="code" inputmode="numeric" pattern="[0-9]{6}" required></label>
<button type="submit">Sign in</button>
</form></fieldset>
""")
            )
            return
        self.send_html(registration_form())

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        fields = parse_qs(self.rfile.read(length).decode("utf-8"), keep_blank_values=True)

        def value(name):
            return fields.get(name, [""])[0]

        if self.path == "/register":
            try:
                secret = base32_secret()
                user = SERVICE.register(
                    value("email"),
                    value("phone"),
                    value("password"),
                    "totp",
                    {"totp"},
                    secret,
                )
                profile = SERVICE.infer_profile(user, "127.0.0.1")
                self.server.current_user = user
                self.server.current_profile = profile
                body = f"""
<fieldset><legend>Read-only IP-derived profile</legend>
<dl><dt>City</dt><dd>{escape(profile.city)}</dd>
<dt>Region</dt><dd>{escape(profile.region)}</dd>
<dt>Country</dt><dd>{escape(profile.country)}</dd>
<dt>Provider/confidence</dt><dd>{escape(profile.provider)} / {profile.confidence:.2f}</dd></dl>
<form method="post" action="/confirm-profile"><button type="submit">Confirm profile</button></form></fieldset>
<fieldset><legend>Development TOTP secret</legend>
<p>Development only; enter this in an authenticator app for testing.</p><pre>{escape(secret)}</pre>
<p>Current test code: {escape(totp_code(secret))}</p></fieldset>
"""
                self.send_html(page(body, "Registration succeeded."))
            except Exception as exc:
                self.send_html(
                    registration_form(f"Registration failed: {escape(str(exc))}"),
                    HTTPStatus.BAD_REQUEST,
                )
            return

        current_user = getattr(self.server, "current_user", None)

        if self.path == "/confirm-profile" and current_user:
            SERVICE.confirm_profile(current_user)
            self.send_html(
                page(
                    """
<p>Profile confirmed.</p><p><a href="/signin">Continue to sign in</a></p>
""",
                    "Profile confirmation succeeded.",
                )
            )
            return

        if self.path == "/signin" and current_user:
            try:
                session = SERVICE.sign_in(
                    value("email"),
                    value("password"),
                    "127.0.0.1",
                    value("code"),
                    "totp",
                )
                self.server.current_session = session
                body = "<p>Authenticated.</p><p><a href='/'>Register another synthetic user</a></p>"
                self.send_html(page(body, "Sign-in succeeded."))
            except ReauthenticationRequired as exc:
                self.send_html(
                    page(
                        '<p><a href="/signin">Try sign-in again</a></p>',
                        f"Additional verification required: {exc.description}",
                    ),
                    HTTPStatus.UNAUTHORIZED,
                )
            except Exception as exc:
                self.send_html(
                    page(
                        '<p><a href="/signin">Try sign-in again</a></p>',
                        f"Sign-in failed: {escape(str(exc))}",
                    ),
                    HTTPStatus.UNAUTHORIZED,
                )
            return

        self.send_html(
            page("<p>No registered development user or unknown action.</p>", "Bad request"),
            HTTPStatus.BAD_REQUEST,
        )


def main() -> int:
    host = "127.0.0.1"
    port = int(os.environ.get("BSE_IDENTITY_DEV_PORT", "8765"))
    server = DevHTTPServer((host, port), Handler)
    print(f"Identity development UI: http://{host}:{port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
