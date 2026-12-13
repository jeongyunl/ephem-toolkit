"""Plot and compare multiple orbit trajectories."""

from __future__ import annotations

from importlib import import_module
from typing import TYPE_CHECKING, Any

from .__main__ import cli, main
from .constants import DEFAULT_INTERPOLATION_DEGREE, METERS_TO_KILOMETERS
from .csv_utils import generate_csv_path, sanitize_filename_component, write_csv
from .data_structures import StateHistory, TimeUnit
from .file_io import read_orbit_file

if TYPE_CHECKING:
    from .plotting import (
        convert_state_to_km,
        plot_angular_separation,
        plot_orbits,
        plot_relative_cartesian_timeseries,
        plot_relative_rtn_orbits,
        plot_relative_rtn_timeseries,
    )

_PLOTTING_EXPORTS = frozenset(
    {
        "convert_state_to_km",
        "plot_angular_separation",
        "plot_orbits",
        "plot_relative_cartesian_timeseries",
        "plot_relative_rtn_orbits",
        "plot_relative_rtn_timeseries",
    }
)


def __getattr__(name: str) -> Any:
    if name in _PLOTTING_EXPORTS:
        return getattr(import_module(".plotting", __name__), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    # Constants
    "DEFAULT_INTERPOLATION_DEGREE",
    "METERS_TO_KILOMETERS",
    # Data structures
    "StateHistory",
    "TimeUnit",
    # File I/O
    "read_orbit_file",
    # CSV utilities
    "sanitize_filename_component",
    "write_csv",
    "generate_csv_path",
    # Plotting
    "convert_state_to_km",
    "plot_orbits",
    "plot_relative_cartesian_timeseries",
    "plot_relative_rtn_timeseries",
    "plot_angular_separation",
    "plot_relative_rtn_orbits",
    # CLI
    "main",
    "cli",
]
