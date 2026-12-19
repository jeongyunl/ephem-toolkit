# To-do list

## Verification

- Play-OEM suite baseline on 2026-12-10: 894 passed, 16 skipped.
- Re-run the Play-OEM suite after any store, Ground Track, station-view, or
  workspace-layout change and update this section and the implementation guides.

1. `play-oem`
    1. Load multiple OEM files
        1. Multi-track/file view: Tabs?
    1. Live playback synchronized to wall-clock time
    1. Multi-file overlays remain future work.

1. Better OPM support
    1. improve `oem-to-opm`, `omm-to-opm`
        1. Produce accurate osculating state vector
            1. Batch Least-Squares Differential Correction 


1. Propagators
    1. DSST follow-ups
        1. Orekit accuracy validation (deferred) — compare J2-only < 1 km/day, J2+J3+J4 < 100 m/day for LEO
        1. Lunar/solar long-period corrections (deferred)
        1. Code coverage > 90% for DSST module
        1. Equinoctial elements (Phase 6 optional) — singularity handling for e < 1e-6, i < 1°
        1. Variable fidelity mode (Phase 6 optional) — auto-select J2/J2+J3+J4/full by orbit regime
        1. State transition matrix (Phase 6 optional) — covariance propagation
        1. Batch processing (Phase 6 optional) — vectorized multi-satellite propagation
    1. USM propagator
    1. ?

1. Improve CLI interface
    1. ?

1. Plotting
    1. Remove or preserve the existing `plot-oem-diff` workflow as an independent command
    1. add `--plot` option to `diff-oem`, `xform-oem`, `slice-oem`, etc. to generate plots of the results

1. ODM meta data
    1. Strict ODM meta data validation
        1. Decide whether OEM may omit `CENTER_NAME` and whether center names need a closed allowlist; current OEM reader preserves partial-context compatibility
    1. Utilize
        1. `SOLAR_RAD_AREA`, `SOLAR_RAD_COEFF`
        1. `DRAG_AREA`, `DRAG_COEFF`
        1. `GM`
    1. Use units in ODM meta data (e.g., `[km]`, `[m/s]`, etc.) instead of assuming SI units

1. [`propagate-omm`](../tools/PROPAGATE_OMM.md)
    1. Adopt the USM analytical propagator for OMM propagation

1. [`propagate-orbit`](../tools/PROPAGATE_ORBIT.md)
    1. give a less generic name

1. Interpolators
    1. optimize lagrange and chebyshev for state vector interpolation?
        1. clamping since the first derivatives (velocity) are available
    1. clamped cubic spline?
    1. could chebyshev interpolater be more accurate?

1. [`slice-oem`](../tools/SLICE_OEM.md)
    1. New stateful OemSlicer class?
        1. or extend CcsdsOem class?
    1. extract_states_by_time
        1. Optionally insert extra data points at boundaries to be interpolator friendly?

1. [`diff-oem`](../tools/DIFF_OEM.md)
    1. More comparison options.
        1. Osculating keplerian elements
        1. Mean Keplerian element comparisons (for x minutes of sliding window).
    1. More output format options, for example showing the differences in a table or CSV format.
1. [`xform-oem`](../tools/XFORM_OEM.md)
    1. Apply arbitrary matrix?


1. Propagation tools
    1. Fixed-step output sampling is available via `--step` / `-s` in the
       OMM/TLE propagation CLI. Numerical `propagate-orbit` instead writes its
       integrator trajectory.
