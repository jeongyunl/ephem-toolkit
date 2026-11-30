"""Angular-velocity playback view."""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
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


class AngularVelocityView(OrbitTimeSeriesView):
    """Plot angular-rate histories in degrees and radians per second."""

    name: str = "angular-velocity"
    label: str = "Angular Velocity"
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
        """Create an angular-velocity view anchored at an OEM start time."""
        super().__init__(start_time_s, panel=panel, on_seek=on_seek)
        self._object_name = object_name
        self._store_query: StoreQuery[tuple[ColumnGroupView, ...]] | None = None
        self._store_artists: tuple[tuple[Artist, ...], ...] = ((), ())
        self._store_artist_bindings = (
            StoreArtistBinding(),
            StoreArtistBinding(),
        )
        self._store_empty_artists: tuple[Text, ...] | None = None

    def build_from_store(self, context: StoreViewContext) -> Figure | wx.Window:
        """Build from range-limited angular-rate columns owned by the store."""
        if self._figure is not None:
            raise RuntimeError("angular-velocity view has already been built")
        rates = (
            ("Angular Velocity (deg/s)", "Angular Velocity / Attitude Rate vs Time"),
            (
                "Angular Velocity (rad/s)",
                "Angular Velocity / Attitude Rate (rad/s)",
            ),
        )
        figure, _axes = self._create_time_series_plot(
            context,
            rows=2,
            columns=1,
            axis_specs=tuple(
                TimeSeriesAxisSpec(
                    f"angular-velocity-{axis_index}",
                    ylabel,
                    title,
                )
                for axis_index, (ylabel, title) in enumerate(rates)
            ),
            empty_key_prefix="angular-velocity-empty",
        )
        self._apply_store_context(context)
        return self._present_figure(
            figure,
            start_time_s=float(context.coverage[0]),
            display_time_unit=context.time_unit,
        )

    def update_from_store(self, context: StoreViewContext) -> None:
        """Refresh angular-rate histories from a newer store snapshot or range."""
        if self._store_context is None:
            raise RuntimeError("angular-velocity view was not built from a store")
        self._apply_store_context(context)

    def _apply_store_context(
        self, context: StoreViewContext, *, rescale_y: bool = True
    ) -> None:
        self._begin_store_context_update(context)

        query = context.series("direction-rates")
        self._store_query = query
        groups = query.value
        columns = ("angular_velocity_rad_s", "angular_velocity_rad_s")
        scales = (180.0 / np.pi, 1.0)
        artists_by_axis: list[tuple[Artist, ...]] = []
        for axes, column, scale in zip(self._figure.axes, columns, scales):
            binding = self._store_artist_bindings[len(artists_by_axis)]
            artists = binding.sync_store_series(
                axes,
                groups,
                column,
                time_origin_s=self._store_start_time_s,
                time_divisor_s=self._time_unit_divisor_s,
                scale_y=scale,
                edgecolor="C0",
                label=f"{self._object_name} angular rate",
                linewidth=2,
                mask_zero=True,
                minimum_samples=2 if context.snapshot.sample_count < 2 else 1,
            )
            artists_by_axis.append(artists)
            update_plot_legend(
                axes,
                f"angular-velocity-legend-{len(artists_by_axis) - 1}",
                location="upper right",
            )
            if artists:
                if rescale_y:
                    set_store_series_y_limits(axes, groups, (column,), scale_y=scale)
        self._store_artists = tuple(artists_by_axis)
        if self._store_empty_artists is not None:
            for axis_index, artists in enumerate(self._store_artists):
                update_empty_message(
                    self._figure.axes[axis_index],
                    f"angular-velocity-empty-{axis_index}",
                    store_empty_label(
                        context,
                        not_enough_samples=context.snapshot.sample_count < 2,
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
            raise RuntimeError("angular-velocity view was not built from a store")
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


__all__ = ["AngularVelocityView"]
