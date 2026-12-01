"""Tests for the provider-backed Azimuth Profile."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import numpy as np

from ephem_toolkit.play_oem.app.player_app_state import PlayerAppState
from ephem_toolkit.play_oem.app.player_data_view_factory import PlayerViewFactoryMixin
from ephem_toolkit.play_oem.ground_stations import GroundStation
from ephem_toolkit.play_oem.station_analysis import StationAnalysisContext
from ephem_toolkit.play_oem.time_unit import TimeUnit
from ephem_toolkit.play_oem.views.azimuth_profile import (
    AzimuthProfileDataProvider,
    AzimuthProfileView,
)


def _provider_context() -> tuple[SimpleNamespace, list[tuple[Any, ...]]]:
    group = SimpleNamespace(
        columns=("t", "azimuth_deg", "elevation_deg"),
        values=np.asarray(
            [
                [0.0, 10.0, 15.0],
                [10.0, 20.0, 5.0],
                [20.0, 350.0, 15.0],
                [30.0, 340.0, 15.0],
            ]
        ),
    )
    query = SimpleNamespace(
        value=SimpleNamespace(
            profiles=(SimpleNamespace(group=group),),
        )
    )
    calls: list[tuple[Any, ...]] = []

    def station_access(*args: Any, **kwargs: Any) -> Any:
        calls.append((*args, kwargs))
        return query

    context = SimpleNamespace(
        station_access=station_access,
        station_metrics_at=lambda _station, _time: SimpleNamespace(
            azimuth_deg=123.4
        ),
    )
    return context, calls


def test_provider_filters_ranges_masks_elevation_and_breaks_azimuth_wraps() -> None:
    station = GroundStation("north", "North", 0.0, 0.0, 0.0, 10)
    context, calls = _provider_context()
    provider = AzimuthProfileDataProvider((station,))
    provider.set_context(cast(Any, context))

    snapshot = provider.snapshot(0.0, 30.0, (0.0, 30.0))

    assert snapshot.axes[0].y_limits == (0.0, 360.0)
    assert snapshot.axes[0].ylabel == "Azimuth (degrees)"
    assert snapshot.status == "North · Azimuth 123.4°"
    assert len(snapshot.lines) == 1
    np.testing.assert_array_equal(snapshot.lines[0].times_s, [0.0, 10.0, 20.0, 30.0])
    np.testing.assert_allclose(
        snapshot.lines[0].values,
        [10.0, np.nan, 350.0, 340.0],
        equal_nan=True,
    )
    assert calls[0][1] == {
        "minimum_elevation_deg": station.minimum_elevation_deg,
        "wait": True,
    }

    provider.set_show_only_above_minimum_elevation(False)
    unmasked = provider.snapshot(10.0, 30.0, (0.0, 30.0))
    np.testing.assert_allclose(
        unmasked.lines[0].values,
        [20.0, np.nan, 340.0],
        equal_nan=True,
    )
    np.testing.assert_array_equal(unmasked.lines[0].times_s, [10.0, 20.0, 30.0])
    provider.close()


def test_provider_returns_an_empty_snapshot_without_a_station_or_context() -> None:
    provider = AzimuthProfileDataProvider(())

    snapshot = provider.snapshot(0.0, 10.0, (0.0, 10.0))

    assert not snapshot.lines
    assert snapshot.empty_message == "No ground station selected"
    assert provider.status(0.0) == "No ground stations are configured."
    provider.close()


def test_azimuth_factory_opens_the_provider_backed_view() -> None:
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

    cast(PlayerAppState, Factory()).open_azimuth_profile_view()
    view = captured["creator"](None)

    assert captured["name"] == "azimuth-profile"
    assert isinstance(view, AzimuthProfileView)
    assert view.name == "azimuth-profile"
    assert view._provider.selected_station is station
    view.close()
