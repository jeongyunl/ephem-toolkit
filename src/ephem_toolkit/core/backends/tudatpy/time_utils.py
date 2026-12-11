"""TudatPy implementation of UTC/TDB conversions."""

import math
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from tudatpy.astro import time_representation

_UTC_J2000 = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)


@lru_cache(maxsize=1)
def _time_converter():
    return time_representation.default_time_scale_converter()


def posix_to_tdb_s(posix_s: float) -> float:
    if not math.isfinite(posix_s):
        raise ValueError("POSIX timestamp must be finite")
    return _time_converter().convert_time(
        input_value=posix_s - _UTC_J2000.timestamp(),
        input_scale=time_representation.TimeScales.utc_scale,
        output_scale=time_representation.TimeScales.tdb_scale,
    )


def datetime_to_tdb_s(value: datetime) -> float:
    if not isinstance(value, datetime):
        raise TypeError("TDB conversion requires a datetime")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return _time_converter().convert_time(
        input_value=(value - _UTC_J2000).total_seconds(),
        input_scale=time_representation.TimeScales.utc_scale,
        output_scale=time_representation.TimeScales.tdb_scale,
    )


def tdb_s_to_datetime(tdb_s: float) -> datetime:
    if not math.isfinite(tdb_s):
        raise ValueError("TDB epoch must be finite")
    seconds = _time_converter().convert_time(
        input_value=tdb_s,
        input_scale=time_representation.TimeScales.tdb_scale,
        output_scale=time_representation.TimeScales.utc_scale,
    )
    return _UTC_J2000 + timedelta(seconds=seconds)
