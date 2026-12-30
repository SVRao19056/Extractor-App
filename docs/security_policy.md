# Security policy

## Hashing: approved algorithms and libraries

| Use case | Approved choice | Python library | Where the application uses it |
|---|---|---|---|
| Password or PIN hashing | Argon2id with a random salt of 16 bytes or more | `argon2-cffi` (`PasswordHasher`) | `identity/crypto.py` |
| Data integrity and fingerprints | SHA-256 or SHA3-256 (SHA-512 for extra margin) | built-in `hashlib` | uploaded files, migrations, settings digest |
| Salted tokens and keyed hashing | HMAC-SHA256 or BLAKE2b | built-in `hmac`, or `hashlib.blake2b` | PII, bank and account hashes, row fingerprints, audit chains, lookups, sign-in codes |

Rules:
1. No other hashing library or algorithm (for example MD5, SHA-1, PBKDF2, bcrypt).
2. Unkeyed hashes are for integrity of non-secret data only. Anything guessable (account numbers, names, short codes)
   uses a keyed hash. Keys are at least 32 bytes and held outside code and database.
3. Compare secrets and digests with `hmac.compare_digest`; generate them with `secrets`.

### Approved exception
| Use | Algorithm | Reason |
|---|---|---|
| Authenticator app codes (`identity/crypto.py`, `totp_code` only) | HMAC-SHA1 | RFC 6238 default, needed for compatibility with authenticator apps |

A new exception needs the owner's approval in a pull request that updates this table and the enforcement test.

## Dependencies
Runtime libraries are pinned with SHA-256 hashes in `application/requirements.lock`. Install with
`python -m pip install --require-hashes -r application/requirements.lock`. To update, choose releases at least 14 days
old and regenerate:
`uv pip compile application/pyproject.toml --universal --python-version 3.11 --generate-hashes -o application/requirements.lock`

## Enforcement
`application/tests/test_security_policy.py` scans `application/src` and `scripts` and fails on an unapproved import or
algorithm, an unkeyed hash outside the listed integrity uses, weak Argon2 settings, or a dependency missing from the
lock file. `.github/workflows/tests.yml` runs it on every pull request. To block merging a failing pull request, require
the `tests` check in a branch protection rule or ruleset for `main`.

The scan reads source code; it cannot detect an algorithm chosen at run time, so review remains necessary.

### SEC-DOC-01: Mandatory NDOC Provenance & Boundary Documentation
- All security-critical, cryptographic, and identity modules (`bse/identity/*`, `bse/privacy/*`, `bse/persistence/*`) must declare explicit module and symbol boundaries (`File`, `Module`, `Purpose`, `Inputs`, `Outputs`) so security reviewers and static analysis tools can audit data flow and trust boundaries without inspecting implementation internals.
- Docstrings must never embed live credentials, SSWS tokens, private keys, or unredacted personal data.
- Pull requests modifying `application/src/` must pass `interrogate` (>= 95% docstring coverage) and `ruff` docstring lint rules (`D100`, `D101`, `D102`, `D103`).

