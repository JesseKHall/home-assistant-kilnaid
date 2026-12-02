"""Tests for KilnAid payload normalization."""

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import unittest


MODULE_PATH = (
    Path(__file__).parents[1]
    / "custom_components"
    / "kilnaid"
    / "models.py"
)
SPEC = importlib.util.spec_from_file_location("kilnaid_models", MODULE_PATH)
assert SPEC and SPEC.loader
MODELS = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODELS
SPEC.loader.exec_module(MODELS)
KilnData = MODELS.KilnData


class KilnDataTest(unittest.TestCase):
    """Exercise payload normalization without requiring Home Assistant."""

    def test_normalizes_live_payload(self) -> None:
        """The fields observed in /kilns/view become stable model properties."""
        now = datetime.now(timezone.utc).isoformat()
        raw = {
            "serial_number": "1234",
            "external_id": "opaque-id",
            "updatedAt": now,
            "status": {
                "mode": "Firing",
                "t1": 1700,
                "t2": 1710,
                "t3": 1720,
                "fw": "4.9.0",
                "num_fire": 42,
                "alarm": "OFF",
                "firing": {
                    "set_pt": 1750,
                    "step": "Ramp 4",
                    "fire_hour": 7,
                    "fire_min": 5,
                    "hold_hour": 0,
                    "hold_min": 15,
                },
                "diag": {"a1": 12.5, "v1": 24125, "board_t": 95},
            },
            "config": {"t_scale": "F", "num_zones": 3},
            "program": {"name": "Cone 6"},
        }

        kiln = KilnData.from_api(raw, {"1234": "Studio Kiln"})

        self.assertIsNotNone(kiln)
        assert kiln is not None
        self.assertEqual(kiln.name, "Studio Kiln")
        self.assertEqual(kiln.mode, "Firing")
        self.assertTrue(kiln.connected)
        self.assertEqual(kiln.chamber_temperature, 1710)
        self.assertEqual(kiln.temperature(3), 1720)
        self.assertEqual(kiln.setpoint, 1750)
        self.assertEqual(kiln.program, "Cone 6")
        self.assertEqual(kiln.segment, "Ramp 4")
        self.assertEqual(kiln.firing_seconds, 7 * 3600 + 5 * 60)
        self.assertEqual(kiln.hold_remaining_seconds, 15 * 60)
        self.assertEqual(kiln.diagnostic_number("v1", 100), 241.25)

    def test_marks_old_cloud_data_disconnected(self) -> None:
        """A controller whose cloud timestamp is over five minutes old is offline."""
        old = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
        kiln = KilnData.from_api(
            {"serial_number": "1234", "updatedAt": old, "status": {"mode": "Idle"}},
            {},
        )

        self.assertIsNotNone(kiln)
        assert kiln is not None
        self.assertFalse(kiln.connected)

    def test_rejects_payload_without_serial_number(self) -> None:
        """Entities require a stable serial-number identifier."""
        self.assertIsNone(KilnData.from_api({"status": {"mode": "Idle"}}, {}))

    def test_controller_no_errors_sentinel_is_not_an_error(self) -> None:
        """Bartlett's 255/No Errors sentinel must not raise a problem sensor."""
        kiln = KilnData.from_api(
            {
                "serial_number": "1234",
                "status": {
                    "mode": "Idle",
                    "error": {"err_num": 255, "err_text": "No Errors"},
                },
            },
            {},
        )

        self.assertIsNotNone(kiln)
        self.assertFalse(kiln.error)

    def test_complete_reports_number_35_with_no_errors_text(self) -> None:
        """A finished firing reports 35/"No Errors"; the text is the verdict."""

        def kiln(mode: str, number: int | None, text: str | None) -> KilnData:
            data = KilnData.from_api(
                {
                    "serial_number": "1234",
                    "status": {
                        "mode": mode,
                        "error": {"err_num": number, "err_text": text},
                    },
                },
                {},
            )
            assert data is not None
            return data

        self.assertFalse(kiln("Complete", 35, "No Errors").error)
        self.assertTrue(kiln("Firing", 1, "E-1").error)
        self.assertTrue(kiln("Firing", 1, "").error)
        self.assertTrue(kiln("Error", 255, "No Errors").error)
        self.assertFalse(kiln("Idle", None, None).error)


if __name__ == "__main__":
    unittest.main()


def _prometheus(mode="Idle", step="Ramp 1 of 6", t2=158, hold=(0, 0), updated=None):
    """The shape /kilns/view returned for a real LT4 controller, 2026-11-29."""
    return {
        "serial_number": "1234",
        "updatedAt": updated or datetime.now(timezone.utc).isoformat(),
        "config": {"t_scale": "F", "num_zones": 2, "no_load": 252, "full_load": 253},
        "latest_firing": {
            "ended": True,
            "start_time": "1795878874467",
            "ended_time": "1795925246907",
        },
        "program": {
            "name": "Cone 06 Med-Slow", "cone": "06", "speed": "Med-Slow", "type": "Bisc",
            "alarm_t": 9999,
            "steps": [
                {"num": 1, "rt": 60, "t": 180, "hr": 1, "mn": 0},
                {"num": 2, "rt": 120, "t": 250, "hr": 0, "mn": 0},
                {"num": 3, "rt": 300, "t": 1000, "hr": 0, "mn": 0},
                {"num": 4, "rt": 150, "t": 1100, "hr": 0, "mn": 0},
                {"num": 5, "rt": 180, "t": 1578, "hr": 0, "mn": 0},
                {"num": 6, "rt": 108, "t": 1828, "hr": 0, "mn": 0},
            ],
        },
        "status": {
            "mode": mode, "t1": 162, "t2": t2, "t3": 9999,
            "error": {"err_num": 255, "err_text": "No Errors"},
            "firing": {
                "max_temp": 1825, "set_pt": 1818, "step": step, "etr": "0",
                "hold_hour": hold[0], "hold_min": hold[1], "start_hour": 0, "start_min": 0,
            },
        },
    }  # fmt: skip


