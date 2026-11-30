"""Plot helpers that preserve OEM segment boundaries."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from matplotlib.artist import Artist
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.text import Text
from matplotlib.ticker import ScalarFormatter

from ..time_range import ResolvedTimeRange
from ..time_series_plot_controller import (
    TimeSeriesPlotController,
    TimeSeriesPlotElement,
)
from .plot_artist_bindings import (
    StationProfileArtistBinding,
    StoreArtistBinding,
    StoreLineSegmentBinding,
)
from .plot_sampling import (
    MAX_DISPLAY_POINTS_PER_SEGMENT,
    MAX_MATPLOTLIB_3D_DISPLAY_POINTS,
    bounded_sample_indices,
    decimate_indices,
    plot_segments,
)

TIME_SERIES_CURSOR_COLOR = "tab:red"


@dataclass(frozen=True)
class TimeSeriesAxisSpec:
    """View-specific labels for one axis using the shared time-series style."""

    key: str
    ylabel: str
    title: str | None = None


def update_time_cursor(
    axes: Axes,
    time_axis_value: float,
    *,
    visible: bool | None = None,
    color: str | None = None,
    linestyle: str | None = None,
    linewidth: float | None = None,
    label: str | None = None,
    animated: bool | None = None,
) -> Line2D:
    """Create or update a vertical cursor through the time-series controller."""
    axis_index = axes.figure.axes.index(axes)
    properties: dict[str, object] = {
        "transform": axes.get_xaxis_transform(),
    }
    if color is not None:
        properties["color"] = color
    if linestyle is not None:
        properties["linestyle"] = linestyle
    if linewidth is not None:
        properties["linewidth"] = linewidth
    if label is not None:
        properties["label"] = label
    if animated is not None:
        properties["animated"] = animated
    if visible is not None:
        properties["visible"] = visible
    key = f"time-series-cursor-{axis_index}"
    artist = TimeSeriesPlotController.for_figure(axes.figure).update(
        (
            TimeSeriesPlotElement(
                key,
                axes,
                "line",
                ((time_axis_value, time_axis_value), (0.0, 1.0)),
                properties,
            ),
        )
    )[key]
    if not isinstance(artist, Line2D):
        raise TypeError("time-series cursor controller returned a non-line artist")
    return artist


def initialize_time_series_cursor(
    axes: Axes,
    *,
    label: str | None = None,
    visible: bool | None = None,
    animated: bool = False,
) -> Line2D:
    """Create a playback cursor with the shared time-series appearance."""
    return update_time_cursor(
        axes,
        0.0,
        color=TIME_SERIES_CURSOR_COLOR,
        linestyle="--",
        label=label,
        visible=visible,
        animated=animated,
    )


def update_plot_elements(
    figure: Figure,
    elements: Sequence[TimeSeriesPlotElement],
) -> dict[str, Artist]:
    """Apply declarative updates through the figure's time-series controller."""
    return TimeSeriesPlotController.for_figure(figure).update(elements)


def update_plot_axes(
    axes: Axes,
    key_prefix: str,
    *,
    title: str | None = None,
    xlabel: str | None = None,
    ylabel: str | None = None,
    grid: bool | None = None,
    grid_alpha: float | None = None,
    plain_y_ticks: bool = False,
    style: bool = True,
) -> None:
    """Apply shared axes decorations through the keyed plot controller."""
    elements: list[TimeSeriesPlotElement] = []
    if title is not None:
        elements.append(
            TimeSeriesPlotElement(
                f"{key_prefix}-title",
                axes,
                "title",
                title,
            )
        )
    if xlabel is not None:
        elements.append(
            TimeSeriesPlotElement(
                f"{key_prefix}-xlabel",
                axes,
                "xlabel",
                xlabel,
            )
        )
    if ylabel is not None:
        elements.append(
            TimeSeriesPlotElement(
                f"{key_prefix}-ylabel",
                axes,
                "ylabel",
                ylabel,
            )
        )
    if grid is not None:
        properties = None if grid_alpha is None else {"alpha": grid_alpha}
        elements.append(
            TimeSeriesPlotElement(
                f"{key_prefix}-grid",
                axes,
                "grid",
                grid,
                properties,
            )
        )
    if plain_y_ticks:
        formatter = ScalarFormatter(useOffset=False)
        formatter.set_scientific(False)
        elements.append(
            TimeSeriesPlotElement(
                f"{key_prefix}-y-ticks",
                axes,
                "ticks",
                None,
                {"axis": "y", "formatter": formatter},
            )
        )
    if style:
        elements.append(
            TimeSeriesPlotElement(
                f"{key_prefix}-style",
                axes,
                "style",
            )
        )
    if elements:
        update_plot_elements(axes.figure, elements)


