"""API-key hashing shared by the CLI and the gateway (no optional dependencies)."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping


def hash_key(raw: str) -> str:
    """Return the ``sha256:<hex>`` form stored in configuration."""
    return "sha256:" + hashlib.sha256(raw.encode()).hexdigest()


def match_key(presented_raw: str, stored: Mapping[str, str]) -> str | None:
    """Return the key id whose hash matches, comparing against *every* entry in constant time."""
    presented = hash_key(presented_raw) if presented_raw else ""
    found: str | None = None
    for key_id, digest in stored.items():
        if hmac.compare_digest(presented, digest):
            found = key_id
    return found
