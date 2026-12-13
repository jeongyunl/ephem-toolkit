"""Backend selection for operations with optional implementations."""

from __future__ import annotations

import importlib
import importlib.util
import os
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Iterator, Literal, Protocol, overload

from .optional_dependencies import extra_install_command

if TYPE_CHECKING:
    import numpy as np

    from .propagator.numerical import (
        NumericalInitialState,
        NumericalPropagator,
        NumericalPropagatorConfig,
    )

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

Backend = Literal["auto", "tudatpy", "astropy"]

BACKENDS = ("auto", "tudatpy", "astropy")
BACKEND_ENVIRONMENT_VARIABLE = "EPHEM_TOOLKIT_BACKEND"
_selected_backend: ContextVar[Backend | None] = ContextVar(
    "ephem_toolkit_backend", default=None
)


class TimeBackend(Protocol):
    """Time-conversion operations supplied by a backend module."""

    def posix_to_tdb_s(self, posix_s: float) -> float: ...

    def datetime_to_tdb_s(self, value: datetime) -> float: ...

    def tdb_s_to_datetime(self, tdb_s: float) -> datetime: ...


class FrameBackend(Protocol):
    """Frame-conversion operations supplied by a backend module."""

    def convert_frames(
        self,
        source: str,
        target: str,
        epochs_tt_s: np.ndarray,
        states: np.ndarray,
        method: str = "auto",
    ) -> np.ndarray: ...


class Sgp4Backend(Protocol):
    """SGP4 ephemeris construction supplied by a backend module."""

    def create_ephemeris(
        self, line1: str, line2: str, body_name: str
    ) -> Sgp4Ephemeris: ...


class Sgp4Ephemeris(Protocol):
    """Earth-centered J2000 state provider accepting TT seconds since J2000."""

    def cartesian_state(self, epoch_tt_s: float) -> np.ndarray: ...


class TleInfoBackend(Protocol):
    """TLE inspection supplied by a backend module."""

    def run(self, tle_files: list[str]) -> None: ...


class NumericalBackend(Protocol):
    """Construction of a numerical propagator by a backend module."""

    def create_propagator(
        self, config: NumericalPropagatorConfig, initial_state: NumericalInitialState
    ) -> NumericalPropagator: ...


_CAPABILITIES = {
    "tudatpy": frozenset(
        {"time", "frames", "sgp4", "numerical", "tle-info"}
    ),
    "astropy": frozenset({"time", "frames", "sgp4", "tle-info"}),
}

_OPTIONAL_DEPENDENCIES = {
    ("astropy", "sgp4"): "sgp4",
    ("astropy", "tle-info"): "sgp4",
}


class BackendError(RuntimeError):
    """A requested backend or capability is unavailable."""


def _configured_backend() -> str:
    config_home = os.environ.get("XDG_CONFIG_HOME", "")
    directory = (
        Path(config_home).expanduser() if config_home else Path.home() / ".config"
    )
    if not directory.is_absolute():
        directory = Path.home() / ".config"
    path = directory / "ephem-toolkit" / "ephem-toolkit.toml"
    try:
        with path.open("rb") as stream:
            config = tomllib.load(stream)
    except FileNotFoundError:
        return "auto"
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise BackendError(
            f"Cannot read backend configuration {path}: {error}"
        ) from error

    section = config.get("backend", {})
    if not isinstance(section, dict):
        raise BackendError(f"{path}: [backend] must be a table")
    unknown = set(section) - {"default"}
    if unknown:
        raise BackendError(f"{path}: unknown backend setting {sorted(unknown)[0]!r}")
    value = section.get("default", "auto")
    if not isinstance(value, str):
        raise BackendError(f"{path}: backend.default must be a string")
    return value


@contextmanager
def use_backend(backend: Backend) -> Iterator[None]:
    """Select a backend for operations within this execution context."""
    if backend not in BACKENDS:
        raise BackendError(
            f"Invalid backend {backend!r}; choose auto, tudatpy, or astropy"
        )
    token = _selected_backend.set(backend)
    try:
        yield
    finally:
        _selected_backend.reset(token)


@overload
def load_backend(capability: Literal["time"]) -> TimeBackend: ...


@overload
def load_backend(capability: Literal["frames"]) -> FrameBackend: ...


@overload
def load_backend(capability: Literal["sgp4"]) -> Sgp4Backend: ...


@overload
def load_backend(capability: Literal["tle-info"]) -> TleInfoBackend: ...


@overload
def load_backend(capability: Literal["numerical"]) -> NumericalBackend: ...


@overload
def load_backend(capability: str) -> object: ...


def load_backend(capability: str) -> object:
    """Discover and load the preferred plugin providing ``capability``."""
    choice: str | None = _selected_backend.get()
    if choice is None:
        choice = os.environ.get(BACKEND_ENVIRONMENT_VARIABLE)
    if choice is None:
        choice = _configured_backend()
    if choice not in BACKENDS:
        raise BackendError(
            f"Invalid backend {choice!r}; choose auto, tudatpy, or astropy"
        )

    candidates = ("tudatpy", "astropy") if choice == "auto" else (choice,)
    missing_sgp4 = False
    for candidate in candidates:
        if capability not in _CAPABILITIES[candidate]:
            continue
        if importlib.util.find_spec(candidate) is None:
            continue
        dependency = _OPTIONAL_DEPENDENCIES.get((candidate, capability))
        if dependency is not None and importlib.util.find_spec(dependency) is None:
            missing_sgp4 = True
            continue
        importlib.import_module(candidate)
        if capability == "time":
            return importlib.import_module(
                f"{__package__}.backends.{candidate}.time_utils"
            )
        if capability in ("sgp4", "numerical", "tle-info"):
            return importlib.import_module(
                f"{__package__}.backends.{candidate}.{capability.replace('-', '_')}"
            )
        module = importlib.import_module(
            f"{__package__}.backends.{candidate}.frame_utils"
        )
        return module.plugin

    if choice != "auto" and capability not in _CAPABILITIES[choice]:
        raise BackendError(f"Backend {choice!r} does not support {capability}")
    if missing_sgp4:
        raise BackendError(
            f"No available backend supports {capability}; requested {choice!r}. "
            "Install the optional SGP4 dependency with "
            f"{extra_install_command('sgp4')}."
        )
    raise BackendError(
        f"No available backend supports {capability}; "
        f"requested {choice!r}"
    )
