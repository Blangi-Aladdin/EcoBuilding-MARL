"""Experimental DX speed translation synchronized to the HVAC predictor."""
from math import isfinite
from numbers import Integral, Real

from ._cooling_base import CoolingCommand as BaselineCoolingCommand

# Opt-in finer Heating/Cooling levels on the qualified scale (lot 4, RL agents).
# Heating: level / 2 is the power fraction, so 0.5 -> 25 % (500 W).
# Cooling: level is the DX speed value, so 0.5 -> speed 1 at half its cycling ratio.
# The qualified levels 0, 1 and 2 keep exactly the same meaning and actuator writes.
FINE_LEVELS = (0, 0.5, 1, 2)


def normalize_level(value, fine_levels):
    """Return a validated level: int for 0, 1, 2 and float for the fine level 0.5."""
    if fine_levels:
        if (isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value)
                or value not in FINE_LEVELS):
            raise ValueError(f"Fine Heating/Cooling level must be one of {FINE_LEVELS}")
        return int(value) if float(value).is_integer() else float(value)
    if isinstance(value, bool) or not isinstance(value, Integral) or value not in (0, 1, 2):
        raise ValueError("Cooling action must be an integer 0, 1 or 2")
    return int(value)


class CoolingCommand(BaselineCoolingCommand):
    LOAD = ("Zone Predicted Sensible Load to Setpoint Heat Transfer Rate", "OFFICE")

    def __init__(self, exchange, *, setpoint_c, max_heating_setpoint_c, fine_levels=False):
        self._fine_levels = bool(fine_levels)
        super().__init__(exchange, setpoint_c=setpoint_c, max_heating_setpoint_c=max_heating_setpoint_c)

    def initialize(self, state):
        super().initialize(state)
        self._load_handle = self._exchange.get_variable_handle(state, *self.LOAD)
        if self._load_handle < 0:
            self.detach()
            raise RuntimeError(f"DX predictor variable unavailable: {self.LOAD}")

    def detach(self):
        super().detach()
        self._requested = self._speed = 0
        self._load_handle = None

    def apply(self, action):
        action = normalize_level(action, self._fine_levels)
        state, (availability, _, setpoint) = self._binding()
        if action:
            self._exchange.set_actuator_value(state, setpoint, self._setpoint_c)
            self._exchange.set_actuator_value(state, availability, 1)
        else:
            super().apply(0)
            self._speed = 0
        self._requested = action

    @property
    def speed_override(self):
        return self._speed

    @property
    def speed_requested(self):
        """Cooling level requested for the zone, before predictor-based deactivation."""
        return self._requested

    @property
    def speed_used(self):
        """Cooling level currently used by the synchronized speed override."""
        return self._speed

    @property
    def availability_commanded(self):
        return int(self._requested != 0)

    @property
    def setpoint_commanded_c(self):
        # OFF deliberately leaves the actuator/setpoint behavior of the base
        # controller unchanged: no explicit native-setpoint restore is performed.
        return self._setpoint_c if self._requested else None

    def synchronize_speed(self):
        """Use this predictor pass, after load prediction and before unitary simulation."""
        state, (_, speed, _) = self._binding()
        load = self._exchange.get_variable_value(state, self._load_handle)
        if self._exchange.api_error_flag(state):
            raise RuntimeError("EnergyPlus API failed to read the zone predictor")
        target = self._requested if load < 0 else 0
        if target != self._speed:
            if target:
                self._exchange.set_actuator_value(state, speed, target)
            else:
                self._exchange.reset_actuator(state, speed)
            self._speed = target
        return load

    def release(self):
        super().release()
        self._requested = self._speed = 0
