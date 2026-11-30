"""Tests for declarative multi-axes time-series plot rendering."""

from __future__ import annotations

import numpy as np
from matplotlib.collections import PathCollection
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import PathPatch, Polygon
from matplotlib.text import Annotation, Text

from ephem_toolkit.play_oem.widgets import (
    TimeSeriesPlotController,
    TimeSeriesPlotElement,
)


def test_controller_reconciles_supported_plot_elements_across_axes() -> None:
    figure = Figure()
    first, second = figure.subplots(2, 1)
    mappable = first.imshow(np.arange(4).reshape(2, 2))
    controller = TimeSeriesPlotController.for_figure(figure)

    rendered = controller.sync(
        (
            TimeSeriesPlotElement(
                "line",
                0,
                "line",
                (np.array((0.0, 1.0)), np.array((2.0, 3.0))),
                {"color": "tab:blue", "label": "series"},
            ),
            TimeSeriesPlotElement(
                "path",
                1,
                "path",
                (
                    np.array(((0.0, 1.0), (1.0, 2.0))),
                    np.array((1, 2), dtype=np.uint8),
                ),
                {"edgecolor": "tab:orange", "facecolor": "none"},
            ),
            TimeSeriesPlotElement(
                "polygon",
                0,
                "polygon",
                np.array(((0.0, 0.0), (1.0, 0.0), (1.0, 1.0))),
                {"facecolor": "tab:green", "alpha": 0.3},
            ),
            TimeSeriesPlotElement(
                "scatter",
                1,
                "scatter",
                np.array(((0.0, 0.0), (1.0, 1.0))),
                {"c": "tab:red"},
            ),
            TimeSeriesPlotElement(
                "text",
                0,
                "text",
                ("Empty", (0.5, 0.5)),
                {"ha": "center"},
            ),
            TimeSeriesPlotElement(
                "annotation",
                1,
                "annotation",
                ("Callout", (0.5, 0.5)),
                {"xycoords": "axes fraction"},
            ),
            TimeSeriesPlotElement("title", 0, "title", "Profile"),
            TimeSeriesPlotElement("xlabel", 1, "xlabel", "Time"),
            TimeSeriesPlotElement("ylabel", 0, "ylabel", "Value"),
            TimeSeriesPlotElement(
                "ticks",
                0,
                "ticks",
                (0.0, 0.5, 1.0),
                {"axis": "x"},
            ),
            TimeSeriesPlotElement("grid", 0, "grid", True, {"alpha": 0.25}),
            TimeSeriesPlotElement("legend", 0, "legend", None, {"loc": "upper left"}),
            TimeSeriesPlotElement(
                "colorbar",
                0,
                "colorbar",
                mappable,
                {"label": "Intensity"},
            ),
        )
    )

    assert len(figure.axes) == 3
    assert len(first.lines) == 1
    assert isinstance(rendered["path"], PathPatch)
    assert isinstance(rendered["polygon"], Polygon)
    assert isinstance(rendered["scatter"], PathCollection)
    assert isinstance(rendered["text"], Text)
    assert isinstance(rendered["annotation"], Annotation)
    assert first.get_title() == "Profile"
    assert first.get_ylabel() == "Value"
    assert second.get_xlabel() == "Time"
    assert first.get_legend() is not None
    assert controller._colorbars["colorbar"].ax.get_ylabel() == "Intensity"

    controller.sync(
        (
            TimeSeriesPlotElement(
                "line",
                0,
                "line",
                (np.array((0.0, 2.0)), np.array((1.0, 4.0))),
                {"color": "tab:purple", "label": "series"},
            ),
        )
    )

    assert len(figure.axes) == 2
    assert first.lines[0].get_ydata().tolist() == [1.0, 4.0]
    assert not first.patches
    assert len(second.collections) == 0
    assert first.get_title() == ""
    assert first.get_ylabel() == ""
    assert second.get_xlabel() == ""
    assert first.get_legend() is None

    controller.release()

    assert controller._plot_axes == ()
    assert not hasattr(figure, "_play_oem_time_series_controller")
    assert len(first.lines) == 0


def test_controller_updates_elements_without_dropping_other_keys() -> None:
    figure = Figure()
    first, second = figure.subplots(2, 1)
    controller = TimeSeriesPlotController.for_figure(figure)
    initial = controller.update(
        (
            TimeSeriesPlotElement("title", first, "title", "Profile"),
            TimeSeriesPlotElement(
                "cursor",
                second,
                "line",
                ((0.0, 0.0), (0.0, 1.0)),
                {"transform": second.get_xaxis_transform()},
            ),
            TimeSeriesPlotElement(
                "x-limits",
                second,
                "xlim",
                (0.0, 10.0),
            ),
        )
    )
    cursor = initial["cursor"]
    assert isinstance(cursor, Line2D)

    updated = controller.update(
        (
            TimeSeriesPlotElement(
                "cursor",
                second,
                "line",
                ((5.0, 5.0), (0.0, 1.0)),
                {"visible": False},
            ),
        )
    )

    assert updated["cursor"] is cursor
    assert list(cursor.get_xdata()) == [5.0, 5.0]
    assert not cursor.get_visible()
    assert first.get_title() == "Profile"
    assert second.get_xlim() == (0.0, 10.0)
