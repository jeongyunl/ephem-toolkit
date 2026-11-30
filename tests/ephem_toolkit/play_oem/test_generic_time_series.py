"""Tests for the provider-driven generic time-series presentation view."""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
from matplotlib.axes import Axes
from matplotlib.backend_bases import MouseButton
from matplotlib.figure import Figure

from ephem_toolkit.core import time_utils
from ephem_toolkit.play_oem.display_time import LOCAL_DISPLAY, UTC_DISPLAY
from ephem_toolkit.play_oem.time_range import ResolvedTimeRange
from ephem_toolkit.play_oem.time_unit import TimeUnit
from ephem_toolkit.play_oem.views.generic_elevation_profile import (
    ElevationProfileDataProvider,
    GenericElevationProfileView,
)
from ephem_toolkit.play_oem.views.generic_time_series import (
    GenericTimeSeriesView,
    TimeSeriesAxisSpec,
    TimeSeriesLine,
    TimeSeriesSnapshot,
)


class _Provider:
    def __init__(self, snapshot: TimeSeriesSnapshot) -> None:
        self._snapshot = snapshot
        self.snapshot_calls: list[tuple[float, float, tuple[float, float]]] = []
        self.status_calls: list[float] = []
        self.closed = False

    def snapshot(
        self,
        start_s: float,
        end_s: float,
        coverage: tuple[float, float],
    ) -> TimeSeriesSnapshot:
        self.snapshot_calls.append((start_s, end_s, coverage))
        return self._snapshot

    def status(self, time_s: float) -> str:
        self.status_calls.append(time_s)
        return f"Status at {time_s:.1f}"

    def close(self) -> None:
        self.closed = True


def _snapshot() -> TimeSeriesSnapshot:
    return TimeSeriesSnapshot(
        axes=(
            TimeSeriesAxisSpec(
                "value",
                "Value",
                title="External series",
                y_limits=(-2.0, 2.0),
            ),
        ),
        lines=(
            TimeSeriesLine(
                "Sine",
                np.asarray([100.0, 160.0, 220.0]),
                np.asarray([0.0, 1.0, 0.5]),
            ),
            TimeSeriesLine(
                "Cosine",
                np.asarray([100.0, 160.0, 220.0]),
                np.asarray([1.0, 0.0, -0.5]),
                color="tab:orange",
                linestyle="--",
                y_scale=0.5,
            ),
        ),
        status="Ready",
    )


def test_snapshot_dataclasses_are_immutable_and_validated() -> None:
    snapshot = _snapshot()

    assert snapshot.axes[0].key == "value"
    assert snapshot.lines[0].times_s.tolist() == [100.0, 160.0, 220.0]
    with pytest.raises(FrozenInstanceError):
        snapshot.status = "changed"  # type: ignore[misc]

    with pytest.raises(ValueError, match="equal lengths"):
        TimeSeriesLine("Bad", np.array([1.0]), np.array([1.0, 2.0]))
    with pytest.raises(ValueError, match="unknown axis"):
        TimeSeriesSnapshot(
            axes=(TimeSeriesAxisSpec("value", "Value"),),
            lines=(
                TimeSeriesLine(
                    "Bad",
                    np.array([1.0]),
                    np.array([2.0]),
                    axis_key="missing",
                ),
            ),
        )
    with pytest.raises(ValueError, match="highlighted intervals"):
        TimeSeriesSnapshot(
            axes=(TimeSeriesAxisSpec("value", "Value"),),
            lines=(),
            highlighted_intervals_s=((2.0, 1.0),),
        )


def test_generic_view_connects_click_to_seek() -> None:
    provider = _Provider(_snapshot())
    sought: list[float] = []
    callbacks: dict[str, object] = {}
    view = GenericTimeSeriesView(
        provider=provider,
        time_unit=TimeUnit.MINUTES,
        start_time_s=100.0,
        coverage=(100.0, 220.0),
        on_seek=sought.append,
    )
    view._time_series_canvas = SimpleNamespace(
        mpl_connect=lambda _name, callback: (
            callbacks.__setitem__("click", callback) or 11
        )
    )
    view._time_series_canvas_callback_ids = []

    view._connect_time_series_seek()
    callback = callbacks["click"]
    click = SimpleNamespace(
        button=MouseButton.LEFT,
        inaxes=SimpleNamespace(
            _play_oem_seek_enabled=True,
            _play_oem_time_origin_s=100.0,
            _play_oem_time_divisor_s=60.0,
        ),
        xdata=1.5,
    )
    callback(click)  # type: ignore[operator]

    assert sought == [190.0]


