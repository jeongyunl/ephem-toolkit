"""Composable wx panel for embedding Play-OEM Matplotlib figures."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Optional, cast

import wx
from matplotlib.artist import Artist
from matplotlib.axes import Axes
from matplotlib.axis import Axis
from matplotlib.backend_bases import DrawEvent, RendererBase
from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.text import Text
from matplotlib.transforms import Bbox

from ..matplotlib_helpers import CANVAS_INSET_DIP
from ..time_series_plot_controller import (
    TimeSeriesPlotController,
    TimeSeriesPlotElement,
)

MINIMUM_CONTENT_SCALE: float = 0.6
"""Smallest scale used for axes text and point markers on compact canvases."""

MINIMUM_AXIS_LABEL_GAP_PT: float = 6.0
"""Minimum gap between axis titles and their tick labels."""

PANEL_LEFT_GUTTER_INCHES: float = 1.0
"""Fixed physical left gutter used to align y-axes across embedded views."""

PANEL_SUBPLOT_RIGHT: float = 0.995
"""Default right subplot boundary used to maximize each panel's plot width."""

PANEL_SUBPLOT_BOTTOM: float = 0.02
"""Default bottom subplot boundary before the panel fits axis decorations."""

PANEL_SUBPLOT_TOP: float = 0.995
"""Default top subplot boundary before the panel fits axis decorations."""

PANEL_SUBPLOT_WSPACE: float = 0.04
"""Default horizontal spacing between axes owned by the panel."""

PANEL_SUBPLOT_HSPACE: float = 0.08
"""Default vertical spacing between axes owned by the panel."""

MINIMUM_CANVAS_WIDTH_DIP: int = 320
"""Smallest default canvas width in device-independent pixels."""

MINIMUM_CANVAS_HEIGHT_DIP: int = 240
"""Smallest default canvas height in device-independent pixels."""

MINIMUM_PREFERRED_HEIGHT_FRACTION: float = 0.6
"""Fraction of the preferred canvas height used as its minimum."""

class ViewportClippedFigureCanvasWxAgg(FigureCanvasWxAgg):
    """Keep wxAgg repainting inside every visible ancestor client area."""

    def gui_repaint(self, drawDC: Any = None) -> None:
        """Clip both paint-event and immediate blit repaints to the viewport."""
        owns_dc = drawDC is None
        dc = wx.ClientDC(self) if owns_dc else drawDC
        canvas_rect = self.GetScreenRect()
        visible_rect = wx.Rect(canvas_rect)
        parent = self.GetParent()
        while parent is not None and not visible_rect.IsEmpty():
            parent_rect = wx.Rect(
                parent.ClientToScreen(wx.Point(0, 0)),
                parent.GetClientSize(),
            )
            visible_rect = visible_rect.Intersect(parent_rect)
            parent = parent.GetParent()

        if visible_rect.IsEmpty():
            if owns_dc:
                dc.Destroy()
            return

        canvas_origin = self.ClientToScreen(wx.Point(0, 0))
        dc.SetClippingRegion(
            visible_rect.x - canvas_origin.x,
            visible_rect.y - canvas_origin.y,
            visible_rect.width,
            visible_rect.height,
        )
        try:
            super().gui_repaint(drawDC=dc)
        finally:
            dc.DestroyClippingRegion()
            if owns_dc:
                dc.Destroy()


def _figure_layout(figure: Figure) -> tuple[object, ...]:
    """Return geometry and view limits relevant to a cached cursor background."""
    return (
        tuple(cast(Bbox, getattr(figure, "bbox")).bounds),
        tuple((axes.get_xlim(), axes.get_ylim()) for axes in figure.axes),
    )


