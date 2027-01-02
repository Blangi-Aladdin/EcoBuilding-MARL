"""RL agent layer (lot 4) checked through the lot 2 simulator doubles: no native EnergyPlus run."""

import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from ecobuilding.episodes import EpisodePlan
from ecobuilding.rl import ActionMapper, ThermalAgentEnv, load_config, run_name, select_scenarios
from ecobuilding.rl.env import make_base_env
from ecobuilding.rl.features import ObservationHistory, comfort_margins, scheduled_delay
from ecobuilding.rl.evaluation import paired_comparison, run_episode, wilcoxon_signed_rank
from sinergym_adapter.doubles import WorkerFactory


class FeatureTests(unittest.TestCase):
    def test_schedule_uses_simulated_clock_and_observed_presence(self):
        obs = np.zeros(20, dtype=np.float32)
        for day, hour, people, expected in (
                (0, 0, 0, 4), (0, 6.5, 0, 1.5), (1, 7.75, 0, .25), (2, 8, 0, 0),
                (3, 12, 0, 1), (4, 12.25, 0, .75), (4, 13, 0, 0), (4, 18, 0, 4),
                (5, 10, 0, 4), (6, 10, 2, 0), (0, 6, 1, 0), (4, 23.75, 0, 4)):
            with self.subTest(day=day, hour=hour, people=people):
                obs[8] = people
                for index, phase in ((9, hour / 24), (11, day / 7)):
                    obs[index:index + 2] = np.sin(2*np.pi*phase), np.cos(2*np.pi*phase)
                self.assertEqual(scheduled_delay(obs), expected)

    def test_trends_use_only_completed_intervals_and_reset(self):
        history = ObservationHistory({"extended_observations": True})
        obs = np.zeros(20, dtype=np.float32)
        obs[8] = 1
        for i in range(7):
            obs[0], obs[2], obs[3] = 20 + i, 800 - 10*i, 5 - i
            result = history.transform(obs)
            np.testing.assert_array_equal(result[:20], obs)
            np.testing.assert_array_equal(result[20:], [-10 if i else 0, 4 if i >= 4 else 0,
                                                        -4 if i >= 4 else 0, 0])
        history.reset()
        np.testing.assert_array_equal(history.transform(obs)[20:], np.zeros(4))

    def test_legacy_config_and_run_name(self):
        cfg = load_config()
        self.assertFalse(cfg.pop("extended_observations"))
        raw = np.zeros(20, dtype=np.float32)
        self.assertIs(ObservationHistory(cfg).transform(raw), raw)
        self.assertNotEqual(run_name(cfg), run_name(dict(cfg, extended_observations=True)))
        with self.assertRaises(ValueError):
            load_config(overrides=["extended_observations=1"])


class ComfortMarginTests(unittest.TestCase):
    @staticmethod
    def observation(month_day, indoor, heating):
        obs = np.zeros(20, dtype=np.float32)
        phase = 2 * np.pi * ((date(2001, *month_day) - date(2001, 1, 1)).days) / 365
        obs[0], obs[13], obs[14], obs[15] = indoor, np.sin(phase), np.cos(phase), heating
        return obs

    def test_margins_follow_the_season_at_its_boundaries(self):
        for month_day, indoor, heating, expected in (
                ((1, 1), 21, 1, (1, 2, -2.5)), ((2, 28), 19, 0, (-1, 4, -1)), ((3, 1), 19, 0, (-1, 7, -1)),
                ((5, 31), 25, 0, (5, 1, 5)), ((6, 1), 25, 0, (2, 1, 2)), ((8, 31), 22, 2, (-1, 4, -8)),
                ((9, 1), 22, 0, (2, 4, 2)), ((12, 1), 22, 0.5, (2, 1, 0.25))):
            with self.subTest(month_day=month_day):
                np.testing.assert_allclose(comfort_margins(self.observation(month_day, indoor, heating)), expected, atol=1e-5)

    def test_sizes_names_and_validation(self):
        base = ThermalAgentEnv(load_config(), "validation").observation_space
        for settings, size, suffix in (([], 20, ""), (["comfort_margins=true"], 23, "_obs23"),
                                       (["extended_observations=true"], 24, "_obs24"),
                                       (["comfort_margins=true", "extended_observations=true"], 27, "_obs27")):
            with self.subTest(size=size):
                cfg = load_config(overrides=settings)
                history = ObservationHistory(cfg)
                obs = self.observation((1, 1), 20, 0)
                self.assertEqual(history.space(base).shape, (size,))
                self.assertEqual(history.transform(obs).shape, (size,))
                np.testing.assert_array_equal(history.transform(obs)[:20], obs)
                self.assertEqual(run_name(cfg), f"ppo_heating_winter{suffix}_s0")
        for wrong in ("comfort_margins=1", "algo.checkpoint=last"):
            with self.assertRaises(ValueError):
                load_config(overrides=[wrong])


