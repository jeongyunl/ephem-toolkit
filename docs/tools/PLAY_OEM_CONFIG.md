# `play-oem` User Configuration

`play-oem` reads a user config file for display and playback defaults, and an app-maintained state
file for window size, recent files, and open data views. Both files use plain-text TOML and live
in the same XDG-style config directory. You can edit the user config file with any text editor;
the state file is maintained by the application.

## File location

`play-oem` uses the same XDG-style location on Linux and macOS:

```text
$XDG_CONFIG_HOME/ephem-toolkit/play-oem.toml
```

If `XDG_CONFIG_HOME` is not set, or is empty, the default will be:

```text
~/.config/ephem-toolkit/play-oem.toml
```

The application-maintained state file lives beside it:

```text
$XDG_CONFIG_HOME/ephem-toolkit/play-oem-state.toml
```

When `XDG_CONFIG_HOME` is unset or empty, its default path is:

```text
~/.config/ephem-toolkit/play-oem-state.toml
```

For example, if your home directory is `/home/alex`, the default user config file is:

```text
/home/alex/.config/ephem-toolkit/play-oem.toml
```

You can choose a different XDG config directory by setting `XDG_CONFIG_HOME` before starting
`play-oem`. It must be an absolute path. If it is relative, `play-oem` will use the default
under `~/.config` instead. The application uses built-in defaults when these files are absent.
It creates `play-oem.toml` when a setting is saved or when legacy station definitions are migrated.

## User config file

The file structure is:

```toml
config_version = 1

[playback]
speed = 1.0
reverse = false
render_rate_fps = 30

[display]
three_d_backend = "auto"
data_views = ["overview"]
time_zone = "UTC"

[time_snapping]
enabled = true

[interpolation]
use_oem_metadata = false
method = "hermite"
degree = 5

[ground_stations]
stations = [
  { id = "station-uuid", name = "North Site", latitude_deg = 64.1, longitude_deg = -21.9, altitude_m = 45.0, minimum_elevation_deg = 10 },
]
```

You can leave out settings you do not want to customize. Unspecified settings will use their
normal defaults. The `config_version` field identifies the config format for future updates;
leave it at `1` unless a later version of this guide says otherwise.

## Saved application state

`play-oem-state.toml` is maintained by the application. It stores changeable workspace details
separately from your user-edited defaults. You normally do not need to edit it.

```toml
state_version = 11

[window]
width = 1400
height = 900
maximized = false
position = [120, 80]

[recent_files]
paths = [
    "/home/alex/orbits/iss.oem",
    "/home/alex/orbits/transfer.oem",
]

[files."/home/alex/orbits/iss.oem"]
playback_range = [806400000.0, 806400600.0]
plot_range = { enabled = true, start = { mode = "follow", value_s = 0.0 }, end = { mode = "offset", value_s = 300.0 } }
time_scrubber = { current_time_tt = 806400240.0, viewport_tt = [806400120.0, 806400420.0] }

[files."/home/alex/orbits/transfer.oem"]
playback_range = [806400120.0, 806400480.0]

[workspace]
open_data_views = ["trajectory-3d", "speed-altitude"]

[ground_track]
minimum_elevation_deg = 10
projection = "Robinson"
background = "Shaded relief"
center_longitude_deg = 0.0
xlim = []
ylim = []
```

Ground station definitions are stored in the user config file, not the state file. Station
definitions in legacy state files are migrated to `play-oem.toml` when no `[ground_stations]`
section is present there.

The state file remembers the main window size and position, and up to 15 recently opened OEM files. The
most recently opened file appears first. A file is added after it loads successfully; opening it
again moves it to the top without creating a duplicate. Paths are stored as absolute paths, so
the recent-file list works regardless of the directory from which you launch `play-oem`.
Unavailable paths remain in the list in case a removable drive or mounted directory becomes
available again. Choose a path from **File → Open Recent** to reopen it.
The top-level `files` table stores settings by absolute file path, independently of the bounded
recent-file list. Settings are grouped into feature tables such as `playback` and `plot_range`;
future per-file view preferences can use their own nested tables. The playback range is saved as
two absolute TT timestamps when a file is replaced or the application exits, and is restored
when that file is opened again. If the saved range no longer fits the file's coverage, the
application reports a warning and uses the full coverage instead. The plot range rule is also
saved and restored per file, including whether filtering is enabled and each endpoint's mode and
value. Follow endpoints track their corresponding playback bound, offset values are seconds
from current playback time, and fixed values are absolute TT timestamps. The `time_scrubber`
table saves the current TT time and the visible viewport's TT start and end. When OEM metadata
declares a time domain, the scrubber previews the file's saved time and viewport as soon as that
metadata arrives, before its first state row; the preview is read-only until data is installed.
While loading, the declared domain keeps the viewport from collapsing to the loaded prefix, and
a saved current time is held until its samples are available. Final coverage validates the saved
state. If a saved time is outside the file's playback range or the viewport is outside its
coverage, that value is ignored.

