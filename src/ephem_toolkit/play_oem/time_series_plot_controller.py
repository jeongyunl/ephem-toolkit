"""Figure-level artist controller for declarative 2D time-series plots."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from matplotlib.artist import Artist
from matplotlib.axes import Axes
from matplotlib.collections import Collection
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import PathPatch, Polygon
from matplotlib.path import Path
from matplotlib.text import Annotation, Text
from matplotlib.ticker import AutoLocator, ScalarFormatter
from matplotlib.transforms import Affine2D

from .matplotlib_helpers import style_axes, style_legend

PlotElementKind = Literal[
    "line",
    "path",
    "polygon",
    "scatter",
    "text",
    "annotation",
    "title",
    "suptitle",
    "xlabel",
    "ylabel",
    "xlim",
    "ylim",
    "ticks",
    "grid",
    "legend",
    "colorbar",
    "style",
]


@dataclass(frozen=True)
class TimeSeriesPlotElement:
    """One keyed plot instruction; axes may be an index or an Axes instance."""

    key: str
    axes: int | Axes
    kind: PlotElementKind
    data: Any = None
    properties: Mapping[str, Any] | None = None


class TimeSeriesPlotController:
    """Create, update, and remove plot elements for every axis in one figure."""

    def __init__(self, figure: Figure) -> None:
        self.figure = figure
        self._plot_axes = tuple(figure.axes)
        self._artists: dict[str, Artist] = {}
        self._artist_groups: dict[str, tuple[Artist, ...]] = {}
        self._colorbars: dict[str, Any] = {}
        self._decorations: dict[str, tuple[Axes, PlotElementKind]] = {}

    @classmethod
    def for_figure(cls, figure: Figure) -> TimeSeriesPlotController:
        """Return the controller associated with a figure, creating it lazily."""
        controller = getattr(figure, "_play_oem_time_series_controller", None)
        if not isinstance(controller, cls):
            controller = cls(figure)
            setattr(figure, "_play_oem_time_series_controller", controller)
        return controller

    def sync(self, elements: Sequence[TimeSeriesPlotElement]) -> dict[str, Artist]:
        """Reconcile a complete declarative element set across multiple axes."""
        keys = [element.key for element in elements]
        if len(set(keys)) != len(keys):
            raise ValueError("plot element keys must be unique")
        requested = set(keys)
        for key in tuple(self._decorations):
            if key not in requested:
                self._reset_decoration(*self._decorations.pop(key))
        for key in tuple(self._artists):
            if key not in requested:
                self._remove(key)
        for key in tuple(self._colorbars):
            if key not in requested:
                self._remove(key)
        result: dict[str, Artist] = {}
        for element in elements:
            artist = self._update_element(element)
            if artist is not None:
                result[element.key] = artist
        return result

    def update(self, elements: Sequence[TimeSeriesPlotElement]) -> dict[str, Artist]:
        """Create or update specified elements without removing other elements."""
        keys = [element.key for element in elements]
        if len(set(keys)) != len(keys):
            raise ValueError("plot element keys must be unique")
        result: dict[str, Artist] = {}
        for element in elements:
            artist = self._update_element(element)
            if artist is not None:
                result[element.key] = artist
        return result

    def remove(self, key: str) -> None:
        """Remove one keyed artist, axes decoration, or colorbar."""
        decoration = self._decorations.pop(key, None)
        if decoration is not None:
            self._reset_decoration(*decoration)
        self._remove(key)

    def remove_axis_legends(self, axes: Axes) -> None:
        """Remove managed legends from one axes."""
        keys = tuple(
            key
            for key, decoration in self._decorations.items()
            if decoration == (axes, "legend")
        )
        for key in keys:
            self.remove(key)

    def remove_all(self) -> None:
        """Remove every controller-owned artist and colorbar."""
        for key in tuple(self._artists) + tuple(self._artist_groups) + tuple(
            self._colorbars
        ):
            self._remove(key)
        for axes, kind in tuple(self._decorations.values()):
            self._reset_decoration(axes, kind)
        self._decorations.clear()

    def release(self) -> None:
        """Drop controller references when its adopted figure is destroyed."""
        self.remove_all()
        self._plot_axes = ()
        if (
            getattr(self.figure, "_play_oem_time_series_controller", None)
            is self
        ):
            delattr(self.figure, "_play_oem_time_series_controller")

    def remove_group(self, key: str) -> bool:
        """Remove a previously synchronized segmented series if it is managed."""
        artists = self._artist_groups.pop(key, None)
        if artists is None:
            return False
        for artist in artists:
            artist.remove()
        return True

    def sync_paths(
        self,
        key: str,
        axes: Axes,
        segments: Sequence[tuple[np.ndarray, np.ndarray | None]],
        *,
        transform: Affine2D,
        facecolor: Any = "none",
        edgecolor: Any = "C0",
        linewidth: float = 1.5,
        labels: Sequence[str | None] | None = None,
        one_point_as_line: bool = False,
    ) -> tuple[Artist, ...]:
        """Synchronize segmented line/path artists from view-provided arrays."""
        existing_artists = self._artist_groups.get(key, ())
        existing = iter(existing_artists)
        artists: list[Artist] = []
        for index, (points, codes) in enumerate(segments):
            label = (
                "_nolegend_"
                if labels is None or labels[index] is None
                else labels[index]
            )
            candidate = next(existing, None)
            if len(points) == 1 and one_point_as_line:
                if isinstance(candidate, Line2D):
                    artist = candidate
                    artist.set_data(points[:, 0], points[:, 1])
                    artist.set_marker(".")
                    artist.set_linestyle("None")
                    artist.set_color(edgecolor)
                    artist.set_label(label)
                else:
                    if isinstance(candidate, Artist):
                        candidate.remove()
                    artist = Line2D(
                        points[:, 0],
                        points[:, 1],
                        marker=".",
                        linestyle="None",
                        color=edgecolor,
                        label=label,
                    )
                    axes.add_line(artist)
            else:
                if codes is None:
                    segment_codes = np.full(
                        len(points),
                        Path.LINETO,
                        dtype=Path.code_type,
                    )
                    segment_codes[0] = Path.MOVETO
                else:
                    segment_codes = codes
                if isinstance(candidate, PathPatch):
                    artist = candidate
                    artist.set_path(Path(points, segment_codes, readonly=True))
                else:
                    if isinstance(candidate, Artist):
                        candidate.remove()
                    artist = PathPatch(
                        Path(points, segment_codes, readonly=True),
                        facecolor=facecolor,
                        edgecolor=edgecolor,
                        linewidth=linewidth,
                        label=label,
                    )
                    axes.add_patch(artist)
                artist.set_facecolor(facecolor)
                artist.set_edgecolor(edgecolor)
                artist.set_linewidth(linewidth)
                artist.set_label(label)
            artist.set_transform(transform)
            artist.set_visible(True)
            artists.append(artist)
        for artist in existing:
            artist.remove()
        self._artist_groups[key] = tuple(artists)
        return tuple(artists)

    def sync_lines(
        self,
        key: str,
        axes: Axes,
        segments: Sequence[tuple[np.ndarray, np.ndarray]],
        *,
        color: Any = "C0",
        linewidth: float = 1.5,
        markers: Sequence[str | None] | None = None,
        linestyle: str = "solid",
        zorder: float | None = None,
        labels: Sequence[str | None] | None = None,
    ) -> tuple[Line2D, ...]:
        """Synchronize line and marker segments while reusing existing artists."""
        existing = iter(self._artist_groups.get(key, ()))
        artists: list[Line2D] = []
        for index, (x_values, y_values) in enumerate(segments):
            marker = None if markers is None else markers[index]
            label = None if labels is None else labels[index]
            artist = next(existing, None)
            if not isinstance(artist, Line2D):
                if isinstance(artist, Artist):
                    artist.remove()
                artist = Line2D(
                    x_values,
                    y_values,
                    color=color,
                    linewidth=linewidth,
                    marker="None" if marker is None else marker,
                    markersize=4,
                    linestyle=linestyle if marker is None else "None",
                    zorder=zorder,
                    label=label or "_nolegend_",
                )
                axes.add_line(artist)
            else:
                artist.set_data(x_values, y_values)
                artist.set_color(color)
                artist.set_linewidth(linewidth)
                artist.set_marker("None" if marker is None else marker)
                artist.set_markersize(4)
                artist.set_linestyle(linestyle if marker is None else "None")
                if zorder is not None:
                    artist.set_zorder(zorder)
                artist.set_label(label or "_nolegend_")
                artist.set_visible(True)
            artists.append(artist)
        for artist in existing:
            artist.remove()
        self._artist_groups[key] = tuple(artists)
        return tuple(artists)

    def sync_polygons(
        self,
        key: str,
        axes: Axes,
        polygons: Sequence[np.ndarray],
        *,
        properties: Mapping[str, Any],
        labels: Sequence[str | None] | None = None,
    ) -> tuple[Polygon, ...]:
        """Synchronize polygon patches while preserving their identities."""
        existing = iter(self._artist_groups.get(key, ()))
        artists: list[Polygon] = []
        for index, vertices in enumerate(polygons):
            label = None if labels is None else labels[index]
            artist = next(existing, None)
            if isinstance(artist, Polygon):
                artist.set_xy(vertices)
                update_properties = dict(properties)
                update_properties.pop("closed", None)
                artist.set(**update_properties)
                artist.set_label(label or "_nolegend_")
                artist.set_visible(True)
            else:
                if isinstance(artist, Artist):
                    artist.remove()
                artist = Polygon(
                    vertices,
                    label=label or "_nolegend_",
                    **dict(properties),
                )
                axes.add_patch(artist)
            artists.append(artist)
        for artist in existing:
            artist.remove()
        self._artist_groups[key] = tuple(artists)
        return tuple(artists)

    def _axes(self, axes: int | Axes) -> Axes:
        if isinstance(axes, Axes):
            if axes.figure is not self.figure:
                raise ValueError("plot axes must belong to the controller figure")
            return axes
        if not 0 <= axes < len(self._plot_axes):
            raise ValueError(f"plot axes index out of range: {axes}")
        return self._plot_axes[axes]

    def _update_element(self, element: TimeSeriesPlotElement) -> Artist | None:
        axis = self._axes(element.axes)
        properties = dict(element.properties or {})
        if element.kind == "colorbar":
            self._sync_colorbar(element.key, axis, element.data, properties)
            return None
        if element.kind in {
            "title",
            "suptitle",
            "xlabel",
            "ylabel",
            "xlim",
            "ylim",
            "ticks",
            "grid",
            "legend",
            "style",
        }:
            existing_decoration = self._decorations.get(element.key)
            if existing_decoration is not None and existing_decoration != (
                axis,
                element.kind,
            ):
                self._reset_decoration(*existing_decoration)
            self._sync_axes_decoration(element, axis, properties)
            self._decorations[element.key] = (axis, element.kind)
            return None
        return self._sync_artist(element, axis, properties)

    def _sync_artist(
        self,
        element: TimeSeriesPlotElement,
        axes: Axes,
        properties: dict[str, Any],
    ) -> Artist:
        existing = self._artists.get(element.key)
        data = element.data
        if element.kind == "line":
            x_values, y_values = data
            if isinstance(existing, Line2D):
                artist = existing
                artist.set_data(x_values, y_values)
                artist.set(**properties)
            else:
                self._discard_existing(element.key)
                artist = Line2D(x_values, y_values, **properties)
                axes.add_line(artist)
        elif element.kind == "path":
            vertices, codes = data
            path = Path(vertices, codes, readonly=True)
            if isinstance(existing, PathPatch):
                artist = existing
                artist.set_path(path)
                artist.set(**properties)
            else:
                self._discard_existing(element.key)
                artist = PathPatch(path, **properties)
                axes.add_patch(artist)
        elif element.kind == "polygon":
            if isinstance(existing, Polygon):
                artist = existing
                artist.set_xy(data)
                artist.set(**properties)
            else:
                self._discard_existing(element.key)
                artist = Polygon(data, **properties)
                axes.add_patch(artist)
        elif element.kind == "scatter":
            offsets = np.asarray(data)
            if isinstance(existing, Collection):
                artist = existing
                artist.set_offsets(offsets)
                update_properties = dict(properties)
                colors = update_properties.pop(
                    "c", update_properties.pop("color", None)
                )
                sizes = update_properties.pop("s", None)
                if colors is not None:
                    artist.set_facecolor(colors)
                if sizes is not None:
                    artist.set_sizes(sizes)
                if "marker" in update_properties:
                    self._discard_existing(element.key)
                    artist = axes.scatter(
                        offsets[:, 0], offsets[:, 1], **properties
                    )
                else:
                    artist.set(**update_properties)
            else:
                self._discard_existing(element.key)
                artist = axes.scatter(offsets[:, 0], offsets[:, 1], **properties)
        elif element.kind in {"text", "annotation"}:
            text, position = data
            target_type = Annotation if element.kind == "annotation" else Text
            if isinstance(existing, target_type):
                artist = existing
                artist.set_text(text)
                if isinstance(artist, Annotation):
                    artist.xy = position
                else:
                    artist.set_position(position)
                artist.update(properties)
            else:
                self._discard_existing(element.key)
                artist = (
                    axes.annotate(text, position, **properties)
                    if element.kind == "annotation"
                    else axes.text(*position, text, **properties)
                )
        else:
            raise ValueError(f"unsupported plot element kind: {element.kind}")
        if "visible" not in properties:
            artist.set_visible(True)
        self._artists[element.key] = artist
        return artist

    def _sync_axes_decoration(
        self,
        element: TimeSeriesPlotElement,
        axes: Axes,
        properties: dict[str, Any],
    ) -> None:
        if element.kind == "title":
            axes.set_title(str(element.data), **properties)
        elif element.kind == "suptitle":
            axes.figure.suptitle(str(element.data), **properties)
        elif element.kind == "xlabel":
            axes.set_xlabel(str(element.data), **properties)
        elif element.kind == "ylabel":
            axes.set_ylabel(str(element.data), **properties)
        elif element.kind == "xlim":
            axes.set_xlim(element.data, **properties)
        elif element.kind == "ylim":
            axes.set_ylim(element.data, **properties)
        elif element.kind == "ticks":
            axis_name = str(properties.pop("axis", "x"))
            axis = axes.xaxis if axis_name == "x" else axes.yaxis
            formatter = properties.pop("formatter", None)
            if element.data is not None:
                axis.set_ticks(element.data, **properties)
            if formatter is not None:
                axis.set_major_formatter(formatter)
        elif element.kind == "grid":
            enabled = bool(element.data)
            axes.grid(enabled, **properties)
        elif element.kind == "legend":
            current_legend = axes.get_legend()
            if current_legend is not None:
                current_legend.remove()
            legend = axes.legend(**properties)
            if legend is not None:
                style_legend(legend)
        elif element.kind == "style":
            style_axes(axes)

    @staticmethod
    def _reset_decoration(axes: Axes, kind: PlotElementKind) -> None:
        if kind == "title":
            axes.set_title("")
        elif kind == "suptitle":
            axes.figure.suptitle("")
        elif kind == "xlabel":
            axes.set_xlabel("")
        elif kind == "ylabel":
            axes.set_ylabel("")
        elif kind in {"xlim", "ylim"}:
            axes.relim()
            axes.autoscale_view()
        elif kind == "ticks":
            axes.xaxis.set_major_locator(AutoLocator())
            axes.yaxis.set_major_locator(AutoLocator())
            axes.xaxis.set_major_formatter(ScalarFormatter())
            axes.yaxis.set_major_formatter(ScalarFormatter())
        elif kind == "grid":
            axes.grid(False)
        elif kind == "legend":
            legend = axes.get_legend()
            if legend is not None:
                legend.remove()

    def _sync_colorbar(
        self,
        key: str,
        axes: Axes,
        mappable: Any,
        properties: dict[str, Any],
    ) -> None:
        existing = self._colorbars.get(key)
        if existing is not None:
            existing.update_normal(mappable)
        else:
            self._colorbars[key] = self.figure.colorbar(mappable, ax=axes, **properties)

    def _discard_existing(self, key: str) -> None:
        existing = self._artists.pop(key, None)
        if existing is not None:
            existing.remove()

    def _remove(self, key: str) -> None:
        self._discard_existing(key)
        self.remove_group(key)
        colorbar = self._colorbars.pop(key, None)
        if colorbar is not None:
            colorbar.remove()
