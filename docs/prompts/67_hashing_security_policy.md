# P-067: Hashing security policy and dependency lock

_Recorded on 2026-12-27._

> Verify that the application security policy "choice of hashing Python library" is enforced and implemented: Argon2id (argon2-cffi) for passwords and PINs; SHA-256, SHA3-256 or SHA-512 (hashlib) for integrity and fingerprints; HMAC-SHA256 or BLAKE2b (hmac, hashlib.blake2b) for salted tokens and keyed hashing.
>
> Yes, fix all the above in a pull request. Ensure these specifications are in the security policy section of the documentation in the docs folder. Defect: also fix that the project file says library versions are locked in `requirements.lock`.
