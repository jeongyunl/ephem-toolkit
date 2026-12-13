"""Independent reference checks for the Astropy frame plugin."""

import importlib.util
import warnings
from contextlib import nullcontext
from datetime import datetime, timezone
from threading import Event, Thread

import numpy as np
import pytest

import ephem_toolkit.core.backend as backend
import ephem_toolkit.core.frame_utils as frame_utils
from ephem_toolkit.core.backend import BackendError, use_backend
from ephem_toolkit.core.consts import METERS_PER_KILOMETER
from ephem_toolkit.core.frame_utils import (
    Frame,
    FrameConversionMethod,
    bind_frame_conversion,
    normalize_frame,
)
from ephem_toolkit.core.time_utils import datetime_to_tt_s

POSITION_TOLERANCE_M = 0.3
VELOCITY_TOLERANCE_M_S = 0.01
ROUND_TRIP_POSITION_TOLERANCE_M = 1e-3
ROUND_TRIP_VELOCITY_TOLERANCE_M_S = 1e-5
TEME_REFERENCE_POSITION_TOLERANCE_M = 2.0
TEME_REFERENCE_VELOCITY_TOLERANCE_M_S = 0.002


def test_offline_iers_restores_astropy_setting_on_error() -> None:
    from astropy.utils import iers

    from ephem_toolkit.core.backends.astropy._iers import offline_iers

    original = iers.conf.auto_download
    with pytest.raises(RuntimeError, match="test failure"):
        with offline_iers():
            assert iers.conf.auto_download is False
            raise RuntimeError("test failure")
    assert iers.conf.auto_download is original


def test_offline_iers_reports_missing_local_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from astropy.utils import iers

    from ephem_toolkit.core.backends.astropy._iers import offline_iers

    def missing_file(_path: str) -> None:
        raise OSError("missing IERS-A file")

    monkeypatch.setattr(iers.IERS_A, "open", missing_file)
    with pytest.raises(BackendError, match="astropy-iers-data"):
        with offline_iers():
            pass


@pytest.mark.parametrize(
    ("ut1_predicted", "polar_predicted"), [(True, False), (False, True), (True, True)]
)
def test_offline_iers_accepts_predicted_earth_orientation_without_warning(
    ut1_predicted: bool, polar_predicted: bool
) -> None:
    from astropy.time import Time
    from astropy.utils import iers

    from ephem_toolkit.core.backends.astropy._iers import (
        validate_earth_orientation_epoch,
    )

    class PredictedTable:
        def ut1_utc(self, _epoch: Time, return_status: bool = False):
            assert return_status
            status = iers.FROM_IERS_A_PREDICTION if ut1_predicted else iers.FROM_IERS_B
            return None, status

        def pm_xy(self, _epoch: Time, return_status: bool = False):
            assert return_status
            status = (
                iers.FROM_IERS_A_PREDICTION if polar_predicted else iers.FROM_IERS_B
            )
            return None, None, status

    with warnings.catch_warnings():
        warnings.simplefilter("error", UserWarning)
        validate_earth_orientation_epoch(
            Time("2026-01-01", scale="tt"),
            PredictedTable(),
        )


@pytest.mark.parametrize(
    "status_name",
    ["TIME_BEFORE_IERS_RANGE", "TIME_BEYOND_IERS_RANGE"],
)
@pytest.mark.parametrize("uncovered_quantity", ["ut1", "polar_motion"])
def test_offline_iers_rejects_uncovered_epoch(
    status_name: str, uncovered_quantity: str
) -> None:
    from astropy.time import Time
    from astropy.utils import iers

    from ephem_toolkit.core.backends.astropy._iers import (
        validate_earth_orientation_epoch,
    )

    class UncoveredTable:
        def ut1_utc(self, _epoch: Time, return_status: bool = False):
            assert return_status
            status = (
                getattr(iers, status_name)
                if uncovered_quantity == "ut1"
                else iers.FROM_IERS_B
            )
            return None, status

        def pm_xy(self, _epoch: Time, return_status: bool = False):
            assert return_status
            status = (
                getattr(iers, status_name)
                if uncovered_quantity == "polar_motion"
                else iers.FROM_IERS_B
            )
            return None, None, status

    with pytest.raises(BackendError, match="do not cover"):
        validate_earth_orientation_epoch(
            Time("1900-01-01", scale="tt"),
            UncoveredTable(),
        )


def test_offline_iers_serializes_concurrent_toolkit_operations() -> None:
    from ephem_toolkit.core.backends.astropy._iers import offline_iers

    started = Event()
    entered = Event()

    def worker() -> None:
        started.set()
        with offline_iers():
            entered.set()

    with offline_iers():
        thread = Thread(target=worker)
        thread.start()
        assert started.wait(2)
        assert not entered.wait(0.05)
    thread.join(timeout=2)
    assert not thread.is_alive()
    assert entered.is_set()


