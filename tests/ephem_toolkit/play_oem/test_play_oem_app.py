"""Tests for the wxPython playback application lifecycle."""

from __future__ import annotations

import signal
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
from matplotlib.backend_bases import MouseButton
from matplotlib.figure import Figure

import ephem_toolkit.core.ccsds.odm as odm
import ephem_toolkit.play_oem.config as config
from ephem_toolkit.core.time_utils import datetime_to_tt_s, tt_s_to_datetime
from ephem_toolkit.play_oem import time_range
from ephem_toolkit.play_oem.app import (
    player_3d_data_view_factory as trajectory_view_factory,
)
from ephem_toolkit.play_oem.app import player_app as app
from ephem_toolkit.play_oem.app import (
    player_app_preferences,
    player_incremental_loader,
    player_wx_ui,
)
from ephem_toolkit.play_oem.app import player_app_support as app_support
from ephem_toolkit.play_oem.app import (
    player_data_view_factory as player_data_view_factory,
)
from ephem_toolkit.play_oem.app import player_data_view_factory as view_factory
from ephem_toolkit.play_oem.app import player_panel_management as panel_management
from ephem_toolkit.play_oem.app.player_store_data_view_refresh import (
    _append_affects_plot,
    _tier_affects_display,
)
import ephem_toolkit.play_oem.app.player_time_range_actions as time_range_actions
from ephem_toolkit.play_oem.app.player_time_range_actions import _range_needs_update
from ephem_toolkit.play_oem.clock import PlaybackClock
from ephem_toolkit.play_oem.cursor import StoreCursor
from ephem_toolkit.play_oem.ground_stations import GroundStation
from ephem_toolkit.play_oem.oem_data_store import OemDataStore
from ephem_toolkit.play_oem.views.data_view_base import StoreViewContext
from ephem_toolkit.play_oem.incremental_loader import (
    IncrementalLoader,
    LoadEvent,
    LoadEventKind,
)
from ephem_toolkit.play_oem.oem_data_store import (
    AppendNotice,
    LoadStatus,
    StoreSnapshot,
    TierName,
    TierNotice,
)
from ephem_toolkit.play_oem.play_oem_cli import (
    DATA_VIEWS_OPTION,
    build_arg_parser,
    parse_arguments,
)
from ephem_toolkit.play_oem.saved_state import (
    FileSettings,
    SavedAppState,
    TimeScrubberSettings,
    normalize_recent_path,
)
from ephem_toolkit.play_oem.series import SeriesGroupName, compute_orbit_series
from ephem_toolkit.play_oem.time_unit import TimeUnit
from ephem_toolkit.play_oem.widgets.playback_time_slider import PlaybackTimeSlider
from tests.ephem_toolkit.play_oem.cursor_helpers import make_store_cursor


def test_store_notices_are_filtered_by_plot_and_playback_time() -> None:
    plot = time_range.ResolvedTimeRange(10.0, 20.0)
    snapshot = cast(
        StoreSnapshot,
        SimpleNamespace(
            sample_count=5, raw=np.array([[0.0], [10.0], [20.0], [30.0], [40.0]])
        ),
    )
    assert _append_affects_plot(AppendNotice(1, 1, 0, 1, (15.0, 25.0)), plot)
    assert not _append_affects_plot(AppendNotice(1, 1, 0, 1, (30.0, 40.0)), plot)
    outside = TierNotice(1, "station-access", None, "station", 0, 1, (30.0, 40.0))
    assert not _tier_affects_display(outside, snapshot, plot, 5.0)
    assert _tier_affects_display(outside, snapshot, plot, 35.0)
    raw_notice = TierNotice(1, "ground-track", None, None, 1, 2)
    assert _tier_affects_display(raw_notice, snapshot, plot, 35.0)


def test_coverage_growth_does_not_rebuild_an_unchanged_plot_range() -> None:
    plot = time_range.ResolvedTimeRange(10.0, 20.0)
    opened = SimpleNamespace(
        range_initialized=True, applied_range=plot, applied_coverage=(0.0, 30.0)
    )
    assert not _range_needs_update(opened, plot, (0.0, 100.0))
    assert _range_needs_update(opened, time_range.ResolvedTimeRange(10.0, 40.0), (0.0, 100.0))
    assert _range_needs_update(opened, plot, (15.0, 100.0))


def test_seek_grip_drag_dispatches_cursor_updates_at_5hz(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    player._range_dragging = True
    player._range_drag_last_dispatch_monotonic_s = None
    now = [0.0]
    monkeypatch.setattr(
        time_range_actions.time,
        "monotonic",
        lambda: now[0],
    )
    dispatches: list[tuple[object, float]] = []
    player._dispatch_time_range = lambda resolved, time_s: dispatches.append(
        (resolved, time_s)
    )

    player._on_clock_time_changed(150.0)
    assert len(dispatches) == 1
    assert dispatches[-1][1] == 150.0

    now[0] = 0.020
    player._on_clock_time_changed(151.0)
    assert len(dispatches) == 1

    now[0] = 0.220
    player._on_clock_time_changed(152.0)
    assert len(dispatches) == 2
    assert dispatches[-1][1] == 152.0
    player.close()


def test_time_range_dispatch_updates_visible_views_without_full_store_rebuild(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
    )
    player.open_data_view("speed-altitude")
    view = data_views[-1]
    range_updates: list[
        tuple[time_range.ResolvedTimeRange | None, tuple[float, float]]
    ] = []
    view.set_time_range = lambda bounds, coverage: range_updates.append(
        (bounds, coverage)
    )
    queue_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    player._queue_store_view_refresh = lambda *args, **kwargs: queue_calls.append(
        (args, kwargs)
    )
    monkeypatch.setattr(
        player.workspace,
        "is_data_view_panel_visible",
        lambda _panel: True,
        raising=False,
    )
    monkeypatch.setattr(
        player.workspace,
        "queue_data_view_redraw",
        lambda _panel: None,
        raising=False,
    )

    resolved = time_range.ResolvedTimeRange(10.0, 20.0)
    player._dispatch_time_range(resolved, 15.0)

    assert range_updates == [(resolved, (player.clock.t_start, player.clock.t_end))]
    assert queue_calls == []
    assert player._refresh_state.pending_store_view_ids == set()
    player.close()


@pytest.fixture(autouse=True)
def isolate_play_oem_toml_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))


@pytest.mark.parametrize(
    ("initial_rate", "selected_rate", "expected_rate"),
    [
        (1.0, 10.0, 10.0),
        (10.0, 10.0, 20.0),
        (20.0, 10.0, 30.0),
        (90.0, 10.0, 100.0),
        (100.0, 10.0, 10.0),
        (1000.0, 100.0, 100.0),
        (-10.0, -10.0, -20.0),
        (-100.0, -10.0, -10.0),
        (1000.0, -10.0, -10.0),
        (-1000.0, -1000.0, -2000.0),
        (100.0, 1.0, 1.0),
        (-100.0, -1.0, -1.0),
        (100.0, -1.0, -1.0),
    ],
)
def test_playback_rate_selection_handles_direction_progression_and_reset(
    monkeypatch: pytest.MonkeyPatch,
    initial_rate: float,
    selected_rate: float,
    expected_rate: float,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, clock=make_clock(rate=initial_rate, playing=True)
    )

    player._set_playback_rate(selected_rate)

    assert player.clock.rate == expected_rate
    assert player.clock.playing
    assert player.workspace.playback_state == (True, expected_rate)


@pytest.mark.parametrize(
    ("initial_rate", "direction", "expected_rate"),
    [(100.0, -1, -100.0), (-100.0, 1, 100.0)],
)
def test_direction_play_button_preserves_current_speed_and_resumes(
    monkeypatch: pytest.MonkeyPatch,
    initial_rate: float,
    direction: int,
    expected_rate: float,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, clock=make_clock(rate=initial_rate, playing=False)
    )

    play = (
        player._play_reverse_at_current_speed
        if direction < 0
        else player._play_forward_at_current_speed
    )
    play()

    assert player.clock.rate == expected_rate
    assert player.clock.playing
    assert player.workspace.playback_state == (True, expected_rate)


@pytest.mark.parametrize(
    ("initial_rate", "selected_rate"),
    [(100.0, -1.0), (-100.0, 1.0)],
)
def test_one_x_speed_button_sets_rate_without_starting_paused_playback(
    monkeypatch: pytest.MonkeyPatch,
    initial_rate: float,
    selected_rate: float,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, clock=make_clock(rate=initial_rate, playing=False)
    )

    player._set_playback_rate(selected_rate)

    assert player.clock.rate == selected_rate
    assert not player.clock.playing
    assert player.workspace.playback_state == (False, selected_rate)


def test_playback_speed_selection_while_paused_does_not_start_playback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, clock=make_clock(playing=False)
    )

    player._set_playback_rate(100.0)

    assert player.clock.rate == 100.0
    assert not player.clock.playing
    assert player.workspace.playback_state == (False, 100.0)


def test_timeline_tooltip_omits_fractional_seconds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)

    assert "." not in player._timeline_tooltip_at(0.12345)


class FakeEvent:
    def __init__(self) -> None:
        self.skipped = False

    def Skip(self) -> None:
        self.skipped = True


class FakeWxApp:
    instances: list[FakeWxApp] = []

    def __init__(self, _redirect: bool) -> None:
        self.main_loop_calls = 0
        self.destroyed = False
        self.__class__.instances.append(self)

    def MainLoop(self) -> None:
        self.main_loop_calls += 1

    def Destroy(self) -> None:
        self.destroyed = True


class FakePlaybackStatusBar:
    def __init__(self, _parent=None) -> None:
        self.file_name: str | None = None
        self.object: tuple[str, str] | None = None
        self.message = ""

    def set_file_name(self, file_name: str | None) -> None:
        self.file_name = file_name

    def set_object(self, object_name: str, object_id: str = "") -> None:
        self.object = (object_name, object_id)

    def set_message(self, message: str) -> None:
        self.message = message


class FakeFrame:
    def __init__(self, parent, *, title: str, size=None) -> None:
        self.parent = parent
        self.title = title
        self.size = size
        self.bindings: dict[object, Callable[..., object]] = {}
        self.destroyed = False
        self.shown = False
        self.raised = False
        self.focused = False
        self.sizer = None
        self.menu_bar = None
        self.position = (0, 0)

    def SetMenuBar(self, menu_bar) -> None:
        self.menu_bar = menu_bar

    def SetSizer(self, sizer) -> None:
        self.sizer = sizer

    def SetMinSize(self, _size) -> None:
        pass

    def IsMaximized(self) -> bool:
        return False

    def GetSize(self):
        return SimpleNamespace(width=1200, height=800)

    def SetSize(self, size) -> None:
        self.size = size

    def GetPosition(self):
        return SimpleNamespace(x=self.position[0], y=self.position[1])

    def SetPosition(self, position) -> None:
        self.position = tuple(position)

    def SetTitle(self, title: str) -> None:
        self.title = title

    def Bind(self, event_type, callback, _source=None, **_kwargs) -> None:
        self.bindings[event_type] = callback

    def Show(self) -> bool:
        was_shown = self.shown
        self.shown = True
        return not was_shown

    def IsShown(self) -> bool:
        return self.shown

    def Raise(self) -> None:
        self.raised = True

    def SetFocus(self) -> None:
        self.focused = True

    def Layout(self) -> None:
        pass

    def Close(self, *, force: bool = False) -> bool:
        assert force
        if self.destroyed:
            return True
        handler = self.bindings.get(app.wx.EVT_CLOSE)
        if handler is not None:
            handler(FakeEvent())
        # A native frame destroys its descendant windows after EVT_CLOSE.
        for panel in FakeDataViewPanelHost.instances:
            panel.Destroy()
        self.destroyed = True
        return True

    def Destroy(self) -> None:
        self.destroyed = True


class FakeStaticText:
    def __init__(self, _parent, _id: int, label: str) -> None:
        self.label = label
        self.name = ""

    def SetName(self, name: str) -> None:
        self.name = name

    def SetLabel(self, label: str) -> None:
        self.label = label


class FakeMenuBar:
    def __init__(self) -> None:
        self.menus = []

    def Append(self, menu, title: str) -> None:
        self.menus.append((menu, title))


class FakeMenu:
    def __init__(self) -> None:
        self.items = []
        self._next_item_id = 1

    def Append(self, item_id: int, label: str):
        if item_id == app.wx.ID_ANY:
            item_id = self._next_item_id
            self._next_item_id += 1
        self.items.append((item_id, label))
        return SimpleNamespace(GetId=lambda: item_id)

    def Delete(self, item_id: int) -> None:
        self.items = [item for item in self.items if item[0] != item_id]


class FakeBoxSizer:
    def __init__(self, _orientation: int) -> None:
        self.items = []

    def Add(self, item, proportion: int, flags: int, border: int = 0) -> None:
        self.items.append((item, proportion, flags, border))


class FakeTimer:
    def __init__(self, _owner) -> None:
        self.interval: int | None = None
        self.running = False
        self.stop_calls = 0

    def Start(self, interval: int) -> bool:
        self.interval = interval
        self.running = True
        return True

    def Stop(self) -> None:
        self.stop_calls += 1
        self.running = False


class FakeCanvas:
    def __init__(self, parent, _id: int, _figure) -> None:
        self.parent = parent
        self.draw_count = 0
        self.draw_idle_count = 0
        self.callbacks: dict[int, tuple[str, Callable[..., object]]] = {}
        self.disconnected_callbacks: list[int] = []
        self._next_callback_id = 0

    def draw(self) -> None:
        self.draw_count += 1

    def draw_idle(self) -> None:
        self.draw_idle_count += 1

    def mpl_connect(self, event_name: str, callback) -> int:
        self._next_callback_id += 1
        self.callbacks[self._next_callback_id] = (event_name, callback)
        return self._next_callback_id

    def mpl_disconnect(self, callback_id: int) -> None:
        self.disconnected_callbacks.append(callback_id)
        self.callbacks.pop(callback_id, None)

    def emit(self, event_name: str, event) -> None:
        for registered_event, callback in tuple(self.callbacks.values()):
            if registered_event == event_name:
                callback(event)


class FakeDataViewPanelHost:
    instances: list[FakeDataViewPanelHost] = []

    def __init__(
        self,
        parent,
        title: str,
        on_close,
        *,
        is_visible=None,
        on_redraw_request=None,
        panel_id: str,
        **_kwargs,
    ) -> None:
        self.parent = parent
        self.title = title
        self.on_close = on_close
        self.panel_id = panel_id
        self.data_view_scroller = object()
        self.canvas = None
        self.native_content = None
        self.focused = False
        self.destroyed = False
        self.redraw_requests = 0
        self.data_view_choices = _kwargs.get("data_view_choices", ())
        self.selected_view = _kwargs.get("selected_view")
        self.on_view_selected = _kwargs.get("on_view_selected")
        self.on_duplicate = _kwargs.get("on_duplicate")
        self.on_move_up = _kwargs.get("on_move_up")
        self.on_move_down = _kwargs.get("on_move_down")
        self.__class__.instances.append(self)

    def set_matplotlib_content(self, plot_panel) -> None:
        self.plot_panel = plot_panel
        self.canvas = plot_panel.canvas

    def set_native_content(self, content) -> None:
        self.native_content = content

    def request_redraw(self) -> None:
        self.redraw_requests += 1
        if self.canvas is not None:
            self.canvas.draw_idle()

    def draw_if_needed(self) -> None:
        self.request_redraw()

    def draw_initial(self) -> None:
        if self.canvas is not None:
            self.canvas.draw()

    def SetFocus(self) -> None:
        self.focused = True

    def Layout(self) -> None:
        pass

    def Destroy(self) -> bool:
        self.destroyed = True
        return True


