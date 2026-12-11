# Astropy and jplephem Backend Implementation Plan

**Status:** Implemented substantially; some verification and capability work remains open

## Status key

- [x] **Done** - implemented and verified by the documented focused checks.
- [~] **Partial** - core implementation exists, but verification, integration or
  follow-up work remains.
- [ ] **Open** - not implemented or not yet supported.
- **Tudat-only** - no Astropy/jplephem implementation is planned unless an
  optional alternative is separately approved and verified.

## Status summary

- [x] Plugin-style backend selection, capability declarations, explicit
  overrides and lazy provider loading are implemented.
- [x] Separate TudatPy and Astropy time/frame modules are implemented and
  batch-bound at composition boundaries.
- [x] The public frame API separates general backend selection from frame
  implementation selection. `FrameConversionMethod` supports `auto`,
  `tudatpy-spice`, `tudatpy-iau2006`, and `astropy`;
  `bind_frame_conversion` binds one implementation and normalizes legacy
  `ITRF1993` and `ITRF93` inputs to public `ITRF`.
- [x] TudatPy and Astropy UTC/datetime/POSIX TDB conversions agree within
  1 microsecond for a post-1972 comparison matrix covering J2000, leap-second
  boundaries, subsecond dates, and inverse conversions. Pre-1972 conversion
  accuracy is explicitly out of scope.
- [x] Time-conversion implementation objectives are complete: TT uses a finite
  historical table ending at 2017-01-01, and the project policy assumes no
  future leap seconds.
- [x] TudatPy numerical propagation and SGP4/TLE-inspection modules are
  preserved behind backend-neutral plugin boundaries.
- [x] Local direct-J2000 type-2 SPK reading through jplephem is implemented.
- [~] Astropy TEME/GCRS/ITRS and UTC/TDB conversions are implemented. Toolkit
  operations pin packaged IERS-A data, disable downloads, reject missing or
  uncovered UT1 or polar motion, and warn for predictions of either. The
  coverage-based staleness policy is documented; a broader independent
  frame-accuracy matrix remains incomplete.
- [~] Tudat-free workflows, wheel/import checks and the CI matrix are in place;
  the matrix has not run remotely and the remaining platform/Python matrix is
  not fully verified.
- [~] The optional `sgp4` provider implements TLE inspection and SGP4/SDP4
  propagation using Astropy frames; broader accuracy, performance and
  cross-platform verification remain open.
- [ ] Astropy/jplephem numerical propagation is not implemented.
- [ ] Arbitrary SPICE frames and SPICE text/kernel loading parity remain
  Tudat-only; the named Earth-rotation method uses ITRF93 internally.

## Main objective

Support accurate ephemeris-toolkit workflows without TudatPy by adding an
Astropy 6-and-newer / jplephem backend alongside TudatPy, improving related
Python APIs, and documenting unsupported capabilities.

## Scope and decisions

- Keep the supported Python range. Prefer TudatPy automatically for each
  capability when available; otherwise use a capable alternative.
- Detect and lazily load backend plugins. Select once through a Python context
  or CLI option, environment variable, toolkit-wide TOML configuration, then
  automatic detection; do not pass backend arguments to individual operations.
  Explicit selections do not fall back, and computation errors never trigger
  retries with another backend.
- Provide built-in TudatPy and Astropy plugins behind backend-neutral APIs;
  third-party plugin discovery is not required. Isolate implementation types,
  data initialization and optional imports inside their plugin boundaries.
- Provide separate backend-specific implementations of affected modules (for
  example time and frame modules). Resolve and bind them once at the execution
  context or composition root; utility operations and per-state loops must not
  repeatedly call `load_backend()`. Share backend-independent utilities.
- Separate general backend selection (`auto`, `tudatpy`, `astropy`) from frame
  implementation selection (`auto`, `tudatpy-spice`, `tudatpy-iau2006`,
  `astropy`). Frame implementations are selected through
  `FrameConversionMethod` and bound once by `bind_frame_conversion`. Legacy
  `ITRF1993` and `ITRF93` names normalize to public `ITRF`; they do not create
  a separate public frame or assert Astropy ITRS equivalence.
- Redesign affected Python APIs without external-compatibility shims, migrating
  all repository callers. Preserve existing CLI interfaces and output contracts,
  adding backend selection and clear unsupported-operation errors.
