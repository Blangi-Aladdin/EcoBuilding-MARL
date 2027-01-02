"""Thermal-oscillation diagnostics for requested commands and measured HVAC effect.

Definitions
-----------
- Requested thermal mode comes from the raw ``(heating, cooling, ventilation)``
  command: ``HEATING`` when heating > 0 and cooling == 0, ``COOLING`` when
  cooling > 0 and heating == 0, ``OFF`` when both are zero. Simultaneous
  heating and cooling is invalid.
- A direct reversal is a transition between consecutive controlled intervals
  of the same episode: ``HEATING -> COOLING`` or ``COOLING -> HEATING``.
  Transitions through ``OFF``, unchanged modes and ventilation-only changes
  are not reversals.
- An alternating run is a maximal sequence of decisions linked by direct
  reversals. ``HEATING, COOLING, HEATING, COOLING`` is one run with three
  reversals over four decisions. ``HEATING, COOLING, OFF, HEATING, COOLING``
  has two runs of one reversal each. Runs never span episodes.
- Physical activity is measured, never inferred from a requested command.
  Heating activity is measured electric heating energy (resistance heater).
  Cooling prefers the measured DX thermal output (``Unitary System Total
  Cooling Rate`` in W, integrated over the zone interval); only when that
  measurement is absent does it fall back to DX electricity
  (``Unitary System Electricity Rate`` in J), explicitly labelled as an
  electricity proxy. Missing measurements stay ``None`` and are counted as
  unavailable, never as zero.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from math import isfinite
from numbers import Integral, Real

KWH = 3_600_000.0
DEFAULT_ENERGY_TOLERANCE_J = 1e-6
DEFAULT_POWER_TOLERANCE_W = 1e-6
DEFAULT_INTERVAL_SECONDS = 900.0


class ThermalMode(str, Enum):
    OFF = "off"
    HEATING = "heating"
    COOLING = "cooling"


def _finite_nonnegative(value, name):
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value) or value < 0:
        raise ValueError(f"{name} must be a finite non-negative number")
    return float(value)


def requested_thermal_mode(heating, cooling):
    """Classify a raw thermal request; reject negative or simultaneous commands."""
    heating = _finite_nonnegative(heating, "heating")
    cooling = _finite_nonnegative(cooling, "cooling")
    if heating > 0 and cooling > 0:
        raise ValueError("Simultaneous heating and cooling")
    if heating > 0:
        return ThermalMode.HEATING
    if cooling > 0:
        return ThermalMode.COOLING
    return ThermalMode.OFF


def is_direct_reversal(previous_mode, current_mode):
    """True for HEATING <-> COOLING transitions, never through OFF."""
    return (
        (previous_mode == ThermalMode.HEATING and current_mode == ThermalMode.COOLING)
        or (previous_mode == ThermalMode.COOLING and current_mode == ThermalMode.HEATING)
    )


def reversal_direction(previous_mode, current_mode):
    """Name the direction of a direct reversal, or ``None``."""
    if previous_mode == ThermalMode.HEATING and current_mode == ThermalMode.COOLING:
        return "heating_to_cooling"
    if previous_mode == ThermalMode.COOLING and current_mode == ThermalMode.HEATING:
        return "cooling_to_heating"
    return None


def cooling_request_without_effect(requested_cooling, cooling_electricity_j,
                                   tolerance_j=DEFAULT_ENERGY_TOLERANCE_J):
    """Electricity-proxy test: requested cooling with no electrical DX consumption.

    Returns ``None`` when the electrical measurement is unavailable so that a
    missing value is never silently treated as zero. Prefer the measured
    thermal output used by :class:`OscillationTracker` when it is available.
    """
    requested_cooling = _finite_nonnegative(requested_cooling, "requested_cooling")
    tolerance_j = _finite_nonnegative(tolerance_j, "tolerance_j")
    if cooling_electricity_j is None:
        return None
    cooling_electricity_j = _finite_nonnegative(cooling_electricity_j, "cooling_electricity_j")
    return requested_cooling > 0 and cooling_electricity_j <= tolerance_j


def _optional_number(mapping, path):
    value = mapping
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, Real) or not isfinite(value):
        raise ValueError(f"Invalid numeric diagnostic field {path}: {value}")
    return float(value)


def _optional_bool(mapping, path):
    value = mapping
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    if value is None:
        return None
    if type(value) is not bool:
        raise ValueError(f"Invalid boolean diagnostic field {path}: {value}")
    return value


def _optional_action(mapping, path):
    value = mapping
    for key in path:
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"Invalid action diagnostic field {path}: {value}")
    return tuple(_finite_nonnegative(x, f"{path[0]} level") for x in value)


def interval_seconds(info, default=DEFAULT_INTERVAL_SECONDS):
    """Controlled interval duration from info timestamps, else the MDP 900 s contract."""
    if isinstance(info, dict):
        try:
            start, end = datetime.fromisoformat(info["start"]), datetime.fromisoformat(info["end"])
        except (KeyError, TypeError, ValueError):
            return float(default)
        seconds = (end - start).total_seconds()
        if isfinite(seconds) and seconds > 0:
            return seconds
    return float(default)


@dataclass(frozen=True)
class PhysicalActivity:
    """Measured physical effect of one completed control interval."""

    heating_j: float | None
    heating_thermal_w: float | None
    heating_thermal_j: float | None
    heating_active: bool | None
    heating_source: str | None
    cooling_electricity_j: float | None
    cooling_thermal_w: float | None
    cooling_thermal_j: float | None
    cooling_active: bool | None
    cooling_source: str | None
    predicted_load_w: float | None
    dx_active: bool | None
    dx_speed_levels: tuple[int, ...] | None
    dx_speed_override: float | None
    dx_availability_schedule: float | None
    hvac_seconds: tuple[float, ...] | None


def physical_activity(info, *, energy_tolerance_j=DEFAULT_ENERGY_TOLERANCE_J,
                      power_tolerance_w=DEFAULT_POWER_TOLERANCE_W):
    """Extract measured HVAC activity; unavailable fields remain ``None``."""
    energy_tolerance_j = _finite_nonnegative(energy_tolerance_j, "energy_tolerance_j")
    power_tolerance_w = _finite_nonnegative(power_tolerance_w, "power_tolerance_w")
    physical = info.get("physical") if isinstance(info, dict) else None
    if not isinstance(physical, dict):
        physical = {}

    heating_j = _optional_number(physical, ("energy", "heating_j"))
    cooling_electricity_j = _optional_number(physical, ("energy", "cooling_dx_j"))
    heating_thermal_w = _optional_number(physical, ("equipment", "heat_convective_w"))
    if heating_thermal_w is None:
        heating_thermal_w = _optional_number(
            physical, ("diagnostics", "substep_means", "heat_convective_w"))
    cooling_thermal_w = _optional_number(physical, ("equipment", "dx_total_w"))
    if cooling_thermal_w is None:
        cooling_thermal_w = _optional_number(
            physical, ("diagnostics", "substep_means", "dx_total_w"))
    zone_seconds = _optional_number(physical, ("time", "zone_seconds"))
    hvac_seconds = physical.get("time", {}).get("hvac_seconds") if isinstance(
        physical.get("time"), dict) else None
    if hvac_seconds is not None:
        if (not isinstance(hvac_seconds, (list, tuple)) or not hvac_seconds
                or any(isinstance(x, bool) or not isinstance(x, Real)
                       or not isfinite(x) or x <= 0 for x in hvac_seconds)):
            raise ValueError("Invalid HVAC substep durations")
        hvac_seconds = tuple(float(x) for x in hvac_seconds)
    if zone_seconds is None and hvac_seconds is not None:
        zone_seconds = sum(hvac_seconds)
    heating_thermal_j = (heating_thermal_w * zone_seconds
                         if heating_thermal_w is not None and zone_seconds is not None else None)
    cooling_thermal_j = (cooling_thermal_w * zone_seconds
                         if cooling_thermal_w is not None and zone_seconds is not None else None)

    heating_active = _optional_bool(physical, ("equipment", "heating_active"))
    if heating_thermal_j is not None:
        heating_active = heating_thermal_j > energy_tolerance_j
        heating_source = "measured_heating_thermal_j"
    elif heating_j is not None:
        heating_active = heating_j > energy_tolerance_j
        heating_source = "heating_electricity_proxy_j"
    else:
        heating_source = "equipment_flag" if heating_active is not None else None

    cooling_active = cooling_source = None
    if cooling_thermal_j is not None:
        cooling_active = cooling_thermal_j > energy_tolerance_j
        cooling_source = "measured_cooling_thermal_j"
    elif cooling_thermal_w is not None:
        cooling_active = cooling_thermal_w > power_tolerance_w
        cooling_source = "measured_cooling_thermal_w"
    elif cooling_electricity_j is not None:
        cooling_active = cooling_electricity_j > energy_tolerance_j
        cooling_source = "cooling_electricity_proxy_j"

    predicted_load_w = _optional_number(physical, ("equipment", "predicted_load_w"))
    if predicted_load_w is None:
        predicted_load_w = _optional_number(
            physical, ("diagnostics", "substep_means", "predicted_load_w"))
    dx_active = _optional_bool(physical, ("equipment", "dx_active"))
    dx_speed_override = _optional_number(physical, ("diagnostics", "cooling_speed_override"))
    dx_availability_schedule = _optional_number(
        physical, ("diagnostics", "api_zone_end", "dx_availability_schedule"))
    dx_speed_levels = physical.get("equipment", {}).get("dx_speed_when_cooling") if isinstance(
        physical.get("equipment"), dict) else None
    if dx_speed_levels is not None:
        if (not isinstance(dx_speed_levels, (list, tuple))
                or any(type(x) is not int or x not in (1, 2) for x in dx_speed_levels)):
            raise ValueError("Invalid active DX speed levels")
        dx_speed_levels = tuple(dx_speed_levels)

    return PhysicalActivity(
        heating_j=heating_j,
        heating_thermal_w=heating_thermal_w,
        heating_thermal_j=heating_thermal_j,
        heating_active=heating_active,
        heating_source=heating_source,
        cooling_electricity_j=cooling_electricity_j,
        cooling_thermal_w=cooling_thermal_w,
        cooling_thermal_j=cooling_thermal_j,
        cooling_active=cooling_active,
        cooling_source=cooling_source,
        predicted_load_w=predicted_load_w,
        dx_active=dx_active,
        dx_speed_levels=dx_speed_levels,
        dx_speed_override=dx_speed_override,
        dx_availability_schedule=dx_availability_schedule,
        hvac_seconds=hvac_seconds,
    )


@dataclass(frozen=True)
class StepAnalysis:
    """Diagnostic classification of one completed control interval."""

    command: tuple
    requested_heating: float
    requested_cooling: float
    requested_ventilation: float
    thermal_mode: ThermalMode
    previous_thermal_mode: ThermalMode | None
    direct_reversal: bool
    reversal_direction: str | None
    activity: PhysicalActivity
    applied_action: tuple | None
    indoor_temperature_c: float | None
    previous_indoor_temperature_c: float | None
    delta_indoor_temperature_c: float | None
    occupants: int | None
    occupied: bool | None


def analyze_step(info, reward, command, previous_temperature_c=None):
    """Classify one interval without mutating episode history."""
    if not isinstance(command, (list, tuple)) or len(command) != 3:
        raise ValueError("HVAC command must contain three components")
    heating, cooling, ventilation = command
    mode = requested_thermal_mode(heating, cooling)
    ventilation = _finite_nonnegative(ventilation, "ventilation")
    physical = info.get("physical") if isinstance(info, dict) else None
    if not isinstance(physical, dict):
        physical = {}

    indoor = _optional_number(physical, ("indoor", "indoor_c"))
    delta = (indoor - previous_temperature_c
             if indoor is not None and previous_temperature_c is not None else None)
    people_value = _optional_number(physical, ("occupancy", "people"))
    if people_value is not None:
        if not people_value.is_integer():
            raise ValueError(f"Non-integer occupant count: {people_value}")
        occupants = int(people_value)
        occupied = occupants > 0
    else:
        occupants = occupied = None

    actions = physical.get("actions")
    applied = None
    if isinstance(actions, dict):
        applied = _optional_action(actions, ("active_action",))
        if applied is None:
            applied = _optional_action(actions, ("last_applied",))

    return StepAnalysis(
        command=tuple(command),
        requested_heating=float(heating),
        requested_cooling=float(cooling),
        requested_ventilation=float(ventilation),
        thermal_mode=mode,
        previous_thermal_mode=None,
        direct_reversal=False,
        reversal_direction=None,
        activity=physical_activity(info),
        applied_action=applied,
        indoor_temperature_c=indoor,
        previous_indoor_temperature_c=previous_temperature_c,
        delta_indoor_temperature_c=delta,
        occupants=occupants,
        occupied=occupied,
    )


BASE_COUNTERS = (
    "heating_request_steps",
    "effective_heating_steps",
    "effective_heating_requests",
    "heating_ineffective_steps",
    "heating_effect_unavailable_steps",
    "cooling_request_steps",
    "effective_cooling_steps",
    "effective_cooling_requests",
    "ineffective_cooling_steps",
    "cooling_effect_unavailable_steps",
    "cooling_activity_unavailable_steps",
    "missing_activity_steps",
    "heating_to_cooling_reversals",
    "cooling_to_heating_reversals",
    "direct_thermal_reversals",
    "effective_heating_to_cooling_reversals",
    "effective_cooling_to_heating_reversals",
    "effective_thermal_reversals",
    "thermal_mode_changes",
    "command_changes",
)

SPLIT_COUNTERS = (
    "heating_request_steps",
    "effective_heating_steps",
    "effective_heating_requests",
    "cooling_request_steps",
    "effective_cooling_steps",
    "effective_cooling_requests",
    "ineffective_cooling_steps",
    "heating_to_cooling_reversals",
    "cooling_to_heating_reversals",
    "direct_thermal_reversals",
    "effective_thermal_reversals",
    "thermal_mode_changes",
    "command_changes",
)

OSCILLATION_METRICS = (
    *BASE_COUNTERS,
    "occupied_cooling_requests",
    "unoccupied_cooling_requests",
    *(f"occupied_{name}" for name in SPLIT_COUNTERS),
    *(f"unoccupied_{name}" for name in SPLIT_COUNTERS),
    "max_consecutive_reversals",
    "alternating_runs",
    "alternating_run_decisions",
    "max_alternating_run_decisions",
    "alternating_run_hours",
    "max_alternating_run_hours",
    "direct_reversal_rate",
    "ineffective_cooling_rate",
    "occupied_direct_reversal_rate",
    "unoccupied_direct_reversal_rate",
    "occupied_ineffective_cooling_rate",
    "unoccupied_ineffective_cooling_rate",
)


class OscillationTracker:
    """Accumulate requested-reversal and measured-activity metrics per episode."""

    def __init__(self, initial_temperature_c=None):
        self._initial_temperature_c = initial_temperature_c
        self.reset()

    def reset(self):
        self._previous_mode = None
        self._previous_command = None
        self._previous_activity = None
        self._previous_temperature_c = self._initial_temperature_c
        self._previous_interval_seconds = DEFAULT_INTERVAL_SECONDS
        self._in_reversal_run = False
        self._current_run_reversals = 0
        self._current_run_decisions = 0
        self._current_run_hours = 0.0
        self.transitions = 0
        self.max_consecutive_reversals = 0
        self.alternating_runs = 0
        self.alternating_run_decisions = 0
        self.max_alternating_run_decisions = 0
        self.alternating_run_hours = 0.0
        self.max_alternating_run_hours = 0.0
        self._counts = {name: 0 for name in BASE_COUNTERS}
        self._buckets = {
            "occupied": {name: 0 for name in BASE_COUNTERS},
            "unoccupied": {name: 0 for name in BASE_COUNTERS},
            "unknown": {name: 0 for name in BASE_COUNTERS},
        }
        self._bucket_steps = {"occupied": 0, "unoccupied": 0, "unknown": 0}

    def _increment(self, name, occupied, amount=1):
        self._counts[name] += amount
        bucket = "occupied" if occupied is True else "unoccupied" if occupied is False else "unknown"
        self._buckets[bucket][name] += amount

    def add(self, info, reward, command):
        """Classify one controlled interval and update episode accumulators."""
        base = analyze_step(info, reward, command, self._previous_temperature_c)
        mode = base.thermal_mode
        previous_mode = self._previous_mode
        reversal = previous_mode is not None and is_direct_reversal(previous_mode, mode)
        direction = reversal_direction(previous_mode, mode) if reversal else None
        analysis = StepAnalysis(
            command=base.command, requested_heating=base.requested_heating,
            requested_cooling=base.requested_cooling,
            requested_ventilation=base.requested_ventilation,
            thermal_mode=mode, previous_thermal_mode=previous_mode,
            direct_reversal=reversal, reversal_direction=direction,
            activity=base.activity, applied_action=base.applied_action,
            indoor_temperature_c=base.indoor_temperature_c,
            previous_indoor_temperature_c=base.previous_indoor_temperature_c,
            delta_indoor_temperature_c=base.delta_indoor_temperature_c,
            occupants=base.occupants, occupied=base.occupied,
        )
        occupied = analysis.occupied
        bucket = "occupied" if occupied is True else "unoccupied" if occupied is False else "unknown"
        self.transitions += 1
        self._bucket_steps[bucket] += 1
        current_seconds = interval_seconds(info)

        if previous_mode is not None and mode != previous_mode:
            self._increment("thermal_mode_changes", occupied)
        if self._previous_command is not None and analysis.command != self._previous_command:
            self._increment("command_changes", occupied)

        if reversal:
            if direction == "heating_to_cooling":
                self._increment("heating_to_cooling_reversals", occupied)
            else:
                self._increment("cooling_to_heating_reversals", occupied)
            self._increment("direct_thermal_reversals", occupied)
            previous_activity = self._previous_activity
            effective = False
            if previous_activity is not None and direction == "heating_to_cooling":
                effective = (previous_activity.heating_active is True
                             and analysis.activity.cooling_active is True)
            elif previous_activity is not None and direction == "cooling_to_heating":
                effective = (previous_activity.cooling_active is True
                             and analysis.activity.heating_active is True)
            if effective:
                self._increment(
                    f"effective_{direction}_reversals", occupied)
                self._increment("effective_thermal_reversals", occupied)
            if self._in_reversal_run:
                self._current_run_reversals += 1
                self._current_run_decisions += 1
                self._current_run_hours += current_seconds / 3600.0
                self.alternating_run_decisions += 1
                self.alternating_run_hours += current_seconds / 3600.0
            else:
                self._in_reversal_run = True
                self.alternating_runs += 1
                self._current_run_reversals = 1
                self._current_run_decisions = 2
                self._current_run_hours = (
                    self._previous_interval_seconds + current_seconds) / 3600.0
                self.alternating_run_decisions += 2
                self.alternating_run_hours += self._current_run_hours
            self.max_consecutive_reversals = max(
                self.max_consecutive_reversals, self._current_run_reversals)
            self.max_alternating_run_decisions = max(
                self.max_alternating_run_decisions, self._current_run_decisions)
            self.max_alternating_run_hours = max(
                self.max_alternating_run_hours, self._current_run_hours)
        else:
            self._in_reversal_run = False
            self._current_run_reversals = 0
            self._current_run_decisions = 0
            self._current_run_hours = 0.0

        activity = analysis.activity
        if activity.cooling_active is None:
            self._increment("cooling_activity_unavailable_steps", occupied)
        if activity.heating_active is None and activity.cooling_active is None:
            self._increment("missing_activity_steps", occupied)

        if activity.heating_active is True:
            self._increment("effective_heating_steps", occupied)
        if activity.cooling_active is True:
            self._increment("effective_cooling_steps", occupied)

        if analysis.requested_heating > 0:
            self._increment("heating_request_steps", occupied)
            if activity.heating_active is True:
                self._increment("effective_heating_requests", occupied)
            elif activity.heating_active is False:
                self._increment("heating_ineffective_steps", occupied)
            else:
                self._increment("heating_effect_unavailable_steps", occupied)

        if analysis.requested_cooling > 0:
            self._increment("cooling_request_steps", occupied)
            if activity.cooling_active is True:
                self._increment("effective_cooling_requests", occupied)
            elif activity.cooling_active is False:
                self._increment("ineffective_cooling_steps", occupied)
            else:
                self._increment("cooling_effect_unavailable_steps", occupied)

        self._previous_mode = mode
        self._previous_command = analysis.command
        self._previous_activity = activity
        self._previous_temperature_c = analysis.indoor_temperature_c
        self._previous_interval_seconds = current_seconds
        return analysis

    def summary(self):
        """Flat episode metrics with absolute counts and normalized rates."""
        out = dict(self._counts)
        for name in SPLIT_COUNTERS:
            out[f"occupied_{name}"] = self._buckets["occupied"][name]
            out[f"unoccupied_{name}"] = self._buckets["unoccupied"][name]
        out["occupied_cooling_requests"] = self._buckets["occupied"]["cooling_request_steps"]
        out["unoccupied_cooling_requests"] = self._buckets["unoccupied"]["cooling_request_steps"]
        out.update(
            max_consecutive_reversals=self.max_consecutive_reversals,
            alternating_runs=self.alternating_runs,
            alternating_run_decisions=self.alternating_run_decisions,
            max_alternating_run_decisions=self.max_alternating_run_decisions,
            alternating_run_hours=self.alternating_run_hours,
            max_alternating_run_hours=self.max_alternating_run_hours,
            direct_reversal_rate=self._counts["direct_thermal_reversals"] / max(self.transitions, 1),
            ineffective_cooling_rate=(
                self._counts["ineffective_cooling_steps"]
                / max(self._counts["cooling_request_steps"], 1)),
            occupied_direct_reversal_rate=(
                self._buckets["occupied"]["direct_thermal_reversals"]
                / max(self._bucket_steps["occupied"], 1)),
            unoccupied_direct_reversal_rate=(
                self._buckets["unoccupied"]["direct_thermal_reversals"]
                / max(self._bucket_steps["unoccupied"], 1)),
            occupied_ineffective_cooling_rate=(
                self._buckets["occupied"]["ineffective_cooling_steps"]
                / max(self._buckets["occupied"]["cooling_request_steps"], 1)),
            unoccupied_ineffective_cooling_rate=(
                self._buckets["unoccupied"]["ineffective_cooling_steps"]
                / max(self._buckets["unoccupied"]["cooling_request_steps"], 1)),
        )
        return out


def _energy_kwh(physical, energy_key, kwh_key):
    value = _optional_number(physical, ("energy", kwh_key))
    if value is not None:
        return value
    value_j = _optional_number(physical, ("energy", energy_key))
    return value_j / KWH if value_j is not None else None


def _violation(value, bounds):
    if value is None or not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
        return None
    low, high = bounds
    if low is None or high is None:
        return None
    return max(0.0, float(low) - value, value - float(high))


def trace_row(analysis, info, reward, *, step):
    """Build one CSV-serializable diagnostic row for the completed interval."""
    physical = info.get("physical") if isinstance(info, dict) else None
    if not isinstance(physical, dict):
        physical = {}
    detail = info.get("reward") if isinstance(info, dict) else None
    if not isinstance(detail, dict):
        detail = {}
    components = detail.get("components") if isinstance(detail.get("components"), dict) else {}
    weighted = detail.get("weighted") if isinstance(detail.get("weighted"), dict) else {}
    constraints = detail.get("constraints") if isinstance(detail.get("constraints"), dict) else {}
    activity = analysis.activity
    applied = analysis.applied_action
    indoor = analysis.indoor_temperature_c
    temperature_bounds = constraints.get("temperature_c")
    temperature_deviation = _violation(indoor, temperature_bounds)
    occupied = analysis.occupied
    co2 = _optional_number(physical, ("diagnostics", "substep_means", "co2_ppm"))
    humidity = _optional_number(physical, ("diagnostics", "substep_means", "indoor_rh_pct"))
    co2_limit = constraints.get("co2_max_ppm")
    humidity_bounds = constraints.get("relative_humidity_pct")
    co2_violation = (co2 > co2_limit if occupied is True and co2 is not None
                     and co2_limit is not None else False if occupied is False else None)
    humidity_violation = (_violation(humidity, humidity_bounds) > 0
                          if occupied is True and humidity is not None
                          and humidity_bounds is not None else False if occupied is False else None)
    cooling_dx_kwh = _energy_kwh(physical, "cooling_dx_j", "cooling_dx_kwh")
    if analysis.requested_cooling > 0:
        if activity.cooling_active is None:
            cooling_request_ineffective = None
        else:
            cooling_request_ineffective = activity.cooling_active is False
    else:
        cooling_request_ineffective = None

    row = {
        "step": step,
        "start": info.get("start") if isinstance(info, dict) else None,
        "end": info.get("end") if isinstance(info, dict) else None,
        "month": _optional_number(physical, ("time", "month")),
        "occupants": analysis.occupants,
        "occupied": occupied,
        "indoor_c": indoor,
        "previous_indoor_c": analysis.previous_indoor_temperature_c,
        "delta_indoor_temperature_c": analysis.delta_indoor_temperature_c,
        "outdoor_c": _optional_number(physical, ("outdoor", "outdoor_c")),
        "co2_ppm": co2,
        "rh_pct": humidity,
        "low_c": temperature_bounds[0] if isinstance(temperature_bounds, (list, tuple))
                 and len(temperature_bounds) == 2 else None,
        "high_c": temperature_bounds[1] if isinstance(temperature_bounds, (list, tuple))
                  and len(temperature_bounds) == 2 else None,
        "heating": analysis.requested_heating,
        "cooling": analysis.requested_cooling,
        "ventilation": analysis.requested_ventilation,
        "applied_heating": applied[0] if applied is not None else None,
        "applied_cooling": applied[1] if applied is not None else None,
        "applied_ventilation": applied[2] if applied is not None else None,
        "thermal_mode": analysis.thermal_mode.value,
        "previous_thermal_mode": (analysis.previous_thermal_mode.value
                                  if analysis.previous_thermal_mode is not None else None),
        "direct_reversal": analysis.direct_reversal,
        "reversal_direction": analysis.reversal_direction,
        "heating_kwh": _energy_kwh(physical, "heating_j", "heating_kwh"),
        "heating_electricity_kwh": _energy_kwh(physical, "heating_j", "heating_kwh"),
        "heating_thermal_w": activity.heating_thermal_w,
        "heating_thermal_kwh": (activity.heating_thermal_j / KWH
                                if activity.heating_thermal_j is not None else None),
        "cooling_dx_kwh": cooling_dx_kwh,
        "cooling_electricity_kwh": cooling_dx_kwh,
        "cooling_thermal_kwh": (activity.cooling_thermal_j / KWH
                                if activity.cooling_thermal_j is not None else None),
        "cooling_thermal_w": activity.cooling_thermal_w,
        "ventilation_kwh": _energy_kwh(physical, "ventilation_j", "ventilation_kwh"),
        "total_kwh": _energy_kwh(physical, "total_j", "total_kwh"),
        "effective_heating": activity.heating_active,
        "effective_cooling": activity.cooling_active,
        "heating_activity_source": activity.heating_source,
        "cooling_activity_source": activity.cooling_source,
        "cooling_request_ineffective": cooling_request_ineffective,
        "predicted_load_w": activity.predicted_load_w,
        "dx_speed_when_cooling": (list(activity.dx_speed_levels)
                                  if activity.dx_speed_levels is not None else None),
        "dx_active": activity.dx_active,
        "dx_speed_override": activity.dx_speed_override,
        "dx_availability_schedule": activity.dx_availability_schedule,
        "active_hvac_substeps": (len(activity.hvac_seconds)
                                 if activity.hvac_seconds is not None else None),
        "hvac_substep_seconds": (list(activity.hvac_seconds)
                                 if activity.hvac_seconds is not None else None),
        "reward": reward,
        "temperature_violation": (temperature_deviation > 0
                                  if temperature_deviation is not None else None),
        "temperature_violation_c": temperature_deviation,
        "co2_violation": co2_violation,
        "humidity_violation": humidity_violation,
        "action_change": components.get("action_change"),
        "reward_energy": weighted.get("energy"),
        "reward_temperature": weighted.get("temperature"),
        "reward_co2": weighted.get("co2"),
        "reward_humidity": weighted.get("humidity"),
        "reward_action_change": weighted.get("action_change"),
        "reward_thermal_reversal": weighted.get("thermal_reversal"),
    }
    return row


__all__ = [
    "DEFAULT_ENERGY_TOLERANCE_J", "DEFAULT_INTERVAL_SECONDS", "DEFAULT_POWER_TOLERANCE_W",
    "OscillationTracker", "OSCILLATION_METRICS", "PhysicalActivity", "StepAnalysis",
    "ThermalMode", "analyze_step", "cooling_request_without_effect", "interval_seconds",
    "is_direct_reversal", "physical_activity", "requested_thermal_mode",
    "reversal_direction", "trace_row",
]
