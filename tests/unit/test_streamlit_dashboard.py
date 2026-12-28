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
    COMPARISON_NUMERIC_FIELDS,
    COMPARISON_METRICS,
    comparison_summary,
    identical_result_groups,
    load_comparisons,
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

    def test_load_comparison_accepts_rl_results_and_rejects_invalid_rows(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            comparison = root / "rl" / "results" / "validation"
            comparison.mkdir(parents=True)
            fields = [
                "controller", "run", "scenario", "control_start", "occupancy_seed",
                *COMPARISON_NUMERIC_FIELDS,
            ]
            row = {
                "controller": "ppo_heating_winter",
                "run": "ppo_heating_winter_s0",
                "scenario": "0",
                "control_start": "12-01",
                "occupancy_seed": "10000",
            }
            for field in COMPARISON_NUMERIC_FIELDS:
                row[field] = "-1" if field == "reward" else "1"
            header = ",".join(fields)
            values = ",".join(row[field] for field in fields)
            (comparison / "episodes.csv").write_text(
                f"{header}\n{values}\n", encoding="utf-8"
            )
            (comparison / "meta.json").write_text(json.dumps({
                "split": "validation",
                "season": "winter",
                "scenarios": [{"control_start": "12-01", "occupancy_seed": 10000}],
            }), encoding="utf-8")
            (comparison / "stats.csv").write_text(
                "controller,metric,mean_difference\n"
                "ppo_heating_winter,reward,-1\n",
                encoding="utf-8",
            )

            comparisons, errors = load_comparisons(root)

            self.assertEqual(errors, [])
            self.assertEqual([item["name"] for item in comparisons], ["validation"])
            self.assertEqual(comparisons[0]["meta"]["season"], "winter")
            self.assertEqual(comparisons[0]["stats"][0]["metric"], "reward")
            self.assertEqual(comparison_summary(comparisons[0]["rows"])[0]["reward"], -1)

            (comparison / "episodes.csv").write_text(
                f"{header}\n" + values.replace("ppo_heating_winter_s0", ""),
                encoding="utf-8",
            )
            load_comparisons.clear()
            comparisons, errors = load_comparisons(root)
            self.assertEqual(comparisons, [])
            self.assertRegex(errors[0], "required comparison metrics")

            (comparison / "episodes.csv").write_text(
                f"{header}\n{values}\n"
                "rbc,rbc,1,12-01,10000,"
                + ",".join("1" for _ in COMPARISON_NUMERIC_FIELDS)
                + "\n",
                encoding="utf-8",
            )
            (comparison / "meta.json").write_text(json.dumps({
                "split": "validation",
                "season": "winter",
                "scenarios": [{"control_start": "12-01", "occupancy_seed": 10000}],
            }), encoding="utf-8")
            load_comparisons.clear()
            comparisons, errors = load_comparisons(root)
            self.assertEqual(comparisons, [])
            self.assertRegex(errors[0], "identical scenarios")

            (comparison / "episodes.csv").write_text(
                f"{header}\n" + values.replace("-1", "nan", 1),
                encoding="utf-8",
            )
            load_comparisons.clear()
            comparisons, errors = load_comparisons(root)
            self.assertEqual(comparisons, [])
            self.assertRegex(errors[0], "required comparison metrics")

            (comparison / "episodes.csv").write_text(
                f"{header}\n{values}\n", encoding="utf-8"
            )
            (comparison / "meta.json").write_text("[]", encoding="utf-8")
            load_comparisons.clear()
            comparisons, errors = load_comparisons(root)
            self.assertEqual(comparisons, [])
            self.assertRegex(errors[0], "expected a JSON object")


if __name__ == "__main__":
    unittest.main()