def test_generic_view_builds_external_lines_and_fixed_limits() -> None:
    provider = _Provider(_snapshot())
    view = GenericTimeSeriesView(
        provider=provider,
        time_unit=TimeUnit.MINUTES,
        start_time_s=100.0,
        coverage=(100.0, 220.0),
    )

    figure = view.build(
        ResolvedTimeRange(100.0, 220.0),
        coverage=(100.0, 220.0),
    )

    assert isinstance(figure, Figure)
    assert provider.snapshot_calls == [(100.0, 220.0, (100.0, 220.0))]
    assert len(figure.axes) == 1
    assert figure.axes[0].get_ylabel() == "Value"
    assert figure.axes[0].get_xlabel() == ""
    assert figure.axes[0].get_title() == ""
    assert figure.axes[0].get_ylim() == (-2.0, 2.0)
    assert figure.axes[0].get_legend() is None
    assert len(view._line_bindings["value"]) == 2
    assert len(figure.axes[0].lines) >= 3
    view.close()
    assert provider.closed


def test_generic_view_highlights_snapshot_intervals_and_refreshes_them() -> None:
    provider = _Provider(
        TimeSeriesSnapshot(
            axes=(TimeSeriesAxisSpec("value", "Value"),),
            lines=(),
            highlighted_intervals_s=((120.0, 180.0),),
        )
    )
    view = GenericTimeSeriesView(
        provider=provider,
        time_unit=TimeUnit.MINUTES,
        start_time_s=100.0,
        coverage=(100.0, 220.0),
    )
    figure = view.build(ResolvedTimeRange(100.0, 220.0))
    assert isinstance(figure, Figure)
    axis = figure.axes[0]
    span = view._highlight_artists[0][0]
    assert span in axis.patches
    assert span.get_visible()
    assert span.get_alpha() == 0.45
    assert axis.get_xlim() == (0.0, 2.0)

    provider._snapshot = TimeSeriesSnapshot(
        axes=(TimeSeriesAxisSpec("value", "Value"),),
        lines=(),
    )
    view.refresh()

    assert view._highlight_artists == ((),)
    assert span not in axis.patches
    view.close()


def test_generic_view_formats_x_ticks_as_playback_time_labels() -> None:
    provider = _Provider(_snapshot())
    view = GenericTimeSeriesView(
        provider=provider,
        time_unit=TimeUnit.MINUTES,
        start_time_s=0.0,
        coverage=(0.0, 120.0),
    )
    figure = view.build(ResolvedTimeRange(0.0, 120.0))
    assert isinstance(figure, Figure)
    axis = figure.axes[0]
    formatter = axis.xaxis.get_major_formatter()

    assert formatter(0.0, 0) == time_utils.tt_s_to_datetime(0.0).strftime(
        "%H:%M:%S"
    )
    assert formatter(1.0, 1) == time_utils.tt_s_to_datetime(60.0).strftime(
        "%H:%M:%S"
    )

    draw_calls: list[bool] = []
    view._time_series_canvas = SimpleNamespace(
        draw_idle=lambda: draw_calls.append(True)
    )
    view.set_display_time_zone(LOCAL_DISPLAY)
    assert draw_calls == [True]
    assert formatter(0.0, 0) == time_utils.tt_s_to_datetime(0.0).astimezone().strftime(
        "%H:%M:%S"
    )
    view.set_display_time_zone(UTC_DISPLAY)
    assert formatter(0.0, 0) == time_utils.tt_s_to_datetime(0.0).strftime(
        "%H:%M:%S"
    )
    with pytest.raises(ValueError, match="display_time_zone"):
        view.set_display_time_zone("unsupported")

    view.close()