def test_frame_conversion_rejects_stale_truncated_iers_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from astropy.utils import iers

    table = iers.IERS_A.open(iers.IERS_A_FILE)[:30]
    monkeypatch.setattr(iers.IERS_A, "open", lambda _path: table)
    epoch = datetime_to_tt_s(datetime(2024, 4, 6, tzinfo=timezone.utc))
    with pytest.raises(BackendError, match="do not cover"):
        bind_frame_conversion("J2000", "ITRF", "astropy")(epoch, np.ones(6))


def test_vallado_teme_itrf_reference() -> None:
    # Vallado et al., AIAA 2006-6753, Appendix C.
    epoch = datetime_to_tt_s(
        datetime(2004, 4, 6, 7, 51, 28, 386000, tzinfo=timezone.utc)
    )
    terrestrial = (
        np.array(
            [
                -1033.479383,
                7901.295274,
                6380.3565958,
                -3.225636520,
                -2.872451450,
                5.531924446,
            ]
        )
        * METERS_PER_KILOMETER
    )
    expected = (
        np.array(
            [
                5094.1801621,
                6127.6446505,
                6380.3445327,
                -4.746131487,
                0.785818041,
                5.531931288,
            ]
        )
        * METERS_PER_KILOMETER
    )
    with use_backend("astropy"):
        to_teme = bind_frame_conversion(
            Frame.ITRF, Frame.TEME, FrameConversionMethod.ASTROPY
        )
        to_itrf = bind_frame_conversion(
            Frame.TEME, Frame.ITRF, FrameConversionMethod.ASTROPY
        )
        result = to_teme(epoch, terrestrial)
        inverse_result = to_itrf(epoch, expected)
        restored = to_itrf(epoch, result)
    np.testing.assert_allclose(
        result[:3], expected[:3], atol=POSITION_TOLERANCE_M, rtol=0
    )
    np.testing.assert_allclose(
        result[3:], expected[3:], atol=VELOCITY_TOLERANCE_M_S, rtol=0
    )
    np.testing.assert_allclose(
        inverse_result[:3],
        terrestrial[:3],
        atol=POSITION_TOLERANCE_M,
        rtol=0,
    )
    np.testing.assert_allclose(
        inverse_result[3:],
        terrestrial[3:],
        atol=VELOCITY_TOLERANCE_M_S,
        rtol=0,
    )
    np.testing.assert_allclose(
        restored[:3], terrestrial[:3], atol=ROUND_TRIP_POSITION_TOLERANCE_M, rtol=0
    )
    np.testing.assert_allclose(
        restored[3:], terrestrial[3:], atol=ROUND_TRIP_VELOCITY_TOLERANCE_M_S, rtol=0
    )


@pytest.mark.parametrize("method", ["astropy", "tudatpy-iau2006"])
@pytest.mark.parametrize("inverse", [False, True])
def test_vallado_teme_j2000_reference(method: str, inverse: bool) -> None:
    if method.startswith("tudatpy") and importlib.util.find_spec("tudatpy") is None:
        pytest.skip("TudatPy is not installed")
    # Vallado et al., AIAA 2006-6753 Rev. 3, Appendix C, of-date example.
    # Its IAU 1976/1980 model differs from Astropy's GCRS realization.
    epoch = datetime_to_tt_s(
        datetime(2000, 6, 30, 18, 50, 19, 733568, tzinfo=timezone.utc)
    )
    teme = np.array(
        [-9060.47373569, 4658.70952502, 813.68673153,
         -2.232832783, -4.110453490, -3.157345433]
    ) * METERS_PER_KILOMETER
    j2000 = np.array(
        [-9059.9415541, 4659.6971990, 813.9569402,
         -2.233347413, -4.110136158, -3.157394560]
    ) * METERS_PER_KILOMETER
    source, target, state, expected = (
        ("J2000", "TEME", j2000, teme)
        if inverse
        else ("TEME", "J2000", teme, j2000)
    )
    result = bind_frame_conversion(source, target, method)(epoch, state)
    np.testing.assert_allclose(
        result[:3], expected[:3], atol=TEME_REFERENCE_POSITION_TOLERANCE_M, rtol=0
    )
    np.testing.assert_allclose(
        result[3:], expected[3:], atol=TEME_REFERENCE_VELOCITY_TOLERANCE_M_S, rtol=0
    )


@pytest.mark.skipif(
    importlib.util.find_spec("tudatpy") is None, reason="TudatPy is not installed"
)
@pytest.mark.parametrize("year", [2004, 2010, 2021, 2024])
@pytest.mark.parametrize(("source", "target"), [("TEME", "J2000"), ("J2000", "TEME")])
def test_teme_backends_agree_across_epochs(year: int, source: str, target: str) -> None:
    epoch = datetime_to_tt_s(datetime(year, 4, 6, 7, 51, tzinfo=timezone.utc))
    state = np.array([7e6, 2e6, -1e6, -1000, 7000, 1300])
    astropy_result = bind_frame_conversion(source, target, "astropy")(epoch, state)
    tudat_result = bind_frame_conversion(source, target, "tudatpy-iau2006")(
        epoch, state
    )
    np.testing.assert_allclose(
        tudat_result[:3],
        astropy_result[:3],
        atol=TEME_REFERENCE_POSITION_TOLERANCE_M,
        rtol=0,
    )
    np.testing.assert_allclose(
        tudat_result[3:],
        astropy_result[3:],
        atol=TEME_REFERENCE_VELOCITY_TOLERANCE_M_S,
        rtol=0,
    )


