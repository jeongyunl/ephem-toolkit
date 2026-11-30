"""Direction-change playback view."""

from __future__ import annotations

from collections.abc import Callable
from math import pi

import wx
from matplotlib.artist import Artist
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.text import Text

from ..oem_data_store import ColumnGroupView, StoreQuery
from ..time_range import ResolvedTimeRange
from .data_view_base import (
    StoreViewContext,
    set_store_series_y_limits,
    store_empty_label,
)
from .orbit_time_series import OrbitTimeSeriesView
from .plot_artist_bindings import StoreArtistBinding
from .plotting import (
    TimeSeriesAxisSpec,
    set_shared_x_limits,
    time_bounds_to_axis,
    update_empty_message,
    update_plot_legend,
)


class DirectionChangeView(OrbitTimeSeriesView):
    """Plot Euler-style direction angles and their rates."""

    name: str = "direction-change"
    label: str = "Direction Change"
    group: str = "motion"

    @property
    def cursor_artists(self) -> tuple[Line2D, ...]:
        return self._cursor_artists or ()

    def __init__(
        self,
        start_time_s: float,
        object_name: str,
        *,
        panel: wx.Window | None = None,
        on_seek: Callable[[float], None] | None = None,
    ) -> None:
        """Create a direction-change view anchored at an OEM start time."""
        super().__init__(start_time_s, panel=panel, on_seek=on_seek)
        self._object_name = object_name
        self._store_query: StoreQuery[tuple[ColumnGroupView, ...]] | None = None
        self._store_artists: tuple[tuple[Artist, ...], tuple[Artist, ...]] = (
            (),
            (),
        )
        self._store_artist_bindings = tuple(
            StoreArtistBinding() for _ in range(6)
        )
        self._store_empty_artists: tuple[Text, Text] | None = None

    def build_from_store(self, context: StoreViewContext) -> Figure | wx.Window:
        """Build from range-limited direction-rate columns owned by the store."""
        if self._figure is not None:
            raise RuntimeError("direction-change view has already been built")
        figure, _axes = self._create_time_series_plot(
            context,
            rows=2,
            columns=1,
            axis_specs=(
                TimeSeriesAxisSpec(
                    "direction-angle",
                    "Euler Angle (deg)",
                    "Euler-Angle Direction Change vs Time",
                ),
                TimeSeriesAxisSpec(
                    "direction-rate",
                    "Euler Angle Rate (deg/s)",
                    "Euler-Angle Rate vs Time",
                ),
            ),
            empty_key_prefix="direction-empty",
        )
        self._apply_store_context(context)
        return self._present_figure(
            figure,
            start_time_s=float(context.coverage[0]),
            display_time_unit=context.time_unit,
        )

    def update_from_store(self, context: StoreViewContext) -> None:
        """Refresh direction histories from a newer store snapshot or range."""
        if self._store_context is None:
            raise RuntimeError("direction-change view was not built from a store")
        self._apply_store_context(context)

    def _apply_store_context(
        self, context: StoreViewContext, *, rescale_y: bool = True
    ) -> None:
        self._begin_store_context_update(context)

        query = context.series("direction-rates")
        self._store_query = query
        groups = query.value
        angle_columns = ("roll_rad", "pitch_rad", "yaw_rad")
        rate_columns = (
            "roll_rate_rad_s",
            "pitch_rate_rad_s",
            "yaw_rate_rad_s",
        )
        angle_artists: list[Artist] = []
        rate_artists: list[Artist] = []
        angle_scale = 180.0 / pi
        for component, column in enumerate(angle_columns):
            angle_artists.extend(
                self._store_artist_bindings[component].sync_store_series(
                    self._figure.axes[0],
                    groups,
                    column,
                    time_origin_s=self._store_start_time_s,
                    time_divisor_s=self._time_unit_divisor_s,
                    scale_y=angle_scale,
                    edgecolor=f"C{component}",
                    label=f"{self._object_name} {column.split('_')[0]}",
                    linewidth=2,
                )
            )
        for component, column in enumerate(rate_columns):
            rate_artists.extend(
                self._store_artist_bindings[3 + component].sync_store_series(
                    self._figure.axes[1],
                    groups,
                    column,
                    time_origin_s=self._store_start_time_s,
                    time_divisor_s=self._time_unit_divisor_s,
                    scale_y=angle_scale,
                    edgecolor=f"C{component}",
                    label=f"{self._object_name} {column.split('_')[0]} rate",
                    linewidth=2,
                )
            )
        self._store_artists = (tuple(angle_artists), tuple(rate_artists))
        for axis_index, axes in enumerate(self._figure.axes):
            update_plot_legend(
                axes,
                f"direction-legend-{axis_index}",
                location="upper right",
            )
        if self._store_empty_artists is not None:
            for axis_index, artists in enumerate(self._store_artists):
                update_empty_message(
                    self._figure.axes[axis_index],
                    f"direction-empty-{axis_index}",
                    store_empty_label(
                        context,
                        not_enough_samples=context.snapshot.sample_count < 2,
                    ),
                    visible=not artists,
                )
        if rescale_y:
            set_store_series_y_limits(
                self._figure.axes[0],
                groups,
                angle_columns,
                scale_y=angle_scale,
            )
            set_store_series_y_limits(
                self._figure.axes[1],
                groups,
                rate_columns,
                scale_y=angle_scale,
            )

        limits = time_bounds_to_axis(
            context.plot_range,
            context.coverage,
            self._store_start_time_s,
            self._time_unit_divisor_s,
        )
        set_shared_x_limits(tuple(self._figure.axes), limits)
        self.update(self._last_cursor_time_s)
        self._request_store_view_redraw()



    def set_time_range(
        self, bounds: ResolvedTimeRange | None, coverage: tuple[float, float], /
    ) -> None:
        if self._store_context is None:
            raise RuntimeError("direction-change view was not built from a store")
        self._apply_store_context(
            self._store_context_for_range(bounds, coverage),
            rescale_y=False,
        )

    def close(self) -> None:
        """Release the figure and cursor artists."""
        self._close_time_series_wx()
        self._close_store_series_plot()
        self._store_query = None
        self._store_artists = ((), ())
        self._store_empty_artists = None


__all__ = ["DirectionChangeView"]
