"""Shared construction and presentation for 2D time-series data views."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import wx
from matplotlib.axes import Axes
from matplotlib.backend_bases import MouseButton, MouseEvent
from matplotlib.figure import Figure

from ..matplotlib_helpers import configure_figure_layout, create_time_series_figure
from ..oem_data_store import TierName
from ..time_unit import TimeUnit
from .data_view_base import StoreTimeSeriesView, StoreViewContext
from .plotting import TimeSeriesAxisSpec, initialize_time_series_axes
from .time_series_support import TimeSeriesWxPanelMixin


class TimeSeriesDataView(TimeSeriesWxPanelMixin, StoreTimeSeriesView):
    """Concrete shared base for store-backed 2D time-axis plots."""

    def _initialize_time_series_data_view(
        self,
        start_time_s: float,
        *,
        tiers: Sequence[TierName] = ("series",),
        on_seek: Callable[[float], None] | None = None,
    ) -> None:
        """Initialize the common store, range, and wx-panel state."""
        self._initialize_store_time_series(start_time_s, tiers=tiers)
        self._initialize_time_series_wx()
        self._on_seek = on_seek

    def _connect_time_series_seek(self) -> None:
        """Connect the shared click-to-seek handler to the owned canvas."""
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

    def _create_time_series_plot(
        self,
        context: StoreViewContext,
        *,
        rows: int,
        columns: int,
        axis_specs: Sequence[TimeSeriesAxisSpec],
        empty_key_prefix: str,
        empty_message: str = "",
        animated_cursors: bool = False,
    ) -> tuple[Figure, tuple[Axes, ...]]:
        """Create a sized figure and initialize its common axes and cursors."""
        if len(axis_specs) != rows * columns:
            raise ValueError("axis specifications must match the subplot topology")
        figure = create_time_series_figure(rows, columns)
        subplot_axes = figure.subplots(rows, columns, sharex=True)
        if isinstance(subplot_axes, Axes):
            axes = (subplot_axes,)
        else:
            axes = tuple(subplot_axes.flat)
        cursors, empty_messages = initialize_time_series_axes(
            axes,
            axis_specs,
            empty_key_prefix=empty_key_prefix,
            empty_message=empty_message,
            animated_cursors=animated_cursors,
        )
        self._figure = figure
        self._cursor_artists = cursors
        self._store_empty_artists = empty_messages
        self._time_unit_divisor_s = context.time_unit.get_divisor_s()
        self._configure_time_range(
            axes,
            (),
            cursors,
            context.coverage[0],
            self._time_unit_divisor_s,
        )
        return figure, axes

    def _prepare_time_series_figure(
        self,
        figure: Figure,
        *,
        parent: wx.Window | None,
        start_time_s: float,
        time_unit: TimeUnit,
    ) -> tuple[Axes, ...]:
        """Apply shared time-axis metadata and standalone figure layout."""
        if parent is None:
            configure_figure_layout(figure)
        axes = tuple(figure.axes)
        self._configure_time_series_axes(
            axes,
            start_time_s=start_time_s,
            time_unit=time_unit,
        )
        return axes
