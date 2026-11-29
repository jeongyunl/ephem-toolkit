"""wx.SplitterWindow subclass that paints its sash in the highlight colour on hover or grab."""

from __future__ import annotations

import wx


SASH_PAINT_WIDTH = 3


class HighlightedSplitterWindow(wx.SplitterWindow):
    """Splitter whose sash is painted in the system highlight colour while hovered or dragged.

    The highlight is painted over the sash rectangle in this window's paint handler. Mouse
    handling stays with the native splitter, so sash dragging is unchanged.
    """

    def __init__(
        self,
        parent: wx.Window,
        win_id: int = wx.ID_ANY,
        *,
        style: int = wx.SP_LIVE_UPDATE | wx.SP_3DSASH,
    ) -> None:
        super().__init__(parent, win_id, style=style)
        self.hovered = False
        self.grabbed = False
        # Child panes receive the pointer, so the splitter gets no leave events once the
        # pointer moves off the sash; a short timer polls the pointer while hovered.
        self._hover_timer: wx.Timer | None = None
        self.Bind(wx.EVT_TIMER, self._on_hover_check)
        self.Bind(wx.EVT_PAINT, self._on_paint)
        self.Bind(wx.EVT_MOTION, self._on_motion)
        self.Bind(wx.EVT_LEAVE_WINDOW, self._on_leave)
        self.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)
        self.Bind(wx.EVT_LEFT_UP, self._on_left_up)
        self.Bind(wx.EVT_MOUSE_CAPTURE_LOST, self._on_capture_lost)
        self.Bind(wx.EVT_SPLITTER_SASH_POS_CHANGING, self._on_sash_moving)
        self.Bind(wx.EVT_SPLITTER_SASH_POS_CHANGED, self._on_sash_moving)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def sash_rect(self) -> wx.Rect:
        """Return the sash rectangle in client coordinates, or an empty rect when unsplit."""
        if not self.IsSplit() or self.IsSashInvisible():
            return wx.Rect()
        client = self.GetClientSize()
        position = self.GetSashPosition()
        size = self.GetSashSize()
        if self.GetSplitMode() == wx.SPLIT_VERTICAL:
            return wx.Rect(position, 0, size, client.height)
        return wx.Rect(0, position, client.width, size)

    def _pointer_on_sash(self) -> bool:
        rect = self.sash_rect()
        if rect.IsEmpty():
            return False
        screen_rect = wx.Rect(self.ClientToScreen(rect.GetPosition()), rect.GetSize())
        return screen_rect.Contains(wx.GetMousePosition())

    def _set_state(self, hovered: bool | None = None, grabbed: bool | None = None) -> None:
        new_hovered = self.hovered if hovered is None else hovered
        new_grabbed = self.grabbed if grabbed is None else grabbed
        if (new_hovered, new_grabbed) == (self.hovered, self.grabbed):
            return
        self.hovered = new_hovered
        self.grabbed = new_grabbed
        self.Refresh()
        if self.hovered and not self.grabbed:
            if self._hover_timer is None:
                self._hover_timer = wx.Timer(self)
            self._hover_timer.Start(50)
        elif self._hover_timer is not None:
            self._hover_timer.Stop()

    def _on_hover_check(self, event: wx.TimerEvent) -> None:
        if not self._pointer_on_sash():
            self._set_state(hovered=False)

    def _on_paint(self, event: wx.PaintEvent) -> None:
        rect = self.sash_rect()
        if rect.IsEmpty():
            event.Skip()
            return
        dc = wx.PaintDC(self)
        dc.SetPen(wx.TRANSPARENT_PEN)
        dc.SetBrush(wx.Brush(self.GetBackgroundColour()))
        dc.DrawRectangle(rect)
        if self.GetSplitMode() == wx.SPLIT_VERTICAL:
            width = min(SASH_PAINT_WIDTH, rect.width)
            sash_rect = wx.Rect(
                rect.x + (rect.width - width) // 2, rect.y, width, rect.height
            )
        else:
            height = min(SASH_PAINT_WIDTH, rect.height)
            sash_rect = wx.Rect(
                rect.x, rect.y + (rect.height - height) // 2, rect.width, height
            )
        colour = (
            wx.SystemSettings.GetColour(wx.SYS_COLOUR_HIGHLIGHT)
            if self.hovered or self.grabbed
            else wx.SystemSettings.GetColour(wx.SYS_COLOUR_3DLIGHT)
        )
        dc.SetBrush(wx.Brush(colour))
        dc.DrawRectangle(sash_rect)

    def _on_motion(self, event: wx.MouseEvent) -> None:
        if not self.grabbed:
            self._set_state(hovered=self.sash_rect().Contains(event.GetPosition()))
        event.Skip()

    def _on_leave(self, event: wx.MouseEvent) -> None:
        if not self.grabbed:
            self._set_state(hovered=False)
        event.Skip()

    def _on_left_down(self, event: wx.MouseEvent) -> None:
        if self.sash_rect().Contains(event.GetPosition()):
            self._set_state(hovered=True, grabbed=True)
        event.Skip()

    def _on_left_up(self, event: wx.MouseEvent) -> None:
        self._set_state(
            hovered=self.sash_rect().Contains(event.GetPosition()), grabbed=False
        )
        event.Skip()

    def _on_capture_lost(self, event: wx.MouseCaptureLostEvent) -> None:
        self._set_state(hovered=False, grabbed=False)
        event.Skip()

    def _on_sash_moving(self, event: wx.SplitterEvent) -> None:
        # The sash moves after this event, so repaint to keep the highlight on it.
        self.Refresh()
        event.Skip()

    def _on_destroy(self, event: wx.WindowDestroyEvent) -> None:
        if self._hover_timer is not None:
            self._hover_timer.Stop()
        event.Skip()
