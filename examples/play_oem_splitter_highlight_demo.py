"""Show the highlighted sash on a nested ``HighlightedSplitterWindow`` layout.

Run with ``.venv/bin/python examples/play_oem_splitter_highlight_demo.py`` (or
``PYTHONPATH=src`` from a checkout). Hover over a sash to see it fill with the
system highlight colour, then drag it: the highlight stays while dragging and
clears on release or when the pointer leaves the sash.
"""

from __future__ import annotations

import argparse

import wx

from ephem_toolkit.core.app_utils import activate_application
from ephem_toolkit.play_oem.widgets import HighlightedSplitterWindow


def _pane(parent: wx.Window, label: str) -> wx.Panel:
    panel = wx.Panel(parent)
    panel.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW))
    text = wx.StaticText(panel, wx.ID_ANY, label)
    sizer = wx.BoxSizer(wx.VERTICAL)
    sizer.Add(text, 0, wx.ALL, 12)
    panel.SetSizer(sizer)
    return panel


class SplitterHighlightDemo(wx.Frame):
    """Outer vertical split with a nested horizontal split on the right."""

    def __init__(self) -> None:
        super().__init__(None, title="Splitter highlight demo", size=(900, 600))
        self.main_splitter = HighlightedSplitterWindow(self)
        self.right_splitter = HighlightedSplitterWindow(self.main_splitter)
        left = _pane(self.main_splitter, "Left pane\n(outer sash)")
        top = _pane(self.right_splitter, "Top pane\n(inner sash)")
        bottom = _pane(self.right_splitter, "Bottom pane")
        self.main_splitter.SetMinimumPaneSize(80)
        self.right_splitter.SetMinimumPaneSize(80)
        self.main_splitter.SplitVertically(left, self.right_splitter, 300)
        self.right_splitter.SplitHorizontally(top, bottom, 250)
        self.Centre()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    app = wx.App(False)
    window = SplitterHighlightDemo()
    app.SetTopWindow(window)
    window.Show()
    window.Raise()
    window.SetFocus()
    activate_application()
    app.MainLoop()
