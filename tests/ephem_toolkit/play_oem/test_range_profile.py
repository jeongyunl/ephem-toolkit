"""Tests for the provider-backed Range Profile."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import numpy as np

from ephem_toolkit.play_oem.app.player_app_state import PlayerAppState
from ephem_toolkit.play_oem.app.player_data_view_factory import PlayerViewFactoryMixin
from ephem_toolkit.play_oem.ground_stations import GroundStation
from ephem_toolkit.play_oem.station_analysis import StationAnalysisContext
from ephem_toolkit.play_oem.time_unit import TimeUnit
from ephem_toolkit.play_oem.views.generic_time_series import GenericTimeSeriesView
from ephem_toolkit.play_oem.views.range_profile import (
    RangeProfileDataProvider,
    RangeProfileView,
)


def _provider_context() -> tuple[SimpleNamespace, list[tuple[Any, ...]]]:
    group = SimpleNamespace(
        columns=("t", "azimuth_deg", "elevation_deg", "range_km"),
        values=np.asarray(
            [
                [0.0, 10.0, 15.0, 100.0],
                [10.0, 20.0, 5.0, 90.0],
                [20.0, 30.0, 15.0, 80.0],
                [30.0, 40.0, 15.0, 70.0],
            ]
        ),
    )
    query = SimpleNamespace(
        value=SimpleNamespace(profiles=(SimpleNamespace(group=group),))
    )
    calls: list[tuple[Any, ...]] = []

    def station_access(*args: Any, **kwargs: Any) -> Any:
        calls.append((*args, kwargs))
        return query

    context = SimpleNamespace(
        station_access=station_access,
        station_metrics_at=lambda _station, _time: SimpleNamespace(
            slant_range_km=123.45
        ),
    )
    return context, calls


def test_provider_clips_samples_masks_elevation_and_reports_range() -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0, 10)
    context, calls = _provider_context()
    provider = RangeProfileDataProvider((station,))
    provider.set_context(cast(Any, context))

    snapshot = provider.snapshot(0.0, 30.0, (10.0, 30.0))

    assert snapshot.axes[0].ylabel == "Slant range (km)"
    assert snapshot.axes[0].title == "North Range Profile"
    assert snapshot.status == "North · Slant range 123.5 km"
    assert len(snapshot.lines) == 1
    np.testing.assert_array_equal(snapshot.lines[0].times_s, [10.0, 20.0, 30.0])
    np.testing.assert_allclose(
        snapshot.lines[0].values,
        [np.nan, 80.0, 70.0],
        equal_nan=True,
    )
    assert calls[0][1] == {
        "minimum_elevation_deg": station.minimum_elevation_deg,
        "wait": True,
    }

    provider.set_show_only_above_minimum_elevation(False)
    unmasked = provider.snapshot(0.0, 30.0, (10.0, 30.0))
    np.testing.assert_array_equal(unmasked.lines[0].times_s, [10.0, 20.0, 30.0])
    np.testing.assert_array_equal(unmasked.lines[0].values, [90.0, 80.0, 70.0])
    provider.close()


def test_provider_returns_empty_snapshot_without_station_or_context() -> None:
    provider = RangeProfileDataProvider(())

    snapshot = provider.snapshot(0.0, 10.0, (0.0, 10.0))

    assert not snapshot.lines
    assert snapshot.empty_message == "No ground station selected"
    assert provider.status(0.0) == "No ground stations are configured."
    provider.close()


def test_range_factory_opens_provider_backed_view() -> None:
    selection_context = StationAnalysisContext()
    station = GroundStation("north", "North", 0.0, 0.0, 0.0)
    captured: dict[str, Any] = {}

    class Factory(PlayerViewFactoryMixin):
        cursor = SimpleNamespace(t_start=0.0, t_end=120.0)
        time_unit = TimeUnit.MINUTES
        _ground_stations = (station,)
        _oem_loaded = True
        _display_time_zone = "UTC"
        _station_analysis_contexts = {"middle": selection_context}
        workspace = SimpleNamespace(select_ground_stations=lambda: None)

        def _open_data_view(self, name: str, creator, **kwargs: Any) -> None:
            captured["name"] = name
            captured["creator"] = creator
            captured["kwargs"] = kwargs

        def _resolved_plot_range(self):
            return None

        def _seek_from_data_view(self, _time_s: float) -> None:
            pass

    cast(PlayerAppState, Factory()).open_range_profile_view()
    view = captured["creator"](None)

    assert captured["name"] == "range-profile"
    assert isinstance(view, RangeProfileView)
    assert isinstance(view, GenericTimeSeriesView)
    assert view.name == "range-profile"
    assert view._provider.selected_station is station
    view.close()
