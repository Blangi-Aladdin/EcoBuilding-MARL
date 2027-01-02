"""Train PPO / SAC agents and load them back as controllers comparable with SeasonalRBC."""

import csv
import pickle
import time
from datetime import datetime
from functools import partial
from importlib.util import find_spec
from pathlib import Path

import yaml
from stable_baselines3 import PPO, SAC
from stable_baselines3.common.callbacks import BaseCallback, EvalCallback
from stable_baselines3.common.logger import configure
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import DummyVecEnv, SubprocVecEnv, VecNormalize

from ecobuilding.episodes import EpisodePlan
from ecobuilding.sinergym_adapter.state import STATE_NAMES

from .config import load_config, outputs, resolve, run_name
from .env import ActionMapper, ThermalAgentEnv, select_scenarios
from .features import ObservationHistory, observed_month


class MetricsCallback(BaseCallback):
    """Log the physical episode metrics (energy per post, comfort, switches) next to the reward."""

    KEYS = ("energy_kwh", "heating_kwh", "cooling_dx_kwh", "ventilation_kwh", "occupied_violation_pct",
            "occupied_degree_hours", "co2_violation_steps", "switches")

    def _on_step(self):
        for info in self.locals["infos"]:
            metrics = info.get("episode_metrics")
            if metrics:
                for key in self.KEYS:
                    self.logger.record_mean(f"metrics/{key}", metrics[key])
        return True


class SaveBestCallback(BaseCallback):
    """Called by EvalCallback on a new best validation reward: keep the model with its own normalizer."""

    def __init__(self, folder):
        super().__init__()
        self.folder = folder

    def _on_step(self):
        self.model.save(self.folder / "best")
        self.model.get_env().save(str(self.folder / "best_vecnorm.pkl"))
        return True


def _make_env(cfg, split, index, run):
    env = ThermalAgentEnv(cfg, split, work_dir=outputs(cfg)["work"] / run / f"{split}-{index}")
    return Monitor(env)


def build_vec_env(cfg, split, n_envs, run, *, training=True):
    """One EnergyPlus worker per process (vec: subproc), as qualified for EcoBuildingEnv."""
    factories = [partial(_make_env, cfg, split, i, run) for i in range(n_envs)]
    if cfg["algo"]["vec"] == "subproc":
        vec = SubprocVecEnv(factories, start_method="forkserver")
    else:
        vec = DummyVecEnv(factories)
    return VecNormalize(vec, norm_obs=True, norm_reward=False, gamma=gamma(cfg), training=training)


def gamma(cfg):
    value = cfg["algo"].get("gamma")
    return float(value) if value is not None else float(EpisodePlan.load(resolve(cfg["episode_plan"])).gamma)


def build_model(cfg, venv, folder):
    a = cfg["algo"]
    common = dict(seed=int(a["seed"]), gamma=gamma(cfg), verbose=0)
    if a["name"] == "ppo":
        params = dict(a["ppo"])
        width = list(params.pop("net_arch"))
        model = PPO("MlpPolicy", venv, policy_kwargs=dict(net_arch=dict(pi=width, vf=width)), **params, **common)
    else:
        model = SAC("MlpPolicy", venv, **a["sac"], **common)
    formats = ["stdout", "csv"] + (["tensorboard"] if find_spec("tensorboard") else [])
    model.set_logger(configure(str(folder), formats))
    return model