class _CursorBlitter:
    """Refresh animated cursors over a cached background instead of a full draw."""

    def __init__(self, canvas: FigureCanvasWxAgg) -> None:
        self._canvas = canvas
        self._animated: tuple[tuple[Axes, Line2D], ...] = ()
        self._background: Any = None
        self._layout: tuple[object, ...] | None = None

    def capture(self) -> None:
        """Cache the just-drawn figure without animated cursors, then draw them."""
        figure = cast(Figure, getattr(self._canvas, "figure"))
        self._background = None
        if self._canvas.is_saving():
            return
        self._animated = tuple(
            (axes, line)
            for axes in figure.axes
            for line in axes.lines
            if line.get_animated()
        )
        if not self._animated:
            return
        self._background = self._canvas.copy_from_bbox(
            cast(Bbox, getattr(figure, "bbox"))
        )
        self._layout = _figure_layout(figure)
        self._draw_animated()

    def redraw(self) -> bool:
        """Blit animated cursors when the cached figure layout is still valid."""
        figure = cast(Figure, getattr(self._canvas, "figure"))
        if self._background is None or _figure_layout(figure) != self._layout:
            return False
        self._canvas.restore_region(self._background)
        self._draw_animated()
        self._canvas.blit(cast(Bbox, getattr(figure, "bbox")))
        return True

    def clear(self) -> None:
        """Release cached renderer and artist references."""
        self._animated = ()
        self._background = None
        self._layout = None

    def _draw_animated(self) -> None:
        for axes, line in self._animated:
            axes.draw_artist(line)


