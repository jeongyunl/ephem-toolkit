"""Geocentric-distance playback view."""

from __future__ import annotations

from collections.abc import Callable

import wx
from matplotlib.artist import Artist
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.text import Text

from ..oem_data_store import SeriesGroups, StoreQuery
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


class GeocentricDistanceView(OrbitTimeSeriesView):
    """Plot geocentric distance and sample-to-sample distance deltas."""

    name: str = "distance"
    label: str = "Geocentric Distance"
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
        """Create a geocentric-distance view anchored at an OEM start time."""
        super().__init__(start_time_s, panel=panel, on_seek=on_seek)
        self._object_name = object_name
        self._store_query: StoreQuery[SeriesGroups] | None = None
        self._store_artists: tuple[tuple[Artist, ...], tuple[Artist, ...]] = (
            (),
            (),
        )
        self._distance_artist_binding = StoreArtistBinding()
        self._delta_artist_binding = StoreArtistBinding()
        self._store_artist_bindings = (
            self._distance_artist_binding,
            self._delta_artist_binding,
        )
        self._store_empty_artists: tuple[Text, Text] | None = None

    def build_from_store(self, context: StoreViewContext) -> Figure | wx.Window:
        """Build from range-limited distance columns owned by the data store."""
        if self._figure is not None:
            raise RuntimeError("geocentric-distance view has already been built")
        figure, _axes = self._create_time_series_plot(
            context,
            rows=2,
            columns=1,
            axis_specs=(
                TimeSeriesAxisSpec(
                    "distance-history",
                    "Geocentric Distance (km)",
                    "Geocentric Distance vs Time",
                ),
                TimeSeriesAxisSpec(
                    "distance-delta",
                    "Geocentric Distance Delta (km)",
                    "Geocentric Distance Delta vs Time",
                ),
            ),
            empty_key_prefix="distance-empty",
        )
        self._apply_store_context(context)
        return self._present_figure(
            figure,
            start_time_s=float(context.coverage[0]),
            display_time_unit=context.time_unit,
        )

    def update_from_store(self, context: StoreViewContext) -> None:
        """Refresh distance histories from a newer store snapshot or range."""
        if self._store_context is None:
            raise RuntimeError("geocentric-distance view was not built from a store")
        self._apply_store_context(context)

    def _apply_store_context(
        self, context: StoreViewContext, *, rescale_y: bool = True
    ) -> None:
        self._begin_store_context_update(context)

        query = context.series_groups(("kinematics", "distance-delta"))
        self._store_query = query
        kinematics = query.value["kinematics"]
        distance_deltas = query.value["distance-delta"]
        distance_artists = self._distance_artist_binding.sync_store_series(
            self._figure.axes[0],
            kinematics,
            "distance_m",
            time_origin_s=self._store_start_time_s,
            time_divisor_s=self._time_unit_divisor_s,
            scale_y=0.001,
            edgecolor="C0",
            label=self._object_name,
            linewidth=2,
        )
        delta_artists = self._delta_artist_binding.sync_store_series(
            self._figure.axes[1],
            distance_deltas,
            "delta_distance_m",
            time_origin_s=self._store_start_time_s,
            time_divisor_s=self._time_unit_divisor_s,
            scale_y=0.001,
            edgecolor="C0",
            label=f"{self._object_name} delta",
            linewidth=2,
        )
        self._store_artists = (distance_artists, delta_artists)
        update_plot_legend(
            self._figure.axes[0],
            "distance-legend-0",
            location="upper right",
        )
        update_plot_legend(
            self._figure.axes[1],
            "distance-legend-1",
            location="upper right",
        )
        if distance_artists:
            if rescale_y:
                set_store_series_y_limits(
                    self._figure.axes[0],
                    kinematics,
                    ("distance_m",),
                    scale_y=0.001,
                )
        if delta_artists:
            if rescale_y:
                set_store_series_y_limits(
                    self._figure.axes[1],
                    distance_deltas,
                    ("delta_distance_m",),
                    scale_y=0.001,
                )
        if self._store_empty_artists is not None:
            for index, artists in enumerate(self._store_artists):
                update_empty_message(
                    self._figure.axes[index],
                    f"distance-empty-{index}",
                    store_empty_label(
                        context,
                        not_enough_samples=(
                            index == 1 and context.snapshot.sample_count < 2
                        ),
                    ),
                    visible=not artists,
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
            raise RuntimeError("geocentric-distance view was not built from a store")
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


__all__ = ["GeocentricDistanceView"]