class SeasonalControllerTests(unittest.TestCase):
    def folder(self, root, text):
        (Path(root) / "seasonal.yaml").write_text(text, encoding="utf-8")
        return Path(root)

    def team(self, root, text, command=(1, 0, 1)):
        from ecobuilding.rl import agent as module
        with patch.object(module, "AgentController") as build:
            build.side_effect = lambda path: SimpleNamespace(
                mapper=SimpleNamespace(rbc=None), reset=lambda: None, act=lambda obs, info: (*command[:2], path.name))
            return module.SeasonalAgentController(self.folder(root, text))

    def test_each_month_goes_to_its_specialist(self):
        with tempfile.TemporaryDirectory() as root:
            team = self.team(root, "cold: {months: [12, 1, 2]}\nmild: {months: [3, 4, 5, 6, 7, 8, 9, 10, 11]}\n")
            for month_day, name in (((1, 1), "cold"), ((2, 28), "cold"), ((3, 1), "mild"), ((11, 30), "mild"), ((12, 1), "cold")):
                self.assertEqual(team.act(ComfortMarginTests.observation(month_day, 20, 0)), (1, 0, name))

    def test_guards_cancel_only_needless_commands(self):
        text = "one: {months: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], no_cooling_below_c: 25.5, no_heating_above_c: 19.5}\n"
        for command, indoor, expected in (((0, 0.5), 25.25, (0, 0)), ((0, 0.5), 25.5, (0, 0.5)),
                                          ((2, 0), 19.25, (2, 0)), ((2, 0), 19.5, (0, 0))):
            with self.subTest(command=command, indoor=indoor), tempfile.TemporaryDirectory() as root:
                team = self.team(root, text, command)
                self.assertEqual(team.act(ComfortMarginTests.observation((7, 1), indoor, 0))[:2], expected)

    def test_cool_room_is_left_to_the_named_specialist(self):
        text = "a: {months: [1, 2, 3, 4, 5, 6]}\nb: {months: [7, 8, 9, 10, 11, 12], cool_room_agent: a}\n"
        with tempfile.TemporaryDirectory() as root:
            team = self.team(root, text)
            for month_day, indoor, name in (((7, 1), 23.75, "a"), ((7, 1), 24, "b"), ((6, 1), 30, "a")):
                self.assertEqual(team.act(ComfortMarginTests.observation(month_day, indoor, 0))[2], name)

    def test_free_cooling_needs_a_warm_room_and_cooler_air(self):
        text = ("one: {months: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], "
                "free_cooling: {occupied_above_c: 25.5, empty_above_c: 26, cooler_outside_by_c: 3.5}}\n")
        with tempfile.TemporaryDirectory() as root:
            team = self.team(root, text, (0, 0.5))
            for indoor, outdoor, people, expected in ((25.5, 22, 1, 2), (25.25, 15, 2, "one"), (25.5, 22.25, 1, "one"),
                                                      (25.75, 15, 0, "one"), (26, 22.5, 0, 2)):
                with self.subTest(indoor=indoor, outdoor=outdoor, people=people):
                    obs = ComfortMarginTests.observation((8, 1), indoor, 0)
                    obs[3], obs[8] = outdoor, people
                    self.assertEqual(team.act(obs), (0, 0.5, expected))

    def test_invalid_plans_are_refused(self):
        every = "[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]"
        for text in ("cold: {months: [12, 1, 2]}\n", f"a: {{months: {every}}}\nb: {{months: [1]}}\n",
                     f"a: {{months: {every}, unknown: 1}}\n", f"a: {{months: {every}, cool_room_agent: b}}\n",
                     f"a: {{months: {every}, free_cooling: {{empty_above_c: 26}}}}\n", "a: [1, 2]\n"):
            with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
                self.team(root, text)


