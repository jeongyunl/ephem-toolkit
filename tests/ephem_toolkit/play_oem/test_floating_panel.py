"""Reusable floating panel checks."""

from __future__ import annotations

import gc
import os
from collections.abc import Iterator
from typing import Any, cast

import pytest

from ephem_toolkit.play_oem.widgets import PanelCorner, PanelInteraction


def test_floating_panel_restores_scroll_after_restoring_focus() -> None:
    from ephem_toolkit.play_oem.widgets.floating_panel import FloatingPanel

    class Scroller:
        position = (0, 0)

        def Scroll(self, x: int, y: int) -> None:
            self.position = (x, y)

    class FocusTarget:
        def __init__(self, scroller: Scroller) -> None:
            self.scroller = scroller
            self.focused = False

        def IsBeingDeleted(self) -> bool:
            return False

        def SetFocus(self) -> None:
            self.focused = True
            self.scroller.position = (0, 80)

    scroller = Scroller()
    focus_target = FocusTarget(scroller)

    FloatingPanel._restore_focus(
        cast(Any, focus_target),
        cast(Any, ((scroller, (0, 0)),)),
    )

    assert focus_target.focused
    assert scroller.position == (0, 0)


@pytest.fixture(scope="module")
def wx_app() -> Iterator[Any]:
    import wx

    if not wx.App.IsDisplayAvailable():
        pytest.skip("wx cannot connect to the available X display")
    app = wx.App.Get() or wx.App(False)
    yield app
    gc.collect()


@pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="requires an X display (use xvfb-run)"
)
def test_floating_panel_collapses_expands_and_stays_in_bounds(
    wx_app: Any,
) -> None:
    import wx

    from ephem_toolkit.play_oem.widgets import FloatingPanel

    frame = wx.Frame(None, size=(800, 500))
    host = wx.Panel(frame)
    frame.SetSizer(wx.BoxSizer(wx.VERTICAL))
    frame.GetSizer().Add(host, 1, wx.EXPAND)
    panel = FloatingPanel(host, name="Test panel")
    handle_label = panel.FindWindowByName("Test panel handle label")
    assert handle_label is not None
    assert handle_label.GetLabel() == "≡"
    sizer = wx.BoxSizer(wx.VERTICAL)
    sizer.Add(wx.StaticText(panel.GetContentWindow(), label="Projection"), 0)
    choice = wx.Choice(panel.GetContentWindow(), choices=["A", "B"])
    sizer.Add(choice, 0)
    panel.SetContentSizer(sizer)
    frame.Show()
    wx_app.Yield()
    host.SetFocus()
    wx_app.Yield()

    assert not panel.IsExpanded()
    assert panel.GetHandleSize().width == host.FromDIP(24)
    handle_rect = panel.GetCollapsedScreenRect()
    host_screen_rect = host.GetScreenRect()
    assert handle_rect.width == host.FromDIP(24)
    assert handle_rect.top == host_screen_rect.top
    assert handle_rect.right == host_screen_rect.right
    assert (
        panel._handle.GetBackgroundColour()
        == wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWFRAME)
    )

    content = panel.GetContentWindow()
    panel.Expand()
    assert panel.IsExpanded()
    wx_app.Yield()
    assert wx.Window.FindFocus() == content
    panel.Collapse()
    assert not panel.IsExpanded()
    wx_app.Yield()
    assert wx.Window.FindFocus() == host
    assert panel._handle.AcceptsFocus()
    bounds = panel.GetExpandedBounds()
    expanded_screen_rect = panel.GetExpandedScreenRect()
    assert expanded_screen_rect.right == host_screen_rect.right
    assert expanded_screen_rect.top == host_screen_rect.top
    assert content.GetBackgroundColour() == wx.SystemSettings.GetColour(
        wx.SYS_COLOUR_WINDOW
    )
    assert not content.GetWindowStyleFlag() & wx.BORDER_SIMPLE
    assert (
        panel._popup.GetBackgroundColour()
        == wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWFRAME)
    )
    assert content.GetWindowStyleFlag() & wx.HSCROLL
    assert content.GetWindowStyleFlag() & wx.VSCROLL
    virtual_height = content.GetVirtualSize().height
    assert virtual_height >= content.GetSizer().CalcMin().height
    assert bounds.GetTop() >= host.FromDIP(8)
    screen_width = wx.Display().GetClientArea().width
    assert bounds.GetRight() <= screen_width
    expanded_screen = panel.GetExpandedScreenRect()
    frame_screen = frame.GetScreenRect()
    assert expanded_screen.left >= frame_screen.left
    assert expanded_screen.right <= frame_screen.right
    assert content.GetVirtualSize().width == content.GetClientSize().width
    assert content.GetVirtualSize().height == content.GetClientSize().height
    assert bounds.GetBottom() <= host.GetClientSize().height - host.FromDIP(8)

    frame.SetSize((280, 300))
    wx_app.Yield()
    bounds = panel.GetExpandedBounds()
    assert bounds.width <= wx.Display().GetClientArea().width

    frame_origin = frame.GetPosition()
    frame.Move(wx.Point(frame_origin.x + 40, frame_origin.y + 30))
    wx_app.Yield()
    wx_app.Yield()
    moved_host_rect = host.GetScreenRect()
    moved_expanded_rect = panel.GetExpandedScreenRect()
    assert moved_expanded_rect.right == moved_host_rect.right
    assert moved_expanded_rect.top == moved_host_rect.top

    panel.ScheduleCollapse(delay_ms=1)
    wx_app.Yield()
    wx_app.GetTopWindow()
    assert panel.Close()
    assert panel.Close()
    panel.RefreshLayout()
    panel.Expand()
    panel.Collapse()
    wx_app.Yield()
    frame.Destroy()
    wx_app.Yield()


