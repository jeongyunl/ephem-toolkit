"""Vallado reference and backend contract tests for optional SGP4."""

from datetime import datetime, timezone

import numpy as np
import pytest

pytest.importorskip("sgp4")

from ephem_toolkit.core.backend import use_backend
from ephem_toolkit.core.backends.astropy import sgp4
from ephem_toolkit.core.time_utils import datetime_to_tt_s
from ephem_toolkit.core.tle import Tle, tle_epoch_to_tt_s

NEAR = (
    "1 00005U 58002B   00179.78495062  .00000023  00000-0  28098-4 0  4753",
    "2 00005  34.2682 348.7242 1859667 331.7664  19.3264 10.82419157413667",
)
DEEP = (
    "1 04632U 70093B   04031.91070959 -.00000084  00000-0  10000-3 0  9955",
    "2 04632  11.4628 273.1101 1450506 207.6000 143.9350  1.20231981 44145",
)


@pytest.mark.parametrize(
    ("lines", "minutes", "reference"),
    [
        (
            NEAR,
            0,
            [
                7022.46529266,
                -1400.08296755,
                0.03995155,
                1.893841015,
                6.405893759,
                4.534807250,
            ],
        ),
        (
            NEAR,
            360,
            [
                -7154.03120202,
                -3783.17682504,
                -3536.19412294,
                4.741887409,
                -4.151817765,
                -2.093935425,
            ],
        ),
        (
            DEEP,
            0,
            [
                2334.11450085,
                -41920.44035349,
                -0.03867437,
                2.826321032,
                -0.065091664,
                0.570936053,
            ],
        ),
        (
            DEEP,
            -5184,
            [
                -29020.02587128,
                13819.84419063,
                -5713.33679183,
                -1.768068390,
                -3.235371192,
                -0.395206135,
            ],
        ),
    ],
)
def test_vallado_teme_reference(lines, minutes, reference, monkeypatch) -> None:
    # Vallado SGP4 verification tcppver.out: TEME km and km/s, WGS-72.
    monkeypatch.setattr(
        sgp4, "bind_frame_conversion_batch", lambda *args: lambda t, s: s
    )
    parsed = Tle.from_text("\n".join(lines))
    epoch = tle_epoch_to_tt_s(parsed.epoch_year, parsed.epoch_day)
    result = sgp4.create_ephemeris(*lines, "test").cartesian_state(epoch + 60 * minutes)
    np.testing.assert_allclose(
        result[:3], np.array(reference[:3]) * 1000, atol=0.01, rtol=0
    )
    np.testing.assert_allclose(
        result[3:], np.array(reference[3:]) * 1000, atol=1e-5, rtol=0
    )


def test_leap_second_boundary_and_errors(monkeypatch) -> None:
    monkeypatch.setattr(
        sgp4, "bind_frame_conversion_batch", lambda *args: lambda t, s: s
    )
    ephemeris = sgp4.create_ephemeris(*NEAR, "test")
    dates = []

    class Satellite:
        def sgp4(self, jd, fraction):
            dates.append((jd, fraction))
            return 0, (1, 2, 3), (4, 5, 6)

    ephemeris.satellite = Satellite()
    before = datetime_to_tt_s(datetime(2016, 12, 31, 23, 59, 59, tzinfo=timezone.utc))
    after = datetime_to_tt_s(datetime(2017, 1, 1, tzinfo=timezone.utc))
    ephemeris.cartesian_state(before)
    ephemeris.cartesian_state(after)
    elapsed = ((dates[1][0] - dates[0][0]) + (dates[1][1] - dates[0][1])) * 86400
    assert elapsed == pytest.approx(1, abs=1e-6)
    ephemeris.cartesian_state(after + 0.0001)
    subsecond = (
        (dates[2][0] - dates[1][0]) + (dates[2][1] - dates[1][1])
    ) * 86400
    assert subsecond == pytest.approx(0.0001, abs=2e-8)
    with pytest.raises(ValueError, match="UTC leap second"):
        ephemeris.cartesian_state(before + 1.5)
    with pytest.raises(ValueError, match="finite"):
        ephemeris.cartesian_state(float("nan"))

    class FailedSatellite:
        def sgp4(self, jd, fraction):
            return 6, (0, 0, 0), (0, 0, 0)

    ephemeris.satellite = FailedSatellite()
    with pytest.raises(RuntimeError, match="code 6"):
        ephemeris.cartesian_state(after)


@pytest.mark.parametrize("lines", [NEAR, DEEP])
def test_tudat_and_astropy_j2000_agree(lines) -> None:
    pytest.importorskip("tudatpy")
    parsed = Tle.from_text("\n".join(lines))
    epoch = tle_epoch_to_tt_s(parsed.epoch_year, parsed.epoch_day)
    with use_backend("astropy"):
        from ephem_toolkit.core.propagator.sgp4 import Sgp4Propagator

        alternative = Sgp4Propagator(parsed)
    with use_backend("tudatpy"):
        tudat = Sgp4Propagator(parsed)
    for offset in (0, 3600, 86400):
        alt_state = alternative.propagate_to(epoch + offset)[1]
        tudat_state = tudat.propagate_to(epoch + offset)[1]
        assert np.linalg.norm(alt_state[:3] - tudat_state[:3]) < 10
        assert np.linalg.norm(alt_state[3:] - tudat_state[3:]) < 0.01
