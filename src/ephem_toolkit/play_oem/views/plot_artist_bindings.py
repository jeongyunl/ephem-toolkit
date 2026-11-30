"""Reusable controller-backed bindings for store-derived plot artists."""

from __future__ import annotations

from collections.abc import Sequence
from math import ceil

import numpy as np
from matplotlib.artist import Artist
from matplotlib.axes import Axes
from matplotlib.lines import Line2D
from matplotlib.patches import Polygon
from matplotlib.path import Path
from matplotlib.transforms import Affine2D

from ..oem_data_store import ColumnGroupView, StoreSnapshot
from ..time_range import ResolvedTimeRange
from ..time_series_plot_controller import TimeSeriesPlotController
from ..time_snapping import TimeSamplingPolicy
from .plot_sampling import MAX_DISPLAY_POINTS_PER_SEGMENT


class StoreLineSegmentBinding:
    """Reuse Line2D artists for store-derived or projected segment pairs."""

    def __init__(self) -> None:
        self.artists: tuple[Line2D, ...] = ()
        self._controller_key = f"line-segments-{id(self)}"

    def clear(self) -> None:
        if self.artists and self.artists[0].figure is not None:
            controller = TimeSeriesPlotController.for_figure(
                self.artists[0].figure
            )
            if not controller.remove_group(self._controller_key):
                for artist in self.artists:
                    artist.remove()
        self.artists = ()

    def sync(
        self,
        axes: Axes,
        segments: Sequence[tuple[np.ndarray, np.ndarray]],
        *,
        color: str = "C0",
        linewidth: float = 1.5,
        markers: Sequence[str | None] | None = None,
        linestyle: str = "solid",
        zorder: float | None = None,
        label: str | None = None,
        labels: Sequence[str | None] | None = None,
    ) -> tuple[Line2D, ...]:
        if labels is None and label is not None:
            labels = [label] + [None] * max(0, len(segments) - 1)
        self.artists = TimeSeriesPlotController.for_figure(
            axes.figure
        ).sync_lines(
            self._controller_key,
            axes,
            segments,
            color=color,
            linewidth=linewidth,
            markers=markers,
            linestyle=linestyle,
            zorder=zorder,
            labels=labels,
        )
        return self.artists


class StationProfileArtistBinding:
    """Reuse Ground Station profile lines, access polygons, and mask lines."""

    def __init__(self) -> None:
        self.profile_binding = StoreLineSegmentBinding()
        self.mask_binding = StoreLineSegmentBinding()
        self._interval_artists: tuple[Polygon, ...] = ()
        self._interval_controller_key = f"profile-polygons-{id(self)}"

    def clear(self) -> None:
        self.profile_binding.clear()
        self.mask_binding.clear()
        if self._interval_artists and self._interval_artists[0].figure is not None:
            TimeSeriesPlotController.for_figure(
                self._interval_artists[0].figure
            ).remove_group(self._interval_controller_key)
        self._interval_artists = ()

    def sync(
        self,
        axes: Axes,
        profile_segments: Sequence[tuple[np.ndarray, np.ndarray]],
        *,
        profile_labels: Sequence[str | None] | None = None,
        interval_polygons: Sequence[np.ndarray] = (),
        mask_segment: tuple[np.ndarray, np.ndarray] | None = None,
    ) -> None:
        self.profile_binding.sync(
            axes,
            profile_segments,
            linewidth=1.3,
            markers=tuple(None for _ in profile_segments),
            labels=profile_labels,
        )

        self._interval_artists = TimeSeriesPlotController.for_figure(
            axes.figure
        ).sync_polygons(
            self._interval_controller_key,
            axes,
            interval_polygons,
            properties={
                "closed": True,
                "facecolor": "#d6e8ff",
                "edgecolor": "#d6e8ff",
                "linewidth": 0.0,
                "alpha": 0.45,
            },
            labels=tuple(
                "Access interval" if index == 0 else "_nolegend_"
                for index in range(len(interval_polygons))
            ),
        )

        if mask_segment is None:
            self.mask_binding.sync(axes, ())
        else:
            mask_x, mask_y = mask_segment
            self.mask_binding.sync(
                axes,
                ((mask_x, mask_y),),
                color="#c74343",
                linewidth=1.0,
                markers=(None,),
                linestyle="--",
                zorder=2,
                label="Station mask",
            )


