# TLE Inspection Utility

The `tle-info` utility displays TLE parameters and derived orbital elements for one or more TLE files.

## Overview

For each input file, the command uses the selected SGP4 provider and reports the epoch, TLE parameters, Cartesian state, and osculating Keplerian elements.

## Synopsis

```bash
tle-info [--backend {auto,tudatpy,astropy}] <tle_file> [<tle_file> ...]
```

## Options

| Option | Description |
|--------|-------------|
| `<tle_file>` | Path to one or more TLE files to process. |
| `--backend {auto,tudatpy,astropy}` | Select the computation backend; the default follows the configured or automatic selection. |
| `-h`, `--help` | Show the help message and exit. |

## Behavior

- Reads each TLE file and extracts its orbital parameters.
- Uses TudatPy SGP4, or Astropy with the required `sgp4` package.
- Uses local SPICE kernels with TudatPy, or local IERS data with Astropy.
- Converts TLE mean elements to osculating Keplerian elements.
- Computes the Cartesian state at the TLE reference epoch.

## Examples

```bash
tle-info ISS.tle
tle-info ISS.tle NOAA-20.tle
tle-info --help
```

## Output

For each TLE file, the command prints:

- NORAD catalog number.
- Element set number.
- Revolution number at epoch.
- Epoch in ISO 8601 format.
- B-star drag term.
- Inclination, right ascension, argument of perigee, and mean anomaly in degrees.
- Eccentricity.
- Mean motion in degrees per minute and revolutions per day.
- Mean motion first and second derivatives.
- Cartesian state at epoch, with position in kilometers and velocity in kilometers per second.
- Osculating Keplerian elements, including semi-major axis, eccentricity, inclination, and angular elements.

## Usage

**Display TLE information:**

```bash
tle-info tests/data/ISS-ZARYA_1998-067A.tle
```

**Display information for multiple TLE files:**

```bash
tle-info tests/data/ISS-ZARYA_1998-067A.tle tests/data/AMOS-17_2019-050A.tle
```

**Show help:**

```bash
tle-info --help
```

## Requirements

The command requires valid two-line element files and either TudatPy with local
SPICE kernels or Astropy and `sgp4` with covered offline IERS data.
The Astropy provider uses the toolkit's WGS-84 Earth gravitational parameter
for osculating elements, while TudatPy uses its SPICE Earth parameter. It
rejects UTC leap-second instants and Alpha-5 catalog numbers are not supported
by the toolkit TLE parser.

## Related Tools

- `download-tle` - Download current TLE or OMM data.
- `propagate-tle` - Propagate a TLE history.
- `propagate-omm` - Propagate an OMM or TLE input with automatic SGP4/Kepler selection.
- `tle-to-omm` - Convert TLE data to OMM.