class ProgramAndFiringTest(unittest.TestCase):
    """Fields added in 0.3.0, against a captured payload."""

    def test_unfitted_thermocouple_is_not_a_temperature(self) -> None:
        kiln = KilnData.from_api(_prometheus(), {})
        self.assertIsNone(kiln.temperature(3))
        self.assertEqual(kiln.temperature(1), 162)

    def test_last_firing_facts(self) -> None:
        kiln = KilnData.from_api(_prometheus(), {})
        self.assertEqual(kiln.peak_temperature, 1825)
        self.assertEqual(kiln.no_load_voltage, 252)
        self.assertEqual(kiln.full_load_voltage, 253)
        elapsed = kiln.firing_ended_at - kiln.firing_started_at
        self.assertEqual(round(elapsed.total_seconds()), 46372)
        self.assertEqual(kiln.delay_remaining_seconds, 0)
        self.assertEqual(kiln.time_remaining_raw, "0")

    def test_end_time_withheld_while_a_firing_is_running(self) -> None:
        raw = _prometheus()
        raw["latest_firing"]["ended"] = False
        self.assertIsNone(KilnData.from_api(raw, {}).firing_ended_at)

    def test_program_attributes(self) -> None:
        attrs = KilnData.from_api(_prometheus(), {}).program_attributes
        self.assertEqual((attrs["cone"], attrs["speed"], attrs["type"]), ("06", "Med-Slow", "Bisc"))
        self.assertIsNone(attrs["alarm_temperature"])
        self.assertEqual(len(attrs["steps"]), 6)
        self.assertEqual(attrs["steps"][0], {"segment": 1, "rate": 60, "target": 180,
                                             "hold_minutes": 60})

    def test_planned_duration_matches_the_cloud_projection(self) -> None:
        # Bartlett's own projection for this program, from 0 degrees, was 12h43m13s.
        kiln = KilnData.from_api(_prometheus(), {})
        self.assertEqual(kiln.planned_seconds(start_temperature=0), 45793)

    def test_no_estimate_unless_firing(self) -> None:
        kiln = KilnData.from_api(_prometheus(), {})
        self.assertIsNone(kiln.estimated_remaining_seconds)
        self.assertIsNone(kiln.estimated_finish)

    def test_estimate_mid_ramp(self) -> None:
        # Ramp 5 at 1339F: (1578-1339)/180 h, then (1828-1578)/108 h.
        kiln = KilnData.from_api(_prometheus("Firing", "Ramp 5 of 6", t2=1339), {})
        expected = (239 / 180 + 250 / 108) * 3600
        self.assertEqual(kiln.estimated_remaining_seconds, round(expected))

    def test_estimate_during_a_hold_uses_the_controller_countdown(self) -> None:
        kiln = KilnData.from_api(
            _prometheus("Firing", "Hold 1 of 6", t2=180, hold=(0, 25)), {}
        )
        rest = (70 / 120 + 750 / 300 + 100 / 150 + 478 / 180 + 250 / 108) * 3600
        self.assertEqual(kiln.estimated_remaining_seconds, round(25 * 60 + rest))

    def test_first_ramp_includes_its_hold(self) -> None:
        kiln = KilnData.from_api(_prometheus("Firing", "Ramp 1 of 6", t2=60), {})
        full = KilnData.from_api(_prometheus(), {}).planned_seconds(start_temperature=60)
        self.assertEqual(kiln.estimated_remaining_seconds, full)

    def test_unrecognised_segment_text_gives_no_estimate(self) -> None:
        kiln = KilnData.from_api(_prometheus("Firing", "Cooling", t2=900), {})
        self.assertIsNone(kiln.estimated_remaining_seconds)

    def test_finish_is_whole_minutes_after_the_cloud_timestamp(self) -> None:
        stamp = datetime(2026, 11, 30, 1, 0, 30, tzinfo=timezone.utc)
        kiln = KilnData.from_api(
            _prometheus("Firing", "Ramp 6 of 6", t2=1720, updated=stamp.isoformat()), {}
        )
        self.assertEqual(kiln.estimated_finish, datetime(2026, 11, 30, 2, 0, tzinfo=timezone.utc))

    def test_error_hint(self) -> None:
        raw = _prometheus("Error")
        raw["status"]["error"] = {"err_num": 1, "err_text": "E-1"}
        self.assertIn("12°F/hour", KilnData.from_api(raw, {}).error_hint)
        self.assertIsNone(KilnData.from_api(_prometheus(), {}).error_hint)
