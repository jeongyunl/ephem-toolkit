# Play-OEM backend benchmark

The headless backend benchmark compares direct raw loading, incremental loading
and Ground Track computations using the same interpreter and OEM input. It
does not measure GUI rendering, timer responsiveness or concurrent loading and
plot preparation.

Run each backend in a fresh process, repeating runs for comparable timing
distributions:

```sh
.venv/bin/python -m scripts.bench_play_oem_backends \
  tests/data/JPSS-1.oem --backend tudatpy --range-days 0.0625
.venv/bin/python -m scripts.bench_play_oem_backends \
  tests/data/JPSS-1.oem --backend astropy --range-days 0.0625
```

Both backends must be available to the chosen interpreter. Backend selection
is explicit and the benchmark checks the actual frame provider. It prints a
`BENCH_RESULT` JSON object with input size, state counts, TT bounds, provider
observations and individual timings. The first query includes lazy provider
initialization but not interpreter startup. The second query uses a warmed
backend and a separate, uncached range; five identical first-range queries
measure the existing cache. Both ranges must fit in the input. Request counts
are reported so irregularly spaced inputs can be compared accurately.

Optional arguments:

- `--verify-worker` runs an additional, separate prefetch and checks that the
  selected frame backend executes on the store's worker thread. The input must
  contain at least two more states after the second range.
- `--profile PATH` profiles the second synchronous query and writes the binary
  cProfile data to `PATH` and a cumulative-time summary to `PATH.txt`.
  Profiled timings include instrumentation overhead; use separate unprofiled
  runs for performance comparisons.
- `--arrays PATH.npz` saves first-range Earth-fixed timestamps and positions
  under the `earth` key for numerical comparison. Backend model and
  Earth-orientation differences mean that equality is not an accuracy test.

For short diagnostic profiles, use `tests/data/JPSS-1_small.oem` and
`--range-days 0.0083333333333`. The separate existing parser profile can be
captured with:

```sh
EPHEM_TOOLKIT_BACKEND=astropy .venv/bin/python -m cProfile \
  -o /tmp/play-oem-load.prof scripts/bench_play_oem.py \
  tests/data/JPSS-1.oem --parser-bench --skip-data-benchmarks --repeats 1
```

## Initial investigation

On macOS arm64, Python 3.9.6, Astropy 6.0.1 and TudatPy 1.0.0, three
fresh-process runs on `JPSS-1.oem` (21,601 states) gave median raw-ingestion
times of 0.496 s for Astropy and 0.495 s for TudatPy. For adjacent uncached
90-minute ranges of 91 states, the warmed-backend Ground Track medians were
25.294 s and 0.0179 s respectively. Cached exact-range queries took about
2 microseconds for each. These figures are workload- and machine-specific.

In a 13-state Astropy cProfile capture, 13 calls to `IERS_A.open()` accounted
for 4.637 s of the 4.883 s query. The IERS-A file was read and parsed once per
state. The initial benchmark used packaged IERS data version
`0.2026.3.16.0.53.33`. Both outputs were finite with identical timestamps;
their position differences had a median norm of 23.63 m and maximum of 35.17 m
for the first range. This comparison does not establish an accuracy bound:
the backend Earth-orientation models and data differ.

## IERS reuse and vectorized frame batches

After process-lifetime IERS-A reuse and batch conversion, three fresh-process
runs of the same 91-state workload on the same interpreter and machine gave:

| Measurement | Before, median | After, median |
|---|---:|---:|
| Astropy first Ground Track query | 24.219 s | 0.505 s |
| Astropy warmed-backend uncached query | 24.135 s | 0.0214 s |
| TudatPy warmed-backend uncached query | 0.0181 s | 0.0176 s |
| Astropy raw direct-store ingestion | 0.4956 s | 0.4939 s |

The Astropy uncached median improved by approximately 1,129 times on this
workload; this is not a general performance guarantee. A separate 1,441-state
Astropy query took 0.172 s warmed and uncached, with 139 MB maximum process
RSS including startup, loading and the benchmark. A warmed 13-state profile
showed one vector frame conversion and no IERS table open. The cached table
is loaded on first use and updated data require a process restart. Each
operation still pins the table, disables downloads and restores settings.

