"""Unit tests for the oscillation diagnostics."""

import importlib.util
from pathlib import Path
import unittest

import pandas as pd

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/analyze_oscillations.py"
spec = importlib.util.spec_from_file_location("analyze_oscillations", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def trace(heating, cooling, dx, occupants=None, indoor=None):
    n = len(heating)
    return pd.DataFrame({
        "heating": heating, "cooling": cooling, "ventilation": [0] * n, "cooling_dx_kwh": dx,
        "heating_kwh": [0.25 * h for h in heating], "ventilation_kwh": [0.0] * n,
        "occupants": occupants or [0] * n, "indoor_c": indoor or [21.0] * n,
        "low_c": [20.0] * n, "high_c": [23.0] * n, "co2_ppm": [600.0] * n,
    })


class OscillationTests(unittest.TestCase):
    def test_alternations_and_cooling_effect(self):
        result = module.analyze(trace([1, 0, 2, 0, 0], [0, 1, 0, 2, 0], [0, 0, 0, 0.3, 0]))
        self.assertEqual(result["heat_cool_alternations"], 3)
        self.assertEqual(result["longest_alternation_run"], 3)
        self.assertEqual(result["cooling_requests"], 2)
        self.assertEqual(result["cooling_without_effect"], 1)
        self.assertEqual(result["effective_cooling_after_heating"], 1)
        self.assertEqual(result["switches"], 4)
        self.assertAlmostEqual(result["energy_kwh"], 1.05)

    def test_off_between_modes_is_not_a_direct_alternation(self):
        result = module.analyze(trace([1, 0, 0], [0, 0, 1], [0, 0, 0]))
        self.assertEqual(result["heat_cool_alternations"], 0)
        self.assertEqual(result["switches"], 2)

    def test_occupied_comfort(self):
        result = module.analyze(trace([0] * 4, [0] * 4, [0] * 4, [0, 1, 1, 1], [10.0, 19.0, 21.0, 24.0]))
        self.assertAlmostEqual(result["occupied_temperature_jump_c"], 2.5)
        self.assertAlmostEqual(result["occupied_violation_pct"], 200 / 3)


if __name__ == "__main__":
    unittest.main()