class FakeView:
    name = "fake"
    preserve_canvas_aspect_ratio: bool = False

    def __init__(self) -> None:
        self.updated_times: list[float] = []
        self.closed = False
        self.close_calls = 0
        self._cursor_artists = ()

    @property
    def cursor_artists(self):
        return self._cursor_artists

    def build_from_store(self, _context) -> object:
        figure = Figure()
        self._cursor_artists = (figure.subplots().axvline(0.0),)
        return figure

    def update_from_store(self, _context) -> None:
        pass

    def set_time_range(self, _bounds, _coverage) -> None:
        pass

    def update(self, t_s: float) -> None:
        self.updated_times.append(t_s)
        for artist in self._cursor_artists:
            artist.set_xdata([t_s, t_s])

    def close(self) -> None:
        self.close_calls += 1
        self.closed = True


class FakeNativeWindow:
    pass


class FakeEmptyContent(FakeNativeWindow):
    def __init__(self, _parent, _widget_id: int, label: str) -> None:
        self.label = label
        self.name = ""

    def SetName(self, name: str) -> None:
        self.name = name


class FakeNativeView(FakeView):
    def build_from_store(self, _context) -> FakeNativeWindow:
        return FakeNativeWindow()


class FakeControlWindow:
    def __init__(
        self,
        _parent,
        on_toggle_play,
        on_reverse,
        *,
        on_set_render_rate_fps,
        render_rate_fps,
        on_set_interpolation,
        use_oem_interpolation,
        interpolation_method,
        interpolation_degree,
        active_interpolation,
        display_time_zone="UTC",
        on_set_display_time_zone=None,
        on_step_samples,
        on_step_seconds,
        on_jump_to_start,
        on_jump_to_end,
        time_snapping=False,
        on_set_time_snapping=None,
        accelerator_parent=None,
        state_parent=None,
    ) -> None:
        self.settings_scroller = object()
        self.state_scroller = object()
        self.state_parent = state_parent
        self.active_interpolation = active_interpolation
        self.callbacks = {
            "toggle": on_toggle_play,
            "render_rate": on_set_render_rate_fps,
            "interpolation": on_set_interpolation,
            "use_oem_interpolation": use_oem_interpolation,
            "interpolation_method": interpolation_method,
            "interpolation_degree": interpolation_degree,
            "reverse": on_reverse,
            "step_samples": on_step_samples,
            "step_seconds": on_step_seconds,
            "jump_to_start": on_jump_to_start,
            "jump_to_end": on_jump_to_end,
        }
        self.accelerator_parent = accelerator_parent

    def bind_time_entry(self, _time_entry) -> None:
        pass

    def update_active_interpolation(self, summary: str) -> None:
        self.active_interpolation = summary

    def update_current_state(self, state) -> None:
        self.current_state = state


class FakeWorkspace:
    def __init__(
        self,
        frame,
        on_seek,
        *,
        timeline_enabled,
        context=None,
        details=(),
        **_kwargs,
    ) -> None:
        self.frame = frame
        self.on_seek = on_seek
        self.timeline_enabled = timeline_enabled
        self.context = context
        self.details = details
        self.settings_page = object()
        self.state_page = object()
        self.main_stack = object()
        self.additional_stack = object()
        self.data_view_panels = []
        self.progress = 0.0
        self.current_utc = ""
        self.time_scrubber_viewport = _kwargs.get("time_scrubber_viewport")
        self.timeline_time_entry = object()
        self.callbacks = {"seek_to_time": _kwargs["on_seek_to_time"]}
        self.time_errors: list[str] = []
        self.playback_speed_buttons = {
            rate: SimpleNamespace(SetFocus=lambda: None)
            for rate in (-1000.0, -100.0, -10.0, 10.0, 100.0, 1000.0)
        }
        self.playback_state = None
        self.settings_content = None
        self.state_content = None
        self.neutral_focus_count = 0

    def set_settings_content(self, panel) -> None:
        self.settings_content = panel

    def set_state_content(self, panel) -> None:
        self.state_content = panel

    def focus_neutral_target(self) -> None:
        self.neutral_focus_count += 1

    def set_oem_loaded(self, _loaded: bool) -> None:
        pass

    def select_ground_stations(self) -> None:
        pass

    def update_oem_information(self, _context, _details, _timeline_enabled) -> None:
        pass

    def set_time_range_controls(self, *controls, **options) -> None:
        self.time_range_controls = controls
        self.time_range_control_options = options
        slider = getattr(self, "timeline_slider", None)
        set_viewport = getattr(slider, "set_viewport", None)
        if callable(set_viewport) and len(controls) >= 5:
            set_viewport(controls[4])

    def update_timeline(
        self, progress: float, current_utc: str, *, playing: bool = False
    ) -> None:
        self.progress = progress
        self.current_utc = current_utc

    def show_time_error(self, message: str) -> None:
        self.time_errors.append(message)

    def clear_time_error(self) -> None:
        self.time_errors.clear()

    def set_current_time_entry(self, current_utc: str) -> None:
        self.current_utc = current_utc

    def update_playback_state(self, playing: bool, rate: float) -> None:
        self.playback_state = (playing, rate)

    def add_data_view_panel(self, panel, stack: str = "middle") -> None:
        panel.stack = stack
        self.data_view_panels.append(panel)

    def remove_data_view_panel(self, panel, stack: str = "middle") -> None:
        self.data_view_panels.remove(panel)

    def replace_data_view_panel(self, old_panel, new_panel, stack: str = "middle") -> None:
        new_panel.stack = stack
        self.data_view_panels[self.data_view_panels.index(old_panel)] = new_panel

    def draw_initial_data_views(self) -> None:
        for panel in self.data_view_panels:
            panel.draw_initial()

    def queue_data_view_redraw(self, panel) -> None:
        panel.draw_if_needed()

    def close(self) -> None:
        pass


def make_states() -> list[np.ndarray]:
    return [
        np.array([7_000_000.0, 0.0, 0.0, 0.0, 7_500.0, 0.0]),
        np.array([0.0, 7_000_000.0, 0.0, -7_500.0, 0.0, 0.0]),
    ]


def make_clock(
    *,
    t_now: float = 100.0,
    rate: float = 1.0,
    playing: bool = False,
    loop: bool = False,
) -> PlaybackClock:
    return PlaybackClock(
        100.0,
        200.0,
        t_now=t_now,
        rate=rate,
        playing=playing,
        loop=loop,
        sample_times=(100.0, 200.0),
    )


def make_app(
    monkeypatch: pytest.MonkeyPatch,
    *,
     data_views: tuple[str, ...] = ("overview",),
    three_d_backend: str = "matplotlib",
    existing_wx_app: FakeWxApp | None = None,
    clock: PlaybackClock | None = None,
    tick_interval_ms: int = 33,
    render_rate_fps: int | None = None,
    saved_state: SavedAppState | None = None,
    config_path=None,
    state_path=None,
    initial_file_path: str | None = None,
    oem_loaded: bool = True,
) -> tuple[Any, list[FakeView], list[FakeCanvas], list[FakeFrame]]:
    frames: list[FakeFrame] = []
    created_data_views: list[FakeView] = []
    canvases: list[FakeCanvas] = []
    FakeDataViewPanelHost.instances = []
    monkeypatch.setattr(app.wx, "GetApp", lambda: existing_wx_app)
    monkeypatch.setattr(app.wx, "App", FakeWxApp)
    monkeypatch.setattr(
        app.wx, "Frame", lambda *args, **kwargs: _frame(*args, **kwargs)
    )
    monkeypatch.setattr(
        player_wx_ui,
        "PlaybackStatusBar",
        FakePlaybackStatusBar,
    )
    monkeypatch.setattr(app.wx, "MenuBar", FakeMenuBar)
    monkeypatch.setattr(app.wx, "Menu", FakeMenu)
    monkeypatch.setattr(app.wx, "StaticText", FakeEmptyContent)
    monkeypatch.setattr(app.wx, "Window", FakeNativeWindow)
    monkeypatch.setattr(app.wx, "BoxSizer", FakeBoxSizer)
    monkeypatch.setattr(app.wx, "Timer", FakeTimer)
    monkeypatch.setattr(app.wx, "CallAfter", lambda callback, *args: callback(*args))
    monkeypatch.setattr(app.control_window, "ControlWindow", FakeControlWindow)
    monkeypatch.setattr(app.workspace, "Workspace", FakeWorkspace)
    monkeypatch.setattr(panel_management, "DataViewPanelHost", FakeDataViewPanelHost)
    def matplotlib_panel(
        parent,
        figure,
        *,
        preserve_aspect_ratio=False,
    ):
        canvas = _canvas(parent, -1, figure)
        return SimpleNamespace(
            figure=figure,
            canvas=canvas,
            preserve_aspect_ratio=preserve_aspect_ratio,
        )

    monkeypatch.setattr(panel_management, "MatplotlibWxAggPanel", matplotlib_panel)
    monkeypatch.setattr(app.wx, "EVT_CLOSE", "close")
    monkeypatch.setattr(app.wx, "EVT_TIMER", "timer")
    monkeypatch.setattr(app.wx, "ID_ANY", -1)
    monkeypatch.setattr(app.wx, "VERTICAL", 1)
    monkeypatch.setattr(app.wx, "EXPAND", 2)
    monkeypatch.setattr(app.wx, "ALL", 4)

    def _frame(*args, **kwargs) -> FakeFrame:
        frame = FakeFrame(*args, **kwargs)
        frames.append(frame)
        return frame

    def _canvas(*args) -> FakeCanvas:
        canvas = FakeCanvas(*args)
        canvases.append(canvas)
        return canvas

    def create_data_view(*_args, **_kwargs) -> FakeView:
        view = FakeView()
        created_data_views.append(view)
        return view

    def create_trajectory_view(*args, **kwargs) -> FakeView:
        view = create_data_view(*args, **kwargs)
        view.preserve_canvas_aspect_ratio = True
        return view

    monkeypatch.setattr(view_factory.speed_altitude, "SpeedAltitudeView", create_data_view)
    monkeypatch.setattr(view_factory.rtn, "RtnDeltaView", create_data_view)
    monkeypatch.setattr(
        view_factory.angular_velocity, "AngularVelocityView", create_data_view
    )
    monkeypatch.setattr(
        view_factory.direction_change, "DirectionChangeView", create_data_view
    )
    monkeypatch.setattr(view_factory.distance, "GeocentricDistanceView", create_data_view)
    monkeypatch.setattr(
        player_data_view_factory.ground_track_view,
        "GroundTrackView",
        create_data_view,
    )
    monkeypatch.setattr(
        view_factory.state_components, "StateComponentsView", create_data_view
    )
    monkeypatch.setattr(
        trajectory_view_factory.trajectory3d,
        "Trajectory3DView",
        create_trajectory_view,
    )
    timestamps = [100.0, 200.0]
    series = compute_orbit_series(timestamps, make_states(), TimeUnit.MINUTES)
    # PlayerApp is typed against native wx controls; these tests replace them
    # with fakes, so expose the resulting test instance dynamically.
    player = app.PlayerApp(
        make_clock() if clock is None else clock,
        series,
        TimeUnit.MINUTES,
        make_store_cursor(timestamps, make_states())[1],
        "TEST",
        "GCRF / Earth",
        data_views=data_views,
        three_d_backend=three_d_backend,
        tick_interval_ms=tick_interval_ms,
        render_rate_fps=render_rate_fps,
        saved_state=saved_state,
        config_path=config_path,
        state_path=state_path,
        initial_file_path=initial_file_path,
        oem_loaded=oem_loaded,
    )
    if oem_loaded:
        store = OemDataStore()
        epoch = store.begin(len(timestamps))
        reservation = store.reserve(len(timestamps), epoch=epoch)
        reservation.raw[:, 0] = timestamps
        reservation.raw[:, 1:7] = np.asarray(make_states())
        reservation.segment_ids[:] = [0, 0]
        store.commit(reservation, len(timestamps))
        store.mark_complete(
            epoch,
            (),
            (("CENTER_NAME", "EARTH"), ("REF_FRAME", "GCRF")),
        )
        player._store_state.active = store
        player._store_state.view_context = StoreViewContext.capture(
            store,
            time_unit=TimeUnit.MINUTES,
            plot_range=time_range.ResolvedTimeRange(100.0, 200.0),
            coverage=(100.0, 200.0),
        )
    return player, created_data_views, canvases, frames


def test_ground_station_edits_persist_to_selected_user_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    config_path = tmp_path / "play-oem.toml"
    config_path.write_text("config_version = 1\n")
    player, _data_views, _canvases, _frames = make_app(monkeypatch, config_path=config_path)
    station = GroundStation("station", "Site", 10.0, 20.0, 30.0)

    player._update_ground_stations([station])

    assert config.load_config(config_path).ground_stations == (station,)

    player._update_ground_stations([])

    loaded = config.load_config(config_path)
    assert loaded.ground_stations == ()
    assert loaded.ground_stations_configured


def test_ground_station_updates_refresh_open_station_data_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    station = GroundStation("station", "Site", 10.0, 20.0, 30.0)
    updates: list[tuple[GroundStation, ...]] = []
    monkeypatch.setattr(player, "_save_ground_stations_config", lambda: None)
    player._open_panels["ground-track"] = cast(
        Any,
        SimpleNamespace(
            data_view=SimpleNamespace(
                set_stations=lambda stations: updates.append(tuple(stations))
            )
        ),
    )
    player._open_panels["pass-list"] = cast(
        Any,
        SimpleNamespace(
            data_view=SimpleNamespace(
                set_stations=lambda stations: updates.append(tuple(stations))
            )
        ),
    )

    player._update_ground_stations([station])
    player._update_ground_stations([])

    assert updates == [(station,), (station,), (), ()]


def test_elevation_and_legacy_saved_panel_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    opened: list[str] = []
    monkeypatch.setattr(
        player,
        "_open_data_view",
        lambda name, _create_data_view, **_kwargs: opened.append(name),
    )

    player.open_panel_data_view("elevation-profile", panel_id="elevation")
    player.open_panel_data_view(
        "generic-elevation-profile",
        panel_id="legacy-generic-elevation",
    )
    player.open_panel_data_view("removed-view", panel_id="removed")
    player.open_panel_data_view("pass-list", panel_id="passes")

    assert opened == [
        "elevation-profile",
        app_support.EMPTY_DATA_VIEW,
        app_support.EMPTY_DATA_VIEW,
        "pass-list",
    ]


