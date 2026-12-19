"""Integration coverage for composed OPM-to-TLE workflows."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import numpy as np
import pytest

from ephem_toolkit.core.ccsds.opm import (
    CcsdsOpm,
    OpmHeader,
    OpmKeplerianElements,
    OpmStateVector,
)
from ephem_toolkit.core.ccsds.oem import CcsdsOem
from ephem_toolkit.core import time_utils
from ephem_toolkit.core.propagator.kepler import keplerian_to_cartesian
from ephem_toolkit.oem_to_tle import main as oem_to_tle_main
from ephem_toolkit.propagate_kepler import main as propagate_kepler_main
from ephem_toolkit.propagate_orbit import main as propagate_orbit_main


def _write_j2000_opm(tmp_path: Path) -> Path:
    source = tmp_path / "source-j2000.opm"
    CcsdsOpm(
        header=OpmHeader(
            version=3.0,
            comments=["SOURCE_COMMENT: numerical OPM input"],
            creation_date="2026-05-20T00:00:00.000",
            originator="test",
            classification="C",
            message_id="OPM-SOURCE-MESSAGE",
        ),
        metadata={
            "OBJECT_NAME": "NUMERICAL TEST SAT",
            "OBJECT_ID": "2024-001A",
            "CENTER_NAME": "EARTH",
            "REF_FRAME": "J2000",
            "TIME_SYSTEM": "UTC",
        },
        state_vector=OpmStateVector(
            epoch="2026-05-20T12:00:00.000",
            x=6778.0,
            y=0.0,
            z=0.0,
            x_dot=0.0,
            y_dot=5.4,
            z_dot=5.4,
        ),
    ).to_file(source)
    return source


def _write_j2000_kepler_opm(tmp_path: Path) -> Path:
    source = tmp_path / "source-kepler-j2000.opm"
    elements_m_rad = np.array(
        [
            6_778_000.0,
            0.001,
            np.radians(51.6),
            np.radians(30.0),
            np.radians(45.0),
            np.radians(10.0),
        ]
    )
    state_m = keplerian_to_cartesian(elements_m_rad)
    CcsdsOpm(
        header=OpmHeader(
            version=3.0,
            comments=["SOURCE_COMMENT: Kepler OPM input"],
            creation_date="2026-05-20T00:00:00.000",
            originator="test",
            classification="C",
            message_id="OPM-SOURCE-MESSAGE",
        ),
        metadata={
            "OBJECT_NAME": "KEPLER TEST SAT",
            "OBJECT_ID": "2024-002A",
            "CENTER_NAME": "EARTH",
            "REF_FRAME": "J2000",
            "TIME_SYSTEM": "UTC",
        },
        state_vector=OpmStateVector(
            epoch="2026-05-20T12:00:00.000",
            x=float(state_m[0] / 1000.0),
            y=float(state_m[1] / 1000.0),
            z=float(state_m[2] / 1000.0),
            x_dot=float(state_m[3] / 1000.0),
            y_dot=float(state_m[4] / 1000.0),
            z_dot=float(state_m[5] / 1000.0),
        ),
        keplerian_elements=OpmKeplerianElements(
            semi_major_axis=elements_m_rad[0] / 1000.0,
            eccentricity=elements_m_rad[1],
            inclination=np.degrees(elements_m_rad[2]),
            ra_of_asc_node=np.degrees(elements_m_rad[4]),
            arg_of_pericenter=np.degrees(elements_m_rad[3]),
            gm=398600.4418,
            true_anomaly=np.degrees(elements_m_rad[5]),
        ),
    ).to_file(source)
    return source


def _assert_valid_tle(path: Path) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()[-2:]
    assert lines[0].startswith("1 ") and len(lines[0]) == 69
    assert lines[1].startswith("2 ") and len(lines[1]) == 69
    for line in lines:
        checksum = sum(int(character) for character in line[:68] if character.isdigit())
        checksum += line[:68].count("-")
        assert line[68] == str(checksum % 10)


def _assert_opm_intermediate_oem(source_path: Path, oem_path: Path) -> None:
    source_opm = CcsdsOpm.from_file(source_path)
    generated_oem = CcsdsOem.from_file(oem_path)
    first_epoch = time_utils.tt_s_to_datetime(generated_oem.states[0][0])
    last_epoch = time_utils.tt_s_to_datetime(generated_oem.states[-1][0])
    assert generated_oem.meta.object_name == source_opm.metadata["OBJECT_NAME"]
    assert generated_oem.meta.object_id == source_opm.metadata["OBJECT_ID"]
    assert generated_oem.meta.center_name.lower() == "earth"
    assert generated_oem.meta.ref_frame == "J2000"
    assert generated_oem.meta.time_system == "UTC"
    assert source_opm.header.comments[0] in generated_oem.meta.comments
    assert generated_oem.header.classification == source_opm.header.classification
    assert generated_oem.header.message_id == source_opm.header.message_id
    assert generated_oem.header.originator == "ephem-toolkit"
    assert generated_oem.header.creation_date
    assert generated_oem.header.creation_date != source_opm.header.creation_date
    assert abs(
        time_utils.iso8601_to_datetime(generated_oem.meta.start_time) - first_epoch
    ) <= timedelta(milliseconds=1)
    assert abs(
        time_utils.iso8601_to_datetime(generated_oem.meta.stop_time) - last_epoch
    ) <= timedelta(milliseconds=1)


def test_opm_to_tle_composes_kepler_propagation_and_sgp4_fit(tmp_path: Path) -> None:
    source = _write_j2000_kepler_opm(tmp_path)
    reference_oem = tmp_path / "reference.oem"
    output_tle = tmp_path / "output.tle"
    fit_report = tmp_path / "output.fit.json"

    assert (
        propagate_kepler_main(
            [
                str(source),
                "--duration",
                "2h",
                "--step",
                "5m",
                "--output",
                str(reference_oem),
            ]
        )
        == 0
    )
    _assert_opm_intermediate_oem(source, reference_oem)
    oem_to_tle_main(
        [
            str(reference_oem),
            "--fit-span",
            "2h",
            "--source-model",
            "two-body",
            "--fit-report",
            str(fit_report),
            "--output",
            str(output_tle),
        ]
    )

    _assert_valid_tle(output_tle)
    report = json.loads(fit_report.read_text(encoding="utf-8"))
    assert report["status"] == "converged"
    assert report["provenance"]["source"] == "OEM/two-body"
    assert report["provenance"]["target_model"] == "SGP4"
    assert report["diagnostics"]["n_records"] == 25


@pytest.mark.requires_tudatpy
def test_opm_to_tle_composes_numerical_propagation_and_sgp4_fit(tmp_path: Path) -> None:
    source = _write_j2000_opm(tmp_path)
    reference_oem = tmp_path / "numerical-reference.oem"
    output_tle = tmp_path / "numerical-output.tle"
    fit_report = tmp_path / "numerical-output.fit.json"

    propagate_orbit_main(
        [str(source), "--duration", "2h", "--output", str(reference_oem)]
    )
    _assert_opm_intermediate_oem(source, reference_oem)
    oem_to_tle_main(
        [
            str(reference_oem),
            "--fit-span",
            "2h",
            "--source-model",
            "numerical",
            "--fit-report",
            str(fit_report),
            "--output",
            str(output_tle),
        ]
    )

    _assert_valid_tle(output_tle)
    report = json.loads(fit_report.read_text(encoding="utf-8"))
    assert report["status"] == "converged"
    assert report["provenance"]["source"] == "OEM/numerical"
    assert report["provenance"]["target_model"] == "SGP4"
    assert report["diagnostics"]["n_records"] == 50