class MatplotlibWxAggPanel(wx.Panel):
    """Own a figure canvas, its artists, and the shared axes layout."""

    def __init__(
        self,
        parent: wx.Window,
        figure: Figure,
        *,
        preserve_aspect_ratio: bool = False,
        minimum_canvas_size: tuple[int, int] | None = None,
        canvas_inset_dip: int = CANVAS_INSET_DIP,
        scale_axis_text_on_resize: bool = False,
        scale_markers_on_resize: bool = True,
        fit_axis_labels_on_resize: bool = True,
    ) -> None:
        super().__init__(parent, wx.ID_ANY)
        if canvas_inset_dip < 0:
            raise ValueError("canvas_inset_dip must be non-negative")
        self.figure = figure
        self.toolbar: wx.Window | None = None
        self.preserve_aspect_ratio = preserve_aspect_ratio
        self.canvas_inset_dip = canvas_inset_dip
        self.scale_axis_text_on_resize = scale_axis_text_on_resize
        self.scale_markers_on_resize = scale_markers_on_resize
        # A 3D axis projects its labels and tick labels differently as the
        # camera rotates. Re-fitting subplot margins on every draw makes the
        # margins chase those moving projections and can fail to converge.
        self.fit_axis_labels_on_resize = fit_axis_labels_on_resize and not any(
            getattr(axes, "name", None) == "3d" for axes in figure.axes
        )
        self._reference_figure_size = (
            figure.get_figwidth(),
            figure.get_figheight(),
        )
        self._base_subplot_bounds: tuple[float, float, float, float] | None = None
        self._applied_subplot_bounds: tuple[float, float, float, float] | None = None
        self._x_axis_label_offset_points: dict[Axes, float] = {}
        self._responsive_font_sizes: dict[Text, float] = {}
        self._responsive_marker_sizes: dict[Line2D, float] = {}
        self._preparing_initial_layout = False
        self._figure_released = False
        # Matplotlib accepts None to disable layout, though its public stub
        # currently omits that supported value.
        getattr(figure, "set_layout_engine")(None)

        scale_factor = float(self.GetDPIScaleFactor())
        self.minimum_canvas_size = (
            _minimum_canvas_size(
                figure,
                scale_factor,
                preserve_aspect_ratio=preserve_aspect_ratio,
            )
            if minimum_canvas_size is None
            else minimum_canvas_size
        )
        _validate_canvas_size(self.minimum_canvas_size)
        self.preferred_canvas_size = _preferred_canvas_size(figure, scale_factor)

        self._canvas_host = wx.Panel(self, wx.ID_ANY)
        self.canvas = ViewportClippedFigureCanvasWxAgg(
            self._canvas_host,
            wx.ID_ANY,
            figure,
        )
        self._subplot_layout_figure_width = figure.get_figwidth()
        figure.subplots_adjust(
            left=_left_subplot_boundary(figure),
            right=PANEL_SUBPLOT_RIGHT,
            bottom=PANEL_SUBPLOT_BOTTOM,
            top=PANEL_SUBPLOT_TOP,
            wspace=PANEL_SUBPLOT_WSPACE,
            hspace=PANEL_SUBPLOT_HSPACE,
        )
        self.canvas.SetMinSize(
            self.FromDIP(wx.Size(*self.minimum_canvas_size))
        )

        self._canvas_host_sizer = wx.BoxSizer(wx.VERTICAL)
        self._canvas_host.SetSizer(self._canvas_host_sizer)

        panel_sizer = wx.BoxSizer(wx.VERTICAL)
        panel_sizer.Add(self._canvas_host, 1, wx.EXPAND)
        self.SetSizer(panel_sizer)

        self.SetCanvasMinSize(self.canvas.GetMinSize())
        self._canvas_host.Bind(wx.EVT_SIZE, self._on_canvas_host_size)
        self.Bind(wx.EVT_MOUSEWHEEL, self._on_mousewheel)
        self.canvas.Bind(wx.EVT_SIZE, self._on_canvas_size)
        self._draw_event_connection_id = self.canvas.mpl_connect(
            "draw_event", self._on_canvas_draw
        )
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_window_destroy)

    @property
    def preferred_size(self) -> wx.Size:
        """Return the preferred figure size plus inset."""
        inset = self.FromDIP(self.canvas_inset_dip)
        preferred = self.FromDIP(self.preferred_canvas_size)
        return wx.Size(
            preferred.width + inset * 2,
            preferred.height + inset * 2,
        )

    def SetCanvasMinSize(self, size: wx.Size) -> None:
        """Set the canvas minimum and propagate it to the containing panels."""
        _validate_canvas_size((size.width, size.height))
        self.canvas.SetMinSize(size)
        inset = self.FromDIP(self.canvas_inset_dip)
        panel_minimum = wx.Size(
            size.width + inset * 2,
            size.height + inset * 2,
        )
        self._canvas_host.SetMinSize(panel_minimum)
        self.SetMinSize(panel_minimum)

    def _on_mousewheel(self, event: wx.MouseEvent) -> None:
        event.Skip()

    def _on_window_destroy(self, event: wx.WindowDestroyEvent) -> None:
        if event.GetWindow() is self and not self._figure_released:
            self._figure_released = True
            self.canvas.mpl_disconnect(self._draw_event_connection_id)
            controller = getattr(self.figure, "_play_oem_time_series_controller", None)
            if isinstance(controller, TimeSeriesPlotController):
                controller.release()
            self.figure.clear()
        event.Skip()

    def _on_canvas_host_size(self, event: wx.SizeEvent) -> None:
        self._canvas_host.Layout()
        self._fit_canvas()
        event.Skip()

    def _on_canvas_size(self, event: wx.SizeEvent) -> None:
        self._scale_axes_content()
        self.prepare_axis_labels()
        self.canvas.draw_idle()
        event.Skip()

    def _on_canvas_draw(self, event: DrawEvent) -> None:
        if self._preparing_initial_layout:
            return
        changed = self._sync_subplot_left_gutter()
        changed = self._scale_axes_content() or changed
        if self.fit_axis_labels_on_resize:
            changed = self._fit_axis_labels(event.renderer) or changed
        if changed:
            if self.fit_axis_labels_on_resize:
                self.prepare_initial_layout()
            else:
                self.canvas.draw_idle()

    def _sync_subplot_left_gutter(self) -> bool:
        """Keep the left plot boundary at a fixed physical distance on resize."""
        figure_width = self.figure.get_figwidth()
        if math.isclose(figure_width, self._subplot_layout_figure_width):
            return False
        self._subplot_layout_figure_width = figure_width
        left = _left_subplot_boundary(self.figure)
        subplot_params = getattr(self.figure, "subplotpars")
        if math.isclose(subplot_params.left, left, abs_tol=1e-4):
            return False
        self.figure.subplots_adjust(left=left)
        subplot_params = getattr(self.figure, "subplotpars")
        if self._base_subplot_bounds is not None:
            _base_left, right, bottom, top = self._base_subplot_bounds
            self._base_subplot_bounds = (left, right, bottom, top)
        self._applied_subplot_bounds = (
            subplot_params.left,
            subplot_params.right,
            subplot_params.bottom,
            subplot_params.top,
        )
        return True

    def prepare_initial_layout(self) -> None:
        """Fit responsive content before the first frame is shown."""
        if not self.fit_axis_labels_on_resize:
            return
        self._preparing_initial_layout = True
        try:
            renderer = self.canvas.get_renderer()
            for _ in range(16):
                renderer.clear()
                self.figure.draw(renderer)
                changed = self._scale_axes_content()
                changed = self._fit_axis_labels(renderer) or changed
                if not changed:
                    self.canvas.draw()
                    return
            raise RuntimeError("Matplotlib axis-label layout did not converge")
        finally:
            self._preparing_initial_layout = False

    def prepare_axis_labels(self) -> None:
        """Restore fitted label offsets before axes are rendered or rebuilt."""
        if not self.fit_axis_labels_on_resize:
            return
        dpi = self.figure.dpi
        for axes, offset_points in self._x_axis_label_offset_points.items():
            if axes not in self.figure.axes:
                continue
            axes_bounds = axes.get_window_extent()
            if axes_bounds.width <= 0 or axes_bounds.height <= 0:
                continue
            label_y = -(
                offset_points * dpi / 72.0 / axes_bounds.height
            )
            if not math.isclose(
                axes.xaxis.label.get_position()[1], label_y, abs_tol=1e-4
            ):
                axes.xaxis.set_label_coords(0.5, label_y)

    def _scale_axes_content(self) -> bool:
        """Scale axis text and point markers without changing artist visibility."""
        figure_width, figure_height = self.figure.get_size_inches()
        width_scale = figure_width / self._reference_figure_size[0]
        height_scale = figure_height / self._reference_figure_size[1]
        scale = max(
            MINIMUM_CONTENT_SCALE,
            min(1.0, width_scale, height_scale),
        )

        changed = False
        if self.scale_axis_text_on_resize:
            axes_texts = {
                text
                for axes in self.figure.axes
                for text in _axes_label_texts(axes)
            }
            self._responsive_font_sizes = {
                text: size
                for text, size in self._responsive_font_sizes.items()
                if text in axes_texts
            }
            for text in axes_texts:
                original_size = self._responsive_font_sizes.setdefault(
                    text, text.get_fontsize()
                )
                size = original_size * scale
                if not math.isclose(text.get_fontsize(), size):
                    text.set_fontsize(size)
                    changed = True

        if self.scale_markers_on_resize:
            marker_lines = {
                line
                for axes in self.figure.axes
                for line in _axes_marker_lines(axes)
            }
            self._responsive_marker_sizes = {
                line: size
                for line, size in self._responsive_marker_sizes.items()
                if line in marker_lines
            }
            for line in marker_lines:
                original_size = self._responsive_marker_sizes.setdefault(
                    line, line.get_markersize()
                )
                size = original_size * scale
                if not math.isclose(line.get_markersize(), size):
                    line.set_markersize(size)
                    changed = True
        return changed
    def _fit_axis_labels(self, renderer: RendererBase) -> bool:
        """Fit decorations within the figure for single- or multi-axes plots."""
        axes_list = self.figure.axes
        if not axes_list:
            return False
        figure_bounds = cast(Bbox, getattr(self.figure, "bbox"))
        if figure_bounds.width <= 0 or figure_bounds.height <= 0:
            return False

        subplot_params = getattr(self.figure, "subplotpars")
        current_subplot_bounds = (
            subplot_params.left,
            subplot_params.right,
            subplot_params.bottom,
            subplot_params.top,
        )
        if self._base_subplot_bounds is None or (
            self._applied_subplot_bounds is not None
            and current_subplot_bounds != self._applied_subplot_bounds
        ):
            self._base_subplot_bounds = current_subplot_bounds
        padding = renderer.points_to_pixels(
            max(
                MINIMUM_AXIS_LABEL_GAP_PT,
                *(
                    max(axes.xaxis.labelpad, axes.yaxis.labelpad)
                    for axes in axes_list
                ),
            )
        )
        labels_changed = False
        axes_decorations: list[
            tuple[Bbox, list[Bbox], list[Bbox], Bbox | None]
        ] = []
        live_axes = set(axes_list)
        self._x_axis_label_offset_points = {
            axes: offset
            for axes, offset in self._x_axis_label_offset_points.items()
            if axes in live_axes
        }
        for axes in axes_list:
            axes_bounds = axes.get_window_extent(renderer)
            if axes_bounds.width <= 0 or axes_bounds.height <= 0:
                continue
            decoration_bounds: list[Bbox] = []
            vertical_decoration_bounds: list[Bbox] = []
            y_label_bounds = None
            x_tick_bounds = _axis_tick_bounds(axes.xaxis, renderer)
            y_tick_bounds = _axis_tick_bounds(axes.yaxis, renderer)
            if x_tick_bounds is not None:
                decoration_bounds.append(x_tick_bounds)
                vertical_decoration_bounds.append(x_tick_bounds)
            if y_tick_bounds is not None:
                decoration_bounds.append(y_tick_bounds)
                vertical_decoration_bounds.append(y_tick_bounds)

            x_label = axes.xaxis.label
            if x_label.get_visible() and x_label.get_text():
                if x_tick_bounds is not None:
                    label_bounds = x_label.get_window_extent(renderer)
                    label_padding = renderer.points_to_pixels(
                        max(MINIMUM_AXIS_LABEL_GAP_PT, axes.xaxis.labelpad)
                    )
                    label_top = (
                        min(x_tick_bounds.y0, axes_bounds.y0) - label_padding
                    )
                    label_y = (label_top - axes_bounds.y0) / axes_bounds.height
                    self._x_axis_label_offset_points[axes] = (
                        (axes_bounds.y0 - label_top) * 72.0 / self.figure.dpi
                    )
                    if not math.isclose(
                        x_label.get_position()[1], label_y, abs_tol=1e-4
                    ):
                        axes.xaxis.set_label_coords(0.5, label_y)
                        labels_changed = True
                    fitted_label_bounds = Bbox.from_bounds(
                        axes_bounds.x0
                        + axes_bounds.width * 0.5
                        - label_bounds.width * 0.5,
                        label_top - label_bounds.height,
                        label_bounds.width,
                        label_bounds.height,
                    )
                    decoration_bounds.append(fitted_label_bounds)
                    vertical_decoration_bounds.append(fitted_label_bounds)
                else:
                    label_bounds = x_label.get_window_extent(renderer)
                    decoration_bounds.append(label_bounds)
                    vertical_decoration_bounds.append(label_bounds)

            for label in (
                axes.yaxis.label,
                cast(Text, getattr(axes, "title")),
                axes.xaxis.get_offset_text(),
                axes.yaxis.get_offset_text(),
            ):
                if label.get_visible() and label.get_text():
                    label_bounds = label.get_window_extent(renderer)
                    decoration_bounds.append(label_bounds)
                    if label is axes.yaxis.label:
                        y_label_bounds = label_bounds
                    else:
                        vertical_decoration_bounds.append(label_bounds)
            legend = axes.get_legend()
            if legend is not None and legend.get_visible():
                legend_bounds = legend.get_window_extent(renderer)
                decoration_bounds.append(legend_bounds)
                vertical_decoration_bounds.append(legend_bounds)
            if decoration_bounds:
                axes_decorations.append(
                    (
                        cast(Bbox, axes_bounds),
                        decoration_bounds,
                        vertical_decoration_bounds,
                        # Python 3.9 compatibility: avoid runtime PEP 604 unions in cast().
                        cast(Optional[Bbox], y_label_bounds),
                    )
                )

        if not axes_decorations:
            return labels_changed

        decoration_bounds = [
            item
            for _, decorations, _, _ in axes_decorations
            for item in decorations
        ]
        bottom_edge = min(bounds.y0 for bounds, _, _, _ in axes_decorations)
        top_edge = max(bounds.y1 for bounds, _, _, _ in axes_decorations)
        bottom_overflow = max(
            max(0.0, bounds.y0 - min(item.y0 for item in decorations))
            for bounds, _, decorations, _ in axes_decorations
            if math.isclose(bounds.y0, bottom_edge, abs_tol=1e-4)
        )
        top_overflow = max(
            max(
                0.0,
                max(
                    item.y1
                    for item in (
                        *decorations,
                        *((y_label,) if y_label is not None else ()),
                    )
                )
                - bounds.y1,
            )
            for bounds, _, decorations, y_label in axes_decorations
            if math.isclose(bounds.y1, top_edge, abs_tol=1e-4)
        )
        left_overflow = max(
            0.0, padding - min(bounds.x0 for bounds in decoration_bounds)
        )
        right_overflow = max(
            0.0,
            max(bounds.x1 for bounds in decoration_bounds)
            - (figure_bounds.width - padding),
        )
        left = max(
            self._base_subplot_bounds[0],
            subplot_params.left + left_overflow / figure_bounds.width,
        )
        right = min(
            self._base_subplot_bounds[1],
            subplot_params.right - right_overflow / figure_bounds.width,
        )
        bottom = max(
            self._base_subplot_bounds[2],
            (bottom_overflow + padding) / figure_bounds.height,
        )
        top = min(
            self._base_subplot_bounds[3],
            1.0 - (top_overflow + padding) / figure_bounds.height,
        )
        left = min(0.45, left)
        right = max(0.55, right)
        bottom = min(0.45, bottom)
        top = max(0.55, top)

        subplot_params = getattr(self.figure, "subplotpars")
        margins_changed = (
            not math.isclose(subplot_params.left, left, abs_tol=1e-4)
            or not math.isclose(subplot_params.right, right, abs_tol=1e-4)
            or not math.isclose(subplot_params.bottom, bottom, abs_tol=1e-4)
            or not math.isclose(subplot_params.top, top, abs_tol=1e-4)
        )
        if margins_changed:
            self.figure.subplots_adjust(
                left=left,
                right=right,
                bottom=bottom,
                top=top,
            )
        subplot_params = getattr(self.figure, "subplotpars")
        self._applied_subplot_bounds = (
            subplot_params.left,
            subplot_params.right,
            subplot_params.bottom,
            subplot_params.top,
        )
        return labels_changed or margins_changed

    def _fit_canvas(self) -> None:
        host_size = self._canvas_host.GetClientSize()
        inset = self._canvas_host.FromDIP(self.canvas_inset_dip)
        bounds = _fit_canvas_bounds(
            host_size.width,
            host_size.height,
            (
                self.figure.get_figwidth() / self.figure.get_figheight()
                if self.preserve_aspect_ratio
                else None
            ),
            0,
            inset,
        )
        if bounds is None:
            return
        x, y, width, height = bounds
        self.canvas.SetSize(wx.Size(width, height))
        self.canvas.Move(wx.Point(x, y))


