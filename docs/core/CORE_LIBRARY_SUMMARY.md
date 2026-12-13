# Core Library Summary

This document provides an overview of the libraries and functions available in the `core/` directory of the ephem-toolkit project. The documentation has been organized into logical groups for easier navigation.

## Documentation Groups

The core library is organized into the following functional groups:

### 1. [Time & Utilities](CORE_LIBRARY_TIME_UTILITIES.md)
Core utilities for time conversions, ISO 8601 formatting, duration parsing, and physical constants.
- **ephem_toolkit.core.time_utils** - Time conversion, ISO 8601 parsing/formatting, CLI duration parsing
- **ephem_toolkit.core.misc** - CCSDS parsing, RTN frame transformation, rotation matrix utilities, angle utilities
- **ephem_toolkit.core.spice_utils** - SPICE kernel path management and loading
- **ephem_toolkit.core.spk** - Offline local type-2 SPK segment reading with jplephem
- **ephem_toolkit.core.consts** - Earth physical constants (gravitational parameter, radius, J2)

### 2. [Orbital Elements & Propagators](CORE_LIBRARY_ORBITAL_ELEMENTS.md)
Propagator interfaces, orbital element conversions, and Brouwer/DSST mean-element calculations.
- **ephem_toolkit.core.propagator** - `Propagator` ABC, `KeplerianState`, `AnomalyType`, `OutputMode`, and the Kepler, Brouwer J2, DSST, and SGP4 propagators
- **ephem_toolkit.core.propagator.kepler** - `KeplerPropagator` (two-body), Cartesian ↔ Keplerian conversions, anomaly conversions, mean motion utilities
- **ephem_toolkit.core.propagator.brouwer_j2** - `BrouwerJ2Propagator` (J2 mean-element), Brouwer mean ↔ osculating conversions, J2 secular propagation
- **ephem_toolkit.core.propagator.dsst** - `DSSTPropagator` and DSST mean-element conversions
- **ephem_toolkit.core.propagator.sgp4** - `Sgp4Propagator` (TudatPy or Astropy with the optional `sgp4` extra)
- **ephem_toolkit.core.propagator.numerical** - `NumericalPropagator` for perturbed Cartesian propagation (requires tudatpy)

### 3. [TLE, OMM, OEM & OPM](CORE_LIBRARY_TLE_OMM.md)
Two-Line Element sets, CCSDS Orbit Data Messages, and TLE/OMM conversions.
- **ephem_toolkit.core.tle** - Read/parse/write NORAD Two-Line Element sets
- **ephem_toolkit.core.convert_tle** - TLE ↔ OMM conversions, TLE to osculating Keplerian elements
- **ephem_toolkit.core.ccsds.odm** - CCSDS Orbit Data Message reference frame and time system definitions
- **ephem_toolkit.core.ccsds.omm** - Read/parse/write CCSDS Orbit Mean-Elements Message files
- **ephem_toolkit.core.ccsds.oem** - Read/parse/write CCSDS Orbit Ephemeris Message files
- **ephem_toolkit.core.ccsds.opm** - Read/parse/write CCSDS Orbit Parameter Message files

### 4. [Coordinate Transformations](CORE_LIBRARY_COORDINATE_TRANSFORMATIONS.md)
Reference frame conversions and coordinate system transformations.
- **ephem_toolkit.core.frame_utils** - TEME/J2000, SPICE frame, and inertial/body-fixed conversions
- **ephem_toolkit.core.wgs** - WGS-84 coordinate conversions (ECEF ↔ ENU, LLA ↔ ECEF)
- **ephem_toolkit.core.aer** - AER (Azimuth-Elevation-Range) coordinate conversions

### 5. [Data Processing](CORE_LIBRARY_DATA_PROCESSING.md)
OEM data slicing and interpolation utilities.
- **ephem_toolkit.core.slice_oem** - OEM state selection with time-based and index-based slicing
- **ephem_toolkit.core.interpolator** - Hermite, Chebyshev, and Lagrange polynomial interpolation for time-series data
- **ephem_toolkit.core.cli** - Common CLI utilities for parsing interpolation specifications
- **ephem_toolkit.core.optional_dependencies** - Optional-module install guidance