def test_comparison_station_selection_follows_only_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    main = player._station_analysis_contexts["middle"]
    comparison = player._station_analysis_contexts["right"]

    main.select_station("main-station")
    main.select_interval((10.0, 20.0))
    assert comparison.selection.station_id is None

    player._set_follow_station_selection(True)
    assert comparison.selection.station_id == "main-station"
    assert comparison.selection.interval_key == (10.0, 20.0)

    main.select_interval((30.0, 40.0))
    assert comparison.selection.interval_key == (30.0, 40.0)
    player._set_follow_station_selection(False)
    main.select_interval((50.0, 60.0))
    assert comparison.selection.interval_key == (30.0, 40.0)





def test_replacing_pass_panel_for_new_oem_retains_station_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    station = GroundStation("station", "Site", 10.0, 20.0, 30.0)
    player._ground_stations = [station]
    monkeypatch.setattr(
        player.workspace, "select_ground_stations", lambda: None, raising=False
    )
    player._open_panels["panel"] = cast(
        Any,
        SimpleNamespace(
            data_view=SimpleNamespace(selected_station_id=station.station_id)
        ),
    )
    created: list[Any] = []

    def capture_view(_name, create_data_view, **_kwargs) -> None:
        created.append(create_data_view(cast(Any, None)))

    monkeypatch.setattr(player, "_open_data_view", capture_view)

    player.open_pass_list_view(
        panel_id="panel",
        force_replace=True,
    )

    assert len(created) == 1
    assert created[0].selected_station_id == station.station_id


def test_focus_ground_station_pass_changes_plot_range_without_seeking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, clock=make_clock(t_now=150.0, playing=True)
    )
    initial_time = player.clock.t_now

    player._focus_ground_station_pass(120.0, 180.0)

    assert player.clock.t_now == initial_time
    assert player.plot_time_range.enabled
    assert player.plot_time_range.start == time_range.TimeRangeEndpoint("fixed", 120.0)
    assert player.plot_time_range.end == time_range.TimeRangeEndpoint("fixed", 180.0)


def test_open_file_dialog_accepts_lower_and_uppercase_oem_extensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dialog_arguments: dict[str, Any] = {}

    class FakeFileDialog:
        def __init__(self, _parent: object, **kwargs: Any) -> None:
            dialog_arguments.update(kwargs)

        def ShowModal(self) -> int:
            return app.wx.ID_CANCEL

        def Destroy(self) -> None:
            pass

    monkeypatch.setattr(app.wx, "FileDialog", FakeFileDialog)
    player, _data_views, _canvases, _frames = make_app(monkeypatch)

    player._on_open_file(cast(app.wx.CommandEvent, None))

    assert dialog_arguments["wildcard"] == (
        "OEM files (*.oem, *.OEM)|*.oem;*.OEM|All files (*.*)|*.*"
    )


def test_start_uses_one_wx_app_and_opens_the_selected_data_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, canvases, frames = make_app(
        monkeypatch,
        data_views=("state-components",),
        clock=make_clock(t_now=150.0, rate=-10.0, playing=True, loop=True),
        tick_interval_ms=40,
    )

    player.start()

    assert player.wx_app.main_loop_calls == 0
    assert len(frames) == 1
    assert frames[0].title == "play-oem (3D backend: matplotlib)"
    assert frames[0].shown
    assert len(data_views) == len(canvases) == 1
    assert player._open_data_views["state-components"].panel in player.workspace.data_view_panels
    content_scroller = player._open_data_views["state-components"].panel.data_view_scroller
    assert canvases[0].parent is content_scroller
    assert data_views[0].updated_times == [150.0]
    assert player._timer.interval == 40
    assert player._timer.running
    assert player.clock.t_now == 150.0
    assert player.clock.rate == -10.0
    assert player.clock.playing
    assert player.clock.loop
    assert player.workspace.progress == 0.5
    assert player.workspace.settings_content is player.control_window.settings_scroller
    assert player.control_window.state_parent is player.workspace.state_page
    assert player.workspace.state_content is player.control_window.state_scroller

    player.close()


def test_wx_timer_advances_clock_and_updates_timeline_and_data_views(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    monotonic_time = [0.0]
    monkeypatch.setattr(app.time, "monotonic", lambda: monotonic_time[0])
    config_path = tmp_path / "play-oem.toml"
    player, data_views, canvases, _frames = make_app(
        monkeypatch,
        clock=make_clock(rate=10.0, playing=True),
        config_path=config_path,
    )
    player.start()
    player.control_window.callbacks["render_rate"](1)
    assert player._timer.interval == 1000
    # Timer dispatch must preserve exact ten-second steps at 1 FPS and 10x speed.
    for expected_time in (110.0, 120.0, 130.0):
        monotonic_time[0] += 1.0
        player._on_timer(SimpleNamespace())
        assert player.clock.t_now == expected_time
        assert all(view.updated_times[-1] == expected_time for view in data_views)

    assert player.workspace.progress == pytest.approx(0.3)
    assert player.workspace.current_utc
    assert player.workspace.playback_state == (True, 10.0)
    assert all(canvas.draw_idle_count == 4 for canvas in canvases)

    # Changing FPS while playing updates both cadence and simulated step size.
    player.control_window.callbacks["render_rate"](2)
    monotonic_time[0] += 0.5
    player._on_timer(SimpleNamespace())
    assert player._timer.interval == 500
    assert player.clock.t_now == 135.0

    assert not config_path.exists()
    player.close()
    assert config.load_config(config_path).render_rate_fps == 2


def test_start_moves_focus_out_of_settings_controls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)

    player.start()

    assert player.workspace.neutral_focus_count == 1
    player.close()


def test_interpolation_settings_update_cursor_and_save_to_config(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    config_path = tmp_path / "play-oem.toml"
    player, _data_views, _canvases, _frames = make_app(monkeypatch, config_path=config_path)
    interpolation_calls: list[tuple[str | None, int | None]] = []
    set_interpolation = StoreCursor.set_interpolation

    def track_set_interpolation(
        cursor: StoreCursor,
        interpolation: str | None,
        interpolation_degree: int | None,
    ) -> None:
        interpolation_calls.append((interpolation, interpolation_degree))
        set_interpolation(cursor, interpolation, interpolation_degree)

    monkeypatch.setattr(StoreCursor, "set_interpolation", track_set_interpolation)

    player.control_window.callbacks["interpolation"](False, "lagrange", 3)

    assert player._interpolation_config_dirty
    assert interpolation_calls == [("lagrange", 3)]
    assert player.control_window.active_interpolation == "Lagrange, degree 3 (Settings)"
    player.close()

    loaded_config = config.load_config(config_path)
    assert not loaded_config.use_oem_interpolation
    assert loaded_config.interpolation_method == "lagrange"
    assert loaded_config.interpolation_degree == 3


def test_active_interpolation_summary_identifies_oem_metadata_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, config_path=tmp_path / "play-oem.toml"
    )
    player._oem_interpolation = "Lagrange"
    player._oem_interpolation_degree = 5

    player.control_window.callbacks["interpolation"](True, "hermite", 5)

    assert player.control_window.active_interpolation == (
        "Lagrange, degree 5 (OEM metadata)"
    )
    player.close()


def test_explicit_render_rate_is_not_reconstructed_from_rounded_interval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        tick_interval_ms=34,
        render_rate_fps=30,
    )

    assert player._render_rate_fps == 30

    player.close()


def test_invalid_render_rate_does_not_mutate_supplied_playback_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = make_clock(t_now=150.0)
    clock.set_playback_bounds(120.0, 180.0)
    notifications: list[float] = []
    clock.subscribe(notifications.append)
    cursor = make_store_cursor([100.0, 200.0], make_states())[1]
    interpolation_calls: list[tuple[str | None, int | None]] = []
    monkeypatch.setattr(
        cursor,
        "set_interpolation",
        lambda interpolation, degree: interpolation_calls.append(
            (interpolation, degree)
        ),
    )

    with pytest.raises(ValueError, match="render_rate_fps"):
        app.PlayerApp(
            clock,
            compute_orbit_series([100.0, 200.0], make_states(), TimeUnit.MINUTES),
            TimeUnit.MINUTES,
            cursor,
            "TEST",
            "GCRF / Earth",
            render_rate_fps=0,
        )

    assert (clock.playback_start, clock.playback_end) == (120.0, 180.0)
    assert notifications == []
    assert interpolation_calls == []


def test_failed_final_workspace_setup_does_not_subscribe_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = make_clock()
    subscriptions: list[Callable[[float], None]] = []
    subscribe = clock.subscribe

    def track_subscription(observer: Callable[[float], None]) -> Callable[[], None]:
        subscriptions.append(observer)
        return subscribe(observer)

    def fail_set_oem_loaded(_workspace: FakeWorkspace, _loaded: bool) -> None:
        raise RuntimeError("workspace initialization failed")

    monkeypatch.setattr(clock, "subscribe", track_subscription)
    monkeypatch.setattr(FakeWorkspace, "set_oem_loaded", fail_set_oem_loaded)

    with pytest.raises(RuntimeError, match="workspace initialization failed"):
        make_app(monkeypatch, clock=clock)

    assert subscriptions == []


@pytest.mark.parametrize("reuse_wx_app", [False, True])
def test_workspace_initialization_failure_destroys_created_frame_and_preserves_wx_app(
    monkeypatch: pytest.MonkeyPatch,
    reuse_wx_app: bool,
) -> None:
    destroyed_frames: list[FakeFrame] = []
    original_destroy = FakeFrame.Destroy
    existing_wx_app = FakeWxApp(False) if reuse_wx_app else None
    app_count_before_construction = len(FakeWxApp.instances)

    def track_destroy(frame: FakeFrame) -> None:
        destroyed_frames.append(frame)
        original_destroy(frame)

    def fail_workspace_init(_workspace: FakeWorkspace, *_args, **_kwargs) -> None:
        raise RuntimeError("workspace initialization failed")

    monkeypatch.setattr(FakeFrame, "Destroy", track_destroy)
    monkeypatch.setattr(FakeWorkspace, "__init__", fail_workspace_init)

    with pytest.raises(RuntimeError, match="workspace initialization failed"):
        make_app(monkeypatch, existing_wx_app=existing_wx_app)

    assert len(destroyed_frames) == 1
    assert destroyed_frames[0].destroyed
    if existing_wx_app is None:
        assert len(FakeWxApp.instances) == app_count_before_construction + 1
        wx_app = FakeWxApp.instances[-1]
    else:
        assert len(FakeWxApp.instances) == app_count_before_construction
        wx_app = existing_wx_app
    assert not wx_app.destroyed


def test_control_window_initialization_failure_closes_workspace_and_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    destroyed_frames: list[FakeFrame] = []
    closed_workspaces: list[FakeWorkspace] = []
    original_destroy = FakeFrame.Destroy

    def track_destroy(frame: FakeFrame) -> None:
        destroyed_frames.append(frame)
        original_destroy(frame)

    def track_workspace_close(workspace: FakeWorkspace) -> None:
        closed_workspaces.append(workspace)

    def fail_control_window_init(
        _control_window: FakeControlWindow, *_args, **_kwargs
    ) -> None:
        raise RuntimeError("control window initialization failed")

    monkeypatch.setattr(FakeFrame, "Destroy", track_destroy)
    monkeypatch.setattr(FakeWorkspace, "close", track_workspace_close)
    monkeypatch.setattr(FakeControlWindow, "__init__", fail_control_window_init)

    with pytest.raises(RuntimeError, match="control window initialization failed"):
        make_app(monkeypatch)

    assert len(destroyed_frames) == 1
    assert destroyed_frames[0].destroyed
    assert len(closed_workspaces) == 1


def test_control_content_attachment_failure_closes_workspace_and_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    destroyed_frames: list[FakeFrame] = []
    closed_workspaces: list[FakeWorkspace] = []
    original_destroy = FakeFrame.Destroy

    def track_destroy(frame: FakeFrame) -> None:
        destroyed_frames.append(frame)
        original_destroy(frame)

    def track_workspace_close(workspace: FakeWorkspace) -> None:
        closed_workspaces.append(workspace)

    def fail_set_settings_content(_workspace: FakeWorkspace, _panel) -> None:
        raise RuntimeError("control content attachment failed")

    monkeypatch.setattr(FakeFrame, "Destroy", track_destroy)
    monkeypatch.setattr(FakeWorkspace, "close", track_workspace_close)
    monkeypatch.setattr(
        FakeWorkspace,
        "set_settings_content",
        fail_set_settings_content,
    )

    with pytest.raises(RuntimeError, match="control content attachment failed"):
        make_app(monkeypatch)

    assert len(destroyed_frames) == 1
    assert destroyed_frames[0].destroyed
    assert len(closed_workspaces) == 1


def test_final_setup_failure_cleans_timer_workspace_frame_and_clock_observer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = make_clock()
    subscriptions: list[Callable[[float], None]] = []
    subscribe = clock.subscribe
    timers: list[FakeTimer] = []
    destroyed_frames: list[FakeFrame] = []
    closed_workspaces: list[FakeWorkspace] = []
    original_timer_init = FakeTimer.__init__
    original_destroy = FakeFrame.Destroy

    def track_subscription(observer: Callable[[float], None]) -> Callable[[], None]:
        subscriptions.append(observer)
        return subscribe(observer)

    def track_timer_init(timer: FakeTimer, owner) -> None:
        original_timer_init(timer, owner)
        timers.append(timer)

    def track_destroy(frame: FakeFrame) -> None:
        destroyed_frames.append(frame)
        original_destroy(frame)

    def track_workspace_close(workspace: FakeWorkspace) -> None:
        closed_workspaces.append(workspace)

    def fail_set_oem_loaded(_workspace: FakeWorkspace, _loaded: bool) -> None:
        raise RuntimeError("workspace setup failed")

    monkeypatch.setattr(clock, "subscribe", track_subscription)
    monkeypatch.setattr(FakeTimer, "__init__", track_timer_init)
    monkeypatch.setattr(FakeFrame, "Destroy", track_destroy)
    monkeypatch.setattr(FakeWorkspace, "close", track_workspace_close)
    monkeypatch.setattr(FakeWorkspace, "set_oem_loaded", fail_set_oem_loaded)

    with pytest.raises(RuntimeError, match="workspace setup failed"):
        make_app(monkeypatch, clock=clock)

    assert subscriptions == []
    assert len(timers) == 1
    assert not timers[0].running
    assert timers[0].stop_calls == 1
    assert len(closed_workspaces) == 1
    assert len(destroyed_frames) == 1
    assert destroyed_frames[0].destroyed