def _axes_label_texts(axes: Axes) -> tuple[Text, ...]:
    """Return axis titles, labels, and tick labels without touching data labels."""
    texts = [
        cast(Text, getattr(axes, "title")),
        axes.xaxis.label,
        axes.yaxis.label,
        axes.xaxis.get_offset_text(),
        axes.yaxis.get_offset_text(),
    ]
    for axis in (axes.xaxis, axes.yaxis):
        for tick in (*axis.get_major_ticks(), *axis.get_minor_ticks()):
            texts.extend((tick.label1, tick.label2))
    return tuple(texts)


def _left_subplot_boundary(figure: Figure) -> float:
    """Convert the panel's fixed physical gutter into a subplot fraction."""
    return min(PANEL_LEFT_GUTTER_INCHES / figure.get_figwidth(), 0.45)


def _axes_marker_lines(axes: Axes) -> tuple[Line2D, ...]:
    """Return data markers and axis tick marks for resize-aware sizing."""
    lines = [
        line
        for line in axes.lines
        if line.get_marker() not in (None, "", "None")
    ]
    for axis in (axes.xaxis, axes.yaxis):
        for tick in (*axis.get_major_ticks(), *axis.get_minor_ticks()):
            lines.extend((tick.tick1line, tick.tick2line))
    return tuple(lines)


