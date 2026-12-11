"""Astropy implementation of UTC/TDB conversions."""

import math
from datetime import datetime, timezone

from astropy.time import Time, TimeDelta

from ...consts import J2000_JULIAN_DAY
from ._iers import offline_iers


def posix_to_tdb_s(posix_s: float) -> float:
    if not math.isfinite(posix_s):
        raise ValueError("POSIX timestamp must be finite")
    return datetime_to_tdb_s(datetime.fromtimestamp(posix_s, tz=timezone.utc))


def datetime_to_tdb_s(value: datetime) -> float:
    if not isinstance(value, datetime):
        raise TypeError("TDB conversion requires a datetime")
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    with offline_iers():
        instant = Time(value, format="datetime", scale="utc")
        origin = Time(J2000_JULIAN_DAY, format="jd", scale="tdb")
        return float((instant.tdb - origin).to_value("sec"))


def tdb_s_to_datetime(tdb_s: float) -> datetime:
    if not math.isfinite(tdb_s):
        raise ValueError("TDB epoch must be finite")
    with offline_iers():
        origin = Time(J2000_JULIAN_DAY, format="jd", scale="tdb")
        utc = (origin + TimeDelta(tdb_s, format="sec")).utc
        return utc.to_datetime(
            timezone=timezone.utc
        )
