"""Common CLI utilities."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from importlib.metadata import PackageNotFoundError, version

from .backend import BACKENDS, Backend, use_backend
from .interpolator.interpolation_spec import (
    InterpolationSpec,
    InterpolationType,
)
from .optional_dependencies import optional_dependency_error


def add_backend_argument(parser: argparse.ArgumentParser) -> None:
    """Add an execution-scoped backend selector to a command."""
    parser.add_argument(
        "--backend",
        choices=BACKENDS,
        default=None,
        help="Select the computation backend (default: configured or automatic).",
    )


def backend_context(selection: Backend | None) -> AbstractContextManager[None]:
    """Apply a CLI selection without overriding configuration when omitted."""
    return use_backend(selection) if selection is not None else nullcontext()


def run_cli(
    main_func: Callable[[Sequence[str] | None], int | None],
    argv: Sequence[str] | None = None,
    *,
    optional_dependency_extras: Mapping[str, str] | None = None,
) -> int:
    """Run a command entry point and report unexpected errors cleanly.

    Parameters
    ----------
    main_func : Callable[[Sequence[str] | None], int | None]
        Command entry point to run.
    argv : Sequence[str] | None, optional
        Arguments passed to the command entry point.
    optional_dependency_extras : Mapping[str, str] | None, optional
        Command-specific extras to suggest for missing top-level modules.

    Returns
    -------
    int
        Process status code, or 130 when interrupted by the user.
    """
    try:
        result = main_func(argv)
    except KeyboardInterrupt:
        print("Interrupted by user (Ctrl-C)", file=sys.stderr)
        return 130
    except ModuleNotFoundError as exc:
        message = optional_dependency_error(exc, optional_dependency_extras)
        print(f"Error: {message if message is not None else exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0 if result is None else result


VALID_INTERPOLATION_TYPES: list[str] = [
    "hermite",
    "hermite_sliding",
    "chebyshev",
    "lagrange",
]
"""Valid interpolation type names for CLI arguments."""

VALID_INTERPOLATION_TYPES_MESSAGE: str = ", ".join(
    f"'{value}'" for value in VALID_INTERPOLATION_TYPES
)
"""Human-readable list of supported interpolation types for CLI errors."""

PACKAGE_NAME: str = "ephem-toolkit"
"""Distribution name used for package-version lookup."""

PACKAGE_VERSION: str = "unknown"
"""Installed package version, or ``"unknown"`` when metadata is unavailable."""

try:
    PACKAGE_VERSION: str = version(PACKAGE_NAME)
except PackageNotFoundError:
    PACKAGE_VERSION: str = "unknown"
"""Installed package version, or ``"unknown"`` when metadata is unavailable."""


class CliHelpFormatter(
    # argparse.ArgumentDefaultsHelpFormatter,
    argparse.RawDescriptionHelpFormatter,
):
    """Preserve paragraph breaks in help output."""


def build_arg_parser(
    description: str,
    *,
    epilog: str | None = None,
    formatter_class: type[argparse.HelpFormatter] | None = None,
) -> argparse.ArgumentParser:
    """Build a project-standard CLI parser.

    Parameters
    ----------
    description : str
        One-sentence description shown near the top of the help output.
    epilog : str | None, optional
        Additional help text appended after the options block.
    formatter_class : type[argparse.HelpFormatter] | None, optional
        Custom formatter for custom help output. Defaults to CliHelpFormatter,
        which preserves paragraph breaks in the help output.

    Returns
    -------
    argparse.ArgumentParser
        Parser configured with the project version option and package footer.
    """
    if formatter_class is None:
        formatter_class = CliHelpFormatter

    package_footer = f"{PACKAGE_NAME} {PACKAGE_VERSION}"
    cli_parser = argparse.ArgumentParser(
        description=description,
        epilog=(f"{epilog}\n\n{package_footer}" if epilog else package_footer),
        formatter_class=formatter_class,
    )
    cli_parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {PACKAGE_VERSION}",
        help="Show the installed ephem-toolkit version and exit.",
    )
    return cli_parser


def add_common_arguments(
    parser: argparse.ArgumentParser,
    *,
    positional_name: str = "input_file",
    positional_help: str = "Input file path; '-' reads from stdin.",
    positional_nargs: str | None = None,
    output_name: str = "output",
) -> argparse.ArgumentParser:
    """Add shared CLI arguments to an argparse parser.

    The standard project convention is to keep input paths positional when the
    format is known or otherwise use ``input_file``. Output arguments prefer a
    format-aware destination name such as ``output_omm`` or ``output_tle`` when
    the target format is known. Optional arguments set ``dest=`` explicitly so
    the parsed namespace is stable and self-documenting; positional argument
    names serve as their destinations. All option descriptions use
    sentence-style capitalization and the value
    placeholders use descriptive names like ``<path|->`` and
    ``<timestamp|duration>``. The ``-`` sentinel is accepted for both stdin and
    stdout input/output flows.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        Parser to which the shared arguments are added.
    positional_name : str, optional
        Name and destination of the positional input argument.
    positional_help : str, optional
        Help text for the positional input argument.
    positional_nargs : str | None, optional
        Positional argument cardinality passed to ``argparse``.
    output_name : str, optional
        Destination name for the output path option.

    Returns
    -------
    argparse.ArgumentParser
        The parser with shared arguments added.
    """
    parser.add_argument(
        positional_name,
        metavar=f"<{positional_name}|->",
        nargs=positional_nargs,
        help=positional_help,
    )
    parser.add_argument(
        "-o",
        "--output",
        dest=output_name,
        metavar="<path|->",
        help="Output file path; '-' writes to stdout.",
    )
    parser.add_argument(
        "-d",
        "--duration",
        dest="duration",
        metavar="<duration>",
        help="Duration of the requested interval; equivalent to --stop = --start + duration.",
    )
    parser.add_argument(
        "--start",
        dest="start",
        metavar="<timestamp|duration>",
        help="Start time in ISO-8601 format (for example, 2001-11-06T11:17:33 or 2001-11-06T11:17:33.1234) or as a relative duration.",
    )
    parser.add_argument(
        "--stop",
        dest="stop",
        metavar="<timestamp|duration>",
        help="Stop time in ISO-8601 format (for example, 2001-11-06T11:17:33 or 2001-11-06T11:17:33.1234) or as a duration offset from --start.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        dest="verbose",
        action="store_true",
        help="Print extra diagnostic output.",
    )
    parser.add_argument(
        "--debug",
        dest="debug",
        action="store_true",
        help="Print low-level debug details.",
    )
    return parser


def parse_interpolate_type(value: str, default_degree: int) -> InterpolationSpec:
    """Parse interpolation type argument.

    Parameters
    ----------
    value : str
        Interpolation type as "interpolator" or "interpolator,degree".
    default_degree : int, optional
        Default degree to use if not specified in value.

    Returns
    -------
    InterpolationSpec
        Interpolation specification with type and degree.

    Raises
    ------
    argparse.ArgumentTypeError
        If the format is invalid.
    """
    parts = value.split(",")
    if len(parts) == 1:
        interp_type = parts[0]
        degree = default_degree
    elif len(parts) == 2:
        interp_type = parts[0]
        try:
            degree = int(parts[1])
        except ValueError:
            raise argparse.ArgumentTypeError(
                f"Invalid degree '{parts[1]}', must be an integer"
            )
        if degree <= 0:
            raise argparse.ArgumentTypeError(
                f"Invalid degree '{degree}', must be greater than 0"
            )
    else:
        raise argparse.ArgumentTypeError(
            f"Invalid format '{value}', expected 'type' or 'type,degree'"
        )

    if interp_type not in VALID_INTERPOLATION_TYPES:
        raise argparse.ArgumentTypeError(
            "Invalid interpolation type "
            f"'{interp_type}', must be one of {VALID_INTERPOLATION_TYPES_MESSAGE}"
        )

    return InterpolationSpec(
        interp_type=InterpolationType(interp_type),
        degree=degree,
    )
