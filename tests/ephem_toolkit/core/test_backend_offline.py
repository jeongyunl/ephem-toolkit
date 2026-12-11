"""Exercise backend operations without TudatPy or network access."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("hide_tudat", ["import-blocker", "isolated-path"])
def test_astropy_backend_without_tudat_or_network(
    tmp_path: Path, hide_tudat: str
) -> None:
    code = """
import importlib.abc
import importlib.util
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
import numpy as np

if sys.argv[2] == "isolated-path":
    spec = importlib.util.find_spec("tudatpy")
    if spec is not None:
        tudat_site = Path(spec.origin).resolve().parent.parent
        astropy_origin = importlib.util.find_spec("astropy").origin
        astropy_site = Path(astropy_origin).resolve().parent.parent
        if tudat_site == astropy_site:
            sys.exit(77)
        sys.path[:] = [item for item in sys.path if Path(item).resolve() != tudat_site]
    assert importlib.util.find_spec("tudatpy") is None
else:
    original_find_spec = importlib.util.find_spec
    def find_spec(name, *args, **kwargs):
        if name == "tudatpy":
            return None
        return original_find_spec(name, *args, **kwargs)
    importlib.util.find_spec = find_spec

    class BlockTudat(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "tudatpy" or fullname.startswith("tudatpy."):
                raise AssertionError("TudatPy was imported")
            return None
    sys.meta_path.insert(0, BlockTudat())
def no_network(*args, **kwargs):
    raise AssertionError("network access attempted")
socket.socket.connect = no_network

from ephem_toolkit.core.backend import load_backend
from ephem_toolkit.core.frame_utils import Frame, bind_frame_conversion
from ephem_toolkit.core.time_utils import datetime_to_tt_s
import ephem_toolkit.propagate_omm.propagation
from ephem_toolkit.core.ccsds.omm import CcsdsOmm
from ephem_toolkit.propagate_omm.__main__ import main as propagate_omm
from ephem_toolkit.xform_oem.__main__ import main as xform_oem

instant = datetime(2004, 4, 6, 7, 51, 28, tzinfo=timezone.utc)
time_module = load_backend("time")
assert time_module.tdb_s_to_datetime(time_module.datetime_to_tdb_s(instant)) == instant
convert = bind_frame_conversion(Frame.TEME, Frame.ITRF)
assert np.isfinite(convert(datetime_to_tt_s(instant), np.ones(6))).all()

directory = Path(sys.argv[1])
omm = CcsdsOmm(
    version=3.0, creation_date="2004-01-01T00:00:00", originator="test",
    object_name="TEST", object_id="2004-001A", center_name="EARTH",
    ref_frame="J2000", time_system="UTC", mean_element_theory="KEPLER",
    epoch="2004-04-06T07:51:28", mean_motion=15.0, eccentricity=0.01,
    inclination=51.0, arg_of_pericenter=30.0, ra_of_asc_node=40.0,
    mean_anomaly=50.0,
)
omm_path = directory / "input.omm"
oem_path = directory / "output.oem"
transformed_path = directory / "transformed.oem"
omm.to_file(omm_path)
assert propagate_omm([str(omm_path), "-o", str(oem_path), "--duration", "1m",
                      "--step", "30"]) == 0
xform_oem([str(oem_path), "-o", str(transformed_path), "--x-ref-frame", "ITRF"])
assert "REF_FRAME" in transformed_path.read_text()
assert "ITRF" in transformed_path.read_text()
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path), hide_tudat],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).resolve().parents[3] / "src"),
            "EPHEM_TOOLKIT_BACKEND": "auto",
            "XDG_CONFIG_HOME": str(tmp_path),
        },
    )
    if result.returncode == 77:
        pytest.skip("TudatPy and Astropy share the same site-packages directory")
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(
    importlib.util.find_spec("tudatpy") is None, reason="TudatPy is not installed"
)
def test_tudat_sgp4_loads_kernels_offline_in_fresh_process(tmp_path: Path) -> None:
    code = """
import socket

def no_network(*args, **kwargs):
    raise AssertionError("network access attempted")
socket.socket.connect = no_network

from ephem_toolkit.core.backend import load_backend

sgp4 = load_backend("sgp4")
ephemeris = sgp4.create_ephemeris(
    "1 25544U 98067A   19343.69339541  .00001764  00000-0  38792-4 0  9991",
    "2 25544  51.6439 211.2001 0007417  17.6667  85.6398 15.50103472202482",
    "ISS",
)
assert ephemeris.tle.norad_catalog_number == 25544
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "EPHEM_TOOLKIT_BACKEND": "tudatpy",
            "XDG_CACHE_HOME": str(tmp_path),
        },
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(
    importlib.util.find_spec("tudatpy") is None, reason="TudatPy is not installed"
)
def test_tudat_numerical_propagation_is_offline(tmp_path: Path) -> None:
    code = """
import socket

def no_network(*args, **kwargs):
    raise AssertionError("network access attempted")
socket.socket.connect = no_network

import numpy as np
from ephem_toolkit.core.propagator.numerical import (
    NumericalInitialState, NumericalPropagatorConfig, create_numerical_propagator,
)

config = NumericalPropagatorConfig(
    satellite_name="TEST", satellite_mass_kg=30, integrator_method="rkdp_87",
    integrator_step_size_values_s=(10.0,), earth_spherical_harmonic_gravity_degree=2,
    earth_spherical_harmonic_gravity_order=2, satellite_drag_area_m2=0.1,
    is_srp_on=False, srp_coefficient=1.2, is_earth_drag_on=False,
    satellite_drag_coefficient=2.2, is_moon_gravity_on=False,
    is_sun_gravity_on=False, is_venus_gravity_on=False, is_mars_gravity_on=False,
)
initial = NumericalInitialState(np.array([7000000, 0, 0, 0, 7500, 0]), 0.0)
propagator = create_numerical_propagator(config, initial)
epoch, state = propagator.propagate_to(10.0)
assert epoch == 10.0 and np.isfinite(state).all()
data = propagator.dependent_variables
assert data is not None
assert data.series[0].header_prefix == "total_acceleration//TEST//"
assert data.series[0].values.shape == (len(data.epochs_tt_s), 3)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "EPHEM_TOOLKIT_BACKEND": "tudatpy",
            "XDG_CACHE_HOME": str(tmp_path),
        },
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("module", "filename", "arguments", "capability"),
    [
        ("ephem_toolkit.tle_info", "ISS-ZARYA_1998-067A.tle", [], "tle-info"),
        ("ephem_toolkit.propagate_tle", "ISS-ZARYA_1998-067A.tle", ["-o", "-"], "sgp4"),
        (
            "ephem_toolkit.tle_to_opm",
            "ISS-ZARYA_1998-067A.tle",
            ["-o", "-", "--fit-model", "numerical"],
            "sgp4",
        ),
        (
            "ephem_toolkit.omm_to_opm",
            "ISS-ZARYA_1998-067A.omm",
            ["-o", "-", "--fit-model", "numerical"],
            "sgp4",
        ),
    ],
)
def test_cli_backend_overrides_environment(
    tmp_path: Path, module: str, filename: str, arguments: list[str], capability: str
) -> None:
    input_file = Path(__file__).resolve().parents[2] / "data" / filename
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            module,
            str(input_file),
            *arguments,
            "--backend",
            "astropy",
        ],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "EPHEM_TOOLKIT_BACKEND": "tudatpy",
            "XDG_CONFIG_HOME": str(tmp_path),
        },
    )
    assert result.returncode != 0
    assert f"Backend 'astropy' does not support {capability}" in result.stderr
