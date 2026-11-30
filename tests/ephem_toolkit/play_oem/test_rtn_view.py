"""Tests for the RTN position-delta playback view."""

from __future__ import annotations

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg

from ephem_toolkit.play_oem.series import compute_orbit_series
from ephem_toolkit.play_oem.time_range import ResolvedTimeRange
from ephem_toolkit.play_oem.time_unit import TimeUnit
from ephem_toolkit.play_oem.views.rtn import RtnDeltaView
from ephem_toolkit.plot_oem.plot_oem import (
    TimeUnit as PlotTimeUnit,
    compute_orbit_series as compute_plot_orbit_series,
)
from tests.ephem_toolkit.play_oem.cursor_helpers import make_store_context


def test_rtn_view_matches_plot_oem_series_and_updates_all_cursors() -> None:
    timestamps_s = [100.0, 160.0, 220.0]
    states_m = [
        np.array([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0]),
        np.array([0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0]),
        np.array([-7_000_000.0, 0.0, 0.0, 0.0, -7_500.0, 0.0]),
    ]
    orbit_series = compute_orbit_series(timestamps_s, states_m, TimeUnit.MINUTES)
    plot_series = compute_plot_orbit_series(
        timestamps_s, states_m, PlotTimeUnit.MINUTES
    )
    view = RtnDeltaView(timestamps_s[0], "ISS")
    context = make_store_context(timestamps_s, states_m, TimeUnit.MINUTES)

    try:
        figure = view.build_from_store(context)
        FigureCanvasAgg(figure).draw()

        assert len(figure.axes) == 3
        assert [axes.get_title() for axes in figure.axes] == [
            "Radial Position Delta vs Time",
            "Transverse Position Delta vs Time",
            "Normal Position Delta vs Time",
        ]
        assert [axes.get_ylabel() for axes in figure.axes] == [
            "Radial Delta (km)",
            "Transverse Delta (km)",
            "Normal Delta (km)",
        ]
        assert figure.axes[-1].get_xlabel() == "Time from Start (minutes)"
        assert all(artist.get_animated() for artist in view.cursor_artists)
        np.testing.assert_allclose(
            orbit_series.rtn_elapsed_time, plot_series.rtn_elapsed_time
        )
        np.testing.assert_allclose(orbit_series.rtn_delta_km, plot_series.rtn_delta_km)
        for component, axes in enumerate(figure.axes):
            assert axes.patches or axes.lines

        assert view.consume_cursor_only_update() is False
        view.update(160.0)
        for axes in figure.axes:
            np.testing.assert_allclose(axes.lines[-1].get_xdata(), [1.0, 1.0])
        assert view.consume_cursor_only_update() is True
    finally:
        view.close()


def test_rtn_view_shows_not_enough_samples_for_one_state() -> None:
    timestamps_s = [100.0]
    states_m = [np.array([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0])]
    orbit_series = compute_orbit_series(timestamps_s, states_m, TimeUnit.HOURS)
    view = RtnDeltaView(timestamps_s[0], "ISS")
    context = make_store_context(timestamps_s, states_m, TimeUnit.HOURS)

    try:
        figure = view.build_from_store(context)
        assert figure.axes[0].texts[0].get_text() == "Not enough samples"
        assert all(len(axes.lines) == 1 for axes in figure.axes)
    finally:
        view.close()


def test_rtn_filter_uses_its_separate_delta_sample_axis() -> None:
    timestamps_s = [100.0, 160.0, 220.0]
    states_m = [
        np.array([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0]),
        np.array([0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0]),
        np.array([-7_000_000.0, 0.0, 0.0, 0.0, -7_500.0, 0.0]),
    ]
    orbit_series = compute_orbit_series(timestamps_s, states_m, TimeUnit.MINUTES)
    view = RtnDeltaView(timestamps_s[0], "ISS")
    context = make_store_context(timestamps_s, states_m, TimeUnit.MINUTES)
    figure = view.build_from_store(context)
    try:
        view.set_time_range(ResolvedTimeRange(160.0, 160.0), (100.0, 220.0))
        for axes in figure.axes:
            assert axes.patches or axes.lines
        view.update(160.0)
        assert all(cursor.get_visible() for cursor in view.cursor_artists)
    finally:
        view.close()


