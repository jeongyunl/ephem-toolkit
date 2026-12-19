# Core Library - Time & Utilities

This document covers time utilities, common utilities, and physical constants in the `core/` directory.

## Table of Contents

1. [ephem_toolkit.core.time_utils - Time Utilities](#ephem_toolkitcoretime_utils---time-utilities)
2. [ephem_toolkit.core.misc - Miscellaneous Utilities](#ephem_toolkitcoremisc---miscellaneous-utilities)
3. [ephem_toolkit.core.spice_utils - SPICE Kernel Management](#ephem_toolkitcorespice_utils---spice-kernel-management)
4. [ephem_toolkit.core.consts - Physical Constants](#ephem_toolkitcoreconsts---physical-constants)

---

## ephem_toolkit.core.time_utils - Time Utilities

**Purpose**: Backend-independent TT conversion, ISO 8601 parsing/formatting,
and CLI duration parsing. Backend-specific TDB conversion lives in separately
loaded time modules.

### Key Dependencies
- `datetime`, `re`

### Time Conversion Functions

#### `posix_to_tt_s(posix_s: float) -> float`
Convert a POSIX timestamp (seconds since the Unix epoch) to TT seconds since J2000.

#### `datetime_to_tt_s(dt: datetime) -> float`
Convert a datetime object to TT (Terrestrial Time) seconds since J2000. Naive datetimes are treated as UTC; timezone-aware values are converted to UTC first.

#### `tt_s_to_datetime(tt_s: float) -> datetime`
Convert TT seconds since J2000 to a UTC datetime object.

These conversions use the historical positive leap-second dates through 2017-01-01,
then hold TAI−UTC at 37 seconds for later dates. Before 1972, they use a fixed
10-second TAI−UTC offset; UTC's earlier rate adjustments are not modeled. Because
Python `datetime` and POSIX timestamps cannot represent `23:59:60`, TT instants
within a leap second map to the preceding UTC second.

#### `datetime_to_tdb_s(dt: datetime) -> float`
Convert a datetime object to TDB seconds since J2000. Naive datetimes are
treated as UTC; aware values are converted to UTC.

#### `posix_to_tdb_s(posix_s: float) -> float`
Convert a POSIX timestamp to TDB seconds since J2000.

#### `tdb_s_to_datetime(tdb_s: float) -> datetime`
Convert TDB seconds since J2000 to a UTC datetime object.

Bind a backend time module once and reuse it:

```python
from ephem_toolkit.core.backend import load_backend, use_backend

with use_backend("astropy"):
    time_backend = load_backend("time")
    tdb_seconds = time_backend.datetime_to_tdb_s(epoch_datetime)
    restored = time_backend.tdb_s_to_datetime(tdb_seconds)
```

The Astropy implementation uses its packaged leap-second data without network
access. Python `datetime` cannot represent a leap-second label.

### ISO 8601 Parsing and Formatting

#### `iso8601_to_datetime(epoch_str: str) -> datetime`
Parse an ISO 8601 epoch string into a UTC-aware `datetime`. Accepts `T` or space separators, up to six fractional-second digits, and an optional uppercase `Z`; numeric UTC offsets are not supported. Strings without a zone are interpreted as UTC.

#### `datetime_to_iso8601(dt: datetime, use_t_separator: bool = True, fractional_second_places: int = 3) -> str`
Convert a datetime object to a UTC ISO 8601 string. Naive datetimes are treated as UTC, aware datetimes are converted to UTC, and the output has no trailing `Z`. Fractional seconds are truncated or zero-padded to the requested precision; zero places omits the fractional part.

### CLI Duration/Step-Size Parsing

#### `parse_time_or_duration(value: str) -> datetime | timedelta`
Parse an ISO 8601 timestamp or a relative duration. Durations without an explicit unit default to minutes; signed and zero durations are allowed. If timestamp parsing fails, the value is parsed as a duration.

#### `parse_duration_to_timedelta(value: str, default_unit: str = "s", allow_negative: bool = False, allow_zero: bool = False) -> timedelta`
Parse a duration string and return a timedelta. Supports both single-component durations (e.g., "5m", "90s") and multi-component durations (e.g., "1h30m", "2m30s").

**Parameters:**
- `value`: Duration string with optional unit suffix (s, m, h, d). Supports multi-component format like "1h30m" or "2m30s".
- `default_unit`: Unit to apply when no unit suffix is present. Default is "s".
- `allow_negative`: If True, allow negative durations (default: False).
- `allow_zero`: If True, allow zero durations (default: False).

**Returns:** Duration as a timedelta object.

#### `parse_duration_to_seconds(value: str, default_unit: str = "s", allow_negative: bool = False, allow_zero: bool = False) -> float`
Parse a duration string and convert to seconds. Convenience wrapper around `parse_duration_to_timedelta` that returns a float in seconds.

**Parameters:**
- `value`: Duration string with optional unit suffix (s, m, h, d). Supports multi-component format like "1h30m" or "2m30s".
- `default_unit`: Unit to apply when no unit suffix is present. Default is "s".
- `allow_negative`: If True, allow negative durations (default: False).
- `allow_zero`: If True, allow zero durations (default: False).

**Returns:** Duration in seconds.

### Duration Formatting

#### `format_duration(duration: timedelta) -> str`
Return a compact duration using whole hours when possible, otherwise whole minutes when possible, otherwise seconds (for example, `24h`, `30m`, `45s`). This formatter does not use a days unit.

**Returns:** Compact duration string; fractional seconds may be emitted when needed.

#### `format_duration_human(duration: timedelta) -> str`
Format a timedelta into a human-readable string (e.g., `2h 30m`, `45s`, `3d 1h`). Supports negative durations with a leading `-`; fractional seconds are rendered to three significant digits.

### Constants
- `SECONDS_PER_MINUTE = 60.0`
- `SECONDS_PER_HOUR = 3600.0`
- `SECONDS_PER_DAY = 86400.0`

---

## ephem_toolkit.core.misc - Miscellaneous Utilities

**Purpose**: Shared RTN frame transformations, rotation matrix conversions, and angle operations. Time-related functions live in `ephem_toolkit.core.time_utils`; CCSDS KVN parsing lives in `ephem_toolkit.core.ccsds.odm`.

### Key Dependencies
- `numpy`
- `math`

### RTN Frame Transformation

#### `transform_to_rtn(state: np.ndarray, reference_state: np.ndarray | None = None) -> np.ndarray`
Calculate relative position and velocity in the reference object's RTN (Radial-Transverse-Normal) frame. The velocity transformation includes the rotating-frame transport term. Supports single and batch state vectors.

**Parameters:**
- `state`: Target object state vector(s) [x, y, z, vx, vy, vz]
  - Shape (6,): Single state vector
  - Shape (N, 6): Batch of N state vectors
- `reference_state`: Reference object state vector for RTN frame definition
  - Shape (6,): Single reference state (used for all targets if batch)
  - Shape (N, 6): Batch of N reference states (one per target)
  - Defaults to [0, 0, 0, 0, 0, 0] if None

The reference position and angular momentum must define a valid orbital frame. Passing `None` uses a zero reference state, which produces a degenerate zero basis and is not useful for a physical RTN transformation.

**Returns:** Relative state vector(s) in RTN coordinates [r, t, n, vr, vt, vn]

### Rotation Matrix Utilities

#### `rotation_matrix_to_euler_angles(rotation_matrix: np.ndarray) -> np.ndarray`
Convert a rotation matrix to ZYX Euler angles (intrinsic rotations).

**Parameters:**
- `rotation_matrix`: Three-by-three rotation matrix

**Returns:** Euler angles [yaw, pitch, roll] in degrees (ZYX convention)

### Angle Utilities

#### `wrap_angle_rad(angle: float) -> float`
Wrap angle to [0, 2π) range.

#### `unwrap_angles_rad(angles: list[float]) -> list[float]`
Unwrap angle sequence to remove 2π discontinuities.

#### `circular_mean_angle_rad(angles: list[float]) -> float`
Return circular mean angle in [0, 2π).

An empty list returns `0.0`; if the sine and cosine sums nearly cancel, the first angle is returned wrapped to `[0, 2π)`.

#### `angle_difference_rad(target: float, reference: float) -> float`
Return signed wrapped angle difference target-reference in (-π, π]. A difference of exactly -π is represented as +π.

#### `circular_blend_angle_rad(primary_angle: float, correction_angle: float, correction_weight: float) -> float`
Blend angles along the shortest arc.

---

## ephem_toolkit.core.spice_utils - SPICE Kernel Management

**Purpose**: SPICE kernel path management and loading utilities for Tudat/tudatpy integration.

### Key Dependencies
- `tudatpy.interface.spice`
- `pathlib`, `os`

### SPICE Kernel Management

#### `get_spice_kernel_path() -> str`
Return the Tudatpy SPICE kernel path using an XDG-style cache file.

**Returns:** Path to the SPICE kernel directory.

#### `load_kernel(kernel_file: str, kernel_path: str | Path | None = None) -> None`
Load a SPICE kernel from the specified or cached kernel directory. The resolved directory is cached in an XDG-style file when possible, and loading the same joined kernel path more than once in a process is skipped.

**Parameters:**
- `kernel_file`: Name of the kernel file to load (e.g., "naif0012.tls")
- `kernel_path`: Optional path to kernel directory. If None, uses cached path from `get_spice_kernel_path()`

---

## ephem_toolkit.core.spk - Local SPK segments

`LocalSpk` reads an explicitly supplied local file using jplephem. It is
shared by all backend choices and does not change the SPICE kernel pool.

```python
from ephem_toolkit.core.spk import LocalSpk

with LocalSpk("/path/to/de440.bsp") as kernel:
    # Sun relative to the solar-system barycenter at J2000 TDB.
    state_m_m_s = kernel.state(center=0, target=10, epoch_tdb_s=0.0)
```

Body identifiers are NAIF integer IDs. Results contain position in meters and
velocity in meters per second. Only direct type-2 segments in J2000 are
supported; the reader does not resolve segment chains or apply aberration
corrections. Missing pairs, out-of-coverage epochs, other frames and unsupported
segment types raise errors. It never downloads a file.

---

## ephem_toolkit.core.consts - Physical Constants

**Purpose**: Earth physical constants for orbital mechanics calculations.

### Constants

- `EARTH_GRAVITATIONAL_PARAMETER_M3_S2 = 3.986004418e14` - Earth gravitational parameter (m³/s²), WGS-84
- `EARTH_EQUATORIAL_RADIUS_M = 6378136.3` - Configured equatorial radius (m); this differs from the WGS-84 semi-major axis of 6378137 m.
- `EARTH_MEAN_RADIUS_M = 6371000.0` - Earth mean radius (m), approximately 6371 km
- `EARTH_J2 = 1.08262668e-3` - Earth J2 zonal harmonic coefficient (dimensionless), WGS-84
- `EARTH_J3 = -2.53265648e-6` - Earth J3 zonal harmonic coefficient (dimensionless), WGS-84
- `EARTH_J4 = -1.61962159e-6` - Earth J4 zonal harmonic coefficient (dimensionless), WGS-84