def train(cfg, *, force=False):
    """Train one run; returns its name. Outputs: final.zip, vecnorm.pkl, config.yaml, progress.csv."""
    name = run_name(cfg)
    paths = outputs(cfg)
    folder = paths["models"] / name
    if (folder / "final.zip").exists() and not force:
        print(f"[skip] {name} already trained (use --force)")
        return name
    folder.mkdir(parents=True, exist_ok=True)
    a = cfg["algo"]
    n_val = len(select_scenarios(EpisodePlan.load(resolve(cfg["episode_plan"])), "validation", cfg["season"]))
    n_eval = int(a.get("eval_episodes") or n_val)
    venv = build_vec_env(cfg, "train", int(a["n_envs"]), name)
    veval = build_vec_env(cfg, "validation", 1, name, training=False)
    try:
        model = build_model(cfg, venv, folder)
        callbacks = [MetricsCallback(),
                     EvalCallback(veval, n_eval_episodes=n_eval, deterministic=True, log_path=str(folder),
                                  callback_on_new_best=SaveBestCallback(folder),
                                  eval_freq=max(int(a["eval_freq"]) // int(a["n_envs"]), 1))]
        start = time.time()
        model.learn(int(a["total_timesteps"]), callback=callbacks)
        seconds = time.time() - start
        model.save(folder / "final")
        venv.save(str(folder / "vecnorm.pkl"))          # observation statistics: always kept with the model
        (folder / "config.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    finally:
        venv.close()
        veval.close()
    _register(cfg, name, seconds)
    print(f"[done] {name}: {seconds / 60:.1f} min for {a['total_timesteps']} steps")
    return name


def _register(cfg, name, seconds):
    import gymnasium
    import stable_baselines3
    import torch
    from importlib.metadata import version
    log = outputs(cfg)["log"]
    new = not log.exists()
    log.parent.mkdir(parents=True, exist_ok=True)
    a = cfg["algo"]
    with log.open("a", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        if new:
            writer.writerow(["time", "run", "algo", "mode", "season", "ventilation", "levels", "reward", "seed",
                             "steps", "minutes", "steps_per_s", "sinergym", "sb3", "torch", "gymnasium"])
        writer.writerow([datetime.now().isoformat(timespec="seconds"), name, a["name"], cfg["mode"], cfg["season"],
                         cfg["ventilation"], cfg["levels"], cfg.get("reward") or {}, a["seed"], a["total_timesteps"],
                         round(seconds / 60, 1), round(a["total_timesteps"] / max(seconds, 1e-9)), version("sinergym"),
                         stable_baselines3.__version__, torch.__version__, gymnasium.__version__])


class AgentController:
    """A trained run used like SeasonalRBC: reset() and act(observation, info) -> raw command triple."""

    fine_levels = True

    def __init__(self, run_dir):
        self.name = run_dir.name
        self.cfg = load_config(run_dir / "config.yaml")
        cls = PPO if self.cfg["algo"]["name"] == "ppo" else SAC
        best = self.cfg["algo"].get("checkpoint", "final") == "best"
        self.model = cls.load(run_dir / ("best.zip" if best else "final.zip"), device="cpu")
        with (run_dir / ("best_vecnorm.pkl" if best else "vecnorm.pkl")).open("rb") as stream:
            self.normalizer = pickle.load(stream)
        self.mapper = ActionMapper(self.cfg)
        self.features = ObservationHistory(self.cfg)

    def reset(self):
        self.mapper.reset()
        self.features.reset()

    def act(self, observation, info=None):
        inputs = self.features.transform(observation)
        action, _ = self.model.predict(self.normalizer.normalize_obs(inputs), deterministic=True)
        return self.mapper.triple(action, observation, info)


class SeasonalAgentController:
    """Several trained agents used as one controller: each month is handled by its specialist.

    `seasonal.yaml` in the run folder lists the specialists, one sub-folder each:

        cool_summer: {months: []}
        summer: {months: [6, 7, 8], no_cooling_below_c: 26.4, no_heating_above_c: 22.3, cool_room_agent: cool_summer,
                 free_cooling: {occupied_above_c: 25.5, empty_above_c: 26, cooler_outside_by_c: 3.5}}

    The two optional guards (no_cooling_below_c, no_heating_above_c) cancel a command while the room is clearly
    inside the comfort band. `cool_room_agent` names the specialist that decides while the room is below 24 °C.
    `free_cooling` runs the ventilation at full flow while the room is warm and the outside air is cooler: a fixed
    rule added to the CO2 rule, not a learned action.
    """

    fine_levels = True
    COOL_ROOM_C = 24.0
    FREE_COOLING = ("occupied_above_c", "empty_above_c", "cooler_outside_by_c")

    def __init__(self, run_dir):
        run_dir = Path(run_dir)
        plan = yaml.safe_load((run_dir / "seasonal.yaml").read_text(encoding="utf-8"))
        allowed = {"months", "no_cooling_below_c", "no_heating_above_c", "cool_room_agent", "free_cooling"}
        if any(not isinstance(item, dict) or "months" not in item or item.keys() - allowed for item in plan.values()):
            raise ValueError(f"Each specialist needs months and accepts only {sorted(allowed)}")
        if sorted(month for item in plan.values() for month in item["months"]) != list(range(1, 13)):
            raise ValueError("seasonal.yaml must give each month to exactly one specialist")
        if any(item.get("cool_room_agent", name) not in plan for name, item in plan.items()):
            raise ValueError("cool_room_agent must name another specialist of the same file")
        if any(item["free_cooling"].keys() != set(self.FREE_COOLING) for item in plan.values() if "free_cooling" in item):
            raise ValueError(f"free_cooling needs exactly {self.FREE_COOLING}")
        self.name = run_dir.name
        self.by_month = {}
        agents = {name: AgentController(run_dir / name) for name in plan}
        self.agents = list(agents.values())
        for name, item in plan.items():
            agent, cool = agents[name], agents[item.get("cool_room_agent", name)]
            guards = float(item.get("no_cooling_below_c", "-inf")), float(item.get("no_heating_above_c", "inf"))
            free = [float(item["free_cooling"][key]) for key in self.FREE_COOLING] if "free_cooling" in item else None
            self.by_month.update({month: (agent, cool, *guards, free) for month in item["months"]})
        rules = [agent.mapper.rbc for agent in self.agents if agent.mapper.rbc is not None]
        for agent in self.agents:             # one shared CO2 ventilation rule, so a change of month keeps its state
            if agent.mapper.rbc is not None:
                agent.mapper.rbc = rules[0]

    def reset(self):
        for agent in self.agents:
            agent.reset()

    def act(self, observation, info=None):
        agent, cool, no_cooling_below, no_heating_above, free = self.by_month[observed_month(observation)]
        indoor = float(observation[STATE_NAMES.index("indoor_temperature")])
        heating, cooling, ventilation = (cool if indoor < self.COOL_ROOM_C else agent).act(observation, info)
        if heating and indoor >= no_heating_above:
            heating = 0
        if cooling and indoor < no_cooling_below:
            cooling = 0
        if free is not None:
            occupied_above, empty_above, cooler_by = free
            outdoor, people = (float(observation[STATE_NAMES.index(name)]) for name in ("outdoor_temperature", "occupant_count"))
            if indoor >= (occupied_above if people else empty_above) and outdoor <= indoor - cooler_by:
                ventilation = 2
        return heating, cooling, ventilation


def is_run(run_dir):
    return any((run_dir / name).is_file() for name in ("seasonal.yaml", "final.zip", "best.zip"))


def load_controller(run_dir):
    run_dir = Path(run_dir)
    return (SeasonalAgentController if (run_dir / "seasonal.yaml").is_file() else AgentController)(run_dir)
