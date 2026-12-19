"""Exercise backend operations without TudatPy or network access."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.skipif(
    importlib.util.find_spec("sgp4") is None, reason="optional sgp4 is not installed"
)
def test_sgp4_cli_workflows_without_tudat_or_network(tmp_path: Path) -> None:
    code = """
import importlib.abc
import importlib.util
import socket
import sys
from pathlib import Path
import numpy as np

original_find_spec = importlib.util.find_spec
def find_spec(name, *args, **kwargs):
    return None if name == "tudatpy" else original_find_spec(name, *args, **kwargs)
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

from ephem_toolkit.core.ccsds.oem import CcsdsOem
from ephem_toolkit.core.backend import use_backend
from ephem_toolkit.oem_to_omm.fit_tle.refinement import (
    evaluate_tle_states_for_offsets_m,
)
from ephem_toolkit.oem_to_omm.__main__ import main as oem_to_omm
from ephem_toolkit.propagate_tle.__main__ import main as propagate_tle
from ephem_toolkit.propagate_omm.__main__ import main as propagate_omm
from ephem_toolkit.tle_info.__main__ import main as tle_info
from ephem_toolkit.tle_to_omm.__main__ import main as tle_to_omm

directory = Path(sys.argv[1])
tle = directory / "input.tle"
tle.write_text(
    "VANGUARD 1\\n"
    "1 00005U 58002B   00179.78495062  .00000023  00000-0  28098-4 0  4753\\n"
    "2 00005  34.2682 348.7242 1859667 331.7664  19.3264 10.82419157413667\\n"
)
omm = directory / "input.omm"
tle_output = directory / "tle.oem"
omm_output = directory / "omm.oem"
tle_info([str(tle), "--backend", "astropy"])
tle_to_omm([str(tle), "-o", str(omm)])
options = ["--duration", "1m", "--step", "30", "--backend", "astropy"]
assert propagate_tle([str(tle), "-o", str(tle_output), *options]) == 0
assert propagate_omm([str(omm), "-o", str(omm_output), *options]) == 0
a = CcsdsOem.from_file(tle_output)
b = CcsdsOem.from_file(omm_output)
assert a.meta.ref_frame == b.meta.ref_frame == "EME2000"
assert len(a.states) == len(b.states) == 3
for (epoch_a, state_a), (epoch_b, state_b) in zip(a.states, b.states):
    assert epoch_a == epoch_b
    np.testing.assert_allclose(state_a, state_b, rtol=0, atol=0.01)
lines = tle.read_text().splitlines()[-2:]
with use_backend("astropy"):
    fitted_states = evaluate_tle_states_for_offsets_m(*lines, [0.0, 30.0, 60.0])
assert len(fitted_states) == len(a.states)
for state, (_, expected) in zip(fitted_states, a.states):
    np.testing.assert_allclose(state, expected, rtol=0, atol=0.01)
fitted_omm = directory / "fitted.omm"
oem_to_omm([str(tle_output), "-o", str(fitted_omm), "--fit-model", "sgp4",
            "--tle-refinement", "none", "--backend", "astropy"])
assert "MEAN_ELEMENT_THEORY" in fitted_omm.read_text()
"""
    result = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "EPHEM_TOOLKIT_BACKEND": "tudatpy",
            "XDG_CONFIG_HOME": str(tmp_path),
        },
    )
    assert result.returncode == 0, result.stderr
    assert "NORAD catalog number: 5" in result.stdout
    assert "Keplerian state at initial epoch:" in result.stdout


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

from ephem_toolkit.core.backend import BackendError, load_backend, use_backend
from ephem_toolkit.core.ccsds.oem import CcsdsOem
from ephem_toolkit.core.frame_utils import Frame, bind_frame_conversion_batch
from ephem_toolkit.core.time_utils import datetime_to_tt_s
from ephem_toolkit.play_oem.ground_track import states_to_itrf_m_batch
import ephem_toolkit.propagate_omm.propagation
from ephem_toolkit.core.ccsds.omm import CcsdsOmm
from ephem_toolkit.propagate_omm.__main__ import main as propagate_omm
from ephem_toolkit.xform_oem.__main__ import main as xform_oem

instant = datetime(2004, 4, 6, 7, 51, 28, tzinfo=timezone.utc)
time_module = load_backend("time")
assert time_module.tdb_s_to_datetime(time_module.datetime_to_tdb_s(instant)) == instant
convert = bind_frame_conversion_batch(Frame.TEME, Frame.ITRF)
assert np.isfinite(
    convert(np.array([datetime_to_tt_s(instant)]), np.ones((1, 6)))
).all()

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
xform_oem([str(oem_path), "-o", str(transformed_path),
           "--x-ref-frame", "ITRF1993", "--backend", "tudatpy",
           "--frame-method", "astropy"])
source = CcsdsOem.from_file(oem_path)
transformed = CcsdsOem.from_file(transformed_path)
assert transformed.meta.ref_frame == "ITRF"
assert len(transformed.states) == len(source.states) > 1
with use_backend("astropy"):
    expected = bind_frame_conversion_batch("J2000", "ITRF")
    ground_track = states_to_itrf_m_batch(
        np.array([state for _, state in source.states]), "J2000",
        np.array([epoch for epoch, _ in source.states]),
    )
for i, ((epoch, state), (result_epoch, result)) in enumerate(
        zip(source.states, transformed.states)):
    assert epoch == result_epoch
    expected_state = expected(np.array([epoch]), state[np.newaxis, :])[0]
    np.testing.assert_allclose(result, expected_state, rtol=0, atol=0.01)
    np.testing.assert_allclose(ground_track[i], expected_state, rtol=0, atol=1e-8)

try:
    xform_oem([str(oem_path), "-o", str(transformed_path),
               "--x-ref-frame", "ITRF", "--backend", "astropy",
               "--frame-method", "tudatpy-iau2006"])
except BackendError as error:
    assert "requested 'tudatpy'" in str(error)
else:
    raise AssertionError("an unavailable explicit frame method must not fall back")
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
@pytest.mark.parametrize("method", ["tudatpy-spice", "tudatpy-iau2006"])
def test_tudat_frame_method_and_ground_track_offline(
    tmp_path: Path, method: str
) -> None:
    code = """