def initialize_time_series_axes(
    axes: Sequence[Axes],
    specs: Sequence[TimeSeriesAxisSpec],
    *,
    empty_key_prefix: str,
    empty_message: str = "",
    animated_cursors: bool = False,
) -> tuple[tuple[Line2D, ...], tuple[Text, ...]]:
    """Apply shared time-series axes, empty-state, and playback-cursor styling."""
    if len(axes) != len(specs):
        raise ValueError("each time-series axis must have one axis specification")
    cursors: list[Line2D] = []
    empty_messages: list[Text] = []
    for index, (axis, spec) in enumerate(zip(axes, specs)):
        update_plot_axes(
            axis,
            spec.key,
            title=spec.title,
            ylabel=spec.ylabel,
            grid=True,
            plain_y_ticks=True,
        )
        empty_messages.append(
            update_empty_message(
                axis,
                f"{empty_key_prefix}-{index}",
                empty_message,
                visible=False,
            )
        )
        cursors.append(
            initialize_time_series_cursor(
                axis,
                animated=animated_cursors,
            )
        )
    return tuple(cursors), tuple(empty_messages)


def update_plot_style(axes: Axes, key: str) -> None:
    """Apply shared axes styling through the keyed plot controller."""
    update_plot_elements(
        axes.figure,
        (TimeSeriesPlotElement(key, axes, "style"),),
    )


def update_plot_suptitle(axes: Axes, key: str, title: str) -> None:
    """Set a figure-level title through the time-series plot controller."""
    update_plot_elements(
        axes.figure,
        (TimeSeriesPlotElement(key, axes, "suptitle", title),),
    )


def update_empty_message(
    axes: Axes,
    key: str,
    message: str,
    *,
    visible: bool,
) -> Text:
    """Create or update a centered axes-relative empty-state message."""
    artist = update_plot_elements(
        axes.figure,
        (
            TimeSeriesPlotElement(
                key,
                axes,
                "text",
                (message, (0.5, 0.5)),
                {
                    "ha": "center",
                    "va": "center",
                    "transform": axes.transAxes,
                    "visible": visible,
                },
            ),
        ),
    )[key]
    if not isinstance(artist, Text):
        raise TypeError("empty-message controller returned a non-text artist")
    return artist


def update_plot_legend(
    axes: Axes,
    key: str,
    *,
    location: str,
) -> Artist | None:
    """Update or remove an axes legend through the plot controller."""
    handles, _labels = axes.get_legend_handles_labels()
    controller = TimeSeriesPlotController.for_figure(axes.figure)
    if not handles:
        controller.remove(key)
        return None
    return controller.update(
        (
            TimeSeriesPlotElement(
                key,
                axes,
                "legend",
                None,
                {"loc": location},
            ),
        )
    ).get(key)



def time_bounds_to_axis(
    bounds: ResolvedTimeRange | None,
    coverage: tuple[float, float],
    start_time_s: float,
    divisor_s: float,
) -> tuple[float, float]:
    """Convert absolute bounds to elapsed display units, using coverage if empty."""
    source = (
        (coverage[0], coverage[1]) if bounds is None else (bounds.start_s, bounds.end_s)
    )
    return (
        (source[0] - start_time_s) / divisor_s,
        (source[1] - start_time_s) / divisor_s,
    )


def set_shared_x_limits(axes: Sequence[Axes], limits: tuple[float, float]) -> None:
    """Set common x limits, widening singleton ranges only for visible rendering."""
    left, right = limits
    if left == right:
        left -= 0.5
        right += 0.5
    if not axes:
        return
    update_plot_elements(
        axes[0].figure,
        tuple(
            TimeSeriesPlotElement(
                f"time-series-xlim-{axis.figure.axes.index(axis)}",
                axis,
                "xlim",
                (left, right),
                {"auto": False},
            )
            for axis in axes
        ),
    )


__all__ = [
    "MAX_DISPLAY_POINTS_PER_SEGMENT",
    "MAX_MATPLOTLIB_3D_DISPLAY_POINTS",
    "StationProfileArtistBinding",
    "StoreArtistBinding",
    "StoreLineSegmentBinding",
    "TIME_SERIES_CURSOR_COLOR",
    "TimeSeriesAxisSpec",
    "bounded_sample_indices",
    "decimate_indices",
    "initialize_time_series_axes",
    "initialize_time_series_cursor",
    "plot_segments",
    "set_shared_x_limits",
    "time_bounds_to_axis",
    "update_empty_message",
    "update_plot_axes",
    "update_plot_elements",
    "update_plot_legend",
    "update_plot_style",
    "update_plot_suptitle",
    "update_time_cursor",
]