def test_cleanup_failure_is_logged_without_masking_initialization_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    destroyed_frames: list[FakeFrame] = []
    original_destroy = FakeFrame.Destroy

    def track_destroy(frame: FakeFrame) -> None:
        destroyed_frames.append(frame)
        original_destroy(frame)

    def fail_set_oem_loaded(_workspace: FakeWorkspace, _loaded: bool) -> None:
        raise RuntimeError("workspace setup failed")

    def fail_workspace_close(_workspace: FakeWorkspace) -> None:
        raise RuntimeError("workspace cleanup failed")

    monkeypatch.setattr(FakeFrame, "Destroy", track_destroy)
    monkeypatch.setattr(FakeWorkspace, "close", fail_workspace_close)
    monkeypatch.setattr(FakeWorkspace, "set_oem_loaded", fail_set_oem_loaded)

    with caplog.at_level("ERROR"):
        with pytest.raises(RuntimeError, match="workspace setup failed"):
            make_app(monkeypatch)

    assert len(destroyed_frames) == 1
    assert destroyed_frames[0].destroyed
    assert any(
        "Failed to clean up workspace after PlayerApp initialization failed"
        in record.message
        for record in caplog.records
    )


def test_native_partial_startup_cleanup_destroys_real_wx_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wx = app.wx
    if not wx.App.IsDisplayAvailable():
        pytest.skip("wx cannot connect to the available display")
    wx_app = wx.App.Get() or wx.App(False)
    real_frame_class = wx.Frame
    real_timer_class = wx.Timer
    frames = []
    timers = []
    closed_workspaces = []
    clock = make_clock()
    subscriptions: list[Callable[[float], None]] = []
    subscribe = clock.subscribe

    def create_frame(*args, **kwargs):
        frame = real_frame_class(*args, **kwargs)
        frames.append(frame)
        return frame

    def create_timer(*args, **kwargs):
        timer = real_timer_class(*args, **kwargs)
        timers.append(timer)
        return timer

    def track_workspace_close(workspace) -> None:
        closed_workspaces.append(workspace)
        original_workspace_close(workspace)

    def track_subscription(observer: Callable[[float], None]):
        subscriptions.append(observer)
        return subscribe(observer)

    def fail_set_oem_loaded(_workspace, _loaded: bool) -> None:
        raise RuntimeError("native workspace setup failed")

    original_workspace_close = app.workspace.Workspace.close
    monkeypatch.setattr(wx, "Frame", create_frame)
    monkeypatch.setattr(wx, "Timer", create_timer)
    monkeypatch.setattr(app.workspace.Workspace, "close", track_workspace_close)
    monkeypatch.setattr(app.workspace.Workspace, "set_oem_loaded", fail_set_oem_loaded)
    monkeypatch.setattr(clock, "subscribe", track_subscription)

    try:
        with pytest.raises(RuntimeError, match="native workspace setup failed"):
            app.PlayerApp(
                clock,
                compute_orbit_series([100.0, 200.0], make_states(), TimeUnit.MINUTES),
                TimeUnit.MINUTES,
                StoreCursor.empty(),
                "TEST",
                "GCRF / Earth",
                data_views=("overview",),
                oem_loaded=False,
            )

        assert wx.App.Get() is wx_app
        assert len(frames) == 1
        assert len(timers) == 1
        assert not timers[0].IsRunning()
        assert subscriptions == []
        assert len(closed_workspaces) == 1
        assert closed_workspaces[0]._data_view_redraw_timer is None
        assert all(
            timer is None
            for timer in closed_workspaces[0]._data_view_scroll_timers.values()
        )

        frame = frames[0]
        frame_id = id(frame)
        wx.YieldIfNeeded()

        assert not any(
            id(window) == frame_id
            for window in cast(Any, wx.GetTopLevelWindows)()
        )
        with pytest.raises(RuntimeError):
            frame.GetHandle()
    finally:
        frame_ids = {id(frame) for frame in frames}
        for window in cast(Any, wx.GetTopLevelWindows)():
            if id(window) in frame_ids:
                window.Destroy()
        wx.YieldIfNeeded()


def test_playback_pause_state_updates_when_playback_reaches_an_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monotonic_time = [0.0]
    monkeypatch.setattr(app.time, "monotonic", lambda: monotonic_time[0])
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("state-components",),
        clock=make_clock(t_now=199.5, playing=True),
        tick_interval_ms=1000,
    )

    player.start()
    monotonic_time[0] += 1.0
    player._on_timer(SimpleNamespace())

    assert player.clock.t_now == 200.0
    assert not player.clock.playing
    assert player.workspace.playback_state == (False, 1.0)
    player.close()


def test_workspace_timeline_uses_the_existing_fraction_seek_callback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    player.start()

    player.workspace.on_seek(0.5)

    assert player.clock.t_now == 150.0
    assert player.workspace.progress == 0.5
    player.close()


def test_data_view_seek_updates_playback_ui(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    player.start()

    player._seek_from_data_view(150.0)

    assert player.clock.t_now == 150.0
    assert player.workspace.progress == 0.5
    assert player.workspace.current_utc
    player.close()


def test_matplotlib_cursor_updates_use_full_redraw_not_partial_blits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("speed-altitude",)
    )
    def agg_panel(
        parent,
        figure,
        *,
        preserve_aspect_ratio=False,
    ):
        canvas = FigureCanvasAgg(figure)
        return SimpleNamespace(
            figure=figure,
            canvas=canvas,
            preserve_aspect_ratio=preserve_aspect_ratio,
        )

    monkeypatch.setattr(panel_management, "MatplotlibWxAggPanel", agg_panel)

    player.start()
    opened = player._open_data_views["speed-altitude"]
    canvas = opened.canvas
    assert canvas is not None and canvas.supports_blit
    redraw_calls: list[bool] = []
    partial_blit_calls: list[bool] = []
    restore_region = canvas.restore_region
    blit = canvas.blit
    draw_idle = canvas.draw_idle
    canvas.restore_region = lambda *args, **kwargs: (
        partial_blit_calls.append(True),
        restore_region(*args, **kwargs),
    )[1]
    canvas.blit = lambda *args, **kwargs: (
        partial_blit_calls.append(True),
        blit(*args, **kwargs),
    )[1]
    canvas.draw_idle = lambda: (redraw_calls.append(True), draw_idle())[1]

    player.clock.seek(150.0)
    assert len(redraw_calls) == 1
    assert not partial_blit_calls
    assert all(not artist.get_animated() for artist in opened.data_view.cursor_artists)
    player.close()


def test_slow_redraw_skips_frames_and_catches_up_the_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monotonic_values = iter((0.0, 0.05, 0.09, 0.16))
    monkeypatch.setattr(app.time, "monotonic", lambda: next(monotonic_values))
    player, data_views, canvases, _frames = make_app(
        monkeypatch,
        data_views=("trajectory-3d",),
        clock=make_clock(playing=True),
        tick_interval_ms=50,
    )
    player.start()
    canvas = canvases[0]

    player._on_timer(SimpleNamespace())
    player._on_timer(SimpleNamespace())
    player._on_timer(SimpleNamespace())

    assert player.clock.t_now == pytest.approx(100.15)
    # The callback at 0.09 s misses a frame deadline and is skipped; the 0.16 s
    # callback consumes the two elapsed periods in one step and redraws once.
    assert data_views[0].updated_times == pytest.approx([100.0, 100.05, 100.15])
    assert canvas.draw_idle_count == 3
    player.close()


def test_time_entry_changes_clock_only_for_valid_in_range_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)

    player.workspace.callbacks["seek_to_time"]("not-a-time")
    assert player.clock.t_now == 100.0
    assert player.workspace.time_errors

    player.workspace.callbacks["seek_to_time"]("10s")
    assert player.clock.t_now == 110.0
    assert not player.workspace.time_errors

    utc_timestamp = tt_s_to_datetime(150.0).isoformat().replace("+00:00", "Z")
    player.workspace.callbacks["seek_to_time"](utc_timestamp)
    assert player.clock.t_now == pytest.approx(150.0)

    player.workspace.callbacks["seek_to_time"]("1000s")
    assert player.clock.t_now == pytest.approx(150.0)
    assert player.workspace.time_errors

    player.close()


def test_clock_notifications_update_data_views_and_existing_plot_is_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, frames = make_app(
        monkeypatch,
        data_views=("overview", "trajectory-3d"),
    )
    player.start()
    plot_panels = [view.panel for view in player._open_data_views.values()]

    player.clock.seek(150.0)
    player.open_preset("overview")
    player.open_data_view("trajectory-3d")

    assert all(view.updated_times == [100.0, 150.0] for view in data_views)
    assert all(panel.focused for panel in plot_panels)
    assert len(frames) == 1

    player.close()


def test_time_series_can_resize_freely_while_3d_keeps_canvas_aspect(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude", "trajectory-3d"),
    )
    player.start()

    assert (
        player._open_data_views["speed-altitude"].panel.plot_panel.preserve_aspect_ratio
        is False
    )
    assert (
        player._open_data_views["trajectory-3d"].panel.plot_panel.preserve_aspect_ratio
        is True
    )

    player.close()


def test_cli_selection_opens_through_the_dashboard_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cli_args = parse_arguments(
        build_arg_parser(),
        ["orbit.oem", DATA_VIEWS_OPTION, "state"],
    )
    player, _data_views, _canvases, frames = make_app(monkeypatch, data_views=cli_args.data_views)

    player.start()

    assert set(player._open_data_views) == {"state-components"}
    assert len(frames) == 1

    player.open_preset("state")
    player.open_data_view("trajectory-3d")

    assert len(frames) == 1
    assert set(player._open_data_views) == {"state-components", "trajectory-3d"}

    player.close()


def test_rtn_selection_opens_through_the_dashboard_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(monkeypatch, data_views=("rtn",))

    player.start()

    assert len(data_views) == 1
    assert set(player._open_data_views) == {"rtn"}
    player.close()


def test_angular_velocity_selection_opens_through_the_dashboard_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("angular-velocity",)
    )

    player.start()

    assert len(data_views) == 1
    assert set(player._open_data_views) == {"angular-velocity"}
    player.close()


def test_direction_change_selection_opens_through_the_dashboard_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("direction-change",)
    )

    player.start()

    assert len(data_views) == 1
    assert set(player._open_data_views) == {"direction-change"}
    player.close()


def test_distance_selection_opens_through_the_dashboard_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(monkeypatch, data_views=("distance",))

    player.start()

    assert len(data_views) == 1
    assert set(player._open_data_views) == {"distance"}
    player.close()

    player.close()


def test_motion_group_opens_all_diagnostic_data_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(monkeypatch, data_views=("motion",))

    player.start()

    assert len(data_views) == 5
    assert set(player._open_data_views) == {
        "rtn",
        "angular-velocity",
        "direction-change",
        "distance",
        "ground-track",
    }
    player.close()


@pytest.mark.parametrize(
    "data_view_name",
    ("rtn", "angular-velocity", "direction-change", "distance", "ground-track"),
)
def test_closing_one_diagnostic_view_keeps_other_motion_data_views_open(
    monkeypatch: pytest.MonkeyPatch,
    data_view_name: str,
) -> None:
    player, data_views, _canvases, _frames = make_app(monkeypatch, data_views=("motion",))
    player.start()

    player.close_view(data_view_name)

    assert data_view_name not in player._open_data_views
    assert len(player._open_data_views) == 4
    data_view_names = (
        "rtn",
        "angular-velocity",
        "direction-change",
        "distance",
        "ground-track",
    )
    assert data_views[data_view_names.index(data_view_name)].closed
    assert all(
        view.closed == (name == data_view_name) for name, view in zip(data_view_names, data_views)
    )
    player.close()


def test_auto_3d_backend_falls_back_to_matplotlib_with_warning(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail_to_create_vtk_view(*_args, **_kwargs):
        raise app.trajectory3d_selection.VTKBackendUnavailableError(
            "OpenGL context unavailable"
        )

    monkeypatch.setattr(
        app.trajectory3d_selection, "create_vtk_view", fail_to_create_vtk_view
    )
    player, data_views, _canvases, frames = make_app(
        monkeypatch,
        data_views=("trajectory-3d",),
        three_d_backend="auto",
    )

    player.start()

    assert len(data_views) == 1
    assert player._selected_3d_backend == "matplotlib"
    assert player.frame.title == "play-oem (3D backend: matplotlib)"
    assert len(frames) == 1
    assert len(FakeDataViewPanelHost.instances) == 2
    assert FakeDataViewPanelHost.instances[0].destroyed
    assert not FakeDataViewPanelHost.instances[1].destroyed
    assert "falling back to Matplotlib" in capsys.readouterr().err

    player.close()


def test_auto_3d_backend_falls_back_when_vtk_render_context_fails(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    vtk_view = FakeNativeView()

    def fail_render_context(_view) -> None:
        raise app.trajectory3d_selection.VTKBackendUnavailableError(
            "VTK did not complete its initial render"
        )

    monkeypatch.setattr(app.wx, "Window", FakeNativeWindow)
    monkeypatch.setattr(
        app.trajectory3d_selection, "create_vtk_view", lambda *_args: vtk_view
    )
    monkeypatch.setattr(
        app.trajectory3d_selection,
        "validate_vtk_render_context",
        fail_render_context,
    )
    player, data_views, _canvases, frames = make_app(
        monkeypatch,
        data_views=("trajectory-3d",),
        three_d_backend="auto",
    )

    player.start()

    assert len(data_views) == 1
    assert vtk_view.closed
    assert player._selected_3d_backend == "matplotlib"
    assert len(frames) == 1
    assert len(FakeDataViewPanelHost.instances) == 2
    assert FakeDataViewPanelHost.instances[0].destroyed
    assert not FakeDataViewPanelHost.instances[1].destroyed
    assert "VTK did not complete its initial render" in capsys.readouterr().err

    player.close()


def test_vtk_view_is_embedded_in_a_data_view_panel_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vtk_view = FakeNativeView()
    validated_data_views: list[FakeView] = []
    monkeypatch.setattr(app.wx, "Window", FakeNativeWindow)
    monkeypatch.setattr(
        app.trajectory3d_selection, "create_vtk_view", lambda *_args: vtk_view
    )
    monkeypatch.setattr(
        app.trajectory3d_selection,
        "validate_vtk_render_context",
        validated_data_views.append,
    )
    player, _data_views, _canvases, frames = make_app(
        monkeypatch,
        data_views=("trajectory-3d",),
        three_d_backend="vtk",
    )

    player.start()

    opened = player._open_data_views["trajectory-3d"]
    assert len(frames) == 1
    assert opened.data_view is vtk_view
    assert opened.panel.native_content is not None
    assert opened.panel.parent is player.workspace.main_stack
    assert opened.panel.panel_id == opened.panel_id
    assert validated_data_views == [vtk_view]

    player.close()

    assert vtk_view.closed
    assert opened.panel.destroyed


def test_explicit_vtk_backend_reports_initialization_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_to_create_vtk_view(*_args, **_kwargs):
        raise app.trajectory3d_selection.VTKBackendUnavailableError(
            "OpenGL context unavailable"
        )

    monkeypatch.setattr(
        app.trajectory3d_selection, "create_vtk_view", fail_to_create_vtk_view
    )
    player, data_views, _canvases, frames = make_app(
        monkeypatch,
        data_views=("trajectory-3d",),
        three_d_backend="vtk",
    )

    with pytest.raises(RuntimeError, match=r"ephem-toolkit\[vtk\]"):
        player.start()

    assert data_views == []
    assert len(frames) == 1
    assert len(FakeDataViewPanelHost.instances) == 1
    assert FakeDataViewPanelHost.instances[0].destroyed
    assert not player._open_panels
    assert player._selected_3d_backend is None

    player.close()


def test_matplotlib_backend_does_not_load_vtk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_if_vtk_loaded(*_args, **_kwargs):
        raise AssertionError("Matplotlib backend must not load VTK")

    monkeypatch.setattr(
        app.trajectory3d_selection, "create_vtk_view", fail_if_vtk_loaded
    )
    player, data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("trajectory-3d",),
        three_d_backend="matplotlib",
    )

    player.start()

    assert len(data_views) == 1
    assert player._selected_3d_backend == "matplotlib"

    player.close()


def test_plot_click_seeks_and_ignores_non_time_axes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
    )
    player.start()
    canvas = canvases[0]
    click_event = SimpleNamespace(
        button=MouseButton.LEFT,
        inaxes=SimpleNamespace(
            name="rectilinear",
            _play_oem_time_origin_s=100.0,
            _play_oem_time_divisor_s=60.0,
            _play_oem_seek_enabled=True,
        ),
        xdata=1.0,
    )

    canvas.emit("button_press_event", click_event)

    assert player.clock.t_now == 160.0
    assert data_views[0].updated_times == [100.0, 160.0]
    assert player.workspace.current_utc

    for ignored_event in (
        SimpleNamespace(button=MouseButton.RIGHT, inaxes=click_event.inaxes, xdata=1.5),
        SimpleNamespace(button=MouseButton.LEFT, inaxes=None, xdata=1.5),
        SimpleNamespace(
            button=MouseButton.LEFT,
            inaxes=SimpleNamespace(name="3d"),
            xdata=1.5,
        ),
        SimpleNamespace(button=MouseButton.LEFT, inaxes=click_event.inaxes, xdata=None),
    ):
        canvas.emit("button_press_event", ignored_event)
        assert player.clock.t_now == 160.0

    player.close()


