# Fix Report: Part 3 Offline Network and AI-Hacking Defenses (`P-082`)

## Traceability

- Prompt: [P-082](../prompts/82_offline_network_policy_ai_hardening.md)
- Audit chain: audit entry 225
- Database migration: No
- PR title: `[P-082] Add offline network and AI-hacking hardening`

## Implemented in this stage

- Added a fail-closed `NetworkGuard` that denies outbound hosts unless explicitly allow-listed.
- Added deterministic loopback authorization only when explicitly enabled.
- Added lifecycle-managed `UpdateChecker` with TLS verification, finite timeout, redirect
  blocking, host authorization, and idempotent close.
- Exported the network policy types from `bse.identity`.
- Added focused unit coverage for default denial, allow-list authorization, loopback policy,
  update transport, and close behavior.

## Validation

- Focused Ruff lint: passed.
- Focused identity network tests: 2 passed.

## Remaining scope

The broader P-082 request remains staged for subsequent work:

- update deferral persistence and single-deferral policy;
- application-wide CLI/watcher/parser network guard integration;
- Unicode NFKC/control-character validation;
- timing equalization and sliding-window rate limits;
- CSRF and stricter CSP enforcement;
- additional integration and memory-leak tests.