---

## Optional dependency errors

CLI entry points should use `core.cli.run_cli`, which reports missing registered
top-level modules using `core.optional_dependencies`. Register a module and
its default extra there; use `optional_dependency_extras` when a command needs
a different extra (for example, `play-oem` needs `playback` for Matplotlib).
Do not treat missing submodules or unrelated imports as a missing package.
Backend capability selection retains its explicit availability and no-fallback
rules, using the same extra-install command format.

## Quick Reference: Key Use Cases

### Time Conversions
- Convert between datetime, TDB, and ISO 8601 formats
- Parse and format durations and step sizes
- See: [Time & Utilities](CORE_LIBRARY_TIME_UTILITIES.md)

### Orbital Element Conversions
- Cartesian ↔ Keplerian (osculating)
- Mean ↔ Osculating (with J2 corrections)
- TLE ↔ OMM ↔ Keplerian
- See: [Orbital Elements](CORE_LIBRARY_ORBITAL_ELEMENTS.md) and [TLE, OMM, OEM & OPM](CORE_LIBRARY_TLE_OMM.md)

### Orbital Propagation
- Two-body Keplerian: `KeplerPropagator(initial_state=KeplerianState(...), mu_m3_s2=...)`
- J2 secular mean-element: `BrouwerJ2Propagator(initial_state=KeplerianState(...), ...)`
- DSST mean-element: `DSSTPropagator(initial_state=KeplerianState(...), ...)`; DSST and Brouwer mean elements are model-specific and not interchangeable
- SGP4 (TLE): `Sgp4Propagator(initial_state=tle_obj)` (requires TudatPy or `ephem-toolkit[sgp4]`)
- Perturbed Cartesian: `create_numerical_propagator(config, initial_state)` (requires tudatpy)
- `propagate_to` and `propagate_by` use `OutputMode`; `FINAL` returns `(epoch_s, Cartesian_state)`, `TRAJECTORY` returns samples, and `NONE` advances without returning a state
- See: [Orbital Elements & Propagators](CORE_LIBRARY_ORBITAL_ELEMENTS.md)

### File I/O
- Read/write TLE files
- Read/write OMM files
- Read/write OEM files
- Read/write OPM files
- See: [TLE, OMM, OEM & OPM](CORE_LIBRARY_TLE_OMM.md)
- See also: [Class/Object File I/O API Migration](CLASS_OBJECT_FILE_IO_API.md)

### Data Processing
- Slice OEM data by time or index
- Interpolate ephemeris data using Hermite, Chebyshev, or Lagrange polynomials
- Transform states to RTN frame
- See: [Data Processing](CORE_LIBRARY_DATA_PROCESSING.md) and [Time & Utilities](CORE_LIBRARY_TIME_UTILITIES.md)

### Anomaly Conversions
- True ↔ Eccentric ↔ Mean anomaly
- Solve Kepler's equation
- See: [Orbital Elements](CORE_LIBRARY_ORBITAL_ELEMENTS.md)

### Coordinate Transformations
- ECEF ↔ ENU ↔ AER conversions
- Geodetic (LLA) ↔ ECEF conversions
- TEME ↔ J2000 conversions
- Batch processing support
- See: [Coordinate Transformations](CORE_LIBRARY_COORDINATE_TRANSFORMATIONS.md)

### Angle Operations
- Wrap/unwrap angles
- Circular mean and blending
- Angle differences
- See: [Time & Utilities](CORE_LIBRARY_TIME_UTILITIES.md)

---

## References

- Curtis, H.D. "Orbital Mechanics for Engineering Students"
- Vallado, D.A. "Fundamentals of Astrodynamics and Applications"
- Brouwer, D. "Solution of the Problem of Artificial Satellite Theory Without Drag", Astronomical Journal, 64, 1959
- Hoots, F.R. & Roehrich, R.L. "Spacetrack Report No. 3", 1980
- CCSDS 502.0-B-3 "Orbit Mean-Elements Message (OMM)" standard
- CCSDS 502.0-B-2 "Orbit Ephemeris Message (OEM)" standard
- ISO 8601 "Date and time representations"
- NORAD Two-Line Element Set Format
