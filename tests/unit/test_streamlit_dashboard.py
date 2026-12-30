"""Tests for the read-only Streamlit dashboard data loaders and helpers."""

import json
from math import isclose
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
    campaign_label,
    visible_comparisons,
    _to_csv,
    controller_styles,
    COMPARISON_NUMERIC_FIELDS,
    build_trace_series,
    comparison_summary,
    identical_result_groups,
    load_comparison_traces,
    load_comparisons,
    load_runs,
    pareto_points,
    parse_results_dir,
    rbc_run_comparison,
)


class StreamlitDashboardTests(unittest.TestCase):
    def test_mixed_campaign_excludes_sac_from_views_and_exports(self):
        names = ["ppo_a", "SAC_cont"]
        rows = [{"controller": name, "run": name + "_s0", "reward": -i}
                for i, name in enumerate(names)]
        campaign = {
            "name": "mixed", "rows": rows, "summary": rows,
            "stats": [{"controller": "ppo_a", "reference": "SAC_cont"},
                      {"controller": "SAC_cont", "reference": "ppo_a"}],
            "meta": {"controllers": names, "flags": {"SAC_cont_s0": False, "ppo_a_s0": True}},
        }
        original = json.dumps(campaign)
        current, = visible_comparisons([campaign])
        self.assertEqual(current["rows"], rows[:1])
        self.assertEqual(current["summary"], rows[:1])
        self.assertEqual(current["stats"], [])
        self.assertEqual(current["meta"], {"controllers": ["ppo_a"], "flags": {"ppo_a_s0": True}})
        for key in ("summary", "rows", "stats"):
            self.assertNotIn("SAC", _to_csv(current[key]))
        self.assertEqual(json.dumps(campaign), original)
        self.assertEqual(visible_comparisons([campaign]), [current])

    def test_sac_only_campaign_is_excluded(self):
        rows = [{"controller": "sac", "run": "seed_1"}]
        campaign = {"name": "archive", "rows": rows, "summary": rows, "stats": [], "meta": {}}
        self.assertEqual(visible_comparisons([campaign]), [])

    def test_controller_labels_distinguish_variants_without_renaming_data(self):
        names = ["rbc", "ppo_central", "ppo_anticipation"]
        summary = [{"controller": name} for name in names]
        styles = controller_styles(summary)
        self.assertEqual([styles[name][0] for name in names], ["RBC", "PPO", "PPO 2"])
        self.assertEqual(len({style[1] for style in styles.values()}), 3)
        self.assertEqual([row["controller"] for row in summary], names)
        self.assertNotIn("rbc", controller_styles(summary[1:]))

    def test_campaign_label_keeps_variant(self):
        self.assertEqual(campaign_label("central-c608cde-500k-01-post"), "Central 500k 01 post")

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
                "temperature_violation_c_sum": 12.0,
                "action_changes": 42,
                "occupied_steps": 300,
            }
            episodes = [{
                "control_start": "05-25",
                "energy_kwh": 1,
                "reward": -1,
                "transitions": 672,
                "temperature_violation_steps": 10,
                "occupied_temperature_violation_steps": 8,
                "temperature_violation_c_sum": 12.0,
                "action_changes": 42,
                "occupied_steps": 300,
            }]
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            (run / "episodes.json").write_text(json.dumps(episodes), encoding="utf-8")

            load_runs.clear()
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

            summary.pop("co2_violation_steps")
            summary["action_changes"] = -5
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            load_runs.clear()
            runs, errors = load_runs(root)
            self.assertEqual(runs, [])
            self.assertRegex(errors[0], "required summary metrics")

            summary["action_changes"] = 42
            summary["temperature_violation_steps"] = 10
            summary["occupied_temperature_violation_steps"] = 301
            (run / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
            load_runs.clear()
            runs, errors = load_runs(root)
            self.assertEqual(runs, [])
            self.assertRegex(errors[0], "required summary metrics")

            summary["occupied_temperature_violation_steps"] = 8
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

    def test_rbc_run_comparison_computes_deltas_and_config_diff(self):
        baseline = {
            "name": "rbc-old",
            "summary": {
                "split": "validation",
                "reward": -900.0,
                "energy_kwh": 200.0,
                "heating_kwh": 195.0,
                "cooling_dx_kwh": 2.0,
                "ventilation_kwh": 3.0,
                "occupied_steps": 1000,
                "temperature_violation_steps": 1200,
                "occupied_temperature_violation_steps": 500,
                "temperature_violation_c_sum": 800.0,
                "co2_violation_steps": 40,
                "humidity_violation_steps": 600,
                "action_changes": 2000,
                "controller_config": {
                    "heating_hysteresis_c": 0.5,
                    "high_heating_offset_c": 1.5,
                },
            },
            "episodes": [
                {
                    "control_start": "12-01",
                    "occupancy_seed": 10004,
                    "reward": -450.0,
                    "energy_kwh": 100.0,
                    "occupied_temperature_violation_steps": 250,
                    "action_changes": 1000,
                },
                {
                    "control_start": "12-10",
                    "occupancy_seed": 10005,
                    "reward": -450.0,
                    "energy_kwh": 100.0,
                    "occupied_temperature_violation_steps": 250,
                    "action_changes": 1000,
                },
            ],
        }
        candidate = {
            "name": "rbc-tuned",
            "summary": {
                **baseline["summary"],
                "reward": -850.0,
                "energy_kwh": 210.0,
                "occupied_temperature_violation_steps": 450,
                "action_changes": 1500,
                "controller_config": {
                    "heating_hysteresis_c": 1.0,
                    "high_heating_offset_c": 1.75,
                },
            },
            "episodes": [
                {
                    "control_start": "12-01",
                    "occupancy_seed": 10004,
                    "reward": -420.0,
                    "energy_kwh": 105.0,
                    "occupied_temperature_violation_steps": 220,
                    "action_changes": 750,
                },
                {
                    "control_start": "12-10",
                    "occupancy_seed": 10005,
                    "reward": -430.0,
                    "energy_kwh": 105.0,
                    "occupied_temperature_violation_steps": 230,
                    "action_changes": 750,
                },
            ],
        }

        result = rbc_run_comparison(baseline, candidate)
        self.assertTrue(result["aligned"])
        self.assertEqual(
            result["config_diff"],
            {
                "heating_hysteresis_c": {"baseline": 0.5, "candidate": 1.0},
                "high_heating_offset_c": {"baseline": 1.5, "candidate": 1.75},
            },
        )
        metrics = {row["key"]: row for row in result["metrics"]}
        self.assertAlmostEqual(metrics["reward"]["delta"], 50.0)
        self.assertAlmostEqual(metrics["energy_kwh"]["delta"], 10.0)
        self.assertAlmostEqual(metrics["action_changes"]["delta"], -500.0)
        self.assertAlmostEqual(metrics["temperature_violation_deg_h"]["baseline"], 200.0)
        self.assertEqual(len(result["episodes"]), 2)
        self.assertAlmostEqual(result["episodes"][0]["delta_reward"], 30.0)

        mismatched = {
            **candidate,
            "summary": {**candidate["summary"], "split": "test"},
        }
        mismatched_result = rbc_run_comparison(baseline, mismatched)
        self.assertFalse(mismatched_result["aligned"])
        self.assertEqual(mismatched_result["episodes"], [])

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

            load_comparisons.clear()
            comparisons, errors = load_comparisons(root)

            self.assertEqual(errors, [])
            self.assertEqual([item["name"] for item in comparisons], ["validation"])
            self.assertEqual(comparisons[0]["meta"]["season"], "winter")
            self.assertEqual(comparisons[0]["stats"][0]["metric"], "reward")
            summary = comparison_summary(comparisons[0]["rows"])
            self.assertEqual(summary[0]["reward"], -1)
            self.assertIsNone(summary[0]["reward_std"])

            sac = values.replace("ppo_heating", "sac_heating")
            for body, expected in [(sac, []), (f"{values}\n{sac}", comparisons)]:
                with self.subTest(body=body):
                    (comparison / "episodes.csv").write_text(
                        f"{header}\n{body}\n", encoding="utf-8"
                    )
                    load_comparisons.clear()
                    self.assertEqual(load_comparisons(root), (expected, []))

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

    def test_comparison_summary_std_and_pareto_points(self):
        base = {field: 1.0 for field in COMPARISON_NUMERIC_FIELDS}
        rows = [
            {
                **base,
                "controller": "ppo",
                "run": "ppo_s0",
                "scenario": 0,
                "control_start": "12-01",
                "occupancy_seed": 10004,
                "reward": -100.0,
                "energy_kwh": 80.0,
                "occupied_violation_pct": 20.0,
            },
            {
                **base,
                "controller": "ppo",
                "run": "ppo_s0",
                "scenario": 1,
                "control_start": "12-10",
                "occupancy_seed": 10005,
                "reward": -120.0,
                "energy_kwh": 100.0,
                "occupied_violation_pct": 40.0,
            },
            {
                **base,
                "controller": "ppo",
                "run": "ppo_s1",
                "scenario": 0,
                "control_start": "12-01",
                "occupancy_seed": 10004,
                "reward": -140.0,
                "energy_kwh": 120.0,
                "occupied_violation_pct": 30.0,
            },
            {
                **base,
                "controller": "ppo",
                "run": "ppo_s1",
                "scenario": 1,
                "control_start": "12-10",
                "occupancy_seed": 10005,
                "reward": -160.0,
                "energy_kwh": 140.0,
                "occupied_violation_pct": 50.0,
            },
        ]

        summary = comparison_summary(rows)
        self.assertEqual(len(summary), 1)
        self.assertEqual(summary[0]["runs"], 2)
        self.assertEqual(summary[0]["episodes"], 4)
        self.assertAlmostEqual(summary[0]["reward"], -130.0)
        self.assertTrue(isclose(summary[0]["reward_std"], 25.81988897471611, rel_tol=1e-9))

        points = pareto_points(rows, x_metric="energy_kwh", y_metric="occupied_violation_pct")
        self.assertEqual(len(points), 2)
        by_run = {point["run"]: point for point in points}
        self.assertAlmostEqual(by_run["ppo_s0"]["energy_kwh"], 90.0)
        self.assertAlmostEqual(by_run["ppo_s0"]["occupied_violation_pct"], 30.0)
        self.assertAlmostEqual(by_run["ppo_s1"]["energy_kwh"], 130.0)
        self.assertAlmostEqual(by_run["ppo_s1"]["occupied_violation_pct"], 40.0)

    def test_load_comparison_traces_and_build_trace_series(self):
        with TemporaryDirectory() as directory:
            comp_dir = Path(directory)
            traces_dir = comp_dir / "traces"
            traces_dir.mkdir()
            header = (
                "step,end,month,occupants,indoor_c,outdoor_c,co2_ppm,rh_pct,"
                "low_c,high_c,heating,cooling,ventilation,heating_kwh,cooling_dx_kwh,"
                "ventilation_kwh,reward"
            )
            (traces_dir / "rbc__000.csv").write_text(
                f"{header}\n"
                "0,2017-12-01T00:15:00,12,0,19.0,3.0,500.0,45.0,15.0,28.0,1,0,0,0.25,0,0,-0.25\n"
                "96,2017-12-02T00:15:00,12,1,21.0,2.0,750.0,50.0,20.0,23.0,0,0,1,0,0,0.01,-0.01\n",
                encoding="utf-8",
            )
            (traces_dir / "ppo_s0__000.csv").write_text(
                f"{header}\n"
                "0,2017-12-01T00:15:00,12,0,20.0,3.0,500.0,45.0,15.0,28.0,0.5,0,0,0.125,0,0,-0.125\n"
                "96,2017-12-02T00:15:00,12,1,21.5,2.0,740.0,50.0,20.0,23.0,0.5,0,1,0.125,0,0.01,-0.135\n",
                encoding="utf-8",
            )
            (traces_dir / "broken__000.csv").write_text(
                f"{header}\n"
                "0,2017-12-01T00:15:00,12,0,nan,3.0,500.0,45.0,15.0,28.0,1,0,0,0.25,0,0,-0.25\n",
                encoding="utf-8",
            )

            load_comparison_traces.clear()
            traces, errors = load_comparison_traces(
                str(comp_dir), 0, ("rbc", "ppo_s0", "broken")
            )
            self.assertEqual(sorted(traces.keys()), ["ppo_s0", "rbc"])
            self.assertEqual(len(errors), 1)
            self.assertRegex(errors[0], "missing or invalid")

            full = build_trace_series(traces)
            self.assertEqual(full["temperature"]["Hour"], [0.0, 24.0])
            self.assertEqual(full["temperature"]["rbc (°C)"], [19.0, 21.0])
            self.assertEqual(full["temperature"]["ppo_s0 (°C)"], [20.0, 21.5])
            self.assertEqual(full["actions_by_run"]["rbc"]["Heating level"], [1.0, 0.0])

            day1_only = build_trace_series(traces, day_range=(1, 1))
            self.assertEqual(day1_only["temperature"]["Hour"], [0.0])
            self.assertEqual(day1_only["co2"]["rbc (ppm)"], [500.0])


if __name__ == "__main__":
    unittest.main()
