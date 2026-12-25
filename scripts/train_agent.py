"""Train a PPO or SAC agent on EcoBuildingEnv (four Heating/Cooling levels).

    python scripts/train_agent.py                                             # configs/rl/agent.yaml
    python scripts/train_agent.py --set season=summer mode=thermal
    python scripts/train_agent.py --set season=all mode=thermal algo.total_timesteps=1000000
    python scripts/train_agent.py --set algo.name=sac continuous=true algo.n_envs=1
    python scripts/train_agent.py --set reward.occupied_temperature_weight=6 algo.seed=1
"""

import argparse

from ecobuilding.rl.agent import train
from ecobuilding.rl.config import DEFAULT_CONFIG, load_config


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--set", nargs="*", default=[], help="overrides key=value (nested keys with dots)")
    parser.add_argument("--force", action="store_true", help="retrain even if the run already exists")
    args = parser.parse_args()
    train(load_config(args.config, args.set), force=args.force)


if __name__ == "__main__":
    main()
