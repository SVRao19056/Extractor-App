"""
File: __init__.py
Module: bse.identity
Purpose: Public package exports for bse identity services, cryptography, error catalog,
         and the aegis_pqc_iam Okta adapter bridge.
Inputs: None.
Outputs: Re-exported public symbols listed in __all__.
"""

from .crypto import PasswordHasher, decrypt_text, encrypt_text, keyed_hash, totp_code
from .errors import (
    ERROR_CATALOG,
    CodedIdentityError,
    RetryPolicy,
    map_aegis_error,
    retry_recoverable,
)
from .network import NetworkGuard, UpdateChecker
from .okta_bridge import AegisOktaAdapter, AegisOktaBridge, OktaBridgeConfig
from .ports import IdentityProviderPort, OfflineLocalAdapter
from .service import (
    IdentityPolicy,
    IdentityService,
    ProfileInference,
    ReauthenticationRequired,
    SensitiveOperation,
)

__all__ = (
    "PasswordHasher",
    "decrypt_text",
    "encrypt_text",
    "keyed_hash",
    "totp_code",
    "CodedIdentityError",
    "ERROR_CATALOG",
    "RetryPolicy",
    "map_aegis_error",
    "retry_recoverable",
    "AegisOktaBridge",
    "AegisOktaAdapter",
    "OktaBridgeConfig",
    "NetworkGuard",
    "UpdateChecker",
    "IdentityProviderPort",
    "OfflineLocalAdapter",
    "IdentityPolicy",
    "IdentityService",
    "ProfileInference",
    "SensitiveOperation",
    "ReauthenticationRequired",
)