Pre-change and batched six-component results matched exactly for three
sample states across six frame pairs on both local backends. These comparisons
do not establish a general accuracy bound.

## GUI loading and Ground Track

The separate wx probes exercise a real Play-OEM event loop. They open only a
Speed/Altitude panel, which they replace with Ground Track either during
incremental loading or after loading completes. They do not open a 3D view.
Use an isolated XDG configuration directory, and repeat each command in fresh
processes for both backend settings:

```sh
XDG_CONFIG_HOME=/absolute/path/to/empty-config EPHEM_TOOLKIT_BACKEND=astropy \
  .venv/bin/python -m scripts.bench_play_oem tests/data/JPSS-1_small.oem \
  --skip-data-benchmarks --gui-range-baseline-probe
XDG_CONFIG_HOME=/absolute/path/to/empty-config EPHEM_TOOLKIT_BACKEND=astropy \
  .venv/bin/python -m scripts.bench_play_oem tests/data/JPSS-1_small.oem \
  --skip-data-benchmarks --gui-post-load-probe
```

Repeat with `EPHEM_TOOLKIT_BACKEND=tudatpy`. The probes print frame provider
modules and threads, load and event-loop timings, and Ground Track open-to-draw
time. The data-ready observation requires a shown panel, a nonempty track,
and complete query coverage matching the view's current range. It is measured
at a Matplotlib `draw_event`, not a platform display-presentation timestamp.
The generic first-canvas and range-request draw observations can instead be
empty or stale and must not be interpreted as data-ready times. The probe
fails if it cannot open the view in the requested load phase or observe a
data-ready track. On a small file, loading may already have reached EOF even
when the GUI has not yet processed the completion event.

On macOS arm64 with Python 3.9.6, Astropy 6.0.1, TudatPy 1.0.0, wxPython
4.2.4 and Matplotlib 3.9.4, `JPSS-1_small.oem` contained 721 states.
Three fresh-process headless 13-state runs gave median raw ingestion of
5.72 ms (TudatPy) and 5.97 ms (Astropy), and warmed uncached Ground Track
queries of 3.29 ms and 12.79 ms respectively. First queries, including lazy
backend initialization, had medians of 0.754 s and 0.499 s. Three repeat
runs after the GUI change gave raw ingestion medians of 5.64 ms and 5.79 ms,
and warmed uncached query medians of 3.46 ms and 12.89 ms, respectively.

The following historical open-to-data-ready GUI samples used the default
Overview panels, including a 3D view. They are not directly comparable with
the current 2D-only probes. Before and after starting the existing background
query before map construction, they were:

| Backend and opening phase | Before (s) | After (s) |
|---|---|---|
| TudatPy, during load | 1.750, 1.936* | 1.569, 1.639 |
| TudatPy, after load | 1.354*, 1.389 | 1.284, 1.275* |
| Astropy, during load | 1.257, 1.228 | 1.434*, 1.186 |
| Astropy, after load | 0.909, 0.915* | 0.816, 0.863*, 0.901 |

Marked runs emitted VTK fallback warnings and Matplotlib layout callback
errors. The clean samples suggest improvement but are too few to establish
a reliable general speedup. Earlier repeated measurements with a less strict
range-readiness check also suggested lower post-load times; they are not
mixed into this table.

Main-thread profiles showed the first Ground Track cursor update blocking on
backend initialization and Earth-fixed conversion, while map setup and
Matplotlib drawing also contributed. Starting the range query earlier overlaps
worker preparation with map construction; it does not eliminate the cursor's
synchronous conversion. A separate warmed 13-state synchronous profile of the
same worker computation took approximately 4 ms with TudatPy and 20 ms with
Astropy under cProfile; it is not an end-to-end GUI measurement. The visible
render results do not cover other OEMs, longer ranges, other configurations,
or platforms.

## Full-file Astropy rotation optimization

The Astropy backend now computes geocentric J2000/ITRF rotation batches using
ERFA's IAU 2006/2000A matrix and a one-second centered frame-velocity
difference. Other frame pairs retain Astropy's coordinate transformations; a
stencil crossing IERS coverage uses the original Astropy path. The model,
offline IERS policy and nominal-epoch coverage checks remain unchanged.

