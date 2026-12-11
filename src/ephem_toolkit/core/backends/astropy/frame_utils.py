"""Offline Astropy backend plugin."""

import warnings

import astropy.units as u
import numpy as np
from astropy.coordinates import (
    GCRS,
    ITRS,
    TEME,
    CartesianDifferential,
    CartesianRepresentation,
)
from astropy.time import Time
from astropy.utils import iers

from ...backend import BackendError
from ...consts import J2000_JULIAN_DAY, SECONDS_PER_DAY
from ._iers import offline_iers


class AstropyBackend:
    def convert_frame(
        self, source: str, target: str, epoch_tt_s: float, state: np.ndarray
    ) -> np.ndarray:
        aliases = {"EME2000": "J2000", "ICRF": "J2000", "GCRF": "J2000"}
        source = aliases.get(source, source)
        target = aliases.get(target, target)
        if source == target:
            return state.copy()

        frames = {"J2000": GCRS, "TEME": TEME, "ITRF": ITRS}
        if source not in frames or target not in frames:
            raise BackendError(f"Astropy cannot convert {source} to {target}")

        with offline_iers():
            epoch = Time(
                J2000_JULIAN_DAY,
                epoch_tt_s / SECONDS_PER_DAY,
                format="jd",
                scale="tt",
            )
            table = iers.IERS_A.open(iers.IERS_A_FILE)
            _, status = table.ut1_utc(epoch, return_status=True)
            if status in (iers.TIME_BEFORE_IERS_RANGE, iers.TIME_BEYOND_IERS_RANGE):
                raise BackendError(
                    "Astropy Earth-orientation data do not cover the requested epoch; "
                    "update the local astropy-iers-data package"
                )
            if status == iers.FROM_IERS_A_PREDICTION:
                warnings.warn(
                    "Astropy frame conversion uses predicted Earth-orientation data",
                    UserWarning,
                    stacklevel=2,
                )
            position = CartesianRepresentation(
                state[:3] * u.m,
                differentials=CartesianDifferential(state[3:] * u.m / u.s),
            )
            with iers.earth_orientation_table.set(table):
                converted = frames[source](position, obstime=epoch).transform_to(
                    frames[target](obstime=epoch)
                )
            cartesian = converted.cartesian
            return np.concatenate(
                (
                    cartesian.xyz.to_value(u.m),
                    cartesian.differentials["s"].d_xyz.to_value(u.m / u.s),
                )
            )


plugin = AstropyBackend()
