"""Wx-hosted Ground Track map view."""

from __future__ import annotations

import math
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import wx
from matplotlib import image as matplotlib_image
from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from matplotlib.lines import Line2D

from ..data_view_panel import DATA_VIEW_PANEL_MIN_SIZE
from ..ground_footprints import (
    GroundFootprintBoundary,
    GroundFootprints,
)
from ..ground_stations import GroundStation
from ..ground_track import (
    EARTH_RADIUS_AUTHALIC_M,
    GroundTrackCoordinates,
    GroundTrackPreparationError,
    GroundTrackRun,
    _ecef_to_wgs84_geodetic,
    split_ground_track_runs,
)
from ..matplotlib_helpers import create_figure
from ..oem_data_store import GroundTrackGroups, LoadStatus, StoreQuery
from ..time_range import ResolvedTimeRange
from ..widgets import (
    FloatingMatplotlibLegend,
    FloatingPanel,
    PanelCorner,
    PanelInteraction,
)
from ..widgets.matplotlib_panel import MatplotlibWxAggPanel
from .compact_controls import compact_controls
from .data_view_base import (
    RangeLifecycleSupport,
    StoreViewBinding,
    StoreViewContext,
)
from .data_view_registry import DataViewSpecMixin
from .plot_artist_bindings import StoreLineSegmentBinding
from .plot_sampling import bounded_sample_indices

PROJECTION_SPECS = {
    "Equirectangular": ("eqc", {}),
    "Robinson": ("robin", {}),
}
PROJECTION_NAMES = tuple(PROJECTION_SPECS)
DEFAULT_PROJECTION = "Robinson"
DEFAULT_CENTER_LONGITUDE_DEG = 0.0
BACKGROUND_CHOICES = ("Shaded relief", "Satellite imagery", "Political map")
BACKGROUND_FILES = {
    "Shaded relief": "earth_relief.jpg",
    "Satellite imagery": "earth_satellite.jpg",
    "Political map": "earth_map.jpg",
}
BACKGROUND_RENDER_SIZE = (1080, 540)
_SCROLLBAR_RANGE = 1000
_SCROLLBAR_THUMB_SIZE = 80
_SCROLLBAR_TRAVEL = _SCROLLBAR_RANGE - _SCROLLBAR_THUMB_SIZE


def _scrollbar_metrics(
    low: float,
    high: float,
    world_half_extent: float,
    *,
    reverse: bool = False,
) -> tuple[int, float]:
    span = high - low
    overflow = max(0.0, 2 * world_half_extent - span)
    if overflow == 0.0:
        return 0, overflow
    offset = world_half_extent - high if reverse else low + world_half_extent
    position = round(offset / overflow * _SCROLLBAR_TRAVEL)
    return max(0, min(_SCROLLBAR_TRAVEL, position)), overflow


def _scrollbar_center(
    position: int,
    span: float,
    world_half_extent: float,
    *,
    reverse: bool = False,
) -> float:
    overflow = max(0.0, 2 * world_half_extent - span)
    travel = _SCROLLBAR_TRAVEL - position if reverse else position
    return -world_half_extent + overflow * travel / _SCROLLBAR_TRAVEL + span * 0.5


def _make_projection(name: str, center_longitude_deg: float) -> Any:
    """Create the selected spherical projection with its central meridian."""
    from pyproj import Proj

    if name not in PROJECTION_SPECS:
        raise ValueError(f"Unknown Ground Track projection: {name!r}")
    projection_name, parameters = PROJECTION_SPECS[name]
    return Proj(
        proj=projection_name,
        lon_0=center_longitude_deg,
        R=EARTH_RADIUS_AUTHALIC_M,
        # Keep center +/- 180 degrees on opposite map edges. PROJ otherwise
        # wraps both seam longitudes to the same x coordinate for nonzero centers.
        over=True,
        **parameters,
    )


@lru_cache(maxsize=3)
def _read_background_image(filename: str) -> np.ndarray:
    source = matplotlib_image.imread(
        str(Path(__file__).parent.parent / "assets" / filename)
    )
    if np.issubdtype(source.dtype, np.integer):
        source = source.astype(np.float32) / np.iinfo(source.dtype).max
    return np.asarray(source)


@lru_cache(maxsize=8)
def _render_background(
    projection_name: str,
    center_longitude_deg: float,
    background_style: str,
    world_low: float,
    world_high: float,
    pole_low: float,
    pole_high: float,
) -> np.ndarray:
    """Render the equirectangular background once for each map geometry."""
    source = _read_background_image(BACKGROUND_FILES[background_style])
    projection = _make_projection(projection_name, center_longitude_deg)
    width, height = BACKGROUND_RENDER_SIZE
    x = np.linspace(world_low, world_high, width)
    y = np.linspace(pole_low, pole_high, height)
    projected_x, projected_y = np.meshgrid(x, y)
    longitude, latitude = projection(projected_x, projected_y, inverse=True)
    roundtrip_x, roundtrip_y = projection(longitude, latitude)
    x_tolerance = (world_high - world_low) / (width - 1)
    y_tolerance = (pole_high - pole_low) / (height - 1)
    valid = (
        np.isfinite(longitude)
        & np.isfinite(latitude)
        & (latitude >= -90.0)
        & (latitude <= 90.0)
        & (np.abs(roundtrip_x - projected_x) <= x_tolerance)
        & (np.abs(roundtrip_y - projected_y) <= y_tolerance)
    )
    safe_longitude = np.where(valid, longitude, 0.0)
    safe_latitude = np.where(valid, latitude, 0.0)
    source_columns = np.mod(safe_longitude + 180.0, 360.0) * (source.shape[1] / 360.0)
    source_rows = (90.0 - safe_latitude) * (source.shape[0] / 180.0)
    columns = np.clip(source_columns.astype(int), 0, source.shape[1] - 1)
    rows = np.clip(source_rows.astype(int), 0, source.shape[0] - 1)
    rendered = source[rows, columns]
    if rendered.shape[2] == 3:
        rendered = np.dstack((rendered, np.ones(valid.shape)))
    rendered = rendered.copy()
    rendered[~valid, 3] = 0.0
    return rendered


def _normalized_longitude(longitude_deg: float) -> float:
    return ((longitude_deg + 180.0) % 360.0) - 180.0


def _longitude_label(longitude_deg: float) -> str:
    value = _normalized_longitude(longitude_deg)
    if abs(abs(value) - 180.0) < 1.0e-8:
        return "180°"
    if abs(value) < 1.0e-8:
        return "0°"
    return f"{abs(value):.0f}° {'E' if value > 0.0 else 'W'}"


