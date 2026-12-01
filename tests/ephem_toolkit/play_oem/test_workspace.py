"""Behavioral tests for the wx playback workspace shell."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

import pytest

from ephem_toolkit.play_oem import workspace
from ephem_toolkit.play_oem.ground_stations import GroundStation
from ephem_toolkit.play_oem.workspace import core, features, data_view_stack, timeline
from ephem_toolkit.play_oem.widgets import playback_time_slider as playback_time_slider_module
from ephem_toolkit.play_oem.workspace.constants import DEFAULT_DATA_VIEW_PANEL_HEIGHT
from ephem_toolkit.play_oem.workspace import ground_stations as station_manager


class FakeEvent:
    def __init__(self, value: int = 0, key_code: int = 0) -> None:
        self.value = value
        self.key_code = key_code
        self.skipped = False

    def GetInt(self) -> int:
        return self.value

    def GetKeyCode(self) -> int:
        return self.key_code

    def IsChecked(self) -> bool:
        return bool(self.value)

    def Skip(self) -> None:
        self.skipped = True


class FakeWidget:
    instances: list[FakeWidget] = []

    def __init__(self, _parent, _id: int, label: str = "", **_kwargs) -> None:
        self.label = label
        self.style = _kwargs.get("style", 0)
        self.value = False
        self.enabled = True
        self.name = ""
        self.tooltip = ""
        self.bindings: dict[object, Callable[[FakeEvent], None]] = {}
        self.wrap_width = None
        self.__class__.instances.append(self)

    def Bind(self, event_type: object, callback: Callable[[FakeEvent], None]) -> None:
        self.bindings[event_type] = callback

    def SetLabel(self, label: str) -> None:
        self.label = label

    def SetValue(self, value) -> None:
        self.value = value

    def GetValue(self):
        return self.value

    def GetBestSize(self):
        return FakeSize(40, 24)

    def Enable(self, enabled: bool = True) -> None:
        self.enabled = enabled

    def IsEnabled(self) -> bool:
        return self.enabled

    def SetName(self, name: str) -> None:
        self.name = name

    def SetToolTip(self, tooltip: str) -> None:
        self.tooltip = tooltip

    def SetHint(self, hint: str) -> None:
        self.hint = hint

    def SetForegroundColour(self, colour) -> None:
        self.foreground_colour = colour

    def ChangeValue(self, value: str) -> None:
        self.value = value

    def SetInsertionPointEnd(self) -> None:
        assert isinstance(self.value, str)
        self.insertion_point = len(self.value)

    def HasFocus(self) -> bool:
        return getattr(self, "focused", False)

    def Wrap(self, width: int) -> None:
        self.wrap_width = width

    def SetMinSize(self, size) -> None:
        self.minimum_size = size

    def SetMaxSize(self, size) -> None:
        self.maximum_size = size

    def SetFocus(self) -> None:
        self.focused = True

    def SetSizer(self, sizer) -> None:
        self.sizer = sizer

    def Freeze(self) -> None:
        pass

    def Thaw(self) -> None:
        pass

    def DestroyChildren(self) -> None:
        pass

    def FitInside(self) -> None:
        pass

    def Hide(self) -> None:
        self.shown = False

    def Show(self) -> None:
        self.shown = True

    def trigger(self, event_type, event=None) -> None:
        self.bindings[event_type](FakeEvent() if event is None else event)


class FakeSlider(FakeWidget):
    def __init__(
        self,
        parent,
        widget_id: int,
        value: int,
        minimum: int,
        maximum: int,
        **kwargs,
    ) -> None:
        super().__init__(parent, widget_id, **kwargs)
        self.value = value
        self.minimum = minimum
        self.maximum = maximum
        self.emit_event_on_set = False

    def SetValue(self, value: int) -> None:
        self.value = value
        if self.emit_event_on_set and "slider" in self.bindings:
            self.bindings["slider"](FakeEvent(value))


class FakePlaybackTimeSlider(FakeSlider):
    def __init__(self, parent, **kwargs) -> None:
        super().__init__(parent, -1, 0, 0, 10_000, **kwargs)
        self.client_size = FakeSize(600, 74)
        self.ranges = None
        self.display_time_zone = "UTC"
        self.is_dragging = False
        self._seek_grip = FakeWidget(parent, -1)
        def handle_seek_motion(event) -> None:
            if not getattr(self, "is_dragging", False):
                playback_time_slider_module.position_tooltip_at_pointer(
                    getattr(self._seek_grip, "_play_oem_tooltip", None),
                    self._seek_grip,
                    event.GetPosition(),
                    above_track=True,
                )
            event.Skip()

        self._seek_grip.bindings["motion"] = handle_seek_motion

    def GetClientSize(self) -> FakeSize:
        return self.client_size

    def set_ranges(self, *ranges) -> None:
        self.ranges = ranges

    def set_display_time_zone(self, display_time_zone: str) -> None:
        self.display_time_zone = display_time_zone


class FakeTimeScrubber(FakePlaybackTimeSlider):
    def __init__(self, parent, **kwargs) -> None:
        super().__init__(parent, **kwargs)
        self.viewport = kwargs.get("viewport")
        self._on_viewport = kwargs.get("on_viewport")

    def _mouse_wheel(self, event) -> None:
        event.Skip(False)

    def pan(self, fraction) -> None:
        start, end = self.viewport or (0.0, 100.0)
        width = end - start
        shift = width * fraction
        coverage = (0.0, 100.0)
        new_start = max(coverage[0], min(start + shift, coverage[1] - width))
        self.viewport = (new_start, new_start + width)
        if self._on_viewport is not None:
            self._on_viewport(self.viewport)

    def set_ranges(self, *ranges, **options) -> None:
        super().set_ranges(*ranges)
        if len(ranges) >= 5 and ranges[4] is not None:
            self.viewport = ranges[4]
        if self._on_viewport is not None:
            self._on_viewport(self.viewport)

    def hide_tooltips(self) -> None:
        tooltip = getattr(self, "_timeline_tooltip", None)
        if tooltip is not None:
            tooltip.DoHideNow()
        seek_tooltip = getattr(self._seek_grip, "_play_oem_tooltip", None)
        if seek_tooltip is not None:
            seek_tooltip.DoHideNow()


class FakeTimeScrubberTickRail(FakeWidget):
    def __init__(self, parent) -> None:
        super().__init__(parent, -1)

    def set_viewport(self, viewport) -> None:
        self.viewport = viewport

    def set_wheel_handler(self, on_wheel) -> None:
        self.on_wheel = on_wheel

    def set_pan_handler(self, on_pan) -> None:
        self.on_pan = on_pan


class FakeTimeScrubberChevronButton(FakeWidget):
    def __init__(self, parent, label, tooltip, callback) -> None:
        super().__init__(parent, -1, label)
        self.tooltip = tooltip
        self.callback = callback

    def SetCursor(self, cursor) -> None:
        self.cursor = cursor


class FakePlaybackToggleButton(FakeWidget):
    def __init__(self, parent, label="", **kwargs) -> None:
        super().__init__(parent, -1, label, **kwargs)


class FakeTimeScrubberWidget(FakeWidget):
    def __init__(self, parent, **kwargs) -> None:
        super().__init__(parent, -1)
        self.slider = FakeTimeScrubber(parent, **kwargs)
        self.slider.Enable(kwargs.get("timeline_enabled", True))
        self.tick_rail = FakeTimeScrubberTickRail(parent)
        coverage = kwargs.get("coverage", (0.0, 100.0))
        self.tick_rail.set_viewport(kwargs.get("viewport") or coverage)
        self.left_chevron = FakeTimeScrubberChevronButton(
            parent,
            "‹",
            "Pan earlier",
            lambda: None,
        )
        self.right_chevron = FakeTimeScrubberChevronButton(
            parent,
            "›",
            "Pan later",
            lambda: None,
        )
        self.client_size = FakeSize(600, 74)

    def SetBackgroundColour(self, colour) -> None:
        self.background_colour = colour

    def GetBackgroundColour(self):
        return getattr(self, "background_colour", "background")

    def GetClientSize(self) -> FakeSize:
        return self.client_size

    def set_enabled(self, enabled: bool) -> None:
        self.slider.Enable(enabled)

    def set_scrollable(self, scrollable: bool) -> None:
        self.scrollable = scrollable

    def Refresh(self) -> None:
        self.refreshed = True


class FakeChoice(FakeWidget):
    def __init__(self, parent, widget_id, choices=(), **kwargs) -> None:
        super().__init__(parent, widget_id, **kwargs)
        self.choices = list(choices)
        self.selection = -1

    def SetSelection(self, selection: int) -> None:
        self.selection = selection

    def GetSelection(self) -> int:
        return self.selection


class FakeTextCtrl(FakeWidget):
    def __init__(self, parent, widget_id, value="", **kwargs) -> None:
        super().__init__(parent, widget_id, value, **kwargs)
        self.value = value

    def GetValue(self) -> Any:
        return self.value

    def SetValue(self, value: str) -> None:
        self.value = value

    def SetBackgroundColour(self, colour) -> None:
        self.background_colour = colour

    def GetBackgroundColour(self):
        return getattr(self, "background_colour", "background")


class FakeSpinCtrl(FakeTextCtrl):
    def __init__(self, parent, widget_id, value="0", **kwargs) -> None:
        super().__init__(parent, widget_id, value, **kwargs)
        self.value = int(value)

    def GetValue(self) -> int:
        return self.value


class FakeSizer:
    def __init__(self, _orientation: int) -> None:
        self.orientation = _orientation
        self.items = []
        self.minimum_sizes = {}

    def Add(self, item, proportion: int, flags: int = 0, border: int = 0) -> None:
        self.items.append((item, proportion, flags, border))

    def Clear(self, _delete_windows: bool = False) -> None:
        self.items.clear()

    def Detach(self, item) -> bool:
        if isinstance(item, int):
            if 0 <= item < len(self.items):
                removed_item = self.items.pop(item)[0]
                self.minimum_sizes.pop(removed_item, None)
            return True
        self.items = [entry for entry in self.items if entry[0] is not item]
        self.minimum_sizes.pop(item, None)
        return True

    def GetItem(self, window) -> FakeSizerItem:
        if isinstance(window, int):
            window = self.items[window][0]
        return FakeSizerItem(self, window)

    def GetItemCount(self) -> int:
        return len(self.items)

    def CalcMin(self) -> FakeSize:
        return FakeSize(0, 0)


class FakeSizerItem:
    def __init__(self, sizer: FakeSizer, window) -> None:
        self.sizer = sizer
        self.window = window

    def SetProportion(self, proportion: int) -> None:
        self.sizer.items = [
            (
                item,
                proportion if item is self.window else entry_proportion,
                flags,
                border,
            )
            for item, entry_proportion, flags, border in self.sizer.items
        ]

    def SetMinSize(self, size) -> None:
        self.sizer.minimum_sizes[self.window] = (
            size if isinstance(size, FakeSize) else FakeSize(*size)
        )


class FakeSize:
    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height


class FakePanel:
    def __init__(self, parent, _id: int, size=None) -> None:
        self.parent = parent
        self.sizer = None
        self.minimum_size = FakeSize(320, 280)
        self.client_size = FakeSize(180, 400)
        self.current_size = FakeSize(320, 280)
        self.name = ""
        self.shown = True
        self.bindings = {}
        self.size = size

    def SetSizer(self, sizer) -> None:
        self.sizer = sizer

    def GetSizer(self):
        return self.sizer

    def Bind(self, event_type, callback) -> None:
        self.bindings[event_type] = callback

    def GetClientSize(self) -> FakeSize:
        return self.client_size

    def SetScrollRate(self, x_step: int, y_step: int) -> None:
        self.scroll_rate = (x_step, y_step)

    def Layout(self) -> None:
        pass

    def Freeze(self) -> None:
        pass

    def Thaw(self) -> None:
        pass

    def DestroyChildren(self) -> None:
        pass

    def FitInside(self) -> None:
        pass

    def SetName(self, name: str) -> None:
        self.name = name

    def SetCanFocus(self, can_focus: bool) -> None:
        self.can_focus = can_focus

    def SetFocus(self) -> None:
        self.focused = True

    def Hide(self) -> None:
        self.shown = False

    def Show(self) -> None:
        self.shown = True

    def Reparent(self, parent) -> bool:
        self.parent = parent
        return True

    def GetParent(self):
        return self.parent

    def SetMinSize(self, size) -> None:
        self.minimum_size = size if isinstance(size, FakeSize) else FakeSize(*size)

    def GetMinSize(self) -> FakeSize:
        return self.minimum_size

    def GetSize(self) -> FakeSize:
        return self.current_size

    def IsShownOnScreen(self) -> bool:
        return True

    def SetBackgroundColour(self, colour) -> None:
        self.background_colour = colour

    def GetBackgroundColour(self):
        return getattr(self, "background_colour", "background")

    def SetCursor(self, cursor) -> None:
        self.cursor = cursor

    def CaptureMouse(self) -> None:
        self.captured = True

    def ReleaseMouse(self) -> None:
        self.captured = False

    def HasCapture(self) -> bool:
        return getattr(self, "captured", False)


class FakePoint:
    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y


class FakeMouse:
    position: tuple[int, int] = (0, 0)


class FakeSystemSettings:
    @staticmethod
    def GetColour(colour_id):
        return ("system-colour", colour_id)

    @staticmethod
    def GetMetric(_metric) -> int:
        return 0


class FakeGraphPanel(FakePanel):
    def __init__(self, parent, panel_id: str) -> None:
        super().__init__(parent, -1)
        self.panel_id = panel_id
        self.draw_count = 0

    def draw_if_needed(self) -> None:
        self.draw_count += 1

    def request_redraw(self) -> None:
        self.draw_count += 1


class FakeScrolledWindow(FakePanel):
    FIT_HEIGHT = 600

    def __init__(self, parent, widget_id: int, **kwargs) -> None:
        super().__init__(parent, widget_id)
        self.style = kwargs.get("style", 0)
        self.always_shown_scrollbars = None
        self.scroll_range = 0
        self.scroll_thumb = 1
        self.view_start = (0, 0)
        self.scroll_rate = None

    def SetScrollRate(self, x_step: int, y_step: int) -> None:
        self.scroll_rate = (x_step, y_step)

    def AlwaysShowScrollbars(self, horizontal: bool, vertical: bool) -> None:
        self.always_shown_scrollbars = (horizontal, vertical)

    def GetScrollRange(self, _orientation: int) -> int:
        return self.scroll_range

    def GetScrollThumb(self, _orientation: int) -> int:
        return self.scroll_thumb

    def GetViewStart(self) -> tuple[int, int]:
        return self.view_start

    def Scroll(self, x: int, y: int) -> None:
        self.view_start = (x, y)

    def Layout(self) -> None:
        pass

    def FitInside(self) -> None:
        content_height = 0
        if self.sizer is not None and self.sizer.items:
            for item, _proportion, _flags, _border in self.sizer.items:
                min_size = self.sizer.minimum_sizes.get(item)
                if min_size is None:
                    min_size = getattr(item, "minimum_size", None)
                if min_size is not None:
                    content_height = max(content_height, min_size.height)
        self.virtual_size = FakeSize(320, max(self.FIT_HEIGHT, content_height))
        # Like wx, the view cannot stay beyond the range that FitInside just set.
        x, y = self.view_start
        max_start = max(
            0, max(self.FIT_HEIGHT, content_height) - self.GetClientSize().height
        )
        self.view_start = (x, min(y, max_start))

    def GetVirtualSize(self) -> FakeSize:
        return getattr(self, "virtual_size", FakeSize(320, 280))

    def SetVirtualSize(self, size) -> None:
        self.virtual_size = FakeSize(*size)


class FakeSplitter:
    def __init__(self, parent, _id: int, **kwargs) -> None:
        self.parent = parent
        self.style = kwargs["style"]
        self.minimum_pane_size = 0
        self.sash_gravity = 0.0
        self.sash_position = 0
        self.window1 = None
        self.window2 = None
        self.client_width = 1000
        self.sash_size = 4
        self.split_calls = []
        self.split_orientations = []
        self.unsplit_calls = []
        self.is_split = False
        self.minimum_size = FakeSize(0, 0)
        self.destroyed = False
        self.bindings = {}

    def Bind(self, event_type, callback) -> None:
        self.bindings[event_type] = callback

    def SetMinimumPaneSize(self, size: int) -> None:
        self.minimum_pane_size = size

    def FromDIP(self, value: int) -> int:
        return value

    def GetMinimumPaneSize(self) -> int:
        return self.minimum_pane_size

    def SetSashGravity(self, gravity: float) -> None:
        self.sash_gravity = gravity

    def SplitVertically(self, first, second, sash_position: int) -> bool:
        self.split_calls.append((first, second, sash_position))
        self.split_orientations.append("vertical")
        self.window1 = first
        self.window2 = second
        self.sash_position = sash_position
        self.is_split = True
        return True

    def SplitHorizontally(self, first, second, sash_position: int) -> bool:
        self.split_calls.append((first, second, sash_position))
        self.split_orientations.append("horizontal")
        self.window1 = first
        self.window2 = second
        self.sash_position = sash_position
        self.is_split = True
        return True

    def Unsplit(self, window=None) -> bool:
        self.unsplit_calls.append(window)
        self.is_split = False
        self.window1 = None
        self.window2 = None
        return True

    def GetWindow1(self):
        return self.window1

    def GetWindow2(self):
        return self.window2

    def ReplaceWindow(self, old_window, new_window) -> bool:
        if self.window1 is old_window:
            self.window1 = new_window
        elif self.window2 is old_window:
            self.window2 = new_window
        else:
            return False
        new_window.Reparent(self)
        return True

    def GetParent(self):
        return self.parent

    def Reparent(self, parent) -> bool:
        self.parent = parent
        return True

    def SetMinSize(self, size) -> None:
        self.minimum_size = FakeSize(*size)

    def GetMinSize(self) -> FakeSize:
        return self.minimum_size

    def Destroy(self) -> bool:
        self.destroyed = True
        return True

    def GetSashPosition(self) -> int:
        return self.sash_position

    def GetSize(self) -> FakeSize:
        return self.minimum_size

    def SetSashPosition(self, sash_position: int) -> None:
        self.sash_position = sash_position

    def Layout(self) -> None:
        pass

    def GetSashSize(self) -> int:
        return self.sash_size

    def GetDefaultSashSize(self) -> int:
        return self.sash_size

    def GetClientSize(self) -> FakeSize:
        return FakeSize(self.client_width, 700)


def stack_splitters(root, excluded=None) -> list[FakeSplitter]:
    if not isinstance(root, FakeSplitter):
        return []
    nested = [
        *stack_splitters(root.GetWindow1(), excluded),
        *stack_splitters(root.GetWindow2(), excluded),
    ]
    return nested if root is excluded else [*nested, root]


def data_view_splitters(result, stack: str) -> list[FakeSplitter]:
    return stack_splitters(
        result._stack_roots[stack], result._stack_bottom_splitters[stack]
    )


class FakeSimplebook:
    def __init__(self, _parent, _id: int) -> None:
        self.pages = []
        self.selection = 0

    def AddPage(self, page, label: str) -> None:
        self.pages.append((page, label))

    def ChangeSelection(self, index: int) -> int:
        previous = self.selection
        self.selection = index
        return previous


class FakeFrame:
    def SetSizer(self, sizer) -> None:
        self.sizer = sizer


class FakeArtProvider:
    @staticmethod
    def GetBitmap(art_id, _client, size):
        return (art_id, size)


class FakeCallLater:
    calls = []

    def __init__(self, delay_ms: int, callback) -> None:
        self.delay_ms = delay_ms
        self.callback = callback
        self.running = True
        self.__class__.calls.append(self)

    def IsRunning(self) -> bool:
        return self.running

    def Stop(self) -> None:
        self.running = False

    def fire(self) -> None:
        self.running = False
        self.callback()


class FakeSuperToolTip:
    def __init__(self, message: str) -> None:
        self.message = message

    def SetStartDelay(self, _delay: int) -> None:
        pass

    def SetMessage(self, message: str) -> None:
        self.message = message

    def DoHideNow(self) -> None:
        pass


def configure_fake_wx(monkeypatch: pytest.MonkeyPatch) -> None:
    wx = workspace.wx
    # Fake controls cannot host native SuperToolTip windows; retain the message
    # for assertions without creating GUI resources in these layout tests.
    def set_fake_tooltip(widget, message):
        widget.SetToolTip(message)
        tooltip = getattr(widget, "_play_oem_tooltip", None)
        if tooltip is None:
            tooltip = FakeSuperToolTip(message)
            widget._play_oem_tooltip = tooltip
        else:
            tooltip.SetMessage(message)
        return tooltip

    monkeypatch.setattr(core, "set_tooltip", set_fake_tooltip)
    monkeypatch.setattr(features, "set_tooltip", set_fake_tooltip)
    monkeypatch.setattr(data_view_stack, "set_tooltip", set_fake_tooltip)
    monkeypatch.setattr(timeline, "set_tooltip", set_fake_tooltip)
    monkeypatch.setattr(core, "PlaybackTimeScrubberWidget", FakeTimeScrubberWidget)
    monkeypatch.setattr(core, "PlaybackToggleButton", FakePlaybackToggleButton)
    monkeypatch.setattr(timeline, "PlaybackToggleButton", FakePlaybackToggleButton)
    monkeypatch.setattr(core, "HighlightedSplitterWindow", FakeSplitter)
    monkeypatch.setattr(data_view_stack, "HighlightedSplitterWindow", FakeSplitter)
    FakeWidget.instances = []
    FakeCallLater.calls = []
    for name, value in {
        "Panel": FakePanel,
        "ScrolledWindow": FakeScrolledWindow,
        "SplitterWindow": FakeSplitter,
        "SystemSettings": FakeSystemSettings,
        "Cursor": lambda cursor_id: ("cursor", cursor_id),
        "GetMousePosition": lambda: FakePoint(*FakeMouse.position),
        "Simplebook": FakeSimplebook,
        "BitmapToggleButton": FakeWidget,
        "ToggleButton": FakeWidget,
        "CheckBox": FakeWidget,
        "Slider": FakeSlider,
        "StaticLine": FakeWidget,
        "StaticText": FakeWidget,
        "TextCtrl": FakeTextCtrl,
        "Button": FakeWidget,
        "SpinCtrl": FakeSpinCtrl,
        "Choice": FakeChoice,
        "MessageBox": lambda *_args: 1,
        "BoxSizer": FakeSizer,
        "ArtProvider": FakeArtProvider,
        "CallLater": FakeCallLater,
        "Size": lambda width, height: (width, height),
        "Colour": lambda *channels: channels,
        "ID_ANY": -1,
        "YES": 1,
        "YES_NO": 2,
        "CANCEL": 8,
        "ICON_QUESTION": 4,
        "ID_YES": 1,
        "ID_NO": 0,
        "ID_CANCEL": 2,
        "VERTICAL": 1,
        "HORIZONTAL": 2,
        "SP_LIVE_UPDATE": 4,
        "SP_3DSASH": 1024,
        "VSCROLL": 5,
        "TAB_TRAVERSAL": 4096,
        "EXPAND": 8,
        "ALL": 16,
        "BU_EXACTFIT": 1,
        "ALIGN_CENTER_VERTICAL": 24,
        "ALIGN_CENTER": 25,
        "LEFT": 32,
        "RIGHT": 64,
        "TOP": 128,
        "BOTTOM": 256,
        "SL_HORIZONTAL": 512,
        "ART_BUTTON": 1,
        "ART_HELP_SETTINGS": "settings",
        "ART_INFORMATION": "information",
        "ART_LIST_VIEW": "list",
        "EVT_BUTTON": "button",
        "EVT_TOGGLEBUTTON": "toggle-button",
        "EVT_CHOICE": "choice",
        "EVT_CHECKBOX": "check-box",
        "EVT_TEXT_ENTER": "text-enter",
        "TE_PROCESS_ENTER": 1024,
        "EVT_SIZE": "size",
        "EVT_KEY_DOWN": "key-down",
        "EVT_SLIDER": "slider",
        "EVT_MOTION": "motion",
        "EVT_SCROLLWIN": "scroll-window",
        "EVT_SPLITTER_SASH_POS_CHANGING": "splitter-sash-changing",
        "WXK_UP": 315,
        "WXK_DOWN": 317,
        "WXK_PAGEUP": 366,
        "WXK_PAGEDOWN": 367,
        "WXK_HOME": 313,
        "WXK_END": 312,
    }.items():
        monkeypatch.setattr(wx, name, value)


def make_workspace(
    monkeypatch: pytest.MonkeyPatch,
    *,
    timeline_enabled: bool = True,
    slider_bounds: tuple[float, float] | None = None,
    on_add_data_view=None,
    data_view_choices=(),
    on_toggle_play=None,
    on_play_reverse=None,
    on_play_forward=None,
    on_set_playback_rate=None,
    on_step_samples=None,
    on_open_preset=None,
    on_follow_selection=None,
    timeline_tooltip_at=None,
) -> tuple[Any, list[float], FakeFrame]:
    configure_fake_wx(monkeypatch)
    frame = FakeFrame()
    seeks: list[float] = []
    time_seeks: list[str] = []
    # Monkeypatching replaces the native widgets with unrelated fake classes.
    # Keep this construction boundary dynamic so assertions see the fake
    # attributes rather than Workspace's production wx type annotations.
    workspace_factory = cast(Callable[..., Any], workspace.Workspace)
    result = workspace_factory(
        frame,
        seeks.append,
        on_toggle_play=on_toggle_play,
        on_play_reverse=on_play_reverse,
        on_play_forward=on_play_forward,
        on_set_playback_rate=on_set_playback_rate,
        on_step_samples=on_step_samples,
        timeline_enabled=timeline_enabled,
        timeline_tooltip_at=timeline_tooltip_at,
        playback_bounds=(10.0, 90.0),
        oem_coverage=(0.0, 100.0),
        slider_bounds=slider_bounds,
        on_seek_to_time=time_seeks.append,
        context={
            "object": "TEST",
            "frame": "GCRF",
            "center": "Earth",
            "time_span": "2024-01-01T00:00:00 – 2024-01-02T00:00:00",
            "sample_count": "2",
        },
        details=(
            ("Object ID", "2024-001A"),
            ("Time system", "UTC"),
            ("Frame epoch", ""),
            ("Usable start", "2024-01-01T00:00:00"),
            ("Usable stop", "2024-01-02T00:00:00"),
            ("Interpolation", "Lagrange"),
            ("Interpolation degree", "5"),
        ),
        data_view_choices=data_view_choices,
        on_add_data_view=on_add_data_view,
        on_open_preset=on_open_preset,
        on_follow_selection=on_follow_selection,
    )
    result._test_time_seeks = time_seeks
    return result, seeks, frame


def test_workspace_default_timescrubber_viewport_shows_full_oem_coverage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(
        monkeypatch,
        slider_bounds=(25.0, 75.0),
    )

    assert result.timeline_slider.viewport == (0.0, 100.0)
    assert result.timeline_tick_rail.viewport == (0.0, 100.0)


def test_workspace_builds_feature_pages_split_panes_and_global_timeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, frame = make_workspace(monkeypatch)

    assert [label for _page, label in result.feature_book.pages] == [
        "Settings",
        "OEM file information",
        "Ground Stations",
        "State",
    ]
    assert result.feature_book.selection == 0
    assert result.feature_rail_buttons[0].name == "Settings"
    assert result.feature_rail_buttons[0].tooltip == "Settings"
    assert result.feature_rail_buttons[1].name == "OEM file information"
    assert result.feature_rail_buttons[2].name == "Ground Stations"
    assert result.feature_rail_buttons[2].tooltip == "Ground Stations"
    assert result.feature_rail_buttons[3].name == "State"
    assert result.feature_rail_buttons[3].tooltip == "State"
    assert [page.name for page in result.feature_pages] == [
        "Settings",
        "OEM file information",
        "Ground Stations",
        "State",
    ]
    assert result.controls_pane.name == workspace.CONTROLS_PANE_NAME
    assert result.main_pane.name == workspace.MAIN_PANE_NAME
    assert result.additional_pane.name == workspace.ADDITIONAL_PANE_NAME
    assert (
        result.main_pane.sizer.items[0][0].items[0][0].label == "Main pane"
    )
    assert result.additional_pane.sizer.items[0][0].items[0][0].label == "Additional pane"
    assert result.main_stack.always_shown_scrollbars == (False, False)
    assert result.additional_stack.always_shown_scrollbars == (False, False)
    assert result.data_view_panes_splitter.is_split is False
    assert result.data_view_panes_splitter.unsplit_calls == [result.additional_pane]
    assert result._additional_pane_toggle.name == "Toggle Additional pane"
    assert not result._additional_pane_toggle.value
    assert result.main_splitter.is_split
    assert result.main_splitter.minimum_pane_size == 180
    assert result.main_splitter.sash_gravity == 0.0
    assert result.main_splitter.style & workspace.wx.SP_3DSASH
    assert result.data_view_panes_splitter.minimum_pane_size == 64
    assert result.data_view_panes_splitter.sash_gravity == 1.0
    assert result.data_view_panes_splitter.style & workspace.wx.SP_3DSASH
    assert result.timeline_slider.minimum == 0
    assert result.timeline_slider.maximum == 10_000
    assert list(result.playback_speed_buttons) == [
        -1000.0,
        -100.0,
        -10.0,
        -1.0,
        1.0,
        10.0,
        100.0,
        1000.0,
    ]
    assert (
        result.playback_speed_buttons[-1.0].name == "Set reverse playback speed to 1x"
    )
    assert result.playback_speed_buttons[1.0].name == "Set forward playback speed to 1x"
    assert result.playback_speed_buttons[-1.0].tooltip == "Set reverse speed to 1x."
    assert (
        result.playback_speed_buttons[10.0].tooltip == "Increase forward speed by 10x."
    )
    assert (
        result.playback_reverse_play_button.tooltip == "Play reverse at current speed."
    )
    assert result.playback_reverse_play_button.name == "Play reverse at current speed"
    assert result.playback_forward_play_button.name == "Play forward at current speed"
    assert result.playback_reverse_play_button.label == "◀"
    assert result.playback_forward_play_button.label == "▶"
    assert result.playback_reverse_play_button.minimum_size == (80, -1)
    assert result.playback_forward_play_button.minimum_size == (80, -1)
    assert result.playback_reverse_play_button.maximum_size[0] == 80
    assert result.playback_reverse_play_button.maximum_size[1] <= 24
    assert result.playback_forward_play_button.maximum_size[0] == 80
    assert result.playback_forward_play_button.maximum_size[1] <= 24
    assert result.timeline_panel.sizer.orientation == workspace.wx.VERTICAL
    assert result.timeline_track_row.parent is result.timeline_panel
    assert result.playback_controls_row.parent is result.timeline_panel
    assert result.time_readout_row.parent is result.timeline_panel
    assert result.timeline_track_row.sizer.orientation == workspace.wx.HORIZONTAL
    assert result.playback_controls_row.sizer.orientation == workspace.wx.HORIZONTAL
    assert result.time_readout_row.sizer.orientation == workspace.wx.HORIZONTAL
    assert result.timeline_track_row.sizer.items[0][0] is result.time_scrubber
    assert result.timeline_panel.sizer.items[2][0] is result.time_readout_row
    assert result.timeline_panel.sizer.items[4][0] is result.timeline_track_row
    assert result.timeline_panel.sizer.items[6][0] is result.playback_controls_row
    assert result.timeline_panel.sizer.items[3][0] == (0, 6)
    assert result.timeline_panel.sizer.items[5][0] == (0, 12)
    playback_items = [item[0] for item in result.playback_controls_row.sizer.items]
    assert result.playback_reverse_play_button in playback_items
    assert result.playback_forward_play_button in playback_items
    assert [button.label for button in result.playback_speed_buttons.values()] == [
        "<<< 1000×",
        "<< 100×",
        "< 10×",
        "< 1×",
        "1× >",
        "10× >",
        "100× >>",
        "1000× >>>",
    ]
    assert all(
        button.minimum_size == (40, -1)
        for button in result.playback_speed_buttons.values()
    )
    assert frame.sizer.items[0][0] is result.main_splitter
    assert frame.sizer.items[1][0] is result.timeline_panel
    assert result.playback_start_label.label == (
        f"Start: {core.format_tt(10.0, 'UTC')}"
    )
    assert result.timeline_current_prefix.label == "Current time:"
    assert result.timeline_time_entry.name == "Current time or elapsed time"
    assert (
        result.timeline_time_entry.hint == "Timestamp or elapsed time, e.g. 1h30m"
    )
    assert result.playback_end_label.label == (
        f"End: {core.format_tt(90.0, 'UTC')}"
    )


def test_workspace_preset_and_comparison_follow_controls_dispatch_callbacks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened_presets: list[str] = []
    follow_changes: list[bool] = []
    result, _seeks, _frame = make_workspace(
        monkeypatch,
        on_open_preset=opened_presets.append,
        on_follow_selection=follow_changes.append,
    )

    assert not result._follow_selection_toggle.IsEnabled()
    result._on_view_preset_selected(2)
    assert opened_presets == ["pass-study"]
    assert result._view_preset_choice.GetSelection() == 0

    result._follow_selection_toggle.bindings["check-box"](FakeEvent(value=1))
    assert follow_changes == [True]


def test_playback_range_labels_track_current_playback_bounds() -> None:
    class Label:
        def __init__(self) -> None:
            self.label = ""

        def SetLabel(self, label: str) -> None:
            self.label = label

    start_label, end_label = Label(), Label()
    slider_states = []

    def set_ranges(*state, **options) -> None:
        slider_states.append((state, options))

    result = SimpleNamespace(
        playback_start_label=start_label,
        playback_end_label=end_label,
        _display_time_zone="UTC",
        timeline_slider=SimpleNamespace(set_ranges=set_ranges),
    )
    plot_rule = SimpleNamespace(enabled=False)

    cast(Any, core.Workspace).set_time_range_controls(
        result, (0.0, 100.0), (20.0, 80.0), plot_rule, 50.0
    )
    assert start_label.label == (
        f"Start: {core.format_tt(20.0, 'UTC')}"
    )
    assert end_label.label == f"End: {core.format_tt(80.0, 'UTC')}"
    assert slider_states == [
        (
            ((0.0, 100.0), (20.0, 80.0), plot_rule, 50.0, None, None),
            {"unloaded_from_s": None},
        )
    ]


def test_playback_controls_dispatch_signed_rates_and_track_play_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    toggles: list[bool] = []
    reverse_plays: list[bool] = []
    forward_plays: list[bool] = []
    rates: list[float] = []
    sample_steps: list[int] = []
    result, _seeks, _frame = make_workspace(
        monkeypatch,
        on_toggle_play=lambda: toggles.append(True),
        on_play_reverse=lambda: reverse_plays.append(True),
        on_play_forward=lambda: forward_plays.append(True),
        on_set_playback_rate=rates.append,
        on_step_samples=sample_steps.append,
    )

    result.update_playback_state(False, 1.0)
    result.playback_speed_buttons[1.0].SetValue(False)
    result.playback_speed_buttons[-1000.0].trigger(workspace.wx.EVT_TOGGLEBUTTON)
    result.playback_speed_buttons[100.0].trigger(workspace.wx.EVT_TOGGLEBUTTON)
    result.playback_speed_buttons[-1.0].trigger(workspace.wx.EVT_TOGGLEBUTTON)
    result.playback_speed_buttons[1.0].trigger(workspace.wx.EVT_TOGGLEBUTTON)
    result.playback_speed_buttons[-1.0].trigger(workspace.wx.EVT_LEFT_DCLICK)
    result.playback_speed_buttons[1.0].trigger(workspace.wx.EVT_LEFT_DCLICK)
    assert rates == [-1000.0, 100.0, -1.0, 1.0]
    assert sample_steps == [-1, 1]
    assert result.playback_speed_buttons[1.0].value
    result.playback_reverse_play_button.trigger(workspace.wx.EVT_TOGGLEBUTTON)
    assert reverse_plays == [True]
    result.update_playback_state(True, -100.0)
    assert result.playback_speed_buttons[-100.0].value
    assert not result.playback_speed_buttons[100.0].value
    assert result.playback_reverse_play_button.label == "Ⅱ"
    assert result.playback_reverse_play_button.value
    assert not result.playback_forward_play_button.value
    assert result.playback_reverse_play_button.name == "Pause reverse playback"
    assert result.playback_reverse_play_button.tooltip == "Pause reverse playback."
    assert result.playback_forward_play_button.label == "▶"
    assert (
        result.playback_forward_play_button.tooltip == "Play forward at current speed."
    )
    result.playback_reverse_play_button.trigger(workspace.wx.EVT_TOGGLEBUTTON)
    assert toggles == [True]
    result.playback_forward_play_button.trigger(workspace.wx.EVT_TOGGLEBUTTON)
    assert forward_plays == [True]
    result.update_playback_state(True, 10.0)
    assert result.playback_forward_play_button.value
    assert not result.playback_reverse_play_button.value
    assert result.playback_forward_play_button.label == "Ⅱ"
    assert result.playback_reverse_play_button.label == "◀"
    result.playback_forward_play_button.trigger(workspace.wx.EVT_TOGGLEBUTTON)
    assert toggles == [True, True]
    result.update_playback_state(False, 10.0)
    assert result.playback_reverse_play_button.label == "◀"
    assert result.playback_reverse_play_button.name == "Play reverse at current speed"
    assert result.playback_forward_play_button.label == "▶"


def test_ground_station_manager_adds_edits_and_removes_inline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_fake_wx(monkeypatch)
    saved: list[list[GroundStation]] = []
    manager = station_manager.GroundStationsManager(
        cast(Any, FakePanel(None, -1)), [], saved.append
    )

    cast(Any, manager)._on_add(cast(Any, FakeEvent()))
    manager._fields["name"].SetValue("North Site")
    manager._fields["latitude_deg"].SetValue("64.1")
    manager._fields["longitude_deg"].SetValue("-21.9")
    manager._fields["altitude_m"].SetValue("45")
    manager._mask_control.SetValue(12)
    manager._fields["latitude_deg"].SetValue("91")
    assert not manager._save_form()
    manager._fields["latitude_deg"].SetValue("64.1")
    assert manager._save_form()
    assert len(manager._stations) == 1
    added = manager._stations[0]
    assert added.name == "North Site"
    assert added.minimum_elevation_deg == 12
    assert saved[-1] == [added]

    manager._fields["name"].SetValue("Renamed Site")
    assert manager._save_form()
    edited = manager._stations[0]
    assert edited.station_id == added.station_id
    assert edited.name == "Renamed Site"

    manager._on_remove(edited)
    assert manager._stations == []
    assert saved[-1] == []


def test_ground_station_manager_keeps_dirty_row_when_switch_is_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configure_fake_wx(monkeypatch)
    stations = [
        GroundStation("one", "One", 0.0, 0.0, 0.0),
        GroundStation("two", "Two", 1.0, 1.0, 0.0),
    ]

    class FakeMessageDialog:
        def __init__(self, *_args) -> None:
            pass

        def ShowModal(self) -> int:
            return 2

        def Destroy(self) -> None:
            pass

    monkeypatch.setattr(station_manager.wx, "MessageDialog", FakeMessageDialog)
    manager = station_manager.GroundStationsManager(
        cast(Any, FakePanel(None, -1)), stations, None
    )
    manager.select_station("one")
    manager._fields["name"].SetValue("Edited")

    manager.select_station("two")

    assert manager._expanded_id == "one"
    assert manager._fields["name"].GetValue() == "Edited"


def test_data_view_stack_scrollbars_are_forced_visible_only_when_content_overflows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    stack = result.main_stack

    stack.scroll_range = 32
    stack.scroll_thumb = 20
    result._update_stack_scrollbar_visibility("middle")
    assert stack.always_shown_scrollbars == (False, True)

    stack.scroll_range = 20
    stack.scroll_thumb = 20
    result._update_stack_scrollbar_visibility("middle")
    assert stack.always_shown_scrollbars == (False, False)

    info_labels = [label.label for label in result._file_info_labels]
    assert "Object: TEST" in info_labels
    assert "Samples: 2" in info_labels
    assert "Object ID: 2024-001A" in info_labels
    assert "Time system: UTC" in info_labels
    assert "Frame epoch: Unavailable" in info_labels
    assert "Usable start: 2024-01-01T\n00:00:00" in info_labels
    assert "Usable stop: 2024-01-02T\n00:00:00" in info_labels
    assert "Interpolation: Lagrange" in info_labels
    assert "Interpolation degree: 5" in info_labels
    time_span_label = next(
        label for label in result._file_info_labels if label.name == "OEM Time span"
    )
    assert "T\n" in time_span_label.label
    assert [label.label for label in result._file_info_section_labels] == [
        "File context",
        "OEM metadata",
    ]
    assert result.file_info_scroll.scroll_rate == (0, 10)
    assert result.file_info_scroll.can_focus
    assert result.file_info_scroll.style & workspace.wx.TAB_TRAVERSAL
    assert result.file_info_scroll.name == "OEM information details"
    assert all(label.name.startswith("OEM ") for label in result._file_info_labels)
    assert (
        result.file_info_scroll.sizer.items[0][0] is result._file_info_section_labels[0]
    )
    assert (
        result.file_info_scroll.sizer.items[6][0] is result._file_info_section_labels[1]
    )

    result._additional_pane_toggle.SetValue(True)
    result._additional_pane_toggle.trigger(workspace.wx.EVT_TOGGLEBUTTON)
    assert result.data_view_panes_splitter.is_split
    assert result._additional_pane_toggle.value
    result._pane_close_buttons["right"].trigger(workspace.wx.EVT_BUTTON)
    assert not result.data_view_panes_splitter.is_split
    assert not result._additional_pane_toggle.value
    result.show_right_pane(False)
    assert not result.data_view_panes_splitter.is_split
    assert result.data_view_panes_splitter.split_calls[-1][1] is result.additional_pane
    assert not result._additional_pane_toggle.value


def test_file_info_labels_wrap_to_the_available_pane_width(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    result.file_info_scroll.client_size = FakeSize(180, 400)
    event = FakeEvent()

    result.file_info_scroll.bindings[workspace.wx.EVT_SIZE](event)

    assert all(label.wrap_width == 164 for label in result._file_info_labels)
    assert all(label.wrap_width == 164 for label in result._file_info_section_labels)
    assert event.skipped


def test_file_info_page_supports_keyboard_scrolling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    scroll = result.file_info_scroll
    scroll.scroll_range = 20
    scroll.scroll_thumb = 5

    for key_code, expected_y in (
        (workspace.wx.WXK_DOWN, 1),
        (workspace.wx.WXK_PAGEDOWN, 5),
        (workspace.wx.WXK_END, 15),
        (workspace.wx.WXK_UP, 14),
        (workspace.wx.WXK_PAGEUP, 10),
        (workspace.wx.WXK_HOME, 0),
    ):
        event = FakeEvent(key_code=key_code)
        scroll.bindings[workspace.wx.EVT_KEY_DOWN](event)
        assert scroll.GetViewStart() == (0, expected_y)
        assert not event.skipped

    unhandled_event = FakeEvent(key_code=0)
    scroll.bindings[workspace.wx.EVT_KEY_DOWN](unhandled_event)
    assert unhandled_event.skipped


def test_main_pane_sashes_resize_independently_and_restore_right_width(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    right_panels = [
        FakeGraphPanel(result.additional_stack, f"right-{index}") for index in range(2)
    ]
    for panel in right_panels:
        result.add_data_view_panel(panel, "right")
    right_stack_splitter = data_view_splitters(result, "right")[0]
    right_stack_splitter.SetSashPosition(330)

    result.main_splitter.SetSashPosition(300)
    assert result.main_splitter.GetSashPosition() == 300

    result.show_right_pane(True)
    assert (
        result.data_view_panes_splitter.GetClientSize().width
        - result.data_view_panes_splitter.GetSashPosition()
        - result.data_view_panes_splitter.GetSashSize()
        == workspace.DEFAULT_RIGHT_PANE_WIDTH
    )

    result.data_view_panes_splitter.SetSashPosition(600)
    result.show_right_pane(False)
    assert result._data_view_panels["right"] == right_panels
    assert data_view_splitters(result, "right")[0] is right_stack_splitter
    assert right_stack_splitter.GetSashPosition() == 330
    result.data_view_panes_splitter.client_width = 1100
    result.show_right_pane(True)

    restored_width = (
        result.data_view_panes_splitter.GetClientSize().width
        - result.data_view_panes_splitter.GetSashPosition()
        - result.data_view_panes_splitter.GetSashSize()
    )
    assert restored_width == 396
    assert result._additional_pane_toggle.value
    result.show_right_pane(False)
    result.show_right_pane(True)
    assert result._data_view_panels["right"] == right_panels
    assert right_stack_splitter.GetSashPosition() == 330


def test_data_view_hosts_replace_empty_state_and_restore_it_when_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    host = FakeGraphPanel(result.main_stack, "first")
    empty_panel = result._empty_panels["middle"]

    result.add_data_view_panel(host)

    assert result._data_view_panels["middle"] == [host]
    assert empty_panel.shown is False
    # A hidden empty state must leave both the native scroller and its sizer.
    assert empty_panel.GetParent() is result.main_stack.GetParent()
    assert all(
        item[0] is not empty_panel for item in result._stack_sizers["middle"].items
    )

    result.remove_data_view_panel(host)

    assert result._data_view_panels["middle"] == []
    assert empty_panel.shown is True
    # Restore exactly one empty-state item when the last graph is removed.
    assert empty_panel.GetParent() is result.main_stack
    assert [item[0] for item in result._stack_sizers["middle"].items] == [empty_panel]
    # Removed panels must also be parked while awaiting destruction or reuse.
    assert host.GetParent() is result.main_stack.GetParent()
    # Reusing a parked panel must restore its scrolling parent and hide the
    # empty state again without leaving a hidden native scroll child.
    result.add_data_view_panel(host)
    assert host.GetParent() is result._stack_bottom_splitters["middle"]
    assert empty_panel.GetParent() is result.main_stack.GetParent()
    with pytest.raises(ValueError, match="unknown data-view stack"):
        result.add_data_view_panel(host, "invalid")


def test_removing_middle_data_view_preserves_remaining_panel_heights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    panels = [
        FakeGraphPanel(result.main_stack, f"panel-{index}")
        for index in range(3)
    ]
    for panel in panels:
        result.add_data_view_panel(panel, "middle")

    result._data_view_panel_heights.update(zip(panels, (360, 420, 480)))
    result._apply_data_view_sash_heights(result._stack_roots["middle"])

    result.remove_data_view_panel(panels[1], "middle")

    remaining_splitters = data_view_splitters(result, "middle")
    assert len(remaining_splitters) == 1
    assert remaining_splitters[0].GetWindow1() is panels[0]
    bottom_splitter = result._stack_bottom_splitters["middle"]
    assert remaining_splitters[0].GetWindow2() is bottom_splitter
    assert bottom_splitter.GetWindow1() is panels[2]
    assert remaining_splitters[0].GetSashPosition() == 360
    assert bottom_splitter.GetSashPosition() == 480
    assert result._data_view_panel_heights[panels[0]] == 360
    assert result._data_view_panel_heights[panels[2]] == 480


def test_adding_empty_graphs_preserves_existing_panel_heights(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    panels = [
        FakeGraphPanel(result.main_stack, f"empty-{index}")
        for index in range(3)
    ]

    result.add_data_view_panel(panels[0], "middle")
    result._data_view_panel_heights[panels[0]] = 360
    result.add_data_view_panel(panels[1], "middle")

    splitters = data_view_splitters(result, "middle")
    assert splitters[-1].GetSashPosition() == 360
    assert result._data_view_panel_heights[panels[0]] == 360
    assert result._data_view_panel_heights[panels[1]] == DEFAULT_DATA_VIEW_PANEL_HEIGHT

    result.add_data_view_panel(panels[2], "middle")

    splitters = data_view_splitters(result, "middle")
    assert splitters[-1].GetSashPosition() == 360
    assert splitters[0].GetSashPosition() == DEFAULT_DATA_VIEW_PANEL_HEIGHT
    assert result._data_view_panel_heights[panels[0]] == 360
    assert result._data_view_panel_heights[panels[1]] == DEFAULT_DATA_VIEW_PANEL_HEIGHT
    assert result._data_view_panel_heights[panels[2]] == DEFAULT_DATA_VIEW_PANEL_HEIGHT


def test_dragging_data_view_sash_resizes_panel_above_and_keeps_panels_below(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    panels = [
        FakeGraphPanel(result.main_stack, f"panel-{index}")
        for index in range(3)
    ]
    for panel in panels:
        result.add_data_view_panel(panel, "middle")
    inner = data_view_splitters(result, "middle")[-1]
    root = result._stack_roots["middle"]
    assert inner.GetWindow1() is panels[0]
    # wx clamps a sash to the minimum size of the pane below it, so the
    # panels advertise only the small drag floor.
    assert panels[1].GetMinSize().height == workspace.SASH_DRAG_MIN_PANE

    class SashEvent(FakeEvent):
        def __init__(self, position: int) -> None:
            super().__init__()
            self.position = position
            self.vetoed = False

        def GetSashPosition(self) -> int:
            return self.position

        def Veto(self) -> None:
            self.vetoed = True

    # Live-update splitters may already report the proposed sash position
    # while the changing event is dispatched.
    inner.SetSashPosition(340)
    event = SashEvent(340)
    result._on_data_view_sash_changing("middle", inner, event)

    assert event.vetoed
    assert result._data_view_panel_heights[panels[0]] == 340
    assert result._data_view_panel_heights[panels[1]] == 280
    assert result._data_view_panel_heights[panels[2]] == 280
    assert inner.GetSashPosition() == 340
    assert root.GetMinSize().height == 340 + 4 + 280 + 4 + 280 + 4 + 400

    panels[0].current_size = FakeSize(320, 340)
    result._on_data_view_sash_changing("middle", inner, SashEvent(310))

    assert result._data_view_panel_heights[panels[0]] == 310
    assert result._data_view_panel_heights[panels[1]] == 280
    assert root.GetMinSize().height == 310 + 4 + 280 + 4 + 280 + 4 + 400

    result._on_data_view_sash_changing("middle", inner, SashEvent(34))

    assert result._data_view_panel_heights[panels[0]] == workspace.MIN_DATA_VIEW_PANEL_HEIGHT


def test_nested_splitter_minimum_allows_middle_panel_to_shrink_after_growth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    panels = [
        FakeGraphPanel(result.main_stack, name)
        for name in ("speed", "elevation", "track")
    ]
    for panel in panels:
        result.add_data_view_panel(panel, "middle")
    root = result._stack_roots["middle"]
    nested = root.GetWindow2()

    class SashEvent(FakeEvent):
        def __init__(self, position: int) -> None:
            super().__init__()
            # wx clamps the proposed sash position to the first pane's minimum
            # before delivering EVT_SPLITTER_SASH_POS_CHANGING.
            self.position = max(position, nested.GetMinSize().height)

        def GetSashPosition(self) -> int:
            return self.position

        def Veto(self) -> None:
            pass

    original = result._data_view_panel_heights[panels[1]]
    result._on_data_view_sash_changing(
        "middle", nested, SashEvent(nested.GetSashPosition() + 100)
    )
    assert result._data_view_panel_heights[panels[1]] == original + 100
    result._on_data_view_sash_changing(
        "middle", nested, SashEvent(nested.GetSashPosition() - 150)
    )
    assert result._data_view_panel_heights[panels[1]] == original - 50
    assert result._data_view_panel_heights[panels[0]] == original
    assert result._data_view_panel_heights[panels[2]] == original
    assert nested.GetMinSize().height == workspace.SASH_DRAG_MIN_PANE
    assert root.GetMinSize().height == (
        3 * original - 50 + 3 * root.GetSashSize() + 400
    )
    result._on_data_view_sash_changing(
        "middle", nested, SashEvent(nested.GetSashPosition() - 1000)
    )
    assert result._data_view_panel_heights[panels[1]] == workspace.MIN_DATA_VIEW_PANEL_HEIGHT
    assert result._data_view_panel_heights[panels[0]] == original
    assert result._data_view_panel_heights[panels[2]] == original


@pytest.mark.parametrize("stack_name", ["middle", "right"])
def test_stack_focus_ignores_only_current_bottom_pane(
    monkeypatch: pytest.MonkeyPatch, stack_name: str
) -> None:
    class FocusEvent(FakeEvent):
        def __init__(self, target) -> None:
            super().__init__()
            self.target = target

        def GetWindow(self):
            return self.target

    result, _seeks, _frame = make_workspace(monkeypatch)
    stack = result._stack_windows[stack_name]
    previous_bottom = None
    for index in range(2):
        panel = FakeGraphPanel(stack, f"panel-{index}")
        result.add_data_view_panel(panel, stack_name)
        bottom = result._stack_bottom_panels[stack_name]
        targets = [(bottom, False), (panel, True)]
        if previous_bottom is not None:
            targets.append((previous_bottom, True))
        for target, should_skip in targets:
            event = FocusEvent(target)
            stack.bindings[workspace.wx.EVT_CHILD_FOCUS](event)
            assert event.skipped is should_skip
        previous_bottom = bottom


def test_empty_bottom_panel_extends_scroll_range_past_data_views(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    panels = [
        FakeGraphPanel(result.main_stack, f"panel-{index}")
        for index in range(2)
    ]
    for panel in panels:
        result.add_data_view_panel(panel, "middle")
    stack = result.main_stack
    bottom_panel = result._stack_bottom_panels["middle"]
    bottom_splitter = result._stack_bottom_splitters["middle"]
    root = result._stack_roots["middle"]

    assert bottom_splitter is not None
    assert bottom_panel.shown
    assert bottom_panel.name == "middle bottom scroll space"
    assert bottom_splitter.GetWindow1() is panels[-1]
    assert bottom_splitter.GetWindow2() is bottom_panel
    assert root in [item[0] for item in stack.sizer.items]
    assert bottom_panel.GetMinSize().height == workspace.SASH_DRAG_MIN_PANE
    assert bottom_splitter.GetSashPosition() == result._data_view_panel_heights[
        panels[-1]
    ]
    assert root.GetMinSize().height == (
        sum(result._data_view_panel_heights[panel] for panel in panels)
        + 2 * bottom_splitter.GetSashSize()
        + stack.GetClientSize().height
    )
    assert stack.GetVirtualSize().height == max(
        FakeScrolledWindow.FIT_HEIGHT, root.GetMinSize().height
    )

    class SashEvent(FakeEvent):
        def __init__(self, position: int) -> None:
            super().__init__()
            self.position = position

        def GetSashPosition(self) -> int:
            return self.position

        def Veto(self) -> None:
            pass

    original_height = result._data_view_panel_heights[panels[-1]]
    result._on_data_view_sash_changing(
        "middle",
        bottom_splitter,
        SashEvent(bottom_splitter.GetSashPosition() + 40),
    )
    assert result._data_view_panel_heights[panels[-1]] == original_height + 40

    stack.client_size = FakeSize(180, 520)
    result._on_stack_size("middle", FakeEvent())

    assert bottom_panel.GetMinSize().height == workspace.SASH_DRAG_MIN_PANE
    assert bottom_splitter.GetMinSize().height == (
        result._data_view_panel_heights[panels[-1]]
        + bottom_splitter.GetSashSize()
        + workspace.SASH_DRAG_MIN_PANE
    )
    assert root.GetMinSize().height == (
        sum(result._data_view_panel_heights[panel] for panel in panels)
        + 2 * bottom_splitter.GetSashSize()
        + 520
    )
    assert stack.GetVirtualSize().height == max(
        FakeScrolledWindow.FIT_HEIGHT, root.GetMinSize().height
    )


def test_stack_size_event_refits_virtual_size(monkeypatch: pytest.MonkeyPatch) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    stack = result.main_stack
    result.add_data_view_panel(FakeGraphPanel(stack, "resized"))
    stack.client_size = FakeSize(180, 520)
    event = FakeEvent()

    result._on_stack_size("middle", event)

    assert stack.GetVirtualSize().height == max(
        FakeScrolledWindow.FIT_HEIGHT, result._stack_roots["middle"].GetMinSize().height
    )
    assert event.skipped


def test_add_data_view_actions_route_to_the_correct_stack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    added_to: list[str] = []
    result, _seeks, _frame = make_workspace(monkeypatch, on_add_data_view=added_to.append)

    result._add_buttons["middle"].trigger(workspace.wx.EVT_BUTTON)
    result._add_buttons["right"].trigger(workspace.wx.EVT_BUTTON)
    result._empty_panels["middle"].sizer.items[1][0].trigger(workspace.wx.EVT_BUTTON)

    assert added_to == ["middle", "right", "middle"]


def test_data_view_stacks_use_styled_horizontal_splitters_and_collapse_on_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    middle_panels = [
        FakeGraphPanel(result.main_stack, f"middle-{index}")
        for index in range(3)
    ]
    right_panels = [
        FakeGraphPanel(result.additional_stack, f"right-{index}") for index in range(2)
    ]

    for panel in middle_panels:
        result.add_data_view_panel(panel, "middle")
    for panel in right_panels:
        result.add_data_view_panel(panel, "right")

    middle_root = result._stack_roots["middle"]
    right_root = result._stack_roots["right"]
    assert isinstance(middle_root, FakeSplitter)
    assert isinstance(right_root, FakeSplitter)
    nested_middle_splitter = middle_root.GetWindow2()
    assert isinstance(nested_middle_splitter, FakeSplitter)
    assert middle_root.style & workspace.wx.SP_3DSASH
    assert right_root.style & workspace.wx.SP_3DSASH
    assert middle_root.sash_gravity == 0.5
    assert right_root.sash_gravity == 0.5
    assert middle_root.GetMinSize().height == (
        3 * DEFAULT_DATA_VIEW_PANEL_HEIGHT + 3 * 4 + 400
    )
    assert right_root.GetMinSize().height == 2 * DEFAULT_DATA_VIEW_PANEL_HEIGHT + 2 * 4 + 400

    result.remove_data_view_panel(middle_panels[1], "middle")
    assert result._data_view_panels["middle"] == [middle_panels[0], middle_panels[2]]
    assert result._stack_roots["middle"].GetMinSize().height == (
        2 * DEFAULT_DATA_VIEW_PANEL_HEIGHT + 2 * 4 + 400
    )
    assert result._data_view_panels["right"] == right_panels
    # A collapsed nested splitter must be parked before GTK lays out its parent.
    assert nested_middle_splitter.GetParent() is result.main_stack.GetParent()

    result.remove_data_view_panel(middle_panels[0], "middle")
    assert result._stack_roots["middle"] is result._stack_bottom_splitters["middle"]
    assert result._stack_roots["middle"].GetWindow1() is middle_panels[2]
    # Both the hidden pane and its retiring splitter must leave the scroller
    # before the collapsed stack triggers another native allocation.
    assert middle_panels[0].GetParent() is result.main_stack.GetParent()
    assert middle_root.GetParent() is result.main_stack.GetParent()
    result.remove_data_view_panel(middle_panels[2], "middle")
    assert result._stack_roots["middle"] is None


def test_many_data_view_panels_keep_horizontal_sashes_and_minimum_sizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    panels = [
        FakeGraphPanel(result.main_stack, f"many-{index}")
        for index in range(5)
    ]
    for panel in panels:
        result.add_data_view_panel(panel, "middle")

    assert result._stack_roots["middle"].GetMinSize().height == (
        5 * DEFAULT_DATA_VIEW_PANEL_HEIGHT + 5 * 4 + 400
    )
    splitters = data_view_splitters(result, "middle")
    assert len(splitters) == 4
    assert all(
        splitter.GetMinimumPaneSize() == workspace.SASH_DRAG_MIN_PANE
        for splitter in splitters
    )
    assert all(
        splitter.GetMinSize().height == workspace.SASH_DRAG_MIN_PANE
        for splitter in splitters[:-1]
    )
    assert all(splitter.split_orientations == ["horizontal"] for splitter in splitters)
    assert result._data_view_panels["right"] == []


def test_moving_data_view_panel_reorders_live_hosts_without_replacing_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    panels = [
        FakeGraphPanel(result.main_stack, f"panel-{index}")
        for index in range(3)
    ]
    for panel in panels:
        result.add_data_view_panel(panel)

    result.move_data_view_panel(panels[0], "middle", 1)

    assert result._data_view_panels["middle"] == [panels[1], panels[0], panels[2]]
    assert [panel.panel_id for panel in result._data_view_panels["middle"]] == [
        "panel-1",
        "panel-0",
        "panel-2",
    ]
    assert result._stack_roots["middle"] is not None
    result.move_data_view_panel(panels[0], "middle", -1)
    assert result._data_view_panels["middle"] == panels


@pytest.mark.parametrize("panel_index", [0, 1, 2])
def test_replacing_data_view_panel_preserves_height_order_splitter_and_scroll_position(
    monkeypatch: pytest.MonkeyPatch,
    panel_index: int,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    panels = [
        FakeGraphPanel(result.main_stack, f"panel-{index}")
        for index in range(3)
    ]
    for panel in panels:
        result.add_data_view_panel(panel)
    original = panels[panel_index]
    result._data_view_panel_heights.update(zip(panels, (360, 420, 480)))
    result._layout_data_view_stack("middle")
    result._apply_data_view_sash_heights(result._stack_roots["middle"])
    stack_height = result._stack_roots["middle"].GetMinSize().height
    result.main_stack.view_start = (0, 7)
    parent_splitter = original.GetParent()
    sash_position = parent_splitter.GetSashPosition()
    replacement = FakeGraphPanel(result.main_stack, "replacement")

    result.replace_data_view_panel(original, replacement)

    expected_panels = list(panels)
    expected_panels[panel_index] = replacement
    assert result._data_view_panels["middle"] == expected_panels
    assert [result._data_view_panel_heights[panel] for panel in expected_panels] == [
        360,
        420,
        480,
    ]
    assert original not in result._data_view_panel_heights
    assert result._stack_roots["middle"].GetMinSize().height == stack_height
    assert replacement.GetParent() is parent_splitter
    assert replacement in (
        parent_splitter.GetWindow1(),
        parent_splitter.GetWindow2(),
    )
    assert parent_splitter.GetSashPosition() == sash_position
    assert result.main_stack.view_start == (0, 7)


def test_replacing_only_data_view_panel_updates_stack_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    original = FakeGraphPanel(result.main_stack, "original")
    replacement = FakeGraphPanel(result.main_stack, "replacement")
    result.add_data_view_panel(original)
    original.current_size = FakeSize(640, 450)
    result.main_stack.view_start = (0, 3)

    result.replace_data_view_panel(original, replacement)

    assert result._stack_roots["middle"] is result._stack_bottom_splitters["middle"]
    assert result._stack_roots["middle"].GetWindow1() is replacement
    assert result._data_view_panels["middle"] == [replacement]
    assert replacement.GetParent() is result._stack_bottom_splitters["middle"]
    assert replacement.GetMinSize().height == workspace.SASH_DRAG_MIN_PANE
    assert result._data_view_panel_heights[replacement] == 450
    assert original not in result._data_view_panel_heights
    assert result.main_stack.view_start == (0, 3)


def test_workspace_serializes_and_coalesces_visible_data_view_redraws(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)

    first = FakeGraphPanel(result.main_stack, "first")
    second = FakeGraphPanel(result.main_stack, "second")
    result.add_data_view_panel(first)
    result.add_data_view_panel(second)
    monkeypatch.setattr(result, "is_data_view_panel_visible", lambda _panel: True)

    result.queue_data_view_redraw(first)
    first_timer = result._data_view_redraw_timer
    result.queue_data_view_redraw(first)
    result.queue_data_view_redraw(second)

    assert first_timer is not None and first_timer.delay_ms == 1
    first_timer.fire()
    second_timer = result._data_view_redraw_timer
    assert first.draw_count == 1
    assert second.draw_count == 0
    assert second_timer is not None and second_timer.delay_ms == 33

    second_timer.fire()
    assert second.draw_count == 1
    assert result._data_view_redraw_timer is None


def test_feature_rail_supports_click_and_vertical_keyboard_navigation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)

    assert result.controls_title_label.label == "Controls & Info / Settings"

    result.feature_rail_buttons[1].trigger(workspace.wx.EVT_TOGGLEBUTTON)

    assert result.feature_book.selection == 1
    assert result.controls_title_label.label == "Controls & Info / OEM file information"
    assert result.feature_rail_buttons[1].value
    assert not result.feature_rail_buttons[0].value

    event = FakeEvent(key_code=workspace.wx.WXK_UP)
    result.feature_rail_buttons[1].trigger("key-down", event)

    assert result.feature_book.selection == 0
    assert result.feature_rail_buttons[0].value
    assert result.feature_rail_buttons[0].focused
    assert not event.skipped

    down_event = FakeEvent(key_code=workspace.wx.WXK_DOWN)
    result.feature_rail_buttons[0].trigger("key-down", down_event)
    assert result.feature_book.selection == 1
    assert result.controls_title_label.label == "Controls & Info / OEM file information"
    assert result.feature_rail_buttons[1].focused


def test_global_timeline_syncs_without_recursive_seek_and_dispatches_user_seek(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, seeks, _frame = make_workspace(monkeypatch)
    result.timeline_slider.emit_event_on_set = True

    result.update_timeline(0.25, "2000-01-01T00:00:15.000")

    assert result.timeline_slider.value == 2500
    assert result.timeline_time_entry.value == "2000-01-01T00:00:15.000"
    assert seeks == []
    for value, expected in ((0, 0.0), (5000, 0.5), (10_000, 1.0)):
        result.timeline_slider.trigger("slider", FakeEvent(value))
        assert seeks[-1] == expected


def test_current_time_editor_seeks_and_preserves_text_while_focused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    focus_callbacks = []
    monkeypatch.setattr(
        workspace.wx, "CallAfter", lambda callback: focus_callbacks.append(callback)
    )
    result.timeline_time_entry.value = "1h30m"
    result.timeline_time_entry.trigger(workspace.wx.EVT_TEXT_ENTER)

    assert result._test_time_seeks == ["1h30m"]
    assert result.timeline_time_entry.insertion_point == len("1h30m")
    assert not getattr(result._focus_sink, "focused", False)
    focus_callbacks.pop()()
    assert result._focus_sink.focused
    assert not getattr(result.playback_forward_play_button, "focused", False)
    result.timeline_time_entry.focused = True
    result.update_timeline(0.5, "new UTC")
    assert result.timeline_time_entry.value == "1h30m"
    result.update_timeline(0.6, "updated while playing", playing=True)
    assert result.timeline_time_entry.value == "updated while playing"


def test_zero_duration_timeline_disables_user_seeking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, seeks, _frame = make_workspace(monkeypatch, timeline_enabled=False)

    assert not result.timeline_slider.enabled
    result.timeline_slider.trigger("slider", FakeEvent(5000))

    assert seeks == []


def test_timeline_update_clamps_progress_to_slider_range(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)

    result.update_timeline(-1.0, "before start")
    assert result.timeline_slider.value == 0
    result.update_timeline(2.0, "after end")
    assert result.timeline_slider.value == 10_000


def test_seek_grip_motion_positions_timestamp_tooltip_above_track(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(
        monkeypatch,
        timeline_tooltip_at=lambda fraction: f"time {fraction:.2f}",
    )
    slider = result.timeline_slider
    slider._seek_grip._play_oem_tooltip = FakeSuperToolTip("2026-01-01T00:00:00")
    positioned = []
    monkeypatch.setattr(
        playback_time_slider_module,
        "position_tooltip_at_pointer",
        lambda _tooltip, _window, position, **kwargs: positioned.append(
            (position, kwargs)
        ),
    )
    skipped = []
    event = SimpleNamespace(
        GetPosition=lambda: SimpleNamespace(x=10, y=6),
        Skip=lambda: skipped.append(True),
    )

    slider._seek_grip.bindings["motion"](event)

    assert slider._seek_grip._play_oem_tooltip.message == "2026-01-01T00:00:00"
    assert positioned[0][0] == event.GetPosition()
    assert positioned[0][1] == {"above_track": True}
    assert skipped == [True]


def test_seek_grip_motion_does_not_dismiss_tooltip_while_dragging(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result, _seeks, _frame = make_workspace(
        monkeypatch,
        timeline_tooltip_at=lambda _fraction: "track tooltip",
    )
    result.timeline_slider.is_dragging = True
    dismissed = []
    result.timeline_slider._seek_grip._play_oem_tooltip = SimpleNamespace(
        DoHideNow=lambda: dismissed.append(True)
    )
    event = SimpleNamespace(
        GetPosition=lambda: SimpleNamespace(x=10, y=6),
        Skip=lambda: None,
    )

    result.timeline_slider._seek_grip.bindings["motion"](event)

    assert dismissed == []


def test_unloading_oem_dismisses_timeline_tooltip(monkeypatch) -> None:
    result, _seeks, _frame = make_workspace(monkeypatch)
    dismissed = []
    result.timeline_slider._timeline_tooltip = SimpleNamespace(
        DoHideNow=lambda: dismissed.append(True)
    )

    result.set_oem_loaded(False)

    assert not result.timeline_slider.IsEnabled()
    assert dismissed == [True]


@pytest.mark.parametrize("panel_count", [1, 2])
def test_bottom_pane_focus_preserves_native_stack_scroll(panel_count: int) -> None:
    import sys

    import wx

    if sys.platform != "darwin" or not wx.App.IsDisplayAvailable():
        pytest.skip("requires a macOS wx display")

    class TestPanel(wx.Panel):
        def request_redraw(self) -> None:
            pass

    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None, size=(1000, 850))
    result = core.Workspace(frame, lambda _time: None, timeline_enabled=False)
    try:
        panels = []
        for _ in range(panel_count):
            panel = TestPanel(result.main_stack, size=(500, 220))
            result.add_data_view_panel(cast(Any, panel))
            panels.append(panel)
        frame.Show()
        frame.Raise()
        for _ in range(10):
            wx.MilliSleep(20)
            app.Yield()

        stack = result.main_stack
        bottom = result._stack_bottom_panels["middle"]
        limit = stack.GetScrollRange(wx.VERTICAL) - stack.GetScrollThumb(wx.VERTICAL)
        assert limit > 1
        stack.Scroll(0, limit // 2)
        app.Yield()
        before = stack.GetViewStart()
        bottom.SetFocus()
        app.Yield()
        assert stack.GetViewStart() == before

        panels[0].SetFocus()
        app.Yield()
        assert stack.GetViewStart()[1] < before[1]
    finally:
        result.close()
        frame.Destroy()
        app.Yield()
