"""Evaluation CLI checks without EnergyPlus or trained agents."""

import io
from types import SimpleNamespace
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ecobuilding.episodes import EpisodePlan
from scripts import evaluate_controllers as compare
from scripts import run_rbc_evaluation as rbc


class EvaluationCLITests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = self.root / "validation.json"
        EpisodePlan.load().write_manifest("validation", self.manifest)
        self.paths = {key: self.root / key for key in ("models", "results", "work")}
        self.enterContext(patch.object(compare, "outputs", return_value=self.paths))
        self.env = self.enterContext(patch.object(compare, "make_base_env", side_effect=AssertionError))
        self.execute = self.enterContext(patch.object(rbc, "execute", side_effect=AssertionError))
        self.enterContext(patch.object(rbc, "EPW", self.manifest))

    def assert_rejected(self, script, args, message):
        with patch("sys.argv", ["evaluate", *args]), patch("sys.stderr", new_callable=io.StringIO) as err:
            with self.assertRaises(SystemExit) as exit_info:
                script.main()
        self.assertEqual(exit_info.exception.code, 2)
        self.assertIn(message, err.getvalue())
        self.env.assert_not_called()
        self.execute.assert_not_called()
        self.assertFalse(self.paths["results"].exists())

    def test_both_scripts_reject_wrong_split_before_simulation(self):
        args = ["--manifest", str(self.manifest), "--split", "test"]
        message = "Manifest split 'validation' does not match --split 'test'"
        self.assert_rejected(compare, args, message)
        self.assert_rejected(rbc, [*args, "--output", str(self.paths["results"])], message)

    def test_missing_model_even_with_rbc_or_another_match(self):
        models = self.paths["models"]
        (models / "valid").mkdir(parents=True)
        (models / "valid" / "final.zip").touch()
        (models / "unfinished").mkdir()
        with patch.object(compare, "AgentController") as agent:
            self.assert_rejected(compare, ["--runs", "missing*"], "missing*")
            self.assert_rejected(compare, ["--runs", "valid", "unfinished*"], "unfinished*")
            agent.assert_called_once_with(models / "valid")

    def test_matching_manifest_allows_rbc_only(self):
        args = ["evaluate", "--manifest", str(self.manifest)]
        with patch("sys.argv", args), patch.object(compare, "AgentController") as agent:
            self.env.side_effect = StopIteration("reached environment creation")
            with self.assertRaisesRegex(StopIteration, "reached environment creation"):
                compare.main()
        agent.assert_not_called()
        self.assertFalse(self.env.call_args.kwargs["fine_levels"])


class RBCExecutionTests(unittest.TestCase):
    def test_occupied_thermal_violation_is_counted_separately(self):
        class FakeEnv:
            def __init__(*_args):
                pass

            def reset(self, **_kwargs):
                observation = SimpleNamespace(tolist=lambda: [0] * 20)
                return observation, {"physical": {}}

            def step(self, _action):
                observation = SimpleNamespace(tolist=lambda: [0] * 20)
                physical = {
                    "time": {"month": 1},
                    "occupancy": {"people": 1},
                    "indoor": {"indoor_c": 19},
                    "diagnostics": {
                        "substep_means": {
                            "indoor_c": 19,
                            "co2_ppm": 800,
                            "indoor_rh_pct": 50,
                        }
                    },
                    "energy": {
                        "total_j": 0,
                        "heating_j": 0,
                        "cooling_dx_j": 0,
                        "ventilation_j": 0,
                    },
                }
                info = {"physical": physical}
                return observation, 0.0, False, True, info

            def close(self):
                pass

        scenario = SimpleNamespace(
            episode=SimpleNamespace(steps=1),
            reset_options=lambda: {},
        )
        controller = SimpleNamespace(reset=lambda: None, act=lambda *_args: (0, 0, 0))
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(rbc, "EcoBuildingEnv", FakeEnv):
                totals = rbc.execute(Path(directory), scenario, controller, 42)
        self.assertEqual(totals["temperature_violation_steps"], 1)
        self.assertEqual(totals["occupied_temperature_violation_steps"], 1)
