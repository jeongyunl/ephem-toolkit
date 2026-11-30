"""Tests for the static speed and altitude plot view."""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest
from matplotlib.backend_bases import MouseButton, MouseEvent
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.patches import PathPatch

from ephem_toolkit.play_oem.oem_data_store import OemDataStore
from ephem_toolkit.play_oem.series import compute_orbit_series
from ephem_toolkit.play_oem.time_range import ResolvedTimeRange
from ephem_toolkit.play_oem.time_unit import TimeUnit
from ephem_toolkit.play_oem.views.data_view_base import StoreViewContext
from ephem_toolkit.play_oem.views.speed_altitude import SpeedAltitudeView
from tests.ephem_toolkit.play_oem.cursor_helpers import make_store_context


def test_speed_altitude_view_builds_labeled_static_series_and_cursor() -> None:
    series = compute_orbit_series(
        [100.0, 160.0, 220.0],
        [
            np.array([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0]),
            np.array([0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0]),
            np.array([-7_000_000.0, 0.0, 0.0, 0.0, -7_500.0, 0.0]),
        ],
        TimeUnit.MINUTES,
    )
    view = SpeedAltitudeView(start_time_s=100.0)

    context = make_store_context(
        [100.0, 160.0, 220.0],
        [
            np.array([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0]),
            np.array([0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0]),
            np.array([-7_000_000.0, 0.0, 0.0, 0.0, -7_500.0, 0.0]),
        ],
        TimeUnit.MINUTES,
    )
    figure = view.build_from_store(context)
    canvas = FigureCanvasAgg(figure)
    canvas.draw()

    assert hasattr(view, "_range_axes")
    assert view._range_axes == (figure.axes[0], figure.axes[1])
    assert view._range_applied

    assert len(figure.axes) == 2
    assert figure.axes[0].get_ylabel() == "Speed (km/s)"
    assert figure.axes[1].get_ylabel() == "Altitude (km)"
    assert figure.axes[1].get_xlabel() == "Time from Start (minutes)"
    assert view.cursor_artists

    assert all(artist.get_animated() for artist in view.cursor_artists)
    assert view._store_patches[0]
    original_speed_x = view._store_patches[0][0].get_path().vertices[:, 0].copy()
    original_speed_y = view._store_patches[0][0].get_path().vertices[:, 1].copy()
    view.update(100.0)
    assert view.cursor_artists[0].get_visible()
    view.update(160.0)
    np.testing.assert_array_equal(view.cursor_artists[0].get_xdata(), [1.0, 1.0])
    view.update(220.0)
    np.testing.assert_array_equal(view.cursor_artists[0].get_xdata(), [2.0, 2.0])
    np.testing.assert_array_equal(
        view._store_patches[0][0].get_path().vertices[:, 0],
        original_speed_x,
    )
    np.testing.assert_array_equal(
        view._store_patches[0][0].get_path().vertices[:, 1],
        original_speed_y,
    )

    view.close()
    assert not figure.axes
    with pytest.raises(RuntimeError, match="not been built"):
        view.update(160.0)


def test_speed_altitude_click_redraws_cursor_at_seek_position() -> None:
    view = SpeedAltitudeView(start_time_s=100.0)
    view._on_seek = view.update
    figure = view.build_from_store(_store_context(complete=True))
    canvas = FigureCanvasAgg(figure)
    canvas.draw()
    redraws: list[bool] = []
    view._time_series_canvas = canvas
    view._time_series_plot_panel = SimpleNamespace(
        redraw_animated_cursors=lambda: redraws.append(True) or True
    )
    view._connect_time_series_seek()

    axis = figure.axes[0]
    pixel_x, pixel_y = axis.transData.transform(
        (0.5, sum(axis.get_ylim()) / 2.0)
    )
    click = MouseEvent(
        "button_press_event",
        canvas,
        pixel_x,
        pixel_y,
        button=MouseButton.LEFT,
    )
    canvas.callbacks.process("button_press_event", click)

    np.testing.assert_array_equal(view.cursor_artists[0].get_xdata(), [0.5, 0.5])
    assert redraws == [True]
    view.close()