- Backend computations run offline using packaged or user-provided local data.
  Existing explicitly network-based tools are outside this requirement.
- The optional `sgp4` dependency was approved; evaluate any additional
  numerical propagation libraries and obtain approval before adding them.
  Do not silently substitute different models.
- Preserve Tudat capabilities and document what Astropy and jplephem alone
  cannot provide, including SPICE frame/kernels and numerical dynamics.

## Baseline capability inventory

| Area | Existing implementation | Alternative scope |
| --- | --- | --- |
| Time | `core/time_utils.py` eagerly imports Tudat for UTC/TDB; TT uses a local leap-second table. | Astropy time scales, explicit precision and leap-second semantics. |
| Frames | `core/frame_utils.py` provides TEME, inertial, and ITRF conversion through `FrameConversionMethod` and batch-bound `bind_frame_conversion`, with separate TudatPy+SPICE, TudatPy+IAU 2006, and Astropy implementations. | Astropy six-component TEME/GCRS/ITRS transforms; do not conflate ITRS with SPICE's internal ITRF93 realization. |
| SPICE | `core/spice_utils.py` resolves and loads Tudat kernels. | jplephem reads SPK ephemerides; it does not replace arbitrary SPICE kernel or frame support. |
| SGP4 | `core/propagator/sgp4.py` and `tle-info` use Tudat SGP4; multiple TLE and OMM workflows depend on it. | Evaluate an optional SGP4 library; otherwise report the operation unsupported. |
| Numerical dynamics | `core/propagator/numerical.py` uses Tudat integrators, gravity, drag, SRP, and dependent variables. | Evaluate optional libraries by model; unsupported features remain Tudat-only. |
| Independent models | Kepler, Brouwer J2 and DSST implementations exist but some callers eagerly import SPICE/time dependencies. | Remove unnecessary import-time dependencies and verify independent workflows. |

Complete the indirect caller, CLI and feature-option inventory before
implementation; the table is not an exhaustive compatibility guarantee.

## Current capability matrix

| Capability | TudatPy | Astropy / jplephem |
| --- | --- | --- |
| UTC/POSIX and TDB conversion | Supported | Supported by Astropy; Python `datetime` cannot represent a leap-second label. |
| TT and UTC conversion | Shared toolkit implementation | Shared toolkit implementation, including its documented leap-second policy. |
| TEME, J2000-family aliases and ITRF state conversion | Supported | Supported with local IERS data; ITRF uses Astropy ITRS. |
| Frame implementation selection | `tudatpy-spice` and `tudatpy-iau2006` select TudatPy; the explicit SPICE method uses internal ITRF93. `auto` follows general backend selection. | `astropy` selects Astropy ITRS; `auto` follows general backend selection. Legacy ITRF1993/ITRF93 inputs normalize to public ITRF. |
| Arbitrary SPICE frames and kernels | Supported where local Tudat/SPICE kernels and frames are available. | Unsupported; Astropy ITRS is not a substitute. |
| Ground Track of inertial OEM states | Converts to public ITRF using automatic frame-method selection. | Supported through Astropy ITRS with local IERS data; auto selection uses Astropy when TudatPy is unavailable. |
| Local SPK planetary ephemeris | Available to Tudat through SPICE | The shared `LocalSpk` reader supports direct J2000 type-2 segments; chain resolution, aberration corrections and other types are unsupported. |
| TLE inspection and SGP4 propagation/fitting | Supported | Conditional: install `ephem-toolkit[sgp4]`; WGS-72 SGP4/SDP4 and Astropy TEME-to-J2000 conversion require offline IERS coverage. UTC leap-second instants and Alpha-5 TLE catalog numbers are unsupported. |
| Perturbed numerical propagation/fitting | Supported with Tudat kernels and force models | Unsupported: Astropy and jplephem do not supply an integrator or Tudat's gravity, drag, SRP and dependent-variable models. |
| Existing Kepler, Brouwer and DSST models | Shared toolkit implementations | Shared toolkit implementations; model-specific prerequisites still apply. |

## Implementation status and open work

- Separate time, frame, numerical and TLE-inspection implementation modules
  and capability-aware selection exist. `xform-oem` binds a converter for a
  batch, and numerical propagators bind their implementation at construction.
  Numerical dependent-variable output uses backend-neutral named arrays.
  CLI overrides are propagated through the affected fitting and propagation
  commands.
