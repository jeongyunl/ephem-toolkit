"""Independent reference checks for the Astropy frame plugin."""

from contextlib import nullcontext
from datetime import datetime, timezone
from threading import Event, Thread

import numpy as np
import pytest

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


def test_offline_iers_warns_for_predicted_earth_orientation() -> None:
    from astropy.time import Time
    from astropy.utils import iers

    from ephem_toolkit.core.backends.astropy._iers import (
        validate_earth_orientation_epoch,
    )

    class PredictedTable:
        def ut1_utc(self, _epoch: Time, return_status: bool = False):
            assert return_status
            return None, iers.FROM_IERS_A_PREDICTION

    with pytest.warns(UserWarning, match="predicted Earth-orientation"):
        validate_earth_orientation_epoch(
            Time("2026-01-01", scale="tt"),
            PredictedTable(),
        )


@pytest.mark.parametrize(
    "status_name",
    ["TIME_BEFORE_IERS_RANGE", "TIME_BEYOND_IERS_RANGE"],
)
def test_offline_iers_rejects_uncovered_epoch(status_name: str) -> None:
    from astropy.time import Time
    from astropy.utils import iers

    from ephem_toolkit.core.backends.astropy._iers import (
        validate_earth_orientation_epoch,
    )

    class UncoveredTable:
        def ut1_utc(self, _epoch: Time, return_status: bool = False):
            assert return_status
            return None, getattr(iers, status_name)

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
        restored = to_itrf(epoch, result)
    np.testing.assert_allclose(
        result[:3], expected[:3], atol=POSITION_TOLERANCE_M, rtol=0
    )
    np.testing.assert_allclose(
        result[3:], expected[3:], atol=VELOCITY_TOLERANCE_M_S, rtol=0
    )
    np.testing.assert_allclose(
        restored[:3],
        terrestrial[:3],
        atol=ROUND_TRIP_POSITION_TOLERANCE_M,
        rtol=0,
    )
    np.testing.assert_allclose(
        restored[3:],
        terrestrial[3:],
        atol=ROUND_TRIP_VELOCITY_TOLERANCE_M_S,
        rtol=0,
    )


def test_legacy_itrf1993_label_normalizes_to_itrf() -> None:
    assert normalize_frame("ITRF1993") is Frame.ITRF
    assert normalize_frame("ITRF93") is Frame.ITRF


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


def test_astropy_rejects_uncovered_epoch() -> None:
    with use_backend("astropy"):
        with pytest.raises(BackendError, match="do not cover"):
            bind_frame_conversion(Frame.J2000, Frame.ITRF)(1e11, np.ones(6))