def test_plot_click_uses_axis_time_metadata_and_seek_opt_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
    )
    player.start()
    toolbar = SimpleNamespace(mode="")
    axis = SimpleNamespace(
        name="rectilinear",
        _play_oem_time_origin_s=120.0,
        _play_oem_time_divisor_s=60.0,
        _play_oem_seek_enabled=True,
    )

    player._on_plot_click(
        SimpleNamespace(button=MouseButton.LEFT, inaxes=axis, xdata=1.0),
        toolbar,
    )
    assert player.clock.t_now == 180.0

    axis._play_oem_seek_enabled = False
    player._on_plot_click(
        SimpleNamespace(button=MouseButton.LEFT, inaxes=axis, xdata=3.0),
        toolbar,
    )
    assert player.clock.t_now == 180.0

    axis_without_metadata = SimpleNamespace(
        name="rectilinear",
        xdata=1.0,
    )
    player._on_plot_click(
        SimpleNamespace(
            button=MouseButton.LEFT,
            inaxes=axis_without_metadata,
            xdata=1.0,
        ),
        toolbar,
    )
    assert player.clock.t_now == 180.0

    player.close()


def test_all_open_data_views_stay_synchronized_for_seeks_and_time_plot_clicks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, canvases, _frames = make_app(
        monkeypatch,
        data_views=(
            "trajectory-3d",
            "state-components",
            "speed-altitude",
            "rtn",
            "angular-velocity",
            "direction-change",
            "distance",
        ),
    )
    player.start()
    player.clock.seek(150.0)

    assert all(view.updated_times[-1] == 150.0 for view in data_views)

    for canvas, elapsed_minutes in zip(canvases[1:], (0.5, 1.0, 1.25, 1.5, 1.6, 1.65)):
        canvas.emit(
            "button_press_event",
            SimpleNamespace(
                button=MouseButton.LEFT,
                inaxes=SimpleNamespace(
                    name="rectilinear",
                    _play_oem_time_origin_s=100.0,
                    _play_oem_time_divisor_s=60.0,
                    _play_oem_seek_enabled=True,
                ),
                xdata=elapsed_minutes,
            ),
        )
        assert all(view.updated_times[-1] == player.clock.t_now for view in data_views)

    assert player.clock.t_now == 199.0

    player.close()


def test_closing_one_plot_unsubscribes_only_that_view(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, canvases, frames = make_app(
        monkeypatch,
        data_views=("state-components",),
    )
    player.start()
    plot_panel = player._open_data_views["state-components"].panel

    player.close_view("state-components")
    player.clock.seek(160.0)

    assert plot_panel.destroyed
    assert canvases[0].disconnected_callbacks == [1]
    assert canvases[0].callbacks == {}
    assert data_views[0].closed
    assert data_views[0].close_calls == 1
    assert data_views[0].updated_times == [100.0]
    assert not player._closed
    assert player._timer.running

    player.clock.play()
    player.open_data_view("state-components")
    reopened_view = data_views[-1]
    assert reopened_view.updated_times == [160.0]

    player.clock.tick(1.0)
    assert reopened_view.updated_times == [160.0, 161.0]
    assert data_views[0].updated_times == [100.0]

    player.close()


def test_controller_owns_one_clock_dispatch_and_hidden_panels_catch_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(monkeypatch, data_views=("speed-altitude",))
    player.start()
    opened = next(iter(player._open_panels.values()))
    shown = [True]
    monkeypatch.setattr(
        player.workspace,
        "is_data_view_panel_visible",
        lambda _panel: shown[0],
        raising=False,
    )
    monkeypatch.setattr(
        player.workspace,
        "queue_data_view_redraw",
        lambda _panel: None,
        raising=False,
    )

    assert len(player.clock._observers) == 1
    player.open_panel_data_view("speed-altitude", panel_id="duplicate")
    assert len(player.clock._observers) == 1
    player.clock.seek(150.0)
    assert data_views[0].updated_times[-1] == 150.0

    shown[0] = False
    player.clock.seek(160.0)
    player.clock.seek(170.0)
    assert data_views[0].updated_times[-1] == 150.0
    assert opened.pending_time_s == 170.0
    shown[0] = True
    player._sync_open_panel(opened.panel_id)
    assert data_views[0].updated_times[-1] == 170.0
    assert opened.pending_time_s is None

    player.close_panel("duplicate")
    assert len(player.clock._observers) == 1
    player.close()


def test_panel_instances_can_duplicate_data_views_and_keep_independent_lifecycles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
    )
    player.start()
    default = player._open_data_views["speed-altitude"]

    player.open_panel_data_view("speed-altitude", panel_id="duplicate-middle")
    player.open_panel_data_view("speed-altitude", panel_id="duplicate-right", stack="right")
    middle_duplicate = player._open_panels["duplicate-middle"]
    right_duplicate = player._open_panels["duplicate-right"]

    assert len(player._open_panels) == 3
    assert (
        len({default.panel_id, middle_duplicate.panel_id, right_duplicate.panel_id})
        == 3
    )
    assert default.panel.panel_id == default.panel_id
    assert middle_duplicate.panel.panel_id == "duplicate-middle"
    assert right_duplicate.panel.parent is player.workspace.additional_stack
    assert dict(middle_duplicate.panel.data_view_choices)["speed-altitude"] == (
        "Speed / Altitude"
    )
    assert middle_duplicate.panel.selected_view == "speed-altitude"

    player.clock.seek(150.0)
    player.close_panel("duplicate-middle")
    player.clock.seek(160.0)

    assert data_views[0].updated_times == [100.0, 150.0, 160.0]
    assert data_views[1].closed
    assert data_views[1].updated_times == [100.0, 150.0]
    assert data_views[2].updated_times == [100.0, 150.0, 160.0]
    assert "duplicate-middle" not in player._open_panels

    right_duplicate.panel.on_view_selected("rtn")
    assert data_views[2].closed
    assert player._open_panels["duplicate-right"].data_view_name == "rtn"
    assert player._open_panels["duplicate-right"].panel.panel_id == "duplicate-right"
    player.clock.seek(170.0)
    assert data_views[-1].updated_times == [160.0, 170.0]

    player.close_panel("duplicate-right")
    player.clock.seek(180.0)
    assert data_views[-1].updated_times == [160.0, 170.0]
    assert data_views[0].updated_times[-1] == 180.0
    player.close()


def test_incremental_replacement_keeps_old_oem_until_first_batch(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("speed-altitude",)
    )
    old_clock = player.clock
    source = tmp_path / "replacement.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = REPLACEMENT\n"
        "OBJECT_ID = 2026-001A\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n",
        encoding="utf-8",
    )

    player._load_oem_file(str(source))
    assert player.clock is old_clock
    assert player.object_name == "TEST"

    session = player._incremental_loader.session
    assert session is not None
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        player._poll_incremental_load()
        if session.finished and not session._events.qsize():
            break
        time.sleep(0.005)

    assert player.clock is not old_clock
    assert player.object_name == "REPLACEMENT"
    assert player._current_oem_path == normalize_recent_path(str(source))
    assert player._recent_oem_paths[0] == normalize_recent_path(str(source))
    active_store = player._store_state.active
    assert active_store is not None
    assert player._store_state.pending is None

    player._load_oem_file(str(source))
    assert player._store_state.active is active_store
    replacement_session = player._incremental_loader.session
    assert replacement_session is not None
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        player._poll_incremental_load()
        if replacement_session.finished and not replacement_session._events.qsize():
            break
        time.sleep(0.005)

    assert player._store_state.active is not active_store
    assert active_store._scheduler_closed
    player.close()


def test_replacement_refreshes_cancelled_active_store_context(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("speed-altitude",), oem_loaded=False
    )
    player._incremental_loader = IncrementalLoader(batch_size=1, queue_size=1)
    source = tmp_path / "long-load.oem"
    first_time = datetime(2026, 1, 1)
    state_rows = "\n".join(
        f"{first_time + timedelta(seconds=index):%Y-%m-%dT%H:%M:%S} "
        f"7000 {index} 0 0 7.5 0"
        for index in range(2_000)
    )
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = LONG LOAD\n"
        "OBJECT_ID = 2026-001A\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        f"{state_rows}\n",
        encoding="utf-8",
    )

    player._load_oem_file(str(source))
    deadline = time.monotonic() + 3.0
    while not player._load_state.first_batch and time.monotonic() < deadline:
        player._poll_incremental_load()
        time.sleep(0.005)

    assert player._load_state.first_batch
    active_store = player._store_state.active
    assert active_store is not None
    assert player._store_state.view_context is not None
    assert player._store_state.view_context.snapshot.status is LoadStatus.LOADING

    player._load_oem_file(str(source))

    assert active_store.snapshot().status is LoadStatus.CANCELLED
    assert player._store_state.view_context is not None
    assert player._store_state.view_context.snapshot.status is LoadStatus.CANCELLED
    assert player._store_state.active is active_store
    assert player._store_state.pending is not active_store
    player.close()


def test_start_shows_workspace_before_initial_oem_batch(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    source = tmp_path / "initial.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = INITIAL\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n",
        encoding="utf-8",
    )
    player, _data_views, _canvases, frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
        initial_file_path=str(source),
        oem_loaded=False,
    )
    assert player.object_name == "TEST"
    assert not frames[0].shown
    assert str(source) not in player._recent_oem_paths

    player.start()
    assert frames[0].shown
    session = player._incremental_loader.session
    assert session is not None
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        player._poll_incremental_load()
        if session.finished and not session._events.qsize():
            break
        time.sleep(0.005)

    assert player.object_name == "INITIAL"
    assert str(source) in player._recent_oem_paths
    player.close()


def test_new_oem_defaults_playback_to_first_24_hours(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    source = tmp_path / "two-days.oem"
    start = datetime(2026, 1, 1)
    end = start + timedelta(days=2)
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = TWO DAYS\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        f"{start:%Y-%m-%dT%H:%M:%S} 7000 0 0 0 7.5 0\n"
        f"{end:%Y-%m-%dT%H:%M:%S} 7000 1 0 0 7.5 0\n",
        encoding="utf-8",
    )
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("speed-altitude",), oem_loaded=False
    )

    player._load_oem_file(str(source))
    session = player._incremental_loader.session
    assert session is not None
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        player._poll_incremental_load()
        if session.finished and not session._events.qsize():
            break
        time.sleep(0.005)

    assert player.clock.playback_start == player.clock.t_start
    assert player.clock.playback_end - player.clock.playback_start == 86_400.0
    player.close()


def test_failed_incremental_replacement_leaves_current_oem_installed(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("speed-altitude",)
    )
    old_clock = player.clock
    bad_source = tmp_path / "bad.oem"
    bad_source.write_text("CCSDS_OEM_VERS = 2.0\nCOVARIANCE_STOP\n", encoding="utf-8")

    player._load_oem_file(str(bad_source))
    session = player._incremental_loader.session
    assert session is not None
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        player._poll_incremental_load()
        if session.finished and not session._events.qsize():
            break
        time.sleep(0.005)

    assert player.clock is old_clock
    assert player.object_name == "TEST"
    assert "Could not open OEM" in player.status_bar.message
    player.close()


