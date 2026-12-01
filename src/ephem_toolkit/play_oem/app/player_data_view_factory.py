"""Registered graph-view factories for the play-oem application."""

from __future__ import annotations

import sys
from typing import TypeVar, Union

from .. import time_range
from ..views import (
    angular_velocity,
    direction_change,
    distance,
    rtn,
    speed_altitude,
    state_components,
    trajectory3d,
)
from ..views import ground_station as ground_station_view
from ..views import (
    ground_station_passes as ground_station_passes_view,
)
from ..views import (
    ground_track as ground_track_view,
)
from ..views.azimuth_profile import AzimuthProfileView
from ..views.elevation_profile import ElevationProfileView
from ..views.trajectory3d import selection as trajectory3d_selection
from .player_app_state import PlayerAppState

_PassView = TypeVar(
    "_PassView",
    # Use typing.Union on Python 3.9; PEP 604 union syntax is not runtime-safe here.
    bound=(
        Union[
            ground_station_passes_view.GroundStationPassListView,
            ground_station_passes_view.GroundStationSkyView,
        ]
    ),
)


class PlayerViewFactoryMixin:
    """Create registered data_views using the current playback and OEM context."""

    _selected_3d_backend: str | None

    def open_elevation_profile_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open the provider-backed Elevation Profile view."""
        self._open_data_view(
            "elevation-profile",
            lambda panel: ElevationProfileView(
                panel,
                self.cursor,
                self._ground_stations,
                self.time_unit,
                oem_loaded=self._oem_loaded,
                on_station_manager=self.workspace.select_ground_stations,
                on_seek=self._seek_from_data_view,
                selection_context=self._station_analysis_contexts[stack],
                initial_range=self._resolved_plot_range(),
                display_time_zone=self._display_time_zone,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def _open_station_analysis_panel(
        self: PlayerAppState,
        name: str,
        panel_type: str,
        panel_id: str | None,
        stack: str,
        force_replace: bool,
    ) -> None:
        self._open_data_view(
            name,
            lambda panel: ground_station_view.GroundStationView(
                panel,
                panel_type,
                self.cursor,
                self._ground_stations,
                self.time_unit,
                self.object_name,
                oem_loaded=self._oem_loaded,
                on_station_manager=self.workspace.select_ground_stations,
                on_seek=self._seek_from_data_view,
                selection_context=self._station_analysis_contexts[stack],
                initial_range=self._resolved_plot_range(),
                display_time_zone=self._display_time_zone,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_azimuth_profile_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        self._open_data_view(
            "azimuth-profile",
            lambda panel: AzimuthProfileView(
                panel,
                self.cursor,
                self._ground_stations,
                self.time_unit,
                oem_loaded=self._oem_loaded,
                on_station_manager=self.workspace.select_ground_stations,
                on_seek=self._seek_from_data_view,
                selection_context=self._station_analysis_contexts[stack],
                initial_range=self._resolved_plot_range(),
                display_time_zone=self._display_time_zone,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_range_profile_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        self._open_station_analysis_panel(
            "range-profile", "range-profile", panel_id, stack, force_replace
        )

    def _resolved_plot_range(
        self: PlayerAppState,
    ) -> time_range.ResolvedTimeRange | None:
        return time_range.resolve_plot_range(
            self.plot_time_range,
            (self.clock.t_start, self.clock.t_end),
            (self.clock.playback_start, self.clock.playback_end),
            self.clock.t_now,
        )

    def open_ground_track_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open a Ground Track panel backed by the active OEM store."""
        self._open_data_view(
            "ground-track",
            lambda panel: ground_track_view.GroundTrackView(
                panel,
                self.object_name,
                minimum_elevation_deg=(
                    self._saved_state.minimum_elevation_deg
                    if self._saved_state is not None
                    else 10
                ),
                projection_name=(
                    self._saved_state.ground_track_projection
                    if self._saved_state
                    else "Robinson"
                ),
                background_style=(
                    self._saved_state.ground_track_background
                    if self._saved_state
                    else "Shaded relief"
                ),
                center_longitude_deg=(
                    self._saved_state.ground_track_center_longitude_deg
                    if self._saved_state
                    else 0.0
                ),
                saved_xlim=(
                    self._saved_state.ground_track_xlim if self._saved_state else None
                ),
                saved_ylim=(
                    self._saved_state.ground_track_ylim if self._saved_state else None
                ),
                stations=self._ground_stations,
                on_minimum_elevation=self._set_ground_track_minimum_elevation,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def _open_focused_pass_view(
        self: PlayerAppState,
        name: str,
        data_view_class: type[_PassView],
        panel_id: str | None,
        stack: str,
        force_replace: bool,
        initial_station_id: str | None = None,
    ) -> None:
        self._open_data_view(
            name,
            lambda panel: data_view_class(
                panel,
                self.cursor,
                self._ground_stations,
                self.object_name,
                oem_loaded=self._oem_loaded,
                on_seek=self._seek_from_data_view,
                on_focus_pass=self._focus_ground_station_pass,
                on_station_manager=self.workspace.select_ground_stations,
                selection_context=self._station_analysis_contexts[stack],
                limit_to_range=True,
                initial_range=self._resolved_plot_range(),
                initial_station_id=initial_station_id,
                display_time_zone=self._display_time_zone,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_pass_list_view(
        self: PlayerAppState,
        initial_station_id: str | None = None,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        self._open_focused_pass_view(
            "pass-list",
            ground_station_passes_view.GroundStationPassListView,
            panel_id,
            stack,
            force_replace,
            initial_station_id,
        )

    def open_sky_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        self._open_focused_pass_view(
            "sky-view",
            ground_station_passes_view.GroundStationSkyView,
            panel_id,
            stack,
            force_replace,
        )

    def open_speed_altitude_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open or raise the speed and altitude plot."""
        self._open_data_view(
            "speed-altitude",
            lambda panel: speed_altitude.SpeedAltitudeView(
                self.clock.t_start,
                panel=panel,
                on_seek=self._seek_from_data_view,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_rtn_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open or raise the RTN position-delta plot."""
        self._open_data_view(
            "rtn",
            lambda panel: rtn.RtnDeltaView(
                self.clock.t_start,
                self.object_name,
                panel=panel,
                on_seek=self._seek_from_data_view,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_angular_velocity_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open or raise the angular-velocity plot."""
        self._open_data_view(
            "angular-velocity",
            lambda panel: angular_velocity.AngularVelocityView(
                self.clock.t_start,
                self.object_name,
                panel=panel,
                on_seek=self._seek_from_data_view,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_direction_change_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open or raise the direction-change plot."""
        self._open_data_view(
            "direction-change",
            lambda panel: direction_change.DirectionChangeView(
                self.clock.t_start,
                self.object_name,
                panel=panel,
                on_seek=self._seek_from_data_view,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_distance_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open or raise the geocentric-distance plot."""
        self._open_data_view(
            "distance",
            lambda panel: distance.GeocentricDistanceView(
                self.clock.t_start,
                self.object_name,
                panel=panel,
                on_seek=self._seek_from_data_view,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_state_components_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open or raise the Cartesian state-components plot."""
        self._open_data_view(
            "state-components",
            lambda panel: state_components.StateComponentsView(
                self.clock.t_start,
                self.frame_context,
                panel=panel,
                on_seek=self._seek_from_data_view,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )

    def open_trajectory_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        """Open or raise the selected 3D orbit backend."""
        if self._selected_3d_backend == "matplotlib":
            self._open_matplotlib_trajectory_view(panel_id, stack, force_replace)
            return

        try:
            self._open_data_view(
                "trajectory-3d",
                lambda panel: trajectory3d_selection.create_vtk_view(
                    panel,
                    self.cursor,
                    self.object_name,
                    self.frame_context,
                    lambda: self.clock.rate,
                ),
                panel_id=panel_id,
                stack=stack,
                force_replace=force_replace,
            )
        except trajectory3d_selection.VTKBackendUnavailableError as error:
            if self._requested_3d_backend == "vtk":
                raise RuntimeError(
                    "the requested VTK 3D backend is unavailable: "
                    f"{error}. Install it with "
                    '`pip install "ephem-toolkit[playback,vtk]"`.'
                ) from error
            print(
                "Warning: VTK 3D backend is unavailable "
                f"({error}); falling back to Matplotlib.",
                file=sys.stderr,
            )
            self._set_3d_backend("matplotlib")
            self._open_matplotlib_trajectory_view(panel_id, stack, force_replace)
            return

        self._set_3d_backend("vtk")

    def _open_matplotlib_trajectory_view(
        self: PlayerAppState,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None:
        self._open_data_view(
            "trajectory-3d",
            lambda _panel: trajectory3d.Trajectory3DView(
                self.cursor,
                self.object_name,
                self.frame_context,
            ),
            panel_id=panel_id,
            stack=stack,
            force_replace=force_replace,
        )
        self._set_3d_backend("matplotlib")

    def _set_3d_backend(self: PlayerAppState, backend_name: str) -> None:
        self._selected_3d_backend = backend_name
        self.frame.SetTitle(f"play-oem (3D backend: {backend_name})")