@pytest.mark.parametrize(
    ("corner", "at_left", "at_top"),
    [
        (PanelCorner.TOP_LEFT, True, True),
        (PanelCorner.TOP_RIGHT, False, True),
        (PanelCorner.BOTTOM_LEFT, True, False),
        (PanelCorner.BOTTOM_RIGHT, False, False),
    ],
)
@pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="requires an X display (use xvfb-run)"
)
def test_floating_panel_can_anchor_to_each_parent_corner(
    wx_app: Any,
    corner: PanelCorner,
    at_left: bool,
    at_top: bool,
) -> None:
    import wx

    from ephem_toolkit.play_oem.widgets import FloatingPanel

    frame = wx.Frame(None, size=(800, 500))
    host = wx.Panel(frame)
    frame.SetSizer(wx.BoxSizer(wx.VERTICAL))
    frame.GetSizer().Add(host, 1, wx.EXPAND)
    panel = FloatingPanel(host, corner=corner)
    frame.Show()
    wx_app.Yield()

    host_rect = host.GetScreenRect()
    handle_rect = panel.GetCollapsedScreenRect()
    expected_left = (
        host_rect.left
        if at_left
        else host_rect.right - host.FromDIP(24)
    )
    expected_top = (
        host_rect.top
        if at_top
        else host_rect.bottom - host.FromDIP(24)
    )
    assert handle_rect.left == expected_left
    assert handle_rect.top == expected_top

    panel.Expand()
    wx_app.Yield()
    expanded_rect = panel.GetExpandedScreenRect()
    if at_left:
        assert expanded_rect.left == host_rect.left
    else:
        assert expanded_rect.right == host_rect.right
    if at_top:
        assert expanded_rect.top == host_rect.top
    else:
        assert expanded_rect.bottom == host_rect.bottom

    assert panel.Close()
    frame.Destroy()
    wx_app.Yield()


@pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="requires an X display (use xvfb-run)"
)
def test_floating_panel_follows_host_when_scrolled_parent_moves(
    wx_app: Any,
) -> None:
    import wx

    from ephem_toolkit.play_oem.widgets import (
        FloatingPanel,
        PanelCorner,
        PanelInteraction,
    )

    frame = wx.Frame(None, size=(500, 300))
    stack_scroller = wx.ScrolledWindow(frame, wx.ID_ANY, style=wx.VSCROLL)
    stack_scroller.SetScrollRate(0, 10)
    frame.SetSizer(wx.BoxSizer(wx.VERTICAL))
    frame.GetSizer().Add(stack_scroller, 1, wx.EXPAND)
    graph_host = wx.Panel(stack_scroller)
    graph_host.SetMinSize(wx.Size(280, 400))
    stack_scroller.SetSizer(wx.BoxSizer(wx.VERTICAL))
    stack_scroller.GetSizer().Add(graph_host, 0, wx.EXPAND)
    stack_scroller.FitInside()

    view_scroller = wx.ScrolledWindow(graph_host, wx.ID_ANY, style=wx.VSCROLL)
    view_scroller.SetScrollRate(0, 10)
    graph_host.SetSizer(wx.BoxSizer(wx.VERTICAL))
    graph_host.GetSizer().Add(view_scroller, 1, wx.EXPAND)
    host = wx.Panel(view_scroller)
    host.SetMinSize(wx.Size(280, 400))
    view_scroller.SetSizer(wx.BoxSizer(wx.VERTICAL))
    view_scroller.GetSizer().Add(host, 1, wx.EXPAND)
    view_scroller.FitInside()

    panel = FloatingPanel(
        host,
        name="Ground Track coordinates",
        corner=PanelCorner.TOP_LEFT,
        interaction=PanelInteraction.CLICK,
        initially_expanded=True,
    )
    content = wx.BoxSizer(wx.VERTICAL)
    content.Add(wx.StaticText(panel.GetContentWindow(), label="Readout"))
    panel.SetContentSizer(content)
    frame.Show()
    wx_app.Yield()

    assert panel.IsExpanded()
    assert panel._popup.GetParent() is host
    assert isinstance(panel._popup, wx.Panel)
    assert not isinstance(panel._popup, wx.Frame)
    wx_app.Yield()
    initial_host_rect = host.GetScreenRect()

    stack_scroller.Scroll(0, 1)
    for _ in range(20):
        wx.MilliSleep(10)
        wx_app.Yield()
    scrolled_host_rect = host.GetScreenRect()
    scrolled_popup_rect = panel.GetExpandedScreenRect()

    assert scrolled_host_rect.top < initial_host_rect.top
    assert scrolled_popup_rect.left == scrolled_host_rect.left
    assert scrolled_popup_rect.top == scrolled_host_rect.top
    assert panel.IsExpanded()

    view_scroller.Scroll(0, 1)
    for _ in range(20):
        wx.MilliSleep(10)
        wx_app.Yield()
    inner_scrolled_host_rect = host.GetScreenRect()
    inner_scrolled_popup_rect = panel.GetExpandedScreenRect()

    assert inner_scrolled_popup_rect.left == inner_scrolled_host_rect.left
    assert inner_scrolled_popup_rect.top == inner_scrolled_host_rect.top

    panel.Close()
    frame.Destroy()
    wx_app.Yield()


@pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="requires an X display (use xvfb-run)"
)
def test_floating_panel_collapse_preserves_host_scroll_position(
    wx_app: Any,
) -> None:
    import wx

    from ephem_toolkit.play_oem.widgets import FloatingPanel

    frame = wx.Frame(None, size=(500, 300))
    scroller = wx.ScrolledWindow(frame, wx.ID_ANY, style=wx.VSCROLL)
    scroller.SetScrollRate(0, 10)
    frame.SetSizer(wx.BoxSizer(wx.VERTICAL))
    frame.GetSizer().Add(scroller, 1, wx.EXPAND)
    host = wx.Panel(scroller)
    host.SetMinSize(wx.Size(400, 800))
    scroller.SetSizer(wx.BoxSizer(wx.VERTICAL))
    scroller.GetSizer().Add(host, 0, wx.EXPAND)
    scroller.FitInside()

    focused_control = wx.TextCtrl(host)
    focused_control.SetPosition(wx.Point(0, 740))
    focused_control.SetSize(wx.Size(180, 28))
    panel = FloatingPanel(host)
    frame.Show()
    wx_app.Yield()

    scroll_limit = max(
        0,
        scroller.GetScrollRange(wx.VERTICAL)
        - scroller.GetScrollThumb(wx.VERTICAL),
    )
    scroller.Scroll(0, scroll_limit)
    focused_control.SetFocus()
    wx_app.Yield()
    scroller.Scroll(0, 0)
    wx_app.Yield()
    assert scroller.GetViewStart()[1] == 0

    panel.Expand()
    wx_app.Yield()

    class Event:
        @staticmethod
        def Skip() -> None:
            pass

    panel._on_leave(cast(Any, Event()))
    panel.ScheduleCollapse(delay_ms=1)
    for _ in range(10):
        wx.MilliSleep(10)
        wx_app.Yield()

    assert not panel.IsExpanded()
    assert scroller.GetViewStart()[1] == 0

    panel.Close()
    frame.Destroy()
    wx_app.Yield()


@pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="requires an X display (use xvfb-run)"
)
def test_floating_panel_can_start_expanded(wx_app: Any) -> None:
    import wx

    from ephem_toolkit.play_oem.widgets import FloatingPanel

    frame = wx.Frame(None, size=(500, 300))
    host = wx.Panel(frame)
    frame.SetSizer(wx.BoxSizer(wx.VERTICAL))
    frame.GetSizer().Add(host, 1, wx.EXPAND)
    panel = FloatingPanel(host, initially_expanded=True)
    content = wx.BoxSizer(wx.VERTICAL)
    content.Add(wx.StaticText(panel.GetContentWindow(), label="Readout"))
    panel.SetContentSizer(content)
    frame.Show()
    wx_app.Yield()

    assert panel.IsExpanded()

    panel.Close()
    frame.Destroy()
    wx_app.Yield()


@pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="requires an X display (use xvfb-run)"
)
@pytest.mark.parametrize("corner", list(PanelCorner))
def test_floating_panel_click_control_stays_open_and_follows_corner(
    wx_app: Any,
    corner: PanelCorner,
) -> None:
    import wx

    from ephem_toolkit.play_oem.widgets import FloatingPanel

    frame = wx.Frame(None, size=(500, 300))
    host = wx.Panel(frame)
    frame.SetSizer(wx.BoxSizer(wx.VERTICAL))
    frame.GetSizer().Add(host, 1, wx.EXPAND)
    panel = FloatingPanel(
        host,
        corner=corner,
        interaction=PanelInteraction.CLICK,
    )
    readout = wx.StaticText(panel.GetContentWindow(), label="Lat: —  ·  Long: —")
    row_height = readout.GetBestSize().height
    content_sizer = wx.BoxSizer(wx.VERTICAL)
    content_sizer.Add(readout, 0, wx.EXPAND)
    panel.SetContentSizer(content_sizer)
    frame.Show()
    wx_app.Yield()

    class Event:
        @staticmethod
        def Skip() -> None:
            pass

    panel._on_handle_click(cast(Any, Event()))
    wx_app.Yield()
    assert panel.IsExpanded()
    assert panel._collapse_control is not None
    assert panel._collapse_control.GetLabel() == "≡"
    assert panel._collapse_control.GetMinSize().height == row_height
    assert panel._collapse_control.GetMaxSize().height == row_height
    assert panel._content_sizer is not None
    body_sizer = panel._content_sizer.GetItem(0).GetSizer()
    assert body_sizer is not None
    assert body_sizer.GetOrientation() == wx.HORIZONTAL
    control_index = 0 if corner.value.endswith("left") else 1
    control_item = body_sizer.GetItem(control_index)
    assert control_item.GetWindow() == panel._collapse_control
    expected_alignment = (
        wx.ALIGN_TOP if corner.value.startswith("top") else wx.ALIGN_BOTTOM
    )
    assert control_item.GetFlag() & expected_alignment
    panel._on_collapse_control_click(cast(Any, Event()))
    wx_app.Yield()
    assert not panel.IsExpanded()

    panel.Close()
    frame.Destroy()
    wx_app.Yield()