The state file also remembers Ground Track settings, including projection, background, center
longitude, map extent, and minimum elevation, and restores them on the next launch. It also
remembers the data views open when you exit. On the next launch, those
data views are restored unless you provide `--data-views` or set `display.data_views` in `play-oem.toml`.
The saved values are view names such as `trajectory-3d` and `speed-altitude`; data-view presets are
expanded to their individual data views when saved.
When you change the Settings pane's render rate, the selected render rate FPS is saved as
`playback.render_rate_fps` in `play-oem.toml` when the application exits. The app updates only
that setting, preserving the other user-config values. The legacy `playback.fps` key is still
accepted and is rewritten as `playback.render_rate_fps` when the selected rate is saved. Render
rate is no longer stored in the state file. The Settings pane's display time zone, interpolation
source, method, and degree are also saved in `play-oem.toml` when the application exits. Ground
Track settings, including the minimum-elevation mask, are saved in the application-maintained
state file.

The window size is adjusted if it does not fit the current display. The saved window position is
clamped to a connected display's work area if necessary, so a monitor change will not leave the
window off-screen. Position is saved only while the window is not maximized. If the state file is
missing or invalid, `play-oem` will use safe defaults and continue; it will report a warning for
invalid state. It will update the state file separately and will not save one-time command-line
overrides into `play-oem.toml`.

## Settings

### Playback

| Setting | Description |
|---|---|
| `speed` | Initial playback speed multiplier, from 1x through 9000x. Playback speed is currently controlled in the GUI. |
| `reverse` | Initial direction preference for the GUI. |
| `render_rate_fps` | Initial render-rate preference from 1 through 30 frames per second. The Settings pane slider's current value is saved in `play-oem.toml` at exit. The legacy `fps` key is also accepted. |

### Display

| Setting | Description |
|---|---|
| `three_d_backend` | 3D renderer: `"auto"`, `"vtk"`, or `"matplotlib"`. `"auto"` selects an available supported backend. |
| `data_views` | Data views or data-view presets to open at launch. This uses the same names and presets as `--data-views`; for example, `["overview"]` or `["state", "motion"]`. |
| `time_zone` | Timestamp display zone: `"UTC"` (default) or `"local"` for the machine's local time zone. The Settings pane can change this value. |

### Interpolation

| Setting | Description |
|---|---|
| `use_oem_metadata` | When `true`, use the interpolation type and degree declared by the OEM file. The default is `false`, which uses `method` and `degree`. |
| `method` | Interpolator to use when `use_oem_metadata = false`: `"hermite"` (default), `"lagrange"`, or `"chebyshev"`. |
| `degree` | Non-negative interpolation degree to use when `use_oem_metadata = false`. The default is `5`, the default Hermite degree. |

These interpolation options are also available in the Settings pane. **Use settings below** is the
default and applies the selected method and degree immediately to the playback cursor. **Follow
OEM metadata** uses the current file's interpolation metadata. Changes are saved when the
application exits. The panel also displays the active method, degree, and source; if OEM
interpolation metadata is absent, it reports the linear fallback.

The implementation, data ownership, gap rules, and derived-data consumers are documented in
[PLAY_OEM_INTERPOLATION.md](../architecture/play-oem/PLAY_OEM_INTERPOLATION.md).

The input file is selected for an individual run. `play-oem` opens its workspace first, then streams
the OEM into its data store on a background worker. Playback and views can use committed samples
while loading continues through EOF validation. The application can pause and resume that
producer at committed-batch boundaries while retaining the current load and its loaded samples.
For initial views, it pauses once the requested playback and plot range is loaded, draws those
graphs, and resumes the same load.
The time-axis unit follows the loaded span:
minutes for spans shorter than one hour and hours for spans of one hour or more. Seek to a loaded
time in the GUI; the playable range grows as samples arrive.

## Command-line options

`play-oem --config-file PATH` selects a specific user config TOML file instead of the default location.
It does not change the location of the app-maintained state file unless `--state-file` is also supplied.
`play-oem --state-file PATH` selects the app-maintained state TOML file for both loading and saving.
`play-oem --config-dir DIRECTORY` places both TOML files in that directory using
`play-oem.toml` and `play-oem-state.toml`. Explicit `--config-file` and `--state-file` values
take precedence. An explicitly selected config file that is missing or cannot
be read produces an error. A missing state file is created when state is saved. Malformed or invalid
TOML is reported and ignored safely.

For settings that have a corresponding command-line option, an explicitly supplied value will take
precedence over the config file, and the config file will take precedence over the built-in
default. Playback speed, direction, and FPS initialize GUI controls. Command-line overrides will
apply only to that run and will not be saved back to the file.

Malformed TOML, unknown setting names, and invalid values will be reported with an error that
identifies the config file and setting where possible.

`play-oem --theme {system,light,dark}` requests the application appearance for that run. The
default is `system`. Theme is a command-line-only preference and is not persisted by
`play-oem.toml` or `play-oem-state.toml`.

## Related documentation

- [`play-oem` concepts and command-line options](../architecture/play-oem/PLAY_OEM_CONCEPTS.md)
- [`play-oem` software design](../architecture/play-oem/PLAY_OEM_SOFTWARE_DESIGN.md)
