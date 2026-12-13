"""Offline Astropy backend plugin."""

import astropy.units as u
import erfa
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
from ._iers import offline_iers, validate_earth_orientation_epoch


class AstropyBackend:
    def convert_frames(
        self,
        source: str,
        target: str,
        epochs_tt_s: np.ndarray,
        states: np.ndarray,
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
            return states.copy()

        frames = {"J2000": GCRS, "TEME": TEME, "ITRF": ITRS}
        if source not in frames or target not in frames:
            raise BackendError(f"Astropy cannot convert {source} to {target}")

        with offline_iers() as table:
            epoch = Time(
                J2000_JULIAN_DAY,
                epochs_tt_s / SECONDS_PER_DAY,
                format="jd",
                scale="tt",
            )
            validate_earth_orientation_epoch(epoch, table)
            if {source, target} == {"J2000", "ITRF"}:
                count = len(epoch)
                stencil = Time(
                    np.tile(epoch.jd1, 3),
                    np.tile(epoch.jd2, 3),
                    format="jd",
                    scale="tt",
                ) + np.repeat([-0.5, 0.0, 0.5], count) * u.s
                _, ut1_status = table.ut1_utc(stencil, return_status=True)
                xp, yp, pm_status = table.pm_xy(stencil, return_status=True)
                out_of_range = (
                    iers.TIME_BEFORE_IERS_RANGE,
                    iers.TIME_BEYOND_IERS_RANGE,
                )
                # Preserve Astropy's boundary behavior when its velocity
                # finite-difference stencil extends beyond the table.
                if not (
                    np.isin(ut1_status, out_of_range).any()
                    or np.isin(pm_status, out_of_range).any()
                ):
                    return _convert_geocentric_states(
                        source, stencil, states, xp.to_value(u.rad), yp.to_value(u.rad)
                    )
            position = CartesianRepresentation(
                states[:, :3].T * u.m,
                differentials=CartesianDifferential(states[:, 3:].T * u.m / u.s),
            )
            converted = frames[source](position, obstime=epoch).transform_to(
                frames[target](obstime=epoch)
            )
            cartesian = converted.cartesian
            return np.concatenate(
                (
                    cartesian.xyz.to_value(u.m).T,
                    cartesian.differentials["s"].d_xyz.to_value(u.m / u.s).T,
                ),
                axis=1,
            )


def _convert_geocentric_states(
    source: str,
    stencil: Time,
    states: np.ndarray,
    xp: np.ndarray,
    yp: np.ndarray,
) -> np.ndarray:
    """Apply Astropy's IAU 2006/2000A Earth rotation with velocity transport."""
    tt, ut1 = stencil.tt, stencil.ut1
    rotations = erfa.c2t06a(tt.jd1, tt.jd2, ut1.jd1, ut1.jd2, xp, yp)
    if source == "ITRF":
        rotations = rotations.transpose(0, 2, 1)
    before, current, after = np.split(rotations, 3)
    position = np.einsum("nij,nj->ni", current, states[:, :3])
    # Astropy uses a one-second central difference for frame-induced velocity.
    velocity = (
        np.einsum("nij,nj->ni", current, states[:, 3:])
        + (
            np.einsum("nij,nj->ni", after, states[:, :3])
            - np.einsum("nij,nj->ni", before, states[:, :3])
        )
    )
    return np.column_stack((position, velocity))


plugin = AstropyBackend()
