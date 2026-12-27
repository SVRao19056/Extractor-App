# Identity and MFA security design

## Scope

This capability is separate from the bank-statement ETL identity. It provides registration,
MFA, IP-derived profile risk, account lockout, security sessions, sensitive-operation proofs,
notifications, and a separate tamper-evident identity audit chain.

## Registration and sign-in

- Passwords use Argon2id.
- MFA supports email, SMS/text, and a TOTP authenticator application.
- Email and phone routing values are encrypted at rest and have HMAC lookup indexes.
- TOTP enrollment secrets are encrypted at rest.
- MFA secrets, passwords, recovery codes, and OTPs must not be written to identity audit records.
- Account lockout defaults to three failed attempts and is configurable.
- Lockout notification is sent through registered MFA infrastructure; unlock requires a registered MFA method.

City, region, and country are derived server-side from the source IP by a reviewed geolocation
provider. They are read-only inferences shown to the user for confirmation. The user may confirm
or report the inference inaccurate, but may not edit it. IP geolocation is approximate and must
be treated only as a risk signal. Raw IP and provider payload retention is short-lived and
configurable.

## Sessions and re-authentication

A sign-in security session has a configurable lifetime no greater than 300 seconds. Ordinary
activity does not extend that lifetime. Successful re-authentication revokes the current session
and creates a replacement session with a fresh bounded lifetime.

The initial sensitive-operation set is configured in `IdentityPolicy.sensitive_operations`:

- MFA method changes
- Email/phone/contact changes
- Password changes
- Password/recovery changes
- Account lock/unlock and recovery-setting changes
- Authenticator-app changes
- Recovery-code generation/replacement
- Account deletion

An attempt to perform any configured sensitive operation requires credential and MFA
re-authentication even when the current session is unexpired. Success revokes the prior general
session, issues a replacement general session, and issues a short-lived operation proof bound to
the user, operation, target, and replacement session. The proof is replay-protected, is invalid
outside its scope, and is consumed or invalidated after use and security-state changes.

## Audit and failures

Identity audit events are maintained in a separate tamper-evident HMAC chain from the extraction
application audit chain. Events record policy decisions and opaque identifiers; they must not
contain credentials, OTPs, MFA secrets, raw IP addresses, or plaintext contact details.
Registered users are notified through MFA infrastructure when failures or lockout events occur.

## Critical implementation constraints

- Argon2id is preferred for password storage. A release deployment must reject startup if the
  Argon2 implementation is unavailable or policy parameters are below approved minimums.
- MFA secrets and contact values require encryption at rest with keys in an approved secrets
  manager. HMAC lookup keys must be separate from encryption keys where the threat model allows.
- Session and proof identifiers are server-random and should be stored in Secure, HttpOnly,
  SameSite cookies or an equivalently protected transport for a browser deployment.
- CSRF, CORS, CSP, TLS, secure headers, enumeration resistance, provider callback
  authentication, OTP replay prevention, and rate limits are required release controls.
- This repository implementation is an in-memory testable reference and is not production
  persistence. Production requires database migrations, transactional repository boundaries,
  durable replay/revocation state, provider adapters, and independent security review.

## Configurable defaults

| Policy | Default |
|---|---|
| Failed attempts | 3 |
| Security-session lifetime | 300 seconds, enforced maximum 300 |
| Operation proof lifetime | 120 seconds |
| Profile confirmation | required/low-confidence mismatch challenges MFA |
| Sensitive operations | initial set listed above |

## Error codes and retries

End-user messages are separated from internal details. Codes identify the UI, application,
MFA, geolocation, database, or audit segment while the catalog provides a safe general
description. Internal provider/database exception names may be recorded only in protected
diagnostics, never returned as end-user text.

Recoverable provider, geolocation, database, and audit failures are eligible for bounded,
configurable retries with exponential backoff and jitter. Authentication, lockout, MFA-code,
validation, policy-conflict, and proof-scope failures are not blindly retried because retrying
them could create lockout/account-abuse or replay risk. Provider and database failures should
default to three attempts, but security-sensitive operations must remain subject to independent
attempt limits and account lockout policy.

The catalog includes `E-UI-*`, `E-APP-*`, `E-MFA-*`, `E-GEO-*`, `E-DB-*`, and `E-AUDIT-*`
codes. See `bse.identity.errors.ERROR_CATALOG` for the complete development reference.

Sign-in codes are stored as keyed HMAC-SHA256 values. See the [security policy](security_policy.md).
