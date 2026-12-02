"""Persistent firing state machine; independent of Home Assistant."""
from __future__ import annotations

import math

GAP_SECONDS = 15 * 60
COOLING_SECONDS = 48 * 3600
VALID_MODES = {"Firing", "Idle", "Complete", "Error", "Stopped", "Cooling"}

# Cooling estimate. A kiln's cool-down is slow, repeatable and nothing in the
# cloud predicts it, so it is worked out from what this kiln has been seen to do.
RATE_WINDOW = 90 * 60        # recent cooling used to measure the present pace
MIN_RATE_SPAN = 30 * 60      # ...and the least of it worth trusting
PACE_LIMITS = (0.6, 1.6)     # how far one firing may differ from the last
TEMPLATE_FIRES = 5


class FiringArchive:
    """Keep observed fires, with honest boundaries and no invented readings."""

    def __init__(self, data=None):
        self.data = data if data is not None else {"kilns": {}, "imported": False}

    def observe(self, serial, *, timestamp, mode, temperature=None, unit="°F",
                program=None, segment=None, source="live", counter=None, elapsed=None):
        """Accept each controller report once. Unknown modes do not end a fire."""
        if mode not in VALID_MODES or not math.isfinite(timestamp):
            return False
        kiln = self.data["kilns"].setdefault(serial, {"fires": [], "last": None})
        last = kiln["last"]
        if last and timestamp <= last["timestamp"]:
            return False
        gap = bool(last and timestamp - last["timestamp"] > GAP_SECONDS)
        active = kiln["fires"][-1] if kiln["fires"] else None
        # A reset elapsed clock AND changed counter can reveal a missed boundary.
        reset = bool(last and mode == last["mode"] == "Firing"
                     and counter is not None and last.get("counter") is not None
                     and counter != last["counter"] and elapsed is not None
                     and last.get("elapsed") is not None and elapsed < last["elapsed"])
        if mode == "Firing" and (not last or last["mode"] != "Firing" or reset):
            if active and active["end"] is None:
                active["outcome"] = "End not observed"
                active["has_gaps"] = True
            active = {"id": f"{serial}:{timestamp:.6f}", "start": timestamp,
                      "end": None, "partial_start": not last or gap or reset,
                      "has_gaps": False, "outcome": "Firing", "program": program,
                      "unit": unit, "peak": None, "samples": [], "source": source}
            kiln["fires"].append(active)
        if active:
            if gap and (active["end"] is None or timestamp-active["end"] <= COOLING_SECONDS):
                active["has_gaps"] = True
            if last and last["mode"] == "Firing" and mode != "Firing":
                active["end"] = timestamp
                active["outcome"] = mode
            if mode == "Firing" and program:
                active["program"] = program
            within_window = active["end"] is None or timestamp-active["end"] <= COOLING_SECONDS
            if temperature is not None and math.isfinite(temperature) and within_window:
                value = temperature
                if unit != active["unit"]:
                    value = value * 9 / 5 + 32 if active["unit"] == "°F" else (value-32)*5/9
                active["samples"].append([round(timestamp*1000), round(value, 3), segment, mode])
                active["peak"] = value if active["peak"] is None else max(active["peak"], value)
        kiln["last"] = {"timestamp": timestamp, "mode": mode, "counter": counter, "elapsed": elapsed}
        return True

    def latest_end(self, serial, not_before=None):
        """When the most recent fire was seen to end, as a timestamp, or None.

        `not_before` is the start of the firing the caller means; an end that is
        older than that belongs to an earlier fire and is not returned.
        """
        fires = self.data["kilns"].get(serial, {}).get("fires", [])
        end = fires[-1]["end"] if fires else None
        if end is None or (not_before is not None and end < not_before):
            return None
        return end

    # ---------- cooling estimate ----------
    @staticmethod
    def _cooling(fire):
        """(seconds, temperature) readings from the end of a fire onward."""
        if fire["end"] is None:
            return []
        start = fire["end"] * 1000
        return [(s[0] / 1000, s[1]) for s in fire["samples"] if s[0] >= start]

    @staticmethod
    def _first_at_or_below(readings, temperature):
        return next((t for t, value in readings if value <= temperature), None)

    def cooling_seconds(self, serial, target, default_ambient, rate_ceiling=math.inf):
        """Seconds until the kiln reaches `target`, or None when there is no basis.

        Returns (seconds, basis). Two methods, in order of preference:

        "previous firing" - an earlier cool-down of this kiln covered the same
        temperatures, so the time it took from here to the target is used,
        stretched or shrunk by how this cool-down has been pacing against it
        (a fuller kiln cools slower). Available from the moment a firing ends.

        "cooling rate" - no earlier cool-down to go on: Newton's law of cooling
        toward the temperature the kiln started from, with the time constant
        measured over the last hour and a half. Needs half an hour of cooling
        first. A glowing kiln sheds heat much faster than this assumes - on
        2026-12-01 it said 12 hours at 1700°F for a cool-down that was heading
        for 16 - so above `rate_ceiling` it gives no answer rather than an
        early one.

        An estimate either way. A cold night, an open garage door or a propped
        lid all move it, and nothing here knows about them.
        """
        fires = self.data["kilns"].get(serial, {}).get("fires", [])
        if not fires or fires[-1]["end"] is None:
            return None
        fire = fires[-1]
        readings = self._cooling(fire)
        if not readings:
            return None
        now, temperature = readings[-1]
        if temperature <= target:
            return None

        recent = [r for r in readings if now - r[0] <= RATE_WINDOW]
        then, before = recent[0]
        measured = now - then >= MIN_RATE_SPAN and before - temperature >= 5

        for earlier in reversed(fires[-1 - TEMPLATE_FIRES:-1]):
            if earlier["unit"] != fire["unit"]:
                continue
            past = self._cooling(earlier)
            here = self._first_at_or_below(past, temperature)
            there = self._first_at_or_below(past, target)
            if here is None or there is None or not past or past[0][1] < temperature:
                continue
            pace = 1.0
            if measured:
                was = self._first_at_or_below(past, before)
                if was is not None and here - was >= MIN_RATE_SPAN / 2:
                    pace = min(max((now - then) / (here - was), PACE_LIMITS[0]), PACE_LIMITS[1])
            return (there - here) * pace, "previous firing"

        ambient = default_ambient
        if not fire["partial_start"] and fire["samples"]:
            ambient = fire["samples"][0][1]
        # A kiln started warm tells nothing about the room it is cooling into.
        if ambient > target - 20:
            ambient = min(default_ambient, target - 20)
        if not measured or temperature > rate_ceiling:
            return None
        constant = (now - then) / math.log((before - ambient) / (temperature - ambient))
        return constant * math.log((temperature - ambient) / (target - ambient)), "cooling rate"

