"""TudatPy SGP4 ephemeris construction."""

from tudatpy.dynamics import environment_setup

from ... import spice_utils


def create_ephemeris(line1: str, line2: str, body_name: str):
    for kernel in ("naif0012.tls", "pck00011.tpc"):
        spice_utils.load_kernel(kernel)
    settings = environment_setup.ephemeris.sgp4(line1, line2)
    return environment_setup.create_body_ephemeris(settings, body_name=body_name)
