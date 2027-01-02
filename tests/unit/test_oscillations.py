"""Thermal oscillation diagnostics, optional reversal penalty and trace fields without EnergyPlus."""

import unittest
from datetime import datetime

import numpy as np

from ecobuilding.rl.diagnostics import (
    DEFAULT_INTERVAL_SECONDS,
    OSCILLATION_METRICS,
    OscillationTracker,
    ThermalMode,
    cooling_request_without_effect,
    interval_seconds,
    is_direct_reversal,
    physical_activity,
    requested_thermal_mode,
    reversal_direction,
    trace_row,
)
from ecobuilding.rl.env import ActionMapper
from ecobuilding.rl.config import load_config
from ecobuilding.rl.evaluation import BASE_METRICS, METRICS, EpisodeTotals, paired_comparison
from ecobuilding.sinergym_adapter.reward import RewardConfig, interval_reward, thermal_reversal_cost
from ecobuilding.sinergym_adapter.transport import Result


def make_info(*, indoor_c=20.0, people=1, heating_j=0.0, cooling_electricity_j=0.0,
              heating_thermal_w=None, cooling_thermal_w=0.0, predicted_load_w=-400.0, applied=(1, 0, 0),
              include_energy=True, include_equipment=True):
    physical = {
        "indoor": {"indoor_c": indoor_c, "indoor_rh_pct": 50.0, "co2_ppm": 800.0},
        "occupancy": {"people": people},
        "outdoor": {"outdoor_c": 5.0},
        "diagnostics": {"substep_means": {
            "indoor_rh_pct": 50.0, "co2_ppm": 800.0, "dx_total_w": cooling_thermal_w},
            "cooling_speed_override": 0.0},
        "actions": {"active_action": applied},
        "time": {"zone_seconds": 900.0, "hvac_seconds": [300.0, 600.0], "month": 12},
    }
    if include_energy:
        total = heating_j + cooling_electricity_j + 900.0
        physical["energy"] = {
            "heating_j": heating_j, "cooling_dx_j": cooling_electricity_j,
            "ventilation_j": 900.0, "total_j": total,
            "heating_kwh": heating_j / 3_600_000, "cooling_dx_kwh": cooling_electricity_j / 3_600_000,
            "ventilation_kwh": 900.0 / 3_600_000, "total_kwh": total / 3_600_000,
        }
    if include_equipment:
        physical["equipment"] = {
            "dx_total_w": cooling_thermal_w, "predicted_load_w": predicted_load_w,
            "dx_active": cooling_thermal_w > 0, "dx_speed_when_cooling": [1] if cooling_thermal_w > 0 else [],
        }
        if heating_thermal_w is not None:
            physical["equipment"]["heat_convective_w"] = heating_thermal_w
    return {
        "start": "2006-12-10T00:00:00", "end": "2006-12-10T00:15:00",
        "physical": physical,
        "reward": {
            "components": {"energy": 0.0, "temperature": 0.0, "co2": 0.0,
                           "humidity": 0.0, "action_change": 0.0},
            "weighted": {"energy": 0.0, "temperature": 0.0, "co2": 0.0,
                         "humidity": 0.0, "action_change": 0.0},
            "constraints": {"occupied": people > 0, "temperature_c": (20.0, 23.0),
                            "co2_max_ppm": 1000.0, "relative_humidity_pct": (40.0, 60.0)},
        },
    }


def add(tracker, command, **kwargs):
    return tracker.add(make_info(**kwargs), 0.0, command)