def test_legacy_itrf1993_label_normalizes_to_itrf() -> None:
    assert normalize_frame("ITRF1993") is Frame.ITRF
    assert normalize_frame("ITRF93") is Frame.ITRF


@pytest.mark.parametrize("method", ["astropy", "tudatpy-iau2006"])
@pytest.mark.parametrize("alias", ["J2000", "EME2000", "ICRF", "GCRF"])
def test_inertial_aliases_follow_j2000_dispatch(method: str, alias: str) -> None:
    if method.startswith("tudatpy") and importlib.util.find_spec("tudatpy") is None:
        pytest.skip("TudatPy is not installed")
    epoch = datetime_to_tt_s(datetime(2004, 4, 6, tzinfo=timezone.utc))
    state = np.array([7e6, 2e6, -1e6, -1000, 7000, 1300])
    expected = bind_frame_conversion("J2000", "TEME", method)(epoch, state)
    actual = bind_frame_conversion(alias, "TEME", method)(epoch, state)
    np.testing.assert_array_equal(actual, expected)


@pytest.mark.parametrize(
    ("method", "backend_name"),
    [
        (FrameConversionMethod.TUDATPY_SPICE, "tudatpy"),
        (FrameConversionMethod.TUDATPY_IAU2006, "tudatpy"),
        (FrameConversionMethod.ASTROPY, "astropy"),
    ],
)
def test_explicit_frame_method_selects_backend(
    monkeypatch: pytest.MonkeyPatch,
    method: FrameConversionMethod,
    backend_name: str,
) -> None:
    calls: list[tuple[str, str, float, str]] = []
    selected_backends: list[str] = []

    class FakeBackend:
        def convert_frame(
            self, source, target, epoch, state, conversion_method="auto"
        ) -> np.ndarray:
            calls.append((source, target, epoch, conversion_method))
            return state

    monkeypatch.setattr(frame_utils, "load_backend", lambda _capability: FakeBackend())

    def selected_backend(name: str):
        selected_backends.append(name)
        return nullcontext()

    monkeypatch.setattr(frame_utils, "use_backend", selected_backend)

    converter = bind_frame_conversion(Frame.J2000, Frame.ITRF, method)
    state = np.ones(6)
    np.testing.assert_array_equal(converter(123.0, state), state)

    assert selected_backends == [backend_name]
    assert calls == [("J2000", "ITRF", 123.0, method.value)]


def test_explicit_method_overrides_and_restores_backend_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = np.array([7e6, 0, 0, 0, 7500, 0])
    epoch = datetime_to_tt_s(datetime(2004, 4, 6, tzinfo=timezone.utc))
    with use_backend("astropy"):
        expected = bind_frame_conversion("J2000", "ITRF")(epoch, state)
    original_find_spec = importlib.util.find_spec

    def find_spec(name, *args, **kwargs):
        if name == "tudatpy":
            return None
        return original_find_spec(name, *args, **kwargs)

    monkeypatch.setattr(importlib.util, "find_spec", find_spec)
    with use_backend("tudatpy"):
        converter = bind_frame_conversion("J2000", "ITRF", "astropy")
        with pytest.raises(BackendError, match="requested 'tudatpy'"):
            backend.load_backend("numerical")
        np.testing.assert_array_equal(converter(epoch, state), expected)


def test_unavailable_explicit_method_does_not_fall_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_find_spec = importlib.util.find_spec

    def find_spec(name, *args, **kwargs):
        if name == "astropy":
            return None
        return original_find_spec(name, *args, **kwargs)

    monkeypatch.setattr(importlib.util, "find_spec", find_spec)
    with use_backend("tudatpy"):
        with pytest.raises(BackendError, match="requested 'astropy'"):
            bind_frame_conversion("J2000", "ITRF", "astropy")


def test_frame_computation_failure_does_not_fall_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ephem_toolkit.core.backends.astropy.frame_utils import plugin

    def fail(*args, **kwargs):
        raise BackendError("frame calculation failed")

    monkeypatch.setattr(plugin, "convert_frame", fail)
    with use_backend("tudatpy"):
        converter = bind_frame_conversion("J2000", "ITRF", "astropy")
        with pytest.raises(BackendError, match="frame calculation failed"):
            converter(0.0, np.ones(6))


def test_astropy_rejects_uncovered_epoch() -> None:
    with use_backend("astropy"):
        with pytest.raises(BackendError, match="do not cover"):
            bind_frame_conversion(Frame.J2000, Frame.ITRF)(1e11, np.ones(6))
