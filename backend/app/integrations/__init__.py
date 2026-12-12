"""Simulated provider integrations (WP-9).

Public surface: provider catalog and validation, the secret vault protocol, and
the server-side operations for connections, syncs, API keys, and webhooks.
Secrets live only in a :class:`~app.integrations.vault.SecretVault`.
"""

from __future__ import annotations

from app.integrations.providers import PROVIDER_BY_ID, PROVIDERS, ProviderDefinition
from app.integrations.vault import InMemorySecretVault, SecretVault

__all__ = [
    "InMemorySecretVault",
    "PROVIDERS",
    "PROVIDER_BY_ID",
    "ProviderDefinition",
    "SecretVault",
]