class MappingTests(unittest.TestCase):
    def test_four_levels_for_heating_and_signed_seven_for_thermal(self):
        heating = ActionMapper(load_config(overrides=["ventilation=none"]))
        self.assertEqual(heating.space.n, 4)
        self.assertEqual([heating.triple(i, None, None)[:2] for i in range(4)], [(0, 0), (0.5, 0), (1, 0), (2, 0)])
        thermal = ActionMapper(load_config(overrides=["mode=thermal", "ventilation=none"]))
        self.assertEqual(thermal.space.n, 7)
        self.assertEqual([thermal.triple(i, None, None)[:2] for i in range(7)],
                         [(0, 2), (0, 1), (0, 0.5), (0, 0), (0.5, 0), (1, 0), (2, 0)])

    def test_continuous_snaps_to_the_nearest_level_and_agent_ventilation(self):
        mapper = ActionMapper(load_config(overrides=["mode=thermal", "continuous=true", "ventilation=agent"]))
        self.assertEqual(mapper.space.shape, (2,))
        self.assertEqual(mapper.triple(np.array([0.3, 1.0]), None, None), (0.5, 0, 2))
        self.assertEqual(mapper.triple(np.array([-0.8, 0.2]), None, None), (0, 2, 0))
        discrete = ActionMapper(load_config(overrides=["ventilation=agent"]))
        self.assertEqual(list(discrete.space.nvec), [4, 3])
        self.assertEqual(discrete.triple(np.array([1, 2]), None, None), (0.5, 0, 2))

    def test_level_subset_and_validation(self):
        mapper = ActionMapper(load_config(overrides=["levels=[0, 0.5, 1.0]", "ventilation=none"]))
        self.assertEqual(mapper.space.n, 3)
        with self.assertRaises(ValueError):
            load_config(overrides=["levels=[0, 0.3, 1.0]"])
        with self.assertRaises(ValueError):
            load_config(overrides=["algo.name=sac"])                 # SAC needs continuous actions
        with self.assertRaises(TypeError):
            load_config(overrides=["reward.unknown_weight=1"])

    def test_run_names(self):
        self.assertEqual(run_name(load_config()), "ppo_heating_winter_s0")
        self.assertEqual(run_name(load_config(overrides=["algo.name=sac", "continuous=true", "algo.seed=3",
                                                         "reward.occupied_temperature_weight=6"])),
                         "sac_heating_winter_cont_otw6_s3")


