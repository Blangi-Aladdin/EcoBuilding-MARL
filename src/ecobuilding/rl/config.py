"""YAML configuration of the RL agents, command-line overrides and run names."""

from pathlib import Path

import yaml

from ecobuilding.sinergym_adapter import RewardConfig

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CONFIG = ROOT / "configs/rl/agent.yaml"
MODEL = ROOT / "models/office_1zone.epJSON"
EPW = ROOT / "models/weather/FRA_BF_Belfort.Fontaine.072960_TMYx.2011-2025.epw"
SEASONS = ("winter", "spring", "summer", "autumn", "cold", "all")


def resolve(path):
    path = Path(path)
    return path if path.is_absolute() else ROOT / path


def _value(text):
    value = yaml.safe_load(text)
    if isinstance(value, str):
        try:
            return float(value)            # YAML 1.1 reads 3e-4 as a string
        except ValueError:
            pass
    return value


def load_config(path=DEFAULT_CONFIG, overrides=()):
    cfg = yaml.safe_load(resolve(path).read_text(encoding="utf-8"))
    for item in overrides or ():
        if "=" not in item:
            raise ValueError(f"Override must look like key=value: {item}")
        key, text = item.split("=", 1)
        *parents, last = key.split(".")
        node = cfg
        for name in parents:
            node = node.setdefault(name, {})
        node[last] = _value(text)
    validate(cfg)
    return cfg


def validate(cfg):
    if not isinstance(cfg.get("extended_observations", False), bool):
        raise ValueError("extended_observations must be a boolean")
    if not isinstance(cfg.get("comfort_margins", False), bool):
        raise ValueError("comfort_margins must be a boolean")
    if cfg["algo"].get("checkpoint", "final") not in ("final", "best"):
        raise ValueError("algo.checkpoint must be final or best")
    if cfg["season"] not in SEASONS:
        raise ValueError(f"season must be one of {SEASONS}")
    if cfg["mode"] not in ("heating", "thermal"):
        raise ValueError("mode must be heating or thermal")
    if cfg["ventilation"] not in ("rbc", "agent", "none"):
        raise ValueError("ventilation must be rbc, agent or none (not off: YAML reads off as false)")
    levels = sorted(float(x) for x in cfg["levels"])
    if not levels or levels[0] != 0 or not set(levels) <= {0.0, 0.25, 0.5, 1.0}:
        raise ValueError("levels must contain 0 and only 0, 0.25, 0.5 or 1.0 (the actuators' fine levels)")
    if cfg["algo"]["name"] not in ("ppo", "sac"):
        raise ValueError("algo.name must be ppo or sac")
    if cfg["algo"]["name"] == "sac" and not cfg["continuous"]:
        raise ValueError("SAC needs continuous: true")
    reward_config(cfg)                     # unknown RewardConfig keys fail early


def reward_config(cfg):
    values = {key: tuple(value) if isinstance(value, list) else value
              for key, value in (cfg.get("reward") or {}).items()}
    return RewardConfig(**values)


def _abbreviation(key):
    return "".join(word[0] for word in key.split("_"))


def run_name(cfg):
    """Deterministic name: every setting that changes the experiment appears in it."""
    name = f"{cfg['algo']['name']}_{cfg['mode']}_{cfg['season']}"
    if cfg["continuous"]:
        name += "_cont"
    if sorted(float(x) for x in cfg["levels"]) != [0.0, 0.25, 0.5, 1.0]:
        name += "_lv" + "-".join(f"{float(x):g}" for x in sorted(cfg["levels"]))
    if cfg["ventilation"] != "rbc":
        name += f"_vent-{cfg['ventilation']}"
    size = 20 + 3 * bool(cfg.get("comfort_margins")) + 4 * bool(cfg.get("extended_observations"))
    if size > 20:
        name += f"_obs{size}"
    for key, value in sorted((cfg.get("reward") or {}).items()):
        name += f"_{_abbreviation(key)}{value:g}" if isinstance(value, (int, float)) else f"_{_abbreviation(key)}"
    if cfg.get("tag"):
        name += f"_{cfg['tag']}"
    return name + f"_s{int(cfg['algo']['seed'])}"


def outputs(cfg):
    root = resolve(cfg["outputs"])
    return {"root": root, "models": root / "models", "work": root / "work", "results": root / "results",
            "figures": root / "figures", "log": root / "log.csv"}
