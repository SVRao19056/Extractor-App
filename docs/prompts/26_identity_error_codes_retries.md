# P-026: Identity error codes and recoverable retries

Add error message codes for UI, application, database, MFA, geolocation, and audit segments,
with general end-user descriptions that do not expose internal details or sensitive values.

Add configurable, bounded retries for failures that are recoverable, such as provider,
database, geolocation, and audit availability failures. Do not blindly retry authentication,
validation, lockout, MFA-code, policy-conflict, or proof-scope failures.