class ScenarioAndStatisticsTests(unittest.TestCase):
    def test_cold_is_autumn_and_winter_in_manifest_order(self):
        plan = EpisodePlan.load()
        season = load_config(overrides=["season=cold"])["season"]
        for split, count in (("train", 103), ("validation", 3)):
            expected = select_scenarios(plan, split, "autumn") + select_scenarios(plan, split, "winter")
            cold = select_scenarios(plan, split, season)
            self.assertEqual(len(cold), count)
            self.assertEqual(cold, tuple(s for s in plan.scenarios(split) if s in expected))
        self.assertEqual([s.occupancy_seed for s in cold], [10003, 10004, 10005])

    def test_season_filter_includes_year_end(self):
        plan = EpisodePlan.load()
        winter = select_scenarios(plan, "train", "winter")
        self.assertTrue(all(s.date.month in (12, 1, 2) for s in winter))
        self.assertEqual(select_scenarios(plan, "train", "all"), plan.scenarios("train"))
        self.assertEqual(len(winter), 41)
        self.assertEqual([s.occupancy_seed for s in winter if s.date.strftime("%m-%d") == "12-25"],
                         [80, 137, 156])
        self.assertEqual([s.date.strftime("%m-%d") for s in select_scenarios(plan, "validation", "winter")],
                         ["12-01", "12-10"])
        self.assertEqual(len(select_scenarios(plan, "test", "all")), 10)

    def test_exact_wilcoxon(self):
        self.assertAlmostEqual(wilcoxon_signed_rank(np.arange(1, 7), np.zeros(6)), 0.03125)
        self.assertAlmostEqual(wilcoxon_signed_rank([1, -2, 3, -4, 5], [0] * 5), 0.8125)
        self.assertEqual(wilcoxon_signed_rank([1, 2], [1, 2]), 1.0)


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        weather = self.root / "fixture.epw"
        weather.touch()
        for target, value in (("ecobuilding.rl.env.EPW", weather),
                              ("ecobuilding.sinergym_adapter.environment.EcoBuildingSimulator", WorkerFactory()),
                              ("pyenergyplus.runtime.Runtime.run_energyplus", None)):
            guard = (patch(target, side_effect=AssertionError("Physical run forbidden")) if value is None
                     else patch(target, value))
            guard.start()
            self.addCleanup(guard.stop)
        self.cfg = load_config(overrides=[f"outputs={self.root / 'rl'}"])

    def test_corrected_zone_history_and_heating_penalty_across_resets(self):
        # The HVAC callback still sees the preceding mean. Zone reporting
        # publishes the new one, including the last preparatory interval.
        temperatures = (15, 18, 16.5, 15, 19, 18)

        def setup(worker):
            read = worker.observer._read

            def read_zone(keys):
                values = read(keys)
                if "indoor_c" in values:
                    index = worker.completed + int(worker.phase == "control")
                    if "people" in values:
                        values["indoor_c"] = temperatures[index]
                    else:
                        values["indoor_c"] = temperatures[index - 1] if index else 12
                return values

            worker.observer._read = read_zone

        cfg = dict(self.cfg, season="cold", mode="thermal", ventilation="rbc",
                   extended_observations=True, reward={"unoccupied_heating_weight": 1.0})
        env = ThermalAgentEnv(cfg, "validation")
        self.addCleanup(env.close)
        with patch("ecobuilding.sinergym_adapter.environment.EcoBuildingSimulator", WorkerFactory(setup=setup)):
            for _ in range(2):
                obs, _ = env.reset(seed=42)
                self.assertEqual(obs[0], 15)
                np.testing.assert_array_equal(obs[18:23], np.zeros(5))
                # The double supplies 0.02 kWh of heating per interval.
                for i, penalty in enumerate((0, .01, 0, 0, .02), 1):
                    obs, reward, _, _, _ = env.step(6)
                    self.assertEqual(obs[0], temperatures[i])
                    self.assertEqual(obs[18], temperatures[i] - temperatures[i - 1])
                    self.assertEqual(obs[21], temperatures[i] - temperatures[i - 4] if i >= 4 else 0)
                    self.assertEqual(obs[8], 0)
                    self.assertAlmostEqual(reward, -92700 / 3600000 - penalty)
                    self.assertAlmostEqual(env._info["reward"]["weighted"]["unoccupied_heating"], penalty)

    def test_extended_state_preserves_agent_commands_and_prefix(self):
        env = ThermalAgentEnv(dict(self.cfg, mode="thermal", ventilation="agent",
                                   extended_observations=True), "validation")
        self.addCleanup(env.close)
        self.assertEqual(env.observation_space.shape, (24,))
        self.assertIsNone(env.mapper.rbc)
        self.assertEqual(list(env.action_space.nvec), [7, 3])
        obs, _ = env.reset(seed=0)
        self.assertTrue(env.observation_space.contains(obs))
        for action, command in [([4, 0], (0.5, 0, 0)), ([2, 2], (0, 0.5, 2))]:
            obs, _, _, _, info = env.step(action)
            self.assertTrue(env.observation_space.contains(obs))
            np.testing.assert_array_equal(obs[:20], env._observation)
            self.assertEqual(info["command"], command)

    def test_full_episode_with_rbc_ventilation_and_metrics(self):
        env = ThermalAgentEnv(self.cfg, "validation")
        observation, info = env.reset(seed=0)
        self.assertEqual(observation.shape, (20,))
        self.assertEqual(info["control_start"], "12-01")
        steps, done = 0, False
        while not done:
            observation, reward, terminated, truncated, info = env.step(1)        # heat 25 %
            self.assertEqual(info["command"][:2], (0.5, 0))
            self.assertIn(info["command"][2], (0, 1, 2))
            self.assertEqual(observation[15], 0.5)                              # previous heating level
            steps, done = steps + 1, terminated or truncated
        self.assertEqual(steps, 672)
        metrics = info["episode_metrics"]
        self.assertEqual(metrics["transitions"], 672)
        self.assertGreater(metrics["energy_kwh"], 0)
        env.close()
        self.assertFalse(env.work_dir.exists())

    def test_train_reload_and_evaluate_against_rbc(self):
        from ecobuilding.controllers import SeasonalRBC
        from ecobuilding.rl.agent import AgentController, train
        cfg = load_config(overrides=[f"outputs={self.root / 'rl'}", "algo.vec=dummy", "algo.n_envs=1",
                                     "algo.total_timesteps=1344", "algo.eval_freq=1344", "algo.eval_episodes=1",
                                     "algo.ppo.n_steps=672", "algo.ppo.batch_size=224", "algo.ppo.n_epochs=1"])
        name = train(cfg)
        folder = self.root / "rl" / "models" / name
        for file in ("final.zip", "vecnorm.pkl", "config.yaml", "progress.csv", "evaluations.npz"):
            self.assertTrue((folder / file).exists(), file)
        self.assertTrue((self.root / "rl" / "log.csv").exists())
        scenario = select_scenarios(EpisodePlan.load(), "validation", "winter")[0]
        rows = []
        for label, controller in (("rbc", SeasonalRBC()), (name, AgentController(folder))):
            env = make_base_env(cfg, self.root / "eval" / label, scenario.episode,
                                fine_levels=getattr(controller, "fine_levels", False))
            try:
                summary, trace = run_episode(env, controller, scenario, 42, trace=True)
            finally:
                env.close()
            self.assertEqual(len(trace), 672)
            rows.append(dict(controller=label, run=label, **summary))
        stats = paired_comparison(rows, "rbc")
        self.assertEqual(set(stats["controller"]), {name})


if __name__ == "__main__":
    unittest.main()
