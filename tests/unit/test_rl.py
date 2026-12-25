"""RL agent layer (lot 4) checked through the lot 2 simulator doubles: no native EnergyPlus run."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from ecobuilding.episodes import EpisodePlan
from ecobuilding.rl import ActionMapper, ThermalAgentEnv, load_config, run_name, select_scenarios
from ecobuilding.rl.env import make_base_env
from ecobuilding.rl.evaluation import paired_comparison, run_episode, wilcoxon_signed_rank
from sinergym_adapter.doubles import WorkerFactory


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
