"""One-command check: does the trained PPO beat the RBC on energy and comfort over the Test weeks?

    python scripts/test_ppo_vs_rbc.py
    python scripts/test_ppo_vs_rbc.py --run ppo_thermal_all_obs23_s0
"""

import argparse
import logging
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ.setdefault("OMP_NUM_THREADS", "1")
logging.disable(logging.WARNING)          # hide the simulator's progress messages, keep errors

from ecobuilding.controllers import RBCConfig, SeasonalRBC  # noqa: E402
from ecobuilding.episodes import EpisodePlan  # noqa: E402
from ecobuilding.rl.agent import load_controller  # noqa: E402
from ecobuilding.rl.config import EPW, load_config, outputs, resolve  # noqa: E402
from ecobuilding.rl.env import make_base_env  # noqa: E402
from ecobuilding.rl.evaluation import run_episode  # noqa: E402

KEYS = ("energy_kwh", "occupied_violation_pct")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--run", default="ppo_seasonal_beatsrbc_s0", help="run folder in <outputs>/models, or a path")
    args = parser.parse_args()
    cfg = load_config()
    folder = Path(args.run) if Path(args.run).is_dir() else outputs(cfg)["models"] / args.run
    for path in (folder, EPW):
        if not path.exists():
            sys.exit(f"Missing: {path}")
    weeks = EpisodePlan.load(resolve(cfg["episode_plan"])).scenarios("test")
    controllers = {"RBC": (SeasonalRBC(RBCConfig.load(resolve(cfg["rbc_config"]))), False),
                   "PPO": (load_controller(folder), True)}
    results = {name: [] for name in controllers}

    def line(label, rbc, ppo):
        print(f"{label:<22}{rbc[0]:8.2f} kWh{ppo[0]:8.2f} kWh{rbc[1]:11.0f} %{ppo[1]:11.0f} %", flush=True)

    def mean(name, rows):
        return [sum(results[name][i][key] for i in rows) / len(rows) for key in KEYS]

    print(f"PPO: {folder.name}\n\n{'week of':<22}{'RBC energy':>12}{'PPO energy':>12}{'RBC uncomf.':>13}{'PPO uncomf.':>13}")
    with tempfile.TemporaryDirectory(prefix="ppo-test-") as work:
        for index, week in enumerate(weeks):
            for name, (controller, fine) in controllers.items():
                env = make_base_env(cfg, Path(work) / f"{name}-{index}", week.episode, fine_levels=fine)
                try:
                    results[name].append(run_episode(env, controller, week, int(cfg["gym_seed"]))[0])
                finally:
                    env.close()
            line(f"{week.date:%d %b}", *(mean(name, [index]) for name in ("RBC", "PPO")))
    groups = {"WINTER WEEKS": [i for i, w in enumerate(weeks) if w.date.month in (12, 1, 2)],
              "MILD AND WARM WEEKS": [i for i, w in enumerate(weeks) if w.date.month not in (12, 1, 2)],
              "ALL WEEKS": list(range(len(weeks)))}
    print()
    verdicts = {}
    for label, rows in groups.items():
        rbc, ppo = mean("RBC", rows), mean("PPO", rows)
        line(label, rbc, ppo)
        verdicts[label] = ppo[0] < rbc[0] and ppo[1] < rbc[1]
    print()
    for label, passed in verdicts.items():
        print(f"{label:<22}{'PASS - less energy and less discomfort than the RBC' if passed else 'FAIL'}")
    return 0 if all(verdicts.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