For the following measurements, `.venv-no-tudatpy` contained no TudatPy.
Automatic selection in the GUI selected Astropy on both the main and derived
worker threads. On macOS arm64, Python 3.9.6, Astropy 6.0.1, PyERFA 2.0.1.5,
NumPy 1.26.4, wxPython 4.2.4, Matplotlib 3.9.4 and astropy-iers-data
`0.2026.3.16.0.53.33`, the full `JPSS-1.oem` had 21,601 rows and SHA-256
`8e7a82458027650039cf1fa74550273ce9663f7152399f4649131105fc266c60`.
Each sample used a fresh process. For baseline measurements, the committed
pre-change frame implementation was substituted lazily at the first backend
binding; other source, dependencies and settings were unchanged.

```sh
PYTHONPATH=src .venv-no-tudatpy/bin/python -m scripts.bench_play_oem_backends \
  tests/data/JPSS-1.oem --backend astropy --range-days 0.5 --verify-worker
XDG_CONFIG_HOME=/absolute/path/to/empty-config EPHEM_TOOLKIT_BACKEND=auto \
  PYTHONPATH=src .venv-no-tudatpy/bin/python -m scripts.bench_play_oem \
  tests/data/JPSS-1.oem --skip-data-benchmarks --gui-range-baseline-probe
XDG_CONFIG_HOME=/absolute/path/to/empty-config EPHEM_TOOLKIT_BACKEND=auto \
  PYTHONPATH=src .venv-no-tudatpy/bin/python -m scripts.bench_play_oem \
  tests/data/JPSS-1.oem --skip-data-benchmarks --gui-post-load-probe
```

The synchronous headless query used adjacent 12-hour ranges of 721 input
states each. These three unprofiled samples, in seconds, exclude interpreter
startup; the first query includes lazy backend initialization:

| Measurement | Before | After |
|---|---|---|
| Raw ingestion | 0.504, 0.506, 0.504 | 0.506, 0.508, 0.511 |
| First Ground Track query | 0.622, 0.567, 0.566 | 0.527, 0.520, 0.522 |
| Warm backend, uncached query | 0.0887, 0.0910, 0.0911 | 0.0504, 0.0519, 0.0497 |

The warm-query median changed from 0.0910 s to 0.0504 s. Exact-range cache
hits remained approximately 2 microseconds after the first hit. A separate
profile of the former implementation attributed 0.079 s of a 0.101 s
instrumented 721-state query to five `c2i06a` calls in Astropy's generic
transform. Profiled durations are not comparable to the unprofiled timings.
An intermediate high-level Astropy position-transform prototype reduced the
warm query to approximately 0.071–0.073 s in three runs, but post-load GUI
samples overlapped the baseline. The ERFA implementation was then evaluated.
The optimized states were checked in both directions against Astropy's
six-component transformations, including leap boundaries, predicted data and
the IERS coverage edge, as well as the existing Vallado reference workflow.
The tests use 1 mm position and 0.00001 m/s velocity comparison tolerances.

The 2D GUI probes requested the same 24-hour interval of 1,441 input rows
(`836568069.184` to `836654469.184` TT seconds). Results below are
open-to-data-ready wxAgg draw times, not display-presentation timestamps:

| Opening phase | Before (s) | After (s) |
|---|---|---|
| During loading | 1.083, 1.167, 1.128 | 0.804, 0.873, 0.821 |
| After loading | 0.834, 0.849, 0.845 | 0.783, 0.776, 0.779 |

GUI-observed completion during the open-during-load runs changed from
2.149, 2.299, 2.365 s to 2.040, 1.963, 1.934 s; the raw parser itself did
not improve. During-load snapshots had different numbers of rows already
published, so the GUI comparisons are not perfectly controlled. Load timer
median gaps were about 10 ms in both sets; worst gaps were 901–1,016 ms
before and 814–836 ms after. GUI peak RSS was 563–594 MiB before and
561–563 MiB after during loading, and approximately 610–619 MiB in both
post-load sets. These limited measurements do not establish general speedups
or accuracy bounds.

In one instrumented post-load run, the main-thread cursor conversion spent
0.368 s parsing the IERS table, while a worker conversion spent 0.380 s
waiting in the serialized IERS context and 0.098 s in the rotation. These
overlapping durations must not be added. Map construction and drawing also
remain significant; improving those paths is outside this backend change.
