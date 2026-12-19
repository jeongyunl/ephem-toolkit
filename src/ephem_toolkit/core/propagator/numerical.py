"""Backend-neutral numerical propagation configuration and selection."""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass

import numpy as np

from ..backend import load_backend
from .base import Propagator

DEFAULT_BODIES_TO_CREATE = ["Sun", "Earth"]
DEFAULT_GLOBAL_FRAME_ORIGIN = "Earth"
DEFAULT_GLOBAL_FRAME_ORIENTATION = "J2000"
INTEGRATOR_METHOD_DESCRIPTIONS = {
    "rk_3": "classic RK3",
    "rk_4": "classic RK4",
    "rkf_45": "Fehlberg 4(5)",
    "rkf_56": "Fehlberg 5(6)",
    "rkf_78": "Fehlberg 7(8)",
    "rkf_89": "Fehlberg 8(9)",
    "rkf_108": "Fehlberg 10(8)",
    "rkf_1210": "Fehlberg 12(10)",
    "rkf_1412": "Fehlberg 14(12)",
    "rkdp_87": "Dormand-Prince 8(7)",
    "rkv_89": "Verner 8(9)",
}
SUPPORTED_INTEGRATOR_METHODS = tuple(INTEGRATOR_METHOD_DESCRIPTIONS)
DEFAULT_INTEGRATOR_METHOD = "rkdp_87"
DEFAULT_INTEGRATOR_TOLERANCE = 1.0e-10


@dataclass(frozen=True)
class NumericalPropagatorConfig:
    """Force-model, integrator and output metadata for numerical propagation.

    Mass is in kg, areas in m², and step sizes in seconds. Use one step size
    for fixed-step integration or (initial, minimum, maximum) for variable-step
    integration. The gravity degree/order apply to Earth's spherical harmonics.
    """

    satellite_name: str
    satellite_mass_kg: float
    integrator_method: str
    integrator_step_size_values_s: tuple[float, ...]
    earth_spherical_harmonic_gravity_degree: int
    earth_spherical_harmonic_gravity_order: int
    satellite_drag_area_m2: float
    is_srp_on: bool
    srp_coefficient: float
    is_earth_drag_on: bool
    satellite_drag_coefficient: float
    is_moon_gravity_on: bool
    is_sun_gravity_on: bool
    is_venus_gravity_on: bool
    is_mars_gravity_on: bool
    object_id: str = ""
    source_comments: tuple[str, ...] = ()
    source_classification: str = ""
    source_message_id: str = ""
    satellite_srp_area_m2: float | None = None


@dataclass(frozen=True)
class NumericalInitialState:
    """Cartesian state in SI units and epoch in TT seconds since J2000.

    The optional covariance is in SI units and uses ``covariance_ref_frame``.
    """

    state_m_m_s: np.ndarray
    epoch_s: float
    covariance_matrix_si: np.ndarray | None = None
    covariance_ref_frame: str | None = None


@dataclass(frozen=True)
class DependentVariableSeries:
    """A named scalar or vector series sampled at propagation epochs."""

    header_prefix: str
    values: np.ndarray


@dataclass(frozen=True)
class DependentVariableData:
    """Backend-neutral dependent-variable samples at TT epochs."""

    epochs_tt_s: np.ndarray
    series: tuple[DependentVariableSeries, ...]


class NumericalPropagator(Propagator[NumericalInitialState]):
    """Common numerical propagator interface."""

    @property
    @abstractmethod
    def dependent_variables(self) -> DependentVariableData | None:
        """Return the most recent dependent-variable output."""

    @property
    @abstractmethod
    def state_history(self) -> list[tuple[float, np.ndarray]]:
        """Return the most recent state history."""


def create_numerical_propagator(
    config: NumericalPropagatorConfig, initial_state: NumericalInitialState
) -> NumericalPropagator:
    """Bind the selected numerical implementation once for this propagator."""
    return load_backend("numerical").create_propagator(config, initial_state)
