"""Diagnostics download: the raw KilnAid payloads, with identifiers removed.

The cloud API is undocumented, so the only way to learn what a given controller
actually reports is to look. This makes that possible without anyone sharing a
password: Settings -> Devices & services -> KilnAid -> Download diagnostics.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .redact import redact


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Return redacted raw API responses for this account."""
    api = entry.runtime_data.api
    snapshot, secrets = await api.async_get_raw_snapshot()
    return {
        "entry": {"title": redact(entry.title), "data_keys": sorted(entry.data)},
        "responses": redact(snapshot, frozenset(secrets)),
    }
