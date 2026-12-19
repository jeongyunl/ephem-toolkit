"""Tests for shared CLI helper conventions."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pytest

from ephem_toolkit.core.cli import (
    PACKAGE_NAME,
    PACKAGE_VERSION,
    add_common_arguments,
    build_arg_parser,
    parse_interpolate_type,
    run_cli,
)


def test_build_arg_parser_uses_lowercase_placeholders() -> None:
    """Shared CLI helpers should render descriptive lowercase placeholders."""
    parser = build_arg_parser("demo tool")
    add_common_arguments(parser, positional_name="input_oem")

    help_text = parser.format_help()
    assert "input_oem" in help_text
    assert "<input_oem|->" in help_text
    assert "--output <path|->" in help_text
    assert "'-'" in help_text
    assert "stdout" in help_text
    assert "--duration <duration>" in help_text
    assert "--start <timestamp|duration>" in help_text
    assert "ISO-8601" in help_text
    assert "2001-11-06T11:17:33" in help_text
    assert "2001-11-06T11:17:33.1234" in help_text
    assert "--stop <timestamp|duration>" in help_text
    assert "--verbose" in help_text
    assert "--debug" in help_text
    assert "--version" in help_text
    assert f"{PACKAGE_NAME} {PACKAGE_VERSION}" in help_text


def test_build_arg_parser_supports_version(capsys) -> None:
    """The shared parser should report the installed package version."""
    parser = build_arg_parser("demo tool")

    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["--version"])

    assert exc_info.value.code == 0
    assert capsys.readouterr().out == f"{parser.prog} {PACKAGE_VERSION}\n"


def test_build_arg_parser_adds_package_footer_without_epilog() -> None:
    """The package identity should appear even when a command has no epilog."""
    parser = build_arg_parser("demo tool")

    assert f"{PACKAGE_NAME} {PACKAGE_VERSION}" in parser.format_help()


def test_build_arg_parser_supports_format_aware_output_name() -> None:
    """Output arguments should support format-aware dest names when needed."""
    parser = build_arg_parser("demo tool")
    add_common_arguments(parser, positional_name="input_oem", output_name="output_tle")

    args = parser.parse_args(["input.oem", "--output", "out.tle"])
    assert args.output_tle == "out.tle"


def test_build_arg_parser_accepts_help_footer() -> None:
    """Parser factories should keep a consistent help footer."""
    parser = build_arg_parser("demo tool", epilog="examples:\n  demo --output out.csv")
    assert "examples:" in parser.format_help()


@pytest.mark.parametrize(
    ("value", "expected_type", "expected_degree"),
    [
        ("hermite", "hermite", 8),
        ("chebyshev,5", "chebyshev", 5),
        ("lagrange,2", "lagrange", 2),
    ],
)
def test_parse_interpolate_type_accepts_supported_forms(
    value: str, expected_type: str, expected_degree: int
) -> None:
    specification = parse_interpolate_type(value, default_degree=8)

    assert specification.interp_type.value == expected_type
    assert specification.degree == expected_degree


@pytest.mark.parametrize(
    "value",
    ["unknown", "hermite,nope", "hermite,0", "hermite,1,2"],
)
def test_parse_interpolate_type_rejects_invalid_forms(value: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        parse_interpolate_type(value, default_degree=8)


def test_run_cli_maps_success_return_values_and_exceptions(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run_cli(lambda _argv: None) == 0
    assert run_cli(lambda _argv: 7) == 7
    assert run_cli(lambda _argv: (_ for _ in ()).throw(ValueError("bad input"))) == 1
    assert "Error: bad input" in capsys.readouterr().err


def test_run_cli_maps_keyboard_interrupt_to_shell_status(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = run_cli(lambda _argv: (_ for _ in ()).throw(KeyboardInterrupt()))

    assert result == 130
    assert "Interrupted by user" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("module", "argument"),
    [
        ("plot_oem", "orbit.oem"),
        ("plot_oem_diff", "orbit.oem"),
        ("plot_dep_vars", "variables.csv"),
        ("plot_oem", "--help"),
        ("plot_oem_diff", "--help"),
        ("plot_dep_vars", "--help"),
    ],
)
def test_plotting_commands_report_missing_matplotlib(
    module: str, argument: str
) -> None:
    root = Path(__file__).resolve().parents[3]
    script = """
import importlib
import importlib.abc
import sys

sys.path.insert(0, sys.argv[1])
class BlockMatplotlib(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "matplotlib":
            raise ModuleNotFoundError("No module named 'matplotlib'", name=fullname)
        return None

sys.meta_path.insert(0, BlockMatplotlib())
module = importlib.import_module("ephem_toolkit." + sys.argv[2])
raise SystemExit(module.cli([sys.argv[3]]))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(root / "src"), module, argument],
        capture_output=True,
        text=True,
        check=False,
        cwd=root,
    )

    if argument == "--help":
        assert result.returncode == 0
        assert "usage:" in result.stdout
    else:
        assert result.returncode == 1
        assert "Matplotlib" in result.stderr
        assert "pip install ephem-toolkit" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    ("module", "distribution"),
    [
        ("matplotlib", "Matplotlib"),
        ("wx", "wxPython"),
        ("pyproj", "pyproj"),
        ("sgp4", "sgp4"),
        ("vtk", "VTK"),
        ("vtkmodules", "VTK"),
    ],
)
def test_run_cli_reports_missing_dependencies(
    capsys: pytest.CaptureFixture[str], module: str, distribution: str
) -> None:
    def missing_import(_argv: object) -> None:
        raise ModuleNotFoundError(f"No module named {module!r}", name=module)

    assert run_cli(missing_import) == 1
    error = capsys.readouterr().err
    assert f"No module named {module!r}" in error
    assert f"Install {distribution}" in error
    command = {
        "VTK": 'pip install "ephem-toolkit[vtk]"',
        "wxPython": 'pip install "ephem-toolkit[playback]"',
        "sgp4": 'pip install "ephem-toolkit[sgp4]"',
    }.get(distribution, "pip install ephem-toolkit")
    assert command in error


@pytest.mark.parametrize(
    "module", ["broken_dependency", "wx.internal", "matplotlib.foo", "vtkmodules.foo"]
)
def test_run_cli_does_not_misidentify_broken_installations(
    capsys: pytest.CaptureFixture[str], module: str
) -> None:
    def broken_import(_argv: object) -> None:
        raise ModuleNotFoundError(
            f"No module named {module!r}", name=module
        )

    assert run_cli(broken_import) == 1
    error = capsys.readouterr().err
    assert f"No module named {module!r}" in error
    assert "pip install" not in error


def test_plot_oem_diff_preserves_plotting_exports() -> None:
    from ephem_toolkit.plot_oem_diff import plot_orbits
    from ephem_toolkit.plot_oem_diff.plotting import plot_orbits as implementation

    assert plot_orbits is implementation
