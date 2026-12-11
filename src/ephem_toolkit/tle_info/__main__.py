#!/usr/bin/env python3
"""Display TLE parameters and derived orbital elements."""

from __future__ import annotations

from ephem_toolkit.core.backend import load_backend
from ephem_toolkit.core.cli import backend_context

from .tle_info_cli import build_arg_parser, parse_arguments


def main(argv=None) -> None:
    """Run the selected TLE inspection implementation."""
    args = parse_arguments(build_arg_parser(), argv)
    with backend_context(args.backend):
        backend = load_backend("tle-info")
        backend.run(args.tle_files)


def cli(argv=None) -> int:
    from ephem_toolkit.core.cli import run_cli

    return run_cli(main, argv)


if __name__ == "__main__":
    raise SystemExit(cli())