class StoreArtistBinding:
    """Reuse Matplotlib artists while synchronizing store-backed plot segments."""

    def __init__(self) -> None:
        self.artists: tuple[Artist, ...] = ()
        self._controller_key = f"store-series-{id(self)}"

    def clear(self) -> None:
        if self.artists:
            figure = self.artists[0].figure
            if figure is not None:
                TimeSeriesPlotController.for_figure(figure).remove_group(
                    self._controller_key
                )
        self.artists = ()

    def _sync_segments(
        self,
        axes: Axes,
        segments: Sequence[tuple[np.ndarray, np.ndarray | None]],
        *,
        transform: Affine2D,
        facecolor: str = "none",
        edgecolor: str = "C0",
        linewidth: float = 1.5,
        labels: Sequence[str | None] | None = None,
        one_point_as_line: bool = False,
    ) -> tuple[Artist, ...]:
        self.artists = TimeSeriesPlotController.for_figure(
            axes.figure
        ).sync_paths(
            self._controller_key,
            axes,
            segments,
            transform=transform,
            facecolor=facecolor,
            edgecolor=edgecolor,
            linewidth=linewidth,
            labels=labels,
            one_point_as_line=one_point_as_line,
        )
        return self.artists

    def sync_pairs(
        self,
        axes: Axes,
        pairs: Sequence[np.ndarray],
        *,
        time_origin_s: float,
        time_divisor_s: float,
        scale_y: float = 1.0,
        edgecolor: str = "C0",
        linewidth: float = 1.5,
        label: str | None = None,
    ) -> tuple[Artist, ...]:
        """Synchronize 2-column point arrays as reusable line or path artists."""
        transform = (
            Affine2D.from_values(
                1.0 / time_divisor_s,
                0.0,
                0.0,
                scale_y,
                -time_origin_s / time_divisor_s,
                0.0,
            )
            + axes.transData
        )
        segments = [(points, None) for points in pairs if len(points) > 0]
        labels = [label] if label is not None else None
        if labels is not None:
            labels = [label] + [None] * max(0, len(segments) - 1)
        return self._sync_segments(
            axes,
            segments,
            transform=transform,
            edgecolor=edgecolor,
            linewidth=linewidth,
            labels=labels,
            one_point_as_line=True,
        )

    def sync_store_series(
        self,
        axes: Axes,
        groups: Sequence[ColumnGroupView],
        value_column: str,
        *,
        time_origin_s: float,
        time_divisor_s: float,
        scale_y: float = 1.0,
        edgecolor: str = "C0",
        linewidth: float = 1.5,
        label: str | None = None,
        mask_zero: bool = False,
        minimum_samples: int = 1,
    ) -> tuple[Artist, ...]:
        """Synchronize store-derived series segments without rebuilding them."""
        segments: list[tuple[np.ndarray, np.ndarray]] = []
        labels: list[str | None] = []
        current_label = label
        for group in groups:
            for span in group.segment_bounds:
                sample_count = span.stop - span.first
                if sample_count < minimum_samples:
                    continue
                stride = max(1, ceil(sample_count / MAX_DISPLAY_POINTS_PER_SEGMENT))
                points = group.pair(
                    "t",
                    value_column,
                    slice(span.first, span.stop, stride),
                )
                if mask_zero and len(points) == 1 and points[0, 1] == 0.0:
                    continue
                codes = np.full(len(points), Path.LINETO, dtype=Path.code_type)
                codes[0] = Path.MOVETO
                if mask_zero:
                    invalid = points[:, 1] == 0.0
                    codes[invalid] = Path.MOVETO
                    if len(codes) > 1:
                        codes[1:][invalid[:-1]] = Path.MOVETO
                segments.append((points, codes))
                labels.append(current_label)
                current_label = None
        transform = (
            Affine2D.from_values(
                1.0 / time_divisor_s,
                0.0,
                0.0,
                scale_y,
                -time_origin_s / time_divisor_s,
                0.0,
            )
            + axes.transData
        )
        return self._sync_segments(
            axes,
            segments,
            transform=transform,
            edgecolor=edgecolor,
            linewidth=linewidth,
            labels=labels,
        )

    def sync_raw_state(
        self,
        axes: Axes,
        snapshot: StoreSnapshot,
        value_column: int,
        *,
        bounds: ResolvedTimeRange | None,
        maximum_samples_per_segment: int,
        time_sampling: TimeSamplingPolicy | None,
        time_origin_s: float,
        time_divisor_s: float,
        scale_y: float = 1.0,
        edgecolor: str = "C0",
        linewidth: float = 1.5,
    ) -> tuple[Artist, ...]:
        """Synchronize sampled raw-state segments for one component axis."""
        if not 1 <= value_column < snapshot.raw.shape[1]:
            raise ValueError("state column must be between 1 and 6")
        if maximum_samples_per_segment < 1:
            raise ValueError("maximum_samples_per_segment must be positive")
        segments: list[tuple[np.ndarray, np.ndarray]] = []
        if bounds is not None and snapshot.sample_count:
            times = snapshot.raw[:, 0]
            range_start = int(np.searchsorted(times, bounds.start_s, side="left"))
            range_stop = int(np.searchsorted(times, bounds.end_s, side="right"))
            sampler = time_sampling or TimeSamplingPolicy()
            for segment_start, segment_stop in snapshot.segment_bounds:
                first = max(int(segment_start), range_start)
                stop = min(int(segment_stop), range_stop)
                if stop <= first:
                    continue
                source = snapshot.raw[first:stop]
                sample_times, sample_values = sampler.sample(
                    source[:, 0],
                    source[:, value_column],
                    bounds_s=(float(source[0, 0]), float(source[-1, 0])),
                    max_samples=maximum_samples_per_segment,
                )
                points = np.column_stack((sample_times, sample_values))
                codes = np.full(len(points), Path.LINETO, dtype=Path.code_type)
                codes[0] = Path.MOVETO
                segments.append((points, codes))
        transform = (
            Affine2D.from_values(
                1.0 / time_divisor_s,
                0.0,
                0.0,
                scale_y,
                -time_origin_s / time_divisor_s,
                0.0,
            )
            + axes.transData
        )
        return self._sync_segments(
            axes,
            segments,
            transform=transform,
            edgecolor=edgecolor,
            linewidth=linewidth,
        )
