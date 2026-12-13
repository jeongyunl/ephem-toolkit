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

Investigate safe reuse of parsed IERS data first, preserving offline behavior,
coverage errors and synchronization; re-profile before considering additional
batch conversion work.
