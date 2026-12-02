"""Regression tests for real firing lifecycle and persistence failures."""
import importlib.util
import json
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "archive", Path(__file__).parents[1]/"custom_components/kilnaid/archive.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.archive = module.FiringArchive()

    def observe(self, t, mode, **kw):
        return self.archive.observe("kiln", timestamp=t, mode=mode, **kw)

    @property
    def fires(self):
        return self.archive.data["kilns"]["kiln"]["fires"]

    def test_complete_fire_cooling_and_next_fire(self):
        self.observe(100, "Idle")
        self.observe(200, "Firing", temperature=100, program="Cone 6")
        self.observe(300, "Firing", temperature=2200)
        self.observe(400, "Complete", temperature=2190)
        self.observe(500, "Idle", temperature=200)
        self.observe(600, "Firing", temperature=100)
        self.assertEqual(len(self.fires), 2)
        self.assertFalse(self.fires[0]["partial_start"])
        self.assertEqual(self.fires[0]["end"], 400)
        self.assertEqual(self.fires[0]["peak"], 2200)
        self.assertEqual(self.fires[0]["program"], "Cone 6")
        self.assertEqual(len(self.fires[0]["samples"]), 4)

    def test_latest_end_only_for_a_finished_current_fire(self):
        self.assertIsNone(self.archive.latest_end("kiln"))
        self.observe(200, "Firing", temperature=100)
        self.assertIsNone(self.archive.latest_end("kiln"))
        self.observe(400, "Complete", temperature=1900)
        self.observe(500, "Complete", temperature=1800)
        self.assertEqual(self.archive.latest_end("kiln"), 400)
        self.assertEqual(self.archive.latest_end("kiln", not_before=200), 400)
        # The cloud is already describing a newer firing this archive missed.
        self.assertIsNone(self.archive.latest_end("kiln", not_before=450))
        self.assertIsNone(self.archive.latest_end("other"))

    def cool(self, start, peak, constant, until, ambient=50, step=120):
        """Fire, then Newton-cool from `peak` with the given time constant."""
        self.observe(start, "Firing", temperature=ambient)
        self.observe(start + 100, "Firing", temperature=peak)
        t = start + 200
        while t <= start + 200 + until:
            temp = ambient + (peak - ambient) * module.math.exp(-(t - start - 200) / constant)
            self.observe(t, "Complete", temperature=temp)
            t += step
        return start + 200

    def test_cooling_estimate_from_rate(self):
        self.assertIsNone(self.archive.cooling_seconds("kiln", 125, 70))
        self.observe(100, "Firing", temperature=50)
        self.assertIsNone(self.archive.cooling_seconds("kiln", 125, 70))
        end = self.cool(1000, 1900, 5 * 3600, 600)
        # Ten minutes of cooling is not a rate.
        self.assertIsNone(self.archive.cooling_seconds("kiln", 125, 70))
        self.archive = module.FiringArchive()
        self.observe(900, "Idle")  # the start is seen, so 50 is the room
        end = self.cool(1000, 1900, 5 * 3600, 4 * 3600)
        last = self.archive.data["kilns"]["kiln"]["last"]["timestamp"]
        seconds, basis = self.archive.cooling_seconds("kiln", 125, 70)
        self.assertEqual(basis, "cooling rate")
        expected = 5 * 3600 * module.math.log(1850 / 75) - (last - end)
        self.assertAlmostEqual(seconds, expected, delta=120)
        # Withheld while hotter than the ceiling.
        self.assertIsNone(self.archive.cooling_seconds("kiln", 125, 70, rate_ceiling=500))

    def test_cooling_estimate_none_once_cool(self):
        self.cool(1000, 1900, 3600, 6 * 3600)
        self.assertIsNone(self.archive.cooling_seconds("kiln", 125, 70))

    def test_cooling_estimate_from_previous_firing(self):
        first = self.cool(1000, 1900, 5 * 3600, 20 * 3600)
        took = next(s[0] / 1000 for s in self.fires[0]["samples"]
                    if s[0] / 1000 > first and s[1] <= 125) - first
        # Same curve again: known from the moment it ends, hot or not.
        second = self.cool(200000, 1900, 5 * 3600, 0)
        seconds, basis = self.archive.cooling_seconds("kiln", 125, 70, rate_ceiling=1000)
        self.assertEqual(basis, "previous firing")
        self.assertAlmostEqual(seconds, took, delta=300)
        # A fuller kiln, cooling 20% slower: the pace carries over.
        self.archive.data["kilns"]["kiln"]["fires"].pop()
        self.archive.data["kilns"]["kiln"]["last"] = None
        third = self.cool(400000, 1900, 6 * 3600, 2 * 3600)
        seconds, basis = self.archive.cooling_seconds("kiln", 125, 70)
        self.assertEqual(basis, "previous firing")
        expected = 6 * 3600 * module.math.log(1850 / 75) - 2 * 3600
        self.assertAlmostEqual(seconds, expected, delta=900)

    def test_cooling_estimate_ignores_cooler_previous_firing(self):
        self.cool(1000, 1200, 5 * 3600, 20 * 3600)
        self.cool(200000, 1900, 5 * 3600, 0)
        # Nothing earlier was ever this hot, and there is no rate yet.
        self.assertIsNone(self.archive.cooling_seconds("kiln", 125, 70))

    def test_restart_and_unknown_do_not_split(self):
        self.observe(100, "Firing", temperature=100)
        self.assertFalse(self.observe(150, "Not Connected"))
        self.archive = module.FiringArchive(json.loads(json.dumps(self.archive.data)))
        self.observe(200, "Firing", temperature=200)
        self.assertEqual(len(self.fires), 1)
        self.assertTrue(self.fires[0]["partial_start"])
        self.assertFalse(self.observe(200, "Firing", temperature=200))
        self.assertFalse(self.observe(190, "Complete"))
        self.assertIsNone(self.fires[0]["end"])

    def test_missing_start_and_middle_gap(self):
        self.observe(100, "Idle")
        self.observe(2000, "Firing")
        self.observe(4000, "Firing")
        self.assertTrue(self.fires[0]["partial_start"])
        self.assertTrue(self.fires[0]["has_gaps"])

    def test_error_ends_and_cooling_is_bounded(self):
        self.observe(100, "Firing", temperature=100)
        self.observe(200, "Error", temperature=150)
        self.observe(200+48*3600+1, "Idle", temperature=75)
        self.assertEqual(self.fires[0]["outcome"], "Error")
        self.assertEqual(len(self.fires[0]["samples"]), 2)

    def test_units_and_invalid_values(self):
        self.observe(100, "Firing", temperature=32)
        self.observe(200, "Firing", temperature=100, unit="°C")
        self.observe(300, "Firing", temperature=float('nan'))
        self.assertEqual(self.fires[0]["peak"], 212)
        self.assertEqual(len(self.fires[0]["samples"]), 2)
        json.dumps(self.archive.data, allow_nan=False)

    def test_counter_and_clock_reset_detect_missed_fire(self):
        self.observe(100, "Firing", counter=1, elapsed=2000)
        self.observe(200, "Firing", counter=2, elapsed=10)
        self.assertEqual(len(self.fires), 2)
        self.assertEqual(self.fires[0]["outcome"], "End not observed")
        self.assertTrue(self.fires[1]["partial_start"])

    def test_multiple_kilns_are_isolated(self):
        self.observe(100, "Firing", temperature=100)
        self.archive.observe('other', timestamp=200, mode='Complete', temperature=200)
        self.assertIsNone(self.fires[0]['end'])
        self.assertEqual(self.archive.data['kilns']['other']['fires'], [])