import socket
import sys
from pathlib import Path
import numpy as np

def no_network(*args, **kwargs):
    raise AssertionError("network access attempted")
socket.socket.connect = no_network

from ephem_toolkit.core.backend import use_backend
from ephem_toolkit.core.ccsds.oem import CcsdsOem
from ephem_toolkit.core.frame_utils import bind_frame_conversion_batch
from ephem_toolkit.play_oem.ground_track import states_to_itrf_m_batch
from ephem_toolkit.xform_oem.__main__ import main as xform_oem

source_path, output_path, method = sys.argv[1:]
source = CcsdsOem.from_file(source_path)
xform_oem([source_path, "-o", output_path, "--x-ref-frame", "ITRF93",
           "--backend", "astropy", "--frame-method", method])
output = CcsdsOem.from_file(output_path)
assert output.meta.ref_frame == "ITRF"
assert len(output.states) == len(source.states) > 1
convert = bind_frame_conversion_batch("J2000", "ITRF", method)
for (epoch, state), (result_epoch, result) in zip(source.states, output.states):
    assert epoch == result_epoch
    np.testing.assert_allclose(
        result, convert(np.array([epoch]), state[np.newaxis, :])[0], rtol=0, atol=0.01
    )

with use_backend("tudatpy"):
    ground_track = states_to_itrf_m_batch(
        np.array([state for _, state in source.states]), "J2000",
        np.array([epoch for epoch, _ in source.states]),
    )
iau = bind_frame_conversion_batch("J2000", "ITRF", "tudatpy-iau2006")
for row, (epoch, state) in zip(ground_track, source.states):
    np.testing.assert_allclose(
        row, iau(np.array([epoch]), state[np.newaxis, :])[0], rtol=0, atol=1e-8
    )
"""
    source = tmp_path / "input.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "CREATION_DATE = 2024-04-06T00:00:00\n"
        "ORIGINATOR = TEST\n"
        "META_START\n"
        "OBJECT_NAME = TEST\n"
        "OBJECT_ID = 2004-001A\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = J2000\n"
        "TIME_SYSTEM = UTC\n"
        "START_TIME = 2024-04-06T07:51:28\n"
        "STOP_TIME = 2024-04-06T07:51:58\n"
        "META_STOP\n"
        "2024-04-06T07:51:28 7000 0 0 0 7.5 0\n"
        "2024-04-06T07:51:58 6996 225 0 -0.24 7.49 0\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(source), str(tmp_path / "output.oem"), method],
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "EPHEM_TOOLKIT_BACKEND": "tudatpy",
            "XDG_CONFIG_HOME": str(tmp_path),
        },
    )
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
            "-c",
            (
                "import importlib.util, runpy, sys; "
                "find = importlib.util.find_spec; "
                "importlib.util.find_spec = lambda name, *a, **k: "
                "None if name == 'sgp4' else find(name, *a, **k); "
                "module = sys.argv.pop(1); "
                "runpy.run_module(module, run_name='__main__')"
            ),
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
    assert f"No available backend supports {capability}" in result.stderr
    assert 'pip install "ephem-toolkit[sgp4]"' in result.stderr