def test_generic_view_refreshes_lines_and_range() -> None:
    provider = _Provider(_snapshot())
    view = GenericTimeSeriesView(
        provider=provider,
        time_unit=TimeUnit.MINUTES,
        start_time_s=100.0,
        coverage=(100.0, 220.0),
    )
    figure = view.build(plot_range=ResolvedTimeRange(100.0, 220.0))
    assert isinstance(figure, Figure)
    axis = figure.axes[0]

    provider._snapshot = TimeSeriesSnapshot(
        axes=(TimeSeriesAxisSpec("value", "Updated Value"),),
        lines=(
            TimeSeriesLine(
                "Only",
                np.asarray([100.0, 220.0]),
                np.asarray([3.0, 5.0]),
            ),
        ),
        status="Updated",
    )
    view.refresh(coverage=(100.0, 220.0))
    assert axis.get_ylabel() == "Updated Value"
    assert axis.get_xlabel() == ""
    assert axis.get_title() == ""
    assert axis.get_legend() is None
    assert len(view._line_bindings["value"]) == 1
    assert view._snapshot is provider._snapshot

    view.set_time_range(
        ResolvedTimeRange(160.0, 220.0),
        (100.0, 220.0),
    )
    assert provider.snapshot_calls[-1] == (160.0, 220.0, (100.0, 220.0))
    assert axis.get_xlim() == (1.0, 2.0)
    view.close()


def test_generic_view_supports_multiple_axes_and_empty_snapshot() -> None:
    provider = _Provider(
        TimeSeriesSnapshot(
            axes=(
                TimeSeriesAxisSpec("left", "Left"),
                TimeSeriesAxisSpec("right", "Right", y_limits=(0.0, 10.0)),
            ),
            lines=(
                TimeSeriesLine(
                    "Left line",
                    np.asarray([100.0, 160.0]),
                    np.asarray([1.0, 2.0]),
                    axis_key="left",
                ),
                TimeSeriesLine(
                    "Right line",
                    np.asarray([100.0, 160.0]),
                    np.asarray([4.0, 8.0]),
                    axis_key="right",
                ),
            ),
            empty_message="Nothing available",
        )
    )
    view = GenericTimeSeriesView(
        provider=provider,
        time_unit=TimeUnit.MINUTES,
        start_time_s=100.0,
    )
    figure = view.build()

    assert isinstance(figure, Figure)
    assert len(figure.axes) == 2
    assert all(isinstance(axis, Axes) for axis in figure.axes)
    assert len(view._line_bindings["left"]) == 1
    assert len(view._line_bindings["right"]) == 1

    provider._snapshot = TimeSeriesSnapshot(
        axes=(
            TimeSeriesAxisSpec("left", "Left"),
            TimeSeriesAxisSpec("right", "Right"),
        ),
        lines=(),
        empty_message="Nothing available",
    )
    view.refresh()
    assert view._line_bindings["left"] == ()
    assert view._line_bindings["right"] == ()
    view.close()


def test_elevation_provider_builds_store_backed_snapshot() -> None:
    from ephem_toolkit.play_oem.ground_stations import GroundStation

    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    provider = ElevationProfileDataProvider([station])
    group = SimpleNamespace(
        columns=("t", "elevation_deg"),
        values=np.asarray(
            [
                [100.0, 5.0],
                [160.0, 40.0],
                [220.0, 15.0],
            ],
            dtype=float,
        ),
    )
    context = SimpleNamespace(
        plot_range=ResolvedTimeRange(100.0, 220.0),
        coverage=(100.0, 220.0),
        station_access=lambda selected, **_kwargs: SimpleNamespace(
            value=SimpleNamespace(
                profiles=(SimpleNamespace(group=group),),
                intervals=(SimpleNamespace(start_s=120.0, end_s=200.0),),
            )
        ),
        station_metrics_at=lambda selected, time_s: SimpleNamespace(
            elevation_deg=25.0
        ),
    )
    provider.set_context(context)

    snapshot = provider.snapshot(100.0, 220.0, (100.0, 220.0))

    assert snapshot.axes[0].key == "elevation"
    assert snapshot.axes[0].y_limits == (0.0, 95.0)
    assert snapshot.highlighted_intervals_s == ((120.0, 200.0),)
    assert len(snapshot.lines) == 2
    assert snapshot.lines[0].label == "North elevation"
    assert snapshot.lines[1].label == "10° mask"
    assert np.isnan(snapshot.lines[0].values[0])
    assert np.isfinite(snapshot.lines[0].values[1:]).all()
    assert snapshot.status == "North · Elevation 25.0°"
    clipped = provider.snapshot(150.0, 190.0, (100.0, 220.0))
    assert clipped.highlighted_intervals_s == ((150.0, 190.0),)

    provider.set_show_only_above_minimum_elevation(False)
    unfiltered = provider.snapshot(100.0, 220.0, (100.0, 220.0))
    assert np.isfinite(unfiltered.lines[0].values).all()


