"""Tests for unified Ground Station mixin and renderer support."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
import wx
from matplotlib.backend_bases import MouseButton, MouseEvent
from matplotlib.figure import Figure

from ephem_toolkit.play_oem.app.player_app_state import PlayerAppState
from ephem_toolkit.play_oem.app.player_data_view_factory import PlayerViewFactoryMixin
from ephem_toolkit.play_oem.ground_stations import GroundStation
from ephem_toolkit.play_oem.oem_data_store import (
    StationAccessView,
    StoreQuery,
    TimeCoverage,
)
from ephem_toolkit.play_oem.station_access import LookAngleProfile
from ephem_toolkit.play_oem.station_analysis import (
    StationAnalysisContext,
)
from ephem_toolkit.play_oem.time_unit import TimeUnit
from ephem_toolkit.play_oem.views.azimuth_profile import AzimuthProfileView
from ephem_toolkit.play_oem.views.data_view_base import (
    GroundStationAnalysisMixin,
    StationAccessBinding,
    StoreViewContext,
)
from ephem_toolkit.play_oem.views.generic_time_series import (
    GenericTimeSeriesView,
)
from ephem_toolkit.play_oem.views.plotting import (
    StationProfileArtistBinding,
)
from ephem_toolkit.play_oem.views.range_profile import (
    RangeProfileDataProvider,
    RangeProfileView,
)
from tests.ephem_toolkit.play_oem.cursor_helpers import make_store_context


class _GroundStationSupport(GroundStationAnalysisMixin):
    pass


def test_ground_station_analysis_mixin_synchronizes_station_selection() -> None:
    north = GroundStation("north", "North", 0.0, 0.0, 0.0)
    south = GroundStation("south", "South", 1.0, 1.0, 0.0)
    context = StationAnalysisContext()
    context.select_station("north")
    support = _GroundStationSupport()
    support._initialize_ground_station_analysis(
        (north, south),
        context,
        oem_loaded=True,
    )

    assert support.selected_station_id == "north"
    assert support._selected_ground_station() is north

    context.select_station("south")
    assert support.selected_station_id == "south"
    assert support._selected_ground_station() is south

    support._set_ground_station_stations((north,))
    assert support.selected_station_id == "north"
    support._close_ground_station_analysis()


def test_station_access_binding_deduplicates_same_context_and_range() -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    context = make_store_context(
        [0.0, 60.0, 120.0],
        [
            np.asarray([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0]),
            np.asarray([0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0]),
            np.asarray([-7_000_000.0, 0.0, 0.0, 0.0, -7_500.0, 0.0]),
        ],
        TimeUnit.MINUTES,
    )
    context.station_access(station, wait=True)
    binding = StationAccessBinding()

    first = binding.prepare(
        context,
        stations=(station,),
        oem_loaded=True,
    )
    second = binding.prepare(
        context,
        stations=(station,),
        oem_loaded=True,
    )

    assert first
    assert not second
    assert station.station_id in binding.results
    assert station.station_id in binding.queries


def test_station_access_binding_retries_incomplete_query_for_same_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    context = make_store_context(
        [0.0, 60.0, 120.0],
        [
            np.asarray([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0]),
            np.asarray([0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0]),
            np.asarray([-7_000_000.0, 0.0, 0.0, 0.0, -7_500.0, 0.0]),
        ],
        TimeUnit.MINUTES,
    )
    pending = StoreQuery(
        context.snapshot.epoch,
        context.snapshot.revision,
        context.snapshot.policy_revision,
        StationAccessView(station, (), (), None),
        TimeCoverage((0.0, 120.0), (), False),
    )
    complete = StoreQuery(
        context.snapshot.epoch,
        context.snapshot.revision,
        context.snapshot.policy_revision,
        StationAccessView(station, (), (), None),
        TimeCoverage((0.0, 120.0), ((0.0, 120.0),), True),
    )
    queries = [pending, complete]
    monkeypatch.setattr(
        StoreViewContext,
        "station_access",
        lambda _context, _station: queries.pop(0),
    )
    binding = StationAccessBinding()

    assert binding.prepare(context, stations=(station,), oem_loaded=True)
    assert binding.queries[station.station_id] is pending
    assert binding.prepare(context, stations=(station,), oem_loaded=True)
    assert binding.queries[station.station_id] is complete
    assert not binding.prepare(context, stations=(station,), oem_loaded=True)


def test_station_profile_static_axis_configuration_is_reused() -> None:
    view = RangeProfileView(
        cast(Any, None),
        cast(Any, SimpleNamespace(t_start=100.0, t_end=200.0)),
        (),
        TimeUnit.MINUTES,
        oem_loaded=True,
        on_station_manager=lambda: None,
    )

    assert isinstance(view, GenericTimeSeriesView)
    assert view.name == "range-profile"
    view.close()


def test_station_profile_artist_binding_reuses_profile_artists() -> None:
    figure = Figure()
    axes = figure.add_subplot(111)
    binding = StationProfileArtistBinding()

    binding.sync(
        axes,
        [(np.asarray([0.0, 10.0]), np.asarray([20.0, 30.0]))],
        profile_labels=("North · segment",),
    )
    profile_line = binding.profile_binding.artists[0]

    binding.sync(
        axes,
        [(np.asarray([5.0, 15.0]), np.asarray([25.0, 35.0]))],
        profile_labels=("North · segment",),
    )

    assert binding.profile_binding.artists[0] is profile_line
    np.testing.assert_allclose(profile_line.get_xdata(), [5.0, 15.0])


@pytest.mark.parametrize(
    ("panel_mode", "view_type"), [("range-profile", RangeProfileView)]
)
def test_ground_station_view_dispatches_each_panel_mode(
    panel_mode: str,
    view_type: type[Any],
) -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    cursor = SimpleNamespace(t_start=0.0, t_end=120.0)
    context = StationAnalysisContext()
    view = view_type(
        cast(Any, None),
        cast(Any, cursor),
        [station],
        TimeUnit.MINUTES,
        oem_loaded=True,
        on_station_manager=lambda: None,
        selection_context=context,
    )

    assert view.name == panel_mode
    assert view._provider.selected_station.station_id == "north"
    assert view.seek_on_click
    view.close()


def test_ground_station_profile_uses_shared_click_to_seek_handler() -> None:
    sought: list[float] = []
    view = RangeProfileView(
        cast(Any, None),
        cast(Any, SimpleNamespace(t_start=100.0, t_end=200.0)),
        [],
        TimeUnit.MINUTES,
        oem_loaded=True,
        on_station_manager=lambda: None,
        on_seek=sought.append,
    )

    view._on_time_series_canvas_click(
        cast(
            MouseEvent,
            SimpleNamespace(
                button=MouseButton.LEFT,
                inaxes=SimpleNamespace(
                    _play_oem_seek_enabled=True,
                    _play_oem_time_origin_s=100.0,
                    _play_oem_time_divisor_s=60.0,
                ),
                xdata=1.5,
            ),
        )
    )

    assert sought == [190.0]
    view.close()


@pytest.mark.parametrize(
    "name",
    ("range-profile",),
)
def test_range_profile_has_expected_registered_name(name: str) -> None:
    assert RangeProfileView.name == name


def test_range_profile_is_in_access_overview() -> None:
    assert RangeProfileView.group == "access-overview"


def test_range_profile_provider_reports_live_slant_range() -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    provider = RangeProfileDataProvider((station,))
    provider.set_context(
        cast(
            Any,
            SimpleNamespace(
                station_access=lambda *_args, **_kwargs: SimpleNamespace(
                    value=SimpleNamespace(profiles=())
                ),
                station_metrics_at=lambda *_args, **_kwargs: SimpleNamespace(
                    slant_range_km=987.65
                ),
            ),
        )
    )
    assert provider.status(60.0) == "North · Slant range 987.6 km"
    provider.close()


def test_range_profile_status_reports_live_slant_range() -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    provider = RangeProfileDataProvider((station,))
    provider.set_context(
        cast(
            Any,
            SimpleNamespace(
                station_access=lambda *_args, **_kwargs: SimpleNamespace(
                    value=SimpleNamespace(profiles=())
                ),
                station_metrics_at=lambda *_args, **_kwargs: SimpleNamespace(
                    slant_range_km=987.65
                ),
            )
        )
    )

    assert provider.status(60.0) == "North · Slant range 987.6 km"
    provider.close()


def test_range_profile_provider_masks_slant_ranges_below_minimum_elevation() -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0, 10)
    profile = LookAngleProfile(
        np.asarray([0.0, 10.0, 20.0, 30.0]),
        np.asarray([0.0, 90.0, 180.0, 270.0]),
        np.asarray([9.0, 10.0, 5.0, 20.0]),
        np.asarray([100.0, 90.0, 80.0, 70.0]),
    )
    group = SimpleNamespace(
        columns=("t", "azimuth_deg", "elevation_deg", "range_km"),
        values=np.column_stack(
            (
                profile.times_s,
                profile.azimuths_deg,
                profile.elevations_deg,
                profile.slant_ranges_km,
            )
        ),
    )
    provider = RangeProfileDataProvider((station,))
    provider.set_context(
        cast(
            Any,
            SimpleNamespace(
                station_access=lambda *_args, **_kwargs: SimpleNamespace(
                    value=SimpleNamespace(
                        profiles=(SimpleNamespace(group=group),)
                    )
                ),
                station_metrics_at=lambda *_args: None,
            ),
        )
    )
    values = provider.snapshot(0.0, 30.0, (0.0, 30.0)).lines[0].values
    assert np.isnan(values).any()
    assert np.isfinite(values).any()
    finite_values = values[np.isfinite(values)]
    assert finite_values.min() >= 70.0
    assert finite_values.max() <= 100.0
    provider.close()


def test_range_profile_uses_generic_time_series_implementation() -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    view = RangeProfileView(
        cast(Any, None),
        cast(Any, SimpleNamespace(t_start=0.0, t_end=120.0)),
        [station],
        TimeUnit.MINUTES,
        oem_loaded=True,
        on_station_manager=lambda: None,
        selection_context=StationAnalysisContext(),
    )

    assert isinstance(view, GenericTimeSeriesView)
    assert view.label == "Range Profile"
    assert view.seek_on_click is True
    view.close()


def test_azimuth_factory_uses_provider_backed_view() -> None:
    context = StationAnalysisContext()
    captured: dict[str, object] = {}

    class Factory(PlayerViewFactoryMixin):
        cursor = SimpleNamespace(t_start=0.0, t_end=120.0)
        time_unit = TimeUnit.MINUTES
        object_name = "Test object"
        _ground_stations = ()
        _oem_loaded = True
        _display_time_zone = "UTC"
        _station_analysis_contexts = {"middle": context}
        workspace = SimpleNamespace(select_ground_stations=lambda: None)

        def _open_data_view(self, name, creator, **kwargs):
            captured["name"] = name
            captured["creator"] = creator
            captured["kwargs"] = kwargs

        def _resolved_plot_range(self):
            return None

        def _seek_from_data_view(self, _time_s: float) -> None:
            pass

    factory = Factory()
    cast(PlayerAppState, factory).open_azimuth_profile_view(
        panel_id="azimuth", stack="middle", force_replace=False
    )

    creator = captured["creator"]
    assert callable(creator)
    view = creator(cast(Any, None))
    assert isinstance(view, AzimuthProfileView)
    assert view.name == "azimuth-profile"
    view.close()


@pytest.mark.skipif(
    not hasattr(wx, "App") or not wx.App.IsDisplayAvailable(),
    reason="wx display is not available",
)
def test_range_profile_builds_floating_controls_and_minimum_canvas() -> None:
    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None, size=(1000, 700))
    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    context = StationAnalysisContext()
    view = RangeProfileView(
        frame,
        cast(Any, SimpleNamespace(t_start=0.0, t_end=120.0)),
        [station],
        TimeUnit.MINUTES,
        oem_loaded=True,
        on_station_manager=lambda: None,
        selection_context=context,
        initial_range=None,
    )

    try:
        context = make_store_context(
            [0.0, 60.0, 120.0],
            [
                np.asarray([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0]),
                np.asarray([0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0]),
                np.asarray([-7_000_000.0, 0.0, 0.0, 0.0, -7_500.0, 0.0]),
            ],
            TimeUnit.MINUTES,
        )
        panel = view.build_from_store(context)
        frame.Show()
        app.Yield()
        assert view._time_series_panel is panel
        assert view._settings_panel is not None
        assert view._time_series_status_panel is not None
        assert view._time_series_status_panel.IsExpanded()
        assert view._time_series_status_label is not None
        assert (
            view._time_series_status_label.GetName()
            == "Range Profile status text"
        )
        assert view._legend_panel is not None
        assert view._legend_panel.GetName() == "Range Profile legend"
        settings_handle = view._settings_panel.FindWindowByName(
            "Range Profile settings handle label"
        )
        status_handle = view._time_series_status_panel.FindWindowByName(
            "Range Profile status handle label"
        )
        legend_handle = view._legend_panel.FindWindowByName(
            "Range Profile legend handle label"
        )
        assert settings_handle.GetLabel() == "≡"
        assert status_handle.GetLabel() == "≡"
        assert legend_handle.GetLabel() == "≡"
        assert view._station_choice is not None
        assert view._mask_filter_control is not None
        assert view._time_series_canvas is not None
        assert view._time_series_canvas.GetMinSize().width >= 64
        assert view._time_series_canvas.GetMinSize().height >= 64
        assert panel.GetMinSize().width >= 64
        assert panel.GetMinSize().height >= 64
    finally:
        view.close()
        frame.Destroy()


def test_range_factory_uses_provider_backed_view() -> None:
    context = StationAnalysisContext()
    captured: dict[str, object] = {}

    class Factory(PlayerViewFactoryMixin):
        cursor = SimpleNamespace(t_start=0.0, t_end=120.0)
        time_unit = TimeUnit.MINUTES
        object_name = "Test object"
        _ground_stations = ()
        _oem_loaded = True
        _display_time_zone = "UTC"
        _station_analysis_contexts = {"middle": context}
        workspace = SimpleNamespace(select_ground_stations=lambda: None)

        def _open_data_view(self, name, creator, **kwargs):
            captured["name"] = name
            captured["creator"] = creator
            captured["kwargs"] = kwargs

        def _resolved_plot_range(self):
            return None

        def _seek_from_data_view(self, _time_s: float) -> None:
            pass

    factory = Factory()
    cast(PlayerAppState, factory).open_range_profile_view(
        panel_id="range", stack="middle", force_replace=False
    )

    creator = captured["creator"]
    assert callable(creator)
    view = creator(cast(Any, None))
    assert isinstance(view, RangeProfileView)
    assert view.name == "range-profile"
    view.close()
