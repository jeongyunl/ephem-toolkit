"""Serialize toolkit operations that temporarily alter Astropy IERS state."""

from __future__ import annotations

from contextlib import contextmanager
from threading import RLock
from typing import Iterator

import numpy as np
from astropy.time import Time
from astropy.utils import iers

from ...backend import BackendError

_lock = RLock()
_table: iers.IERS | None = None


@contextmanager
def offline_iers() -> Iterator[iers.IERS]:
    """Pin packaged IERS-A data and disable downloads during an operation."""
    global _table
    with _lock, iers.conf.set_temp("auto_download", False):
        if _table is None:
            try:
                _table = iers.IERS_A.open(iers.IERS_A_FILE)
            except (OSError, ValueError) as error:
                raise BackendError(
                    "Astropy Earth-orientation data are unavailable; "
                    "install or update the astropy-iers-data package"
                ) from error
        with iers.earth_orientation_table.set(_table):
            yield _table


def validate_earth_orientation_epoch(epoch: Time, table: iers.IERS) -> None:
    """Reject epochs outside the available Earth-orientation data."""
    try:
        _, ut1_status = table.ut1_utc(epoch, return_status=True)
        _, _, polar_motion_status = table.pm_xy(epoch, return_status=True)
    except (iers.IERSRangeError, ValueError) as error:
        raise BackendError(
            f"Astropy Earth-orientation data do not cover epoch {epoch.isot}"
        ) from error

    invalid = np.isin(
        ut1_status, (iers.TIME_BEFORE_IERS_RANGE, iers.TIME_BEYOND_IERS_RANGE)
    ) | np.isin(
        polar_motion_status, (iers.TIME_BEFORE_IERS_RANGE, iers.TIME_BEYOND_IERS_RANGE)
    )
    if np.any(invalid):
        invalid_epoch = (
            epoch if epoch.isscalar else epoch[int(np.flatnonzero(invalid)[0])]
        )
        raise BackendError(
            f"Astropy Earth-orientation data do not cover epoch {invalid_epoch.isot}; "
            "update the local astropy-iers-data package"
        )