def _latitude_label(latitude_deg: float) -> str:
    if abs(latitude_deg) < 1.0e-8:
        return "0°"
    return f"{abs(latitude_deg):.0f}° {'N' if latitude_deg > 0.0 else 'S'}"


def _project_run(
    projection: Any, run: GroundTrackRun, center_longitude_deg: float
) -> np.ndarray:
    longitude_deg = np.rad2deg(run.longitude_relative_rad) + center_longitude_deg
    latitude_deg = np.rad2deg(run.latitude_rad)
    x, y = projection(longitude_deg, latitude_deg, errcheck=True)
    return np.column_stack((x, y))


def _boundary_runs(
    boundary: GroundFootprintBoundary, center_longitude_deg: float
) -> tuple[GroundTrackRun, ...]:
    if boundary.collapsed:
        return split_ground_track_runs(
            GroundTrackCoordinates(
                np.asarray([0.0]),
                boundary.latitude_rad,
                boundary.longitude_rad,
                np.asarray([0]),
                "WGS84",
            ),
            center_longitude_deg,
        )
    count = len(boundary.latitude_rad)
    coordinates = GroundTrackCoordinates(
        np.arange(count + 1, dtype=float),
        np.concatenate((boundary.latitude_rad, boundary.latitude_rad[:1])),
        np.concatenate((boundary.longitude_rad, boundary.longitude_rad[:1])),
        np.zeros(count + 1, dtype=int),
        "WGS84",
    )
    return split_ground_track_runs(coordinates, center_longitude_deg)


def _track_status_message(
    effective_plot_range: tuple[float, float] | None,
    store_query: StoreQuery[GroundTrackGroups] | None,
    had_track_artists: bool,
    snapshot_is_loading: bool,
) -> str:
    if effective_plot_range is None:
        return "Plot range does not overlap OEM coverage"
    if store_query is None:
        return "" if had_track_artists else "Ground track data is loading"
    if not store_query.value:
        if not store_query.coverage.complete:
            return (
                ""
                if had_track_artists or not snapshot_is_loading
                else "Ground track data is loading"
            )
        return "No ground track samples in plot range"
    if not store_query.coverage.complete:
        return "Ground track coverage is partial"
    return ""


