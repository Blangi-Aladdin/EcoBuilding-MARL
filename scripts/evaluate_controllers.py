"""Compare the seasonal RBC (lot 3) and trained agents on the same Validation or Test manifest.

Every controller runs the same scenarios (date, occupancy seed, gym seed) and the same reward
configuration. The RBC runs on the qualified environment; agents run on the fine-level one.

    python scripts/evaluate_controllers.py --split validation --runs 'ppo_heating_winter_s*' --name winter
    python scripts/evaluate_controllers.py --split test --season all --runs 'ppo_thermal_all_s*' --name final
    python scripts/evaluate_controllers.py --split validation --manifest simulation-outputs/sinergym-runs/validation.json

Writes <outputs>/results/<name>/: episodes.csv, summary.csv, stats.csv, traces/*.csv, meta.json.
"""

import argparse
import glob
import json
import shutil
from hashlib import file_digest
from pathlib import Path

import pandas as pd

from ecobuilding.controllers import RBCConfig, SeasonalRBC
from ecobuilding.episodes import EpisodePlan
from ecobuilding.rl.agent import AgentController
from ecobuilding.rl.config import DEFAULT_CONFIG, EPW, MODEL, SEASONS, load_config, outputs, resolve
from ecobuilding.rl.env import filter_season, make_base_env
from ecobuilding.rl.evaluation import METRICS, paired_comparison, run_episode


def digest(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="reward, seeds and paths used for everyone")
    parser.add_argument("--set", nargs="*", default=[])
    parser.add_argument("--split", choices=("validation", "test"), default="validation")
    parser.add_argument("--season", choices=SEASONS, help="cold = autumn and winter (default: from --config)")
    parser.add_argument("--manifest", type=Path, help="exported manifest to replay (same as run_rbc_evaluation.py)")
    parser.add_argument("--runs", nargs="*", default=[], help="glob patterns of trained runs in <outputs>/models")
    parser.add_argument("--no-rbc", action="store_true", help="do not evaluate the RBC baseline")
    parser.add_argument("--ventilation", choices=("rbc", "agent", "none", "0", "1", "2"),
                        help="diagnostic override of the trained controller ventilation mode")
    parser.add_argument("--name", default=None, help="name of the result folder")
    parser.add_argument("--keep-outputs", action="store_true", help="keep the EnergyPlus output folders")
    args = parser.parse_args()

    cfg = load_config(args.config, args.set)
    season = args.season or cfg["season"]
    plan = EpisodePlan.load(resolve(cfg["episode_plan"]))
    if args.manifest is not None:
        try:
            scenarios = plan.load_manifest(args.manifest, expected_split=args.split)
        except ValueError as exc:
            parser.error(str(exc))
    else:
        scenarios = plan.scenarios(args.split)
    scenarios = filter_season(scenarios, season)
    if not scenarios:
        parser.error(f"No {args.split} scenario lies entirely in season {season}")

    paths = outputs(cfg)
    controllers = [] if args.no_rbc else [("rbc", SeasonalRBC(RBCConfig.load(resolve(cfg["rbc_config"]))))]
    for pattern in args.runs:
        matches = sorted(Path(p) for p in glob.glob(str(paths["models"] / pattern))
                         if (Path(p) / "final.zip").is_file())
        if not matches:
            parser.error(f"No trained model matches --runs {pattern!r} in {paths['models']}")
        for run_dir in matches:
            override = args.ventilation
            if override in ("0", "1", "2"):
                override = int(override)
            label = run_dir.name
            if override is not None:
                label += f"_vent-{override}"
            agent = (AgentController(run_dir)
                     if override is None
                     else AgentController(run_dir, ventilation_override=override))
            controllers.append((
                label,
                agent,
            ))
    if not controllers:
        parser.error("Nothing to evaluate: check --runs (patterns relative to <outputs>/models, quoted)")

    name = args.name or f"{args.split}-{season}"
    out = paths["results"] / name
    if out.exists():
        parser.error(f"Result folder already exists: {out}")
    (out / "traces").mkdir(parents=True)
    rows = []
    for label, controller in controllers:
        fine = getattr(controller, "fine_levels", False)
        for index, scenario in enumerate(scenarios):
            work = paths["work"] / f"eval-{name}" / f"{label}-{index:03d}"
            env = make_base_env(cfg, work, scenario.episode, fine_levels=fine)
            try:
                summary, trace = run_episode(env, controller, scenario, int(cfg["gym_seed"]), trace=True)
            finally:
                env.close()
            if not args.keep_outputs:
                shutil.rmtree(work, ignore_errors=True)
            group = label.rsplit("_s", 1)[0] if label != "rbc" else "rbc"
            rows.append(dict(controller=group, run=label, scenario=index, **summary))
            pd.DataFrame(trace).to_csv(out / "traces" / f"{label}__{index:03d}.csv", index=False)
            print(f"{label:45s} {scenario.date:%m-%d} seed {scenario.occupancy_seed}: "
                  f"reward {summary['reward']:8.2f}  energy {summary['energy_kwh']:7.2f} kWh  "
                  f"occupied violations {summary['occupied_violation_pct']:5.1f} %")

    episodes = pd.DataFrame(rows)
    episodes.to_csv(out / "episodes.csv", index=False)
    summary = episodes.groupby("controller")[list(METRICS)].agg(["mean", "std"])
    summary.to_csv(out / "summary.csv")
    stats = paired_comparison(rows, "rbc") if not args.no_rbc else pd.DataFrame()
    if len(stats):
        stats.to_csv(out / "stats.csv", index=False)
    meta = dict(split=args.split, season=season, scenarios=[s.to_record() for s in scenarios],
                gym_seed=cfg["gym_seed"], reward=cfg.get("reward") or {}, controllers=[c for c, _ in controllers],
                rbc_config=RBCConfig.load(resolve(cfg["rbc_config"])).to_dict(), model_sha256=digest(MODEL),
                weather_sha256=digest(EPW), episode_plan_sha256=digest(resolve(cfg["episode_plan"])))
    (out / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    pd.set_option("display.width", 200)
    print("\nMean per controller:")
    print(episodes.groupby("controller")[["reward", "energy_kwh", "heating_kwh", "cooling_dx_kwh",
                                          "ventilation_kwh", "occupied_violation_pct", "switches"]].mean().round(2))
    if len(stats):
        print(f"\nPaired exact Wilcoxon vs rbc over {len(scenarios)} scenarios "
              f"(smallest possible p = {2 / 2 ** len(scenarios):.3g}):")
        show = stats[stats["metric"].isin(["reward", "energy_kwh", "occupied_violation_pct", "switches"])]
        print(show[["controller", "metric", "mean", "mean_reference", "mean_difference", "p_wilcoxon",
                    "better"]].round(4).to_string(index=False))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
