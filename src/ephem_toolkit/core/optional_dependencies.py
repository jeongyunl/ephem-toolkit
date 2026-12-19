"""Installation guidance for missing top-level Python modules."""

from __future__ import annotations

_DISTRIBUTIONS: dict[str, str] = {
    "matplotlib": "Matplotlib",
    "wx": "wxPython",
    "pyproj": "pyproj",
    "sgp4": "sgp4",
    "vtk": "VTK",
    "vtkmodules": "VTK",
}


def install_command(extra: str | None = None) -> str:
    """Return the command for installing the toolkit and an optional extra."""
    if extra is not None:
        return f'`pip install "ephem-toolkit[{extra}]"`'
    return "`pip install ephem-toolkit`"


def optional_dependency_error(error: ModuleNotFoundError) -> str | None:
    """Describe a missing registered top-level module, or leave other errors intact."""
    if error.name is None or error.name not in _DISTRIBUTIONS:
        return None
    distribution = _DISTRIBUTIONS[error.name]
    extra = {
        "VTK": "vtk",
        "wxPython": "playback",
        "sgp4": "sgp4",
    }.get(distribution)
    return f"{error}. Install {distribution} with {install_command(extra)}."
