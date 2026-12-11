"""Offline Astropy backend plugin."""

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

from ...backend import BackendError
from ...consts import J2000_JULIAN_DAY, SECONDS_PER_DAY
from ._iers import offline_iers, validate_earth_orientation_epoch


class AstropyBackend:
    def convert_frame(
        self,
        source: str,
        target: str,
        epoch_tt_s: float,
        state: np.ndarray,
        method: str = "auto",
    ) -> np.ndarray:
        if method not in {"auto", "astropy"}:
            raise BackendError(
                f"Astropy cannot perform frame conversion method {method!r}"
            )
        aliases = {"EME2000": "J2000", "ICRF": "J2000", "GCRF": "J2000"}
        source = aliases.get(source, source)
        target = aliases.get(target, target)
        if source == target:
            return state.copy()

        frames = {"J2000": GCRS, "TEME": TEME, "ITRF": ITRS}
        if source not in frames or target not in frames:
            raise BackendError(f"Astropy cannot convert {source} to {target}")

        with offline_iers() as table:
            epoch = Time(
                J2000_JULIAN_DAY,
                epoch_tt_s / SECONDS_PER_DAY,
                format="jd",
                scale="tt",
            )
            validate_earth_orientation_epoch(epoch, table)
            position = CartesianRepresentation(
                state[:3] * u.m,
                differentials=CartesianDifferential(state[3:] * u.m / u.s),
            )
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