- Astropy supports the implemented TEME/GCRS/ITRS transformations with
  installed IERS data; the SPICE Earth-orientation method and arbitrary SPICE
  transformations remain Tudat-only. Toolkit operations pin IERS-A data, disable downloads and restore
  temporary settings. Missing data, uncovered epochs and IERS-A predictions
  have explicit errors or warnings. Both UT1 and polar motion are checked.
  Package age alone does not determine validity: covered historical data are
  accepted, predictions warn, and uncovered epochs fail. Other Astropy users
  in the same process need external synchronization.
- The backend-independent `LocalSpk` reader binds one explicit local file and
  validates direct type-2 segment coverage and frame. It uses jplephem without
  mutating the process-global SPICE kernel pool. It is not a replacement for
  arbitrary SPICE kernel loading, chained body states, or force models.
- The approved [sgp4](https://pypi.org/project/sgp4/) extra provides an
  alternative SGP4 provider. [SciPy solve_ivp](https://docs.scipy.org/doc/scipy/reference/generated/scipy.integrate.solve_ivp.html)
  supplies numerical ODE integration but not the required force models; its
  full suitability has not been evaluated.
- An offline subprocess test blocks TudatPy and network access while
  propagating a Kepler OMM and transforming its OEM with Astropy. A full test
  run reported 2,353 passed and six Play-OEM failures, all reproduced against
  an isolated committed baseline. The three separately selected accuracy
  tests also passed. A built wheel was imported without TudatPy, and a
  Tudat-free CI matrix covers Python 3.9, 3.11 and 3.13 on Linux, macOS and
  Windows. The matrix has not yet run remotely.

## SGP4 candidate evaluation

**Decision:** The user approved integrating `sgp4` as an optional provider.
The evaluation below is historical; the following implementation evidence
does not establish general equivalence across all epochs and orbit types.

- **Integration evidence:** Vallado near-Earth and deep-space TEME reference
  vectors at two epochs per orbit pass within 0.01 m position and 0.00001 m/s
  per component, with WGS-72. Two orbits at three epochs each agree with the
  Tudat J2000 provider within 10 m and 0.01 m/s vector norms. Offline tests
  block Tudat and network access for TLE/OMM propagation, TLE inspection and
  a short SGP4 fit. These are focused cases, not general error bounds.
- **Limitations:** The provider uses the toolkit's TT/UTC policy and split
  Julian dates, rejects instants inside positive UTC leap seconds, surfaces
  SGP4 error codes, and requires offline IERS coverage for frame conversion.
  The toolkit TLE parser does not accept Alpha-5 catalog numbers. OMM is
  converted to TLE first. Python 3.9 resolves `sgp4` 2.25; other platforms,
  the broader frame-accuracy matrix and performance remain to be verified.

- **License and maintenance:** The project publishes an
  [MIT license](https://github.com/brandon-rhodes/python-sgp4/blob/master/LICENSE);
  its [repository](https://github.com/brandon-rhodes/python-sgp4) is active and
  was not archived when checked. The package includes Vallado-based C++ and
  pure-Python implementations.
- **Python and platforms:** The [2.25 release](https://pypi.org/project/sgp4/2.25/)
  lists Python 3.9 and supplies CPython 3.9 wheels for macOS, Linux and Windows,
  plus a universal Python wheel. PyPI metadata for
  [2.27](https://pypi.org/pypi/sgp4/2.27/json) excludes Python 3.9, as does
  2.26. Any approved dependency specification must preserve Python 3.9, for
  example by resolving 2.25 there; actual supported-platform installs remain
  to be tested. The project's C++ acceleration is optional, with a slower
  Python fallback.
- **Scientific/API fit:** The package returns TEME position in km and velocity
  in km/s, not the toolkit's J2000 SI state. It defaults to WGS-72, supports
  SGP4 and deep-space SDP4, accepts two-part Julian dates and returns explicit
  error codes. Its OMM support is described as experimental. See the
  [package documentation](https://pypi.org/project/sgp4/2.25/).
  An adapter must bind an appropriate TEME-to-J2000 converter once, convert
  units and TT epochs correctly, and surface every nonzero propagation error.
  The current OMM workflow first converts OMM to TLE; direct OMM support would
  require separate validation. The package supports Alpha-5 catalog numbers,
  but the toolkit's current TLE parser expects an integer field.
- **Local evidence:** The already-installed 2.25 accelerated build on
  Python 3.9 passed its three upstream Vallado `tcppver.out` checks, including
  the pure-Python legacy path. These compare against the related Vallado
  reference implementation, not independently measured satellite positions.
  An exploratory comparison used four Vallado verification TLEs (00005,
  06251, 08195 and 14128), epochs 0, 360, 1440 and 4320 minutes after each
  TLE epoch, WGS-72 and Astropy TEME-to-J2000 conversion. Compared with the
  existing TudatPy J2000 propagator, position differences were approximately
  1.3–5.2 m and velocity differences 0.00039–0.00280 m/s in vector norm.
  These model/frame-dependent comparisons are not acceptance tolerances or
  proof of equivalent results across all epochs and orbit types.
- **Original integration checklist:** Independently validate near-Earth and deep-space cases,
  error codes including decay, gravity constants, epoch and leap-boundary
  handling, TEME-to-J2000 velocity transport, and SI/output metadata. Test
  TLE/OMM workflows, `tle-info`, fitting and composed CLI paths without Tudat
  or network access, and check performance of both acceleration paths. Review
  how a missing optional package is distinguished from a broken installation.
  Obtain user approval before introducing the package. Focused checks are
  recorded above; the complete matrix and performance checks remain open.

## High-level objective 1: Establish capability and accuracy contracts

**Status:** [~] Partial

### Detailed objectives

1. Inventory Tudat imports, typed interfaces, kernel loading, transitive
   consumers and existing CLI/model options. [x] Completed for the audited
   implementation surfaces; indirect future additions require normal review.
2. Record scientific and data contracts, including frame realizations, time
   scales, units, output shapes, covariance and metadata. [~] Core contracts
   are recorded and implemented; per-feature independent data audits remain.
3. Classify API and CLI operations as equivalent, conditional, Tudat-only or
   unverified, including ITRF93, arbitrary SPICE, SGP4, integrators, force
   models and dependent variables. [x] The capability matrix covers implemented
   and Tudat-only capabilities.
4. Evaluate optional propagation implementations, licenses, platforms and
   fidelity; obtain approval before adding dependencies. [~] The approved
   optional SGP4 provider is integrated; numerical-propagation alternatives
   remain unevaluated.
5. Define scientifically justified quantitative tolerances and independently
   sourced reference vectors before implementing each equivalent operation.
   [~] The Vallado frame reference and separate accuracy tests pass; the
   broader operation-by-operation tolerance matrix remains open.

## High-level objective 2: Redesign backend-related Python APIs and plugins

**Status:** [~] Partial

### Detailed objectives

1. Design cohesive backend-neutral time, frame, ephemeris and propagation
   boundaries and minimal typed module contracts; reuse existing abstractions
   where appropriate. Organize TudatPy and Astropy implementations into
   separate corresponding modules within their plugins. [x] Implemented.
2. Make units, frame, epoch, data source, state shape and ownership explicit.
   Avoid exposing Tudat or Astropy implementation objects unnecessarily.
   [~] Numerical named-array output and state contracts are improved; the
   remaining public surface should be reviewed operation by operation.
3. Replace ambiguous failure sentinels with explicit errors; ensure failed
   multi-state transformations do not leave partial changes. [x] Implemented
   for the xform batch conversion contract.
4. Remove or privatize backend-specific helper APIs where appropriate and
   migrate repository callers, tests and docs without compatibility shims.
   [x] Audited affected repository callers use the plugin boundaries.
5. Preserve Tudat numerical functionality while improving dependent-variable
   and configuration boundaries where needed. [x] Implemented for existing
   Tudat numerical functionality.
6. Document plugin registration, declared capabilities, context-level module
   binding, lazy lifecycle, operation contracts and errors. Bind modules once
   at composition time; do not require plugins to implement capabilities they
   do not support. [x] Implemented and documented.
7. Refine the public frame API around separate backend and implementation
   decisions. [x] `FrameConversionMethod` identifies `auto`,
   `tudatpy-spice`, `tudatpy-iau2006`, and `astropy`.
   `bind_frame_conversion` normalizes frame names, binds one implementation,
   validates six-component SI states and returns one repeated-state converter.
   [x] Explicit method/backend conflicts, unavailable methods, calculation
   errors, later-epoch batch failures, canonical metadata and inverse reference
   cases have focused tests.

## High-level objective 3: Implement backend discovery and selection

**Status:** [x] Done

### Detailed objectives

1. Implement capability-aware lazy backend plugin discovery and loading,
   preferring Tudat in automatic mode. Bind the selected implementation modules
   once per context, without per-operation backend arguments or loader calls.
2. Support Python execution context/CLI option > environment > toolkit TOML >
   automatic detection. Use `ephem-toolkit.toml` in the XDG-style
   configuration directory. Nested and concurrent Python contexts must remain
   isolated and restore prior selections.
3. Distinguish missing dependencies from broken installations, invalid
   configuration, unavailable data and execution errors.
4. Avoid import-time Tudat and kernel initialization in unrelated workflows;
   load only a selected, available plugin that declares the capability.
5. Reject unknown capabilities and plugin import failures explicitly; do not
   retry with another plugin after an operation fails.

## High-level objective 4: Implement equivalent time and frame operations

**Status:** [~] Partial

### Detailed objectives

1. Implement accurate UTC/TDB conversions with precision-preserving Astropy time
   representations and explicit TT/TDB epoch and timezone semantics.
   [x] Implemented, including UTC/datetime leap-second handling, POSIX/datetime
   round trips, Astropy and TudatPy finite-epoch checks, test coverage for
   naive and non-UTC datetimes, and a direct post-1972 agreement matrix.
   Agreement tolerance: `1 us` for TDB seconds and inverse UTC datetimes.
2. Preserve the existing shared TT leap-second policy for the post-1972 scope.
   Pre-1972 TT conversion accuracy is out of scope and not used as an accuracy
   acceptance requirement. [x] Scope clarified; future/assumed leap-second
   extrapolation remains distinguished from historical conversion data.
   The toolkit policy is that there will be no additional leap seconds: the
   leap-second table ends at the 2017-01-01 effective date, and later UTC
   epochs retain the final historical TAI-UTC offset. Consequently, future
   UTC/TT and UTC/TDB behavior is assumed rather than independently verified,
   and no future leap-second update is provided by this implementation.
3. Implement supported six-component TEME, geocentric inertial and ITRS
   conversions, including velocity transport, and quantify frame differences.
   [x] TEME/GCRS/ITRS implementation and Vallado 2006-6753 Appendix C reference
   checks pass in both directions. The TudatPy TEME/J2000 matrix direction was
   corrected; both backends also pass Vallado's 2000 TEME/J2000 example in both
   directions within 2 m and 0.002 m/s per component. Multi-epoch backend
   comparisons are supplementary, not independent proof. The public API
   separates general backend selection from
   `FrameConversionMethod` and binds one converter for a state batch. Broader
   independent frame-data validation remains open.
4. Keep the TudatPy+SPICE Earth-rotation method and arbitrary SPICE
   functionality; reject unsupported alternatives instead of conflating
   Astropy ITRS with the internal SPICE ITRF93 realization.
   [x] Implemented and documented. Legacy ITRF1993/ITRF93 labels normalize to
   public ITRF; only the explicit TudatPy+SPICE method uses internal ITRF93.
5. Establish offline IERS, leap-second and SPK data provisioning, coverage,
   staleness and errors without undocumented global configuration changes.
   [~] Toolkit IERS locking, local IERS-A pinning, prediction warnings,
   missing/out-of-coverage errors and local SPK coverage are implemented.
   A truncated IERS table is tested, and predictions or missing coverage in
   either UT1 or polar motion are checked. Staleness uses coverage and data
   status, not a package-age cutoff. External threads that call Astropy directly
   still require synchronization; the broad IERS accuracy matrix remains open.

## High-level objective 5: Integrate workflows without TudatPy

**Status:** [~] Partial

### Detailed objectives

1. Thread backend selection through affected API, CLI and composed workflows,
   including `xform-oem` and supported propagation or fitting paths.
   [x] Implemented for audited affected commands. `xform-oem` additionally
   accepts `--frame-method`, forwards it to batch conversion and writes
   canonical public ITRF metadata for legacy ITRF targets. Offline subprocess
   tests cover real Astropy and TudatPy conversions, method overrides and Ground
   Track; the method is not recorded in OEM `REF_FRAME`.
2. Remove unnecessary Tudat/SPICE dependencies from parsing, Kepler/DSST and
   other independent operations. [x] Verified for the audited offline Kepler
   and OEM conversion workflows.
3. If an SGP4 package is approved, verify its epoch, error, gravity, frame and
   SI conventions before enabling TLE workflows; otherwise clearly report the
   missing capability. [~] The optional provider, selection, focused reference
   vectors, leap-boundary/error tests and offline workflows are implemented;
   broader independent accuracy and platform validation remain open.
4. Preserve Tudat numerical propagation and fitting; add only approved,
   independently verified alternatives and reject unsupported model options.
   [~] Tudat numerical workflows remain supported; Astropy alternatives are
   intentionally unsupported and no extra implementation was approved.

## High-level objective 6: Package, document and verify

**Status:** [~] Partial

### Detailed objectives

1. Update package metadata and lockfile, testing Astropy 6 and newer compatible
   releases across supported Python versions, without dropping existing extras.
   [~] Astropy >=6 and jplephem >=2.17 are declared and a Tudat-free wheel import
   passes; full resolver/Python-release verification remains open.
2. Update the README, time/frame architecture, API and affected tool
   documentation with backend choice, capability limits and offline data needs.
   [x] Core user-facing documentation and this capability matrix are updated.
3. Test plugin discovery, lazy imports, one-time module binding, availability
   combinations, selection precedence, nested and concurrent contexts, forced
   selections, broken dependencies, missing data and absence of silent fallback.
   [~] Focused backend and offline tests exist and pass locally; nested,
   concurrent and broken-dependency edge coverage may need expansion.
4. Validate position, velocity and time against independent quantitative
   references, including leap boundaries, inverse transforms and frame aliases.
   [~] Selected independent frame and leap-boundary tests pass; broad matrix
   coverage remains open.
5. Run clean Tudat-free and Tudat-enabled API/CLI workflows, blocking network
   access for backend computations; test composed commands and output metadata.
   [~] Offline subprocess and local Dudat-free checks pass; full CLI/composed
   matrix remains open.
6. Run targeted tests, applicable accuracy tests and Ruff; add CI jobs where
   supported and report any unavailable test environments.
   [~] Focused tests, lint and wheel checks pass locally and CI configuration
   is present; remote CI and cross-platform execution are unverified.

## Acceptance criteria

- Automatic plugin selection is capability-aware, context-level overrides obey
  precedence, and unsupported operations fail without model substitution.
- Frame conversion separately distinguishes general backend selection from
  frame implementation selection; legacy ITRF1993/ITRF93 inputs normalize to
  public ITRF without claiming Astropy ITRS/SPICE ITRF93 equivalence.
- Supported operations meet documented independent numerical tolerances and
  honor the redesigned API's units, epochs and frames.
- Verified Tudat-free workflows run offline; backend-specific implementation
  stays within separate plugin modules bound once per context, while Tudat
  behavior and existing CLI contracts remain functional.
- The capability matrix and documentation identify remaining limitations and
  no unapproved propagation dependency has been added.

## Execution order

1. Inventory capabilities, API design and accuracy references.
2. Evaluate propagation alternatives and seek approval for extra dependencies.
3. Implement plugin discovery, context-level selection and redesigned
   boundaries.
4. Implement time, frame and offline data support.
5. Integrate affected workflows and any approved alternatives.
6. Update documentation and verify the backend and platform matrix.

**Time-conversion and offline IERS policy wrap-up:** complete for the implemented
toolkit scope. The Astropy plugin now pins IERS-A data, disables downloads,
reports missing/out-of-coverage data and warns for predictions. The remaining
IERS work is broader independent accuracy and cross-application concurrency
verification; staleness is assessed by epoch coverage and data status.

**Frame-conversion API wrap-up:** the public API and `xform-oem` method
selection are implemented. Mismatch, atomic-batch, metadata, inverse-reference
and selected offline workflow checks pass locally; broader independent
frame/IERS accuracy and platform verification remain open. SGP4 now has an
approved optional provider; broader accuracy, performance and package-matrix
checks remain. Numerical-propagation alternatives remain a separate decision.
