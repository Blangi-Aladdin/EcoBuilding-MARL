"""Gymnasium environment of the RL agent: EcoBuildingEnv with four Heating/Cooling levels.

The agent chooses a power level among 0, 25, 50 and 100 % of capacity (configurable subset):
- mode "heating": Discrete(4), cooling kept off;
- mode "thermal": Discrete(7), one signed level (cool 100/50/25 %, off, heat 25/50/100 %),
  so heating and cooling are never requested together.
Ventilation is chosen by the SeasonalRBC CO2 rule (default, identical to the baseline), by the
agent (3 levels) or kept off ("none"). The observation and the reward are those of the qualified MDP.
"""

import shutil
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import gymnasium as gym
import numpy as np

from ecobuilding.controllers import RBCConfig, SeasonalRBC
from ecobuilding.episodes import EpisodePlan
from ecobuilding.sinergym_adapter import EcoBuildingEnv

from .config import EPW, MODEL, outputs, resolve, reward_config
from .evaluation import EpisodeTotals
from .features import ObservationHistory

SEASON_INDEX = {"winter": 0, "spring": 1, "summer": 2, "autumn": 3}
PLAN_SPLITS = {"train": "train", "val": "validation", "validation": "validation", "test": "test"}


def season_of(scenario):
    """Season index (0 winter .. 3 autumn) if the 7 control days share one season, else None."""
    months = {(scenario.date + timedelta(days=i)).month for i in range(scenario.episode_days)}
    indices = {month % 12 // 3 for month in months}
    return next(iter(indices)) if len(indices) == 1 else None


def filter_season(scenarios, season):
    if season != "all":
        names = ("autumn", "winter") if season == "cold" else (season,)
        indices = {SEASON_INDEX[name] for name in names}
        return tuple(s for s in scenarios if season_of(s) in indices)
    return scenarios


def select_scenarios(plan, split, season):
    scenarios = filter_season(plan.scenarios(PLAN_SPLITS[split]), season)
    if not scenarios:
        raise ValueError(f"No {split} episode lies entirely in season {season}")
    return scenarios


def to_qualified(level):
    """Fraction of capacity (0, .25, .5, 1) -> qualified command scale (0, .5, 1, 2), int when integral."""
    value = round(2 * abs(level), 6)
    return int(value) if float(value).is_integer() else value


class ActionMapper:
    """Agent action -> raw (Heating, Cooling, Ventilation) command of the fine-level EcoBuildingEnv."""

    def __init__(self, cfg):
        positive = sorted(float(x) for x in cfg["levels"])
        self.mode, self.continuous, self.ventilation = cfg["mode"], bool(cfg["continuous"]), cfg["ventilation"]
        if self.mode == "heating":
            self.levels = np.array(positive)
        else:
            self.levels = np.array(sorted(-x for x in positive if x > 0) + positive)
        low = 0.0 if self.mode == "heating" else -1.0
        if self.continuous:
            n = 2 if self.ventilation == "agent" else 1
            self.space = gym.spaces.Box(np.array([low, 0.0][:n], np.float32), np.ones(n, np.float32))
        elif self.ventilation == "agent":
            self.space = gym.spaces.MultiDiscrete([len(self.levels), 3])
        elif self.ventilation in (0, 1, 2):
            self.space = gym.spaces.Discrete(len(self.levels))
        else:
            self.space = gym.spaces.Discrete(len(self.levels))
        self.rbc = SeasonalRBC(RBCConfig.load(resolve(cfg["rbc_config"]))) if self.ventilation == "rbc" else None

    def reset(self):
        if self.rbc is not None:
            self.rbc.reset()

    def level(self, action):
        """Signed fraction of capacity requested by the agent (positive = heating)."""
        if self.continuous:
            value = float(np.clip(np.asarray(action, dtype=np.float64).ravel()[0], self.space.low[0], 1.0))
            return float(self.levels[int(np.argmin(np.abs(self.levels - value)))])
        index = int(np.asarray(action).ravel()[0])
        return float(self.levels[index])

    def triple(self, action, observation, info):
        level = self.level(action)
        heating = to_qualified(level) if level > 0 else 0
        cooling = to_qualified(level) if level < 0 else 0
        if self.ventilation == "agent":
            raw = np.asarray(action, dtype=np.float64).ravel()[1]
            ventilation = int(np.clip(round(2 * raw), 0, 2)) if self.continuous else int(raw)
        elif self.ventilation == "rbc":
            ventilation = self.rbc.act(observation, info)[2]      # CO2 rule; its thermostat output is ignored
        elif self.ventilation in (0, 1, 2):
            ventilation = int(self.ventilation)
        else:
            ventilation = 0
        return heating, cooling, ventilation

    def level_of(self, triple):
        """Inverse mapping, for traces: signed fraction of capacity of a raw command."""
        heating, cooling, _ = triple
        return heating / 2 if heating else -cooling / 2


def make_base_env(cfg, output_root, episode, *, fine_levels=True):
    return EcoBuildingEnv(MODEL, EPW, output_root, episode, cooling_setpoint_c=cfg["cooling_setpoint_c"],
                          reward_config=reward_config(cfg), fine_levels=fine_levels)


class ThermalAgentEnv(gym.Env):
    """One EnergyPlus worker. Train: random episode of the season per reset; validation/test: in order."""

    metadata = {"render_modes": []}

    def __init__(self, cfg, split="train", *, cycle=None, keep_outputs=False, work_dir=None):
        super().__init__()
        self.cfg = cfg
        self.scenarios = select_scenarios(EpisodePlan.load(resolve(cfg["episode_plan"])), split, cfg["season"])
        self.cycle = split != "train" if cycle is None else cycle
        self.keep_outputs = keep_outputs
        self.work_dir = Path(work_dir) if work_dir else outputs(cfg)["work"] / f"{split}-{uuid4().hex[:8]}"
        self.mapper = ActionMapper(cfg)
        self.base = make_base_env(cfg, self.work_dir, self.scenarios[0].episode)
        self.action_space = self.mapper.space
        self.features = ObservationHistory(cfg)
        self.observation_space = self.features.space(self.base.observation_space)
        self._index = 0
        self._observation = self._info = self.totals = self.scenario = None

    def _clean(self):
        if not self.keep_outputs and self.work_dir.exists():
            shutil.rmtree(self.work_dir, ignore_errors=True)

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        if self.cycle:
            self.scenario = self.scenarios[self._index % len(self.scenarios)]
            self._index += 1
        else:
            self.scenario = self.scenarios[int(self.np_random.integers(len(self.scenarios)))]
        self.base.close()                    # stop the previous worker before deleting its files
        self._clean()
        self.work_dir.mkdir(parents=True, exist_ok=True)
        observation, info = self.base.reset(seed=int(self.cfg["gym_seed"]), options=self.scenario.reset_options())
        self.mapper.reset()
        self.features.reset()
        self.totals = EpisodeTotals(initial_temperature_c=float(observation[0]))
        self._observation, self._info = observation, info
        return self.features.transform(observation, info), {"control_start": self.scenario.date.strftime("%m-%d"),
                             "occupancy_seed": self.scenario.occupancy_seed}

    def step(self, action):
        command = self.mapper.triple(action, self._observation, self._info)
        observation, reward, terminated, truncated, info = self.base.step(command)
        self.totals.add(info, reward, command)
        self._observation, self._info = observation, info
        compact = {"command": command}
        if terminated or truncated:
            compact["episode_metrics"] = self.totals.summary()
        return self.features.transform(observation, info), reward, terminated, truncated, compact

    def close(self):
        try:
            self.base.close()
        finally:
            self._clean()
