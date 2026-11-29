"""Tests for diagnostics redaction."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location(
    "kilnaid_redact",
    Path(__file__).parents[1] / "custom_components" / "kilnaid" / "redact.py",
)
assert SPEC is not None and SPEC.loader is not None
REDACT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REDACT)
R = REDACT.REDACTED


class RedactTest(unittest.TestCase):
    def test_identifying_keys_in_any_spelling(self) -> None:
        raw = {
            "serial_number": "123456",
            "serialNumber": "123456",
            "externalId": "abc-def",
            "kiln_id": "abc-def",
            "users": [{"email": "a@b.co"}],
            "status": {"t2": 170, "mode": "Idle", "fw": "1.2.3"},
        }
        out = REDACT.redact(raw)
        for key in ("serial_number", "serialNumber", "externalId", "kiln_id", "users"):
            self.assertEqual(out[key], R)
        self.assertEqual(out["status"], {"t2": 170, "mode": "Idle", "fw": "1.2.3"})

    def test_secrets_emails_and_macs_scrubbed_from_free_text(self) -> None:
        raw = {
            "name": "Kiln 123456",
            "note": "owner person@example.com at AA:BB:CC:DD:EE:FF",
            "nested": [{"topic": "kilns/abc-def/status"}],
        }
        out = REDACT.redact(raw, frozenset({"123456", "abc-def"}))
        text = repr(out)
        for leaked in ("123456", "abc-def", "person@example.com", "AA:BB:CC:DD:EE:FF"):
            self.assertNotIn(leaked, text)
        self.assertEqual(out["name"], f"Kiln {R}")

    def test_secret_used_as_a_dict_key_is_scrubbed(self) -> None:
        out = REDACT.redact({"abc-def": {"board_t": 69}}, frozenset({"abc-def"}))
        self.assertEqual(out, {R: {"board_t": 69}})

    def test_empty_values_and_numbers_survive(self) -> None:
        raw = {"email": "", "id": None, "t1": 0, "ok": True}
        self.assertEqual(REDACT.redact(raw), raw)

    def test_input_is_not_mutated(self) -> None:
        raw = {"serial_number": "123456", "status": {"t2": 1}}
        REDACT.redact(raw)
        self.assertEqual(raw["serial_number"], "123456")


if __name__ == "__main__":
    unittest.main()
