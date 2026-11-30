"""Speed and altitude time-series playback view."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import wx
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import PathPatch
from matplotlib.text import Text

from ..oem_data_store import ColumnGroupView, StoreQuery
from ..time_range import ResolvedTimeRange
from ..time_series_plot_controller import TimeSeriesPlotElement
from .data_view_base import (
    StoreViewContext,
    store_empty_label,
)
from .orbit_time_series import OrbitTimeSeriesView
from .plot_artist_bindings import StoreArtistBinding
from .plotting import (
    MAX_DISPLAY_POINTS_PER_SEGMENT,
    TimeSeriesAxisSpec,
    set_shared_x_limits,
    time_bounds_to_axis,
    update_empty_message,
    update_plot_elements,
)


class SpeedAltitudeView(OrbitTimeSeriesView):
    """Plot speed and altitude histories with a shared time cursor."""

    animated_cursor_updates: bool = True

    name: str = "speed-altitude"
    label: str = "Speed / Altitude"
    group: str = "overview"

    @property
    def cursor_artists(self) -> tuple[Line2D, ...]:
        return self._cursor_artists or ()

    def __init__(
        self,
        start_time_s: float,
        *,
        panel: wx.Window | None = None,
        on_seek: Callable[[float], None] | None = None,
    ) -> None:
        """Create a speed/altitude view anchored at an OEM start time.

        Parameters
        ----------
        start_time_s : float
            Absolute OEM start time in TT seconds since J2000.
        """
        super().__init__(start_time_s, panel=panel, on_seek=on_seek)
        self._store_query: StoreQuery[tuple[ColumnGroupView, ...]] | None = None
        self._store_patches: tuple[
            tuple[PathPatch | Line2D, ...], tuple[PathPatch | Line2D, ...]
        ] = ((), ())
        self._speed_artist_binding = StoreArtistBinding()
        self._altitude_artist_binding = StoreArtistBinding()
        self._store_artist_bindings = (
            self._speed_artist_binding,
            self._altitude_artist_binding,
        )
        self._store_empty_artists: tuple[Text, Text] | None = None


    def build_from_store(self, context: StoreViewContext) -> Figure | wx.Window:
        """Build from a range-limited store query."""
        if self._figure is not None:
            raise RuntimeError("speed/altitude view has already been built")
        figure, _axes = self._create_time_series_plot(
            context,
            rows=2,
            columns=1,
            axis_specs=(
                TimeSeriesAxisSpec("speed-altitude-speed", "Speed (km/s)"),
                TimeSeriesAxisSpec(
                    "speed-altitude-altitude",
                    "Altitude (km)",
                ),
            ),
            empty_key_prefix="speed-altitude-empty",
            empty_message="No samples in plot range",
            animated_cursors=True,
        )
        self._apply_store_context(context, rescale_y=True)
        return self._present_figure(
            figure,
            start_time_s=float(context.coverage[0]),
            display_time_unit=context.time_unit,
        )

    def update_from_store(self, context: StoreViewContext) -> None:
        """Refresh from a newer snapshot while retaining the current figure."""
        if self._store_context is None:
            raise RuntimeError("speed/altitude view was not built from a store")
        self._apply_store_context(context, rescale_y=True)

    def _apply_store_context(
        self, context: StoreViewContext, *, rescale_y: bool
    ) -> None:
        self._begin_store_context_update(context, axis_indexes=(1,))

        query = context.series("kinematics", max_samples=MAX_DISPLAY_POINTS_PER_SEGMENT)
        self._store_query = query
        groups = query.value
        speed_segments: list[np.ndarray] = []
        altitude_segments: list[np.ndarray] = []
        for group in groups:
            for span in group.segment_bounds:
                rows = slice(span.first, span.stop)
                speed = group.pair("t", "speed_m_s", rows)
                altitude = group.pair("t", "altitude_m", rows)
                if speed.shape[0]:
                    speed_segments.append(speed)
                if altitude.shape[0]:
                    altitude_segments.append(altitude)
        speed_patches = self._speed_artist_binding.sync_pairs(
            self._figure.axes[0],
            speed_segments,
            time_origin_s=self._store_start_time_s,
            time_divisor_s=self._time_unit_divisor_s,
            scale_y=0.001,
            edgecolor="C0",
            linewidth=1.5,
        )
        altitude_patches = self._altitude_artist_binding.sync_pairs(
            self._figure.axes[1],
            altitude_segments,
            time_origin_s=self._store_start_time_s,
            time_divisor_s=self._time_unit_divisor_s,
            scale_y=0.001,
            edgecolor="C0",
            linewidth=1.5,
        )
        self._store_patches = (speed_patches, altitude_patches)
        has_samples = bool(speed_patches or altitude_patches)
        if self._store_empty_artists is not None:
            for axis_index in range(2):
                update_empty_message(
                    self._figure.axes[axis_index],
                    f"speed-altitude-empty-{axis_index}",
                    store_empty_label(context),
                    visible=not has_samples,
                )

        limits = time_bounds_to_axis(
            context.plot_range,
            context.coverage,
            self._store_start_time_s,
            self._time_unit_divisor_s,
        )
        set_shared_x_limits(tuple(self._figure.axes), limits)
        if rescale_y and query is not None:
            self._rescale_store_axes(groups)
        self._request_store_view_redraw()

    def _rescale_store_axes(self, groups: tuple[ColumnGroupView, ...]) -> None:
        if not groups or self._figure is None:
            return
        limits = []
        for axis_index, column in enumerate(("speed_m_s", "altitude_m")):
            column_index = groups[0].columns.index(column)
            lower = min(
                float(np.min(group.values[:, column_index])) for group in groups
            )
            upper = max(
                float(np.max(group.values[:, column_index])) for group in groups
            )
            lower *= 0.001
            upper *= 0.001
            padding = max((upper - lower) * 0.05, abs(upper) * 0.005, 0.001)
            limits.append(
                TimeSeriesPlotElement(
                    f"time-series-ylim-{axis_index}",
                    self._figure.axes[axis_index],
                    "ylim",
                    (lower - padding, upper + padding),
                )
            )
        update_plot_elements(self._figure, limits)

    def set_time_range(
        self, bounds: ResolvedTimeRange | None, coverage: tuple[float, float], /
    ) -> None:
        if self._store_context is None:
            raise RuntimeError("speed/altitude view was not built from a store")
        self._apply_store_context(
            self._store_context_for_range(bounds, coverage),
            rescale_y=False,
        )


    def close(self) -> None:
        """Release the figure and cursor artists."""
        self._close_time_series_wx()
        self._close_store_series_plot()
        self._store_query = None
        self._store_patches = ((), ())
        self._store_empty_artists = None


__all__ = ["SpeedAltitudeView"]
