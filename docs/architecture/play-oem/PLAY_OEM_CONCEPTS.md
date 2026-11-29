# `play-oem` — Concepts and Requirements

> Status: **implemented**. This document describes the shipped user-facing behavior.
> Configuration is documented in the [user guide](../../tools/PLAY_OEM_CONFIG.md);
> architecture and loading behavior are documented in
> [PLAY_OEM_SOFTWARE_DESIGN.md](./PLAY_OEM_SOFTWARE_DESIGN.md) and
> [PLAY_OEM_DATAFLOW.md](./PLAY_OEM_DATAFLOW.md).

`play-oem` is the interactive, animated successor to [`plot-oem`](../../tools/PLOT_OEM.md). Where `plot-oem` renders
static figures of a whole OEM history, `play-oem` replays the orbit through time: a
main control window drives a shared simulation clock, and every open plot window shows
the state at that clock.

## Name

`play-oem` (package `ephem_toolkit.play_oem`). Chosen to sit beside `plot-oem`, `slice-oem`,
`diff-oem`, etc. `plot-oem` remains a separate command for static diagnostic views; `play-oem`
is the interactive playback application.

## Concepts

| Concept | Meaning |
|---------|---------|
| **Timeline** | The slider domain is the union of valid UTC `START_TIME`/`STOP_TIME` metadata and observed state times. Playback coverage remains bounded by loaded states; during loading, the unread suffix is marked separately. Epochs use the selected display time zone (UTC by default); elapsed time is measured from `t_start`. |
| **Playback clock** | A single shared `t_now` in the timeline. Only the clock advances; views only read it. |
| **Playback speed** | Ratio of simulated seconds to wall-clock seconds (`|rate|` 1x … 9000x); the sign indicates direction. |
| **Cursor state** | The OEM state at `t_now`, interpolated from the OEM samples (using the OEM's `INTERPOLATION` metadata when present). |
| **Workspace** | The complete play-oem application layout. |
| **Main pane** | The primary pane containing data-view panels. |
| **Additional pane** | An optional secondary pane providing more space for data-view panels. |
| **Data view** | A registered presentation of OEM data, such as 3D Orbit or Speed / Altitude. |
| **Data-view panel** | A panel instance that hosts a data view. |
| **Data-view preset** | A named collection of related data views opened together (Overview, State, Motion, Access Overview, Pass Study, All). |
| **Plot** | The graphical axes or rendering produced inside a data view. |
| **Control window** | The Controls & Info pane: display-time-zone, render-rate, and interpolation controls on Settings; current-state readouts on State; OEM context; and Ground Stations. Playback controls and navigation live in the shared timeline. Closing the app window quits the app. |

Time-series views (velocity magnitude, altitude, RTN deltas, and station profiles) query the
requested plot range from a shared store snapshot, render available samples, and move a cursor
with `t_now`. Trajectory views render a range-bounded orbit path and move the satellite marker
with `t_now`; the optional VTK backend also renders a direction-aware tail.

The default experience is a compact **Overview** dashboard, not every plot at once: it opens
the 3D orbit and speed/altitude view. Users can open individual data views or a larger group from
the toolbar. The dashboard keeps the current state and data context visible regardless of
which views are open.

## Requirements

### Functional

**F1. Control window**

1. **Random seek**: any instant of the OEM timeline can be reached in constant time,
   independent of the current position and of playback direction or speed.
   - Time slider: dragging updates the time marker immediately; while data is loading, plot
     updates are coalesced until dragging stops. Hovering over unread time explains that it is not
     loaded yet; seeking there retains the clock's existing loaded-coverage clamping behavior.
     Clicking the trough jumps to that point.
   - Direct entry: type an elapsed time (`1h30m`) or an epoch in the selected display time zone.
   - Click-to-seek: clicking an ordinary 2D time-series plot seeks to that time using
     the axis's explicit origin and time-unit divisor; pan/zoom modes suppress seeking,
     and spatial/non-time views do not seek.
   - Step buttons/keys: ±1 sample, ±1 minute, jump to start/end.
   - Seeking works while playing, paused, or reversed, and never changes speed or direction.
2. Play/Pause button (also `Space`). Playback starts paused at the first OEM state and pauses at either timeline boundary.
3. Direction-specific speed preset buttons control playback from `1x` up to `9000x`.
4. **Reverse playback**: a direction control (button, and `R` key) plays the timeline
   backward at the selected speed (`-1x` … `-9000x`). Reversing mid-play is seamless
   (no jump in `t_now`). Reaching `t_start` while reversed pauses.
   Cursor state and views are identical whether a time was reached forward, backward, or by seeking.
   The shared controller above the time slider provides `<<<` / `<<` / `<` reverse speeds, a
   Reverse Play/Pause button, a separate Forward Play/Pause button, and `>` / `>>`
   / `>>>` forward speeds for 10x, 100x, and 1000x. Each play button starts playback in its
   direction at the current speed, pauses playback in that direction, or switches a running
   playback to its direction without changing speed. A speed button selects its direction and
   base speed. Repeated clicks on a selected 10x, 100x, or 1000x preset add that preset's speed
   step while the current speed remains in its magnitude band, capped at 9000x. Selecting a
   different band resets to that band's base speed; the 1x buttons always select exactly 1x.
5. **Dashboard readout**: current epoch (UTC by default), elapsed time, signed speed/direction, position
   and velocity components, speed, and altitude when valid. Keep the default readout concise;
   expose less-used values in a details panel.
6. **Data context**: show object name, reference frame, center, timeline, sample count and
   whether the cursor is in a gap or outside a valid interpolation segment. Clearly distinguish
   sample values from interpolated values. Play-OEM currently accepts `TIME_SYSTEM = UTC` only;
   unsupported time systems are reported before their state rows are loaded. The display time
   zone is configurable independently of the OEM time system.
7. **View selection**: the view-panel selector opens individual data views; data-view presets open
   `Access Overview` and `Pass Study`. The `--data-views` groups also include `Overview` (default),
   `State`, `Motion`, and `All`. Opening an already open view raises it; closing a view does not
   affect the clock. `All` opens every registered view, including the 3D orbit, state and motion
   views, Ground Track, and the Ground Station panels.
8. **Render rate**: an FPS slider in the Settings pane selects 1–30 frames per second (default
   30). Playback advances by whole selected frame periods. When rendering overruns, consume all
   elapsed frame periods in one clock update and redraw once, dropping intermediate frames.

**F2. Animated views**

1. All open views are synchronized to the single clock (never drift relative to each other).
2. Rendering targets a responsive UI at speeds up to 9000x: the selected render-rate cap is
   1–30 FPS and overdue frames are dropped, not queued. The playback clock catches up by advancing
   through all elapsed frame periods in one update. The measured macOS rate remains below the N1
   target; see the [performance report](./PLAY_OEM_PERFORMANCE_REPORT.md).
3. Seeking works while paused or playing.

**F3. CLI (very similar to `plot-oem`)**

```bash
play-oem [<input_oem>] [OPTIONS]
```

| Option | Description |
|--------|-------------|
| `<input_oem>` | Input CCSDS OEM path (same as `plot-oem`). |
| `--data-views <list>` | Comma-separated canonical view names or groups to open at launch (default: `overview`; groups: `overview`, `state`, `motion`, `access-overview`, `pass-study`, `all`). |
| `--3d-backend {auto,vtk,matplotlib}` | Renderer for 3D views (default `auto`: VTK when its wx integration is available, otherwise Matplotlib). Explicit `vtk` reports an actionable error if unavailable. |
| `--theme {system,light,dark}` | Appearance preference (default `system`). On wxPython builds that expose OS appearance APIs, `light` or `dark` requests that appearance; unsupported requests are reported. |
| `--config-file <path>` | Load user defaults from the specified TOML file instead of the default configuration location. |
| `--state-file <path>` | Load and save app state from the specified TOML file. |
| `--config-dir <directory>` | Override the directory used for both `play-oem.toml` and `play-oem-state.toml`; explicit file options take precedence. |
| `-h`, `--help` | Help. |

The CLI accepts an optional OEM path plus view-selection options. The window opens before parsing
finishes; playback starts with the first validated state batch and the loaded timeline grows as
additional batches arrive. Loading status distinguishes partial coverage from EOF validation.
The application can request that the background producer pause at a committed-batch boundary and
resume the same load later; already loaded samples remain available while the producer is paused.
For initial plotting, the app waits until the requested playback and plot ranges are covered, draws
the graphs from that prefix while the producer is paused, then resumes loading.
When present and valid, the slider scale uses the OEM metadata start and stop times; seeking remains
limited to samples already loaded. Saved playback and plot range handles appear at their saved
positions as soon as the first batch is installed, even if those playback bounds are not playable
yet. The current-time thumb is anchored at the saved playback start throughout loading; it does not
drift with coverage progress, and the clock takes over at that same time once the sample is loaded.
Playback speed, direction, seeking, and frame rate are controlled in the GUI. Use `plot-oem`
for saved diagnostic views; `play-oem` is the interactive playback command.

**F4. Data and computation reuse**

The loader streams raw OEM rows into the application-owned `OemDataStore`. The store lazily
computes requested range-limited series, Earth-fixed positions, Ground Track data, and station
access tiers, calculating only missing rows within the queried interval rather than whole cache
chunks. Necessary raw support samples and the station pass-boundary margin are the exceptions.
Views query a shared snapshot/range context rather than retaining duplicate full-history data.
Station-access queries may show partial coverage while loading; their coverage is complete only
after EOF validation. The time-axis unit follows the loaded OEM span and settles to the full-file
span when loading completes.

### Non-functional

- **N1 Performance target**: at 1000x with the seven core orbit/diagnostic views used in the original benchmark, target an interactive UI
  (at least 15 playback updates/s on a typical laptop with an OEM of at least 100k samples).
  The current macOS benchmark is below this target and was accepted as a deferred optimization;
  Ground Track and Ground Station views add workloads not covered by that benchmark.
- **N2 Portability**: macOS, Linux, and Windows are targets; Linux/Windows GUI installations and
  rendering remain unverified in the current repository environment.
- **N3a 3D backends**: 3D views have interchangeable Matplotlib/WxAgg and optional VTK backends.
  VTK uses OpenGL, but hardware acceleration depends on the platform and graphics context; it is
  not guaranteed. `auto` selects VTK only when its wx integration initializes successfully.
- **N3 Dependencies**: wxPython, Matplotlib, and pyproj are provided by the optional `playback`
  extra; VTK is a separate optional `vtk` extra. The base install does not require the GUI stack.
- **N4 Determinism**: the state at `t_now` depends only on `t_now`, not on how the clock got there.
- **N4a Data honesty**: indicate OEM segment boundaries and gaps; never imply continuous data or valid interpolation across a gap. Label reference frames, units, altitude reference and interpolated cursor values clearly.
- **N5 Quality**: follow [python_style_guide.md](../../development/python_style_guide.md); pure logic
  (clock, series, interpolation lookup) unit-testable without a display.
- **N6 Testability**: playback logic, data processing and tests run without a display. Running
  the interactive player requires its GUI toolkit and display environment.

### Out of scope

- Editing/modifying OEMs, multiple-OEM overlay (`plot-oem-diff` successor), and video export
  (possible follow-up: `--record movie.mp4`). Ground Track and Ground Station analysis are
  implemented features, not current scope exclusions.

## Migration

1. Implement `play-oem` as a separate interactive application alongside `plot-oem`.
2. Keep `plot-oem` as the existing command for static diagnostic figures; do not alias it to
   `play-oem`.
3. Share numerical/data-processing code only when behavior remains compatible with both tools.
4. Update [TODO.md](../../development/TODO.md) and README tool lists.

## Open questions

- Whether to also provide a `play-oem-diff` later.