class ModeAndReversalDefinitionTests(unittest.TestCase):
    def test_requested_thermal_mode_and_validation(self):
        self.assertEqual(requested_thermal_mode(1, 0), ThermalMode.HEATING)
        self.assertEqual(requested_thermal_mode(0, 0.5), ThermalMode.COOLING)
        self.assertEqual(requested_thermal_mode(0, 0), ThermalMode.OFF)
        for heating, cooling in ((-1, 0), (0, -0.5), (1, 1), (float("nan"), 0)):
            with self.subTest(heating=heating, cooling=cooling), self.assertRaises(ValueError):
                requested_thermal_mode(heating, cooling)

    def test_direct_reversal_only_between_heating_and_cooling(self):
        for previous, current, expected in (
                (ThermalMode.HEATING, ThermalMode.COOLING, True),
                (ThermalMode.COOLING, ThermalMode.HEATING, True),
                (ThermalMode.HEATING, ThermalMode.OFF, False),
                (ThermalMode.OFF, ThermalMode.COOLING, False),
                (ThermalMode.HEATING, ThermalMode.HEATING, False)):
            with self.subTest(previous=previous, current=current):
                self.assertEqual(is_direct_reversal(previous, current), expected)
        self.assertEqual(reversal_direction(ThermalMode.HEATING, ThermalMode.COOLING),
                         "heating_to_cooling")
        self.assertEqual(reversal_direction(ThermalMode.COOLING, ThermalMode.HEATING),
                         "cooling_to_heating")
        self.assertIsNone(reversal_direction(ThermalMode.HEATING, ThermalMode.OFF))

    def test_tracker_counts_heat_to_cool_once(self):
        tracker = OscillationTracker()
        add(tracker, (1, 0, 0), heating_j=500_000.0)
        add(tracker, (0, 2, 0), cooling_thermal_w=500.0)
        summary = tracker.summary()
        self.assertEqual(summary["heating_to_cooling_reversals"], 1)
        self.assertEqual(summary["cooling_to_heating_reversals"], 0)
        self.assertEqual(summary["direct_thermal_reversals"], 1)
        self.assertEqual(summary["max_consecutive_reversals"], 1)

    def test_tracker_counts_cool_to_heat_once(self):
        tracker = OscillationTracker()
        add(tracker, (0, 1, 0), cooling_thermal_w=500.0)
        add(tracker, (2, 0, 0), heating_j=500_000.0)
        summary = tracker.summary()
        self.assertEqual(summary["heating_to_cooling_reversals"], 0)
        self.assertEqual(summary["cooling_to_heating_reversals"], 1)
        self.assertEqual(summary["direct_thermal_reversals"], 1)

    def test_heat_off_cool_has_no_direct_reversal(self):
        tracker = OscillationTracker()
        add(tracker, (2, 0, 0), heating_j=500_000.0)
        add(tracker, (0, 0, 0))
        add(tracker, (0, 2, 0), cooling_thermal_w=500.0)
        summary = tracker.summary()
        self.assertEqual(summary["direct_thermal_reversals"], 0)
        self.assertEqual(summary["thermal_mode_changes"], 2)
        self.assertEqual(summary["alternating_runs"], 0)

    def test_heat_to_heat_has_no_reversal(self):
        tracker = OscillationTracker()
        add(tracker, (0.5, 0, 0), heating_j=500_000.0)
        add(tracker, (2, 0, 0), heating_j=500_000.0)
        self.assertEqual(tracker.summary()["direct_thermal_reversals"], 0)

    def test_four_step_alternation_has_three_reversals(self):
        tracker = OscillationTracker()
        for command, kwargs in (
                ((2, 0, 0), dict(heating_j=500_000.0)),
                ((0, 2, 0), dict(cooling_thermal_w=500.0)),
                ((2, 0, 0), dict(heating_j=500_000.0)),
                ((0, 2, 0), dict(cooling_thermal_w=500.0))):
            add(tracker, command, **kwargs)
        summary = tracker.summary()
        self.assertEqual(summary["direct_thermal_reversals"], 3)
        self.assertEqual(summary["max_consecutive_reversals"], 3)
        self.assertEqual(summary["alternating_runs"], 1)
        self.assertEqual(summary["alternating_run_decisions"], 4)
        self.assertEqual(summary["max_alternating_run_decisions"], 4)
        self.assertAlmostEqual(summary["alternating_run_hours"], 1.0)

    def test_two_separate_runs_after_off(self):
        tracker = OscillationTracker()
        for command, kwargs in (
                ((2, 0, 0), dict(heating_j=500_000.0)),
                ((0, 2, 0), dict(cooling_thermal_w=500.0)),
                ((0, 0, 0), {}),
                ((2, 0, 0), dict(heating_j=500_000.0)),
                ((0, 2, 0), dict(cooling_thermal_w=500.0))):
            add(tracker, command, **kwargs)
        summary = tracker.summary()
        self.assertEqual(summary["direct_thermal_reversals"], 2)
        self.assertEqual(summary["alternating_runs"], 2)
        self.assertEqual(summary["max_consecutive_reversals"], 1)
        self.assertEqual(summary["alternating_run_decisions"], 4)

    def test_episode_reset_clears_reversal_tracking(self):
        tracker = OscillationTracker(initial_temperature_c=19.0)
        add(tracker, (2, 0, 0), heating_j=500_000.0)
        add(tracker, (0, 2, 0), cooling_thermal_w=500.0)
        self.assertEqual(tracker.summary()["direct_thermal_reversals"], 1)
        tracker.reset()
        self.assertEqual(tracker.summary()["direct_thermal_reversals"], 0)
        self.assertEqual(tracker.summary()["alternating_runs"], 0)
        add(tracker, (2, 0, 0), heating_j=500_000.0)
        self.assertEqual(tracker.summary()["direct_thermal_reversals"], 0)

    def test_ventilation_only_changes_are_not_thermal_reversals(self):
        tracker = OscillationTracker()
        add(tracker, (1, 0, 0), heating_j=500_000.0)
        add(tracker, (1, 0, 2), heating_j=500_000.0)
        add(tracker, (1, 0, 1), heating_j=500_000.0)
        summary = tracker.summary()
        self.assertEqual(summary["direct_thermal_reversals"], 0)
        self.assertEqual(summary["thermal_mode_changes"], 0)
        self.assertEqual(summary["command_changes"], 2)


