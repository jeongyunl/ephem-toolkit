"""Installation guidance for optional top-level Python modules."""

from __future__ import annotations

from collections.abc import Mapping

_OPTIONAL_MODULES: dict[str, tuple[str, str]] = {
    "matplotlib": ("Matplotlib", "plotting"),
    "wx": ("wxPython", "playback"),
    "pyproj": ("pyproj", "playback"),
    "sgp4": ("sgp4", "sgp4"),
    "vtk": ("VTK", "vtk"),
    "vtkmodules": ("VTK", "vtk"),
}


def extra_install_command(extra: str) -> str:
    """Return the installation command for a toolkit extra."""
    return f'`pip install "ephem-toolkit[{extra}]"`'


def optional_dependency_error(
    error: ModuleNotFoundError,
    extra_overrides: Mapping[str, str] | None = None,
) -> str | None:
    """Describe a missing optional top-level module, or leave other errors intact."""
    if error.name is None or error.name not in _OPTIONAL_MODULES:
        return None
    distribution, extra = _OPTIONAL_MODULES[error.name]
    if extra_overrides is not None:
        extra = extra_overrides.get(error.name, extra)
    return f"{error}. Install {distribution} with {extra_install_command(extra)}."
