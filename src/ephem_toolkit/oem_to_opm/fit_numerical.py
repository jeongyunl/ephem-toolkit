"""Shared validation and configuration for numerical arc fitting.

The optimizer is intentionally separate from this boundary so OEM, OMM, and
TLE wrappers can share validation before the numerical propagator is invoked.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Sequence

import numpy as np

from ephem_toolkit.propagate_orbit.constants import (
    DEFAULT_CUBESAT_AVERAGE_PROJECTION_AREA_M2,
    DEFAULT_EARTH_SPHERICAL_HARMONIC_GRAVITY_DEGREE,
    DEFAULT_EARTH_SPHERICAL_HARMONIC_GRAVITY_ORDER,
    DEFAULT_INTEGRATOR_STEP_SIZE_S,
    DEFAULT_SATELLITE_DRAG_COEFFICIENT,
    DEFAULT_SATELLITE_MASS_KG,
    DEFAULT_SATELLITE_RADIATION_PRESSURE_COEFFICIENT,
)
import ephem_toolkit.core.time_utils as time_utils
from . import fit_common

DEFAULT_INTEGRATOR_METHOD: str = "rkdp_87"
"""Default adaptive integrator for numerical fitting."""

SUPPORTED_FIT_MODELS: tuple[str, ...] = ("two-body", "numerical")
"""Supported propagation models for fitting."""
SUPPORTED_PARAMETERS: tuple[str, ...] = (
    "initial-state",
    "initial-state,drag-coeff",
    "initial-state,srp-coeff",
)
"""Supported state and physical-parameter selections for fitting."""
DEFAULT_FIT_SPAN_S: float = 14400.0
"""Default four-hour fit arc span in seconds."""
DEFAULT_MAX_ITERATIONS: int = 100
"""Default maximum number of optimizer iterations."""
DEFAULT_STAGNATION_TRIES: int = 3
"""Default number of stagnant optimizer iterations before stopping."""
DEFAULT_FIT_STEP_S: float = 60.0
"""Default sampling step for the fit arc in seconds."""
DEFAULT_POSITION_WEIGHT: float = 1.0
"""Default weight applied to position residuals."""
DEFAULT_END_OF_SPAN_WEIGHT: float = 2.0
"""Default position-residual multiplier at the end of the fit span."""
DEFAULT_OPTIMIZER_TOLERANCE: float = 1.0e-6
"""Default residual norm tolerance for optimizer convergence."""
DEFAULT_FINITE_DIFFERENCE_STEP_M_S: float = 1.0e-3
"""Default velocity perturbation in meters per second for the Jacobian."""
MINIMUM_RELATIVE_BEST_IMPROVEMENT: float = 1.0e-5
"""Minimum relative residual improvement that resets stagnation tracking."""


@dataclass(frozen=True)
class NumericalFitConfig:
    """Validated options shared by numerical-fitting conversion commands."""

    fit_model: str = "numerical"
    """Propagation model used to fit the reference arc."""
    fit_span_s: float = DEFAULT_FIT_SPAN_S
    """Maximum fit arc span in seconds."""
    max_iterations: int = DEFAULT_MAX_ITERATIONS
    """Maximum optimizer iterations."""
    stagnation_tries: int = DEFAULT_STAGNATION_TRIES
    """Number of stagnant iterations allowed before stopping."""
    fit_step_s: float = DEFAULT_FIT_STEP_S
    """Sampling step for the fit arc in seconds."""
    position_weight: float = DEFAULT_POSITION_WEIGHT
    """Weight applied to position residuals."""
    end_of_span_weight: float = DEFAULT_END_OF_SPAN_WEIGHT
    """Position-residual multiplier at the end of the fit span."""
    parameters: str = "initial-state"
    """Parameters used by propagation; physical parameters remain fixed."""
    preserve_initial_position: bool = True
    """Legacy report field; numerical fitting always preserves initial position."""
    drag_enabled: bool = True
    """Whether atmospheric drag is enabled during propagation."""
    srp_enabled: bool = True
    """Whether solar radiation pressure is enabled during propagation."""
    drag_coefficient: float | None = DEFAULT_SATELLITE_DRAG_COEFFICIENT
    """Fixed spacecraft drag coefficient."""
    srp_coefficient: float | None = DEFAULT_SATELLITE_RADIATION_PRESSURE_COEFFICIENT
    """Fixed spacecraft radiation pressure coefficient."""
    satellite_mass_kg: float | None = DEFAULT_SATELLITE_MASS_KG
    """Spacecraft mass in kilograms."""
    drag_area_m2: float | None = DEFAULT_CUBESAT_AVERAGE_PROJECTION_AREA_M2
    """Reference area for drag and SRP in square meters."""
    earth_gravity: tuple[int, int] | None = (
        DEFAULT_EARTH_SPHERICAL_HARMONIC_GRAVITY_DEGREE,
        DEFAULT_EARTH_SPHERICAL_HARMONIC_GRAVITY_ORDER,
    )
    """Earth gravity harmonic degree and order."""
    integrator: str | None = DEFAULT_INTEGRATOR_METHOD
    """Numerical integration method."""
    integrator_step_size_s: tuple[float, ...] | None = DEFAULT_INTEGRATOR_STEP_SIZE_S
    """Integrator step-size settings in seconds."""
    moon_gravity: bool = True
    """Whether lunar gravity is enabled."""
    sun_gravity: bool = True
    """Whether solar gravity is enabled."""
    venus_gravity: bool = True
    """Whether Venus gravity is enabled."""
    mars_gravity: bool = True
    """Whether Mars gravity is enabled."""

    def fixed_parameter_values(self) -> dict[str, float]:
        """Return user-supplied physical parameters selected for propagation."""
        values: dict[str, float] = {}
        if self.parameters.endswith("drag-coeff") and self.drag_coefficient is not None:
            values["drag_coeff"] = self.drag_coefficient
        if self.parameters.endswith("srp-coeff") and self.srp_coefficient is not None:
            values["srp_coeff"] = self.srp_coefficient
        return values

    def to_report_dict(self) -> dict[str, object]:
        """Return a JSON-compatible description of the fit configuration."""
        return {
            "fit_model": self.fit_model,
            "fit_span_s": self.fit_span_s,
            "max_iterations": self.max_iterations,
            "stagnation_tries": self.stagnation_tries,
            "fit_step_s": self.fit_step_s,
            "position_weight": self.position_weight,
            "end_of_span_weight": self.end_of_span_weight,
            "preserve_initial_position": self.preserve_initial_position,
            "fixed_parameters": self.fixed_parameter_values(),
            "satellite_mass_kg": self.satellite_mass_kg,
            "drag_area_m2": self.drag_area_m2,
            "drag_enabled": self.drag_enabled,
            "srp_enabled": self.srp_enabled,
            "earth_gravity": self.earth_gravity,
            "integrator": self.integrator,
            "integrator_step_size_s": self.integrator_step_size_s,
            "moon_gravity": self.moon_gravity,
            "sun_gravity": self.sun_gravity,
            "venus_gravity": self.venus_gravity,
            "mars_gravity": self.mars_gravity,
        }

    def to_propagator_config(self, *, satellite_name: str = "FIT_TARGET") -> Any:
        """Build the existing numerical propagator configuration lazily."""
        from ephem_toolkit.core.propagator.numerical import NumericalPropagatorConfig

        if self.satellite_mass_kg is None or self.drag_area_m2 is None:
            raise ValueError(
                "satellite mass and drag area are required for numerical propagation"
            )
        if (
            self.earth_gravity is None
            or self.integrator is None
            or self.integrator_step_size_s is None
        ):
            raise ValueError(
                "gravity and integrator settings are required for numerical propagation"
            )
        return NumericalPropagatorConfig(
            satellite_name=satellite_name,
            satellite_mass_kg=self.satellite_mass_kg,
            integrator_method=self.integrator,
            integrator_step_size_values_s=self.integrator_step_size_s,
            earth_spherical_harmonic_gravity_degree=self.earth_gravity[0],
            earth_spherical_harmonic_gravity_order=self.earth_gravity[1],
            satellite_drag_area_m2=self.drag_area_m2,
            is_srp_on=self.srp_enabled,
            srp_coefficient=self.srp_coefficient or 0.0,
            is_earth_drag_on=self.drag_enabled,
            satellite_drag_coefficient=self.drag_coefficient or 0.0,
            is_moon_gravity_on=self.moon_gravity,
            is_sun_gravity_on=self.sun_gravity,
            is_venus_gravity_on=self.venus_gravity,
            is_mars_gravity_on=self.mars_gravity,
        )


def config_from_propagation_options(
    options: argparse.Namespace,
    *,
    fit_span_s: float = DEFAULT_FIT_SPAN_S,
    fit_step_s: float = DEFAULT_FIT_STEP_S,
    parameters: str = "initial-state",
) -> NumericalFitConfig:
    """Build fixed-parameter fit configuration from propagate-orbit options."""
    return NumericalFitConfig(
        fit_span_s=fit_span_s,
        fit_step_s=fit_step_s,
        parameters=parameters,
        drag_enabled=bool(options.drag),
        srp_enabled=bool(options.srp),
        drag_coefficient=float(options.drag_coeff),
        srp_coefficient=float(options.srp_coeff),
        satellite_mass_kg=float(options.mass),
        drag_area_m2=float(options.drag_area),
        earth_gravity=tuple(options.earth_gravity),
        integrator=str(options.integrator),
        integrator_step_size_s=tuple(options.integrator_step_size),
        moon_gravity=bool(options.moon_gravity),
        sun_gravity=bool(options.sun_gravity),
        venus_gravity=bool(options.venus_gravity),
        mars_gravity=bool(options.mars_gravity),
    )


def config_from_fit_options(options: argparse.Namespace) -> NumericalFitConfig:
    """Build fit configuration from parsed conversion fit-control options."""
    return NumericalFitConfig(
        fit_model=str(options.fit_model),
        fit_span_s=float(options.fit_span.total_seconds()),
        max_iterations=int(
            getattr(options, "fit_max_iterations", DEFAULT_MAX_ITERATIONS)
        ),
        stagnation_tries=int(
            getattr(options, "fit_stagnation_tries", DEFAULT_STAGNATION_TRIES)
        ),
        fit_step_s=float(getattr(options, "fit_step", DEFAULT_FIT_STEP_S)),
        position_weight=float(
            getattr(options, "fit_position_weight", DEFAULT_POSITION_WEIGHT)
        ),
        end_of_span_weight=float(
            getattr(options, "fit_end_weight", DEFAULT_END_OF_SPAN_WEIGHT)
        ),
        parameters=str(options.fit_parameters),
        drag_enabled=bool(getattr(options, "drag", True)),
        srp_enabled=bool(getattr(options, "srp", True)),
        drag_coefficient=getattr(
            options, "drag_coeff", DEFAULT_SATELLITE_DRAG_COEFFICIENT
        ),
        srp_coefficient=getattr(
            options, "srp_coeff", DEFAULT_SATELLITE_RADIATION_PRESSURE_COEFFICIENT
        ),
        satellite_mass_kg=getattr(options, "mass", DEFAULT_SATELLITE_MASS_KG),
        drag_area_m2=getattr(
            options, "drag_area", DEFAULT_CUBESAT_AVERAGE_PROJECTION_AREA_M2
        ),
        earth_gravity=tuple(
            getattr(
                options,
                "earth_gravity",
                (
                    DEFAULT_EARTH_SPHERICAL_HARMONIC_GRAVITY_DEGREE,
                    DEFAULT_EARTH_SPHERICAL_HARMONIC_GRAVITY_ORDER,
                ),
            )
        ),
        integrator=getattr(options, "integrator", DEFAULT_INTEGRATOR_METHOD),
        integrator_step_size_s=tuple(
            getattr(options, "integrator_step_size", DEFAULT_INTEGRATOR_STEP_SIZE_S)
        ),
        moon_gravity=bool(getattr(options, "moon_gravity", True)),
        sun_gravity=bool(getattr(options, "sun_gravity", True)),
        venus_gravity=bool(getattr(options, "venus_gravity", True)),
        mars_gravity=bool(getattr(options, "mars_gravity", True)),
    )


def validate_fixed_parameter_values(
    config: NumericalFitConfig, propagated_values: dict[str, float]
) -> None:
    """Ensure the propagator uses the configured physical values unchanged."""
    expected = config.fixed_parameter_values()
    for name, value in expected.items():
        actual = propagated_values.get(name)
        if actual is None or not np.isclose(actual, value, rtol=0.0, atol=0.0):
            raise ValueError(
                f"propagator {name} must equal user-supplied value {value}"
            )


@dataclass(frozen=True)
class NumericalResidualDiagnostics:
    """Unweighted residual summary for one numerical-fit evaluation."""

    position_rms_m: float
    """Root mean square position residual in meters."""
    velocity_rms_m_s: float | None
    """Root mean square velocity residual in meters per second, if available."""
    position_max_m: float
    """Maximum position residual magnitude in meters."""
    velocity_max_m_s: float | None
    """Maximum velocity residual magnitude in meters per second, if available."""
    n_records: int
    """Number of reference records evaluated."""


@dataclass(frozen=True)
class NumericalFitResult:
    """Result returned by the dependency-free numerical optimizer."""

    initial_state: np.ndarray
    """Fitted Cartesian state at the initial epoch in SI units."""
    diagnostics: NumericalResidualDiagnostics
    """Residual statistics for the selected fitted state."""
    iterations: int
    """Number of optimizer iterations performed."""
    converged: bool
    """Whether the optimizer met its convergence criterion."""
    initial_position_rms_m: float | None = None
    """Position RMS before fitting, when calculated."""


def compute_numerical_propagation_comparison(
    propagate_trajectory: Callable[
        [np.ndarray, Sequence[float]], dict[float, np.ndarray]
    ],
    fitted_state: np.ndarray,
    states: Sequence[tuple[float, np.ndarray]],
    fit_span_s: float,
    interval_s: float = 600.0,
) -> list[fit_common.PropagationComparison]:
    """Compare one fitted numerical trajectory with OEM states at intervals."""
    reference_timestamp = states[0][0]
    filtered_states = [
        (timestamp, state)
        for timestamp, state in states
        if timestamp - reference_timestamp <= fit_span_s
    ]
    if not filtered_states:
        return []

    max_elapsed = filtered_states[-1][0] - reference_timestamp
    requested_times = list(np.arange(0.0, max_elapsed + interval_s, interval_s))
    requested_times = [time for time in requested_times if time <= max_elapsed]
    if not requested_times or requested_times[-1] < max_elapsed:
        requested_times.append(max_elapsed)

    comparison_states: list[tuple[float, np.ndarray]] = []
    for elapsed_s in requested_times:
        target_timestamp = reference_timestamp + elapsed_s
        timestamp, state = min(
            filtered_states,
            key=lambda item: abs(item[0] - target_timestamp),
        )
        if abs(timestamp - target_timestamp) <= interval_s / 2.0:
            comparison_states.append((timestamp, state))

    epochs = [timestamp for timestamp, _ in comparison_states]
    propagated = propagate_trajectory(fitted_state, epochs)
    results: list[fit_common.PropagationComparison] = []
    for timestamp, oem_state in comparison_states:
        predicted_state = np.asarray(propagated[timestamp], dtype=float)
        position_difference_m = oem_state[:3] - predicted_state[:3]
        velocity_difference_m_s = oem_state[3:6] - predicted_state[3:6]
        results.append(
            fit_common.PropagationComparison(
                elapsed_s=timestamp - reference_timestamp,
                elapsed_min=(timestamp - reference_timestamp) / 60.0,
                pos_err_km=float(np.linalg.norm(position_difference_m)) / 1000.0,
                vel_err_m_s=float(np.linalg.norm(velocity_difference_m_s)),
                dx_km=float(position_difference_m[0]) / 1000.0,
                dy_km=float(position_difference_m[1]) / 1000.0,
                dz_km=float(position_difference_m[2]) / 1000.0,
                dvx_m_s=float(velocity_difference_m_s[0]),
                dvy_m_s=float(velocity_difference_m_s[1]),
                dvz_m_s=float(velocity_difference_m_s[2]),
            )
        )
    return results


def format_numerical_output(
    epoch: datetime,
    diagnostics: fit_common.FitDiagnostics,
    original_initial_state: np.ndarray,
    fitted_initial_state: np.ndarray,
    comparison: Sequence[fit_common.PropagationComparison] | None = None,
) -> str:
    """Format numerical-fit diagnostics and initial states without elements."""
    original = np.asarray(original_initial_state, dtype=float)
    fitted = np.asarray(fitted_initial_state, dtype=float)

    def format_state(state: np.ndarray) -> str:
        position = state[:3] / 1000.0
        velocity = state[3:6] / 1000.0
        return (
            f"r=[{position[0]:.6f}, {position[1]:.6f}, {position[2]:.6f}] km, "
            f"v=[{velocity[0]:.9f}, {velocity[1]:.9f}, {velocity[2]:.9f}] km/s"
        )

    lines = [
        "Numerical Cartesian fit:",
        f"  epoch:              "
        f"{time_utils.datetime_to_iso8601(epoch, fractional_second_places=6)}",
        f"  records used:       {diagnostics.n_records}",
        f"  arc span:           {diagnostics.span_s:.1f} s",
        f"  iterations:         {diagnostics.iterations}",
        f"  fit method:         {diagnostics.fit_method or 'numerical'}",
        "  initial states (Cartesian):",
        f"    original OEM:     {format_state(original)}",
        f"    fitted:           {format_state(fitted)}",
    ]
    if diagnostics.initial_position_rms_m is not None:
        lines.append(
            f"  initial position RMS: "
            f"{diagnostics.initial_position_rms_m / 1000.0:.6f} km"
        )
    lines.append(f"  RMS position error: {diagnostics.rms_position_m / 1000.0:.6f} km")
    if diagnostics.epoch_vel_delta_m_s is not None:
        lines.append(
            f"  epoch Δ|v0|:         {diagnostics.epoch_vel_delta_m_s:.6f} m/s"
        )

    if comparison:
        lines.extend(
            [
                "",
                "Propagation comparison (numerical propagator vs OEM) at 10-minute intervals:",
                "",
                f"    {'t (min)':>8}  {'|Δr| (km)':>10}  {'|Δv| (km/s)':>12}",
                f"    {'─' * 8}  {'─' * 10}  {'─' * 12}",
            ]
        )
        for record in comparison:
            lines.append(
                f"    {record.elapsed_min:8.1f}  {record.pos_err_km:10.6f}  "
                f"{record.vel_err_m_s / 1000.0:12.9f}"
            )
        position_errors = [record.pos_err_km for record in comparison]
        velocity_errors = [record.vel_err_m_s / 1000.0 for record in comparison]
        lines.extend(
            [
                "",
                "Summary:",
                f"Position |Δr|:  min = {min(position_errors):.6f} km   "
                f"max = {max(position_errors):.6f} km   "
                f"avg = {np.mean(position_errors):.6f} km",
                f"Velocity |Δv|:  min = {min(velocity_errors):.9f} km/s   "
                f"max = {max(velocity_errors):.9f} km/s   "
                f"avg = {np.mean(velocity_errors):.9f} km/s",
            ]
        )
    return "\n".join(lines)


def build_weighted_residuals(
    propagate: Callable[[np.ndarray, float], np.ndarray],
    initial_state: np.ndarray,
    reference_states: Sequence[tuple[float, np.ndarray]],
    config: NumericalFitConfig,
    *,
    propagate_trajectory: (
        Callable[[np.ndarray, Sequence[float]], dict[float, np.ndarray]] | None
    ) = None,
) -> tuple[np.ndarray, NumericalResidualDiagnostics]:
    """Evaluate weighted residuals against a reference arc.

    ``propagate`` receives ``(initial_state, epoch_s)`` and returns a six-value
    Cartesian state in meters and meters per second. Keeping this callback
    boundary free of Tudat makes it reusable by optimizers and unit-testable.
    """
    validate_numerical_fit(reference_states, config)
    first_epoch = float(reference_states[0][0])
    selected = [
        (float(epoch), np.asarray(state, dtype=float))
        for epoch, state in reference_states
        if float(epoch) - first_epoch <= config.fit_span_s
    ]
    if len(selected) < 2:
        raise ValueError("fit span must include at least two reference states")

    residuals: list[float] = []
    position_errors: list[float] = []
    propagated_initial_state = np.asarray(initial_state, dtype=float).copy()
    propagated_initial_state[:3] = selected[0][1][:3]
    if propagate_trajectory is not None:
        predicted_states = propagate_trajectory(
            propagated_initial_state, [epoch for epoch, _ in selected]
        )
    else:
        predicted_states = {
            epoch: np.asarray(propagate(propagated_initial_state, epoch), dtype=float)
            for epoch, _ in selected
        }
    for epoch, reference in selected:
        predicted = np.asarray(predicted_states[epoch], dtype=float)
        if predicted.shape != (6,):
            raise ValueError("propagate callback must return six Cartesian values")
        position_error = predicted[:3] - reference[:3]
        position_errors.append(float(np.linalg.norm(position_error)))
        # The fit objective is position-only by design. OEM velocities are used
        # only as Hermite derivative data, never as residual components.
        elapsed = epoch - selected[0][0]
        fraction = min(1.0, max(0.0, elapsed / config.fit_span_s))
        time_weight = 1.0 + fraction * (config.end_of_span_weight - 1.0)
        # Preserve the signed Cartesian residual vector. The optimizer's
        # Jacobian uses these component directions to update vx0, vy0, and vz0.
        residual_vector = position_error * time_weight / config.position_weight
        residuals.extend(residual_vector.tolist())

    diagnostics = NumericalResidualDiagnostics(
        position_rms_m=float(np.sqrt(np.mean(np.square(position_errors)))),
        velocity_rms_m_s=None,
        position_max_m=max(position_errors),
        velocity_max_m_s=None,
        n_records=len(position_errors),
    )
    return np.asarray(residuals, dtype=float), diagnostics


def optimize_initial_state(
    propagate: Callable[[np.ndarray, float], np.ndarray],
    initial_state: np.ndarray,
    reference_states: Sequence[tuple[float, np.ndarray]],
    config: NumericalFitConfig,
    *,
    max_iterations: int = 100,
    tolerance: float = DEFAULT_OPTIMIZER_TOLERANCE,
    finite_difference_step: float = DEFAULT_FINITE_DIFFERENCE_STEP_M_S,
    bounds: tuple[np.ndarray, np.ndarray] | None = None,
    iteration_callback: Callable[[int, float, float, float, bool], None] | None = None,
    propagate_trajectory: (
        Callable[[np.ndarray, Sequence[float]], dict[float, np.ndarray]] | None
    ) = None,
    stagnation_tries: int = 3,
) -> NumericalFitResult:
    """Optimize the initial Cartesian state using NumPy Gauss-Newton steps.

    The initial position is always held at the first OEM position; only the
    three initial-velocity components are varied.
    The propagator is supplied as a callback, so this function adds no
    numerical-propagation dependency.
    """
    validate_numerical_fit(reference_states, config)
    if (
        max_iterations <= 0
        or stagnation_tries <= 0
        or finite_difference_step <= 0.0
        or tolerance <= 0.0
    ):
        raise ValueError("optimizer limits and finite-difference step must be positive")
    state = np.asarray(initial_state, dtype=float).copy()
    if state.shape != (6,) or not np.all(np.isfinite(state)):
        raise ValueError("initial state must contain six finite Cartesian values")
    lower = upper = None
    if bounds is not None:
        lower, upper = (np.asarray(value, dtype=float) for value in bounds)
        if lower.shape != (6,) or upper.shape != (6,) or np.any(lower > upper):
            raise ValueError("optimizer bounds must be ordered six-component vectors")
        state = np.clip(state, lower, upper)
    state[:3] = np.asarray(reference_states[0][1], dtype=float)[:3]
    variable_indices = (3, 4, 5)
    converged = False
    iterations = 0
    initial_residual, initial_diagnostics = build_weighted_residuals(
        propagate,
        state,
        reference_states,
        config,
        propagate_trajectory=propagate_trajectory,
    )
    best_state = state.copy()
    best_residual_norm = float(np.linalg.norm(initial_residual))
    stale_tries = 0
    for iterations in range(1, max_iterations + 1):
        residual, _ = build_weighted_residuals(
            propagate,
            state,
            reference_states,
            config,
            propagate_trajectory=propagate_trajectory,
        )
        residual_norm = float(np.linalg.norm(residual))
        jacobian = np.empty((residual.size, len(variable_indices)))
        for column, index in enumerate(variable_indices):
            trial = state.copy()
            trial[index] += finite_difference_step
            trial_residual, _ = build_weighted_residuals(
                propagate,
                trial,
                reference_states,
                config,
                propagate_trajectory=propagate_trajectory,
            )
            jacobian[:, column] = (trial_residual - residual) / finite_difference_step
        delta, *_ = np.linalg.lstsq(jacobian, -residual, rcond=None)
        state[list(variable_indices)] += delta
        if lower is not None and upper is not None:
            state = np.clip(state, lower, upper)
        updated_residual, _ = build_weighted_residuals(
            propagate,
            state,
            reference_states,
            config,
            propagate_trajectory=propagate_trajectory,
        )
        updated_norm = float(np.linalg.norm(updated_residual))
        previous_best = best_residual_norm
        if updated_norm < best_residual_norm:
            best_residual_norm = updated_norm
            best_state = state.copy()
        relative_best_improvement = (previous_best - best_residual_norm) / max(
            previous_best, 1.0
        )
        if relative_best_improvement > MINIMUM_RELATIVE_BEST_IMPROVEMENT:
            stale_tries = 0
        else:
            stale_tries += 1
        if iteration_callback is not None:
            iteration_callback(
                iterations,
                residual_norm,
                float(np.linalg.norm(delta)),
                updated_norm,
                converged,
            )
        if updated_norm <= tolerance:
            converged = True
            break
        if stale_tries >= stagnation_tries:
            break
    _, diagnostics = build_weighted_residuals(
        propagate,
        best_state,
        reference_states,
        config,
        propagate_trajectory=propagate_trajectory,
    )
    return NumericalFitResult(
        best_state,
        diagnostics,
        iterations,
        converged,
        initial_position_rms_m=initial_diagnostics.position_rms_m,
    )


def make_propagation_callback(
    propagator_factory: Callable[[np.ndarray, float], Any], epoch_s: float
) -> Callable[[np.ndarray, float], np.ndarray]:
    """Adapt a propagator factory to the optimizer callback protocol.

    The factory receives ``(initial_state, epoch_s)`` and returns an object
    exposing ``propagate_to(epoch_s)``. The result may be either a state array
    or the common ``(epoch_s, state)`` tuple.
    """

    def propagate(initial_state: np.ndarray, target_epoch_s: float) -> np.ndarray:
        propagator = propagator_factory(np.asarray(initial_state, dtype=float), epoch_s)
        result = propagator.propagate_to(target_epoch_s)
        if isinstance(result, tuple):
            result = result[1]
        return np.asarray(result, dtype=float)

    return propagate


def make_numerical_propagator_factory(
    config: Any, epoch_s: float
) -> Callable[[np.ndarray, float], Any]:
    """Create a lazy factory for the repository's numerical propagator.

    The import is local so validation and optimizer unit tests do not require
    the optional propagation engine to be importable.
    """
    from ephem_toolkit.core.propagator.numerical import (
        NumericalInitialState,
        create_numerical_propagator,
    )

    propagator = None

    def factory(initial_state: np.ndarray, initial_epoch_s: float):
        nonlocal propagator
        state = NumericalInitialState(
            state_m_m_s=np.asarray(initial_state, dtype=float),
            epoch_s=initial_epoch_s,
        )
        if propagator is None:
            propagator = create_numerical_propagator(config, state)
        else:
            # Keep the environment and force model, but reset the trial state
            # and propagation history for every optimizer evaluation.
            propagator.set_initial_state(state)
        return propagator

    return factory


def make_numerical_trajectory_callback(
    propagator_factory: Callable[[np.ndarray, float], Any],
    initial_epoch_s: float,
    fit_span_s: float,
) -> Callable[[np.ndarray, Sequence[float]], dict[float, np.ndarray]]:
    """Propagate each trial once to the fit endpoint and interpolate its trajectory."""
    from ephem_toolkit.core.interpolator.hermite import SlidingWindowHermiteInterpolator
    from ephem_toolkit.core.propagator import OutputMode

    def propagate_trajectory(initial_state: np.ndarray, target_epochs: Sequence[float]):
        propagator = propagator_factory(
            np.asarray(initial_state, dtype=float), initial_epoch_s
        )
        result = propagator.propagate_to(
            initial_epoch_s + fit_span_s, output=OutputMode.TRAJECTORY
        )
        if not isinstance(result, list) or not result:
            raise ValueError("numerical propagator did not return a trajectory")
        degree = min(5, len(result) - 1)
        interpolator = SlidingWindowHermiteInterpolator(
            dimension=6, degree=max(1, degree), is_cartesian_state=True
        )
        interpolator.set_data(result)
        values = {}
        for epoch in target_epochs:
            state = interpolator.interpolate(float(epoch))
            if state is None:
                raise ValueError("propagated trajectory interpolation failed")
            values[epoch] = np.asarray(state, dtype=float)
        return values

    return propagate_trajectory


def validate_numerical_fit(
    states: Sequence[tuple[float, np.ndarray]], config: NumericalFitConfig
) -> None:
    """Validate a numerical fit request before propagation or optimization."""
    if len(states) < 2:
        raise ValueError("at least two reference states are required for fitting")
    if config.fit_model not in SUPPORTED_FIT_MODELS:
        raise ValueError(f"fit model must be one of: {', '.join(SUPPORTED_FIT_MODELS)}")
    if config.parameters not in SUPPORTED_PARAMETERS:
        raise ValueError("unsupported fit parameters")
    if config.parameters.endswith("drag-coeff") and not config.drag_enabled:
        raise ValueError("drag coefficient fitting requires drag to be enabled")
    if config.parameters.endswith("drag-coeff") and config.drag_coefficient is None:
        raise ValueError("drag coefficient must be provided when drag is enabled")
    if config.parameters.endswith("srp-coeff") and not config.srp_enabled:
        raise ValueError("SRP coefficient fitting requires SRP to be enabled")
    if config.parameters.endswith("srp-coeff") and config.srp_coefficient is None:
        raise ValueError("SRP coefficient must be provided when SRP is enabled")
    if config.drag_coefficient is not None and config.drag_coefficient <= 0.0:
        raise ValueError("drag coefficient must be positive")
    if config.srp_coefficient is not None and config.srp_coefficient <= 0.0:
        raise ValueError("SRP coefficient must be positive")
    if config.fit_span_s <= 0.0:
        raise ValueError("fit span must be positive")
    if config.max_iterations <= 0:
        raise ValueError("maximum fit iterations must be positive")
    if config.stagnation_tries <= 0:
        raise ValueError("stagnation tries must be positive")
    if config.position_weight <= 0.0:
        raise ValueError("position weight must be positive")
    if config.end_of_span_weight < 1.0:
        raise ValueError("end-of-span weight must be at least 1")
    previous_epoch = None
    for epoch, state in states:
        if not np.isfinite(epoch):
            raise ValueError("reference epochs must be finite")
        if previous_epoch is not None and epoch <= previous_epoch:
            raise ValueError("reference epochs must be strictly increasing")
        previous_epoch = epoch
        if np.asarray(state).shape != (6,):
            raise ValueError("each reference state must contain six Cartesian values")
        if not np.all(np.isfinite(np.asarray(state, dtype=float))):
            raise ValueError("reference states must contain only finite values")
