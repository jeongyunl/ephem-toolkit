"""Sash highlight state for play-oem's HighlightedSplitterWindow."""

from __future__ import annotations

import gc
from types import SimpleNamespace

import pytest
import wx

from ephem_toolkit.play_oem.widgets.highlighted_splitter import HighlightedSplitterWindow


@pytest.fixture
def splitter_frame():
    if not wx.App.IsDisplayAvailable():
        pytest.skip("wx cannot connect to a display")
    app = wx.App.Get() or wx.App(False)
    frame = wx.Frame(None, size=(600, 400))
    try:
        yield frame, app
    finally:
        frame.Destroy()
        app.Yield()
        gc.collect()


def make_split(frame: wx.Frame, mode: int) -> HighlightedSplitterWindow:
    splitter = HighlightedSplitterWindow(frame)
    first = wx.Panel(splitter)
    second = wx.Panel(splitter)
    if mode == wx.SPLIT_VERTICAL:
        splitter.SplitVertically(first, second, 200)
    else:
        splitter.SplitHorizontally(first, second, 150)
    frame.Show()
    frame.Layout()
    return splitter


def event_at(x: int, y: int) -> SimpleNamespace:
    return SimpleNamespace(GetPosition=lambda: wx.Point(x, y), Skip=lambda: None)


def sash_point(splitter: HighlightedSplitterWindow) -> wx.Point:
    rect = splitter.sash_rect()
    return wx.Point(rect.x + rect.width // 2, rect.y + rect.height // 2)


def test_sash_rect_follows_split_orientation(splitter_frame) -> None:
    frame, _app = splitter_frame
    vertical = make_split(frame, wx.SPLIT_VERTICAL)
    rect = vertical.sash_rect()
    assert (rect.x, rect.y) == (vertical.GetSashPosition(), 0)
    assert rect.width == vertical.GetSashSize()
    assert rect.height == vertical.GetClientSize().height

    horizontal = make_split(frame, wx.SPLIT_HORIZONTAL)
    rect = horizontal.sash_rect()
    assert (rect.x, rect.y) == (0, horizontal.GetSashPosition())
    assert rect.height == horizontal.GetSashSize()
    assert rect.width == horizontal.GetClientSize().width


@pytest.mark.parametrize("mode", [wx.SPLIT_VERTICAL, wx.SPLIT_HORIZONTAL])
@pytest.mark.parametrize(
    ("active", "system_colour"),
    [
        (False, wx.SYS_COLOUR_3DLIGHT),
        (True, wx.SYS_COLOUR_HIGHLIGHT),
    ],
)
def test_paint_draws_narrow_sash_in_expected_colour(
    splitter_frame,
    monkeypatch: pytest.MonkeyPatch,
    mode: int,
    active: bool,
    system_colour: int,
) -> None:
    frame, _app = splitter_frame
    splitter = make_split(frame, mode)
    splitter.hovered = active

    class RecordingDC:
        def __init__(self) -> None:
            self.brush: wx.Brush | None = None
            self.drawn: list[tuple[wx.Rect, wx.Colour]] = []

        def SetPen(self, _pen: wx.Pen) -> None:
            pass

        def SetBrush(self, brush: wx.Brush) -> None:
            self.brush = brush

        def DrawRectangle(self, rect: wx.Rect) -> None:
            assert self.brush is not None
            self.drawn.append((rect, self.brush.GetColour()))

    dc = RecordingDC()
    monkeypatch.setattr(wx, "PaintDC", lambda _window: dc)
    splitter._on_paint(SimpleNamespace(Skip=lambda: None))

    native_rect = splitter.sash_rect()
    painted_rect, painted_colour = dc.drawn[-1]
    if mode == wx.SPLIT_VERTICAL:
        assert painted_rect.width == min(3, native_rect.width)
        assert painted_rect.x == native_rect.x + (
            native_rect.width - painted_rect.width
        ) // 2
    else:
        assert painted_rect.height == min(3, native_rect.height)
        assert painted_rect.y == native_rect.y + (
            native_rect.height - painted_rect.height
        ) // 2
    assert painted_colour == wx.SystemSettings.GetColour(system_colour)


def test_unsplit_splitter_has_no_sash(splitter_frame) -> None:
    frame, _app = splitter_frame
    splitter = HighlightedSplitterWindow(frame)
    assert splitter.sash_rect().IsEmpty()


def test_press_on_sash_grabs_and_release_clears(splitter_frame) -> None:
    frame, _app = splitter_frame
    splitter = make_split(frame, wx.SPLIT_VERTICAL)

    splitter._on_left_down(event_at(*sash_point(splitter)))
    assert splitter.grabbed and splitter.hovered

    splitter._on_left_up(event_at(*sash_point(splitter)))
    assert not splitter.grabbed
    assert splitter.hovered


def test_press_off_sash_does_not_grab(splitter_frame) -> None:
    frame, _app = splitter_frame
    splitter = make_split(frame, wx.SPLIT_VERTICAL)

    splitter._on_left_down(event_at(5, 5))
    assert not splitter.grabbed
    assert not splitter.hovered


def test_hover_timer_clears_highlight_when_pointer_leaves_sash(
    splitter_frame, monkeypatch: pytest.MonkeyPatch
) -> None:
    frame, _app = splitter_frame
    splitter = make_split(frame, wx.SPLIT_VERTICAL)

    splitter._on_motion(event_at(*sash_point(splitter)))
    assert splitter.hovered
    assert splitter._hover_timer.IsRunning()

    monkeypatch.setattr(splitter, "_pointer_on_sash", lambda: False)
    splitter._on_hover_check(None)
    assert not splitter.hovered
    assert not splitter._hover_timer.IsRunning()


def test_grab_stops_hover_timer_and_destroy_stops_it(splitter_frame) -> None:
    frame, _app = splitter_frame
    splitter = make_split(frame, wx.SPLIT_VERTICAL)

    splitter._on_motion(event_at(*sash_point(splitter)))
    assert splitter._hover_timer.IsRunning()

    splitter._on_left_down(event_at(*sash_point(splitter)))
    assert not splitter._hover_timer.IsRunning()

    splitter._on_left_up(event_at(*sash_point(splitter)))
    assert splitter._hover_timer.IsRunning()

    splitter._on_destroy(SimpleNamespace(Skip=lambda: None))
    assert not splitter._hover_timer.IsRunning()
