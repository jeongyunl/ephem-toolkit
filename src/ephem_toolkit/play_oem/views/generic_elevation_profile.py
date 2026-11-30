"""Provider-backed Elevation Profile view using the generic time-series view."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

import numpy as np
import wx
from matplotlib.figure import Figure

from ..display_time import UTC_DISPLAY
from ..ground_stations import GroundStation
from ..station_analysis import (
    StationAnalysisContext,
    StationAnalysisSelection,
)
from ..time_range import ResolvedTimeRange
from ..time_unit import TimeUnit
from ..widgets import PanelCorner
from .generic_time_series import (
    GenericTimeSeriesView,
    TimeSeriesAxisSpec,
    TimeSeriesLine,
    TimeSeriesSnapshot,
)


def _profile_samples_in_range(
    times: np.ndarray,
    elevations: np.ndarray,
    start_s: float,
    end_s: float,
    minimum_elevation_deg: float,
    *,
    mask_below_minimum: bool,
) -> tuple[np.ndarray, np.ndarray]:
    first = max(0, int(np.searchsorted(times, start_s, side="left")) - 1)
    stop = min(
        len(times),
        int(np.searchsorted(times, end_s, side="right")) + 1,
    )
    sample_times = times[first:stop]
    sample_elevations = elevations[first:stop]
    in_range = (sample_times >= start_s) & (sample_times <= end_s)
    result_times = sample_times[in_range]
    result_elevations = sample_elevations[in_range]
    if not mask_below_minimum:
        return result_times, result_elevations

    result_elevations = np.where(
        result_elevations >= minimum_elevation_deg,
        result_elevations,
        np.nan,
    )
    if sample_times.size < 2:
        return result_times, result_elevations

    previous_elevations = sample_elevations[:-1]
    current_elevations = sample_elevations[1:]
    crosses_threshold = (
        np.isfinite(previous_elevations)
        & np.isfinite(current_elevations)
        & (
            (
                (previous_elevations < minimum_elevation_deg)
                & (current_elevations > minimum_elevation_deg)
            )
            | (
                (current_elevations < minimum_elevation_deg)
                & (previous_elevations > minimum_elevation_deg)
            )
        )
    )
    crossing_times = sample_times[:-1] + (
        (minimum_elevation_deg - previous_elevations)
        / (current_elevations - previous_elevations)
    ) * (sample_times[1:] - sample_times[:-1])
    crosses_threshold &= (crossing_times >= start_s) & (
        crossing_times <= end_s
    )
    crossing_times = crossing_times[crosses_threshold]

    combined_times = np.concatenate((result_times, crossing_times))
    combined_elevations = np.concatenate(
        (
            result_elevations,
            np.full(crossing_times.shape, minimum_elevation_deg, dtype=float),
        )
    )
    order = np.argsort(combined_times, kind="mergesort")
    return combined_times[order], combined_elevations[order]


if TYPE_CHECKING:
    from .data_view_base import StoreViewContext


class ElevationProfileDataProvider:
    """Retrieve elevation profiles and status from a StoreViewContext."""

    def __init__(
        self,
        stations: Sequence[GroundStation],
        *,
        on_station_manager: Callable[[], None] | None = None,
    ) -> None:
        self.context: StoreViewContext | None = None
        self._stations = tuple(stations)
        self._selected_station_id = (
            self._stations[0].station_id if self._stations else None
        )
        self.show_only_above_minimum_elevation = True
        self.on_station_manager = on_station_manager

    @property
    def selected_station(self) -> GroundStation | None:
        for station in self._stations:
            if station.station_id == self._selected_station_id:
                return station
        return self._stations[0] if self._stations else None

    def set_context(self, context: StoreViewContext) -> None:
        self.context = context

    def set_stations(self, stations: Sequence[GroundStation]) -> None:
        self._stations = tuple(stations)
        if not any(
            station.station_id == self._selected_station_id
            for station in self._stations
        ):
            self._selected_station_id = (
                self._stations[0].station_id if self._stations else None
            )

    def select_station(self, station_id: str | None) -> None:
        if any(station.station_id == station_id for station in self._stations):
            self._selected_station_id = station_id
        elif station_id is None:
            self._selected_station_id = None

    def set_show_only_above_minimum_elevation(self, enabled: bool) -> None:
        self.show_only_above_minimum_elevation = bool(enabled)

    def snapshot(
        self,
        start_s: float,
        end_s: float,
        coverage: tuple[float, float],
    ) -> TimeSeriesSnapshot:
        station = self.selected_station
        if station is None or self.context is None:
            return TimeSeriesSnapshot(
                axes=(
                    TimeSeriesAxisSpec(
                        "elevation",
                        "Elevation (degrees)",
                        y_limits=(0.0, 95.0),
                    ),
                ),
                lines=(),
                empty_message="No ground station selected",
            )

        query = self.context.station_access(
            station,
            minimum_elevation_deg=station.minimum_elevation_deg,
            wait=True,
        )
        lines: list[TimeSeriesLine] = []
        for profile_index, profile_view in enumerate(query.value.profiles):
            group = profile_view.group
            time_column = group.columns.index("t")
            elevation_column = group.columns.index("elevation_deg")
            times = np.asarray(group.values[:, time_column], dtype=float)
            elevations = np.asarray(
                group.values[:, elevation_column],
                dtype=float,
            )
            segment_times, segment_elevations = _profile_samples_in_range(
                times,
                elevations,
                start_s,
                end_s,
                station.minimum_elevation_deg,
                mask_below_minimum=self.show_only_above_minimum_elevation,
            )
            if not len(segment_times):
                continue
            lines.append(
                TimeSeriesLine(
                    f"{station.name} elevation",
                    segment_times,
                    segment_elevations,
                    axis_key="elevation",
                    color="C0",
                    linewidth=1.3,
                )
            )

        highlighted_intervals = []
        for interval in query.value.intervals:
            interval_start = max(start_s, coverage[0], interval.start_s)
            interval_end = min(end_s, coverage[1], interval.end_s)
            if interval_start < interval_end:
                highlighted_intervals.append((interval_start, interval_end))

        if lines:
            mask_left = max(start_s, coverage[0])
            mask_right = min(end_s, coverage[1])
            if mask_left <= mask_right:
                lines.append(
                    TimeSeriesLine(
                        f"{station.minimum_elevation_deg:.0f}° mask",
                        np.asarray([mask_left, mask_right], dtype=float),
                        np.asarray(
                            [
                                station.minimum_elevation_deg,
                                station.minimum_elevation_deg,
                            ],
                            dtype=float,
                        ),
                        axis_key="elevation",
                        color="#c74343",
                        linestyle="--",
                        linewidth=1.0,
                    )
                )

        status = self.status(coverage[0])
        return TimeSeriesSnapshot(
            axes=(
                TimeSeriesAxisSpec(
                    "elevation",
                    "Elevation (degrees)",
                    title=f"{station.name} Elevation Profile",
                    y_limits=(0.0, 95.0),
                ),
            ),
            lines=tuple(lines),
            status=status,
            empty_message="No elevation samples in plot range",
            highlighted_intervals_s=tuple(highlighted_intervals),
        )

    def status(self, time_s: float) -> str:
        station = self.selected_station
        if station is None:
            return "No ground stations are configured."
        if self.context is None:
            return "Load an Earth-centered OEM to view elevation."
        metrics = self.context.station_metrics_at(station, time_s)
        if metrics is None:
            return (
                f"{station.name} · Current OEM state unavailable "
                "(outside coverage or in a segment gap)."
            )
        return f"{station.name} · Elevation {metrics.elevation_deg:.1f}°"

    def close(self) -> None:
        self.context = None


class GenericElevationProfileView(GenericTimeSeriesView):
    """App-compatible Elevation Profile backed by GenericTimeSeriesView."""

    name = "generic-elevation-profile"
    label = "Generic Elevation Profile"
    group = "access-overview"

    def __init__(
        self,
        parent: wx.Window,
        cursor,
        stations: Sequence[GroundStation],
        time_unit: TimeUnit,
        *,
        oem_loaded: bool,
        on_station_manager: Callable[[], None],
        on_seek: Callable[[float], None] | None = None,
        selection_context: StationAnalysisContext | None = None,
        initial_range: ResolvedTimeRange | None = None,
        display_time_zone: str = UTC_DISPLAY,
    ) -> None:
        provider = ElevationProfileDataProvider(
            stations,
            on_station_manager=on_station_manager,
        )
        if selection_context is not None:
            selected_id = selection_context.selection.station_id
            if selected_id is not None:
                provider.select_station(selected_id)
        super().__init__(
            parent,
            provider=provider,
            time_unit=time_unit,
            start_time_s=float(cursor.t_start),
            coverage=(float(cursor.t_start), float(cursor.t_end)),
            on_seek=on_seek,
            display_time_zone=display_time_zone,
            name=self.label,
            status_name=f"{self.label} status",
        )
        self._provider = provider
        self._oem_loaded = oem_loaded
        self._on_station_manager = on_station_manager
        self._selection_context = selection_context
        self._selection_unsubscribe: Callable[[], None] | None = None
        self._station_choice: wx.Choice | None = None
        self._mask_filter_control: wx.CheckBox | None = None
        self._settings_panel = None

    def build_from_store(self, context: StoreViewContext) -> Figure | wx.Window:
        content = super().build_from_store(context)
        if isinstance(content, wx.Window):
            self._create_station_controls(content)
        if self._selection_context is not None:
            self._selection_unsubscribe = self._selection_context.subscribe(
                self._on_station_selection
            )
        return content

    def update_from_store(self, context: StoreViewContext) -> None:
        super().update_from_store(context)
        self._refresh_station_choice()

    def set_stations(self, stations: Sequence[GroundStation]) -> None:
        super().set_stations(stations)
        self._refresh_station_choice()

    def _on_station_selection(
        self,
        selection: StationAnalysisSelection,
    ) -> None:
        self._provider.select_station(selection.station_id)
        self._refresh_station_choice()
        self.refresh()

    def _create_station_controls(self, panel: wx.Window) -> None:
        settings = self._create_time_series_floating_panel(
            panel,
            name=f"{self.label} settings",
            handle_label="≡",
            corner=PanelCorner.TOP_RIGHT,
        )
        self._settings_panel = settings
        controls = settings.GetContentWindow()
        station_label = wx.StaticText(controls, wx.ID_ANY, "Station")
        self._station_choice = wx.Choice(controls, wx.ID_ANY)
        self._station_choice.SetName(f"{self.label} station")
        self._station_choice.Bind(wx.EVT_CHOICE, self._on_station_choice)
        manage = wx.Button(
            controls,
            wx.ID_ANY,
            "Manage Ground Stations",
        )
        manage.Bind(wx.EVT_BUTTON, lambda _event: self._on_station_manager())
        mask = wx.CheckBox(
            controls,
            wx.ID_ANY,
            "Show only above minimum elevation",
        )
        mask.SetName(f"{self.label} above-mask filter")
        mask.SetValue(self._provider.show_only_above_minimum_elevation)
        mask.Bind(wx.EVT_CHECKBOX, self._on_mask_filter_toggled)
        self._mask_filter_control = mask
        self._compact_time_series_controls((self._station_choice, manage))
        content = wx.BoxSizer(wx.HORIZONTAL)
        content.Add(station_label, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 4)
        content.Add(self._station_choice, 1, wx.EXPAND | wx.RIGHT, 8)
        content.Add(manage, 0)
        content.Add(mask, 0, wx.ALIGN_CENTER_VERTICAL)
        settings.SetContentSizer(content)
        self._refresh_station_choice()

    def _refresh_station_choice(self) -> None:
        if self._station_choice is None:
            return
        self._station_choice.Clear()
        selected = wx.NOT_FOUND
        for index, station in enumerate(self._provider._stations):
            self._station_choice.Append(station.name)
            if station.station_id == self._provider._selected_station_id:
                selected = index
        self._station_choice.SetSelection(selected)

    def _on_station_choice(self, _event: wx.CommandEvent) -> None:
        if self._station_choice is None:
            return
        index = self._station_choice.GetSelection()
        station = (
            self._provider._stations[index]
            if 0 <= index < len(self._provider._stations)
            else None
        )
        station_id = station.station_id if station is not None else None
        self._provider.select_station(station_id)
        if self._selection_context is not None:
            self._selection_context.select_station(station_id)
        self.refresh()

    def _on_mask_filter_toggled(self, _event: wx.CommandEvent) -> None:
        if self._mask_filter_control is None:
            return
        self._provider.set_show_only_above_minimum_elevation(
            self._mask_filter_control.GetValue()
        )
        self.refresh()

    def close(self) -> None:
        if self._selection_unsubscribe is not None:
            self._selection_unsubscribe()
            self._selection_unsubscribe = None
        self._settings_panel = None
        super().close()
