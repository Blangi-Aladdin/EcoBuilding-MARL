"""Fine-tune one season specialist: least energy for a given weight on the comfort of present occupants.

Starts from a trained 23-observation run and uses Train weeks only. Unlike the MDP reward, nothing is paid for an
empty office above 8 °C. A higher --energy-weight saves more energy and accepts more discomfort.

    python scripts/train_specialist.py --start ppo_thermal_all_obs23_s0 --months 12 1 2 --energy-weight 11 --name cold
"""

import argparse
import pickle
import shutil
import time
from multiprocessing import get_context
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

from ecobuilding.episodes import EpisodePlan
from ecobuilding.rl.config import load_config, outputs, resolve
from ecobuilding.rl.env import ActionMapper, make_base_env
from ecobuilding.rl.features import ObservationHistory

GAMMA, LAMBDA, CLIP = 0.95, 0.5, 0.2
_worker = {}


def specialist_reward(info, energy_weight):
    """Energy, depth and presence of occupied discomfort, and frost protection of the empty office."""
    physical, limits = info["physical"], info["reward"]["constraints"]
    indoor = float(physical["diagnostics"]["substep_means"]["indoor_c"])
    low, high = limits["temperature_c"]
    gap = max(low - indoor, indoor - high, 0.0)
    discomfort = 0.7 * gap + 0.5 * (gap > 0) if limits["occupied"] else 0.125 * energy_weight * max(8.0 - indoor, 0.0)
    return -(energy_weight * physical["energy"]["total_j"] / 3.6e6 + discomfort) / max(1.0, energy_weight / 2)


def logits(layers, x):
    for weight, bias in layers[:-1]:
        x = np.tanh(weight @ x + bias)
    return layers[-1][0] @ x + layers[-1][1]


def rollout(task):
    """One Train week with sampled actions, in its own EnergyPlus worker."""
    cfg, layers, (mean, scale, limit), index, energy_weight, seed = task
    if not _worker:
        _worker.update(plan=EpisodePlan.load(resolve(cfg["episode_plan"])), mapper=ActionMapper(cfg))
    scenario, rng, mapper = _worker["plan"].scenarios("train")[index], np.random.default_rng(seed), _worker["mapper"]
    features, work, steps = ObservationHistory(cfg), Path(mkdtemp(prefix="specialist-")), []
    env = make_base_env(cfg, work / "run", scenario.episode)
    try:
        observation, info = env.reset(seed=int(cfg["gym_seed"]), options=scenario.reset_options())
        mapper.reset()
        done = False
        while not done:
            x = np.clip((features.transform(observation) - mean) / scale, -limit, limit)
            action = int((logits(layers, x) + rng.gumbel(size=mapper.space.n)).argmax())
            observation, _, terminated, truncated, info = env.step(mapper.triple(action, observation, info))
            steps.append((x, action, specialist_reward(info, energy_weight)))
            done = terminated or truncated
    finally:
        env.close()
        shutil.rmtree(work, ignore_errors=True)
    return tuple(np.array(column) for column in zip(*steps))


def advantages(rewards, values):
    result, last = np.zeros_like(values), np.zeros(len(values))
    for t in reversed(range(values.shape[1])):
        following = values[:, min(t + 1, values.shape[1] - 1)]
        last = rewards[:, t] + GAMMA * following - values[:, t] + GAMMA * LAMBDA * last
        result[:, t] = last
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start", required=True, help="run folder name in <outputs>/models, or a path")
    parser.add_argument("--name", required=True, help="name of the new run folder")
    parser.add_argument("--months", type=int, nargs="+", default=list(range(1, 13)))
    parser.add_argument("--energy-weight", type=float, default=11.0)
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--episodes", type=int, default=24, help="Train weeks per iteration")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--learning-rate", type=float, default=3e-4)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    import torch
    from stable_baselines3 import PPO
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    models = outputs(load_config())["models"]
    start = Path(args.start) if Path(args.start).is_dir() else models / args.start
    target = models / args.name
    if target.exists():
        parser.error(f"Run folder already exists: {target}")
    cfg = load_config(start / "config.yaml")
    best = cfg["algo"].get("checkpoint", "final") == "best"
    model = PPO.load(start / ("best.zip" if best else "final.zip"), device="cpu")
    normalizer_path = start / ("best_vecnorm.pkl" if best else "vecnorm.pkl")
    saved = pickle.loads(normalizer_path.read_bytes())                     # kept unchanged during fine-tuning
    normalizer = saved.obs_rms.mean, np.sqrt(saved.obs_rms.var + saved.epsilon), saved.clip_obs
    weeks = [i for i, s in enumerate(EpisodePlan.load(resolve(cfg["episode_plan"])).scenarios("train"))
             if s.date.month in args.months]
    if not weeks:
        parser.error("No Train week starts in these months")
    policy, began = model.policy, time.time()
    optimizer = torch.optim.Adam(policy.parameters(), lr=args.learning_rate, eps=1e-5)

    def layers():
        parts = policy.mlp_extractor.policy_net[0], policy.mlp_extractor.policy_net[2], policy.action_net
        return [(p.weight.detach().double().numpy().copy(), p.bias.detach().double().numpy().copy()) for p in parts]

    with get_context("spawn").Pool(args.workers, maxtasksperchild=40) as pool:
        for iteration in range(args.iterations):
            tasks = [(cfg, layers(), normalizer, int(rng.choice(weeks)), args.energy_weight, int(rng.integers(1 << 30)))
                     for _ in range(args.episodes)]
            x, a, r = (np.stack(column) for column in zip(*pool.map(rollout, tasks, chunksize=1)))
            states = torch.as_tensor(x.reshape(-1, x.shape[-1]), dtype=torch.float32)
            actions = torch.as_tensor(a.reshape(-1))
            with torch.no_grad():
                values, old, _ = policy.evaluate_actions(states, actions)
            values = values.reshape(r.shape).double().numpy()
            gain = advantages(r, values)
            returns = torch.as_tensor((gain + values).reshape(-1), dtype=torch.float32)
            gain = torch.as_tensor(gain.reshape(-1), dtype=torch.float32)
            optimizer.param_groups[0]["lr"] = args.learning_rate * max(1 - iteration / args.iterations, 0.05)
            learn = float(iteration >= 2)                                  # the critic first adapts to the new reward
            for _ in range(10):
                for batch in np.array_split(rng.permutation(len(states)), max(1, len(states) // 336)):
                    value, log_prob, entropy = policy.evaluate_actions(states[batch], actions[batch])
                    g = (gain[batch] - gain[batch].mean()) / (gain[batch].std() + 1e-8)
                    ratio = torch.exp(log_prob - old[batch])
                    surrogate = torch.min(ratio * g, ratio.clamp(1 - CLIP, 1 + CLIP) * g).mean()
                    loss = (0.5 * (value.flatten() - returns[batch]).pow(2).mean()
                            - learn * (surrogate + 0.01 * entropy.mean()))
                    optimizer.zero_grad()
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(policy.parameters(), 0.5)
                    optimizer.step()
            print(f"iteration {iteration + 1}/{args.iterations}  mean weekly reward {r.sum(1).mean():.2f}  "
                  f"{time.time() - began:.0f} s", flush=True)
    target.mkdir(parents=True)
    for zip_name, normalizer_name in (("best.zip", "best_vecnorm.pkl"), ("final.zip", "vecnorm.pkl")):
        model.save(target / zip_name)
        shutil.copyfile(normalizer_path, target / normalizer_name)
    shutil.copyfile(start / "config.yaml", target / "config.yaml")
    print(f"[done] {target}")


if __name__ == "__main__":
    main()
