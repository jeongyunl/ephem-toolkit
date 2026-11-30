"""Reusable custom controls for the play-oem interface."""

from ..time_series_plot_controller import (
    TimeSeriesPlotController,
    TimeSeriesPlotElement,
)
from .floating_matplotlib_legend import FloatingMatplotlibLegend
from .floating_panel import FloatingPanel, PanelCorner, PanelInteraction
from .highlighted_splitter import HighlightedSplitterWindow
from .matplotlib_panel import MatplotlibWxAggPanel, TimeSeriesMatplotlibWxAggPanel
from .playback_time_scrubber import (
    DEFAULT_CHEVRON_HEIGHT,
    DEFAULT_CHEVRON_WIDTH,
    ChevronButton,
    PlaybackTimeScrubber,
    PlaybackTimeScrubberWidget,
    TimeTickRail,
)
from .playback_time_slider import PlaybackTimeSlider
from .themed_toggle_button import ThemedToggleButton
from .time_slider import TimeSlider
from .track_slider import TrackSlider

__all__ = [
    "ChevronButton",
    "DEFAULT_CHEVRON_HEIGHT",
    "DEFAULT_CHEVRON_WIDTH",
    "ThemedToggleButton",
    "PlaybackTimeScrubber",
    "PlaybackTimeScrubberWidget",
    "PlaybackTimeSlider",
    "TrackSlider",
    "TimeSlider",
    "TimeTickRail",
    "FloatingPanel",
    "FloatingMatplotlibLegend",
    "PanelCorner",
    "PanelInteraction",
    "HighlightedSplitterWindow",
    "MatplotlibWxAggPanel",
    "TimeSeriesMatplotlibWxAggPanel",
    "TimeSeriesPlotController",
    "TimeSeriesPlotElement",
]