def test_elevation_provider_interpolates_minimum_elevation_crossings() -> None:
    from ephem_toolkit.play_oem.ground_stations import GroundStation

    station = GroundStation(
        "north",
        "North",
        0.0,
        0.0,
        0.0,
        minimum_elevation_deg=20,
    )
    provider = ElevationProfileDataProvider([station])
    group = SimpleNamespace(
        columns=("t", "elevation_deg"),
        values=np.asarray(
            [
                [100.0, 10.0],
                [200.0, 60.0],
                [300.0, 10.0],
            ],
            dtype=float,
        ),
    )
    context = SimpleNamespace(
        station_access=lambda selected, **_kwargs: SimpleNamespace(
            value=SimpleNamespace(
                profiles=(SimpleNamespace(group=group),),
                intervals=(),
            )
        ),
        station_metrics_at=lambda selected, time_s: SimpleNamespace(
            elevation_deg=25.0
        ),
    )
    provider.set_context(context)

    snapshot = provider.snapshot(100.0, 300.0, (100.0, 300.0))

    profile = snapshot.lines[0]
    assert profile.times_s.tolist() == [100.0, 120.0, 200.0, 280.0, 300.0]
    np.testing.assert_allclose(
        profile.values,
        [float("nan"), 20.0, 60.0, 20.0, float("nan")],
        equal_nan=True,
    )


def test_elevation_mask_checkbox_refreshes_generic_profile() -> None:
    from ephem_toolkit.play_oem.ground_stations import GroundStation

    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    view = GenericElevationProfileView(
        cast(Any, None),
        SimpleNamespace(t_start=100.0, t_end=220.0),
        [station],
        TimeUnit.MINUTES,
        oem_loaded=True,
        on_station_manager=lambda: None,
        display_time_zone=LOCAL_DISPLAY,
    )
    assert view._display_time_zone == LOCAL_DISPLAY
    refreshed: list[bool] = []
    view._mask_filter_control = cast(
        Any,
        SimpleNamespace(GetValue=lambda: False),
    )
    view.refresh = lambda: refreshed.append(
        view._provider.show_only_above_minimum_elevation
    )

    view._on_mask_filter_toggled(cast(Any, None))

    assert view._provider.show_only_above_minimum_elevation is False
    assert refreshed == [False]
    view.close()


def test_generic_elevation_view_is_registered_as_a_distinct_view() -> None:
    assert GenericElevationProfileView.name == "generic-elevation-profile"
    assert GenericElevationProfileView.label == "Generic Elevation Profile"
    assert GenericElevationProfileView.group == "access-overview"


def test_generic_elevation_view_implements_store_lifecycle() -> None:
    from ephem_toolkit.play_oem.ground_stations import GroundStation

    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    view = GenericElevationProfileView(
        cast(Any, None),
        SimpleNamespace(t_start=100.0, t_end=220.0),
        [station],
        TimeUnit.MINUTES,
        oem_loaded=True,
        on_station_manager=lambda: None,
    )
    group = SimpleNamespace(
        columns=("t", "elevation_deg"),
        values=np.asarray(
            [[100.0, 5.0], [160.0, 40.0], [220.0, 15.0]],
            dtype=float,
        ),
    )
    context = SimpleNamespace(
        plot_range=ResolvedTimeRange(100.0, 220.0),
        coverage=(100.0, 220.0),
        station_access=lambda selected, **_kwargs: SimpleNamespace(
            value=SimpleNamespace(
                profiles=(SimpleNamespace(group=group),),
                intervals=(),
            )
        ),
        station_metrics_at=lambda selected, time_s: SimpleNamespace(
            elevation_deg=25.0
        ),
    )

    content = view.build_from_store(context)

    assert isinstance(content, Figure)
    assert len(view._line_bindings["elevation"]) == 2
    view.update_from_store(context)
    view.update(160.0)
    view.close()
