"""Astropy implementation of UTC/TDB conversions."""

from datetime import datetime, timezone

from astropy.time import Time, TimeDelta

from ...consts import J2000_JULIAN_DAY
from ._iers import offline_iers


def posix_to_tdb_s(posix_s: float) -> float:
    return datetime_to_tdb_s(datetime.fromtimestamp(posix_s, tz=timezone.utc))


def datetime_to_tdb_s(value: datetime) -> float:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    with offline_iers():
        instant = Time(value, format="datetime", scale="utc")
        origin = Time(J2000_JULIAN_DAY, format="jd", scale="tdb")
        return float((instant.tdb - origin).to_value("sec"))


def tdb_s_to_datetime(tdb_s: float) -> datetime:
    with offline_iers():
        origin = Time(J2000_JULIAN_DAY, format="jd", scale="tdb")
        return (origin + TimeDelta(tdb_s, format="sec")).utc.to_datetime(
            timezone=timezone.utc
        )
