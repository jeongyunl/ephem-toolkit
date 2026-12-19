"""Tests for local SPK data using known Chebyshev polynomials."""

import importlib.util
import json
import socket
import subprocess
import sys
from pathlib import Path
from struct import Struct

import numpy as np
import pytest
from jplephem.daf import DAF, FTPSTR

from ephem_toolkit.core.consts import (
    METERS_PER_KILOMETER,
    SECONDS_PER_DAY,
)
from ephem_toolkit.core.spk import LocalSpk

SPK_TEST_TOLERANCE_M = 1e-8
SPK_TEST_EPOCH_S = 43200.0


@pytest.fixture
def kernel_path(tmp_path: Path) -> Path:
    path = tmp_path / "linear.bsp"
    header = Struct("<8sII60sIII8s603s28s297s")
    with path.open("w+b") as output:
        output.write(
            header.pack(
                b"DAF/SPK ",
                2,
                6,
                b"TEST".ljust(60, b" "),
                2,
                2,
                385,
                b"LTL-IEEE",
                b"",
                FTPSTR,
                b"",
            )
        )
        output.write(bytes(2048))
        daf = DAF(output)
        daf.add_array(
            b"LINEAR",
            (
                -SECONDS_PER_DAY,
                SECONDS_PER_DAY,
                10,
                0,
                1,
                2,
                0,
                0,
            ),
            [
                0.0,
                SECONDS_PER_DAY,
                METERS_PER_KILOMETER,
                86.4,
                -2000.0,
                172.8,
                3000.0,
                -259.2,
                -SECONDS_PER_DAY,
                2 * SECONDS_PER_DAY,
                8.0,
                1.0,
            ],
        )
        output.seek(0, 2)
        output.write(bytes(-output.tell() % 1024))
    return path


def test_local_spk_returns_reference_position_and_velocity(
    kernel_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(*args, **kwargs):
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    with LocalSpk(kernel_path) as kernel:
        state = kernel.state(0, 10, SPK_TEST_EPOCH_S)
    np.testing.assert_allclose(
        state,
        [1043200.0, -1913600.0, 2870400.0, 1.0, 2.0, -3.0],
        atol=SPK_TEST_TOLERANCE_M,
        rtol=0,
    )
    with pytest.raises(ValueError, match="closed"):
        kernel.state(0, 10, 0.0)


@pytest.mark.skipif(
    importlib.util.find_spec("tudatpy") is None, reason="TudatPy is not installed"
)
def test_local_spk_matches_spice_in_a_fresh_process(kernel_path: Path) -> None:
    code = """
import json
import socket
import sys

def no_network(*args, **kwargs):
    raise AssertionError("network access attempted")
socket.socket.connect = no_network
from tudatpy.interface import spice
spice.load_kernel(sys.argv[1])
print(json.dumps(spice.get_body_cartesian_state_at_epoch(
    "10", "0", "J2000", "NONE", 43200.0
).tolist()))
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(kernel_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    with LocalSpk(kernel_path) as kernel:
        np.testing.assert_allclose(
            kernel.state(0, 10, SPK_TEST_EPOCH_S),
            np.asarray(json.loads(result.stdout)),
            atol=SPK_TEST_TOLERANCE_M,
            rtol=0,
        )


def test_local_spk_rejects_missing_segments_and_coverage(kernel_path: Path) -> None:
    with LocalSpk(kernel_path) as kernel:
        with pytest.raises(LookupError, match="no segment"):
            kernel.state(10, 0, 0.0)
        with pytest.raises(ValueError, match="does not cover"):
            kernel.state(0, 10, SECONDS_PER_DAY + 1.0)
        with pytest.raises(ValueError, match="finite"):
            kernel.state(0, 10, float("nan"))


def test_local_spk_uses_latest_covering_segment(kernel_path: Path) -> None:
    with kernel_path.open("r+b") as output:
        DAF(output).add_array(
            b"LATER",
            (-10.0, 10.0, 10, 0, 1, 2, 0, 0),
            [
                0.0,
                10.0,
                2000.0,
                0.0,
                0.0,
                0.0,
                0.0,
                0.0,
                -10.0,
                20.0,
                8.0,
                1.0,
            ],
        )
    with LocalSpk(kernel_path) as kernel:
        np.testing.assert_allclose(
            kernel.state(0, 10, 0.0)[:3],
            [2000 * METERS_PER_KILOMETER, 0, 0],
        )
        assert kernel.state(0, 10, 11.0)[0] == pytest.approx(1000011.0)


def test_local_spk_rejects_unsupported_segment_type(kernel_path: Path) -> None:
    with kernel_path.open("r+b") as output:
        DAF(output).add_array(b"UNSUPPORTED", (-10.0, 10.0, 10, 0, 1, 3, 0, 0), [0.0])
    with LocalSpk(kernel_path) as kernel:
        with pytest.raises(ValueError, match="type 3"):
            kernel.state(0, 10, 0.0)
