"""Compatibility import for the provider-backed Range Profile view."""

from .range_profile import RangeProfileView

GroundStationAnalysisView = RangeProfileView

__all__ = ["GroundStationAnalysisView"]
