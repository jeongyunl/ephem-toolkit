"""Provider-driven generic 2D time-series presentation view."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np
import wx
from matplotlib.axes import Axes
from matplotlib.backend_bases import MouseButton, MouseEvent
from matplotlib.figure import Figure
from matplotlib.patches import Polygon
from matplotlib.ticker import FuncFormatter

from ephem_toolkit.core import time_utils

from ..display_time import DISPLAY_TIME_ZONES, LOCAL_DISPLAY, UTC_DISPLAY
from ..matplotlib_helpers import create_time_series_figure
from ..time_range import ResolvedTimeRange
from ..time_unit import TimeUnit
from ..widgets import FloatingMatplotlibLegend, PanelCorner
from .data_view_base import RangeLifecycleSupport
from .plot_artist_bindings import StoreLineSegmentBinding
from .plotting import (
    initialize_time_series_cursor,
    set_shared_x_limits,
    time_bounds_to_axis,
    update_empty_message,
)
from .time_series_support import TimeSeriesWxPanelMixin


def _format_time_tick(
    value: float,
    _position: int,
    *,
    axis: Axes,
    origin_s: float,
    divisor_s: float,
    display_time_zone: str,
) -> str:
    intervals_s = np.diff(axis.get_xticks()) * divisor_s
    intervals_s = intervals_s[np.isfinite(intervals_s) & (intervals_s > 0.0)]
    interval_s = float(np.median(intervals_s)) if intervals_s.size else 0.0

    moment = time_utils.tt_s_to_datetime(origin_s + value * divisor_s)
    if display_time_zone == LOCAL_DISPLAY:
        moment = moment.astimezone()
    if interval_s >= 86400.0:
        format_string = "%Y-%m-%d"
    elif interval_s >= 60.0:
        format_string = "%H:%M"
    else:
        format_string = "%H:%M:%S"
    return moment.strftime(format_string)


@dataclass(frozen=True)
class TimeSeriesAxisSpec:
    """One generic time-series y-axis."""

    key: str
    ylabel: str
    title: str | None = None
    y_limits: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        key = self.key.strip()
        ylabel = self.ylabel.strip()
        if not key:
            raise ValueError("axis key must be non-empty")
        if not ylabel:
            raise ValueError("axis ylabel must be non-empty")
        if self.y_limits is not None:
            if len(self.y_limits) != 2:
                raise ValueError("y_limits must contain two bounds")
            lower, upper = (float(value) for value in self.y_limits)
            if not np.isfinite(lower) or not np.isfinite(upper):
                raise ValueError("y_limits must be finite")
            if lower >= upper:
                raise ValueError("y_limits must be ordered")
            object.__setattr__(self, "y_limits", (lower, upper))
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "ylabel", ylabel)


@dataclass(frozen=True)
class TimeSeriesLine:
    """One externally supplied time-series line."""

    label: str
    times_s: np.ndarray
    values: np.ndarray
    axis_key: str | None = None
    color: str | None = None
    linestyle: str = "-"
    linewidth: float = 1.5
    marker: str | None = None
    y_scale: float = 1.0

    def __post_init__(self) -> None:
        label = self.label.strip()
        if not label:
            raise ValueError("line label must be non-empty")
        times = np.asarray(self.times_s, dtype=float)
        values = np.asarray(self.values, dtype=float)
        if times.ndim != 1 or values.ndim != 1:
            raise ValueError("line times and values must be one-dimensional")
        if times.size != values.size:
            raise ValueError("line times and values must have equal lengths")
        if not np.isfinite(self.linewidth) or self.linewidth <= 0:
            raise ValueError("line linewidth must be finite and positive")
        if not np.isfinite(self.y_scale) or self.y_scale == 0:
            raise ValueError("line y_scale must be finite and non-zero")
        if self.axis_key is not None:
            axis_key = self.axis_key.strip()
            if not axis_key:
                raise ValueError("line axis_key must be non-empty")
            object.__setattr__(self, "axis_key", axis_key)
        object.__setattr__(self, "label", label)
        object.__setattr__(self, "times_s", times)
        object.__setattr__(self, "values", values)


@dataclass(frozen=True)
class TimeSeriesSnapshot:
    """Immutable presentation data returned by an external provider."""

    axes: tuple[TimeSeriesAxisSpec, ...]
    lines: tuple[TimeSeriesLine, ...]
    status: str | None = None
    empty_message: str = "No samples in plot range"
    highlighted_intervals_s: tuple[tuple[float, float], ...] = ()

    def __post_init__(self) -> None:
        axes = tuple(self.axes)
        lines = tuple(self.lines)
        highlighted_intervals = tuple(
            (float(start_s), float(end_s))
            for start_s, end_s in self.highlighted_intervals_s
        )
        if not axes:
            raise ValueError("time-series snapshot must contain at least one axis")
        if len({axis.key for axis in axes}) != len(axes):
            raise ValueError("time-series axis keys must be unique")
        if not all(isinstance(axis, TimeSeriesAxisSpec) for axis in axes):
            raise TypeError("snapshot axes must be TimeSeriesAxisSpec instances")
        if not all(isinstance(line, TimeSeriesLine) for line in lines):
            raise TypeError("snapshot lines must be TimeSeriesLine instances")
        unknown_keys = {
            line.axis_key
            for line in lines
            if line.axis_key is not None
            and line.axis_key not in {axis.key for axis in axes}
        }
        if unknown_keys:
            raise ValueError(
                f"snapshot lines reference unknown axis keys: {sorted(unknown_keys)!r}"
            )
        if any(
            not np.isfinite(start_s)
            or not np.isfinite(end_s)
            or start_s > end_s
            for start_s, end_s in highlighted_intervals
        ):
            raise ValueError("highlighted intervals must have finite ordered bounds")
        object.__setattr__(self, "axes", axes)
        object.__setattr__(self, "lines", lines)
        object.__setattr__(
            self,
            "highlighted_intervals_s",
            highlighted_intervals,
        )


class TimeSeriesDataProvider(Protocol):
    """External retrieval/calculation contract for GenericTimeSeriesView."""

    def snapshot(
        self,
        start_s: float,
        end_s: float,
        coverage: tuple[float, float],
    ) -> TimeSeriesSnapshot:
        """Retrieve or calculate data for the requested plot interval."""

    def status(self, time_s: float) -> str:
        """Retrieve or calculate status text for the playback cursor."""

    def close(self) -> None:
        """Release provider-owned resources."""


class GenericTimeSeriesView(
    RangeLifecycleSupport,
    TimeSeriesWxPanelMixin,
):
    """Presentation-only time-series view driven by an external provider."""

    seek_on_click = True
    animated_cursor_updates = False

    name = "generic-time-series"
    label = "Time Series"
    group = "custom"

    def __init__(
        self,
        parent: wx.Window | None = None,
        *,
        provider: TimeSeriesDataProvider,
        time_unit: TimeUnit,
        start_time_s: float,
        coverage: tuple[float, float] | None = None,
        on_seek=None,
        display_time_zone: str = UTC_DISPLAY,
        name: str = "Time Series",
        status_name: str = "Time Series status",
    ) -> None:
        if not callable(getattr(provider, "snapshot", None)):
            raise TypeError("provider must implement snapshot")
        if coverage is None:
            coverage = (float(start_time_s), float(start_time_s))
        coverage = (float(coverage[0]), float(coverage[1]))
        if coverage[0] > coverage[1]:
            raise ValueError("coverage start must not exceed coverage end")
        if not isinstance(time_unit, TimeUnit):
            raise TypeError("time_unit must be a TimeUnit")
        if display_time_zone not in DISPLAY_TIME_ZONES:
            raise ValueError("display_time_zone must be 'UTC' or 'local'")
        if not name.strip():
            raise ValueError("name must be non-empty")

        self._parent = parent
        self.provider = provider
        self._time_unit = time_unit
        self._display_time_zone = display_time_zone
        self._coverage = coverage
        self._plot_range: ResolvedTimeRange | None = None
        self._start_time_s = float(start_time_s)
        self._divisor_s = time_unit.get_divisor_s()
        self._current_time_s = float(start_time_s)
        self._on_seek = on_seek
        self.label = name
        self.name = name.lower().replace(" ", "-")
        self._status_name = status_name
        self._figure: Figure | None = None
        self._axes: tuple[Axes, ...] = ()
        self._cursor_artists = ()
        self._snapshot: TimeSeriesSnapshot | None = None
        self._line_bindings: dict[
            str,
            tuple[StoreLineSegmentBinding, ...],
        ] = {}
        self._highlight_artists: tuple[tuple[Polygon, ...], ...] = ()
        self._legend_panel: FloatingMatplotlibLegend | None = None
        self._provider_closed = False
        self._initialize_time_series_wx()
        self._initialize_range_lifecycle(None, coverage)

    def build(
        self,
        start_s: float | ResolvedTimeRange | None = None,
        end_s: float | None = None,
        coverage: tuple[float, float] | None = None,
        *,
        plot_range: ResolvedTimeRange | None = None,
    ) -> Figure | wx.Window:
        if self._figure is not None:
            raise RuntimeError("generic time-series view has already been built")
        if isinstance(start_s, ResolvedTimeRange):
            plot_range = start_s
            start_value = start_s.start_s
            end_value = start_s.end_s
        elif start_s is None:
            start_value = self._coverage[0]
            end_value = self._coverage[1]
        else:
            start_value = float(start_s)
            end_value = (
                float(end_s) if end_s is not None else float(self._coverage[1])
            )
        if coverage is not None:
            self._coverage = (
                float(coverage[0]),
                float(coverage[1]),
            )
        if plot_range is not None:
            self._plot_range = plot_range
        snapshot = self.provider.snapshot(
            start_value,
            end_value,
            self._coverage,
        )
        if not isinstance(snapshot, TimeSeriesSnapshot):
            raise TypeError("provider.snapshot must return TimeSeriesSnapshot")

        figure = create_time_series_figure(len(snapshot.axes), 1)
        subplots = figure.subplots(len(snapshot.axes), 1, sharex=True)
        if isinstance(subplots, Axes):
            axes = (subplots,)
        else:
            axes = tuple(subplots.flat)
        for axis_index, (axis, spec) in enumerate(zip(axes, snapshot.axes)):
            axis.set_ylabel(spec.ylabel)
            axis.set_xlabel("")
            axis.xaxis.set_major_formatter(
                FuncFormatter(
                    lambda value, position, target=axis: _format_time_tick(
                        value,
                        position,
                        axis=target,
                        origin_s=self._start_time_s,
                        divisor_s=self._divisor_s,
                        display_time_zone=self._display_time_zone,
                    )
                )
            )
            axis.grid(True, alpha=0.25)
            setattr(axis, "_play_oem_seek_enabled", self.seek_on_click)
            setattr(axis, "_play_oem_time_origin_s", self._start_time_s)
            setattr(axis, "_play_oem_time_divisor_s", self._divisor_s)
            if spec.y_limits is not None:
                axis.set_ylim(spec.y_limits)
            else:
                axis.set_ylim(auto=True)
            update_empty_message(
                axis,
                f"generic-time-series-empty-{axis_index}",
                snapshot.empty_message,
                visible=False,
            )

        cursor = tuple(
            initialize_time_series_cursor(axis, label="Playback")
            for axis in axes
        )
        self._figure = figure
        self._axes = axes
        self._cursor_artists = cursor
        self._snapshot = snapshot
        self._initialize_range_axes(plot_range)
        self._refresh_snapshot(snapshot)

        if self._parent is None:
            return figure
        panel = self._create_time_series_panel(
            self._parent,
            figure,
            name=f"{self.label} view",
        )
        self._create_time_series_status_panel(
            panel,
            name=f"{self._status_name}",
            initial_text=snapshot.status or "",
        )
        self._legend_panel = FloatingMatplotlibLegend(
            panel,
            name=f"{self.label} legend",
            corner=PanelCorner.BOTTOM_RIGHT,
            initially_expanded=False,
        )
        self._time_series_floating_panels.append(self._legend_panel)
        self._update_legend()
        self._connect_time_series_seek()
        self.update(self._current_time_s)
        return panel

    def _connect_time_series_seek(self) -> None:
        """Connect click-to-seek to the generic view's owned canvas."""
        if self._on_seek is not None:
            self._connect_time_series_canvas_event(
                "button_press_event",
                self._on_time_series_canvas_click,
            )

    def _on_time_series_canvas_click(self, event: MouseEvent) -> None:
        """Seek playback to the absolute time under a left-click."""
        if (
            self._on_seek is None
            or event.button != MouseButton.LEFT
            or event.inaxes is None
            or event.xdata is None
            or not getattr(event.inaxes, "_play_oem_seek_enabled", False)
        ):
            return
        origin_s = getattr(event.inaxes, "_play_oem_time_origin_s", None)
        divisor_s = getattr(event.inaxes, "_play_oem_time_divisor_s", None)
        if origin_s is None or divisor_s is None:
            return
        self._on_seek(float(origin_s + event.xdata * divisor_s))

    def _initialize_range_axes(
        self,
        plot_range: ResolvedTimeRange | None,
    ) -> None:
        if not self._axes:
            return
        self._range_axes = self._axes
        self._range_cursors = self._cursor_artists
        self._range_start_time_s = self._start_time_s
        self._range_divisor_s = self._divisor_s
        self._range_bounds = plot_range
        self._range_coverage = self._coverage
        self._range_applied = True
        self._range_changed = True
        self._range_active = plot_range is not None
        self._last_cursor_time_s = self._current_time_s
        limits = time_bounds_to_axis(
            plot_range,
            self._coverage,
            self._start_time_s,
            self._divisor_s,
        )
        set_shared_x_limits(self._axes, limits)

    def refresh(
        self,
        start_s: float | None = None,
        end_s: float | None = None,
        coverage: tuple[float, float] | None = None,
    ) -> None:
        if self._figure is None:
            raise RuntimeError("generic time-series view has not been built")
        if coverage is not None:
            self._coverage = (
                float(coverage[0]),
                float(coverage[1]),
            )
        if self._plot_range is not None:
            start_value = self._plot_range.start_s
            end_value = self._plot_range.end_s
        else:
            start_value = self._coverage[0]
            end_value = self._coverage[1]
        if start_s is not None:
            start_value = float(start_s)
        if end_s is not None:
            end_value = float(end_s)
        snapshot = self.provider.snapshot(
            start_value,
            end_value,
            self._coverage,
        )
        if not isinstance(snapshot, TimeSeriesSnapshot):
            raise TypeError("provider.snapshot must return TimeSeriesSnapshot")
        self._refresh_snapshot(snapshot)
        self.update(self._current_time_s)
        self._mark_view_content_changed()
        canvas = getattr(self, "_time_series_canvas", None)
        if canvas is not None:
            canvas.draw_idle()

    def _update_legend(self) -> None:
        if self._legend_panel is None:
            return
        handles = []
        for axis in self._axes:
            for artist in axis.lines:
                label = artist.get_label()
                if label and not label.startswith("_"):
                    handles.append(artist)
        self._legend_panel.set_handles(tuple(handles))

    def _refresh_snapshot(self, snapshot: TimeSeriesSnapshot) -> None:
        if len(snapshot.axes) != len(self._axes):
            raise ValueError(
                "provider snapshot axis count cannot change after the view is built"
            )
        self._snapshot = snapshot
        next_bindings: dict[str, tuple[StoreLineSegmentBinding, ...]] = {}
        next_highlights: list[tuple[Polygon, ...]] = []

        for axis_index, (axis, spec) in enumerate(zip(self._axes, snapshot.axes)):
            previous_highlights = (
                self._highlight_artists[axis_index]
                if axis_index < len(self._highlight_artists)
                else ()
            )
            for artist in previous_highlights:
                artist.remove()
            highlights = []
            for start_s, end_s in snapshot.highlighted_intervals_s:
                if start_s == end_s:
                    continue
                left = (start_s - self._start_time_s) / self._divisor_s
                right = (end_s - self._start_time_s) / self._divisor_s
                highlights.append(
                    axis.axvspan(
                        left,
                        right,
                        facecolor="#d6e8ff",
                        edgecolor="none",
                        alpha=0.45,
                        zorder=0,
                    )
                )
            next_highlights.append(tuple(highlights))
            axis.set_xlabel("")
            axis.set_ylabel(spec.ylabel)
            axis.grid(True, alpha=0.25)
            axis_lines = tuple(
                line
                for line in snapshot.lines
                if (line.axis_key or snapshot.axes[0].key) == spec.key
            )
            existing_bindings = tuple(
                getattr(self, "_line_bindings", {}).get(spec.key, ())
            )
            bindings: list[StoreLineSegmentBinding] = []
            for line_index, line in enumerate(axis_lines):
                if line_index < len(existing_bindings):
                    binding = existing_bindings[line_index]
                else:
                    binding = StoreLineSegmentBinding()
                binding.sync(
                    axis,
                    (
                        (
                            (line.times_s - self._start_time_s) / self._divisor_s,
                            line.values * line.y_scale,
                        ),
                    ),
                    color=line.color or f"C{line_index}",
                    linewidth=line.linewidth,
                    linestyle=line.linestyle,
                    markers=(line.marker,),
                    label=line.label,
                )
                bindings.append(binding)
            for binding in existing_bindings[len(bindings):]:
                binding.clear()
            next_bindings[spec.key] = tuple(bindings)

            if spec.y_limits is not None:
                axis.set_ylim(spec.y_limits)
            else:
                axis.relim()
                finite_values = [
                    np.asarray(line.values, dtype=float) * line.y_scale
                    for line in axis_lines
                ]
                finite_values = [
                    values[np.isfinite(values)]
                    for values in finite_values
                    if values.size
                ]
                if finite_values:
                    values = np.concatenate(finite_values)
                    if values.size:
                        lower = float(np.min(values))
                        upper = float(np.max(values))
                        if lower == upper:
                            padding = max(abs(lower) * 0.05, 0.001)
                        else:
                            padding = (upper - lower) * 0.05
                        axis.set_ylim(lower - padding, upper + padding)
                else:
                    axis.set_ylim(0.0, 1.0)

            update_empty_message(
                axis,
                f"generic-time-series-empty-{axis_index}",
                snapshot.empty_message,
                visible=not axis_lines,
            )
        self._line_bindings = next_bindings
        self._highlight_artists = tuple(next_highlights)
        self._update_legend()

    def set_time_range(
        self,
        bounds: ResolvedTimeRange | None,
        coverage: tuple[float, float],
    ) -> None:
        changed = self._apply_range_lifecycle(bounds, coverage)
        self._coverage = (
            float(coverage[0]),
            float(coverage[1]),
        )
        self._plot_range = bounds
        if changed and self._figure is not None:
            start_s = bounds.start_s if bounds is not None else coverage[0]
            end_s = bounds.end_s if bounds is not None else coverage[1]
            self.refresh(start_s=start_s, end_s=end_s, coverage=coverage)
        if self._axes:
            limits = time_bounds_to_axis(
                bounds,
                coverage,
                self._start_time_s,
                self._divisor_s,
            )
            set_shared_x_limits(self._axes, limits)
        self.update(self._current_time_s)

    def build_from_store(self, context: object) -> Figure | wx.Window:
        """Adapter for the unified app store lifecycle."""
        set_context = getattr(self.provider, "set_context", None)
        if callable(set_context):
            set_context(context)
        return self.build(
            context.plot_range,
            coverage=context.coverage,
        )

    def update_from_store(self, context: object) -> None:
        """Refresh provider context through the unified app store lifecycle."""
        set_context = getattr(self.provider, "set_context", None)
        if callable(set_context):
            set_context(context)
        self.set_time_range(context.plot_range, context.coverage)

    def set_stations(self, stations: object) -> None:
        """Forward station definitions to providers that support station selection."""
        set_stations = getattr(self.provider, "set_stations", None)
        if callable(set_stations):
            set_stations(stations)
        if self._figure is not None:
            self.refresh()

    def set_display_time_zone(self, display_time_zone: str) -> None:
        """Update x-axis tick labels when the application's display zone changes."""
        if display_time_zone not in DISPLAY_TIME_ZONES:
            raise ValueError("display_time_zone must be 'UTC' or 'local'")
        if display_time_zone == self._display_time_zone:
            return
        self._display_time_zone = display_time_zone
        canvas = getattr(self, "_time_series_canvas", None)
        if canvas is not None:
            canvas.draw_idle()

    def update(self, time_s: float) -> None:
        self._current_time_s = float(time_s)
        if not self._axes:
            return
        elapsed = (time_s - self._start_time_s) / self._divisor_s
        visible = (
            self._plot_range is not None
            and self._plot_range.start_s <= time_s <= self._plot_range.end_s
        )
        for axis, cursor in zip(self._axes, self._cursor_artists):
            cursor.set_xdata((elapsed, elapsed))
            cursor.set_visible(visible)
        status = None
        status_method = getattr(self.provider, "status", None)
        if callable(status_method):
            status = status_method(time_s)
        elif self._snapshot is not None:
            status = self._snapshot.status
        if status is not None:
            self._set_time_series_status(status)
        canvas = getattr(self, "_time_series_canvas", None)
        if canvas is not None:
            canvas.draw_idle()

    def close(self) -> None:
        for bindings in tuple(self._line_bindings.values()):
            for binding in bindings:
                binding.clear()
        self._line_bindings.clear()
        self._highlight_artists = ()
        self._close_time_series_wx()
        if hasattr(self, "_range_xlim_callbacks"):
            for axis, callback_id in getattr(self, "_range_xlim_callbacks", []):
                axis.callbacks.disconnect(callback_id)
            self._range_xlim_callbacks = []
        if self._figure is not None:
            self._figure.clear()
        self._figure = None
        self._axes = ()
        self._cursor_artists = ()
        self._legend_panel = None
        self._snapshot = None
        if not self._provider_closed:
            close_method = getattr(self.provider, "close", None)
            if callable(close_method):
                close_method()
            self._provider_closed = True
