# `play-oem` Ground Track view

The Ground Track view plots the spacecraft's sub-satellite path on a whole-Earth map. Add it
from a graph panel's view selector, or include `ground-track` in the startup selection with
`--data-views`. The `all` preset includes Ground Track; `overview` remains the 3D orbit and
speed/altitude views.

## Requirements

The OEM must be Earth-centered (`EARTH` or `399`) and use a supported reference frame:

- Earth-fixed: `ITRF` (legacy `ITRF1993` and `ITRF93` labels are normalized).
- Inertial: `J2000`, `EME2000`, `ICRF`, `GCRF`, or `TEME`.

Inertial states are transformed to ITRF using the configured frame-conversion method.
Automatic selection follows the configured backend; TudatPy uses IAU 2006 by default.
Conversion or kernel errors appear in the Ground Track panel. Unsupported centers and
frames are reported in the panel while other graph views remain available. The displayed path
is split at OEM segment gaps and at the map seam.

## Map and controls

The map opens in Robinson projection and shows the full Earth, both poles, graticule, ground
track, current sub-satellite point, 0° horizon, and the selected minimum-elevation footprint.
Open the floating legend at the bottom-right corner to see the map symbols. Its panel
automatically sizes to the legend entries with a small margin.
Click the handle at the top-left to open the current latitude and longitude readout; both
coordinates are shown to three decimal places. Use its Collapse button to close it.
The Earth map area stays 2:1 as the panel is resized or navigated. The in-plot title is omitted
to leave more room for the map; the graph panel retains its own Ground Track label.
Projection choices are Equirectangular and Robinson. Choose the NASA shaded-relief, satellite
imagery, or high-resolution political map background from the Background control. The bundled
4320 × 2160 backgrounds work offline. The political map uses Natural Earth 1:10m country
boundaries and labels; Natural Earth data are public domain.
The satellite background uses NASA's global Blue Marble Next Generation composite, avoiding the
coverage gaps in single-day satellite imagery. The shaded-relief background is NASA GIBS Blue
Marble. The default minimum elevation is 10°; its integer control accepts 0° through 90°.
At 0°, the two footprint boundaries coincide. At 90°, the minimum-elevation footprint contracts
to the sub-satellite point.

Center longitude is entered in degrees east and wraps to `[-180°, 180°)`. The **Reset view** button
restores a full-world extent around the selected center. Drag the map to pan, or use the zoom
buttons, mouse wheel, and map scrollbars to navigate. Navigation applies only to the map
panel and does not seek the playback timeline. The center control follows horizontal map
navigation. While the track for a new center is being prepared, the map reprojects the
previously displayed samples; the completed track then replaces this temporary preview.

The selected minimum elevation is shared by open Ground Track panels and saved in the application
state file. Projection, background, center longitude, and map extent are also saved and restored
when `play-oem` restarts.

For the current implementation architecture, see
[PLAY_OEM_SOFTWARE_DESIGN.md](../architecture/play-oem/PLAY_OEM_SOFTWARE_DESIGN.md) and
[PLAY_OEM_DATAFLOW.md](../architecture/play-oem/PLAY_OEM_DATAFLOW.md).
