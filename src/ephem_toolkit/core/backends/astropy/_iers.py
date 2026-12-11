"""Serialize toolkit operations that temporarily alter Astropy IERS state."""

import warnings
from contextlib import contextmanager
from threading import RLock
from typing import Iterator

from astropy.time import Time
from astropy.utils import iers

from ...backend import BackendError

_lock = RLock()


@contextmanager
def offline_iers() -> Iterator[iers.IERS]:
    """Pin packaged IERS-A data and disable downloads during an operation."""
    with _lock, iers.conf.set_temp("auto_download", False):
        try:
            table = iers.IERS_A.open(iers.IERS_A_FILE)
        except (OSError, ValueError) as error:
            raise BackendError(
                "Astropy Earth-orientation data are unavailable; "
                "install or update the astropy-iers-data package"
            ) from error
        with iers.earth_orientation_table.set(table):
            yield table


def validate_earth_orientation_epoch(epoch: Time, table: iers.IERS) -> None:
    """Reject unsupported IERS coverage and warn for predicted data."""
    try:
        _, ut1_status = table.ut1_utc(epoch, return_status=True)
        _, _, polar_motion_status = table.pm_xy(epoch, return_status=True)
    except (iers.IERSRangeError, ValueError) as error:
        raise BackendError(
            f"Astropy Earth-orientation data do not cover epoch {epoch.isot}"
        ) from error

    statuses = (ut1_status, polar_motion_status)
    if any(
        status in (iers.TIME_BEFORE_IERS_RANGE, iers.TIME_BEYOND_IERS_RANGE)
        for status in statuses
    ):
        raise BackendError(
            f"Astropy Earth-orientation data do not cover epoch {epoch.isot}; "
            "update the local astropy-iers-data package"
        )
    if any(status == iers.FROM_IERS_A_PREDICTION for status in statuses):
        warnings.warn(
            f"Astropy frame/time conversion uses predicted Earth-orientation data "
            f"for epoch {epoch.isot}",
            UserWarning,
            stacklevel=3,
        )