def _axis_tick_bounds(axis: Axis, renderer: RendererBase) -> Bbox | None:
    """Return rendered bounds for visible tick labels and tick marks."""
    bounds = []
    view_min, view_max = sorted(axis.get_view_interval())
    for tick in (*axis.get_major_ticks(), *axis.get_minor_ticks()):
        if not view_min <= tick.get_loc() <= view_max:
            continue
        for label in (tick.label1, tick.label2):
            if label.get_visible() and label.get_text():
                bounds.append(label.get_window_extent(renderer))
        for line in (tick.tick1line, tick.tick2line):
            if line.get_visible():
                bounds.append(line.get_window_extent(renderer))
    return Bbox.union(bounds) if bounds else None


def _minimum_canvas_size(
    figure: Figure,
    dpi_scale_factor: float,
    *,
    preserve_aspect_ratio: bool = False,
) -> tuple[int, int]:
    """Return canvas minimum dimensions in device-independent pixels."""
    if not math.isfinite(dpi_scale_factor) or dpi_scale_factor <= 0.0:
        raise ValueError("dpi_scale_factor must be a finite positive number")

    preferred_width, preferred_height = _figure_size_in_dips(
        figure, dpi_scale_factor
    )
    minimum_height = max(
        MINIMUM_CANVAS_HEIGHT_DIP,
        MINIMUM_PREFERRED_HEIGHT_FRACTION * preferred_height,
    )
    if not preserve_aspect_ratio:
        return MINIMUM_CANVAS_WIDTH_DIP, math.ceil(minimum_height)
    scale = max(
        MINIMUM_CANVAS_WIDTH_DIP / preferred_width,
        minimum_height / preferred_height,
    )
    return (
        math.ceil(preferred_width * scale),
        math.ceil(preferred_height * scale),
    )


