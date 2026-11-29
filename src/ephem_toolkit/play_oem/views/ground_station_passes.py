"""Plot-range-filtered pass table and sky-oriented station view."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np
import wx
from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg
from matplotlib.figure import Figure
from matplotlib.text import Text

from .. import cursor as playback_cursor
from ..display_time import UTC_DISPLAY, format_tt
from ..ground_stations import GroundStation
from ..matplotlib_helpers import create_figure, style_axes
from ..oem_data_store import StationAccessView, StoreQuery
from ..station_access import (
    AccessInterval,
    LookAngleProfile,
    StationAccess,
)
from ..station_analysis import StationAnalysisContext, StationAnalysisSelection
from ..time_range import ResolvedTimeRange
from ..widgets.matplotlib_panel import MatplotlibWxAggPanel
from .data_view_base import (
    RangeLifecycleSupport,
    StoreStationViewSupport,
    StoreViewContext,
    store_load_status_message,
)
from .data_view_registry import DataViewSpecMixin
from .plotting import StoreLineSegmentBinding, bounded_sample_indices

_TABLE_COLUMN_WIDTHS = (190, 90, 150, 155, 155)
_TABLE_PANEL_MIN_WIDTH = sum(_TABLE_COLUMN_WIDTHS)
_SKY_PANEL_MIN_WIDTH = 320


def _can_fit_side_by_side(available_width: int, minimum_width: int) -> bool:
    return available_width >= minimum_width


def _interval_key(interval: AccessInterval) -> tuple[float, float]:
    return interval.start_s, interval.end_s


def _coverage_label(interval: AccessInterval) -> str:
    labels = []
    if interval.clipped_at_start:
        labels.append("Starts at OEM boundary")
    if interval.clipped_at_end:
        labels.append("Ends at OEM boundary")
    if interval.limited_by_gap_at_start:
        labels.append("Gap-limited start")
    if interval.limited_by_gap_at_end:
        labels.append("Gap-limited end")
    return "; ".join(labels) if labels else "Complete"


def _utc_label(time_s: float) -> str:
    """Retain the fixed-UTC formatter used by older callers and tests."""
    return format_tt(time_s, UTC_DISPLAY, fractional_second_places=0).removesuffix(
        " UTC"
    )


class GroundStationPassesView(RangeLifecycleSupport, StoreStationViewSupport):
    """Inspect cached pass details and their topocentric sky paths."""

    heading = "Ground Station Passes"

    def __init__(
        self,
        parent: wx.Window,
        cursor: playback_cursor.StoreCursor,
        stations: Sequence[GroundStation],
        object_name: str,
        *,
        oem_loaded: bool,
        on_seek: Callable[[float], None],
        on_focus_pass: Callable[[float, float], None],
        on_station_manager: Callable[[], None],
        selection_context: StationAnalysisContext | None = None,
        limit_to_range: bool = False,
        initial_range: ResolvedTimeRange | None = None,
        initial_station_id: str | None = None,
        display_time_zone: str = UTC_DISPLAY,
    ) -> None:
        self._parent = parent
        self._cursor = cursor
        self._stations = tuple(stations)
        self._object_name = object_name
        self._oem_loaded = oem_loaded
        self._on_seek = on_seek
        self._on_focus_pass = on_focus_pass
        self._on_station_manager = on_station_manager
        self._selection_context = selection_context
        self._limit_to_range = limit_to_range
        self._prepare_range = initial_range
        self._display_time_zone = display_time_zone
        self._current_time_s = cursor.t_start
        context_station_id = (
            selection_context.selection.station_id
            if selection_context is not None
            else None
        )
        requested_station_id = initial_station_id or context_station_id
        self._selected_station_id = (
            requested_station_id
            if any(station.station_id == requested_station_id for station in stations)
            else (
                None
                if requested_station_id is not None
                else (self._stations[0].station_id if self._stations else None)
            )
        )
        self._missing_initial_station = (
            requested_station_id is not None and self._selected_station_id is None
        )
        self._selected_interval_key = (
            selection_context.selection.interval_key
            if selection_context is not None
            and selection_context.selection.station_id == self._selected_station_id
            else None
        )
        self._visible_intervals: tuple[AccessInterval, ...] = ()
        self._access_results: tuple[StationAccess, ...] = ()
        self._initialize_station_store(("station-access",))
        self._store_queries: dict[str, StoreQuery[StationAccessView]] = {}
        self._initialize_range_lifecycle(initial_range)
        self._range_label_text = ""
        self._coverage_readout_text = ""
        self._status_text = ""
        self._sky_summary_text = ""
        self._panel: wx.Panel | None = None
        self._analysis_panel: wx.Panel | None = None
        self._analysis_sizer: wx.BoxSizer | None = None
        self._table_panel: wx.Panel | None = None
        self._sky_panel: wx.Panel | None = None
        self._table: wx.ListCtrl | None = None
        self._station_choice: wx.Choice | None = None
        self._range_label: wx.StaticText | None = None
        self._coverage_label: wx.StaticText | None = None
        self._status_label: wx.StaticText | None = None
        self._sky_summary: wx.StaticText | None = None
        self._focus_button: wx.Button | None = None
        self._seek_button: wx.Button | None = None
        self._figure: Figure | None = None
        self._axes: Any = None
        self._canvas: FigureCanvasWxAgg | None = None
        self._plot_panel: MatplotlibWxAggPanel | None = None
        self._playback_marker: Any = None
        self._sky_mask_binding = StoreLineSegmentBinding()
        self._sky_pass_binding = StoreLineSegmentBinding()
        self._sky_marker_binding = StoreLineSegmentBinding()
        self._sky_playback_binding = StoreLineSegmentBinding()
        self._sky_status_artist: Text | None = None
        self._refreshing_rows = False
        self._layout_orientation: int | None = None
        self._closed = False
        self._context_unsubscribe: Callable[[], None] = lambda: None
        self._prepare_access()
        if selection_context is not None:
            self._context_unsubscribe = selection_context.subscribe(
                self._on_context_selection
            )
            if self._selected_station_id != context_station_id:
                selection_context.select_station(self._selected_station_id)

    @property
    def selected_station_id(self) -> str | None:
        """Stable station identity selected in this panel."""
        return self._selected_station_id

    def build_from_store(self, context: StoreViewContext, /) -> wx.Window:
        """Build from range-bound pass queries in a stable store snapshot."""
        self._prepare_station_store_context(context)
        self._prepare_range = context.plot_range
        self._apply_range_lifecycle(context.plot_range, context.coverage)
        self._prepare_access()
        return self._build_panel()

    def update_from_store(self, context: StoreViewContext, /) -> None:
        """Refresh pass rows and sky data from a newer store snapshot."""
        self._begin_station_store_update(context, "Ground Station Passes")
        self._prepare_range = context.plot_range
        self._mark_view_content_changed()
        self._apply_range_lifecycle(context.plot_range, context.coverage)
        self._prepare_access()
        self._refresh_rows()
        self.update(self._current_time_s)

    def _build_panel(self) -> wx.Window:
        panel = wx.Panel(self._parent, wx.ID_ANY)
        self._panel = panel
        root = wx.BoxSizer(wx.VERTICAL)
        heading = wx.StaticText(
            panel, wx.ID_ANY, f"{self.heading} — {self._object_name}"
        )
        heading.SetName(f"{self.heading} heading")
        root.Add(heading, 0, wx.EXPAND | wx.ALL, 8)

        controls = wx.BoxSizer(wx.HORIZONTAL)
        controls.Add(
            wx.StaticText(panel, wx.ID_ANY, "Station"),
            0,
            wx.ALIGN_CENTER_VERTICAL | wx.RIGHT,
            6,
        )
        self._station_choice = wx.Choice(panel, wx.ID_ANY)
        self._station_choice.SetName(f"{self.heading} station")
        self._station_choice.Bind(wx.EVT_CHOICE, self._on_station_selected)
        controls.Add(self._station_choice, 1, wx.EXPAND | wx.RIGHT, 8)
        manage = wx.Button(panel, wx.ID_ANY, "Manage Ground Stations")
        manage.SetName("Manage ground stations from passes")
        manage.Bind(wx.EVT_BUTTON, lambda _event: self._on_station_manager())
        controls.Add(manage, 0)
        root.Add(controls, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        self._range_label = wx.StaticText(panel, wx.ID_ANY, "")
        self._range_label.SetName(f"{self.heading} Plot Range")
        root.Add(self._range_label, 0, wx.EXPAND | wx.ALL, 8)
        self._coverage_label = wx.StaticText(panel, wx.ID_ANY, "")
        self._coverage_label.SetName(f"{self.heading} OEM coverage")
        root.Add(self._coverage_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self._status_label = wx.StaticText(panel, wx.ID_ANY, "")
        self._status_label.SetName(f"{self.heading} status")
        root.Add(self._status_label, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self._analysis_panel = wx.Panel(panel, wx.ID_ANY)
        self._analysis_sizer = wx.BoxSizer(wx.VERTICAL)
        self._analysis_panel.SetSizer(self._analysis_sizer)
        self._table_panel = self._build_table_panel(self._analysis_panel)
        self._sky_panel = self._build_sky_panel(self._analysis_panel)
        root.Add(self._analysis_panel, 1, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        panel.SetSizer(root)
        self._refresh_station_choice()
        self._update_coverage_readout()
        self._refresh_rows()
        self._update_analysis_layout()
        panel.Bind(wx.EVT_SIZE, self._on_panel_size)
        self.update(self._current_time_s)
        return panel

    def _build_table_panel(self, parent: wx.Window) -> wx.Panel:
        panel = wx.Panel(parent, wx.ID_ANY)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._table = wx.ListCtrl(
            panel,
            wx.ID_ANY,
            style=wx.LC_REPORT | wx.LC_SINGLE_SEL | wx.LC_HRULES | wx.LC_VRULES,
        )
        self._table.SetName(f"{self.heading} table")
        self._table.InsertColumn(0, "Pass · UTC")
        self._table.InsertColumn(1, "Duration")
        self._table.InsertColumn(2, "Peak elevation")
        self._table.InsertColumn(3, "Minimum range")
        self._table.InsertColumn(4, "Coverage")
        for column, width in enumerate(_TABLE_COLUMN_WIDTHS):
            self._table.SetColumnWidth(column, panel.FromDIP(width))
        self._table.Bind(wx.EVT_LIST_ITEM_SELECTED, self._on_interval_selected)
        sizer.Add(self._table, 1, wx.EXPAND | wx.ALL, 2)
        actions = wx.BoxSizer(wx.HORIZONTAL)
        self._focus_button = wx.Button(panel, wx.ID_ANY, "Focus pass")
        self._focus_button.SetName("Focus selected pass")
        self._focus_button.Bind(
            wx.EVT_BUTTON, lambda _event: self._focus_selected_pass()
        )
        self._focus_button.Enable(False)
        self._seek_button = wx.Button(panel, wx.ID_ANY, "Seek to peak")
        self._seek_button.SetName("Seek playback to selected pass peak")
        self._seek_button.Bind(wx.EVT_BUTTON, lambda _event: self._seek_to_peak())
        self._seek_button.Enable(False)
        actions.Add(self._focus_button, 0, wx.RIGHT, 6)
        actions.Add(self._seek_button, 0)
        sizer.Add(actions, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 2)
        panel.SetSizer(sizer)
        panel.SetMinSize(panel.FromDIP(wx.Size(64, 64)))
        return panel

    def _build_sky_panel(self, parent: wx.Window) -> wx.Panel:
        panel = wx.Panel(parent, wx.ID_ANY)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self._figure = create_figure((5.0, 4.5), constrained_layout=False)
        self._axes = self._figure.add_subplot(111, projection="polar")
        plot_panel = MatplotlibWxAggPanel(
            panel,
            self._figure,
            preserve_aspect_ratio=True,
        )
        self._plot_panel = plot_panel
        self._canvas = plot_panel.canvas
        self._sky_summary = wx.StaticText(panel, wx.ID_ANY, "")
        self._sky_summary.SetName("Selected pass sky plot summary")
        self._sky_summary.Wrap(panel.FromDIP(420))
        sizer.Add(plot_panel, 1, wx.EXPAND)
        sizer.Add(self._sky_summary, 0, wx.EXPAND | wx.ALL, 6)
        panel.SetSizer(sizer)
        panel.SetMinSize(panel.FromDIP(wx.Size(64, 64)))
        panel.Bind(wx.EVT_SIZE, self._on_sky_panel_size)
        return panel

    def _on_panel_size(self, event: wx.SizeEvent) -> None:
        event.Skip()
        if not self._closed:
            wx.CallAfter(self._update_analysis_layout)

    def _on_sky_panel_size(self, event: wx.SizeEvent) -> None:
        event.Skip()
        if not self._closed:
            wx.CallAfter(self._wrap_sky_summary)

    def _wrap_sky_summary(self) -> None:
        if self._closed or self._sky_summary is None or self._sky_panel is None:
            return
        width = self._sky_panel.GetClientSize().width - self._sky_panel.FromDIP(12)
        if width > 0:
            self._sky_summary.Wrap(width)

    def _update_analysis_layout(self) -> None:
        if self._closed or (
            self._analysis_panel is None
            or self._analysis_sizer is None
            or self._table_panel is None
            or self._sky_panel is None
        ):
            return
        minimum_width = self._analysis_panel.FromDIP(
            wx.Size(_TABLE_PANEL_MIN_WIDTH + _SKY_PANEL_MIN_WIDTH + 12, 1)
        ).width
        orientation = (
            wx.HORIZONTAL
            if _can_fit_side_by_side(
                self._analysis_panel.GetClientSize().width, minimum_width
            )
            else wx.VERTICAL
        )
        if orientation == self._layout_orientation:
            self._wrap_sky_summary()
            return
        self._layout_orientation = orientation
        self._analysis_sizer.Clear(False)
        self._analysis_sizer.SetOrientation(orientation)
        if orientation == wx.HORIZONTAL:
            self._analysis_sizer.Add(self._table_panel, 3, wx.EXPAND | wx.ALL, 2)
            self._analysis_sizer.Add(self._sky_panel, 2, wx.EXPAND | wx.ALL, 2)
        else:
            self._analysis_sizer.Add(self._table_panel, 1, wx.EXPAND | wx.ALL, 2)
            self._analysis_sizer.Add(self._sky_panel, 2, wx.EXPAND | wx.ALL, 2)
        self._analysis_panel.Layout()
        self._wrap_sky_summary()

    def _prepare_access(self) -> None:
        changed = self._station_access_binding.prepare(
            self._station_store_context,
            stations=self._stations,
            oem_loaded=self._oem_loaded,
            extra_key=(self._limit_to_range, self._prepare_range),
            empty_range=(
                self._limit_to_range and self._prepare_range is None
            ),
        )
        if not changed:
            return
        if self._station_store_context is None:
            self._store_queries = {}
            self._access_results = (
                tuple(
                    StationAccess(station, ())
                    for station in self._stations
                )
                if self._oem_loaded
                else ()
            )
            return
        self._store_queries = dict(self._station_access_binding.queries)
        self._access_results = tuple(
            self._station_access_binding.results[station.station_id]
            for station in self._stations
        )

    def _refresh_station_choice(self) -> None:
        if self._station_choice is None:
            return
        self._station_choice.Clear()
        selected_index = wx.NOT_FOUND
        for index, station in enumerate(self._stations):
            self._station_choice.Append(station.name)
            if station.station_id == self._selected_station_id:
                selected_index = index
        self._station_choice.SetSelection(selected_index)

    def _selected_station(self) -> GroundStation | None:
        return next(
            (
                station
                for station in self._stations
                if station.station_id == self._selected_station_id
            ),
            None,
        )

    def _result_for(self, station_id: str) -> StationAccess | None:
        return next(
            (
                result
                for result in self._access_results
                if result.station.station_id == station_id
            ),
            None,
        )

    def _selected_interval(self) -> AccessInterval | None:
        if self._selected_interval_key is None:
            return None
        return next(
            (
                interval
                for interval in self._visible_intervals
                if _interval_key(interval) == self._selected_interval_key
            ),
            None,
        )

    def _refresh_rows(self) -> None:
        station = self._selected_station()
        result = self._result_for(station.station_id) if station is not None else None
        intervals = result.intervals if result is not None else ()
        if self._range_applied:
            bounds = self._range_bounds
            visible = (
                ()
                if bounds is None
                else tuple(
                    interval
                    for interval in intervals
                    if interval.start_s <= bounds.end_s
                    and interval.end_s >= bounds.start_s
                )
            )
        else:
            visible = tuple(intervals)
        previous_key = self._selected_interval_key
        self._visible_intervals = visible
        if not any(_interval_key(item) == previous_key for item in visible):
            active = next(
                (
                    item
                    for item in visible
                    if item.start_s <= self._current_time_s <= item.end_s
                ),
                None,
            )
            upcoming = next(
                (item for item in visible if item.start_s >= self._current_time_s),
                None,
            )
            selected = active or upcoming or (visible[0] if visible else None)
            self._selected_interval_key = (
                _interval_key(selected) if selected is not None else None
            )
        self._update_range_label()
        self._update_status(station, result)
        self._render_rows()
        self._draw_sky_plot()

    def _update_range_label(self) -> None:
        bounds = self._range_bounds
        if not self._range_applied:
            bounds = ResolvedTimeRange(self._cursor.t_start, self._cursor.t_end)
        if bounds is None:
            label = "Plot Range: no effective range overlaps OEM coverage"
        else:
            label = (
                f"Plot Range: {self._time_label(bounds.start_s)} – "
                f"{self._time_label(bounds.end_s)}"
            )
        self._range_label_text = label
        if self._range_label is not None:
            self._range_label.SetLabel(label)

    def _update_coverage_readout(self) -> None:
        if not self._oem_loaded or self._station_store_context is None:
            label = "OEM coverage: unavailable"
        else:
            label = (
                f"OEM coverage: {self._time_label(self._cursor.t_start)} – "
                f"{self._time_label(self._cursor.t_end)}"
            )
        self._coverage_readout_text = label
        if self._coverage_label is not None:
            self._coverage_label.SetLabel(label)

    def _update_status(
        self, station: GroundStation | None, result: StationAccess | None
    ) -> None:
        load_status = store_load_status_message(self._station_store_context)
        if station is None:
            if self._stations:
                message = (
                    "The requested station is no longer configured. "
                    "Select another station to inspect passes."
                    if self._missing_initial_station
                    else "Select a ground station to inspect passes."
                )
            else:
                message = (
                    "No ground stations are configured. "
                    "Add a station to inspect passes."
                )
        elif not self._oem_loaded or self._station_store_context is None:
            message = "Load an Earth-centered OEM to inspect station passes."
        elif load_status is not None:
            message = load_status
        elif result is None:
            message = "Pass history is unavailable."
        elif result.limitation:
            message = result.limitation
        elif (
            query := self._store_queries.get(station.station_id)
        ) is not None and not query.coverage.complete:
            message = (
                "Pass history is partially available."
                if result.intervals
                else "Pass history is loading."
            )
        elif not result.intervals:
            message = "No access intervals in OEM coverage meet this station's mask."
        elif self._range_applied and self._range_bounds is None:
            message = "The current Plot Range does not overlap OEM coverage."
        elif not self._visible_intervals:
            message = (
                "No access intervals overlap the current Plot Range. "
                "Widen the shared Plot Range to see more passes."
            )
        else:
            count = len(self._visible_intervals)
            message = (
                f"{count} access interval{'s' if count != 1 else ''} in Plot Range."
            )
        self._status_text = message
        if self._status_label is not None:
            self._status_label.SetLabel(message)

    def _render_rows(self) -> None:
        table = self._table
        if table is None:
            self._update_actions()
            return
        self._refreshing_rows = True
        try:
            table.DeleteAllItems()
            for row, interval in enumerate(self._visible_intervals):
                values = self._row_values(interval)
                item = table.InsertItem(row, values[0])
                for column, value in enumerate(values[1:], start=1):
                    table.SetItem(item, column, value)
                if _interval_key(interval) == self._selected_interval_key:
                    table.SetItemState(
                        item, wx.LIST_STATE_SELECTED, wx.LIST_STATE_SELECTED
                    )
                    table.EnsureVisible(item)
        finally:
            self._refreshing_rows = False
        self._update_actions()

    def _row_values(self, interval: AccessInterval) -> tuple[str, ...]:
        uncertain_boundary = (
            interval.clipped_at_start
            or interval.clipped_at_end
            or interval.limited_by_gap_at_start
            or interval.limited_by_gap_at_end
        )
        duration = (
            ""
            if uncertain_boundary
            else f"{(interval.end_s - interval.start_s) / 60.0:.1f} min"
        )
        return (
            (
                f"{self._time_label(interval.start_s)} – "
                f"{self._time_label(interval.end_s)}"
            ),
            duration,
            f"{interval.peak_elevation_deg:.1f}° at "
            f"{self._time_label(interval.peak_time_s)}",
            f"{interval.minimum_range_km:.1f} km at "
            f"{self._time_label(interval.minimum_range_time_s)}",
            _coverage_label(interval),
        )

    def _update_actions(self) -> None:
        interval = self._selected_interval()
        if self._focus_button is not None:
            self._focus_button.Enable(
                interval is not None
                and math.isfinite(interval.start_s)
                and math.isfinite(interval.end_s)
            )
        if self._seek_button is not None:
            self._seek_button.Enable(
                interval is not None and math.isfinite(interval.peak_time_s)
            )

    def _on_station_selected(self, _event: wx.CommandEvent) -> None:
        if self._station_choice is None:
            return
        index = self._station_choice.GetSelection()
        if 0 <= index < len(self._stations):
            self.select_station_by_id(self._stations[index].station_id)

    def select_station_by_id(self, station_id: str) -> None:
        if not any(station.station_id == station_id for station in self._stations):
            return
        self._selected_station_id = station_id
        if self._station_choice is not None:
            index = next(
                i
                for i, item in enumerate(self._stations)
                if item.station_id == station_id
            )
            self._station_choice.SetSelection(index)
        self._missing_initial_station = False
        self._selected_interval_key = None
        if self._selection_context is not None:
            self._selection_context.select_station(station_id)
        self._refresh_rows()

    def _on_interval_selected(self, event: wx.ListEvent) -> None:
        if self._refreshing_rows:
            return
        row = event.GetIndex()
        if 0 <= row < len(self._visible_intervals):
            self._selected_interval_key = _interval_key(self._visible_intervals[row])
            if self._selection_context is not None:
                self._selection_context.select_interval(self._selected_interval_key)
            self._draw_sky_plot()
            self._update_actions()

    def _on_context_selection(self, selection: StationAnalysisSelection) -> None:
        station_id = selection.station_id
        if station_id is not None and not any(
            station.station_id == station_id for station in self._stations
        ):
            return
        if (
            station_id == self._selected_station_id
            and selection.interval_key == self._selected_interval_key
        ):
            return
        station_changed = station_id != self._selected_station_id
        self._selected_station_id = station_id
        self._selected_interval_key = selection.interval_key
        if station_changed:
            self._missing_initial_station = False
            self._refresh_station_choice()
        self._refresh_rows()

    def _focus_selected_pass(self) -> None:
        interval = self._selected_interval()
        if interval is not None:
            self._on_focus_pass(interval.start_s, interval.end_s)

    def _seek_to_peak(self) -> None:
        interval = self._selected_interval()
        if interval is not None and math.isfinite(interval.peak_time_s):
            self._on_seek(interval.peak_time_s)

    def _interval_endpoint_look_angle(
        self, interval: AccessInterval, *, at_start: bool
    ) -> tuple[float, float] | None:
        if at_start:
            azimuth = interval.start_azimuth_deg
            elevation = interval.start_elevation_deg
            limited = interval.clipped_at_start or interval.limited_by_gap_at_start
        else:
            azimuth = interval.end_azimuth_deg
            elevation = interval.end_elevation_deg
            limited = interval.clipped_at_end or interval.limited_by_gap_at_end
        if azimuth is None or elevation is None:
            return None
        station = self._selected_station()
        if station is not None and not limited:
            elevation = max(station.minimum_elevation_deg, elevation)
        return azimuth, elevation

    def _profile_points(
        self, profile: LookAngleProfile, interval: AccessInterval
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        station = self._selected_station()
        if station is None or profile.times_s.size == 0:
            empty = np.asarray([], dtype=float)
            return empty, empty, empty
        if self._station_store_context is not None:
            first = int(np.searchsorted(profile.times_s, interval.start_s, side="left"))
            stop = int(np.searchsorted(profile.times_s, interval.end_s, side="right"))
            indices = (
                first + bounded_sample_indices(stop - first)
                if first < stop
                else np.asarray([], dtype=np.intp)
            )
            samples = zip(
                profile.times_s[indices],
                profile.azimuths_deg[indices],
                profile.elevations_deg[indices],
            )
        else:
            samples = (
                (time_s, azimuth, elevation)
                for time_s, azimuth, elevation in zip(
                    profile.times_s, profile.azimuths_deg, profile.elevations_deg
                )
                if interval.start_s <= time_s <= interval.end_s
            )
        points = {
            float(time_s): (float(azimuth), float(elevation))
            for time_s, azimuth, elevation in samples
        }
        if profile.times_s[0] <= interval.start_s <= profile.times_s[-1]:
            look_angle = self._interval_endpoint_look_angle(interval, at_start=True)
            if look_angle is not None:
                points[interval.start_s] = look_angle
        if profile.times_s[0] <= interval.end_s <= profile.times_s[-1]:
            look_angle = self._interval_endpoint_look_angle(interval, at_start=False)
            if look_angle is not None:
                points[interval.end_s] = look_angle
        times = np.asarray(sorted(points), dtype=float)
        azimuths = np.asarray([points[t][0] for t in times], dtype=float)
        elevations = np.asarray([points[t][1] for t in times], dtype=float)
        return times, azimuths, elevations

    def _look_angle_at(
        self, result: StationAccess, interval: AccessInterval, time_s: float
    ) -> tuple[float, float] | None:
        if abs(time_s - interval.start_s) < 1e-9:
            look_angle = self._interval_endpoint_look_angle(interval, at_start=True)
            if look_angle is not None:
                return look_angle
        if abs(time_s - interval.end_s) < 1e-9:
            look_angle = self._interval_endpoint_look_angle(interval, at_start=False)
            if look_angle is not None:
                return look_angle
        for profile in result.look_angle_profiles:
            times = profile.times_s
            if times.size == 0 or not times[0] <= time_s <= times[-1]:
                continue
            right = int(np.searchsorted(times, time_s, side="left"))
            if right < times.size and times[right] == time_s:
                left = right
            else:
                left = right - 1
            if not 0 <= left < times.size or not 0 <= right < times.size:
                continue
            if not (
                np.isfinite(profile.azimuths_deg[[left, right]]).all()
                and np.isfinite(profile.elevations_deg[[left, right]]).all()
            ):
                return None
            if left == right:
                return (
                    float(profile.azimuths_deg[left]),
                    float(profile.elevations_deg[left]),
                )
            azimuth_pair = np.unwrap(np.deg2rad(profile.azimuths_deg[[left, right]]))
            fraction = (time_s - times[left]) / (times[right] - times[left])
            azimuth = np.rad2deg(
                azimuth_pair[0] + fraction * (azimuth_pair[1] - azimuth_pair[0])
            )
            elevation = float(
                np.interp(
                    time_s,
                    times[[left, right]],
                    profile.elevations_deg[[left, right]],
                )
            )
            return float(azimuth % 360.0), elevation
        return None

    def _draw_sky_plot(self) -> None:
        axes = self._axes
        figure = self._figure
        if axes is None or figure is None:
            return
        axes.set_theta_zero_location("N")
        axes.set_theta_direction(-1)
        axes.set_ylim(0.0, 90.0)
        axes.set_yticks((0.0, 30.0, 60.0, 90.0))
        axes.set_yticklabels(("90°", "60°", "30°", "0°"))
        axes.set_thetagrids((0, 90, 180, 270), ("N", "E", "S", "W"))
        axes.grid(True, alpha=0.45)
        status_text_kwargs: dict[str, Any] = {
            "ha": "center",
            "va": "center",
            "transform": axes.transAxes,
        }
        status_text: str | None = None
        station = self._selected_station()
        result = self._result_for(station.station_id) if station is not None else None
        interval = self._selected_interval()
        if station is not None:
            mask_radius = 90.0 - station.minimum_elevation_deg
            theta = np.linspace(0.0, 2.0 * np.pi, 361)
            self._sky_mask_binding.sync(
                axes,
                ((theta, np.full_like(theta, mask_radius)),),
                color="#c74343",
                linewidth=1.4,
                linestyle="--",
                label=f"{station.minimum_elevation_deg}° mask",
            )
            axes.set_title(f"{station.name} sky view")
        else:
            self._sky_mask_binding.sync(axes, ())
        self._playback_marker = None
        pass_segments: list[tuple[np.ndarray, np.ndarray]] = []
        pass_labels: list[str | None] = []
        marker_segments: list[tuple[np.ndarray, np.ndarray]] = []
        marker_markers: list[str | None] = []
        marker_styles: list[tuple[str, str]] = []
        if interval is not None and result is not None and station is not None:
            plotted = False
            for profile in result.look_angle_profiles:
                if (
                    profile.times_s.size == 0
                    or profile.times_s[-1] < interval.start_s
                    or profile.times_s[0] > interval.end_s
                ):
                    continue
                times, azimuths, elevations = self._profile_points(profile, interval)
                valid = (
                    np.isfinite(times)
                    & np.isfinite(azimuths)
                    & np.isfinite(elevations)
                    & (elevations >= station.minimum_elevation_deg - 1e-8)
                )
                indices = np.flatnonzero(valid)
                for run in np.split(indices, np.flatnonzero(np.diff(indices) > 1) + 1):
                    if not run.size:
                        continue
                    unwrapped_azimuth = np.unwrap(np.deg2rad(azimuths[run]))
                    pass_segments.append(
                        (
                            unwrapped_azimuth,
                            90.0 - elevations[run],
                        )
                    )
                    pass_labels.append(
                        "Selected pass" if not plotted else "_nolegend_"
                    )
                    plotted = True
            for time_s, marker, label, color in (
                (
                    interval.start_s,
                    "^",
                    "Pass start",
                    "#167d5a",
                ),
                (
                    interval.peak_time_s,
                    "*",
                    "Peak elevation",
                    "#d18a18",
                ),
                (
                    interval.end_s,
                    "v",
                    "Pass end",
                    "#a54444",
                ),
            ):
                look_angle = self._look_angle_at(result, interval, time_s)
                if look_angle is None or not np.isfinite(look_angle).all():
                    continue
                if look_angle[1] < station.minimum_elevation_deg - 1e-8:
                    continue
                marker_segments.append(
                    (
                        np.asarray([np.deg2rad(look_angle[0])], dtype=float),
                        np.asarray([90.0 - look_angle[1]], dtype=float),
                    )
                )
                marker_markers.append(marker)
                marker_styles.append((color, label))
            if not plotted:
                status_text = "Selected pass sky path unavailable"
        elif station is None:
            status_text = "Add or select a ground station to inspect passes."
        elif not self._oem_loaded:
            status_text = "Load an Earth-centered OEM to view the sky plot."
        elif result is not None and result.limitation:
            status_text = result.limitation
        elif interval is None:
            status_text = "Select a pass to view its sky path."

        self._sky_pass_binding.sync(
            axes,
            pass_segments,
            color="#247a9b",
            linewidth=2.0,
            markers=tuple(None for _ in pass_segments),
            label=None,
        )
        for artist, label in zip(
            self._sky_pass_binding.artists,
            pass_labels,
        ):
            artist.set_label(label or "_nolegend_")

        self._sky_marker_binding.sync(
            axes,
            marker_segments,
            color="#247a9b",
            linewidth=1.0,
            markers=tuple(marker_markers),
            linestyle="None",
            label=None,
        )
        for artist, (marker, style) in zip(
            self._sky_marker_binding.artists,
            zip(marker_markers, marker_styles),
        ):
            color, label = style
            artist.set_marker(marker)
            artist.set_markersize(9)
            artist.set_color(color)
            artist.set_label(label)

        if status_text is None:
            if self._sky_status_artist is not None:
                self._sky_status_artist.set_visible(False)
        elif self._sky_status_artist is None:
            self._sky_status_artist = axes.text(
                0.5,
                0.5,
                status_text,
                **status_text_kwargs,
            )
        else:
            self._sky_status_artist.set_text(status_text)
            self._sky_status_artist.set_visible(True)

        legend = axes.get_legend()
        if legend is not None:
            legend.remove()
        bottom_margin = 0.08
        if axes.get_legend_handles_labels()[0]:
            legend = axes.legend(
                loc="upper center",
                bbox_to_anchor=(0.5, -0.04),
                ncol=2,
                fontsize="small",
            )
            legend.set_in_layout(False)
            bottom_margin = 0.28
        style_axes(axes)
        figure.subplots_adjust(
            left=0.08,
            right=0.92,
            bottom=bottom_margin,
            top=0.92,
        )
        self._update_playback_marker()

    def _update_playback_marker(self) -> None:
        interval = self._selected_interval()
        result = (
            self._result_for(self._selected_station_id)
            if self._selected_station_id is not None
            else None
        )
        station = self._selected_station()
        playback_segment: tuple[np.ndarray, np.ndarray] | None = None
        status = "No pass selected."
        if interval is not None and result is not None and station is not None:
            status = (
                f"{station.name} · {self._time_label(interval.start_s)} – "
                f"{self._time_label(interval.end_s)} · mask "
                f"{station.minimum_elevation_deg}° · peak "
                f"{interval.peak_elevation_deg:.1f}° at "
                f"{self._time_label(interval.peak_time_s)}"
            )
            if interval.start_s <= self._current_time_s <= interval.end_s:
                look_angle = self._look_angle_at(result, interval, self._current_time_s)
                if (
                    look_angle is not None
                    and look_angle[1] >= station.minimum_elevation_deg
                ):
                    status += " · Playhead within selected pass."
                    playback_segment = (
                        np.asarray([np.deg2rad(look_angle[0])], dtype=float),
                        np.asarray([90.0 - look_angle[1]], dtype=float),
                    )
                else:
                    status += " · Playhead look angle unavailable."
            else:
                status += " · Playhead outside selected pass."
        if self._axes is not None:
            if playback_segment is None:
                artists = self._sky_playback_binding.sync(
                    self._axes,
                    (
                        (
                            np.asarray([], dtype=float),
                            np.asarray([], dtype=float),
                        ),
                    ),
                    color="#e74d69",
                    linewidth=1.0,
                    markers=("o",),
                    linestyle="None",
                    zorder=8,
                    label="Playback time",
                )
                self._playback_marker = artists[0] if artists else None
                if self._playback_marker is not None:
                    self._playback_marker.set_markersize(8)
                    self._playback_marker.set_markerfacecolor("#e74d69")
                    self._playback_marker.set_markeredgecolor("white")
            else:
                artists = self._sky_playback_binding.sync(
                    self._axes,
                    (playback_segment,),
                    color="#e74d69",
                    linewidth=1.0,
                    markers=("o",),
                    linestyle="None",
                    zorder=8,
                    label="Playback time",
                )
                self._playback_marker = artists[0] if artists else None
                if self._playback_marker is not None:
                    self._playback_marker.set_markersize(8)
                    self._playback_marker.set_markerfacecolor("#e74d69")
                    self._playback_marker.set_markeredgecolor("white")
        if self._sky_summary is not None:
            self._sky_summary_text = status
            self._sky_summary.SetLabel(status)
        else:
            self._sky_summary_text = status
        if self._canvas is not None:
            self._canvas.draw_idle()

    def update(self, t_s: float, /) -> None:
        self._current_time_s = t_s
        self._update_playback_marker()

    def set_display_time_zone(self, display_time_zone: str) -> None:
        self._display_time_zone = display_time_zone
        self._update_coverage_readout()
        self._refresh_rows()
        self._update_playback_marker()

    def _time_label(self, time_s: float) -> str:
        return format_tt(time_s, self._display_time_zone, fractional_second_places=0)

    def set_time_range(
        self, bounds: ResolvedTimeRange | None, coverage: tuple[float, float], /
    ) -> None:
        if not self._apply_range_lifecycle(bounds, coverage):
            return
        if self._station_store_context is not None:
            self._station_store_context = self._station_store_context_for_range(
                bounds, coverage
            )
        if self._limit_to_range and bounds != self._prepare_range:
            self._prepare_range = bounds
            self._prepare_access()
        self._refresh_rows()

    def set_stations(self, stations: Sequence[GroundStation]) -> None:
        """Refresh station definitions while retaining the selected ID when possible."""
        selected = self._selected_station_id
        self._stations = tuple(stations)
        selection_retained = any(
            station.station_id == selected for station in self._stations
        )
        self._selected_station_id = (
            selected
            if selection_retained
            else (self._stations[0].station_id if self._stations else None)
        )
        self._missing_initial_station = False
        self._prepare_access()
        self._refresh_station_choice()
        self._refresh_rows()
        self._selected_interval_key = None

    def set_oem(
        self,
        cursor: playback_cursor.StoreCursor,
        object_name: str,
        *,
        oem_loaded: bool,
    ) -> None:
        """Refresh pass data after an OEM is replaced."""
        self._close_station_store()
        self._store_queries.clear()
        self._cursor = cursor
        self._object_name = object_name
        self._oem_loaded = oem_loaded
        self._current_time_s = cursor.t_start
        self._initialize_range_lifecycle()
        self._selected_interval_key = None
        self._prepare_access()
        self._update_coverage_readout()
        self._refresh_rows()

    def close(self) -> None:
        self._closed = True
        self._context_unsubscribe()
        self._context_unsubscribe = lambda: None
        self._close_station_store()
        self._store_queries.clear()
        self._sky_mask_binding.clear()
        self._sky_pass_binding.clear()
        self._sky_marker_binding.clear()
        self._sky_playback_binding.clear()
        self._sky_status_artist = None
        self._canvas = None
        self._figure = None
        self._plot_panel = None
        self._axes = None
        self._panel = None


class GroundStationPassListView(DataViewSpecMixin, GroundStationPassesView):
    """Show the pass table without embedding its linked Sky DataView."""

    name = "pass-list"
    label = "Pass List"
    group = "pass-study"
    heading = "Pass List"

    def _update_analysis_layout(self) -> None:
        if self._closed:
            return
        if self._analysis_panel is None or self._analysis_sizer is None:
            return
        if self._table_panel is None or self._sky_panel is None:
            return
        self._sky_panel.Hide()
        self._table_panel.Show()
        self._analysis_sizer.Clear(False)
        self._analysis_sizer.SetOrientation(wx.VERTICAL)
        self._analysis_sizer.Add(self._table_panel, 1, wx.EXPAND | wx.ALL, 2)
        self._analysis_panel.Layout()

    def _draw_sky_plot(self) -> None:
        return


class GroundStationSkyView(DataViewSpecMixin, GroundStationPassesView):
    """Show the selected-pass polar plot without embedding its list."""

    name = "sky-view"
    label = "Sky DataView"
    group = "pass-study"
    heading = "Sky DataView"

    def _update_analysis_layout(self) -> None:
        if self._closed:
            return
        if self._analysis_panel is None or self._analysis_sizer is None:
            return
        if self._sky_panel is None or self._table_panel is None:
            return
        self._table_panel.Hide()
        self._sky_panel.Show()
        self._analysis_sizer.Clear(False)
        self._analysis_sizer.SetOrientation(wx.VERTICAL)
        self._analysis_sizer.Add(self._sky_panel, 1, wx.EXPAND | wx.ALL, 2)
        self._analysis_panel.Layout()
