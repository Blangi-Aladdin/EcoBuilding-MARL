"""Causal features computed only from the unnormalized 20-value state."""

from collections import deque
from math import atan2, tau

import numpy as np
from gymnasium.spaces import Box

from ecobuilding.sinergym_adapter.state import STATE_NAMES


EXTRA_NAMES = ("delta_indoor_co2_15min", "delta_indoor_temperature_1h",
               "delta_outdoor_temperature_1h", "time_to_scheduled_occupancy",
               "predicted_cooling_load_w", "effective_cooling_speed",
               "ventilation_airflow_m3h", "ventilation_inlet_temperature_c")


def _phase(obs, name, period):
    # Recover the simulated decision clock, including the weekday roll at midnight.
    angle = atan2(obs[STATE_NAMES.index(name + "_sin")], obs[STATE_NAMES.index(name + "_cos")])
    return round(period * angle / tau) % period


def scheduled_delay(obs):
    """Hours to nominal weekday occupancy, capped at four, independent of actual arrivals."""
    if obs[STATE_NAMES.index("occupant_count")] > 0:
        return 0.0
    if _phase(obs, "weekday", 7) < 5:
        hour = _phase(obs, "hour", 96) / 4
        for start, end in ((8, 12), (13, 18)):
            if hour < end:
                return min(4.0, max(0.0, start - hour))
    return 4.0


class ObservationHistory:
    """One history per environment or loaded controller, before VecNormalize."""

    def __init__(self, cfg):
        self.enabled = cfg.get("extended_observations", False)
        self.history = deque(maxlen=4)

    def space(self, base):
        if not self.enabled:
            return base
        lower = np.array([-np.inf, -np.inf, -np.inf, 0,
                          -np.inf, 0, 0, -np.inf], dtype=np.float32)
        upper = np.array([np.inf, np.inf, np.inf, 4,
                          np.inf, 2, np.inf, np.inf], dtype=np.float32)
        return Box(np.concatenate((base.low, lower)), np.concatenate((base.high, upper)), dtype=np.float32)

    def reset(self):
        self.history.clear()

    def transform(self, obs, info=None):
        if not self.enabled:
            return obs
        co2 = obs[STATE_NAMES.index("indoor_co2")]
        indoor = obs[STATE_NAMES.index("indoor_temperature")]
        outdoor = obs[STATE_NAMES.index("outdoor_temperature")]
        dc = co2 - self.history[-1][0] if self.history else 0
        delta_in = delta_out = 0
        if len(self.history) == 4:
            _, old_indoor, old_outdoor = self.history[0]
            delta_in, delta_out = indoor - old_indoor, outdoor - old_outdoor
        self.history.append((co2, indoor, outdoor))
        predicted_load = effective_speed = ventilation_m3h = ventilation_inlet = 0.0
        if isinstance(info, dict):
            physical = info.get("physical")
            if isinstance(physical, dict):
                equipment = physical.get("equipment", {})
                diagnostics = physical.get("diagnostics", {})
                substeps = diagnostics.get("substep_means", {})
                predicted_load = equipment.get("predicted_load_w")
                if predicted_load is None:
                    predicted_load = substeps.get("predicted_load_w", 0.0)
                effective_speed = float(diagnostics.get("cooling_speed_override", 0.0))
                ventilation_m3h = float(equipment.get("vent_m3_h", 0.0))
                ventilation_inlet = float(substeps.get("vent_inlet_c", 0.0))
        extra = np.array([dc, delta_in, delta_out, scheduled_delay(obs),
                          predicted_load if predicted_load is not None else 0.0,
                          effective_speed, ventilation_m3h, ventilation_inlet],
                         dtype=np.float32)
        return np.concatenate((obs, extra))