class GroundTrackView(RangeLifecycleSupport, DataViewSpecMixin):
    """Map projection, track, current marker and coverage in a wx panel."""

    name = "ground-track"
    label = "Ground Track"
    group = "motion"

    def __init__(
        self,
        parent: wx.Window,
        object_name: str,
        *,
        minimum_elevation_deg: int = 10,
        on_minimum_elevation: Any = None,
        projection_name: str = DEFAULT_PROJECTION,
        background_style: str = BACKGROUND_CHOICES[0],
        center_longitude_deg: float = DEFAULT_CENTER_LONGITUDE_DEG,
        saved_xlim: tuple[float, float] | None = None,
        saved_ylim: tuple[float, float] | None = None,
        stations: Sequence[GroundStation] = (),
    ) -> None:
        self._parent = parent
        self._object_name = object_name
        self.minimum_elevation_deg = minimum_elevation_deg
        self._on_minimum_elevation = on_minimum_elevation
        self.projection_name = projection_name
        self.background_style = background_style
        self.center_longitude_deg = center_longitude_deg
        self._saved_xlim, self._saved_ylim = saved_xlim, saved_ylim
        self._stations = tuple(stations)
        self._selected_station_id: str | None = None
        self._show_stations = True
        self._show_station_labels = False
        self._panel: wx.Panel | None = None
        self._matplotlib_panel: MatplotlibWxAggPanel | None = None
        self._settings_panel: FloatingPanel | None = None
        self._legend_panel: FloatingMatplotlibLegend | None = None
        self._coordinate_panel: FloatingPanel | None = None
        self._canvas: FigureCanvasWxAgg | None = None
        self._figure: Figure | None = None
        self._axes: Any = None
        self._projection: Any = None
        self._track_artists: list[Any] = []
        self._track_artist_binding = StoreLineSegmentBinding()
        self._track_status_artist: Any = None
        self._marker: Line2D | None = None
        self._horizon_artist: LineCollection | None = None
        self._minimum_artist: LineCollection | None = None
        self._minimum_point_artist: Line2D | None = None
        self._coordinate_readout: wx.StaticText | None = None
        self._station_choice: wx.Choice | None = None
        self._station_layer_control: wx.CheckBox | None = None
        self._station_labels_control: wx.CheckBox | None = None
        self._station_artists: dict[str, Line2D] = {}
        self._station_label_artists: dict[str, Any] = {}
        self._station_selection_artist: Line2D | None = None
        self._map_press: tuple[float, float] | None = None
        self._map_pan_pointer: tuple[float, float] | None = None
        self._map_pan_motion_id: int | None = None
        self._center_control: wx.SpinCtrlDouble | None = None
        self._minimum_control: wx.SpinCtrl | None = None
        self._horizontal_scroll: wx.ScrollBar | None = None
        self._vertical_scroll: wx.ScrollBar | None = None
        self._syncing_limits = False
        self._store_context: StoreViewContext | None = None
        self._store_binding = StoreViewBinding(
            ("ground-track", "earth-fixed", "footprints")
        )
        self._effective_plot_range: tuple[float, float] | None = None
        self._last_time_s: float | None = None
        self._last_footprints: GroundFootprints | None = None
        self._store_track_query: StoreQuery[GroundTrackGroups] | None = None
        self._initialize_range_lifecycle()

    def _invalidate_canvas(self) -> None:
        if self._canvas is not None:
            self._canvas.draw_idle()

    def _redraw_map(self) -> None:
        self._draw_map()
        self._invalidate_canvas()

    def _replay_last_time(self) -> None:
        if self._last_time_s is None:
            return
        current_time = self._last_time_s
        self._last_time_s = None
        self.update(current_time)

    def build_from_store(self, context: StoreViewContext, /) -> wx.Window:
        """Build from range-bound, store-owned Ground Track results."""
        self._store_binding.bind(context)
        self._store_context = context
        self._effective_plot_range = context.bounds_s
        self._apply_range_lifecycle(context.plot_range, context.coverage)
        self._store_track_query = context.ground_track(
            center_longitude_deg=self.center_longitude_deg
        )
        return self._build_panel()

    def update_from_store(self, context: StoreViewContext, /) -> None:
        """Refresh Ground Track data from a newer snapshot or plot range."""
        if self._store_context is None:
            raise RuntimeError("Ground Track view was not built from a store")
        if (
            self._store_context.store is not context.store
            or self._store_context.snapshot.epoch != context.snapshot.epoch
        ):
            self._track_artist_binding.clear()
            self._track_artists.clear()
            self._store_track_query = None
        self._store_binding.bind(context)
        self._store_context = context
        self._effective_plot_range = context.bounds_s
        self._apply_range_lifecycle(context.plot_range, context.coverage)
        self._mark_view_content_changed()
        self._update_track_artists()
        self._replay_last_time()
        self._invalidate_canvas()

    def _build_settings_controls(self, panel: wx.Panel) -> None:
        settings_panel = FloatingPanel(panel, name="Ground Track settings")
        self._settings_panel = settings_panel
        controls_panel = settings_panel.GetContentWindow()
        controls_panel.SetName("Ground Track controls")

        projection = wx.Choice(controls_panel, choices=list(PROJECTION_NAMES))
        projection.SetStringSelection(self.projection_name)
        background = wx.Choice(controls_panel, choices=list(BACKGROUND_CHOICES))
        background.SetStringSelection(self.background_style)
        background.SetName("Ground Track background")
        center = wx.SpinCtrlDouble(
            controls_panel, min=-180.0, max=180.0, initial=0.0, inc=1.0
        )
        center.SetDigits(1)
        minimum = wx.SpinCtrl(
            controls_panel, min=0, max=90, initial=self.minimum_elevation_deg
        )
        minimum.SetName("Minimum elevation in degrees")
        station_layer = wx.CheckBox(controls_panel, wx.ID_ANY, "Ground Stations")
        station_layer.SetName("Show Ground Stations")
        station_layer.SetValue(self._show_stations)
        station_labels = wx.CheckBox(controls_panel, wx.ID_ANY, "Station labels")
        station_labels.SetName("Show station labels")
        station_labels.SetValue(self._show_station_labels)
        station_choice = wx.Choice(controls_panel, wx.ID_ANY)
        station_choice.SetName("Selected Ground Track station")
        self._station_layer_control = station_layer
        self._station_labels_control = station_labels
        self._station_choice = station_choice
        self._center_control = center
        self._minimum_control = minimum

        compact_controls((projection, background, center, minimum))
        controls = wx.BoxSizer(wx.HORIZONTAL)
        controls.Add(
            wx.StaticText(controls_panel, label="Projection"),
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            4,
        )
        controls.Add(projection, 0, wx.RIGHT, 8)
        controls.Add(
            wx.StaticText(controls_panel, label="Background"),
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            4,
        )
        controls.Add(background, 0, wx.RIGHT, 8)
        controls.Add(
            wx.StaticText(controls_panel, label="Center longitude (°E)"),
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            4,
        )
        controls.Add(center, 0, wx.RIGHT, 8)
        controls.Add(
            wx.StaticText(controls_panel, label="Minimum elevation (°)"),
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            4,
        )
        controls.Add(minimum, 0)

        navigation = wx.BoxSizer(wx.HORIZONTAL)
        reset_view = wx.Button(
            controls_panel, label=" Reset view ", style=wx.BU_EXACTFIT
        )
        zoom_in = wx.Button(controls_panel, label="+", style=wx.BU_EXACTFIT)
        zoom_out = wx.Button(controls_panel, label="−", style=wx.BU_EXACTFIT)
        navigation_buttons = (reset_view, zoom_in, zoom_out)
        compact_controls((*navigation_buttons, station_choice))
        control_height = max(
            projection.GetMinSize().height,
            station_layer.GetBestSize().height,
            station_labels.GetBestSize().height,
        )
        for button in navigation_buttons:
            button.SetMinSize(
                wx.Size(
                    max(button.FromDIP(24), button.GetBestSize().width),
                    control_height,
                )
            )
            navigation.Add(button, 0, wx.RIGHT, 4)
            button.SetMaxSize(wx.Size(-1, control_height))
        station_choice.SetMinSize(wx.Size(-1, control_height))
        station_choice.SetMaxSize(wx.Size(-1, control_height))
        navigation.AddSpacer(8)
        navigation.Add(station_layer, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        navigation.Add(station_labels, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        navigation.Add(
            wx.StaticText(controls_panel, label="Selected station"),
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            4,
        )
        navigation.Add(station_choice, 0, wx.ALIGN_CENTER_VERTICAL)

        controls_sizer = wx.BoxSizer(wx.VERTICAL)
        controls_sizer.Add(controls, 0, wx.EXPAND)
        controls_sizer.AddSpacer(2)
        controls_sizer.Add(navigation, 0, wx.EXPAND)
        settings_panel.SetContentSizer(controls_sizer)

        projection.Bind(wx.EVT_CHOICE, self._on_projection_choice)
        background.Bind(wx.EVT_CHOICE, self._on_background_choice)
        center.Bind(wx.EVT_SPINCTRLDOUBLE, self._on_center_control)
        center.Bind(wx.EVT_TEXT_ENTER, self._on_center_control)
        minimum.Bind(wx.EVT_SPINCTRL, self._on_minimum_control)
        station_layer.Bind(wx.EVT_CHECKBOX, self._on_station_layer_toggle)
        station_labels.Bind(wx.EVT_CHECKBOX, self._on_station_labels_toggle)
        station_choice.Bind(wx.EVT_CHOICE, self._on_station_choice)
        reset_view.Bind(wx.EVT_BUTTON, lambda _event: self._reset_view())
        zoom_in.Bind(wx.EVT_BUTTON, lambda _event: self._zoom(0.7))
        zoom_out.Bind(wx.EVT_BUTTON, lambda _event: self._zoom(1.0 / 0.7))

    def _build_floating_panels(self, panel: wx.Panel) -> None:
        legend_panel = FloatingMatplotlibLegend(
            panel,
            name="Ground Track legend",
            corner=PanelCorner.BOTTOM_RIGHT,
        )
        self._legend_panel = legend_panel
        coordinate_panel = FloatingPanel(
            panel,
            name="Ground Track coordinates",
            corner=PanelCorner.TOP_LEFT,
            interaction=PanelInteraction.CLICK,
            initially_expanded=True,
            focus_content_on_expand=False,
        )
        self._coordinate_panel = coordinate_panel
        self._coordinate_readout = wx.StaticText(
            coordinate_panel.GetContentWindow(),
            wx.ID_ANY,
            "Lat: —  ·  Long: —",
        )
        self._coordinate_readout.SetName("Ground Track current coordinates")
        coordinate_sizer = wx.BoxSizer(wx.VERTICAL)
        coordinate_sizer.Add(self._coordinate_readout, 0, wx.EXPAND)
        coordinate_panel.SetContentSizer(coordinate_sizer)

    def _build_panel(self) -> wx.Window:
        panel = wx.Panel(self._parent, wx.ID_ANY)
        panel.SetWindowVariant(wx.WINDOW_VARIANT_SMALL)
        self._panel = panel
        self._figure = create_figure((9.0, 5.0), constrained_layout=False)
        self._axes = self._figure.add_subplot(111)
        self._matplotlib_panel = MatplotlibWxAggPanel(
            panel,
            self._figure,
            minimum_canvas_size=DATA_VIEW_PANEL_MIN_SIZE,
        )
        self._canvas = self._matplotlib_panel.canvas
        self._build_settings_controls(panel)
        self._build_floating_panels(panel)

        sizer = wx.BoxSizer(wx.VERTICAL)
        map_row = wx.BoxSizer(wx.HORIZONTAL)
        map_row.Add(self._matplotlib_panel, 1, wx.EXPAND)
        sizer.Add(map_row, 1, wx.EXPAND)
        panel.SetSizer(sizer)
        self._canvas.mpl_connect("button_release_event", self._on_navigation_release)
        self._canvas.mpl_connect("button_press_event", self._on_map_press)
        self._canvas.mpl_connect("button_release_event", self._on_map_release)
        self._axes.callbacks.connect("xlim_changed", self._on_limits_changed)
        # Keep the map's height when the window narrows; scroll instead of
        # shrinking it. The controls row does not dictate the canvas width.
        panel.SetMinSize(DATA_VIEW_PANEL_MIN_SIZE)

        self._draw_map()
        self._refresh_station_controls()
        # Restored limits are expressed in the saved projection's coordinates.
        # Do not let their callbacks reinterpret them as a new central meridian.
        self._syncing_limits = True
        try:
            if self._saved_xlim is not None:
                self._axes.set_xlim(self._saved_xlim)
            if self._saved_ylim is not None:
                self._axes.set_ylim(self._saved_ylim)
        finally:
            self._syncing_limits = False
        if self._center_control is not None:
            self._center_control.SetValue(self.center_longitude_deg)
        self._saved_xlim = self._saved_ylim = None
        return panel

    def _draw_map(self) -> None:
        if self._figure is None or self._axes is None:
            return
        axes = self._axes
        current_time_s = self._last_time_s
        self._last_time_s = None
        previous_projection = self._projection
        previous_tracks = tuple(
            (artist.get_xdata(), artist.get_ydata()) for artist in self._track_artists
        )
        self._track_artist_binding.clear()
        self._syncing_limits = True
        axes.clear()
        self._track_artists.clear()
        self._track_status_artist = None
        self._configure_map_axes(axes)
        self._syncing_limits = False
        self._draw_station_artists()

        if self._store_context is None:
            axes.set_axis_off()
            axes.text(
                0.5,
                0.5,
                "Load an Earth-centered OEM to view its ground track.",
                ha="center",
                va="center",
                wrap=True,
                transform=axes.transAxes,
            )
            if self._matplotlib_panel is not None:
                self._matplotlib_panel.prepare_axis_labels()
            self._draw_legend([])
            return

        self._draw_store_overlay(previous_projection, previous_tracks)
        if self._matplotlib_panel is not None:
            self._matplotlib_panel.prepare_axis_labels()
        if current_time_s is not None:
            self.update(current_time_s)

    def _configure_map_axes(self, axes: Any) -> None:
        """Create the projection, graticule, ticks, extent, and background."""
        self._projection = _make_projection(
            self.projection_name, self.center_longitude_deg
        )
        axes.set_aspect("auto")
        axes.set_box_aspect(0.5)
        axes.set_xlabel("Longitude (deg)", labelpad=8.0)
        axes.set_ylabel("Geodetic latitude (deg)", labelpad=8.0)
        axes.grid(False)

        # Anchor meridians to geographic longitude so they move with the map
        # when panning changes the projection's central meridian.
        west = self.center_longitude_deg - 180.0
        east = self.center_longitude_deg + 180.0
        tick_longitudes = (
            np.arange(np.ceil(west / 60.0), np.floor(east / 60.0) + 1) * 60.0
        )
        tick_x, _ = self._projection(
            tick_longitudes, np.zeros_like(tick_longitudes), errcheck=True
        )
        axes.set_xticks(tick_x)
        axes.set_xticklabels([_longitude_label(value) for value in tick_longitudes])
        latitude_ticks = np.array([-90.0, -60.0, -30.0, 0.0, 30.0, 60.0, 90.0])
        _, tick_y = self._projection(
            np.full_like(latitude_ticks, self.center_longitude_deg),
            latitude_ticks,
            errcheck=True,
        )
        axes.set_yticks(tick_y)
        axes.set_yticklabels([_latitude_label(value) for value in latitude_ticks])

        graticule_latitudes = np.linspace(-90.0, 90.0, 181)
        graticule_longitudes = np.linspace(-180.0, 180.0, 361)
        for longitude in tick_longitudes:
            x, y = self._projection(
                np.full_like(graticule_latitudes, longitude),
                graticule_latitudes,
                errcheck=True,
            )
            axes.plot(x, y, color="#cbd6e2", linewidth=0.7, zorder=0)
        for latitude in latitude_ticks[1:-1]:
            x, y = self._projection(
                self.center_longitude_deg + graticule_longitudes,
                np.full_like(graticule_longitudes, latitude),
                errcheck=True,
            )
            axes.plot(x, y, color="#cbd6e2", linewidth=0.7, zorder=0)

        edge_x, _ = self._projection([west, east], [0.0, 0.0], errcheck=True)
        world_x = np.asarray(edge_x, dtype=float)
        _, pole_y = self._projection(
            np.array([self.center_longitude_deg, self.center_longitude_deg]),
            np.array([-90.0, 90.0]),
            errcheck=True,
        )
        axes.set_xlim(float(world_x.min()), float(world_x.max()))
        axes.set_ylim(float(np.min(pole_y)), float(np.max(pole_y)))
        axes.margins(0.0)
        self._draw_background(axes, world_x, pole_y)

    def _draw_store_overlay(
        self,
        previous_projection: Any,
        previous_tracks: Sequence[tuple[Any, Any]],
    ) -> None:
        if self._axes is None:
            return
        axes = self._axes
        self._track_status_artist = axes.text(
            0.5,
            0.5,
            "",
            ha="center",
            va="center",
            transform=axes.transAxes,
            color="#344054",
            bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "none"},
            zorder=7,
        )
        self._update_track_artists()
        if (
            previous_projection is not None
            and previous_tracks
            and not self._track_artists
            and self._effective_plot_range is not None
            and self._store_track_query is not None
            and not self._store_track_query.coverage.complete
        ):
            self._draw_reprojected_track(previous_projection, previous_tracks)

        self._marker = Line2D(
            [],
            [],
            linestyle="none",
            marker="o",
            markersize=9,
            markerfacecolor="#e74d69",
            markeredgecolor="white",
            markeredgewidth=1.8,
            zorder=6,
        )
        axes.add_line(self._marker)
        self._horizon_artist = LineCollection(
            [], colors=["#dd762d"], linewidths=1.5, linestyles="dashed", zorder=4
        )
        self._minimum_artist = LineCollection(
            [], colors=["#16877e"], linewidths=1.8, zorder=5
        )
        self._minimum_point_artist = Line2D(
            [],
            [],
            linestyle="none",
            marker="s",
            markersize=5,
            markerfacecolor="#16877e",
            markeredgecolor="white",
            zorder=5,
        )
        axes.add_collection(self._horizon_artist)
        axes.add_collection(self._minimum_artist)
        axes.add_line(self._minimum_point_artist)
        self._draw_legend(self._ground_track_legend_handles())

    def _ground_track_legend_handles(self) -> list[Line2D]:
        handles = [
            Line2D([], [], color="#3b5ccc", linewidth=1.8, label="Ground track"),
            Line2D(
                [],
                [],
                color="#dd762d",
                linewidth=1.5,
                linestyle="--",
                label="0° horizon",
            ),
            Line2D(
                [],
                [],
                color="#e74d69",
                marker="o",
                linestyle="none",
                label=self._object_name,
            ),
        ]
        if self.minimum_elevation_deg == 0:
            handles[1].set_label("0° horizon / minimum elevation")
        else:
            handles.insert(
                2,
                Line2D(
                    [],
                    [],
                    color="#16877e",
                    linewidth=1.8,
                    marker="s" if self.minimum_elevation_deg == 90 else "",
                    linestyle="none" if self.minimum_elevation_deg == 90 else "-",
                    label=f"{self.minimum_elevation_deg}° minimum elevation",
                ),
            )
        if self._stations and self._show_stations:
            handles.append(
                Line2D(
                    [],
                    [],
                    color="#d18a18",
                    marker="^",
                    linestyle="none",
                    label="Ground station",
                )
            )
        return handles

    def _draw_reprojected_track(
        self, previous_projection: Any, tracks: Sequence[tuple[Any, Any]]
    ) -> None:
        """Reproject the bounded displayed samples while the new query runs."""
        segments: list[tuple[np.ndarray, np.ndarray]] = []
        markers: list[str | None] = []
        for x, y in tracks:
            longitude, latitude = previous_projection(x, y, inverse=True)
            longitude = np.atleast_1d(np.asarray(longitude, dtype=float))
            latitude = np.atleast_1d(np.asarray(latitude, dtype=float))
            coordinates = GroundTrackCoordinates(
                timestamps_s=np.arange(len(longitude), dtype=float),
                latitude_rad=np.deg2rad(latitude),
                longitude_rad=np.deg2rad(longitude),
                segment_ids=np.zeros(len(longitude), dtype=np.int64),
                source_frame="ITRF",
            )
            for run in split_ground_track_runs(coordinates, self.center_longitude_deg):
                projected_x, projected_y = self._projection(
                    np.rad2deg(run.longitude_relative_rad) + self.center_longitude_deg,
                    np.rad2deg(run.latitude_rad),
                    errcheck=True,
                )
                segments.append((np.asarray(projected_x), np.asarray(projected_y)))
                markers.append("o" if len(run.timestamps_s) == 1 else None)
        self._track_artists = self._sync_track_artists(segments, markers)
        if self._track_artists and self._track_status_artist is not None:
            self._track_status_artist.set_text("")
            self._track_status_artist.set_visible(False)

    def _draw_legend(self, handles: Sequence[Line2D]) -> None:
        if self._legend_panel is not None:
            self._legend_panel.set_handles(handles)

    def _sync_track_artists(
        self,
        segments: Sequence[tuple[np.ndarray, np.ndarray]],
        markers: Sequence[str | None],
    ) -> list[Any]:
        if self._axes is None:
            return []
        return list(
            self._track_artist_binding.sync(
                self._axes,
                segments,
                color="#3b5ccc",
                linewidth=1.8,
                markers=markers,
                zorder=3,
                label="Ground Track",
            )
        )

    def _clear_station_artists(self) -> None:
        for artist in self._station_artists.values():
            artist.remove()
        for artist in self._station_label_artists.values():
            artist.remove()
        if self._station_selection_artist is not None:
            self._station_selection_artist.remove()
        self._station_artists.clear()
        self._station_label_artists.clear()
        self._station_selection_artist = None

    def _refresh_station_artists(self) -> None:
        if self._axes is None:
            return
        self._clear_station_artists()
        self._draw_station_artists()
        handles = (
            self._ground_track_legend_handles()
            if self._store_context is not None
            else []
        )
        self._draw_legend(handles)
        self._invalidate_canvas()

    def _sync_station_ui(self) -> None:
        self._refresh_station_controls()
        self._refresh_station_artists()

    def _draw_station_artists(self) -> None:
        if self._axes is None or self._projection is None:
            return
        self._station_artists.clear()
        self._station_label_artists.clear()
        self._station_selection_artist = None
        if not self._show_stations:
            return
        for station in self._stations:
            relative_longitude = _normalized_longitude(
                station.longitude_deg - self.center_longitude_deg
            )
            longitude = relative_longitude + self.center_longitude_deg
            x, y = self._projection(longitude, station.latitude_deg, errcheck=True)
            marker = Line2D(
                [x],
                [y],
                linestyle="none",
                marker="^",
                markersize=8,
                markerfacecolor="#d18a18",
                markeredgecolor="white",
                markeredgewidth=1.2,
                zorder=8,
            )
            marker.set_pickradius(8)
            marker.set_label(f"Ground station: {station.name}")
            self._axes.add_line(marker)
            self._station_artists[station.station_id] = marker
            label = self._axes.annotate(
                station.name,
                (x, y),
                xytext=(6, 6),
                textcoords="offset points",
                fontsize="small",
                color="#202a35",
                bbox={"facecolor": "white", "alpha": 0.85, "edgecolor": "none"},
                zorder=9,
                clip_on=True,
            )
            label.set_visible(
                self._show_station_labels
                or station.station_id == self._selected_station_id
            )
            self._station_label_artists[station.station_id] = label
        self._station_selection_artist = Line2D(
            [],
            [],
            linestyle="none",
            marker="o",
            markersize=14,
            markerfacecolor="none",
            markeredgecolor="#172b4d",
            markeredgewidth=1.8,
            zorder=7,
            visible=False,
        )
        self._axes.add_line(self._station_selection_artist)
        selected = self._station_artists.get(self._selected_station_id or "")
        if selected is not None:
            self._station_selection_artist.set_data(*selected.get_data())
            self._station_selection_artist.set_visible(True)

    def _refresh_station_controls(self) -> None:
        if self._station_choice is not None:
            self._station_choice.Clear()
            selected_index = wx.NOT_FOUND
            for station in self._stations:
                self._station_choice.Append(station.name)
                if station.station_id == self._selected_station_id:
                    selected_index = self._station_choice.GetCount() - 1
            self._station_choice.SetSelection(selected_index)
        has_stations = bool(self._stations)
        if self._station_choice is not None:
            self._station_choice.Enable(has_stations)
        if self._station_layer_control is not None:
            self._station_layer_control.Enable(has_stations)
            self._station_layer_control.SetToolTip(
                "No ground stations are configured."
                if not has_stations
                else "Show or hide configured ground-station markers."
            )
        if self._station_labels_control is not None:
            self._station_labels_control.Enable(has_stations and self._show_stations)

    def _select_station(self, station_id: str) -> None:
        station = next(
            (item for item in self._stations if item.station_id == station_id), None
        )
        if station is None:
            return
        self._selected_station_id = station_id
        if self._station_choice is not None:
            index = next(
                index
                for index, item in enumerate(self._stations)
                if item.station_id == station_id
            )
            self._station_choice.SetSelection(index)
        self._sync_station_label_visibility()
        if self._station_selection_artist is not None:
            marker = self._station_artists[station_id]
            self._station_selection_artist.set_data(*marker.get_data())
            self._station_selection_artist.set_visible(True)
        self._invalidate_canvas()

    def _sync_station_label_visibility(self) -> None:
        for station_id, label in self._station_label_artists.items():
            label.set_visible(
                self._show_station_labels or station_id == self._selected_station_id
            )

    def _on_station_choice(self, _event: wx.CommandEvent) -> None:
        if self._station_choice is None:
            return
        index = self._station_choice.GetSelection()
        if 0 <= index < len(self._stations):
            self._select_station(self._stations[index].station_id)

    def _on_station_layer_toggle(self, event: wx.CommandEvent) -> None:
        self._show_stations = event.IsChecked()
        self._sync_station_ui()

    def _on_station_labels_toggle(self, event: wx.CommandEvent) -> None:
        self._show_station_labels = event.IsChecked()
        self._sync_station_label_visibility()
        self._invalidate_canvas()

    def _on_map_press(self, event: Any) -> None:
        if (
            event.button == 1
            and event.inaxes is self._axes
            and event.x is not None
            and event.y is not None
        ):
            self._map_press = (float(event.x), float(event.y))
            self._map_pan_pointer = (float(event.x), float(event.y))
            canvas = self._canvas
            if self._map_pan_motion_id is None and canvas is not None:
                self._map_pan_motion_id = canvas.mpl_connect(
                    "motion_notify_event", self._on_map_drag
                )
        else:
            self._map_press = None
            self._map_pan_pointer = None

    def _on_map_drag(self, event: Any) -> None:
        if self._map_pan_pointer is None or event.x is None or event.y is None:
            return
        previous_x, previous_y = self._map_pan_pointer
        self._map_pan_pointer = (float(event.x), float(event.y))
        self._pan_map(float(event.x) - previous_x, float(event.y) - previous_y)

    def _on_map_release(self, event: Any) -> None:
        pressed = self._map_press
        self._map_press = None
        motion_id = self._map_pan_motion_id
        self._map_pan_motion_id = None
        canvas = self._canvas
        if motion_id is not None and canvas is not None:
            canvas.mpl_disconnect(motion_id)
        self._map_pan_pointer = None
        if (
            pressed is None
            or event.button != 1
            or event.inaxes is not self._axes
            or event.x is None
            or event.y is None
            or math.hypot(event.x - pressed[0], event.y - pressed[1]) > 5.0
        ):
            return
        for station_id, marker in self._station_artists.items():
            contains, _details = marker.contains(event)
            if contains:
                self._select_station(station_id)
                return

    def set_stations(self, stations: Sequence[GroundStation]) -> None:
        """Refresh markers while retaining the selected station when possible."""
        self._stations = tuple(stations)
        if not any(
            station.station_id == self._selected_station_id
            for station in self._stations
        ):
            self._selected_station_id = None
        self._sync_station_ui()

    def _draw_background(
        self, axes: Any, world_x: np.ndarray, pole_y: np.ndarray
    ) -> None:
        """Reproject the selected global equirectangular image into the map axes."""
        rendered = _render_background(
            self.projection_name,
            self.center_longitude_deg,
            self.background_style,
            float(world_x.min()),
            float(world_x.max()),
            float(np.min(pole_y)),
            float(np.max(pole_y)),
        )
        axes.imshow(
            rendered,
            extent=(
                float(world_x.min()),
                float(world_x.max()),
                float(np.min(pole_y)),
                float(np.max(pole_y)),
            ),
            origin="lower",
            interpolation="bilinear",
            aspect="auto",
            zorder=-1,
        )

    def _on_background_choice(self, event: wx.CommandEvent) -> None:
        self.background_style = event.GetString()
        self._redraw_map()

    def _on_projection_choice(self, event: wx.CommandEvent) -> None:
        self.projection_name = event.GetString()
        self._redraw_map()

    def _on_center_control(self, _event: wx.CommandEvent) -> None:
        if self._center_control is None:
            return
        self.center_longitude_deg = _normalized_longitude(
            self._center_control.GetValue()
        )
        self._center_control.SetValue(self.center_longitude_deg)
        self._redraw_map()

    def _on_minimum_control(self, event: wx.CommandEvent) -> None:
        self.set_minimum_elevation(event.GetInt())
        if self._on_minimum_elevation is not None:
            self._on_minimum_elevation(self.minimum_elevation_deg)

    def set_minimum_elevation(self, value: int) -> None:
        self.minimum_elevation_deg = int(value)
        if self._minimum_control is not None:
            self._minimum_control.SetValue(self.minimum_elevation_deg)
        current_time_s = self._last_time_s
        self._last_time_s = None
        self._last_footprints = None
        if self._store_context is not None:
            self._draw_legend(self._ground_track_legend_handles())
        if current_time_s is not None:
            self.update(current_time_s)
        if self._store_context is None:
            self._invalidate_canvas()

    def _reset_view(self) -> None:
        self.center_longitude_deg = DEFAULT_CENTER_LONGITUDE_DEG
        if self._center_control is not None:
            self._center_control.SetValue(self.center_longitude_deg)
        self._redraw_map()

    def _zoom(
        self, factor: float, x: float | None = None, y: float | None = None
    ) -> None:
        if self._axes is None:
            return
        xlim, ylim = self._axes.get_xlim(), self._axes.get_ylim()
        x = (xlim[0] + xlim[1]) * 0.5 if x is None else x
        y = (ylim[0] + ylim[1]) * 0.5 if y is None else y
        self._axes.set_xlim(x + (xlim[0] - x) * factor, x + (xlim[1] - x) * factor)
        self._axes.set_ylim(y + (ylim[0] - y) * factor, y + (ylim[1] - y) * factor)
        self._invalidate_canvas()

    def _on_limits_changed(self, _axes: Any) -> None:
        self._sync_center_from_extent()

    def _pan_map(self, dx_pixels: float, dy_pixels: float) -> None:
        if self._axes is None or self._projection is None:
            return
        xlim, ylim = self._axes.get_xlim(), self._axes.get_ylim()
        width, height = self._axes.bbox.width, self._axes.bbox.height
        if width <= 0 or height <= 0:
            return
        xspan = xlim[1] - xlim[0]
        longitude, _ = self._projection(-dx_pixels * xspan / width, 0.0, inverse=True)
        self.center_longitude_deg = _normalized_longitude(float(longitude))
        yspan = ylim[1] - ylim[0]
        _, pole_y = self._projection(
            [self.center_longitude_deg, self.center_longitude_deg], [-90.0, 90.0]
        )
        south, north = float(min(pole_y)), float(max(pole_y))
        if yspan >= (north - south) * (1.0 - 1.0e-10):
            ycenter = (south + north) * 0.5
        else:
            ycenter = float(
                np.clip(
                    sum(ylim) * 0.5 - dy_pixels * yspan / height,
                    south + yspan * 0.5,
                    north - yspan * 0.5,
                )
            )
        self._draw_map()
        self._syncing_limits = True
        try:
            self._axes.set_xlim(-xspan * 0.5, xspan * 0.5)
            self._axes.set_ylim(ycenter - yspan * 0.5, ycenter + yspan * 0.5)
        finally:
            self._syncing_limits = False
        if self._center_control is not None:
            self._center_control.SetValue(self.center_longitude_deg)
        self._update_scrollbars()
        self._invalidate_canvas()

    def _on_navigation_release(self, _event: Any) -> None:
        self._sync_center_from_extent()

    def _sync_center_from_extent(self) -> None:
        if self._syncing_limits or self._axes is None or self._projection is None:
            return
        midpoint = sum(self._axes.get_xlim()) * 0.5
        longitude, _ = self._projection(midpoint, 0.0, inverse=True)
        center_longitude_deg = _normalized_longitude(float(longitude))
        center_delta_deg = _normalized_longitude(
            center_longitude_deg - self.center_longitude_deg
        )
        if abs(center_delta_deg) > 1.0e-7:
            xlim = self._axes.get_xlim()
            ylim = self._axes.get_ylim()
            xspan = abs(xlim[1] - xlim[0])
            self.center_longitude_deg = center_longitude_deg
            self._draw_map()
            # The new projection places its central meridian at x=0. Keep the
            # current zoom and vertical view while recentering on the new lon_0.
            self._syncing_limits = True
            self._axes.set_xlim(-xspan * 0.5, xspan * 0.5)
            self._axes.set_ylim(ylim)
            self._syncing_limits = False
        if self._center_control is not None:
            self._center_control.SetValue(self.center_longitude_deg)
        self._update_scrollbars()
        self._invalidate_canvas()

    def _update_scrollbars(self) -> None:
        if (
            self._axes is None
            or self._horizontal_scroll is None
            or self._vertical_scroll is None
        ):
            return
        world_x = (
            abs(float(self._projection(180.0, 0.0)[0])) if self._projection else 1.0
        )
        world_y = (
            abs(float(self._projection(0.0, 90.0)[1])) if self._projection else 1.0
        )
        x0, x1 = sorted(self._axes.get_xlim())
        y0, y1 = sorted(self._axes.get_ylim())
        xpos, xoverflow = _scrollbar_metrics(x0, x1, world_x)
        ypos, yoverflow = _scrollbar_metrics(y0, y1, world_y, reverse=True)
        self._horizontal_scroll.SetScrollbar(
            xpos, _SCROLLBAR_THUMB_SIZE, _SCROLLBAR_RANGE, _SCROLLBAR_THUMB_SIZE
        )
        self._vertical_scroll.SetScrollbar(
            ypos, _SCROLLBAR_THUMB_SIZE, _SCROLLBAR_RANGE, _SCROLLBAR_THUMB_SIZE
        )
        self._horizontal_scroll.Enable(xoverflow > 0)
        self._vertical_scroll.Enable(yoverflow > 0)

    def _on_horizontal_scroll(self, event: wx.ScrollEvent) -> None:
        if self._axes is None:
            return
        low, high = sorted(self._axes.get_xlim())
        span = high - low
        world_x = abs(float(self._projection(180.0, 0.0)[0]))
        center = _scrollbar_center(event.GetPosition(), span, world_x)
        self._axes.set_xlim(center - span * 0.5, center + span * 0.5)
        self._invalidate_canvas()

    def _on_vertical_scroll(self, event: wx.ScrollEvent) -> None:
        if self._axes is None:
            return
        low, high = sorted(self._axes.get_ylim())
        span = high - low
        world_y = abs(float(self._projection(0.0, 90.0)[1]))
        center = _scrollbar_center(event.GetPosition(), span, world_y, reverse=True)
        self._axes.set_ylim(center - span * 0.5, center + span * 0.5)
        self._invalidate_canvas()

    @staticmethod
    def _boundary_segments(
        projection: Any,
        boundary: GroundFootprintBoundary | None,
        center_longitude_deg: float,
    ) -> list[np.ndarray]:
        if boundary is None:
            return []
        segments: list[np.ndarray] = []
        for run in _boundary_runs(boundary, center_longitude_deg):
            if boundary.collapsed:
                longitude_deg = (
                    np.rad2deg(run.longitude_relative_rad) + center_longitude_deg
                )
                x, y = projection(longitude_deg, np.rad2deg(run.latitude_rad))
                segments.append(np.column_stack((x, y)))
                continue
            segments.append(_project_run(projection, run, center_longitude_deg))
        return segments

    def _hide_dynamic_position(self, message: str) -> None:
        if self._marker is not None:
            self._marker.set_data([], [])
        if self._horizon_artist is not None:
            self._horizon_artist.set_segments([])
        if self._minimum_artist is not None:
            self._minimum_artist.set_segments([])
        if self._minimum_point_artist is not None:
            self._minimum_point_artist.set_data([], [])
        self._last_footprints = None
        if self._coordinate_readout is not None:
            self._coordinate_readout.SetLabel(message)
        self._invalidate_canvas()

    def set_time_range(
        self, bounds: ResolvedTimeRange | None, _coverage: tuple[float, float], /
    ) -> None:
        """Apply a range to the bound store query."""
        if self._store_context is None:
            return
        if not self._apply_range_lifecycle(bounds, _coverage):
            return
        context = self._store_binding.with_range(bounds, _coverage)
        self._store_context = context
        self._effective_plot_range = context.bounds_s
        self._update_track_artists()
        self._replay_last_time()
        self._invalidate_canvas()

    def _update_track_artists(self) -> None:
        if self._axes is None or self._projection is None:
            return
        had_track_artists = bool(self._track_artists)
        store_query = (
            None
            if self._store_context is None
            else self._store_context.ground_track(
                center_longitude_deg=self.center_longitude_deg
            )
        )
        self._store_track_query = store_query
        segments: list[tuple[np.ndarray, np.ndarray]] = []
        markers: list[str | None] = []
        if store_query is not None:
            for group in store_query.value:
                longitude_index = group.columns.index("longitude")
                latitude_index = group.columns.index("latitude")
                for span in group.segment_bounds:
                    values = group.values[span.first : span.stop]
                    indices = bounded_sample_indices(len(values))
                    if not len(indices):
                        continue
                    longitude_deg = (
                        np.rad2deg(values[indices, longitude_index])
                        + self.center_longitude_deg
                    )
                    latitude_deg = np.rad2deg(values[indices, latitude_index])
                    x, y = self._projection(longitude_deg, latitude_deg, errcheck=True)
                    segments.append((np.asarray(x), np.asarray(y)))
                    markers.append("o" if len(indices) == 1 else None)
        preserve_pending_track = bool(
            had_track_artists
            and segments == []
            and store_query is not None
            and not store_query.coverage.complete
            and self._effective_plot_range is not None
        )
        if preserve_pending_track:
            track_artists = tuple(self._track_artists)
        else:
            track_artists = self._sync_track_artists(segments, markers)
        self._track_artists = list(track_artists)
        if self._track_status_artist is not None:
            snapshot_is_loading = (
                self._store_context is not None
                and self._store_context.snapshot.status is LoadStatus.LOADING
            )
            message = _track_status_message(
                self._effective_plot_range,
                store_query,
                had_track_artists,
                snapshot_is_loading,
            )
            self._track_status_artist.set_text(message)
            self._track_status_artist.set_visible(bool(message))

    def update(self, t_s: float, /) -> None:
        context = self._store_context
        if context is None:
            return
        if self._axes is None or self._projection is None or self._canvas is None:
            return
        if self._last_time_s == t_s:
            return
        self._last_time_s = t_s
        if (
            self._effective_plot_range is None
            or not self._effective_plot_range[0] <= t_s <= self._effective_plot_range[1]
        ):
            self._hide_dynamic_position("Playback time outside plot range")
            return

        try:
            state = context.store.earth_fixed_state_at(context.snapshot, t_s)
            if state.state_m is None:
                self._hide_dynamic_position("Current position unavailable")
                return
            position_itrf_m = state.state_m[:3]
            geodetic = _ecef_to_wgs84_geodetic(position_itrf_m.reshape(1, 3))[0]
        except (GroundTrackPreparationError, ValueError, RuntimeError) as error:
            self._hide_dynamic_position(f"Current position unavailable: {error}")
            return
        latitude_rad, longitude_rad, altitude_m = geodetic
        if not np.isfinite(geodetic).all() or altitude_m < 0.0:
            self._hide_dynamic_position("Current position unavailable")
            return

        relative_lon_deg = _normalized_longitude(
            float(np.rad2deg(longitude_rad)) - self.center_longitude_deg
        )
        marker_x, marker_y = self._projection(
            relative_lon_deg + self.center_longitude_deg,
            float(np.rad2deg(latitude_rad)),
            errcheck=True,
        )
        if self._marker is not None:
            self._marker.set_data([marker_x], [marker_y])
        if self._coordinate_readout is not None:
            self._coordinate_readout.SetLabel(
                f"Lat: {np.rad2deg(latitude_rad):.3f}°  ·  "
                f"Long: {np.rad2deg(longitude_rad):.3f}°"
            )

        try:
            self._last_footprints = context.footprints(t_s, self.minimum_elevation_deg)
        except (ValueError, RuntimeError) as error:
            self._hide_dynamic_position(f"Coverage unavailable: {error}")
            return
        if self._last_footprints is None:
            self._hide_dynamic_position("Coverage unavailable")
            return
        if self._horizon_artist is not None:
            self._horizon_artist.set_segments(
                self._boundary_segments(
                    self._projection,
                    self._last_footprints.horizon,
                    self.center_longitude_deg,
                )
            )
        if self._minimum_artist is not None:
            minimum_boundary = self._last_footprints.minimum_elevation
            self._minimum_artist.set_segments(
                self._boundary_segments(
                    self._projection,
                    (
                        None
                        if minimum_boundary is not None and minimum_boundary.collapsed
                        else minimum_boundary
                    ),
                    self.center_longitude_deg,
                )
            )
            if minimum_boundary is not None and minimum_boundary.collapsed:
                point_lon = (
                    _normalized_longitude(
                        float(np.rad2deg(minimum_boundary.longitude_rad[0]))
                        - self.center_longitude_deg
                    )
                    + self.center_longitude_deg
                )
                point_x, point_y = self._projection(
                    point_lon,
                    float(np.rad2deg(minimum_boundary.latitude_rad[0])),
                )
                if self._minimum_point_artist is not None:
                    self._minimum_point_artist.set_data([point_x], [point_y])
            elif self._minimum_point_artist is not None:
                self._minimum_point_artist.set_data([], [])
        self._invalidate_canvas()

    def close(self) -> None:
        self._store_binding.close()
        self._store_context = None
        self._effective_plot_range = None
        self._last_time_s = None
        self._last_footprints = None
        self._store_track_query = None
        for panel in (
            self._settings_panel,
            self._legend_panel,
            self._coordinate_panel,
        ):
            if panel is not None:
                panel.Close()
        self._settings_panel = None
        self._legend_panel = None
        self._coordinate_panel = None
        self._coordinate_readout = None
        self._canvas = None
        self._matplotlib_panel = None
        self._panel = None
        self._figure = None
        self._axes = None
        self._track_artist_binding.clear()
        self._track_artists.clear()
        self._track_status_artist = None
        self._marker = None
        self._horizon_artist = None
        self._minimum_artist = None
        self._minimum_point_artist = None
        self._station_artists.clear()
        self._station_label_artists.clear()
        self._station_selection_artist = None