@pytest.mark.parametrize(
    ("kind", "expected_dragging"),
    [
        (LoadEventKind.STARTED, True),
        (LoadEventKind.COMPLETE, False),
        (LoadEventKind.FAILED, False),
    ],
)
def test_terminal_load_events_end_active_range_drag(
    monkeypatch: pytest.MonkeyPatch,
    kind: LoadEventKind,
    expected_dragging: bool,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    event = LoadEvent(1, kind, 0)
    monkeypatch.setattr(
        player._incremental_loader,
        "drain",
        lambda limit=None: [event],
    )
    player._load_state.generation = event.generation
    player._load_state.path = "test.oem"
    player._set_range_dragging(True)

    player._poll_incremental_load()

    assert player._range_dragging is expected_dragging
    player.close()


def test_terminal_load_event_does_not_force_refresh_after_range_drag_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    event = LoadEvent(1, LoadEventKind.COMPLETE, 0)
    monkeypatch.setattr(
        player._incremental_loader,
        "drain",
        lambda limit=None: [event],
    )
    player._load_state.generation = event.generation
    player._load_state.path = "test.oem"
    player._refresh_state.incremental_view_refresh_pending = True
    player._set_range_dragging(True)

    refresh_calls: list[dict[str, bool]] = []
    monkeypatch.setattr(
        player,
        "_refresh_incremental_data_views",
        lambda **kwargs: refresh_calls.append(kwargs),
    )

    player._poll_incremental_load()

    assert player._range_dragging is False
    assert refresh_calls == [{}]
    player.close()


def test_controller_ignores_stale_incremental_events() -> None:
    events = [
        LoadEvent(1, LoadEventKind.RAW_APPEND, 100),
        LoadEvent(1, LoadEventKind.COMPLETE, 100),
        LoadEvent(1, LoadEventKind.FAILED, 100),
    ]
    controller = SimpleNamespace(
        _incremental_loader=SimpleNamespace(drain=lambda limit=None: events[:limit]),
        _active_load_generation=2,
        _incremental_view_refresh_pending=False,
        _advance_initial_plot=lambda: None,
        _load_state=app.LoadState(generation=2),
        _refresh_state=app.RefreshState(incremental_view_refresh_pending=False),
    )
    app.PlayerApp._poll_incremental_load(cast(Any, controller))
    assert not controller._incremental_view_refresh_pending


def test_controller_bounds_incremental_load_events_per_tick() -> None:
    events = [
        LoadEvent(1, LoadEventKind.RAW_APPEND, index)
        for index in range(
            player_incremental_loader.MAX_INCREMENTAL_LOAD_EVENTS_PER_TICK + 1
        )
    ]
    drain_limits = []

    def drain(limit=None):
        drain_limits.append(limit)
        batch = events[:limit]
        del events[:limit]
        return batch

    controller = SimpleNamespace(
        _incremental_loader=SimpleNamespace(drain=drain),
        _active_load_generation=2,
        _incremental_view_refresh_pending=False,
        _advance_initial_plot=lambda: None,
        _load_state=app.LoadState(generation=2),
        _refresh_state=app.RefreshState(incremental_view_refresh_pending=False),
    )

    app.PlayerApp._poll_incremental_load(cast(Any, controller))

    assert drain_limits == [
        player_incremental_loader.MAX_INCREMENTAL_LOAD_EVENTS_PER_TICK
    ]
    assert len(events) == 1
    app.PlayerApp._poll_incremental_load(cast(Any, controller))
    assert not events


@pytest.mark.parametrize(
    ("tier", "group", "expected_view_ids"),
    [
        ("series", "kinematics", {"speed-altitude", "distance"}),
        ("series", "rtn", {"rtn"}),
        ("series", "direction-rates", {"angular-velocity", "direction-change"}),
        ("series", "distance-delta", {"distance"}),
        ("earth-fixed", None, {"ground-track"}),
        ("ground-track", None, {"ground-track"}),
        ("footprints", None, {"ground-track"}),
        (
            "station-access",
            None,
            {
                "elevation-profile",
                "azimuth-profile",
                "range-profile",
                "pass-list",
                "sky-view",
            },
        ),
    ],
)
def test_tier_notices_target_only_dependent_data_views(
    tier: TierName,
    group: SeriesGroupName | None,
    expected_view_ids: set[str],
) -> None:
    notice = TierNotice(1, tier, group, None, 0, 1)

    assert app.PlayerApp._data_views_for_tier_notice(notice) == expected_view_ids


def test_incremental_store_appends_extend_clock_and_complete_full_history(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("speed-altitude",)
    )
    player._incremental_loader = app.IncrementalLoader(batch_size=1)
    source = tmp_path / "growing.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = GROWING\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n"
        "2026-01-01T00:00:20 7000 2 0 0 7.5 0\n",
        encoding="utf-8",
    )
    player._load_oem_file(str(source))
    session = player._incremental_loader.session
    assert session is not None
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        player._poll_incremental_load()
        if session.finished and not session._events.qsize():
            break
        time.sleep(0.005)

    assert player._load_state.coverage_complete
    assert player._store_state.active is not None
    assert not hasattr(player, "_station_access_cache")
    assert player._store_state.active.snapshot().sample_count == 3
    assert player.clock.t_end == player._store_state.active.sample_times[-1]
    assert isinstance(player.cursor, app.cursor.StoreCursor)
    assert player._store_state.view_context is not None
    assert player._store_state.view_context.store is player._store_state.active
    assert player._store_state.view_context.snapshot.sample_count == 3
    assert len(player.series.elapsed_time) == 1
    assert player._dashboard_context["sample_count"] == "3"
    assert not player._refresh_state.incremental_view_refresh_pending
    store = player._store_state.active
    hint = store._range_hint
    assert hint is not None
    assert hint.playback == (player.clock.playback_start, player.clock.playback_end)
    plot_range = player._store_state.view_context.plot_range
    assert plot_range is not None
    assert hint.plot == (plot_range.start_s, plot_range.end_s)
    player._set_range_dragging(True)
    assert store._range_hint is not None and store._range_hint.dragging
    player._set_range_dragging(False)
    assert store._range_hint is not None and not store._range_hint.dragging

    opened = next(
        opened
        for opened in player._open_panels.values()
        if opened.data_view_name == "speed-altitude"
    )
    updated_contexts = []
    opened.data_view.update_from_store = updated_contexts.append
    notice = TierNotice(store.snapshot().epoch, "series", "kinematics", None, 0, 1)
    player._store_notice_queue.put((store, notice))
    player._store_notice_queue.put((store, notice))
    player._store_notice_queue.put(
        (store, TierNotice(notice.epoch - 1, "series", "kinematics", None, 0, 1))
    )
    player._drain_store_notices()
    assert len(updated_contexts) == 1
    assert updated_contexts[0].snapshot is player._store_state.view_context.snapshot
    player.close()


def test_partial_initial_range_refresh_excludes_all_data_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    player._open_panels["station"] = SimpleNamespace(
        data_view_name="elevation-profile"
    )
    player._open_panels["series"] = SimpleNamespace(data_view_name="speed-altitude")
    player._load_state.initial_range_ready = True
    player._load_state.coverage_complete = False

    player._queue_store_view_refresh()

    assert player._refresh_state.pending_store_view_ids == set()

    player._load_state.coverage_complete = True
    player._queue_store_view_refresh()

    assert player._refresh_state.pending_store_view_ids == {"series", "station"}
    player._open_panels.clear()
    player.close()


def test_station_access_notices_refresh_profiles_during_partial_loading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    plot = time_range.ResolvedTimeRange(100.0, 200.0)
    station_updates = []
    series_updates = []
    player._resolved_plot_range = lambda: plot
    player._load_state.initial_range_ready = True
    player._load_state.coverage_complete = False
    player._open_panels["station"] = SimpleNamespace(
        panel_id="station",
        data_view_name="elevation-profile",
        stack="middle",
        requires_store_rebuild=False,
        range_initialized=True,
        applied_range=plot,
        applied_coverage=(100.0, 200.0),
        data_view=SimpleNamespace(
            update_from_store=station_updates.append,
            update=lambda _time_s: None,
        ),
        panel=object(),
    )
    player._open_panels["series"] = SimpleNamespace(
        panel_id="series",
        data_view_name="speed-altitude",
        stack="middle",
        requires_store_rebuild=False,
        range_initialized=True,
        applied_range=plot,
        applied_coverage=(100.0, 200.0),
        data_view=SimpleNamespace(
            update_from_store=series_updates.append,
            update=lambda _time_s: None,
        ),
        panel=object(),
    )
    player._queue_time_range_redraw = lambda *_args, **_kwargs: None
    store = player._store_state.active
    assert store is not None
    player._store_notice_queue.put(
        (
            store,
            TierNotice(
                store.snapshot().epoch,
                "station-access",
                None,
                "station",
                0,
                1,
                (110.0, 120.0),
            ),
        )
    )

    player._drain_store_notices()

    assert len(station_updates) == 1
    assert series_updates == []
    assert player._refresh_state.pending_store_view_ids == set()
    assert player._refresh_state.partial_store_view_refresh_ids == set()

    player._load_state.coverage_complete = True
    player._queue_store_view_refresh()
    player._refresh_store_data_views()
    assert len(series_updates) == 1
    player._open_panels.clear()
    player.close()


def test_loading_completion_does_not_queue_store_data_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    context = SimpleNamespace(refresh=lambda: context)
    player._store_state.active = None
    player._store_state.view_context = context
    queue_calls = []
    player._queue_store_view_refresh = lambda *args: queue_calls.append(args)
    monkeypatch.setattr(player, "_publish_range_hint", lambda: None)

    player._finish_incremental_metadata(
        SimpleNamespace(
            meta={
                "OBJECT_NAME": "COMPLETE",
                "CENTER_NAME": "EARTH",
                "REF_FRAME": "GCRF",
                "TIME_SYSTEM": "UTC",
            },
            state_count=3,
        )
    )

    assert queue_calls == []
    assert not player._refresh_state.incremental_view_refresh_pending
    player.close()


def test_store_refresh_rebuilds_panels_opened_before_the_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    opened = SimpleNamespace(
        panel_id="pre-store",
        data_view_name="speed-altitude",
        stack="middle",
        requires_store_rebuild=True,
    )
    player._open_panels[opened.panel_id] = opened
    player._refresh_state.pending_store_view_ids.add(opened.panel_id)
    player._store_state.view_context = player._store_state.view_context
    replacements = []
    player.open_panel_data_view = lambda *args, **kwargs: replacements.append((args, kwargs))

    player._refresh_store_data_views()

    assert replacements == [
        (
            ("speed-altitude",),
            {
                "panel_id": "pre-store",
                "stack": "middle",
                "force_replace": True,
            },
        )
    ]
    player._open_panels.pop(opened.panel_id)
    player.close()


def test_incremental_timeline_uses_declared_domain_and_defers_initial_data_views(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    source = tmp_path / "loading-timeline.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = LOADING TIMELINE\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "START_TIME = 2025-12-31T23:59:00\n"
        "STOP_TIME = 2026-01-01T00:02:00\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n"
        "META_START\n"
        "OBJECT_NAME = LOADING TIMELINE\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "START_TIME = 2026-01-01T00:00:15\n"
        "STOP_TIME = 2026-01-01T00:03:00\n"
        "META_STOP\n"
        "2026-01-01T00:00:20 7000 2 0 0 7.5 0\n",
        encoding="utf-8",
    )
    second_row_started = Event()
    release_second_row = Event()
    original_validate = odm.validate_odm_line

    def block_second_row(line: str, label: str) -> None:
        if line.startswith("2026-01-01T00:00:20"):
            second_row_started.set()
            if not release_second_row.wait(3.0):
                raise TimeoutError("test parser was not released")
        original_validate(line, label)

    monkeypatch.setattr(odm, "validate_odm_line", block_second_row)
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("speed-altitude",), oem_loaded=False
    )
    player._incremental_loader = app.IncrementalLoader(batch_size=2)
    session = None
    try:
        player._load_oem_file(str(source))
        session = player._incremental_loader.session
        assert session is not None
        deadline = time.monotonic() + 3.0
        while not second_row_started.is_set() and time.monotonic() < deadline:
            player._poll_incremental_load()
            second_row_started.wait(0.005)
        assert second_row_started.is_set()
        player._poll_incremental_load()

        expected_domain = (
            datetime_to_tt_s(datetime(2025, 12, 31, 23, 59, tzinfo=timezone.utc)),
            datetime_to_tt_s(datetime(2026, 1, 1, 0, 3, tzinfo=timezone.utc)),
        )
        assert not player._load_state.coverage_complete
        assert player._slider_bounds == expected_domain
        assert player._playback_handle_bounds == expected_domain
        assert player.workspace.time_range_controls[4] == expected_domain
        assert player.workspace.time_range_control_options["unloaded_from_s"] == (
            player.clock.t_end
        )
        assert "Not loaded yet" in player._timeline_tooltip_at(0.9)

        # Keep the scrubber interactive while the requested playback range is
        # unavailable, but don't create or notify plot data_views yet.
        assert not player._open_panels
        player._seek_to_fraction(0.9)
        assert not player._open_panels
    finally:
        release_second_row.set()
        if session is not None:
            deadline = time.monotonic() + 3.0
            while not session.finished and time.monotonic() < deadline:
                player._poll_incremental_load()
                time.sleep(0.005)
        player.close()


def test_incremental_load_preserves_and_restores_saved_file_ranges(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    from ephem_toolkit.play_oem.saved_state import (
        FileSettings,
        TimeScrubberSettings,
    )

    second_row_started = Event()
    release_second_row = Event()
    third_row_started = Event()
    release_third_row = Event()
    sixth_row_started = Event()
    release_sixth_row = Event()
    seventh_row_started = Event()
    release_seventh_row = Event()
    source = tmp_path / "range-restore.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = RANGE RESTORE\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "START_TIME = 2025-12-31T23:59:00\n"
        "STOP_TIME = 2026-01-01T00:01:00\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n"
        "2026-01-01T00:00:10 7000 1 0 0 7.5 0\n"
        "2026-01-01T00:00:20 7000 2 0 0 7.5 0\n"
        "2026-01-01T00:00:30 7000 3 0 0 7.5 0\n"
        "2026-01-01T00:00:40 7000 4 0 0 7.5 0\n"
        "2026-01-01T00:00:50 7000 5 0 0 7.5 0\n"
        "2026-01-01T00:01:00 7000 6 0 0 7.5 0\n",
        encoding="utf-8",
    )

    original_validate = odm.validate_odm_line

    def pause_later_rows(line: str, label: str) -> None:
        if line.startswith("2026-01-01T00:00:10"):
            second_row_started.set()
            if not release_second_row.wait(3.0):
                raise TimeoutError("test parser was not released")
        elif line.startswith("2026-01-01T00:00:20"):
            third_row_started.set()
            if not release_third_row.wait(3.0):
                raise TimeoutError("test parser was not released")
            elif line.startswith("2026-01-01T00:00:50"):
                sixth_row_started.set()
                if not release_sixth_row.wait(10.0):
                    raise TimeoutError("test parser was not released")
        elif line.startswith("2026-01-01T00:01:00"):
            seventh_row_started.set()
            if not release_seventh_row.wait(10.0):
                raise TimeoutError("test parser was not released")
        original_validate(line, label)

    monkeypatch.setattr(odm, "validate_odm_line", pause_later_rows)

    start_s = datetime_to_tt_s(datetime(2026, 1, 1, tzinfo=timezone.utc))
    playback_range = (start_s + 5.0, start_s + 15.0)
    plot_range = time_range.PlotTimeRange(
        True,
        time_range.TimeRangeEndpoint("follow", 0.0),
        time_range.TimeRangeEndpoint("follow", 0.0),
    )
    path = normalize_recent_path(source)
    saved_state = SavedAppState(
        recent_files=[path],
        file_settings={
            path: FileSettings(
                playback_range,
                plot_range,
                TimeScrubberSettings(
                    current_time_tt=start_s + 10.0,
                    viewport_tt=(start_s + 5.0, start_s + 15.0),
                ),
            )
        },
    )
    monkeypatch.setattr(player_app_preferences, "save_saved_state", lambda _state, _path=None: None)
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
        saved_state=saved_state,
        oem_loaded=False,
    )
    player._incremental_loader = app.IncrementalLoader(batch_size=1)
    session = None
    initial_draws = []
    try:
        player._load_oem_file(str(source))
        session = player._incremental_loader.session
        assert session is not None
        draw_initial_data_views = player.workspace.draw_initial_data_views

        def record_initial_draw() -> None:
            snapshot = player._store_state.active.snapshot()
            initial_draws.append(
                (snapshot.sample_count, session.paused, session.finished)
            )
            draw_initial_data_views()

        player.workspace.draw_initial_data_views = record_initial_draw

        deadline = time.monotonic() + 8.0
        while (
            not player._load_state.first_batch or not second_row_started.is_set()
        ) and time.monotonic() < deadline:
            player._poll_incremental_load()
            time.sleep(0.005)
        assert player._load_state.first_batch
        assert second_row_started.is_set()
        player._poll_incremental_load()

        assert player._playback_handle_bounds == playback_range
        assert player._load_state.cursor_anchor_s == start_s + 10.0
        assert player.workspace.time_range_controls[3] == start_s + 10.0
        assert player._load_state.loading_progress_s == start_s
        assert player.workspace.time_range_controls[2] == plot_range
        assert player.workspace.time_range_controls[-1] == playback_range
        controls = player.workspace.time_range_controls
        slider_state = SimpleNamespace(
            _playback=controls[1],
            _playback_handles=controls[-1],
            _plot_rule=controls[2],
            _now=controls[3],
        )
        assert (
            PlaybackTimeSlider._time_for(cast(Any, slider_state), "plot_start")
            == playback_range[0]
        )
        assert (
            PlaybackTimeSlider._time_for(cast(Any, slider_state), "plot_end")
            == playback_range[1]
        )
        player._capture_current_file_settings()
        assert saved_state.file_settings[path].playback_range == playback_range
        assert player.plot_time_range == plot_range

        release_second_row.set()
        while not third_row_started.is_set() and time.monotonic() < deadline:
            player._poll_incremental_load()
            time.sleep(0.005)
        assert third_row_started.is_set()
        player._poll_incremental_load()
        assert player._load_state.loading_progress_s == start_s + 10.0
        assert player._load_state.cursor_anchor_s == start_s + 10.0
        assert player.clock.t_now == playback_range[0]
        assert player.workspace.time_range_controls[3] == start_s + 10.0

        timeline_slider = SimpleNamespace(viewport=None)
        timeline_slider.set_viewport = lambda viewport: setattr(
            timeline_slider, "viewport", viewport
        )
        player.workspace.timeline_slider = timeline_slider
        release_third_row.set()
        deadline = time.monotonic() + 8.0
        while not player._load_state.initial_range_ready and time.monotonic() < deadline:
            player._poll_incremental_load()
            time.sleep(0.005)
        assert initial_draws, (
            session.paused,
            session._pause_requested.is_set(),
            sixth_row_started.is_set(),
            player.clock.t_end,
            player._load_state.loading_progress_s,
            session.finished,
            player._load_state.initial_range_waiting,
            player._refresh_state.incremental_view_refresh_pending,
            player._refresh_state.pending_store_view_ids,
        )
        assert 3 <= initial_draws[0][0] < 7
        assert initial_draws[0][1] is True
        assert initial_draws[0][2] is False
        assert player._load_state.initial_range_ready
        assert not session.paused

        release_seventh_row.set()
        while time.monotonic() < deadline:
            player._poll_incremental_load()
            if session.finished and not session._events.qsize():
                break
            time.sleep(0.005)
        assert player._load_state.coverage_complete
        assert player.clock.t_now == start_s + 10.0
        assert timeline_slider.viewport == (
            start_s + 5.0,
            start_s + 15.0,
        )
        assert player._slider_bounds == (
            datetime_to_tt_s(datetime(2025, 12, 31, 23, 59, tzinfo=timezone.utc)),
            datetime_to_tt_s(datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc)),
        )
        assert (
            player.clock.playback_start,
            player.clock.playback_end,
        ) == playback_range
        assert player._playback_handle_bounds == playback_range
        assert player.plot_time_range == plot_range
    finally:
        release_second_row.set()
        release_third_row.set()
        release_sixth_row.set()
        release_seventh_row.set()
        if session is not None:
            deadline = time.monotonic() + 3.0
            while not session.finished and time.monotonic() < deadline:
                player._poll_incremental_load()
                time.sleep(0.005)
        player.close()