class PhysicalEffectTests(unittest.TestCase):
    def test_request_without_physical_effect_is_ineffective(self):
        tracker = OscillationTracker()
        add(tracker, (0, 2, 0), cooling_thermal_w=0.0, cooling_electricity_j=1000.0)
        summary = tracker.summary()
        self.assertEqual(summary["cooling_request_steps"], 1)
        self.assertEqual(summary["ineffective_cooling_steps"], 1)
        self.assertEqual(summary["effective_cooling_steps"], 0)
        self.assertEqual(summary["effective_cooling_requests"], 0)

    def test_request_with_physical_effect_is_effective(self):
        tracker = OscillationTracker()
        add(tracker, (0, 2, 0), cooling_thermal_w=500.0, cooling_electricity_j=80_000.0)
        summary = tracker.summary()
        self.assertEqual(summary["cooling_request_steps"], 1)
        self.assertEqual(summary["ineffective_cooling_steps"], 0)
        self.assertEqual(summary["effective_cooling_steps"], 1)
        self.assertEqual(summary["effective_cooling_requests"], 1)
        self.assertEqual(summary["effective_heating_steps"], 0)

    def test_heating_effect_uses_thermal_output_and_labels_electric_fallback(self):
        tracker = OscillationTracker()
        add(tracker, (2, 0, 0), heating_j=500_000.0, heating_thermal_w=900.0)
        add(tracker, (0.5, 0, 0), heating_j=0.0)
        summary = tracker.summary()
        self.assertEqual(summary["heating_request_steps"], 2)
        self.assertEqual(summary["effective_heating_steps"], 1)
        self.assertEqual(summary["effective_heating_requests"], 1)
        self.assertEqual(summary["heating_ineffective_steps"], 1)
        thermal = physical_activity(make_info(heating_j=0.0, heating_thermal_w=900.0))
        self.assertTrue(thermal.heating_active)
        self.assertEqual(thermal.heating_source, "measured_heating_thermal_j")
        self.assertAlmostEqual(thermal.heating_thermal_j, 810_000.0)
        fallback = physical_activity(make_info(heating_j=500_000.0))
        self.assertTrue(fallback.heating_active)
        self.assertEqual(fallback.heating_source, "heating_electricity_proxy_j")

    def test_missing_physical_measurements_are_unavailable_not_zero(self):
        info = make_info(include_energy=False, include_equipment=False)
        info["physical"]["diagnostics"]["substep_means"].pop("dx_total_w")
        activity = physical_activity(info)
        self.assertIsNone(activity.heating_active)
        self.assertIsNone(activity.cooling_active)
        self.assertIsNone(activity.cooling_source)
        self.assertIsNone(cooling_request_without_effect(2, None))
        tracker = OscillationTracker()
        tracker.add(info, 0.0, (0, 2, 0))
        summary = tracker.summary()
        self.assertEqual(summary["cooling_request_steps"], 1)
        self.assertEqual(summary["ineffective_cooling_steps"], 0)
        self.assertEqual(summary["effective_cooling_steps"], 0)
        self.assertEqual(summary["cooling_effect_unavailable_steps"], 1)
        self.assertEqual(summary["missing_activity_steps"], 1)

    def test_electricity_is_explicit_proxy_when_thermal_output_missing(self):
        info = make_info(cooling_electricity_j=100_000.0, include_equipment=False)
        info["physical"]["diagnostics"]["substep_means"].pop("dx_total_w")
        activity = physical_activity(info)
        self.assertTrue(activity.cooling_active)
        self.assertEqual(activity.cooling_source, "cooling_electricity_proxy_j")
        self.assertIsNone(activity.cooling_thermal_j)
        info_zero = make_info(cooling_electricity_j=0.0, include_equipment=False)
        info_zero["physical"]["diagnostics"]["substep_means"].pop("dx_total_w")
        self.assertFalse(physical_activity(info_zero).cooling_active)
        self.assertTrue(cooling_request_without_effect(2, 0.0))

    def test_occupied_and_unoccupied_statistics_are_separate(self):
        tracker = OscillationTracker()
        add(tracker, (0, 2, 0), people=1, cooling_thermal_w=0.0)
        add(tracker, (0, 2, 0), people=0, cooling_thermal_w=500.0)
        summary = tracker.summary()
        self.assertEqual(summary["occupied_cooling_requests"], 1)
        self.assertEqual(summary["unoccupied_cooling_requests"], 1)
        self.assertEqual(summary["occupied_ineffective_cooling_steps"], 1)
        self.assertEqual(summary["unoccupied_ineffective_cooling_steps"], 0)
        self.assertEqual(summary["occupied_effective_cooling_steps"], 0)
        self.assertEqual(summary["unoccupied_effective_cooling_steps"], 1)
        self.assertEqual(summary["occupied_ineffective_cooling_rate"], 1.0)
        self.assertEqual(summary["unoccupied_ineffective_cooling_rate"], 0.0)


