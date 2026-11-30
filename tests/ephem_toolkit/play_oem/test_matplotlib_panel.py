"""Tests for the Play-OEM wx Matplotlib panel."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any, cast

import pytest
import wx
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Circle

from ephem_toolkit.play_oem.widgets.matplotlib_panel import (
    PANEL_LEFT_GUTTER_INCHES,
    PANEL_SUBPLOT_BOTTOM,
    PANEL_SUBPLOT_HSPACE,
    PANEL_SUBPLOT_RIGHT,
    PANEL_SUBPLOT_TOP,
    PANEL_SUBPLOT_WSPACE,
    MatplotlibWxAggPanel,
    TimeSeriesMatplotlibWxAggPanel,
    _fit_canvas_bounds,
    _left_subplot_boundary,
    _minimum_canvas_size,
)


@pytest.fixture
def wx_app() -> Iterator[Any]:
    if not wx.App.IsDisplayAvailable():
        pytest.skip("wx display is not available")
    app = wx.App.Get() or wx.App(False)
    yield app


@pytest.mark.parametrize(
    ("figsize", "dpi_scale_factor", "expected_minimum"),
    [
        ((8.0, 4.5), 1.0, (480, 270)),
        ((5.0, 4.5), 1.0, (320, 288)),
        ((8.0, 6.0), 2.0, (320, 240)),
    ],
)
def test_minimum_canvas_size_preserves_figure_aspect_and_floors(
    figsize: tuple[float, float],
    dpi_scale_factor: float,
    expected_minimum: tuple[int, int],
) -> None:
    figure = Figure(figsize=figsize, dpi=100)

    minimum = _minimum_canvas_size(
        figure,
        dpi_scale_factor,
        preserve_aspect_ratio=True,
    )

    assert minimum == expected_minimum
    assert minimum[0] / minimum[1] == pytest.approx(figsize[0] / figsize[1], abs=0.01)
    assert minimum[0] >= 320
    assert minimum[1] >= 240


@pytest.mark.parametrize(
    ("dpi_scale_factor", "expected_minimum"),
    [(1.0, (320, 270)), (2.0, (320, 240))],
)
def test_flexible_canvas_minimum_keeps_height_floor_without_pairing_width(
    dpi_scale_factor: float,
    expected_minimum: tuple[int, int],
) -> None:
    figure = Figure(figsize=(8.0, 4.5), dpi=100)

    minimum = _minimum_canvas_size(
    figure,
    dpi_scale_factor,
    preserve_aspect_ratio=False,
    )

    assert minimum == expected_minimum


def test_fit_canvas_bounds_centers_and_preserves_aspect() -> None:
    bounds = _fit_canvas_bounds(
        host_width=1000,
        host_height=500,
        figure_aspect=16 / 9,
        top_offset=0,
        inset=8,
    )

    assert bounds is not None
    x, y, width, height = bounds
    assert width / height == pytest.approx(16 / 9, abs=0.01)
    assert x > 8
    assert y >= 8
    assert x + width <= 992
    assert y + height <= 492


def test_fit_canvas_bounds_fills_available_area_without_aspect_constraint() -> None:
    bounds = _fit_canvas_bounds(
        host_width=1000,
        host_height=500,
        figure_aspect=None,
        top_offset=0,
        inset=8,
    )

    assert bounds == (8, 8, 984, 484)


def test_fit_canvas_bounds_ignores_nonpositive_host_area() -> None:
    assert _fit_canvas_bounds(0, 700, 16 / 9, 40, 8) is None
    assert _fit_canvas_bounds(100, 40, 16 / 9, 40, 8) is None


def test_panel_owns_canvas_without_toolbar(wx_app: Any) -> None:
    frame = wx.Frame(None)
    figure = Figure(figsize=(4.0, 3.0), dpi=100)
    figure.add_subplot(111)
    figure.subplots_adjust(left=0.2, right=0.8)

    panel = MatplotlibWxAggPanel(frame, figure)

    assert panel.figure is figure
    assert panel.canvas.figure is figure
    assert panel.canvas.GetParent() is not None
    assert panel.toolbar is None
    assert panel.fit_axis_labels_on_resize is True
    assert panel.scale_markers_on_resize is True
    assert figure.subplotpars.left == pytest.approx(
        _left_subplot_boundary(figure)
    )
    assert figure.subplotpars.right == pytest.approx(PANEL_SUBPLOT_RIGHT)
    assert panel.GetMinSize().width >= 320
    frame.Destroy()


def test_time_series_panel_redraws_animated_cursors(wx_app: Any) -> None:
    frame = wx.Frame(None)
    figure = Figure(figsize=(4.0, 3.0), dpi=100)
    axes = figure.add_subplot(111)
    axes.plot([0.0, 1.0], [0.0, 1.0])
    cursor = axes.axvline(0.0, animated=True)
    panel = TimeSeriesMatplotlibWxAggPanel(frame, figure)
    try:
        panel.canvas.draw()
        cursor.set_xdata([0.5, 0.5])
        assert panel.redraw_animated_cursors()
    finally:
        frame.Destroy()


def test_panel_takes_over_constrained_layout_and_subplot_spacing(
    wx_app: Any,
) -> None:
    frame = wx.Frame(None)
    figure = Figure(figsize=(4.0, 3.0), dpi=100, constrained_layout=True)
    figure.subplots(2, 1)

    MatplotlibWxAggPanel(frame, figure)

    assert figure.get_layout_engine() is None
    assert figure.subplotpars.left == pytest.approx(
        _left_subplot_boundary(figure)
    )
    assert figure.subplotpars.right == pytest.approx(PANEL_SUBPLOT_RIGHT)
    assert figure.subplotpars.bottom == pytest.approx(PANEL_SUBPLOT_BOTTOM)
    assert figure.subplotpars.top == pytest.approx(PANEL_SUBPLOT_TOP)
    assert figure.subplotpars.wspace == pytest.approx(PANEL_SUBPLOT_WSPACE)
    assert figure.subplotpars.hspace == pytest.approx(PANEL_SUBPLOT_HSPACE)
    frame.Destroy()


def test_panel_clears_figure_artists_when_destroyed(wx_app: Any) -> None:
    frame = wx.Frame(None)
    figure = Figure(figsize=(4.0, 3.0), dpi=100)
    axes = figure.add_subplot(111)
    axes.plot([0, 1], [0, 1], marker="o", label="Line")
    axes.scatter([0.5], [0.5], label="Point")
    axes.add_patch(Circle((0.5, 0.5), 0.1))
    axes.set_title("Title")
    axes.set_xlabel("X")
    axes.set_ylabel("Y")
    axes.grid(True)
    axes.annotate("Callout", (0.5, 0.5))
    axes.legend()
    image = axes.imshow([[0, 1], [1, 0]])
    figure.colorbar(image, ax=axes)

    panel = MatplotlibWxAggPanel(frame, figure)
    assert len(figure.axes) == 2

    panel.Destroy()
    wx.Yield()

    assert figure.axes == []
    assert figure.legends == []
    assert figure.artists == []
    frame.Destroy()


def test_panel_redraws_synchronously_when_layout_changes() -> None:
    calls: list[str] = []
    fit_calls = 0

    def fit_axis_labels(_renderer: Any) -> bool:
        nonlocal fit_calls
        fit_calls += 1
        return fit_calls == 1

    panel_state = SimpleNamespace(
        _preparing_initial_layout=False,
        fit_axis_labels_on_resize=True,
        scale_axis_text_on_resize=False,
        scale_markers_on_resize=False,
        _sync_subplot_left_gutter=lambda: False,
        _scale_axes_content=lambda: False,
        _fit_axis_labels=fit_axis_labels,
        prepare_initial_layout=lambda: calls.append("prepare"),
        canvas=SimpleNamespace(draw_idle=lambda: calls.append("draw_idle")),
    )
    event = SimpleNamespace(renderer=object())

    MatplotlibWxAggPanel._on_canvas_draw(
        cast(Any, panel_state),
        cast(Any, event),
    )

    assert calls == ["prepare"]

    MatplotlibWxAggPanel._on_canvas_draw(
        cast(Any, panel_state),
        cast(Any, event),
    )
    assert calls == ["prepare"]


@pytest.mark.parametrize(
    ("scale_axis_text", "scale_markers"),
    [(True, True), (True, False), (False, True), (False, False)],
)
def test_panel_optionally_scales_axis_text_and_markers_without_hiding_them(
    scale_axis_text: bool,
    scale_markers: bool,
) -> None:
    figure = Figure(figsize=(4.0, 3.0), dpi=100)
    axes = figure.add_subplot(111)
    axes.set_xlabel("Longitude (deg)", fontsize=12)
    hidden_tick_label = axes.get_xticklabels()[0]
    hidden_tick_label.set_visible(False)
    visible_tick_label = axes.get_xticklabels()[1]
    marker, = axes.plot([0, 1], [0, 1], marker="o", markersize=10)
    panel_state = SimpleNamespace(
        figure=figure,
        _reference_figure_size=(4.0, 3.0),
        _responsive_font_sizes={},
        _responsive_marker_sizes={},
        scale_axis_text_on_resize=scale_axis_text,
        scale_markers_on_resize=scale_markers,
    )
    figure.set_size_inches(2.0, 1.5, forward=False)

    assert MatplotlibWxAggPanel._scale_axes_content(cast(Any, panel_state)) is (
        scale_axis_text or scale_markers
    )
    assert axes.xaxis.label.get_fontsize() == pytest.approx(
        7.2 if scale_axis_text else 12.0
    )
    assert visible_tick_label.get_fontsize() == pytest.approx(
        6.0 if scale_axis_text else 10.0
    )
    assert marker.get_markersize() == pytest.approx(
        6.0 if scale_markers else 10.0
    )
    assert hidden_tick_label.get_visible() is False
    assert visible_tick_label.get_visible() is True


def test_panel_fits_axis_labels_and_ticks_inside_compact_canvas() -> None:
    figure = Figure(figsize=(8.0, 2.0), dpi=100)
    axes = figure.add_subplot(111)
    axes.set_box_aspect(0.5)
    axes.set_xlim(-180, 180)
    axes.set_xticks(range(-180, 181, 60))
    axes.set_xlabel("Longitude (deg)")
    axes.set_ylabel("Geodetic latitude (deg)", labelpad=8.0)
    figure.subplots_adjust(left=0.08, right=0.98, bottom=0.08, top=0.95)
    canvas = FigureCanvasAgg(figure)
    panel_state = SimpleNamespace(
        figure=figure,
        canvas=canvas,
        _base_subplot_bounds=None,
        _applied_subplot_bounds=None,
        _x_axis_label_offset_points={},
        _responsive_font_sizes={},
        _responsive_marker_sizes={},
        _reference_figure_size=(8.0, 2.0),
        _preparing_initial_layout=False,
        fit_axis_labels_on_resize=True,
        scale_axis_text_on_resize=False,
        scale_markers_on_resize=False,
    )
    def scale_axes_content() -> bool:
        return MatplotlibWxAggPanel._scale_axes_content(cast(Any, panel_state))

    def fit_axis_labels(renderer: Any) -> bool:
        return MatplotlibWxAggPanel._fit_axis_labels(
            cast(Any, panel_state), renderer
        )

    panel_state._scale_axes_content = scale_axes_content
    panel_state._fit_axis_labels = fit_axis_labels
    MatplotlibWxAggPanel.prepare_initial_layout(cast(Any, panel_state))

    renderer = canvas.get_renderer()
    decorations = [
        axes.xaxis.label,
        axes.yaxis.label,
        *axes.get_xticklabels(),
        *axes.get_yticklabels(),
    ]
    for tick in (*axes.xaxis.get_major_ticks(), *axes.yaxis.get_major_ticks()):
        decorations.extend((tick.tick1line, tick.tick2line))
    for decoration in decorations:
        if decoration.get_visible():
            bounds = decoration.get_window_extent(renderer)
            assert bounds.x0 >= 0
            assert bounds.y0 >= 0
            assert bounds.x1 <= figure.bbox.width
            assert bounds.y1 <= figure.bbox.height

    x_tick_bottom = min(
        line.get_window_extent(renderer).y0
        for tick in (*axes.xaxis.get_major_ticks(), *axes.xaxis.get_minor_ticks())
        for line in (tick.tick1line, tick.tick2line)
        if line.get_visible()
    )
    x_label_bounds = axes.xaxis.label.get_window_extent(renderer)
    assert x_tick_bottom - x_label_bounds.y1 >= renderer.points_to_pixels(8.0) - 1

    y_tick_left = min(
        label.get_window_extent(renderer).x0
        for tick in (*axes.yaxis.get_major_ticks(), *axes.yaxis.get_minor_ticks())
        for label in (tick.label1, tick.label2)
        if label.get_visible() and label.get_text()
    )
    y_label_bounds = axes.yaxis.label.get_window_extent(renderer)
    assert y_tick_left - y_label_bounds.x1 >= renderer.points_to_pixels(8.0) - 1

    first_axes_bounds = axes.get_window_extent(renderer).bounds
    first_label_size = axes.xaxis.label.get_fontsize()
    axes.clear()
    axes.set_box_aspect(0.5)
    axes.set_xlim(-180, 180)
    axes.set_xticks(range(-180, 181, 60))
    axes.set_xticklabels(["120° E", "180°", "120° W", "60° W", "0°", "60° E", "120° E"])
    axes.set_xlabel("Longitude (deg)")
    axes.set_ylabel("Geodetic latitude (deg)", labelpad=8.0)
    figure.subplots_adjust(left=0.08, right=0.98)
    MatplotlibWxAggPanel.prepare_axis_labels(cast(Any, panel_state))
    canvas.draw()

    assert axes.xaxis.label.get_fontsize() == pytest.approx(first_label_size)
    assert axes.get_window_extent(canvas.get_renderer()).bounds == pytest.approx(
        first_axes_bounds
    )
    assert axes.xaxis.label.get_visible() is True
    assert axes.xaxis.label.get_window_extent(canvas.get_renderer()).y0 >= 0


def test_panel_fits_labels_and_ticks_for_multiple_axes() -> None:
    figure = Figure(figsize=(8.0, 2.4), dpi=100)
    speed_axes, altitude_axes = figure.subplots(2, 1, sharex=True)
    speed_axes.set_ylabel("Speed (km/s)")
    altitude_axes.set_ylabel("Altitude (km)")
    altitude_axes.set_xlabel("Time (s)")
    figure.subplots_adjust(left=0.08, right=0.98, bottom=0.08, top=0.95)
    canvas = FigureCanvasAgg(figure)
    panel_state = SimpleNamespace(
        figure=figure,
        canvas=canvas,
        _base_subplot_bounds=None,
        _applied_subplot_bounds=None,
        _x_axis_label_offset_points={},
        _responsive_font_sizes={},
        _responsive_marker_sizes={},
        _reference_figure_size=(8.0, 2.4),
        _preparing_initial_layout=False,
        fit_axis_labels_on_resize=True,
        scale_axis_text_on_resize=False,
        scale_markers_on_resize=False,
    )
    panel_state._scale_axes_content = lambda: MatplotlibWxAggPanel._scale_axes_content(
        cast(Any, panel_state)
    )
    panel_state._fit_axis_labels = (
        lambda renderer: MatplotlibWxAggPanel._fit_axis_labels(
            cast(Any, panel_state), renderer
        )
    )

    MatplotlibWxAggPanel.prepare_initial_layout(cast(Any, panel_state))

    renderer = canvas.get_renderer()
    decorations = []
    for axes in figure.axes:
        decorations.extend(
            [
                axes.xaxis.label,
                axes.yaxis.label,
                *axes.get_xticklabels(),
                *axes.get_yticklabels(),
            ]
        )
        for tick in (*axes.xaxis.get_major_ticks(), *axes.yaxis.get_major_ticks()):
            decorations.extend((tick.tick1line, tick.tick2line))
    for decoration in decorations:
        if decoration.get_visible():
            bounds = decoration.get_window_extent(renderer)
            assert bounds.x0 >= 0
            assert bounds.y0 >= 0
            assert bounds.x1 <= figure.bbox.width
            assert bounds.y1 <= figure.bbox.height


def test_panel_ignores_out_of_view_ticks_when_fitting_width() -> None:
    figure = Figure(figsize=(9.0, 5.0), dpi=100)
    axes = figure.add_subplot(111)
    axes.set_ylabel("Elevation (degrees)")
    axes.set_xlabel("UTC")
    axes.set_xticks(range(5))
    axes.set_xticklabels(
        [f"2026-07-07\n{hour:02}:00" for hour in range(6, 11)]
    )
    axes.set_xlim(0.2, 3.8)
    figure.subplots_adjust(
        left=PANEL_LEFT_GUTTER_INCHES / figure.get_figwidth(),
        right=PANEL_SUBPLOT_RIGHT,
    )
    canvas = FigureCanvasAgg(figure)
    panel_state = SimpleNamespace(
        figure=figure,
        canvas=canvas,
        _base_subplot_bounds=None,
        _applied_subplot_bounds=None,
        _x_axis_label_offset_points={},
        _responsive_font_sizes={},
        _responsive_marker_sizes={},
        _reference_figure_size=(9.0, 5.0),
        _preparing_initial_layout=False,
        fit_axis_labels_on_resize=True,
        scale_axis_text_on_resize=False,
        scale_markers_on_resize=False,
    )
    panel_state._scale_axes_content = lambda: MatplotlibWxAggPanel._scale_axes_content(
        cast(Any, panel_state)
    )
    panel_state._fit_axis_labels = (
        lambda renderer: MatplotlibWxAggPanel._fit_axis_labels(
            cast(Any, panel_state), renderer
        )
    )

    MatplotlibWxAggPanel.prepare_initial_layout(cast(Any, panel_state))

    axes_width = axes.get_window_extent(canvas.get_renderer()).width
    assert axes_width / figure.bbox.width > 0.86


def test_panel_aligns_y_axes_across_different_tick_label_widths() -> None:
    axes_left_positions = []
    for ylabel, yticks, figsize in (
        ("Speed (km/s)", (7.40, 7.425, 7.45), (8.0, 4.0)),
        ("Altitude (km)", (830, 840, 850, 860), (9.0, 4.0)),
    ):
        figure = Figure(figsize=figsize, dpi=100)
        axes = figure.add_subplot(111)
        axes.set_ylabel(ylabel)
        axes.set_yticks(yticks)
        figure.subplots_adjust(
            left=PANEL_LEFT_GUTTER_INCHES / figure.get_figwidth(),
            right=PANEL_SUBPLOT_RIGHT,
        )
        canvas = FigureCanvasAgg(figure)
        panel_state = SimpleNamespace(
            figure=figure,
            canvas=canvas,
            _base_subplot_bounds=None,
            _applied_subplot_bounds=None,
            _x_axis_label_offset_points={},
            _responsive_font_sizes={},
            _responsive_marker_sizes={},
            _reference_figure_size=tuple(figure.get_size_inches()),
            _preparing_initial_layout=False,
            fit_axis_labels_on_resize=True,
            scale_axis_text_on_resize=False,
            scale_markers_on_resize=False,
        )
        panel_state._scale_axes_content = (
            lambda state=panel_state: MatplotlibWxAggPanel._scale_axes_content(
                cast(Any, state)
            )
        )
        panel_state._fit_axis_labels = (
            lambda renderer, state=panel_state: MatplotlibWxAggPanel._fit_axis_labels(
                cast(Any, state), renderer
            )
        )

        MatplotlibWxAggPanel.prepare_initial_layout(cast(Any, panel_state))
        axes_left_positions.append(
            axes.get_window_extent(canvas.get_renderer()).x0
        )

    assert axes_left_positions[0] == pytest.approx(axes_left_positions[1])
    assert axes_left_positions[0] == pytest.approx(
        PANEL_LEFT_GUTTER_INCHES * 100
    )


def test_panel_keeps_left_gutter_fixed_when_figure_width_changes() -> None:
    figure = Figure(figsize=(8.0, 4.0), dpi=100)
    figure.subplots_adjust(left=PANEL_LEFT_GUTTER_INCHES / 8.0)
    panel_state = SimpleNamespace(
        figure=figure,
        _subplot_layout_figure_width=8.0,
        _base_subplot_bounds=(1 / 8.0, 0.995, 0.02, 0.995),
        _applied_subplot_bounds=(
            figure.subplotpars.left,
            figure.subplotpars.right,
            figure.subplotpars.bottom,
            figure.subplotpars.top,
        ),
    )
    figure.set_size_inches(10.0, 4.0, forward=False)

    changed = MatplotlibWxAggPanel._sync_subplot_left_gutter(
        cast(Any, panel_state)
    )

    assert changed
    assert figure.subplotpars.left * figure.get_figwidth() == pytest.approx(
        PANEL_LEFT_GUTTER_INCHES
    )


def test_panel_fits_external_axis_legend_and_releases_its_space() -> None:
    figure = Figure(figsize=(5.0, 4.5), dpi=100)
    axes = figure.add_subplot(111)
    for index in range(7):
        axes.plot([0, 1], [index, index + 1], label=f"Pass {index}")
    figure.subplots_adjust(left=0.08, right=0.98)
    canvas = FigureCanvasAgg(figure)
    panel_state = SimpleNamespace(
        figure=figure,
        canvas=canvas,
        _base_subplot_bounds=None,
        _applied_subplot_bounds=None,
        _x_axis_label_offset_points={},
        _responsive_font_sizes={},
        _responsive_marker_sizes={},
        _reference_figure_size=(5.0, 4.5),
        _preparing_initial_layout=False,
        fit_axis_labels_on_resize=True,
        scale_axis_text_on_resize=False,
        scale_markers_on_resize=False,
    )
    panel_state._scale_axes_content = lambda: MatplotlibWxAggPanel._scale_axes_content(
        cast(Any, panel_state)
    )
    panel_state._fit_axis_labels = (
        lambda renderer: MatplotlibWxAggPanel._fit_axis_labels(
            cast(Any, panel_state), renderer
        )
    )

    MatplotlibWxAggPanel.prepare_initial_layout(cast(Any, panel_state))
    initial_bottom = figure.subplotpars.bottom
    legend = axes.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.04),
        ncol=1,
    )
    legend.set_in_layout(False)
    MatplotlibWxAggPanel.prepare_initial_layout(cast(Any, panel_state))

    renderer = canvas.get_renderer()
    legend_bounds = legend.get_window_extent(renderer)
    axes_bounds = axes.get_window_extent(renderer)
    assert figure.subplotpars.bottom > initial_bottom
    assert legend_bounds.y0 >= 0
    assert legend_bounds.y1 <= figure.bbox.height
    assert legend_bounds.y1 < axes_bounds.y0

    legend.remove()
    MatplotlibWxAggPanel.prepare_initial_layout(cast(Any, panel_state))
    assert figure.subplotpars.bottom == pytest.approx(initial_bottom)


def test_panel_applies_custom_canvas_inset(wx_app: Any) -> None:
    frame = wx.Frame(None, size=(640, 480))
    figure = Figure(figsize=(4.0, 3.0), dpi=100)
    axes = figure.add_subplot(111)
    axes.set_xlim(-180, 180)
    axes.set_xticks((-180, -90, 0, 90, 180))
    axes.set_xticklabels(
        ("180° W", "90° W", "0°", "90° E", "180° E")
    )
    axes.set_xlabel("Longitude (deg)")
    axes.set_ylabel("Geodetic latitude (deg)")
    panel = MatplotlibWxAggPanel(
        frame,
        figure,
        minimum_canvas_size=(1, 1),
        canvas_inset_dip=2,
    )
    frame.SetSizer(wx.BoxSizer(wx.VERTICAL))
    frame.GetSizer().Add(panel, 1, wx.EXPAND)
    frame.Show()
    wx_app.Yield()
    panel.canvas.draw()
    renderer = panel.canvas.get_renderer()
    decorations = (
        axes.xaxis.label,
        axes.yaxis.label,
        *axes.get_xticklabels(),
        *axes.get_yticklabels(),
    )
    for decoration in decorations:
        if decoration.get_visible() and decoration.get_text():
            bounds = decoration.get_window_extent(renderer)
            assert bounds.x0 >= 0
            assert bounds.y0 >= 0
            assert bounds.x1 <= figure.bbox.width
            assert bounds.y1 <= figure.bbox.height

    panel._fit_canvas()
    inset = panel._canvas_host.FromDIP(2)
    host_size = panel._canvas_host.GetClientSize()
    canvas_size = panel.canvas.GetSize()

    assert canvas_size.width == host_size.width - 2 * inset
    assert canvas_size.height == host_size.height - 2 * inset
    assert (
        panel.GetMinSize().width
        == panel.canvas.GetMinSize().width + 2 * inset
    )
    frame.Destroy()


def test_panel_canvas_remains_aspect_fitted_when_resized(wx_app: Any) -> None:
    frame = wx.Frame(None, size=(1000, 700))
    panel = MatplotlibWxAggPanel(
        frame,
        Figure(figsize=(16.0, 9.0), dpi=100),
        preserve_aspect_ratio=True,
    )
    sizer = wx.BoxSizer(wx.VERTICAL)
    sizer.Add(panel, 1, wx.EXPAND)
    frame.SetSizer(sizer)
    frame.Show()

    for size in ((1000, 700), (800, 600)):
        frame.SetSize(size)
        frame.Layout()
        wx_app.Yield()
        panel._fit_canvas()
        canvas_size = panel.canvas.GetSize()
        host_size = panel._canvas_host.GetClientSize()

        assert canvas_size.width / canvas_size.height == pytest.approx(
            16 / 9, abs=0.01
        )
        assert canvas_size.width <= host_size.width
        assert canvas_size.height <= host_size.height

    frame.Destroy()


def test_panel_canvas_resizes_freely_and_keeps_minimum_height(wx_app: Any) -> None:
    frame = wx.Frame(None, size=(1000, 700))
    panel = MatplotlibWxAggPanel(
        frame,
        Figure(figsize=(16.0, 9.0), dpi=100),
        preserve_aspect_ratio=False,
    )
    sizer = wx.BoxSizer(wx.VERTICAL)
    sizer.Add(panel, 1, wx.EXPAND)
    frame.SetSizer(sizer)
    frame.Show()
    wx_app.Yield()

    panel._fit_canvas()
    host_size = panel._canvas_host.GetClientSize()
    canvas_size = panel.canvas.GetSize()

    assert panel.minimum_canvas_size == (320, 270)
    assert canvas_size.width == host_size.width - 16
    assert canvas_size.height == host_size.height - 16
    assert canvas_size.width / canvas_size.height != pytest.approx(16 / 9)

    frame.Destroy()