def test_custom_state_path_is_used_when_saving(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    state_path = tmp_path / "custom-state.toml"
    saved_paths: list[object] = []
    monkeypatch.setattr(
        player_app_preferences,
        "save_saved_state",
        lambda state, path=None: (saved_paths.append(path), state)[1],
    )
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        state_path=state_path,
        saved_state=SavedAppState(),
    )

    player._save_application_state(save_geometry=False)

    assert saved_paths == [state_path]
    player.close()


def test_initial_file_settings_are_applied_and_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file_path = "/tmp/first.oem"
    plot_range = app.time_range.PlotTimeRange(
        True,
        app.time_range.TimeRangeEndpoint("fixed", 125.0),
        app.time_range.TimeRangeEndpoint("offset", 40.0),
    )
    time_scrubber = TimeScrubberSettings(
        current_time_tt=150.0,
        viewport_tt=(120.0, 180.0),
    )
    saved_state = SavedAppState(
        recent_files=[file_path],
        file_settings={
            file_path: FileSettings((110.0, 190.0), plot_range, time_scrubber),
        },
    )
    monkeypatch.setattr(player_app_preferences, "save_saved_state", lambda _state, _path=None: None)
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        saved_state=saved_state,
        initial_file_path=file_path,
    )

    assert (player.clock.playback_start, player.clock.playback_end) == (110.0, 190.0)
    assert player.plot_time_range == plot_range
    assert player.clock.t_now == 150.0
    assert player.workspace.time_scrubber_viewport == (120.0, 180.0)

    player.workspace.timeline_slider = SimpleNamespace(viewport=(120.0, 180.0))
    player._timeline_restore_state.loading_locked = True
    player._timeline_restore_state.metadata_playback = (120.0, 180.0)
    player._timeline_restore_state.metadata_viewport = (120.0, 180.0)
    player._apply_playback_bounds(120.0, 180.0)
    assert not player._timeline_restore_state.loading_locked
    assert player.workspace.time_range_controls[-1] == (120.0, 180.0)
    player._save_application_state(save_geometry=False)
    assert saved_state.file_settings[file_path].playback_range == (
        120.0,
        180.0,
    )
    assert saved_state.file_settings[file_path].time_scrubber == (
        TimeScrubberSettings(
            current_time_tt=150.0,
            viewport_tt=(120.0, 180.0),
        )
    )
    player.close()


def test_live_time_scrubber_zoom_is_saved_during_restore_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    file_path = "/tmp/zoomed.oem"
    saved_state = SavedAppState(
        recent_files=[file_path],
        file_settings={
            file_path: FileSettings(
                (110.0, 190.0),
                None,
                TimeScrubberSettings(
                    current_time_tt=150.0,
                    viewport_tt=(120.0, 180.0),
                ),
            )
        },
    )
    monkeypatch.setattr(player_app_preferences, "save_saved_state", lambda _state, _path=None: None)
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        saved_state=saved_state,
        initial_file_path=file_path,
    )

    player.workspace.timeline_slider = SimpleNamespace(viewport=(130.0, 170.0))
    player._timeline_restore_state.loading_locked = True
    player._timeline_restore_state.metadata_viewport = (120.0, 180.0)

    player._save_application_state(save_geometry=False)

    assert saved_state.file_settings[file_path].time_scrubber == TimeScrubberSettings(
        current_time_tt=150.0,
        viewport_tt=(130.0, 170.0),
    )
    player.close()


def test_metadata_without_stored_scrubber_uses_defaults_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    source = tmp_path / "default-scrubber.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = DEFAULT SCRUBBER\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "START_TIME = 2026-01-01T00:00:00\n"
        "STOP_TIME = 2026-01-01T00:04:00\n"
        "META_STOP\n"
        "2026-01-01T00:00:10 7000 0 0 0 7.5 0\n",
        encoding="utf-8",
    )
    row_started = Event()
    release_row = Event()
    original_validate = odm.validate_odm_line

    def block_row(line: str, label: str) -> None:
        if line.startswith("2026-01-01T00:00:10"):
            row_started.set()
            if not release_row.wait(3.0):
                raise TimeoutError("row parser was not released")
        original_validate(line, label)

    monkeypatch.setattr(odm, "validate_odm_line", block_row)
    old_path = "/tmp/old.oem"
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        saved_state=SavedAppState(),
        initial_file_path=old_path,
    )
    player._incremental_loader = app.IncrementalLoader(batch_size=1)
    slider = SimpleNamespace(viewport=(player.clock.t_start, player.clock.t_end))
    slider.set_viewport = lambda viewport: setattr(slider, "viewport", viewport)
    player.workspace.timeline_slider = slider
    range_control_calls: list[tuple[object, ...]] = []
    set_time_range_controls = player.workspace.set_time_range_controls

    def record_time_range_controls(*controls, **options) -> None:
        range_control_calls.append(controls)
        set_time_range_controls(*controls, **options)

    player.workspace.set_time_range_controls = record_time_range_controls
    session = None
    try:
        player._load_oem_file(str(source))
        session = player._incremental_loader.session
        assert session is not None
        deadline = time.monotonic() + 3.0
        while not row_started.is_set() and time.monotonic() < deadline:
            player._poll_incremental_load()
            row_started.wait(0.005)
        assert row_started.is_set()
        release_row.set()
        deadline = time.monotonic() + 3.0
        while not player._load_state.first_batch and time.monotonic() < deadline:
            player._poll_incremental_load()
            time.sleep(0.005)

        domain = (
            datetime_to_tt_s(datetime(2026, 1, 1, tzinfo=timezone.utc)),
            datetime_to_tt_s(datetime(2026, 1, 1, 0, 4, tzinfo=timezone.utc)),
        )
        assert player._timeline_restore_state.metadata_restored
        assert slider.viewport == domain
        assert any(
            call[3] == domain[0] and call[4] == domain for call in range_control_calls
        )
        assert player._timeline_restore_state.loading_locked
        release_row.set()
        deadline = time.monotonic() + 3.0
        while (
            not session.finished or session._events.qsize()
        ) and time.monotonic() < deadline:
            player._poll_incremental_load()
            time.sleep(0.005)
        assert player._load_state.coverage_complete
        assert player._timeline_restore_state.loading_locked
        assert slider.viewport == domain
        assert player.workspace.time_range_controls[0] == domain
        assert player.workspace.time_range_controls[1] == domain
        assert player.workspace.time_range_controls[4] == domain
        assert player.workspace.time_range_controls[-1] == domain
    finally:
        release_row.set()
        if session is not None:
            deadline = time.monotonic() + 3.0
            while (
                not session.finished or session._events.qsize()
            ) and time.monotonic() < deadline:
                player._poll_incremental_load()
                time.sleep(0.005)
        player.close()


def test_incremental_load_previews_saved_timeline_from_metadata(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    source = tmp_path / "metadata-preview.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = METADATA PREVIEW\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "START_TIME = 2026-01-01T00:00:00\n"
        "STOP_TIME = 2026-01-01T00:01:00\n"
        "META_STOP\n"
        "2026-01-01T00:00:10 7000 0 0 0 7.5 0\n"
        "META_START\n"
        "OBJECT_NAME = METADATA PREVIEW\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "START_TIME = 2026-01-01T00:02:00\n"
        "STOP_TIME = 2026-01-01T00:04:00\n"
        "META_STOP\n"
        "2026-01-01T00:03:00 7000 1 0 0 7.5 0\n",
        encoding="utf-8",
    )
    domain = (
        datetime_to_tt_s(datetime(2026, 1, 1, tzinfo=timezone.utc)),
        datetime_to_tt_s(datetime(2026, 1, 1, 0, 4, tzinfo=timezone.utc)),
    )
    playback = (domain[0] + 30.0, domain[0] + 150.0)
    current_time = domain[0] + 60.0
    viewport = (domain[0] + 40.0, domain[0] + 100.0)
    plot_rule = time_range.PlotTimeRange(
        True,
        time_range.TimeRangeEndpoint("fixed", current_time - 10.0),
        time_range.TimeRangeEndpoint("fixed", current_time + 10.0),
    )
    saved_state = SavedAppState(
        file_settings={
            str(source): FileSettings(
                playback,
                plot_rule,
                TimeScrubberSettings(current_time, viewport),
            )
        }
    )
    row_started = Event()
    release_row = Event()
    second_row_started = Event()
    release_second_row = Event()
    original_validate = odm.validate_odm_line

    def block_row(line: str, label: str) -> None:
        if line.startswith("2026-01-01T00:00:10"):
            row_started.set()
            if not release_row.wait(3.0):
                raise TimeoutError("row parser was not released")
        elif line.startswith("2026-01-01T00:03:00"):
            second_row_started.set()
            if not release_second_row.wait(3.0):
                raise TimeoutError("second row parser was not released")
        original_validate(line, label)

    monkeypatch.setattr(odm, "validate_odm_line", block_row)
    old_path = "/tmp/old.oem"
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        saved_state=saved_state,
        initial_file_path=old_path,
    )
    player._incremental_loader = app.IncrementalLoader(batch_size=1)
    slider = SimpleNamespace(viewport=(player.clock.t_start, player.clock.t_end))
    slider.set_viewport = lambda value: setattr(slider, "viewport", value)
    player.workspace.timeline_slider = slider
    range_control_calls: list[tuple[object, ...]] = []
    set_time_range_controls = player.workspace.set_time_range_controls

    def record_time_range_controls(*controls, **options) -> None:
        range_control_calls.append(controls)
        set_time_range_controls(*controls, **options)

    player.workspace.set_time_range_controls = record_time_range_controls
    old_clock_time = player.clock.t_now
    session = None
    try:
        player._load_oem_file(str(source))
        session = player._incremental_loader.session
        assert session is not None
        deadline = time.monotonic() + 3.0
        while not row_started.is_set() and time.monotonic() < deadline:
            player._poll_incremental_load()
            row_started.wait(0.005)
        assert row_started.is_set()
        player._poll_incremental_load()

        assert not player._load_state.first_batch
        assert player._current_oem_path == old_path
        assert player.clock.t_now == old_clock_time
        assert not any(call[4] == viewport for call in range_control_calls)
        assert not player._timeline_restore_state.metadata_restored
        assert slider.viewport == (player.clock.t_start, player.clock.t_end)

        release_row.set()
        deadline = time.monotonic() + 3.0
        while not second_row_started.is_set() and time.monotonic() < deadline:
            player._poll_incremental_load()
            second_row_started.wait(0.005)
        assert second_row_started.is_set()
        player._poll_incremental_load()
        assert player._timeline_restore_state.metadata_restored
        assert any(
            call
            == (
                domain,
                playback,
                plot_rule,
                current_time,
                viewport,
                playback,
            )
            for call in range_control_calls
        )
        assert player._load_state.first_batch
        assert slider.viewport == viewport
        player._slider_bounds = (domain[0], domain[0] + 100.0)
        player._update_time_display()
        assert player.workspace.time_range_controls[0] == domain
        assert player.workspace.time_range_controls[4] == viewport
        release_second_row.set()
        deadline = time.monotonic() + 3.0
        while (
            not session.finished or session._events.qsize()
        ) and time.monotonic() < deadline:
            player._poll_incremental_load()
            time.sleep(0.005)
        assert player._load_state.coverage_complete
        assert player.clock.t_now == current_time
        assert slider.viewport == viewport
    finally:
        release_row.set()
        release_second_row.set()
        if session is not None:
            deadline = time.monotonic() + 3.0
            while (
                not session.finished or session._events.qsize()
            ) and time.monotonic() < deadline:
                player._poll_incremental_load()
                time.sleep(0.005)
        player.close()


