"""Structural state contract shared by PlayerApp behavior mixins."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from queue import SimpleQueue
from typing import TYPE_CHECKING, Protocol

import wx
from matplotlib.backend_bases import MouseEvent
from matplotlib.backends.backend_wxagg import FigureCanvasWxAgg

from .. import (
    clock,
    control_window,
    cursor,
    series,
    time_range,
    time_unit,
    workspace,
    time_snapping,
)
from ..ground_stations import GroundStation
from ..data_view_panel import DataViewPanelHost
from ..incremental_loader import IncrementalLoader, LoadEvent
from ..oem_data_store import OemDataStore, StoreNotice, StoreSnapshot, TierNotice
from ..saved_state import SavedAppState
from ..station_analysis import StationAnalysisContext
from ..views import data_view_base as base, ground_station_passes, data_view_registry as registry
from ..views.data_view_base import StoreViewContext
from .player_app_support import PanelBuildResources, _OpenDataView

if TYPE_CHECKING:
    from .status_bar import PlaybackStatusBar


@dataclass(frozen=True)
class PlayerCoreConfig:
    """Constructor configuration for one play-oem player instance."""

    clock: clock.PlaybackClock
    """Playback clock shared by the player."""
    series: series.OrbitSeries
    """Computed orbit-series source."""
    time_unit: time_unit.TimeUnit
    """Display unit used by plot data_views."""
    cursor: cursor.StoreCursor
    """OEM state cursor."""
    object_name: str
    """Object name used in titles and labels."""
    frame_context: str
    """Reference-frame context used by plot data_views."""
    dashboard_context: dict[str, str]
    """Initial dashboard metadata."""
    metadata_details: tuple[tuple[str, str], ...]
    """Initial OEM metadata details."""
    tick_interval_ms: int
    """wx timer cadence in milliseconds."""
    render_rate_fps: int | None
    """Optional exact render frame rate."""
    display_time_zone: str
    """Display time zone."""
    time_snapping: bool
    """Whether plot display sampling uses UTC half-second alignment."""
    use_oem_interpolation: bool
    """Whether OEM interpolation metadata should be used."""
    interpolation_method: str
    """Fallback interpolation method."""
    interpolation_degree: int
    """Fallback interpolation degree."""
    oem_interpolation: str | None
    """OEM metadata interpolation method."""
    oem_interpolation_degree: int | None
    """OEM metadata interpolation degree."""
    oem_loaded: bool
    """Whether OEM data is available at startup."""
    loaded_file_name: str | None
    """Initial loaded OEM file name."""
    config_path: str | Path | None
    """Optional play-oem configuration path."""
    state_path: str | Path | None
    """Optional play-oem saved-state path."""
    three_d_backend: str
    """Requested 3D trajectory backend."""

    @classmethod
    def create(
        cls,
        *,
        clock: clock.PlaybackClock,
        series: series.OrbitSeries,
        time_unit: time_unit.TimeUnit,
        cursor: cursor.StoreCursor,
        object_name: str,
        frame_context: str,
        dashboard_context: dict[str, str] | None,
        metadata_details: Sequence[tuple[str, str]],
        tick_interval_ms: int,
        render_rate_fps: int | None,
        display_time_zone: str,
        time_snapping: bool = True,
        use_oem_interpolation: bool,
        interpolation_method: str,
        interpolation_degree: int,
        oem_interpolation: str | None,
        oem_interpolation_degree: int | None,
        oem_loaded: bool,
        loaded_file_name: str | None,
        config_path: str | Path | None,
        state_path: str | Path | None,
        three_d_backend: str,
    ) -> "PlayerCoreConfig":
        """Normalize constructor values into immutable core configuration."""
        return cls(
            clock=clock,
            series=series,
            time_unit=time_unit,
            cursor=cursor,
            object_name=object_name,
            frame_context=frame_context,
            dashboard_context=dict(dashboard_context or {}),
            metadata_details=tuple(metadata_details),
            tick_interval_ms=tick_interval_ms,
            render_rate_fps=render_rate_fps,
            display_time_zone=display_time_zone,
            time_snapping=time_snapping,
            use_oem_interpolation=use_oem_interpolation,
            interpolation_method=interpolation_method,
            interpolation_degree=interpolation_degree,
            oem_interpolation=oem_interpolation,
            oem_interpolation_degree=oem_interpolation_degree,
            oem_loaded=oem_loaded,
            loaded_file_name=loaded_file_name,
            config_path=config_path,
            state_path=state_path,
            three_d_backend=three_d_backend,
        )


@dataclass
class RefreshState:
    """Cohesive state for store and incremental plot refresh scheduling."""

    pending_store_view_ids: set[str] = field(default_factory=set)
    """Panel IDs waiting for a store or incremental refresh."""
    partial_store_view_refresh_ids: set[str] = field(default_factory=set)
    """Panel IDs allowed to refresh derived data before OEM coverage completes."""
    forced_store_view_refresh_ids: set[str] = field(default_factory=set)
    """Panel IDs forced to refresh despite unchanged range and snapshot state."""
    incremental_view_refresh_pending: bool = False
    """Whether a pending refresh should be retained for a later tick."""
    last_incremental_view_refresh_monotonic_s: float | None = None
    """Monotonic timestamp of the latest incremental refresh."""


@dataclass
class LoadState:
    """State owned by progressive OEM loading and snapshot installation."""

    generation: int | None = None
    initial_range_waiting: bool = False
    initial_range_ready: bool = False
    """Loader-generation identifier for the active OEM file."""
    path: str | None = None
    """Normalized path of the active OEM load."""
    first_batch: bool = False
    """Whether the first usable snapshot is installed."""
    failed: bool = False
    """Whether the active load encountered an installation or parse failure."""
    coverage_complete: bool = True
    """Whether full OEM coverage has been installed."""
    pending_slider_bounds: tuple[float, float] | None = None
    """Slider domain bounds discovered before the first snapshot."""
    loading_progress_s: float | None = None
    """Latest TT timestamp loaded into the active store."""
    cursor_anchor_s: float | None = None
    """Time to preserve while incremental coverage is arriving."""


@dataclass
class TimelineRestoreState:
    """Saved and progressively-restored timeline state."""

    playback_bounds: tuple[float, float] | None = None
    """Playback bounds restored for incremental loading."""
    file_playback_bounds: tuple[float, float] | None = None
    """Per-file playback bounds pending coverage validation."""
    viewport: tuple[float, float] | None = None
    """Viewport bounds restored for the active file."""
    file_current_time_s: float | None = None
    """Current TT time restored for the active file."""
    metadata_restored: bool = False
    """Whether segment metadata has been applied to the scrubber."""
    metadata_coverage: tuple[float, float] | None = None
    """OEM coverage associated with restored metadata."""
    metadata_playback: tuple[float, float] | None = None
    """Playback bounds associated with restored metadata."""
    metadata_viewport: tuple[float, float] | None = None
    """Viewport associated with restored metadata."""
    loading_locked: bool = False
    """Whether timeline controls are locked while metadata is loading."""


@dataclass
class StoreState:
    """Active and pending store ownership."""

    active: OemDataStore | None = None
    """Currently active OEM data store."""
    pending: OemDataStore | None = None
    """Store being populated by the pending incremental load."""
    retired: OemDataStore | None = None
    """Previously active store awaiting retirement."""
    view_context: StoreViewContext | None = None
    """Latest snapshot-bound view context."""


class StorePlayerState(Protocol):
    """Store ownership and notice state required by player mixins."""

    _store_notice_queue: SimpleQueue[tuple[OemDataStore, StoreNotice]]
    _store_notice_unsubscribe: Callable[[], None]
    _store_state: StoreState


class LoadPlayerState(Protocol):
    """Incremental-load and coverage state required by player mixins."""

    _incremental_loader: IncrementalLoader
    _oem_loaded: bool
    _installing_incremental_batch: bool
    _load_state: LoadState


class TimelinePlayerState(Protocol):
    """Timeline, scrubber, and playback-range state."""

    _slider_bounds: tuple[float, float]
    _playback_handle_bounds: tuple[float, float]
    _playback_handles_fixed_during_load: bool
    plot_time_range: time_range.PlotTimeRange
    _timeline_restore_state: TimelineRestoreState


class RefreshPlayerState(Protocol):
    """DataView refresh scheduling state."""

    _refresh_state: RefreshState


class PreferencesPlayerState(Protocol):
    """Saved state and configuration ownership."""

    _saved_state: SavedAppState | None
    _persist_saved_state: bool
    _recent_oem_paths: list[str]
    _config_path: str | Path | None
    _state_path: str | Path | None
    _render_rate_config_dirty: bool
    _display_time_zone_config_dirty: bool
    _time_snapping_config_dirty: bool
    _interpolation_config_dirty: bool
    _ground_stations_config_dirty: bool


class PlayerAppState(
    StorePlayerState,
    LoadPlayerState,
    TimelinePlayerState,
    RefreshPlayerState,
    PreferencesPlayerState,
    Protocol,
):
    """Application data and operations required by the extracted mixins."""

    def _open_station_analysis_panel(
        self,
        name: str,
        panel_type: str,
        panel_id: str | None,
        stack: str,
        force_replace: bool,
    ) -> None: ...

    def _should_suppress_partial_store_view_refresh(self) -> bool: ...

    clock: clock.PlaybackClock
    control_window: control_window.ControlWindow
    cursor: cursor.StoreCursor
    frame: wx.Frame
    frame_context: str
    _range_dragging: bool
    _range_drag_last_dispatch_monotonic_s: float | None
    _ground_stations: list[GroundStation]
    _station_analysis_contexts: dict[str, StationAnalysisContext]
    object_name: str
    object_id: str
    series: series.OrbitSeries
    time_unit: time_unit.TimeUnit
    workspace: workspace.Workspace
    wx_app: wx.App
    _closed: bool
    _in_timer_tick: bool
    _last_frame_monotonic_s: float | None
    """Time of the last consumed playback frame period, from a monotonic clock."""
    _render_rate_fps: int
    _display_time_zone: str
    _time_snapping: bool
    _time_sampling_policy: time_snapping.TimeSamplingPolicy
    """Requested render-rate FPS used to calculate each playback time increment."""
    _oem_loaded: bool
    _current_oem_path: str | None
    _use_oem_interpolation: bool
    _interpolation_method: str
    _interpolation_degree: int
    _open_panels: dict[str, _OpenDataView]
    _open_data_views: dict[str, _OpenDataView]
    _clock_unsubscribe: Callable[[], None]
    plot_time_range: time_range.PlotTimeRange
    _panel_data_view_choices: tuple[tuple[str, str], ...]
    _data_views: tuple[str, ...]
    _unknown_data_views: tuple[str, ...]
    _requested_3d_backend: str
    _selected_3d_backend: str | None
    _started: bool
    status_bar: PlaybackStatusBar
    _tick_interval_ms: int
    _timer: wx.Timer
    _data_view_registry: registry.DataViewRegistry
    _recent_oem_menu: wx.Menu
    _recent_menu_parent: wx.Menu
    _recent_menu_item_ids: list[int]
    _initial_time_scrubber_viewport: tuple[float, float] | None
    _dashboard_context: dict[str, str]
    _metadata_details: tuple[tuple[str, str], ...]
    _follow_selection_unsubscribe: Callable[[], None]
    _loaded_file_name: str | None
    _oem_interpolation: str | None
    _oem_interpolation_degree: int | None

    @staticmethod
    def _data_views_for_tier_notice(notice: TierNotice) -> set[str]: ...
    def open_data_views(self, selection: Sequence[str]) -> None: ...
    def _refresh_data_view_stack_layouts(self) -> None: ...

    def _open_data_view(
        self,
        name: str,
        create_data_view: Callable[[wx.Window], base.DataView],
        *,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_elevation_profile_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_generic_elevation_profile_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_azimuth_profile_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_range_profile_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_pass_list_view(
        self,
        initial_station_id: str | None = None,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_sky_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def _open_focused_pass_view(
        self,
        name: str,
        data_view_class: type[
            ground_station_passes.GroundStationPassListView
            | ground_station_passes.GroundStationSkyView
        ],
        panel_id: str | None,
        stack: str,
        force_replace: bool,
        initial_station_id: str | None = None,
    ) -> None: ...
    def _open_matplotlib_trajectory_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def _set_3d_backend(self, backend_name: str) -> None: ...
    def _update_time_display(self) -> None: ...
    def _publish_range_hint(self) -> None: ...
    def _resolved_plot_range(self) -> time_range.ResolvedTimeRange | None: ...
    def _remember_recent_oem(
        self, path: str, *, save_file_ranges: bool = True
    ) -> None: ...
    def _installing_incremental_update(self) -> AbstractContextManager[None]: ...
    def _refresh_recent_files_menu(self) -> None: ...
    def _on_open_file(self, _event: wx.CommandEvent) -> None: ...
    def _formatted_dashboard_context(self) -> dict[str, str]: ...
    def _formatted_metadata_details(self) -> tuple[tuple[str, str], ...]: ...
    def _add_data_view_panel(self, stack: str) -> None: ...
    def _open_pending_data_view(
        self,
        name: str,
        *,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def _resolve_panel_target(
        self, name: str, panel_id: str | None, force_replace: bool
    ) -> tuple[str, str | None, _OpenDataView | None, bool, bool]: ...
    def _create_data_view_panel(
        self,
        name: str,
        panel_id: str,
        stack: str,
        stack_parent: wx.Window,
        panel_ref: list[DataViewPanelHost | None],
    ) -> DataViewPanelHost: ...
    def _panel_is_visible(self, panel: DataViewPanelHost | None) -> bool: ...
    def _insert_data_view_panel(
        self, panel: DataViewPanelHost, stack: str, replacing: _OpenDataView | None
    ) -> None: ...
    def _build_view_content(self, data_view: base.DataView) -> tuple[object, bool]: ...
    def _attach_view_content(
        self,
        name: str,
        panel: DataViewPanelHost,
        content: object,
        *,
        data_view: base.DataView | None = None,
        preserve_aspect_ratio: bool = False,
    ) -> tuple[FigureCanvasWxAgg | None, int | None]: ...
    def _size_opened_panel(
        self, name: str, panel: DataViewPanelHost, replacing: _OpenDataView | None
    ) -> None: ...
    def _register_opened_view(
        self,
        *,
        panel_id: str,
        name: str,
        stack: str,
        panel: DataViewPanelHost,
        resources: PanelBuildResources,
        requires_store_rebuild: bool,
    ) -> _OpenDataView: ...
    def _rollback_open_data_view(
        self,
        *,
        name: str,
        panel_id: str,
        stack: str,
        replacing: _OpenDataView | None,
        panel: DataViewPanelHost | None,
        panel_inserted: bool,
        data_view: base.DataView | None,
        canvas: FigureCanvasWxAgg | None,
        click_callback_id: int | None,
        unsubscribe: Callable[[], None] | None,
    ) -> None: ...
    def _open_station_preset(self, name: str) -> None: ...
    def _set_follow_station_selection(self, enabled: bool) -> None: ...
    def _set_range_dragging(self, dragging: bool) -> None: ...
    def _drag_plot_endpoint(self, name: str, requested_s: float) -> None: ...
    def _set_interpolation_settings(
        self, use_oem_metadata: bool, method: str, degree: int
    ) -> None: ...
    def _active_interpolation_summary(self) -> str: ...
    def _set_display_time_zone(self, display_time_zone: str) -> None: ...
    def _set_time_snapping(self, enabled: bool) -> None: ...
    def _on_frame_close(self, event: wx.CloseEvent) -> None: ...
    def _on_timer(self, _event: wx.TimerEvent) -> None: ...
    def _on_clock_time_changed(self, time_s: float) -> None: ...
    def _initialize_player_frame(
        self,
        three_d_backend: str,
        theme: str,
        loaded_file_name: str | None,
        oem_loaded: bool,
    ) -> None: ...
    def _initialize_workspace_and_controls(self) -> None: ...
    def open_trajectory_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_speed_altitude_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_state_components_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_rtn_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_angular_velocity_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_direction_change_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_distance_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def open_ground_track_view(
        self,
        panel_id: str | None = None,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def _set_ground_track_minimum_elevation(self, value: int) -> None: ...
    def _update_ground_stations(self, stations: list[GroundStation]) -> None: ...
    def _seek_from_ground_station_timeline(self, time_s: float) -> None: ...
    def open_panel_data_view(
        self,
        name: str,
        *,
        panel_id: str,
        stack: str = "middle",
        force_replace: bool = False,
    ) -> None: ...
    def _select_panel_view(self, name: str, panel_id: str, stack: str) -> None: ...
    def _move_panel(self, panel_id: str, offset: int) -> None: ...
    def _duplicate_panel(self, panel_id: str) -> None: ...
    def close_panel(self, panel_id: str) -> None: ...
    def _panel_data_view_label(self, name: str) -> str: ...
    def _dispose_open_data_view(self, panel_id: str) -> None: ...
    def _release_open_data_view_resources(self, opened: _OpenDataView) -> None: ...
    def _on_plot_click(
        self,
        event: MouseEvent,
        data_view: base.DataView | None = None,
    ) -> None: ...
    def _toggle_playback(self) -> None: ...
    def _seek_to_fraction(self, progress: float) -> None: ...
    def _timeline_tooltip_at(self, progress: float) -> str: ...
    def _set_playback_speed(self, speed: float) -> None: ...
    def _set_render_rate_fps(self, render_rate_fps: int) -> None: ...
    def _set_playback_rate(self, rate: float) -> None: ...
    def _play_reverse_at_current_speed(self) -> None: ...
    def _play_forward_at_current_speed(self) -> None: ...
    def _reverse_playback(self) -> None: ...
    def _step_samples(self, count: int) -> None: ...
    def _step_seconds(self, amount_s: float) -> None: ...
    def _jump_to_start(self) -> None: ...
    def _jump_to_end(self) -> None: ...
    def _seek_to_time(self, time_entry_text: str) -> None: ...
    def _dispatch_time_range(
        self,
        resolved: time_range.ResolvedTimeRange | None,
        time_s: float | None = None,
        *,
        dragging: bool | None = None,
    ) -> None: ...
    def _should_defer_incremental_view_refresh(self) -> bool: ...
    def _refresh_incremental_data_views(self, *, force: bool = False) -> None: ...
    def _load_oem_file(self, path: str) -> None: ...
    def _start_incremental_load(self, path: str) -> None: ...
    def _poll_incremental_load(self) -> None: ...
    def _advance_initial_plot(self) -> None: ...
    def _handle_segment_metadata_event(self, event: LoadEvent, path: str) -> None: ...
    def _handle_raw_append_event(self, event: LoadEvent, path: str) -> bool: ...
    def _handle_load_complete_event(self, event: LoadEvent) -> tuple[bool, bool]: ...
    def _handle_load_failed_event(self, event: LoadEvent) -> bool: ...
    def _restore_completed_scrubber_state(self) -> None: ...
    def _install_store_snapshot(
        self, store: OemDataStore, snapshot: StoreSnapshot, path: str
    ) -> None: ...
    def _install_first_store_snapshot(
        self,
        store: OemDataStore,
        snapshot: StoreSnapshot,
        path: str,
        meta: dict[str, object],
    ) -> None: ...
    def _advance_store_snapshot(
        self, store: OemDataStore, snapshot: StoreSnapshot
    ) -> None: ...
    def _apply_pending_playback_bounds(self) -> None: ...
    def _close_pending_oem_store(self) -> None: ...
    def _finish_incremental_metadata(self, completion: object) -> None: ...
    def _saved_state_size(self) -> tuple[int, int]: ...
    def _capture_saved_window_geometry(self) -> None: ...
    def _capture_saved_open_data_views(self) -> None: ...
    def _restore_saved_window_size(self) -> None: ...
    def _restore_saved_window_position(self) -> None: ...
    def _save_application_state(
        self,
        *,
        save_geometry: bool = True,
        save_file_ranges: bool = True,
    ) -> None: ...
    def _save_render_rate_config(self) -> None: ...
    def _save_display_time_zone_config(self) -> None: ...
    def _save_time_snapping_config(self) -> None: ...
    def _save_interpolation_config(self) -> None: ...
    def _save_ground_stations_config(self) -> None: ...
    def _capture_current_file_settings(self) -> None: ...
    def _restore_file_plot_range(self, path: str) -> None: ...
    def _restore_scrubber_from_metadata(
        self,
        path: str,
        coverage: tuple[float, float],
        *,
        use_defaults_for_invalid_state: bool = False,
    ) -> None: ...
    def _restore_file_timeline(
        self, path: str, target_clock: clock.PlaybackClock
    ) -> tuple[float, float] | None: ...
    def _subscribe_store_notices(self, store: OemDataStore) -> None: ...
    def _drain_store_notices(self) -> None: ...
    def _queue_store_view_refresh(self, view_ids: set[str] | None = None) -> None: ...
    def _refresh_store_data_views(self) -> None: ...
    def _begin_time_range_edit(self) -> None: ...
    def _apply_playback_bounds(self, start_s: float, end_s: float) -> None: ...
    def _apply_plot_time_range(
        self, rule: time_range.PlotTimeRange, *, dragging: bool = False
    ) -> None: ...
    def _focus_ground_station_pass(self, start_s: float, end_s: float) -> None: ...
    def _set_plot_endpoint_mode(
        self, name: str, mode: time_range.EndpointMode
    ) -> None: ...
    def _is_time_range_panel_visible(self, panel: object) -> bool: ...
    def _queue_time_range_redraw(
        self, panel: object, *, cursor_only: bool = False
    ) -> None: ...
    def _sync_open_panel(self, panel_id: str) -> None: ...
