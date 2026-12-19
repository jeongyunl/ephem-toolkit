# Core Library - TLE & OMM

This document covers Two-Line Element (TLE) sets, Orbit Mean-Elements Messages (OMM), and TLE/OMM conversions in the `core/` directory.

## Table of Contents

1. [ephem_toolkit.core.tle - Two-Line Element Sets](#ephem_toolkitcoretle---two-line-element-sets)
2. [ephem_toolkit.core.convert_tle - TLE/OMM Conversion](#ephem_toolkitcoreconvert_tle---tleomm-conversion)
3. [ephem_toolkit.core.ccsds.odm - CCSDS Orbit Data Message Definitions](#ephem_toolkitcoreccsdsodm---ccsds-orbit-data-message-definitions)
4. [ephem_toolkit.core.ccsds.omm - Orbit Mean-Elements Message](#ephem_toolkitcoreccsdsomm---orbit-mean-elements-message)
5. [ephem_toolkit.core.ccsds.oem - Orbit Ephemeris Message](#ephem_toolkitcoreccsdsoem---orbit-ephemeris-message)
6. [ephem_toolkit.core.ccsds.opm - Orbit Parameter Message](#ephem_toolkitcoreccdsopm---orbit-parameter-message)

---

## ephem_toolkit.core.tle - Two-Line Element Sets

**Purpose**: Read, parse, and write NORAD Two-Line Element (TLE) sets.

### Key Dependencies
- `datetime`, `pathlib`, `re`, `dataclasses`, `typing`
- `ephem_toolkit.core.misc`, `ephem_toolkit.core.time_utils`

### Data Structure

#### `class Tle` (dataclass)
Parsed Two-Line Element set data. Angles are stored in degrees and mean motion in revolutions per day; raw exponential-format fields remain strings.

**Key Fields:**
- `object_name`: Optional satellite name (empty for two-line input)
- `line1`, `line2`: Raw TLE lines
- `norad_cat_id`: NORAD catalog number
- `classification`: U=Unclassified, C=Classified, S=Secret
- `int_designator_year`, `int_designator_launch_number`, `int_designator_piece`: International designator components
- `epoch_year`, `epoch_day`: Epoch (2-digit year + fractional day)
- `mean_motion_first_derivative`: First time derivative (rev/day²)
- `mean_motion_second_derivative`: Second time derivative (TLE exponential format)
- `bstar`: BSTAR drag term (TLE exponential format)
- `ephemeris_type`, `element_set_number`: TLE line-1 fields
- `inclination_deg`, `raan_deg`, `arg_perigee_deg`, `mean_anomaly_deg`: Orbital elements (degrees)
- `eccentricity`: Eccentricity (0.0 to 1.0)
- `mean_motion_rev_per_day`: Mean motion (rev/day)
- `revolution_number_at_epoch`: Revolution number at epoch
- `line1_checksum`, `line2_checksum`: Checksums from the input; corresponding `*_expected` fields contain computed checksums

`Tle` also provides `to_dict()` and `get_object_id()` (COSPAR ID from the international designator, using the 1957-2056 TLE year convention).

### Object I/O

`Tle` owns parsing and serialization. Stream methods use caller-owned
`TextIO`; path methods open UTF-8 files; text methods operate in memory.

```python
from ephem_toolkit.core.tle import Tle

tle_obj = Tle.from_file("satellite.tle")
tle_text = tle_obj.to_text()
parsed_again = Tle.from_text(tle_text)

with open("satellite.tle", encoding="utf-8") as source:
    tle_obj = Tle.read(source)
```

- `Tle.read(source: TextIO) -> Tle`: Parse from a readable stream.
- `Tle.from_file(path: str | Path) -> Tle`: Parse a UTF-8 file.
- `Tle.from_text(text: str) -> Tle`: Parse serialized text.
- `tle_obj.write(dest: TextIO) -> None`: Write to a stream.
- `tle_obj.to_file(path: str | Path) -> None`: Write a UTF-8 file.
- `tle_obj.to_text() -> str`: Return the complete serialized TLE, including
  its final newline.

TLE input accepts two-line data or three-line data with a name. Lines shorter
than 69 characters are rejected; trailing characters beyond column 69 are
ignored.

#### `datetime_to_tle_epoch(epoch_dt: datetime) -> tuple[int, float]`
Convert a datetime object to a two-digit year and 1-based fractional day of year. Timezone-aware values are converted to UTC for the day calculation, but the year is taken before that conversion; crossing a year boundary can therefore produce mismatched year/day components. Naive values are used without timezone conversion.

#### `tle_epoch_to_datetime(epoch_year: int, epoch_day: float) -> datetime`
Convert a two-digit TLE year and fractional day to a UTC-aware `datetime`. Years 57-99 map to 1957-1999; 00-56 map to 2000-2056.

#### `tle_epoch_to_tt_s(epoch_year: int, epoch_day: float) -> float`
Convert a TLE epoch to TT seconds since J2000. For TDB, pass the result of
`tle_epoch_to_datetime` to a bound backend time module.

#### `tle_epoch_to_iso8601(epoch_year: int, epoch_day: float) -> str`
Convert TLE epoch (2-digit year + fractional day) to ISO 8601 datetime string.

#### `iso8601_to_tle_epoch(iso_str: str) -> tuple[int, float]`
Convert ISO 8601 datetime string to TLE epoch (2-digit year + fractional day).

#### `format_tle_strings(tle_data: Tle) -> tuple[str, str]`
Format TLE data into raw TLE line strings with checksums without performing I/O. It returns
`(line1, line2)`; use it when callers need those lines separately from writing.

#### `compute_tle_checksum(line_without_checksum: str) -> str`
Return the modulo-10 TLE checksum character. Digits contribute their value and each minus sign contributes 1.

---

## ephem_toolkit.core.convert_tle - TLE/OMM Conversion

**Purpose**: Convert between TLE and OMM representations, and TLE to osculating Keplerian elements.

### Key Dependencies
- `numpy`
- `ephem_toolkit.core.propagator.kepler`
- `ephem_toolkit.core.propagator.brouwer_j2`
- `ephem_toolkit.core.ccsds.omm`
- `ephem_toolkit.core.tle`
- `ephem_toolkit.core.consts`

### TLE ↔ OMM Conversion

#### `tle_to_omm(tle_obj: tle.Tle, *, creation_date: str = "", originator: str = "") -> ccsds.omm.CcsdsOmm`
Convert a TLE to a CCSDS OMM.

**Parameters:**
- `tle_obj`: Parsed TLE dataclass instance
- `creation_date`: Optional creation date for the OMM header
- `originator`: Optional originator for the OMM header

**Returns:** The equivalent OMM representation

The generated OMM uses version 2.0, TEME, UTC, and `MEAN_ELEMENT_THEORY = SGP/SGP4`; TLE-specific metadata is included in `tle_parameters`.

#### `omm_to_tle(omm_obj: ccsds.omm.CcsdsOmm) -> tle.Tle`
Convert a CCSDS OMM to a TLE.

**Parameters:**
- `omm_obj`: Parsed OMM dataclass instance

**Returns:** The equivalent TLE representation (with empty `line1` and `line2` fields; use `Tle.to_text()`, `Tle.write()`, or `format_tle_strings()` to format them).

Conversion requires `tle_parameters`; otherwise it raises `ValueError`. `validate_sgp4_compatible_omm` separately checks the declared theory and TLE parameters; `omm_to_tle` does not invoke that helper itself.

### TLE to Osculating Keplerian

#### `tle_to_osculating_keplerian(tle_obj: tle.Tle, mu_m3_s2: float = EARTH_GRAVITATIONAL_PARAMETER_M3_S2, apply_j2: bool = True) -> np.ndarray`
Extract osculating Keplerian elements at the TLE epoch.

**Parameters:**
- `tle_obj`: Parsed TLE dataclass
- `mu_m3_s2`: Gravitational parameter (m³/s²) (default: Earth WGS-84)
- `apply_j2`: If True, apply Brouwer J2 short-period corrections; if False, use simple two-body conversion

**Returns:** `[a_m, e, i_rad, omega_rad, RAAN_rad, theta_rad]`, where `omega` is argument of pericenter and `theta` is true anomaly. With `apply_j2=True`, the elements include Brouwer first-order J2 short-period corrections; with `False`, they use two-body conversion.

---

## ephem_toolkit.core.ccsds.odm - CCSDS Orbit Data Message Definitions

**Purpose**: Provide shared CCSDS ODM identifiers, covariance/unit metadata, KVN parsing, and syntax-validation helpers used by the OPM, OMM, and OEM modules.

### Constants

- `REF_FRAME_DESCRIPTIONS`: Mapping of permitted reference-frame identifiers to descriptions
- `REF_FRAME_VALUES`: Immutable set of permitted reference-frame identifiers
- `REF_FRAMES`: Alias for `REF_FRAME_VALUES`
- `TIME_SYSTEM_DESCRIPTIONS`: Mapping of permitted time-system identifiers to descriptions
- `TIME_SYSTEM_VALUES`: Immutable set of permitted time-system identifiers
- `TIME_SYSTEMS`: Alias for `TIME_SYSTEM_VALUES`
- `COVARIANCE_DIMENSION`, `COVARIANCE_KEYS`, `COVARIANCE_POSITIONS`: Shared lower-triangular covariance layout
- `ODM_UNIT_BY_KEY`: Native units shared by OPM and OMM fields
- `ODM_MAX_LINE_LENGTH`: Maximum KVN line length (254 characters)
- `CCSDS_COMMENT_KEYWORD`, `CCSDS_COMMENT_PREFIX`: Shared comment tokens
- `CCSDS_TIMECODE_PATTERN`, `CCSDS_DATETIME_VALUE_PATTERN`: Patterns for padded CCSDS date/time values
- `CCSDS_NON_DECIMAL_STRING_PATTERN`, `CCSDS_FREE_TEXT_STRING_PATTERN`: Patterns for ODM non-decimal and free-text fields
- `CCSDS_NUMERICAL_VALUE_WITH_OPTIONAL_UNITS_PATTERN`, `CCSDS_3VALUE_NUMERICAL_PATTERN`: Patterns for numeric fields, optionally with units, and three-value sequences
- `CCSDS_NUMERIC_VALUE_PATTERN`, `CCSDS_FLOATING_POINT_VALUE_PATTERN`, `CCSDS_LEADING_DECIMAL_VALUE_PATTERN`: Shared numeric forms; leading-decimal syntax is exposed for OMM compatibility handling
- `CCSDS_USER_DEFINED_KEY_PATTERN`: Pattern for permitted user-defined keywords

### Shared Helpers

- `validate_odm_context(center_name, ref_frame, time_system, *, require_center=True)`: Validate center, reference-frame, and time-system values. The toolkit also accepts the `J2000` and legacy `ITRF93` frame aliases; frame conversion normalizes the latter to `ITRF`.
- `parse_kvn_assignment(line)`: Parse one `KEY = VALUE` assignment; returns `None` if the line has no equals sign or has more than one.
- `validate_odm_line(line, message_type, *, printable_ascii=True, line_number=None)`: Enforce the 254-character limit and printable-ASCII requirement.
- `validate_odm_unit(key, value, units, message_type)`: Validate and remove an optional bracketed unit suffix.
- `validate_odm_numeric(key, value, message_type, *, allow_leading_decimal=False)`: Validate numeric syntax, finite range, and up to 16 significant digits; returns the normalized value and whether leading-decimal compatibility syntax was used.
- `validate_odm_datetime(value, key, message_type)`: Validate calendar or ordinal time syntax, date/time ranges, and leap-second notation.

---

## ephem_toolkit.core.ccsds.omm - Orbit Mean-Elements Message

**Purpose**: Read, parse, and write CCSDS Orbit Mean-Elements Message (OMM) files.

The OMM reader enforces the 254-character printable-ASCII line limit, requires
the version keyword first, and checks KVN syntax, keyword order, duplicate and
unsupported keys, numeric/time syntax, and optional units. Comments must use
the `COMMENT ` prefix and occur at a permitted block boundary. For compatibility
with existing OMM sources, empty required `CREATION_DATE`/`ORIGINATOR` fields
and leading-decimal numeric values are accepted with `UserWarning`s.

### Key Dependencies
- `dataclasses`, `pathlib`, `typing`, `datetime`
- `numpy`
- `ephem_toolkit.core.misc`, `ephem_toolkit.core.consts`, `ephem_toolkit.core.time_utils`, `ephem_toolkit.core.kepler`
- `ephem_toolkit.core.misc`, `ephem_toolkit.core.consts`, `ephem_toolkit.core.time_utils`, `ephem_toolkit.core.propagator.kepler`

### Data Structure

#### `class CcsdsOmm` (dataclass)
Parsed CCSDS Orbit Mean-Elements Message. All angular quantities are stored in degrees and mean motion in revolutions per day.

**Key Fields:**
- `version`: CCSDS OMM format version number
- `creation_date`, `originator`: File metadata
- `comments`: List of comment lines
- `object_name`, `object_id`: Satellite identification
- `center_name`, `ref_frame`, `time_system`: Reference frame information
- `mean_element_theory`: Mean element theory used (e.g., DSST, SGP4)
- `epoch`: Epoch time (ISO 8601 format)
- `mean_motion`, `eccentricity`, `inclination`, `ra_of_asc_node`, `arg_of_pericenter`, `mean_anomaly`: Orbital elements
- `TleParameters` is populated when TLE-related parameter fields are present
- `tle_parameters`: Optional `TleParameters` for TLE/SGP-family metadata such as ephemeris type, classification, catalog ID, element set, revolution number, BSTAR, and mean-motion derivatives
- SGP4-XP `TleParameters` may also include `bterm` and `agom`
- `ref_frame_epoch`, `semi_major_axis`, `gm`: Optional reference-frame epoch, semi-major axis (km), and gravitational parameter (km³/s²); mean elements use either semi-major axis or mean motion
- `spacecraft_parameters`: Optional mass, solar-radiation area/coefficient, and drag area/coefficient
- `covariance`: Optional symmetric 6×6 state covariance and covariance frame
- `data`: Raw parsed fields, including fields without dedicated attributes

Use the `CcsdsOmm` object methods for parsing and serialization.

### Object I/O

- `CcsdsOmm.read(source: TextIO) -> CcsdsOmm`: Read from a caller-owned text stream.
- `CcsdsOmm.from_file(path: str | Path) -> CcsdsOmm`: Read a UTF-8 file.
- `CcsdsOmm.from_text(text: str) -> CcsdsOmm`: Parse serialized text.
- `omm.write(dest: TextIO) -> None`: Write to a caller-owned text stream.
- `omm.to_file(path: str | Path) -> None`: Write a UTF-8 file.
- `omm.to_text() -> str`: Serialize to in-memory text.

---

## ephem_toolkit.core.ccsds.oem - Orbit Ephemeris Message

**Purpose**: Read, parse, and write CCSDS Orbit Ephemeris Message (OEM) files.

The OEM reader enforces the 254-character printable-ASCII line limit and
requires `CCSDS_OEM_VERS` first. Header and metadata use ordered KVN
assignments; ephemeris state rows contain seven fields, or ten when acceleration
is present, and covariance rows use the lower-triangular 6×6 layout. Duplicate
or unsupported keywords, malformed rows, and misplaced comments are rejected.
Comment whitespace is preserved; comments must begin with `COMMENT ` and
appear at the beginning of their permitted section or block.

### Unit Convention
OEM files use kilometers (km) and km/s per the CCSDS standard. This module converts state vectors to SI units (meters and m/s) when reading, and converts back to km/km·s⁻¹ when writing. Input epoch strings are interpreted as UTC and converted to TT seconds since J2000 regardless of the `TIME_SYSTEM` metadata; non-UTC time-system conversion is not performed.

### Key Dependencies
- `numpy`, `datetime`, `pathlib`, `dataclasses`
- `ephem_toolkit.core.misc`, `ephem_toolkit.core.time_utils`

### Constants
- `KILOMETERS_TO_METERS = 1000.0` - Conversion factor from kilometers to meters

### Data Structures

#### `class OemHeader` (dataclass)
File-level header fields for a CCSDS OEM message.

**Fields:**
- `version`: CCSDS OEM format version number
- `comments`: List of comment lines
- `classification`: Optional message classification
- `message_id`: Optional message identifier
- `creation_date`: File creation date (ISO 8601)
- `originator`: Organization that created the file

#### `class OemMeta` (dataclass)
Metadata block fields for a CCSDS OEM segment.

**Fields:**
- `object_name`, `object_id`: Satellite identification
- `center_name`, `ref_frame`, `time_system`: Reference frame information
- `ref_frame_epoch`: Reference-frame epoch, when required
- `start_time`, `stop_time`: Ephemeris time range
- `useable_start_time`, `useable_stop_time`: Recommended usage time range
- `interpolation`, `interpolation_degree`: Interpolation method and degree
- `comments`: List of comment lines

#### `class CcsdsOem`
Structured CCSDS Orbit Ephemeris Message with header, metadata, and states.

**Attributes:**
- `header`: File-level header fields (OemHeader)
- `meta`: Metadata block fields (OemMeta)
- `data_comments`: Comment lines before the ephemeris state data
- `states`: List of (TT seconds since J2000, state_vector) tuples in stored/input order. State vectors are six-element arrays [x, y, z, vx, vy, vz] in meters and m/s.
- `segment_ids`: Zero-based segment index for each state, aligned with `states`. States from the same OEM metadata/data segment have the same ID; IDs increase in file order at each subsequent segment. An OEM created with `from_states` has ID `0` for every state.
- `covariances`: List of `OemCovariance` records, each containing an epoch, symmetric 6×6 matrix in CCSDS covariance units, and optional `COV_REF_FRAME`
- Ordering: `from_states` sorts by epoch, while `read` preserves file order.

`OemCovariance` represents one CCSDS OEM covariance sample. Covariance matrices
are encoded and stored in OEM file units (km², km²/s, and km²/s²); unlike state
vectors, they are not converted to SI by `CcsdsOem`.

**Properties:**
- `epochs`: Epoch timestamps (TT seconds since J2000) in the same order as `states`
- Ordering: The property returns stored order and does not sort the states
- `state_vectors`: State vectors in the same order as `states`, shape (N, 6) in meters and m/s

**Class Methods:**
- `CcsdsOem.read(source: TextIO) -> CcsdsOem`: Read and construct from a caller-owned text stream
- `CcsdsOem.from_file(path: str | Path) -> CcsdsOem`: Read and construct from a UTF-8 file
- `CcsdsOem.from_text(text: str) -> CcsdsOem`: Read and construct from serialized text
- `CcsdsOem.from_states(states, object_name="", object_id="", ref_frame="", center_name="", time_system="UTC", covariances=None) -> CcsdsOem`: Create from states with minimal metadata and optional covariance samples; sorts input by epoch and assigns segment ID `0` to each state
- Default `time_system` is `UTC`; the `states` timestamps are TT seconds since J2000
- `CcsdsOem.parse_oem_state_line(line: str) -> tuple[float, np.ndarray] | None`: Parse a single OEM-style state line

**Instance Methods:**
- `write(dest: TextIO, format_type: OemFormat = OemFormat.OEM) -> None`: Write this OEM to a caller-owned stream as OEM or CSV-formatted output
- `to_file(path: str | Path, format_type: OemFormat = OemFormat.OEM) -> None`: Write a UTF-8 file as OEM or CSV-formatted output
- `to_text(format_type: OemFormat = OemFormat.OEM) -> str`: Serialize in memory as OEM or CSV-formatted text
- `write_state(dest: TextIO, epoch: datetime, state_vector: np.ndarray, sep: str = " ") -> None`: Write one state vector in CCSDS units; `sep` defaults to one space
- `OemFormat` supports `OEM` and `CSV`
- `find_state_by_timestamp(timestamp: float, tolerance: float = 0.0) -> tuple[float, np.ndarray] | None`: Binary-search sorted states; exact match is required when tolerance is zero, otherwise returns the closest state within tolerance
- `write_states(dest: TextIO, format_type: OemFormat = OemFormat.OEM) -> None`: Write state vectors as OEM or CSV
- `update_metadata(**kwargs) -> None`: Update metadata fields in-place

`OemFormat` defines the `OEM` and `CSV` output choices. `read` preserves source state order, so sort input before using `find_state_by_timestamp` on an unsorted OEM file.

---

## ephem_toolkit.core.ccsds.opm - Orbit Parameter Message

**Purpose**: Read, parse, and write CCSDS Orbit Parameter Message (OPM) files.

The OPM reader enforces the 254-character printable-ASCII line limit and
requires `CCSDS_OPM_VERS` on the first non-blank line. It rejects malformed
KVN assignments, duplicate, unsupported, lowercase, or out-of-order keywords,
and invalid numeric/time/unit values. Comment whitespace is preserved, and
the writer places comments at the beginning of permitted blocks. User-defined
data keywords matching `USER_DEFINED_[A-Z0-9_]+` are supported.

Required header, metadata, and state-vector fields are checked, along with
conditional Keplerian-element and covariance blocks and maneuver constraints.
The writer emits OPM blocks in standard order, places comments at permitted
block starts, limits floating-point output to 16 significant digits, and
rejects unsupported fields or nonconforming output lines.

### Object I/O

- `CcsdsOpm.read(source: TextIO) -> CcsdsOpm`: Read from a caller-owned stream.
- `CcsdsOpm.from_file(path: str | Path) -> CcsdsOpm`: Read a UTF-8 file.
- `CcsdsOpm.from_text(text: str) -> CcsdsOpm`: Parse serialized text.
- `opm.write(dest: TextIO) -> None`: Write to a caller-owned stream.
- `opm.to_file(path: str | Path) -> None`: Write a UTF-8 file.
- `opm.to_text() -> str`: Serialize to in-memory text.