def _preferred_canvas_size(figure: Figure, dpi_scale_factor: float) -> wx.Size:
    """Return preferred renderer dimensions converted to logical pixels."""
    width, height = _figure_size_in_dips(figure, dpi_scale_factor)
    return wx.Size(math.ceil(width), math.ceil(height))


def _figure_size_in_dips(
    figure: Figure,
    dpi_scale_factor: float,
) -> tuple[float, float]:
    """Convert the figure's physical renderer size to device-independent pixels."""
    width_inches, height_inches = figure.get_size_inches()
    width = float(width_inches) * figure.dpi / dpi_scale_factor
    height = float(height_inches) * figure.dpi / dpi_scale_factor
    if not all(math.isfinite(value) and value > 0.0 for value in (width, height)):
        raise ValueError("figure dimensions and dpi must be finite and positive")
    return width, height


def _validate_canvas_size(size: tuple[int, int]) -> None:
    if len(size) != 2 or any(
        not isinstance(value, int) or isinstance(value, bool) or value <= 0
        for value in size
    ):
        raise ValueError("minimum_canvas_size must contain two positive integers")


def _fit_canvas_bounds(
    host_width: int,
    host_height: int,
    figure_aspect: float | None,
    top_offset: int,
    inset: int,
) -> tuple[int, int, int, int] | None:
    """Fit and center a figure-aspect canvas within the host."""
    if host_width <= 0 or host_height <= 0:
        return None
    available_width = host_width - 2 * inset
    available_height = host_height - top_offset - 2 * inset
    if available_width <= 0 or available_height <= 0:
        return None

    if figure_aspect is None:
        return inset, top_offset + inset, available_width, available_height

    width = min(available_width, math.floor(available_height * figure_aspect))
    height = min(available_height, math.floor(width / figure_aspect))
    x = inset + (available_width - width) // 2
    y = top_offset + inset + (available_height - height) // 2
    return x, y, width, height


