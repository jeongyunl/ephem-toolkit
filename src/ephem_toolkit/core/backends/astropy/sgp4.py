"""SGP4 ephemeris using the optional sgp4 package and Astropy frames."""

from __future__ import annotations

import math
from typing import Callable

import numpy as np
from sgp4.api import SGP4_ERRORS, WGS72, Satrec

from ...consts import J2000_JULIAN_DAY, METERS_PER_KILOMETER, SECONDS_PER_DAY
from ...frame_utils import Frame, FrameConversionMethod, bind_frame_conversion_batch
from ...time_utils import is_utc_leap_second, tt_minus_utc_seconds


class Sgp4Ephemeris:
    """Convert WGS-72 SGP4 TEME states to Earth-centered J2000 SI states."""

    def __init__(self, line1: str, line2: str, body_name: str) -> None:
        self.satellite = Satrec.twoline2rv(line1, line2, WGS72)
        self.body_name = body_name
        self._convert: Callable[[np.ndarray, np.ndarray], np.ndarray] = (
            bind_frame_conversion_batch(
                Frame.TEME, Frame.J2000, FrameConversionMethod.ASTROPY
            )
        )

    def cartesian_state(self, epoch_tt_s: float) -> np.ndarray:
        if not math.isfinite(epoch_tt_s):
            raise ValueError("SGP4 epoch must be finite")
        if is_utc_leap_second(epoch_tt_s):
            raise ValueError("SGP4 cannot represent an epoch during a UTC leap second")
        utc_s = epoch_tt_s - tt_minus_utc_seconds(epoch_tt_s)
        days, seconds = divmod(utc_s, SECONDS_PER_DAY)
        error, position, velocity = self.satellite.sgp4(
            J2000_JULIAN_DAY + days, seconds / SECONDS_PER_DAY
        )
        if error:
            message = SGP4_ERRORS.get(error, "unknown SGP4 error")
            raise RuntimeError(
                f"SGP4 propagation failed for {self.body_name}: {message} "
                f"(code {error})"
            )
        state = np.array((*position, *velocity), dtype=float) * METERS_PER_KILOMETER
        return self._convert(np.asarray([epoch_tt_s]), state[np.newaxis, :])[0]


def create_ephemeris(line1: str, line2: str, body_name: str) -> Sgp4Ephemeris:
    return Sgp4Ephemeris(line1, line2, body_name)