def _store_context(*, complete: bool) -> StoreViewContext:
    timestamps_s = np.array([100.0, 160.0, 220.0, 280.0])
    states_m = np.array(
        [
            [7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0],
            [0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0],
            [-7_000_000.0, 0.0, 0.0, 0.0, -7_500.0, 0.0],
            [0.0, -7_000_000.0, 0.0, 7_500.0, 0.0, 0.0],
        ]
    )
    store = OemDataStore()
    epoch = store.begin(len(timestamps_s))
    reservation = store.reserve(len(timestamps_s))
    reservation.raw[:, 0] = timestamps_s
    reservation.raw[:, 1:7] = states_m
    reservation.segment_ids[:] = [0, 0, 1, 1]
    store.commit(reservation, len(timestamps_s))
    if complete:
        store.mark_complete(epoch, (), ())

    snapshot = store.snapshot()
    store.series(snapshot, (100.0, 280.0), groups=("kinematics",), wait=True)
    return StoreViewContext.capture(
        store,
        time_unit=TimeUnit.MINUTES,
        plot_range=ResolvedTimeRange(100.0, 280.0),
        coverage=(100.0, 280.0),
    )


def test_speed_altitude_store_view_shares_query_buffers_and_preserves_segments() -> None:
    context = _store_context(complete=True)
    view = SpeedAltitudeView(start_time_s=100.0)
    figure = view.build_from_store(context)
    canvas = FigureCanvasAgg(figure)
    canvas.draw()

    query = view._store_query
    assert query is not None
    group = query.value[0]
    assert len(group.segment_bounds) == 2
    assert len(view._store_patches[0]) == 2
    assert all(isinstance(patch, PathPatch) for patch in view._store_patches[0])
    for patch in view._store_patches[0]:
        assert np.shares_memory(patch.get_path().vertices, group.values)
    for patch in view._store_patches[1]:
        assert np.shares_memory(patch.get_path().vertices, group.values)

    vertices = view._store_patches[0][0].get_path().vertices
    display = view._store_patches[0][0].get_transform().transform(vertices)
    data_coordinates = figure.axes[0].transData.inverted().transform(display)
    np.testing.assert_allclose(
        data_coordinates[:, 0],
        (vertices[:, 0] - 100.0) / 60.0,
        atol=1e-12,
    )
    np.testing.assert_allclose(data_coordinates[:, 1], vertices[:, 1] / 1000.0)
    assert figure.axes[0].get_ylabel() == "Speed (km/s)"
    assert figure.axes[1].get_ylabel() == "Altitude (km)"

    view.set_time_range(ResolvedTimeRange(160.0, 280.0), (100.0, 280.0))
    assert view._store_context is not None
    assert view._store_context.plot_range == ResolvedTimeRange(160.0, 280.0)
    view.update(220.0)
    np.testing.assert_array_equal(view.cursor_artists[0].get_xdata(), [2.0, 2.0])
    assert view.cursor_artists[0].get_visible()

    assert context.store._tier_interest["series"] == 1
    view.close()
    assert "series" not in context.store._tier_interest


def test_store_view_uses_cursor_only_redraw_after_range_change() -> None:
    context = _store_context(complete=True)
    view = SpeedAltitudeView(start_time_s=100.0)
    view.build_from_store(context)
    view.set_time_range(context.plot_range, context.coverage)
    view.update(160.0)

    assert view.consume_cursor_only_update() is False

    view.update(220.0)
    assert view.consume_cursor_only_update() is True

    view.close()