def test_window_position_is_restored_clamped_and_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeDisplay:
        @staticmethod
        def GetCount() -> int:
            return 1

        def __init__(self, _index: int) -> None:
            pass

        def GetClientArea(self):
            return SimpleNamespace(x=0, y=0, width=1920, height=1080)

    monkeypatch.setattr(app.wx, "Display", FakeDisplay)
    monkeypatch.setattr(player_app_preferences, "save_saved_state", lambda _state, _path=None: None)
    saved_state = SavedAppState(position=(1800, 900))
    player, _data_views, _canvases, frames = make_app(
        monkeypatch,
        saved_state=saved_state,
    )

    assert frames[0].position == (720, 280)
    assert saved_state.position == (720, 280)

    frames[0].position = (320, 140)
    player._save_application_state()

    assert saved_state.position == (320, 140)
    frames[0].position = (500, 400)
    frames[0].IsMaximized = lambda: True
    player._save_application_state()
    assert saved_state.position == (320, 140)
    player.close()


def test_new_data_view_panel_starts_empty_and_can_switch_between_empty_and_a_view(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
    )
    monkeypatch.setattr(app.wx, "Window", FakeNativeWindow)
    monkeypatch.setattr(app.wx, "StaticText", FakeEmptyContent)
    player.start()

    player._add_data_view_panel("middle")

    empty_panel = player._open_panels[FakeDataViewPanelHost.instances[-1].panel_id]
    assert empty_panel.data_view_name == app_support.EMPTY_DATA_VIEW
    assert empty_panel.panel.selected_view == app_support.EMPTY_DATA_VIEW
    assert empty_panel.panel.data_view_choices[0] == (
        app_support.EMPTY_DATA_VIEW,
        app_support.EMPTY_DATA_VIEW_LABEL,
    )
    assert empty_panel.panel.data_view_choices == (
        (app_support.EMPTY_DATA_VIEW, app_support.EMPTY_DATA_VIEW_LABEL),
        ("trajectory-3d", "3D Orbit"),
        ("speed-altitude", "Speed / Altitude"),
        ("state-components", "State Components"),
        ("rtn", "RTN Deltas"),
        ("angular-velocity", "Angular Velocity"),
        ("direction-change", "Direction Change"),
        ("distance", "Geocentric Distance"),
        ("ground-track", "Ground Track"),
        ("elevation-profile", "Elevation Profile"),
        ("azimuth-profile", "Azimuth Profile"),
        ("range-profile", "Range Profile"),
        ("pass-list", "Pass List"),
        ("sky-view", "Sky DataView"),
    )
    assert empty_panel.panel.native_content.label == "Select a data view above"

    empty_panel.panel.on_view_selected("rtn")
    rtn_panel = player._open_panels[empty_panel.panel_id]
    assert empty_panel.panel.destroyed
    assert rtn_panel.data_view_name == "rtn"
    assert player.workspace.data_view_panels.index(rtn_panel.panel) == 1

    rtn_panel.panel.on_view_selected(app_support.EMPTY_DATA_VIEW)
    empty_again = player._open_panels[empty_panel.panel_id]
    assert data_views[-1].closed
    assert data_views[-1].close_calls == 1
    assert empty_again.data_view_name == app_support.EMPTY_DATA_VIEW
    assert player.workspace.data_view_panels.index(empty_again.panel) == 1

    player.close()


def test_failed_view_change_restores_the_original_panel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
    )
    monkeypatch.setattr(app.wx, "Window", FakeNativeWindow)
    monkeypatch.setattr(app.wx, "StaticText", FakeEmptyContent)

    class FailingView(FakeView):
        def build_from_store(self, _context):
            raise RuntimeError("view initialization failed")

    failed_view = FailingView()
    errors: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        view_factory.rtn,
        "RtnDeltaView",
        lambda *_args, **_kwargs: failed_view,
    )
    monkeypatch.setattr(app.wx, "MessageBox", lambda *args: errors.append(args))
    player.start()
    player._add_data_view_panel("middle")

    original = player._open_panels[FakeDataViewPanelHost.instances[-1].panel_id]
    original_index = player.workspace.data_view_panels.index(original.panel)
    original.panel.on_view_selected("rtn")

    assert player._open_panels[original.panel_id] is original
    assert player.workspace.data_view_panels[original_index] is original.panel
    assert not original.panel.destroyed
    assert failed_view.closed
    assert failed_view.close_calls == 1
    assert len(errors) == 1
    player.close()


def test_failed_forced_replacement_preserves_default_view_lookup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
    )
    player.start()
    original = player._open_data_views["speed-altitude"]

    class FailingView(FakeView):
        def build_from_store(self, _context):
            raise RuntimeError("view refresh failed")

    failed_view = FailingView()
    with pytest.raises(RuntimeError, match="view refresh failed"):
        player._open_data_view(
            "speed-altitude",
            lambda _panel: failed_view,
            panel_id=original.panel_id,
            force_replace=True,
        )

    assert player._open_panels[original.panel_id] is original
    assert player._open_data_views["speed-altitude"] is original
    assert not original.panel.destroyed
    assert failed_view.close_calls == 1

    player.open_data_view("speed-altitude")
    assert original.panel.focused
    assert len(player._open_panels) == 1
    player.close()


def test_panel_action_duplicates_as_a_new_independent_instance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, _frames = make_app(
        monkeypatch,
        data_views=("speed-altitude",),
    )
    player.start()
    original = player._open_data_views["speed-altitude"]

    original.panel.on_duplicate()

    assert len(player._open_panels) == 2
    duplicate = next(
        opened for opened in player._open_panels.values() if opened is not original
    )
    assert duplicate.data_view_name == original.data_view_name
    assert duplicate.panel_id != original.panel_id
    assert duplicate.data_view is not original.data_view
    player.close_panel(duplicate.panel_id)
    assert data_views[1].closed
    player.close()


def test_closing_primary_frame_stops_timer_and_closes_all_data_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, data_views, _canvases, frames = make_app(monkeypatch)
    player.start()

    frames[0].Close(force=True)
    player.clock.seek(160.0)

    assert player._closed
    assert not player._timer.running
    assert all(view.closed for view in data_views)
    assert all(view.close_calls == 1 for view in data_views)
    assert all(frame.destroyed for frame in frames)
    assert all(view.updated_times == [100.0] for view in data_views)
    player.close()


def test_closing_while_oem_parse_is_blocked_cancels_without_waiting(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    source = tmp_path / "closing-load.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = CLOSING LOAD\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n",
        encoding="utf-8",
    )
    parsing_started = Event()
    release_parser = Event()
    original_validate = odm.validate_odm_line

    def block_parser(line: str, label: str) -> None:
        if line.startswith("2026-01-01T00:00:00"):
            parsing_started.set()
            if not release_parser.wait(3.0):
                raise TimeoutError("test parser was not released")
        original_validate(line, label)

    monkeypatch.setattr(odm, "validate_odm_line", block_parser)
    player, _data_views, _canvases, _frames = make_app(
        monkeypatch, data_views=("speed-altitude",), oem_loaded=False
    )
    session = None
    store = None
    try:
        player._load_oem_file(str(source))
        session = player._incremental_loader.session
        assert session is not None
        assert parsing_started.wait(3.0)
        store = player._store_state.pending
        assert store is not None

        player.close()

        assert player._closed
        assert session.cancelled
        assert store.status is LoadStatus.CANCELLED
        assert store._scheduler_closed
    finally:
        release_parser.set()
    assert session is not None
    assert store is not None
    assert session._finished.wait(3.0)
    assert store.snapshot().sample_count == 0


def test_native_wx_close_during_oem_parse_cancels_and_destroys_resources(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    wx = app.wx
    if not wx.App.IsDisplayAvailable():
        pytest.skip("wx cannot connect to the available display")

    source = tmp_path / "native-closing-load.oem"
    source.write_text(
        "CCSDS_OEM_VERS = 2.0\n"
        "META_START\n"
        "OBJECT_NAME = NATIVE CLOSING LOAD\n"
        "CENTER_NAME = EARTH\n"
        "REF_FRAME = GCRF\n"
        "TIME_SYSTEM = UTC\n"
        "META_STOP\n"
        "2026-01-01T00:00:00 7000 0 0 0 7.5 0\n",
        encoding="utf-8",
    )
    parsing_started = Event()
    release_parser = Event()
    original_validate = odm.validate_odm_line
    real_frame_class = wx.Frame
    real_timer_class = wx.Timer
    wx_app = wx.App.Get() or wx.App(False)
    frames = []
    timers = []
    closed_workspaces = []
    player = None
    session = None
    store = None

    def create_frame(*args, **kwargs):
        frame = real_frame_class(*args, **kwargs)
        frames.append(frame)
        return frame

    def create_timer(*args, **kwargs):
        timer = real_timer_class(*args, **kwargs)
        timers.append(timer)
        return timer

    def block_parser(line: str, label: str) -> None:
        if line.startswith("2026-01-01T00:00:00"):
            parsing_started.set()
            if not release_parser.wait(3.0):
                raise TimeoutError("test parser was not released")
        original_validate(line, label)

    original_workspace_close = app.workspace.Workspace.close

    def track_workspace_close(workspace) -> None:
        closed_workspaces.append(workspace)
        original_workspace_close(workspace)

    monkeypatch.setattr(wx, "Frame", create_frame)
    monkeypatch.setattr(wx, "Timer", create_timer)
    monkeypatch.setattr(odm, "validate_odm_line", block_parser)
    monkeypatch.setattr(app.workspace.Workspace, "close", track_workspace_close)

    try:
        player = app.PlayerApp(
            make_clock(),
            compute_orbit_series([100.0, 200.0], make_states(), TimeUnit.MINUTES),
            TimeUnit.MINUTES,
            StoreCursor.empty(),
            "TEST",
            "GCRF / Earth",
            data_views=("overview",),
            oem_loaded=False,
        )
        player.start()
        player._load_oem_file(str(source))
        session = player._incremental_loader.session
        assert session is not None
        assert parsing_started.wait(3.0)
        store = player._store_state.pending
        assert store is not None

        player.close()

        assert player._closed
        assert session.cancelled
        assert not timers[0].IsRunning()
        assert store.status is LoadStatus.CANCELLED
        assert store._scheduler_closed
        assert len(closed_workspaces) == 1
        assert wx.App.Get() is wx_app
        assert player._incremental_loader.drain() == []
    finally:
        release_parser.set()
        if player is not None and not player._closed:
            player.close()
        frame_ids = {id(frame) for frame in frames}
        for window in cast(Any, wx.GetTopLevelWindows)():
            if id(window) in frame_ids:
                window.Destroy()
        wx.YieldIfNeeded()

    assert session is not None
    assert store is not None
    assert session._finished.wait(3.0)
    assert store.snapshot().sample_count == 0
    assert not any(
        id(window) in {id(frame) for frame in frames}
        for window in cast(Any, wx.GetTopLevelWindows)()
    )


def test_incremental_update_scope_restores_previous_flag_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, _frames = make_app(monkeypatch)
    try:
        with pytest.raises(RuntimeError, match="clock update failed"):
            with player._installing_incremental_update():
                assert player._installing_incremental_batch
                raise RuntimeError("clock update failed")

        assert not player._installing_incremental_batch
        player._installing_incremental_batch = True
        with player._installing_incremental_update():
            assert player._installing_incremental_batch
        assert player._installing_incremental_batch
    finally:
        player._installing_incremental_batch = False
        player.close()


def test_sigint_is_forwarded_with_call_after_and_previous_handler_restored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player, _data_views, _canvases, frames = make_app(
        monkeypatch, data_views=("state-components",)
    )
    signal_handlers: list[Any] = []
    previous_handler = object()
    scheduled: list[tuple[Any, tuple[Any, ...]]] = []
    monkeypatch.setattr(app.signal, "getsignal", lambda _signum: previous_handler)
    monkeypatch.setattr(
        app.signal,
        "signal",
        lambda _signum, handler: signal_handlers.append(handler),
    )
    monkeypatch.setattr(
        app.wx,
        "CallAfter",
        lambda callback, *args: scheduled.append((callback, args)),
    )

    def main_loop() -> None:
        signal_handlers[0](signal.SIGINT, None)
        assert scheduled[-1] == (player.close, ())
        scheduled[-1][0](*scheduled[-1][1])

    player.wx_app.MainLoop = main_loop
    player.run()

    assert frames[0].destroyed
    assert player.frame is None
    assert player.workspace is None
    assert player.control_window is None
    assert player._timer is None
    assert not player._data_view_registry.registered_data_views
    assert len(signal_handlers) == 2
    assert signal_handlers[1] is previous_handler


def test_existing_wx_app_is_reused_instead_of_created_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing_app = FakeWxApp(False)
    monkeypatch.setattr(app.wx, "GetApp", lambda: existing_app)
    monkeypatch.setattr(app.wx, "Frame", FakeFrame)
    monkeypatch.setattr(
        player_wx_ui,
        "PlaybackStatusBar",
        FakePlaybackStatusBar,
    )
    monkeypatch.setattr(app.wx, "MenuBar", FakeMenuBar)
    monkeypatch.setattr(app.wx, "Menu", FakeMenu)
    monkeypatch.setattr(app.wx, "StaticText", FakeStaticText)
    monkeypatch.setattr(app.wx, "BoxSizer", FakeBoxSizer)
    monkeypatch.setattr(app.wx, "Timer", FakeTimer)
    monkeypatch.setattr(app.wx, "EVT_CLOSE", "close")
    monkeypatch.setattr(app.wx, "EVT_TIMER", "timer")
    monkeypatch.setattr(app.wx, "ID_ANY", -1)
    monkeypatch.setattr(app.wx, "VERTICAL", 1)
    monkeypatch.setattr(app.wx, "EXPAND", 2)
    monkeypatch.setattr(app.wx, "ALL", 4)
    monkeypatch.setattr(app.control_window, "ControlWindow", FakeControlWindow)
    monkeypatch.setattr(app.workspace, "Workspace", FakeWorkspace)

    def fail_if_created(_redirect: bool):
        raise AssertionError("must not create a second wx.App")

    monkeypatch.setattr(app.wx, "App", fail_if_created)
    series = compute_orbit_series([100.0, 200.0], make_states(), TimeUnit.MINUTES)
    player = app.PlayerApp(
        make_clock(),
        series,
        TimeUnit.MINUTES,
        make_store_cursor([100.0, 200.0], make_states())[1],
        "TEST",
        "GCRF / Earth",
        data_views=("state-components",),
    )

    assert player.wx_app is existing_app
    player.close()


def test_tick_interval_must_be_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app.wx, "GetApp", lambda: None)

    with pytest.raises(ValueError, match="tick_interval_ms"):
        app.PlayerApp(
            make_clock(),
            compute_orbit_series([100.0, 200.0], make_states(), TimeUnit.MINUTES),
            TimeUnit.MINUTES,
            make_store_cursor([100.0, 200.0], make_states())[1],
            "TEST",
            "GCRF / Earth",
            tick_interval_ms=0,
        )
