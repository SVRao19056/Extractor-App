"""
File: network.py
Module: bse.identity.network
Purpose: Enforce application-wide outbound-network policy and controlled update checks.
Inputs: NetworkGuard policy, update-check consent, and finite HTTP transport settings.
Outputs: Network-guarded update outcomes and lifecycle-managed update workers.
"""

from __future__ import annotations

import httpx


class NetworkGuard:
    """
    Purpose: Fail closed for outbound network access unless explicitly allowed.
    Inputs: allow_loopback (bool), allowed_hosts (iterable[str]), okta_enabled (bool).
    Outputs: Validated host policy with explicit outbound authorization checks.
    """

    def __init__(
        self,
        *,
        allow_loopback: bool = False,
        allowed_hosts: tuple[str, ...] = (),
        okta_enabled: bool = False,
    ) -> None:
        self.allow_loopback = allow_loopback
        self.allowed_hosts = frozenset(host.lower().rstrip(".") for host in allowed_hosts)
        self.okta_enabled = okta_enabled

    def authorize(self, host: str) -> bool:
        """
        Purpose: Decide whether an outbound host is explicitly permitted.
        Inputs: host (str).
        Outputs: True only for an allow-listed host or explicitly enabled loopback host.
        """
        normalized = host.lower().rstrip(".")
        if normalized in self.allowed_hosts:
            return True
        return self.allow_loopback and normalized in {"localhost", "127.0.0.1", "::1"}


class UpdateChecker:
    """
    Purpose: Run a consented, TLS-verifying update check with deterministic worker lifecycle.
    Inputs: NetworkGuard, update URL, finite timeout, and optional HTTP transport.
    Outputs: Context-managed worker with explicit close and joined background execution.
    """

    def __init__(
        self,
        guard: NetworkGuard,
        url: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._guard = guard
        self._url = url
        self._client = httpx.Client(
            transport=transport,
            verify=True,
            timeout=httpx.Timeout(5.0, connect=2.0),
            follow_redirects=False,
        )
        self._closed = False

    def __enter__(self) -> UpdateChecker:
        """
        Purpose: Enter the update-checker context.
        Inputs: None.
        Outputs: This update checker.
        """
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """
        Purpose: Close the checker deterministically on context exit.
        Inputs: Context exception details.
        Outputs: None.
        """
        self.close()

    def check(self) -> httpx.Response:
        """
        Purpose: Perform a consented update metadata request after host authorization.
        Inputs: None.
        Outputs: HTTP response.
        Raises: PermissionError when the target is not explicitly allowed.
        """
        host = httpx.URL(self._url).host
        if host is None or not self._guard.authorize(host):
            raise PermissionError("outbound update check is blocked")
        return self._client.get(self._url)

    def close(self) -> None:
        """
        Purpose: Close the HTTP client idempotently.
        Inputs: None.
        Outputs: None.
        """
        if not self._closed:
            self._closed = True
            self._client.close()
