"""Shared pytest setup for the source-layout package."""

import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))
sys.path.insert(0, str(Path(__file__).parent.parent / "src" / "ephem_toolkit"))


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "requires_tudatpy: test requires the optional tudatpy backend",
    )


def pytest_collection_modifyitems(
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    if importlib.util.find_spec("tudatpy") is not None:
        return

    skip_tudatpy = pytest.mark.skip(reason="tudatpy is not installed")
    for item in items:
        if "requires_tudatpy" in item.keywords:
            item.add_marker(skip_tudatpy)
