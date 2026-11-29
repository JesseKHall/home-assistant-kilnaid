"""Redaction for diagnostics; independent of Home Assistant so it can be tested."""

from __future__ import annotations

import re
from typing import Any

REDACTED = "**REDACTED**"

# Compared after lower-casing and dropping "_" and "-", so serial_number,
# serialNumber and SerialNumber are one key.
SENSITIVE_KEYS = frozenset(
    {
        "email", "useremail", "password", "token", "authtoken", "authenticationtoken",
        "serial", "serialnumber", "externalid", "kilnid", "id", "ids", "externalids",
        "mac", "macaddress", "ip", "ipaddress", "ssid", "wifissid", "users", "phone",
        "phonenumber", "pushtoken", "latitude", "longitude", "address", "location",
    }
)  # fmt: skip

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")


def _normalize(key: Any) -> str:
    return str(key).lower().replace("_", "").replace("-", "")


def redact(value: Any, secrets: frozenset[str] = frozenset()) -> Any:
    """Return a copy with identifying keys, known secrets, emails and MACs removed.

    The payloads come from an undocumented API, so an allow-list of fields is not
    possible and the shape is exactly what the download exists to reveal. Instead:
    drop values under identifying keys, and scrub every remaining string for the
    account's own identifiers (``secrets``) and anything shaped like an email or MAC.
    """
    if isinstance(value, dict):
        # Keys are scrubbed too: some responses are maps keyed BY the kiln id.
        return {
            redact(key, secrets) if isinstance(key, str) else key: REDACTED
            if _normalize(key) in SENSITIVE_KEYS and item not in (None, "")
            else redact(item, secrets)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item, secrets) for item in value]
    if isinstance(value, str):
        text = value
        for secret in secrets:
            if secret:
                text = text.replace(secret, REDACTED)
        text = _EMAIL.sub(REDACTED, text)
        return _MAC.sub(REDACTED, text)
    return value
