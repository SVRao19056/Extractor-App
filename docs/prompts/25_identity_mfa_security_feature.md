# P-025: Identity and MFA security feature

Requested implementation of a user-registration feature with email, phone/SMS, and authenticator-app MFA;
IP-derived city, region, and country shown as read-only inferred profile data for confirmation;
configurable MFA preferences and sign-in challenges; sensitive-data protection; bounded security sessions;
configurable failure limits and lockout/unlock through registered MFA; separate audit trails; registered-user
failure notifications; a development test UI; and at least 95% identity unit-test coverage.

Approved policy decisions:

- City, region, and country are IP-derived, read-only inferences that the user may confirm or report inaccurate.
- A 300-second security session is not absolute; reauthentication replaces the current session.
- Reauthentication of a sensitive operation issues an operation-scoped proof.
- MFA/contact changes, password/recovery changes, account lock/recovery changes, authenticator changes,
  recovery-code changes, and account deletion require reauthentication even when the general session is active.
- The initial failed-attempt default is three.
