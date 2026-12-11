"""TLE inspection using the Astropy and sgp4 backend."""

from __future__ import annotations

import math
from pathlib import Path

from ...consts import EARTH_GRAVITATIONAL_PARAMETER_M3_S2
from ...propagator.kepler import cartesian_to_keplerian
from ...time_utils import tt_s_to_datetime
from ...tle import Tle, tle_epoch_to_tt_s
from .sgp4 import create_ephemeris


def run(tle_files: list[str]) -> None:
    for tle_file in tle_files:
        print(f"Loading TLE file: {tle_file}")
        try:
            lines = Path(tle_file).read_text(encoding="utf-8").splitlines()[-2:]
            tle = Tle.from_text("\n".join(lines))
            ephemeris = create_ephemeris(tle.line1, tle.line2, tle_file)
            satellite = ephemeris.satellite
            epoch = tle_epoch_to_tt_s(tle.epoch_year, tle.epoch_day)
            state = ephemeris.cartesian_state(epoch)
            elements = cartesian_to_keplerian(
                state, EARTH_GRAVITATIONAL_PARAMETER_M3_S2
            )
            print(f"NORAD catalog number: {tle.norad_cat_id}")
            print(f"Element set number: {tle.element_set_number}")
            print(f"Revolution number at epoch: {tle.revolution_number_at_epoch}")
            epoch_text = tt_s_to_datetime(epoch).strftime("%Y-%m-%dT%H:%M:%S.%f")
            print(f"Epoch: {epoch_text[:-3]}")
            print(f"B* (B-star) Drag Term: {satellite.bstar}")
            print(f"Inclination: {tle.inclination_deg:.2f} degrees")
            print(f"Right Ascension: {tle.raan_deg:.2f} degrees")
            print(f"Eccentricity: {tle.eccentricity}")
            print(f"Argument of Perigee: {tle.arg_perigee_deg:.2f} degrees")
            print(f"Mean Anomaly: {tle.mean_anomaly_deg:.2f} degrees")
            print(
                f"Mean Motion: {math.degrees(satellite.no_kozai):.2f} "
                "degrees per minute"
            )
            print(f"Mean Motion: {tle.mean_motion_rev_per_day:.2f} revolutions per day")
            print(
                "Mean Motion First Derivative: "
                f"{math.degrees(satellite.ndot):.2f} degrees per minute²"
            )
            print(
                "Mean Motion Second Derivative: "
                f"{math.degrees(satellite.nddot):.2f} degrees per minute²"
            )
            print(
                "Cartesian state at initial epoch:\n"
                f"{state[:3] / 1000} km\n{state[3:] / 1000} km/s"
            )
            print("Keplerian state at initial epoch:")
            print(f"\tSemi-major axis: {elements[0] / 1000:.2f} km")
            print(f"\tEccentricity: {elements[1]:.6f}")
            print(f"\tInclination: {math.degrees(elements[2]):.2f} degrees")
            print(f"\tArgument of Perigee: {math.degrees(elements[3]):.2f} degrees")
            print(
                f"\tLongitude of Ascending Node: "
                f"{math.degrees(elements[4]):.2f} degrees"
            )
            print(f"\tTrue Anomaly: {math.degrees(elements[5]):.2f} degrees")
            print()
        except (OSError, ValueError, IndexError, RuntimeError) as error:
            raise RuntimeError(f"Error loading TLE file {tle_file}: {error}") from error
