# TLE Propagation Utility

The `propagate-tle` utility loads a TLE, propagates it with SGP4, and writes an OEM-like state history.

## Overview

The command accepts a TLE file path or raw TLE text from stdin, propagates the
TLE-derived orbit over a selected time interval, and emits OEM-like state
vectors. It can write a complete CCSDS OEM document or state lines only.

## Synopsis

```bash
propagate-tle <tle_file|-> -o <output_oem|-> [OPTIONS]
cat tle.txt | propagate-tle - -o - [OPTIONS]
```

## Options

| Option | Description |
|--------|-------------|
| `<tle_file\|->` | Required TLE file path; `-` reads TLE text from stdin. |
| `-d`, `--duration <duration>` | Simulation duration. Defaults to one day. |
| `-o`, `--output <output_oem\|->` | Required output destination for the OEM state history. `-` writes to stdout. |
| `--start <timestamp\|duration>` | Propagation start epoch as an ISO 8601 timestamp or offset from the TLE epoch. |
| `--stop <timestamp\|duration>` | Propagation stop epoch as an ISO 8601 timestamp or offset from the start epoch. |
| `-s`, `--step <duration>` | Output interval. Defaults to five minutes. |
| `--data-only` | Write state lines without the OEM metadata header. |
| `--backend {auto,tudatpy,astropy}` | Select the backend; use `auto` to prefer TudatPy and fall back to Astropy when the `sgp4` extra is installed. |
| `-h`, `--help` | Show the help message and exit. |

## Input Format

The parser accepts a TLE line beginning with `1 ` followed by a line beginning
with `2 `, optionally preceded by an object-name line.

Accepted sources are:

1. A positional TLE file path.
2. Raw TLE text from stdin.

The OEM object name comes from the TLE name line, or is `UNKNOWN` if absent.

## Duration Values

Durations use compact notation such as `90s`, `2m`, `1.5h`, or `1d`. Start and stop values may also be ISO 8601 timestamps. Negative duration offsets are supported where accepted by the propagation workflow.

## Examples

```bash
propagate-tle ISS.tle --duration 6h -o -
propagate-tle ISS.tle --start 2026-01-01T00:00:00 --duration 90m --output propagated.oem
cat tle.txt | propagate-tle - --output - --data-only
```

## Output

Unless `--data-only` is selected, the command writes a CCSDS OEM document containing metadata such as:

- `CCSDS_OEM_VERS`
- `CREATION_DATE`
- `ORIGINATOR`
- `OBJECT_NAME`
- `OBJECT_ID`
- `CENTER_NAME`
- `REF_FRAME`
- `TIME_SYSTEM`
- `START_TIME`
- `STOP_TIME`

With `--data-only`, the command prints only state lines:

```text
<ISO-8601 UTC epoch> <X_km> <Y_km> <Z_km> <VX_km/s> <VY_km/s> <VZ_km/s>
```

Current output conventions are:

- `REF_FRAME = EME2000`.
- `TIME_SYSTEM = UTC`.
- Epochs are written without a trailing `Z`; the metadata declares UTC.
- Position is printed in kilometers.
- Velocity is printed in kilometers per second.

## Usage

**Propagate a sample TLE file:**

```bash
propagate-tle tests/data/ISS-ZARYA_1998-067A.tle -o -
```

**Propagate from stdin for two hours with one-minute output steps:**

```bash
cat tests/data/ISS-ZARYA_1998-067A.tle | propagate-tle - --stop 2h -s 1m -o -
```

**Propagate for 30 minutes with ten-second output steps:**

```bash
propagate-tle tests/data/ISS-ZARYA_1998-067A.tle --stop 30m -s 10s -o -
```

**Start 90 minutes after the TLE epoch and propagate for two hours:**

```bash
propagate-tle tests/data/ISS-ZARYA_1998-067A.tle \
	--start 90m --stop 2h -s 1m -o -
```

Relative `--start` durations are measured from the TLE epoch. Relative
`--stop` durations are measured from the resolved start epoch.

**Print state lines without the OEM metadata header:**

```bash
propagate-tle tests/data/ISS-ZARYA_1998-067A.tle --data-only -o -
```

**Show help:**

```bash
propagate-tle --help
```

## Dependencies

- TudatPy, or Astropy and the included `sgp4` dependency.
- Python standard library.
- Local OEM and time utility modules.

The TudatPy provider loads `naif0012.tls` and `pck00011.tpc` through TudatPy
data paths. The optional provider uses WGS-72 and offline Astropy IERS data for
TEME-to-J2000 conversion; uncovered epochs fail and predictions are used without
warning and may be less accurate than observed values. It
rejects instants within a UTC leap second and does not support Alpha-5 TLE
catalog numbers through the toolkit parser.

## Related Tools

- `download-tle` - Download current TLE data.
- `tle-info` - Inspect TLE parameters.
- `propagate-kepler` - Run two-body Keplerian propagation.
- `propagate-orbit` - Run perturbed propagation.

