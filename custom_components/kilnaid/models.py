"""Data models for KilnAid."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _integer(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None else None


NO_READING = 9999

# Short plain-language readings of the controller's error numbers. 255 is "none".
ERROR_HINTS: dict[int, str] = {
    0: "Software error. Re-select or re-enter the program.",
    1: "Heating slower than 12°F/hour on a ramp. Usually worn elements, a failed "
    "relay or low line voltage.",
    2: "More than 50°F above the hold temperature. Often a relay stuck on.",
    3: "More than 50°F below the hold temperature. Often a failed relay.",
    4: "More than 50°F above the previous hold while cooling. Often a relay stuck on.",
    5: "More than 50°F below the set point while cooling. Often a failed relay.",
    6: "Thermocouple lead problem, usually wired backwards.",
    8: "Temperature fell during the final segment of a cone firing. Often a "
    "kiln-sitter that shut off, or a failed element or relay.",
    9: "Thermocouple type in software does not match the board's jumper.",
    10: "More than 50°F above the travelling set point. Often a stuck relay.",
    22: "Bad temperature readings. Check for reversed thermocouple leads.",
    26: "Bad temperature readings. Check for reversed thermocouple leads.",
}


def _epoch_ms(value: Any) -> datetime | None:
    number = _number(value)
    if number is None or number <= 0:
        return None
    try:
        return datetime.fromtimestamp(number / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class KilnData:
    """Normalized data for one kiln."""

    serial: str
    name: str
    external_id: str | None
    raw: dict[str, Any]

    @classmethod
    def from_api(
        cls, raw: dict[str, Any], names: dict[str, str]
    ) -> KilnData | None:
        """Create a kiln from a /kilns/view item."""
        serial_value = raw.get("serial_number")
        if not isinstance(serial_value, (str, int)) or not str(serial_value):
            return None
        serial = str(serial_value)
        external = raw.get("external_id")
        name = names.get(serial) or raw.get("name") or f"Kiln {serial}"
        return cls(
            serial=serial,
            name=str(name),
            external_id=str(external) if external is not None else None,
            raw=raw,
        )

    @property
    def status(self) -> dict[str, Any]:
        return _dict(self.raw.get("status"))

    @property
    def firing(self) -> dict[str, Any]:
        return _dict(self.status.get("firing"))

    @property
    def config(self) -> dict[str, Any]:
        return _dict(self.raw.get("config"))

    @property
    def diagnostics(self) -> dict[str, Any]:
        return _dict(self.status.get("diag"))

    @property
    def program_data(self) -> dict[str, Any]:
        return _dict(self.raw.get("program"))

    @property
    def mode(self) -> str:
        value = self.raw.get("mode") or self.status.get("mode") or "Not Connected"
        return str(value)

    @property
    def temperature_unit(self) -> str:
        value = self.config.get("t_scale") or self.firing.get("t_scale") or "F"
        return "°C" if str(value).upper() == "C" else "°F"

    @property
    def zone_count(self) -> int:
        value = _integer(self.config.get("num_zones"))
        return value if value in (1, 2, 3) else 1

    def temperature(self, zone: int) -> float | None:
        value = _number(self.status.get(f"t{zone}") or self.raw.get(f"t{zone}"))
        # 9999 is what the controller reports for a thermocouple that is not fitted.
        return None if value is not None and value >= NO_READING else value

    @property
    def chamber_temperature(self) -> float | None:
        return self.temperature(2) or self.temperature(1)

    @property
    def setpoint(self) -> float | None:
        return _number(self.firing.get("set_pt") or self.firing.get("set_point"))

    @property
    def program(self) -> str | None:
        value = self.program_data.get("name") or self.raw.get("program_name")
        return str(value) if value not in (None, "") else None

    @property
    def segment(self) -> str | None:
        value = self.firing.get("step")
        return str(value) if value not in (None, "") else None

    @property
    def firing_seconds(self) -> int | None:
        hours = _integer(self.firing.get("fire_hour"))
        minutes = _integer(self.firing.get("fire_min"))
        if hours is None and minutes is None:
            return None
        return max(0, hours or 0) * 3600 + max(0, minutes or 0) * 60

    @property
    def hold_remaining_seconds(self) -> int | None:
        hours = _integer(self.firing.get("hold_hour"))
        minutes = _integer(self.firing.get("hold_min"))
        if hours is None and minutes is None:
            return None
        return max(0, hours or 0) * 3600 + max(0, minutes or 0) * 60

    @property
    def updated_at(self) -> datetime | None:
        value = self.raw.get("updatedAt") or self.raw.get("updated_at")
        if not isinstance(value, str):
            return None
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed

    @property
    def connected(self) -> bool:
        if self.mode == "Not Connected" or self.updated_at is None:
            return False
        return (datetime.now(timezone.utc) - self.updated_at).total_seconds() <= 300

    @property
    def error(self) -> bool:
        error = _dict(self.status.get("error"))
        error_number = _integer(error.get("err_num"))
        error_text = str(error.get("err_text") or "").strip().lower()
        if self.mode == "Error":
            return True
        # The cloud's own "No Errors" wins over the number. 255 is the usual
        # "none", but a firing that reaches Complete reports 35 beside the same
        # "No Errors" text (seen 2026-12-01), and that is not a fault.
        if error_text == "no errors":
            return False
        return bool(error_text) or error_number not in (None, 0, 255)

    @property
    def error_number(self) -> int | None:
        return _integer(_dict(self.status.get("error")).get("err_num"))

    @property
    def error_text(self) -> str | None:
        value = _dict(self.status.get("error")).get("err_text")
        return str(value) if value not in (None, "") else None

    @property
    def firmware(self) -> str | None:
        value = self.status.get("fw")
        return str(value) if value not in (None, "") else None

    @property
    def total_firings(self) -> int | None:
        return _integer(self.status.get("num_fire") or self.raw.get("total_firings"))

    def diagnostic_number(self, key: str, divisor: float = 1) -> float | None:
        value = _number(self.diagnostics.get(key))
        return value / divisor if value is not None else None

    @property
    def error_hint(self) -> str | None:
        number = self.error_number
        return ERROR_HINTS.get(number) if number is not None else None

    @property
    def peak_temperature(self) -> float | None:
        """Highest temperature of the current or most recent firing."""
        value = _number(self.firing.get("max_temp"))
        return value if value is not None and 0 < value < NO_READING else None

    @property
    def latest_firing(self) -> dict[str, Any]:
        return _dict(self.raw.get("latest_firing"))

    @property
    def firing_started_at(self) -> datetime | None:
        return _epoch_ms(
            self.latest_firing.get("start_time") or self.raw.get("latest_firing_start_time")
        )

    @property
    def firing_ended_at(self) -> datetime | None:
        if not self.latest_firing.get("ended"):
            return None
        return _epoch_ms(self.latest_firing.get("ended_time"))

    @property
    def delay_remaining_seconds(self) -> int | None:
        """Countdown to a delayed start; zero whenever no delay is pending."""
        hours = _integer(self.firing.get("start_hour"))
        minutes = _integer(self.firing.get("start_min"))
        if hours is None and minutes is None:
            return None
        return max(0, hours or 0) * 3600 + max(0, minutes or 0) * 60

    @property
    def time_remaining_raw(self) -> str | None:
        """The cloud's own estimate, unparsed: its format has not been observed yet."""
        value = self.firing.get("etr")
        return str(value) if value not in (None, "") else None

    @property
    def no_load_voltage(self) -> float | None:
        value = _number(self.config.get("no_load") or self.diagnostics.get("nl"))
        return value if value else None

    @property
    def full_load_voltage(self) -> float | None:
        value = _number(self.config.get("full_load") or self.diagnostics.get("fl"))
        return value if value else None

    @property
    def program_steps(self) -> list[dict[str, Any]]:
        """Segments as rate (degrees/hour), target and hold minutes, in order."""
        steps = self.program_data.get("steps")
        result: list[dict[str, Any]] = []
        for step in steps if isinstance(steps, list) else []:
            if not isinstance(step, dict):
                continue
            rate, target = _number(step.get("rt")), _number(step.get("t"))
            if rate is None or target is None:
                continue
            hold = (_integer(step.get("hr")) or 0) * 60 + (_integer(step.get("mn")) or 0)
            result.append(
                {
                    "segment": _integer(step.get("num")) or len(result) + 1,
                    "rate": rate,
                    "target": target,
                    "hold_minutes": max(0, hold),
                }
            )
        return sorted(result, key=lambda item: item["segment"])

    @property
    def program_attributes(self) -> dict[str, Any]:
        program = self.program_data
        alarm = _number(program.get("alarm_t"))
        return {
            "cone": program.get("cone") or None,
            "speed": program.get("speed") or None,
            "type": program.get("type") or None,
            "alarm_temperature": alarm if alarm is not None and alarm < NO_READING else None,
            "planned_minutes": (
                round(seconds / 60)
                if (seconds := self.planned_seconds()) is not None
                else None
            ),
            "steps": self.program_steps,
        }

    def planned_seconds(self, start_temperature: float = 70) -> int | None:
        """Schedule length from the program alone: every ramp at its rate, plus holds.

        An estimate. A kiln that cannot keep up with a ramp runs long, and a cone
        firing ends when the cone's heat-work is reached rather than at the target.
        """
        steps = self.program_steps
        if not steps:
            return None
        return round(_schedule_seconds(steps, start_temperature))

    @property
    def estimated_remaining_seconds(self) -> int | None:
        """Time left in a running firing, worked out from the program and progress.

        The current segment is read from the controller's own "Ramp 3 of 6" /
        "Hold 3 of 6" text. Returns None rather than guess when that cannot be
        matched to the program.
        """
        if self.mode != "Firing":
            return None
        steps = self.program_steps
        match = _SEGMENT.search(self.segment or "")
        temperature = self.chamber_temperature
        if not steps or not match or temperature is None:
            return None
        phase, number = match.group(1).lower(), int(match.group(2))
        index = next((i for i, step in enumerate(steps) if step["segment"] == number), None)
        if index is None:
            return None
        current = steps[index]
        if phase == "hold":
            seconds = float(self.hold_remaining_seconds or 0)
        else:
            seconds = _ramp_seconds(temperature, current["target"], current["rate"])
            seconds += current["hold_minutes"] * 60
        seconds += _schedule_seconds(steps[index + 1 :], current["target"])
        return round(seconds)

    @property
    def estimated_finish(self) -> datetime | None:
        remaining = self.estimated_remaining_seconds
        base = self.updated_at
        if remaining is None or base is None:
            return None
        # Whole minutes: the estimate is not better than that, and a timestamp
        # sensor that moves by seconds on every poll is noise in the recorder.
        finish = base + timedelta(seconds=remaining)
        return finish.replace(second=0, microsecond=0)


_SEGMENT = re.compile(r"(ramp|hold)\s*(\d+)", re.IGNORECASE)


def _ramp_seconds(start: float, target: float, rate: float) -> float:
    # A rate of 9999 is the controller's "as fast as possible"; it and a missing
    # rate contribute no schedulable time.
    if rate <= 0 or rate >= NO_READING:
        return 0.0
    return abs(target - start) / rate * 3600


def _schedule_seconds(steps: list[dict[str, Any]], start_temperature: float) -> float:
    total, previous = 0.0, start_temperature
    for step in steps:
        total += _ramp_seconds(previous, step["target"], step["rate"])
        total += step["hold_minutes"] * 60
        previous = step["target"]
    return total
