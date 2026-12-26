"""Tests for the read-only Streamlit dashboard data loader."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest

try:
    import streamlit  # noqa: F401
except ModuleNotFoundError:
    streamlit = ModuleType("streamlit")

    def cache_data(**_kwargs):
        def decorate(function):
            function.clear = lambda: None
            return function
        return decorate

    streamlit.cache_data = cache_data
    sys.modules["streamlit"] = streamlit

from apps.streamlit.app import (
    identical_result_groups,
    load_runs,
    parse_results_dir,
)


class StreamlitDashboardTests(unittest.TestCase):
    def test_parse_results_dir_rejects_empty_and_invalid_values(self):
        self.assertIsNone(parse_results_dir(""))
        self.assertIsNone(parse_results_dir(None))
        self.assertEqual(parse_results_dir("~/results"), Path("~/results").expanduser())

    def test_load_runs_accepts_valid_evaluation_and_rejects_invalid_summary(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            run = root / "rbc-validation"
            run.mkdir()
            summary = {
                "controller": "SeasonalRBC",
                "episodes": 1,
                "energy_kwh": 1,
                "reward": -1,
                "heating_kwh": 0.5,
                "cooling_dx_kwh": 0.25,
                "ventilation_kwh": 0.25,
                "transitions": 672,
                "temperature_violation_steps": 10,
                "occupied_temperature_violation_steps": 8,
                "occupied_steps": 300,
            }
            episodes = [{
                "control_start": "05-25",
                "energy_kwh": 1,
                "reward": -1,
                "transitions": 672,
                "temperature_violation_steps": 10,
                "occupied_temperature_violation_steps": 8,
                "occupied_steps": 300,
            }]
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            (run / "episodes.json").write_text(json.dumps(episodes), encoding="utf-8")

            runs, errors = load_runs(root)

            self.assertEqual(errors, [])
            self.assertEqual([item["name"] for item in runs], ["rbc-validation"])
            self.assertEqual(runs[0]["episodes"], episodes)

            summary["episodes"] = 2
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            load_runs.clear()
            runs, errors = load_runs(root)
            self.assertEqual(runs, [])
            self.assertRegex(errors[0], "episode count")

            summary["episodes"] = 1
            summary["co2_violation_steps"] = "invalid"
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            load_runs.clear()
            runs, errors = load_runs(root)
            self.assertEqual(runs, [])
            self.assertRegex(errors[0], "required summary metrics")

            summary["temperature_violation_steps"] = 10
            summary["occupied_temperature_violation_steps"] = 301
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            load_runs.clear()
            runs, errors = load_runs(root)
            self.assertEqual(runs, [])
            self.assertRegex(errors[0], "required summary metrics")

            summary.pop("co2_violation_steps")
            summary["temperature_violation_steps"] = 673
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            load_runs.clear()
            runs, errors = load_runs(root)
            self.assertEqual(runs, [])
            self.assertRegex(errors[0], "required summary metrics")

    def test_identical_result_groups(self):
        runs = [
            {"name": "first", "fingerprint": "same"},
            {"name": "second", "fingerprint": "same"},
            {"name": "third", "fingerprint": "different"},
        ]
        self.assertEqual(identical_result_groups(runs), [["first", "second"]])


if __name__ == "__main__":
    unittest.main()