def test_speed_altitude_update_from_store_rebuilds_for_new_range() -> None:
    context = _store_context(complete=True)
    view = SpeedAltitudeView(start_time_s=100.0)
    figure = view.build_from_store(context)
    FigureCanvasAgg(figure).draw()

    ranged = context.with_range(
        ResolvedTimeRange(220.0, 280.0),
        context.coverage,
    )
    view.update_from_store(ranged)
    assert view._store_patches[0]
    assert view._store_patches[1]
    assert all(not artist.get_visible() for artist in view._store_empty_artists or ())

    empty = ranged.with_range(
        ResolvedTimeRange(500.0, 600.0),
        ranged.coverage,
    )
    view.update_from_store(empty)
    assert not view._store_patches[0]
    assert not view._store_patches[1]
    assert all(artist.get_visible() for artist in view._store_empty_artists or ())
    view.close()


def test_speed_altitude_reuses_store_path_artists_for_range_updates() -> None:
    context = _store_context(complete=True)
    view = SpeedAltitudeView(start_time_s=100.0)
    figure = view.build_from_store(context)
    FigureCanvasAgg(figure).draw()

    original_speed = view._store_patches[0][0]
    original_altitude = view._store_patches[1][0]

    ranged = context.with_range(
        ResolvedTimeRange(100.0, 280.0),
        context.coverage,
    )
    view.update_from_store(ranged)

    assert view._store_patches[0][0] is original_speed
    assert view._store_patches[1][0] is original_altitude
    view.close()


def test_speed_altitude_store_view_rebuilds_for_empty_and_new_ranges() -> None:
    context = _store_context(complete=True)
    view = SpeedAltitudeView(start_time_s=100.0)
    figure = view.build_from_store(context)
    FigureCanvasAgg(figure).draw()

    view.set_time_range(ResolvedTimeRange(160.0, 220.0), context.coverage)
    assert view._store_patches[0]
    assert view._store_patches[1]
    assert all(not artist.get_visible() for artist in view._store_empty_artists or ())

    view.set_time_range(ResolvedTimeRange(160.0, 220.0), context.coverage)
    assert view._store_patches[0]
    assert view._store_patches[1]

    view.set_time_range(ResolvedTimeRange(500.0, 600.0), context.coverage)
    assert not view._store_patches[0]
    assert not view._store_patches[1]
    assert all(artist.get_visible() for artist in view._store_empty_artists or ())
    assert all(
        artist.get_text() == "No samples in plot range"
        for artist in view._store_empty_artists or ()
    )

    view.set_time_range(ResolvedTimeRange(220.0, 280.0), context.coverage)
    assert view._store_patches[0]
    assert view._store_patches[1]
    assert all(not artist.get_visible() for artist in view._store_empty_artists or ())
    view.close()


def test_speed_altitude_store_view_handles_empty_and_partial_coverage() -> None:
    empty_store = OemDataStore()
    empty_store.begin(1)
    empty_context = StoreViewContext.capture(
        empty_store,
        time_unit=TimeUnit.MINUTES,
        plot_range=None,
        coverage=(100.0, 100.0),
    )
    empty_view = SpeedAltitudeView(start_time_s=100.0)
    empty_figure = empty_view.build_from_store(empty_context)
    FigureCanvasAgg(empty_figure).draw()
    assert empty_view._store_query is not None
    assert empty_view._store_query.coverage.requested_s is None
    assert not empty_view._store_query.value
    assert not empty_view._store_patches[0]
    assert all(artist.get_visible() for artist in empty_view._store_empty_artists or ())
    empty_view.close()

    partial_context = _store_context(complete=False)
    partial_context = partial_context.with_range(
        ResolvedTimeRange(100.0, 400.0), (100.0, 400.0)
    )
    partial_context.series("kinematics", wait=True)
    partial_view = SpeedAltitudeView(start_time_s=100.0)
    partial_figure = partial_view.build_from_store(partial_context)
    FigureCanvasAgg(partial_figure).draw()
    assert partial_view._store_query is not None
    assert not partial_view._store_query.coverage.complete
    assert partial_view._store_patches[0]
    partial_view.close()