class TimeSeriesMatplotlibWxAggPanel(MatplotlibWxAggPanel):
    """Matplotlib panel with a keyed, multi-axes plot-element controller."""

    def __init__(
        self,
        parent: wx.Window,
        figure: Figure,
        *,
        preserve_aspect_ratio: bool = False,
        minimum_canvas_size: tuple[int, int] | None = None,
        canvas_inset_dip: int = CANVAS_INSET_DIP,
        scale_axis_text_on_resize: bool = False,
        scale_markers_on_resize: bool = True,
        fit_axis_labels_on_resize: bool = True,
    ) -> None:
        super().__init__(
            parent,
            figure,
            preserve_aspect_ratio=preserve_aspect_ratio,
            minimum_canvas_size=minimum_canvas_size,
            canvas_inset_dip=canvas_inset_dip,
            scale_axis_text_on_resize=scale_axis_text_on_resize,
            scale_markers_on_resize=scale_markers_on_resize,
            fit_axis_labels_on_resize=fit_axis_labels_on_resize,
        )
        self.plot_controller: TimeSeriesPlotController = (
            TimeSeriesPlotController.for_figure(figure)
        )
        self._cursor_blitter = _CursorBlitter(self.canvas)
        self._cursor_blitter_connection_id = self.canvas.mpl_connect(
            "draw_event",
            self._capture_animated_cursors,
        )

    def update_plot_elements(
        self, elements: Sequence[TimeSeriesPlotElement]
    ) -> dict[str, Artist]:
        """Create or update declared plot elements without touching other keys."""
        return self.plot_controller.update(elements)

    def sync_plot_elements(
        self, elements: Sequence[TimeSeriesPlotElement]
    ) -> dict[str, Artist]:
        """Make the declared elements the complete plot content."""
        return self.plot_controller.sync(elements)

    def redraw_animated_cursors(self) -> bool:
        """Redraw animated cursor artists without rendering the full figure."""
        return self._cursor_blitter.redraw()

    def _capture_animated_cursors(self, _event: DrawEvent) -> None:
        self._cursor_blitter.capture()

    def _on_window_destroy(self, event: wx.WindowDestroyEvent) -> None:
        if event.GetWindow() is self:
            self.canvas.mpl_disconnect(self._cursor_blitter_connection_id)
            self._cursor_blitter.clear()
        super()._on_window_destroy(event)
