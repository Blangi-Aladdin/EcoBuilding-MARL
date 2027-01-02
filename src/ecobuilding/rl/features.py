"""Causal features computed only from the unnormalized 20-value state."""

from collections import deque
from datetime import date, timedelta
from math import atan2, tau

import numpy as np
from gymnasium.spaces import Box

from ecobuilding.controllers.rbc import SEASONS, TEMPERATURE_BOUNDS
from ecobuilding.sinergym_adapter.state import STATE_NAMES


EXTRA_NAMES = ("delta_indoor_co2_15min", "delta_indoor_temperature_1h",
               "delta_outdoor_temperature_1h", "time_to_scheduled_occupancy")

MARGIN_NAMES = ("margin_to_low_limit", "margin_to_high_limit", "margin_to_low_limit_heater_off")
HEATER_JUMP_C = 3.5      # fast rise of the air temperature per unit of the heating command (0, 0.5, 1, 2)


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


def observed_month(obs):
    """Month of the decision instant, read from the day-of-year components."""
    return (date(2001, 1, 1) + timedelta(days=_phase(obs, "day_of_year", 365))).month


def comfort_margins(obs):
    """Distances to the seasonal occupied comfort limits, whether or not someone is present."""
    low, high = TEMPERATURE_BOUNDS[SEASONS[observed_month(obs) - 1]]
    indoor = float(obs[STATE_NAMES.index("indoor_temperature")])
    heating = float(obs[STATE_NAMES.index("previous_heating_action")])
    return np.array([indoor - low, high - indoor, indoor - low - HEATER_JUMP_C * heating], dtype=np.float32)


class ObservationHistory:
    """One history per environment or loaded controller, before VecNormalize."""

    def __init__(self, cfg):
        self.enabled = cfg.get("extended_observations", False)
        self.margins = cfg.get("comfort_margins", False)
        self.history = deque(maxlen=4)

    def space(self, base):
        if self.margins:
            inf = np.full(len(MARGIN_NAMES), np.inf, dtype=np.float32)
            base = Box(np.concatenate((base.low, -inf)), np.concatenate((base.high, inf)), dtype=np.float32)
        if not self.enabled:
            return base
        lower = np.array([-np.inf, -np.inf, -np.inf, 0], dtype=np.float32)
        upper = np.array([np.inf, np.inf, np.inf, 4], dtype=np.float32)
        return Box(np.concatenate((base.low, lower)), np.concatenate((base.high, upper)), dtype=np.float32)

    def reset(self):
        self.history.clear()

    def transform(self, obs):
        raw = obs
        if self.margins:
            obs = np.concatenate((raw, comfort_margins(raw)))
        if not self.enabled:
            return obs
        co2 = raw[STATE_NAMES.index("indoor_co2")]
        indoor = raw[STATE_NAMES.index("indoor_temperature")]
        outdoor = raw[STATE_NAMES.index("outdoor_temperature")]
        dc = co2 - self.history[-1][0] if self.history else 0
        delta_in = delta_out = 0
        if len(self.history) == 4:
            _, old_indoor, old_outdoor = self.history[0]
            delta_in, delta_out = indoor - old_indoor, outdoor - old_outdoor
        self.history.append((co2, indoor, outdoor))
        extra = np.array([dc, delta_in, delta_out, scheduled_delay(raw)], dtype=np.float32)
        return np.concatenate((obs, extra))