class ActionMappingAndAlignmentTests(unittest.TestCase):
    def test_action_mapping_remains_correct_for_all_levels(self):
        heating = ActionMapper(load_config(overrides=["ventilation=none"]))
        self.assertEqual([heating.triple(i, None, None) for i in range(4)],
                         [(0, 0, 0), (0.5, 0, 0), (1, 0, 0), (2, 0, 0)])
        thermal = ActionMapper(load_config(overrides=["mode=thermal", "ventilation=none"]))
        self.assertEqual([thermal.triple(i, None, None) for i in range(7)],
                         [(0, 2, 0), (0, 1, 0), (0, 0.5, 0), (0, 0, 0),
                          (0.5, 0, 0), (1, 0, 0), (2, 0, 0)])
        agent_vent = ActionMapper(load_config(overrides=["ventilation=agent"]))
        self.assertEqual(agent_vent.triple(np.array([2, 2]), None, None), (1, 0, 2))
        for action in ((0, 0, 0), (2, 0, 1), (0, 2, 2), (0.5, 0, 0), (0, 0.5, 2)):
            heating_level, cooling_level, _ = action
            self.assertTrue(heating_level == 0 or cooling_level == 0)

    def test_trace_row_exposes_aligned_temperatures_and_activity(self):
        tracker = OscillationTracker(initial_temperature_c=19.0)
        info = make_info(indoor_c=21.0, heating_j=500_000.0, heating_thermal_w=900.0,
                         applied=(2, 0, 0),
                         predicted_load_w=1500.0)
        analysis = tracker.add(info, -0.25, (2, 0, 0))
        row = trace_row(analysis, info, -0.25, step=0)
        self.assertEqual(row["indoor_c"], 21.0)
        self.assertEqual(row["previous_indoor_c"], 19.0)
        self.assertAlmostEqual(row["delta_indoor_temperature_c"], 2.0)
        self.assertEqual(row["thermal_mode"], "heating")
        self.assertEqual((row["applied_heating"], row["applied_cooling"]), (2.0, 0.0))
        self.assertTrue(row["effective_heating"])
        self.assertFalse(row["effective_cooling"])
        self.assertEqual(row["heating_activity_source"], "measured_heating_thermal_j")
        self.assertEqual(row["cooling_activity_source"], "measured_cooling_thermal_j")
        self.assertAlmostEqual(row["heating_kwh"], 500_000.0 / 3_600_000)
        self.assertAlmostEqual(row["heating_electricity_kwh"], 500_000.0 / 3_600_000)
        self.assertAlmostEqual(row["heating_thermal_kwh"], 810_000.0 / 3_600_000)
        self.assertAlmostEqual(row["cooling_thermal_kwh"], 0.0)
        self.assertEqual(row["predicted_load_w"], 1500.0)
        self.assertEqual(row["active_hvac_substeps"], 2)
        for name in ("reward", "reward_energy", "reward_temperature", "reward_co2",
                     "reward_humidity", "reward_action_change", "temperature_violation",
                     "co2_violation", "humidity_violation"):
            self.assertIn(name, row)
        self.assertFalse(row["temperature_violation"])
        self.assertFalse(row["co2_violation"])
        self.assertFalse(row["humidity_violation"])

    def test_evaluation_summary_and_metrics_include_existing_and_oscillation_keys(self):
        totals = EpisodeTotals(initial_temperature_c=20.0)
        info = make_info(indoor_c=21.0, people=1, heating_j=500_000.0,
                         heating_thermal_w=900.0, applied=(2, 0, 0))
        info["reward"] = {
            "components": {"energy": 0.1, "temperature": 0.0, "co2": 0.0,
                           "humidity": 0.0, "action_change": 0.0},
            "weighted": {"energy": 0.1, "temperature": 0.0, "co2": 0.0,
                         "humidity": 0.0, "action_change": 0.0},
            "constraints": info["reward"]["constraints"],
            "total": -0.1,
        }
        totals.add(info, -0.1, (2, 0, 0))
        summary = totals.summary()
        self.assertTrue(set(BASE_METRICS) <= set(summary))
        self.assertTrue(set(OSCILLATION_METRICS) <= set(summary))
        self.assertEqual(summary["transitions"], 1)
        self.assertEqual(summary["heating_kwh"], 500_000.0 / 3_600_000)
        self.assertAlmostEqual(summary["heating_thermal_kwh"], 810_000.0 / 3_600_000)
        self.assertEqual(summary["heating_thermal_measured_steps"], 1)
        self.assertEqual(summary["direct_thermal_reversals"], 0)
        self.assertIn("direct_thermal_reversals", METRICS)
        rows = [dict(controller="a", control_start="12-10", occupancy_seed=0, **summary)]
        rows.append(dict(controller="b", control_start="12-10", occupancy_seed=0, **summary))
        stats = paired_comparison(rows, "a")
        self.assertEqual(set(stats["metric"]), set(METRICS))
        self.assertEqual(stats["n_scenarios"].unique().tolist(), [1])

    def test_reward_alignment_and_optional_reversal_penalty(self):
        result = Result(1, 0, datetime(2006, 12, 10, 0, 0),
                        datetime(2006, 12, 10, 0, 15),
                        make_info(indoor_c=21.0, heating_j=0.0)["physical"],
                        (0, 2, 0), (0, 2, 0))
        default = RewardConfig()
        reward_default, detail_default = interval_reward(result, (2, 0, 0), default)
        reward_zero, detail_zero = interval_reward(
            result, (2, 0, 0), RewardConfig(thermal_reversal_weight=0.0))
        self.assertEqual(reward_default, reward_zero)
        self.assertEqual(detail_default["weighted"], detail_zero["weighted"])
        self.assertNotIn("thermal_reversal", detail_default["weighted"])
        self.assertEqual(thermal_reversal_cost(None, (0, 2, 0)), 0.0)
        self.assertEqual(thermal_reversal_cost((2, 0, 0), (0, 2, 0)), 1.0)
        self.assertEqual(thermal_reversal_cost((0, 2, 0), (2, 0, 0)), 1.0)
        self.assertEqual(thermal_reversal_cost((2, 0, 0), (0, 0, 0)), 0.0)
        self.assertEqual(thermal_reversal_cost((0, 0, 0), (0, 2, 0)), 0.0)
        reward_reversal, detail_reversal = interval_reward(
            result, (2, 0, 0), RewardConfig(thermal_reversal_weight=0.75))
        self.assertEqual(detail_reversal["components"]["thermal_reversal"], 1.0)
        self.assertEqual(detail_reversal["weighted"]["thermal_reversal"], 0.75)
        self.assertAlmostEqual(reward_reversal, reward_default - 0.75)
        self.assertAlmostEqual(
            reward_reversal, -sum(detail_reversal["weighted"].values()))
        reward_first, detail_first = interval_reward(
            result, None, RewardConfig(thermal_reversal_weight=0.75))
        reward_first_default, _ = interval_reward(result, None, default)
        self.assertEqual(detail_first["components"]["thermal_reversal"], 0.0)
        self.assertEqual(reward_first, reward_first_default)
        with self.assertRaises(ValueError):
            RewardConfig(thermal_reversal_weight=-1.0)
        with self.assertRaises(ValueError):
            RewardConfig(thermal_reversal_weight=float("nan"))

    def test_interval_duration_uses_timestamps_and_mdp_contract(self):
        info = make_info()
        self.assertEqual(interval_seconds(info), 900.0)
        self.assertEqual(interval_seconds({}), DEFAULT_INTERVAL_SECONDS)
        self.assertEqual(DEFAULT_INTERVAL_SECONDS, 900.0)

    def test_episode_metrics_logged_include_oscillation_keys(self):
        from ecobuilding.rl.agent import MetricsCallback
        self.assertIn("switches", MetricsCallback.KEYS)


if __name__ == "__main__":
    unittest.main()
