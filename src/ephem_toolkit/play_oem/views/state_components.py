"""Cartesian position and velocity component playback view."""

from __future__ import annotations

from collections.abc import Callable

import wx
from matplotlib.artist import Artist
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.text import Text

from ..time_range import ResolvedTimeRange
from .data_view_base import (
    StoreViewContext,
    set_raw_state_y_limits,
    store_empty_label,
)
from .orbit_time_series import OrbitTimeSeriesView
from .plot_artist_bindings import StoreArtistBinding
from .plotting import (
    TimeSeriesAxisSpec,
    set_shared_x_limits,
    time_bounds_to_axis,
    update_empty_message,
    update_plot_axes,
    update_plot_suptitle,
)

CARTESIAN_COMPONENT_COUNT: int = 3
"""Number of Cartesian position or velocity components."""
MAX_STATE_COMPONENT_DISPLAY_POINTS_PER_SEGMENT: int = 500
"""Display-point cap for each state-component line."""
STATE_COMPONENT_COLUMN_COUNT: int = 2
"""Number of columns for position and velocity data_views."""


class StateComponentsView(OrbitTimeSeriesView):
    """Plot X/Y/Z position and VX/VY/VZ velocity histories."""

    name: str = "state-components"
    label: str = "State Components"
    group: str = "state"
    animated_cursor_updates: bool = True

    @property
    def cursor_artists(self) -> tuple[Line2D, ...]:
        return self._cursor_artists or ()

    def __init__(
        self,
        start_time_s: float,
        frame_context: str,
        *,
        panel: wx.Window | None = None,
        on_seek: Callable[[float], None] | None = None,
    ) -> None:
        """Create a state-components view for one frame context.

        Parameters
        ----------
        start_time_s : float
            Absolute OEM start time in TT seconds since J2000.
        frame_context : str
            Reference-frame and origin description used in the figure title.
        """
        super().__init__(start_time_s, panel=panel, on_seek=on_seek)
        self._frame_context: str = frame_context
        self._store_artists: tuple[tuple[Artist, ...], ...] = ((), (), (), (), (), ())
        self._store_artist_bindings = tuple(
            StoreArtistBinding() for _ in range(CARTESIAN_COMPONENT_COUNT * 2)
        )
        self._store_empty_artists: tuple[Text, ...] | None = None

    def build_from_store(self, context: StoreViewContext) -> Figure | wx.Window:
        """Build from raw state columns."""
        if self._figure is not None:
            raise RuntimeError("state-components view has already been built")
        specs = tuple(
            spec
            for component in ("X", "Y", "Z")
            for spec in (
                TimeSeriesAxisSpec(
                    f"state-position-{component}",
                    f"{component} (km)",
                ),
                TimeSeriesAxisSpec(
                    f"state-velocity-{component}",
                    f"V{component} (km/s)",
                ),
            )
        )
        figure, axes = self._create_time_series_plot(
            context,
            rows=CARTESIAN_COMPONENT_COUNT,
            columns=STATE_COMPONENT_COLUMN_COUNT,
            axis_specs=specs,
            empty_key_prefix="state-empty",
            animated_cursors=True,
        )
        update_plot_axes(
            axes[0],
            "state-position-title",
            title="Position",
            style=False,
        )
        update_plot_axes(
            axes[1],
            "state-velocity-title",
            title="Velocity",
            style=False,
        )
        update_plot_suptitle(
            axes[0],
            "state-components-suptitle",
            f"State Components | {self._frame_context}",
        )

        self._apply_store_context(context)
        return self._present_figure(
            figure,
            start_time_s=float(context.coverage[0]),
            display_time_unit=context.time_unit,
        )

    def update_from_store(self, context: StoreViewContext) -> None:
        """Refresh raw-state paths from a newer snapshot or plot range."""
        if self._store_context is None:
            raise RuntimeError("state-components view was not built from a store")
        self._apply_store_context(context)

    def _apply_store_context(
        self, context: StoreViewContext, *, rescale_y: bool = True
    ) -> None:
        self._begin_store_context_update(context, axis_indexes=(4, 5))

        columns = (1, 4, 2, 5, 3, 6)
        artists_by_axis: list[tuple[Artist, ...]] = []
        for axes, column in zip(self._figure.axes, columns):
            binding = self._store_artist_bindings[
                len(artists_by_axis)
            ]
            artists = binding.sync_raw_state(
                axes,
                context.snapshot,
                column,
                bounds=context.plot_range,
                maximum_samples_per_segment=MAX_STATE_COMPONENT_DISPLAY_POINTS_PER_SEGMENT,
                time_sampling=context.time_sampling,
                time_origin_s=self._store_start_time_s,
                time_divisor_s=self._time_unit_divisor_s,
                scale_y=0.001,
                linewidth=1.5,
            )
            artists_by_axis.append(artists)
            if rescale_y:
                set_raw_state_y_limits(axes, context.snapshot, column, scale_y=0.001)
        self._store_artists = tuple(artists_by_axis)
        if self._store_empty_artists is not None:
            for axis_index, artists in enumerate(self._store_artists):
                update_empty_message(
                    self._figure.axes[axis_index],
                    f"state-empty-{axis_index}",
                    store_empty_label(context),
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
            raise RuntimeError("state-components view was not built from a store")
        self._apply_store_context(
            self._store_context_for_range(bounds, coverage),
            rescale_y=False,
        )

    def close(self) -> None:
        """Release the figure and cursor artists."""
        self._close_time_series_wx()
        self._close_store_series_plot()
        self._store_context = None
        self._store_artists = ((), (), (), (), (), ())
        self._store_empty_artists = None


__all__ = ["StateComponentsView"]
