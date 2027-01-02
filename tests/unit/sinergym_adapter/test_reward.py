"""Reward accounting using the real facade and software callbacks."""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ecobuilding.sinergym_adapter import EcoBuildingEnv, Episode, RewardConfig
from ecobuilding.sinergym_adapter.reward import interval_reward
from ecobuilding.sinergym_adapter.transport import Result

from .doubles import WorkerFactory


class RewardTests(unittest.TestCase):
    config = RewardConfig()

    @staticmethod
    def interval(start, *, temperature=22, humidity=50, co2=800, people=1,
                 energy_j=0, action=(2, 2, 1)):
        physical = {
            "diagnostics": {"substep_means": {
                "indoor_c": temperature, "indoor_rh_pct": humidity, "co2_ppm": co2}},
            "indoor": {"indoor_c": temperature, "indoor_rh_pct": humidity, "co2_ppm": co2},
            "occupancy": {"people": people}, "energy": {"total_j": energy_j},
        }
        return Result(1, 0, start, start + timedelta(minutes=15), physical, action, action)

    def heating_cost(self, *, hour=0, minute=0, weekday=2, previous=16, current=18,
                     people=0, weight=1, heating=900_000):
        result = self.interval(datetime(2025, 1, 1, hour, minute), temperature=current,
                               people=people, energy_j=1_800_000)
        result.physical["time"] = {"weekday_api": weekday}
        result.physical["energy"]["heating_j"] = heating
        original, detail = interval_reward(result, None, self.config, previous_temperature=previous)
        self.assertNotIn("unoccupied_heating", detail["weighted"])
        reward, detail = interval_reward(result, None, RewardConfig(unoccupied_heating_weight=weight),
                                         previous_temperature=previous)
        cost = detail["weighted"]["unoccupied_heating"]
        self.assertAlmostEqual(original - reward, cost)
        return cost

    def test_heating_ramp_and_recovery(self):
        for current, expected in ((14, 0), (15, 0), (16.5, .125), (18, .25), (22, .25)):
            self.assertAlmostEqual(self.heating_cost(current=current), expected)
        for previous in (None, 14, 15):
            self.assertEqual(self.heating_cost(previous=previous), 0)
        self.assertEqual(self.heating_cost(people=1), 0)
        self.assertEqual(self.heating_cost(heating=0), 0)
        self.assertEqual(self.heating_cost(weight=.5), .125)
        with self.assertRaises(ValueError):
            RewardConfig(unoccupied_heating_weight=-1)

    def test_heating_uses_simulated_day_and_interval_start(self):
        for day in range(1, 8):
            start, end = (5, 16) if day in (1, 7) else (2, 21)
            for hour, minute, expected in ((start-1, 45, .25), (start, 0, 0),
                                            (end-1, 45, 0), (end, 0, .25), (23, 45, .25)):
                self.assertEqual(self.heating_cost(weekday=day, hour=hour, minute=minute), expected)

    def test_preheat_windows_protect_all_possible_arrivals(self):
        from ecobuilding.occupancy_profiles import Parameters

        params = Parameters()
        for day in range(1, 8):
            weekend = day in (1, 7)
            arrivals = params.weekend_arrival_steps if weekend else params.arrival_steps
            departures = params.weekend_departure_steps if weekend else params.departure_steps
            for slot in range(96):
                protected = min(arrivals) - 16 <= slot < max(departures)
                with self.subTest(day=day, slot=slot):
                    cost = self.heating_cost(weekday=day, hour=slot // 4, minute=15 * (slot % 4),
                                             previous=15.01, current=16.5)
                    self.assertAlmostEqual(cost, 0 if protected else .125)

    def test_five_components_and_weighted_sum(self):
        start = datetime(2025, 1, 1)
        result = self.interval(start, temperature=18, humidity=30, co2=1500, energy_j=900_000)
        reward, detail = interval_reward(result, (0, 1, 0), self.config)
        self.assertEqual(detail["components"], dict(
            energy=0.25, temperature=0.4, co2=0.5, humidity=0.5, action_change=4/6))
        for name, value in dict(energy=0.25, temperature=1.2, co2=1, humidity=0.05,
                                action_change=0.05*4/6).items():
            self.assertAlmostEqual(detail["weighted"][name], value)
        self.assertAlmostEqual(reward, -2.533333333333333)
        self.assertEqual(reward, detail["total"])

    def test_seasons_occupation_and_inclusive_bounds(self):
        for month, season, low, high in ((1,"winter",20,23), (4,"spring",20,26),
                                         (7,"summer",23,26), (10,"autumn",20,26)):
            for people in (0, 1, 2):
                bounds = (low, high) if people else (15, 28)
                for temperature, humidity in zip(bounds, (40, 60), strict=True):
                    with self.subTest(month=month, people=people, temperature=temperature):
                        result = self.interval(datetime(2025, month, 1), temperature=temperature,
                                               people=people, co2=1000, humidity=humidity)
                        reward, detail = interval_reward(result, None, self.config)
                        self.assertEqual(reward, 0)
                        self.assertEqual(detail["constraints"]["season"], season)
                        self.assertEqual(detail["constraints"]["temperature_c"], bounds)
                for temperature in (bounds[0] - 5, bounds[1] + 5):
                    result = self.interval(datetime(2025, month, 1), temperature=temperature,
                                           people=people, co2=2000, humidity=80)
                    _, detail = interval_reward(result, None, self.config)
                    self.assertEqual(detail["weighted"]["temperature"], 3 if people else 0.5)
                    self.assertEqual(detail["components"]["humidity"], 1 if people else 0)
                    self.assertEqual(detail["components"]["co2"], 1 if people else 0)

    def test_unbounded_penalties_and_config(self):
        result = self.interval(datetime(2025, 1, 1), temperature=3, humidity=0, co2=9000,
                               energy_j=3_600_000)
        _, detail = interval_reward(result, None, self.config)
        self.assertEqual(detail["components"]["temperature"], 3.4)
        self.assertEqual(detail["components"]["humidity"], 2)
        self.assertEqual(detail["components"]["co2"], 8)
        _, detail = interval_reward(result, (0, 0, 0), RewardConfig(
            winter_temperature_c=[0, 5], energy_scale_kwh=2, occupied_co2_limit_ppm=8500,
            co2_scale_ppm=500, co2_weight=4, occupied_humidity_pct=(0, 60), action_weight=0))
        self.assertEqual(detail["weighted"], dict(
            energy=0.5, temperature=0, co2=4, humidity=0, action_change=0))
        for settings in (dict(energy_scale_kwh=0), dict(co2_weight=-1),
                         dict(occupied_humidity_pct=(60, 40))):
            with self.assertRaises(ValueError):
                RewardConfig(**settings)

    def test_midnight_uses_actual_interval_month(self):
        for start, before, after in (
                (datetime(2025, 8, 31, 23, 45), "summer", "autumn"),
                (datetime(2025, 11, 30, 23, 45), "autumn", "winter"),
                (datetime(2025, 12, 31, 23, 45), "winter", "winter")):
            result = self.interval(start, temperature=21)
            _, detail = interval_reward(result, None, self.config)
            self.assertEqual(detail["constraints"]["season"], before)
            _, detail = interval_reward(self.interval(result.end, temperature=21), None, self.config)
            self.assertEqual(detail["constraints"]["season"], after)

    def test_current_zone_temperature_drives_state_delta_and_reward_after_reset(self):
        def setup(worker):
            observer = worker.observer
            read = observer._read

            def read_temperatures(keys):
                values = read(keys)
                if "indoor_c" in values:
                    # HVAC reports the previous zone mean until zone reporting completes.
                    index = worker.completed + int(worker.phase == "control")
                    if "people" in values:
                        values["indoor_c"] = (18, 22, 16)[index]
                    else:
                        values["indoor_c"] = (12, 18, 22)[index]
                return values

            observer._read = read_temperatures

        model = Path(__file__).resolve().parents[3] / "models/office_1zone.epJSON"
        with TemporaryDirectory() as directory, patch(
                "ecobuilding.sinergym_adapter.environment.EcoBuildingSimulator", WorkerFactory(setup=setup)):
            root = Path(directory)
            weather = root / "fixture.epw"
            weather.touch()
            env = EcoBuildingEnv(model, weather, root, Episode((12, 10)))
            try:
                for _ in range(2):
                    initial, _ = env.reset(options=dict(occupancy_mode="explicit", occupancy_profile=[1] * 96))
                    self.assertEqual((initial[0], initial[18]), (18, 0))
                    for action, expected in (([2, 0, 0], (22, 4, 0)), ([0, 0, 0], (16, -6, 2.4))):
                        obs, reward, _, _, info = env.step(action)
                        self.assertEqual((obs[0], obs[18]), expected[:2])
                        self.assertAlmostEqual(info["reward"]["weighted"]["temperature"], expected[2])
                        self.assertAlmostEqual(reward, -sum(info["reward"]["weighted"].values()))
            finally:
                env.close()

    def test_facade_reward_alignment_actions_and_reset(self):
        model = Path(__file__).resolve().parents[3] / "models/office_1zone.epJSON"
        factory = WorkerFactory()
        with TemporaryDirectory() as directory, patch(
                "ecobuilding.sinergym_adapter.environment.EcoBuildingSimulator", factory), patch(
                "pyenergyplus.runtime.Runtime.run_energyplus", side_effect=AssertionError("Physical run forbidden")):
            root = Path(directory)
            weather = root / "fixture.epw"
            weather.touch()
            env = EcoBuildingEnv(model, weather, root, Episode((8, 31), days=2))
            try:
                initial, initial_info = env.reset(options=dict(
                    occupancy_mode="explicit", occupancy_profile=[0, 1] + [2] * 190))
                self.assertEqual(initial[8], 1)
                self.assertNotIn("reward", initial_info)
                first, reward, terminated, truncated, info = env.step([2, 2, 2])
                self.assertEqual(first[8], 0)
                self.assertEqual(info["start"], initial_info["end"])
                self.assertEqual(info["reward"]["components"]["action_change"], 0)
                self.assertAlmostEqual(reward, -92700/3600000)
                self.assertFalse(terminated or truncated)

                _, reward, _, _, info = env.step([0, 0, 0])
                self.assertTrue(info["reward"]["constraints"]["occupied"])
                self.assertEqual(info["reward"]["components"]["action_change"], 1)
                self.assertAlmostEqual(reward, -92700/3600000 - 0.05)
                for _ in range(94):
                    _, _, _, _, info = env.step([0, 0, 0])
                self.assertEqual(info["end"], "2025-09-01T00:00:00")
                self.assertEqual(info["reward"]["constraints"]["season"], "summer")
                _, _, _, _, info = env.step([0, 0, 0])
                self.assertEqual(info["reward"]["constraints"]["season"], "autumn")
                env.reset()
                _, _, _, _, info = env.step([2, 2, 2])
                self.assertEqual(info["reward"]["components"]["action_change"], 0)
            finally:
                env.close()
