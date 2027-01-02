"""Train PPO / SAC agents and load them back as controllers comparable with SeasonalRBC."""

import csv
import pickle
import time
from datetime import datetime
from functools import partial
from importlib.util import find_spec

import yaml
from stable_baselines3 import PPO, SAC
from stable_baselines3.common.callbacks import BaseCallback, EvalCallback
from stable_baselines3.common.logger import configure
from stable_baselines3.common.monitor import Monitor
from stable_baselines3.common.vec_env import DummyVecEnv, SubprocVecEnv, VecNormalize

from ecobuilding.episodes import EpisodePlan

from .config import load_config, outputs, resolve, run_name
from .env import ActionMapper, ThermalAgentEnv, select_scenarios
from .features import ObservationHistory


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

    def __init__(self, run_dir, *, ventilation_override=None):
        self.name = run_dir.name
        self.cfg = load_config(run_dir / "config.yaml")
        if ventilation_override is not None:
            self.cfg = dict(self.cfg)
            self.cfg["ventilation"] = ventilation_override
        cls = PPO if self.cfg["algo"]["name"] == "ppo" else SAC
        self.model = cls.load(run_dir / "final.zip", device="cpu")
        with (run_dir / "vecnorm.pkl").open("rb") as stream:
            self.normalizer = pickle.load(stream)
        self.mapper = ActionMapper(self.cfg)
        self.features = ObservationHistory(self.cfg)

    def reset(self):
        self.mapper.reset()
        self.features.reset()

    def act(self, observation, info=None):
        inputs = self.features.transform(observation, info)
        action, _ = self.model.predict(self.normalizer.normalize_obs(inputs), deterministic=True)
        return self.mapper.triple(action, observation, info)
