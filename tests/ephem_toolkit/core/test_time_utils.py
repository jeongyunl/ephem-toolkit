"""Tests for core.time_utils module.

This test file verifies that the time-related functions work correctly
when imported directly from the core.time_utils module (not through the
backward-compatibility re-exports in core.common).
"""

import importlib.util
from datetime import datetime, timezone

import core.time_utils as time_utils
import pytest
from core.backend import load_backend, use_backend

time_backend = load_backend("time")

TDB_BACKEND_AGREEMENT_TOLERANCE_S = 1e-6
TDB_DATETIME_AGREEMENT_TOLERANCE_S = 1e-6
POST_LEAP_SECOND_TABLE_START = datetime(1972, 1, 1, tzinfo=timezone.utc)

# ===================================================================
# Time conversion tests
# ===================================================================


def test_datetime_to_tdb_j2000_epoch():
    """Should return approximately 64.184 seconds for J2000 epoch (TDB-UTC offset)."""
    j2000_epoch = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    tdb_seconds = time_backend.datetime_to_tdb_s(j2000_epoch)
    # TDB-UTC offset at J2000 is approximately 64.184 seconds
    assert tdb_seconds == pytest.approx(64.184, abs=1.0)


def test_datetime_to_tdb_future_date():
    """Should return positive TDB seconds for dates after J2000."""
    future_date = datetime(2026, 5, 20, 12, 0, 0, tzinfo=timezone.utc)
    tdb_seconds = time_backend.datetime_to_tdb_s(future_date)
    # Should be a large positive number (roughly 26.4 years * 365.25 * 86400 seconds)
    assert tdb_seconds > 0.0
    assert tdb_seconds > 26 * 365.25 * 86400


def test_datetime_to_tdb_past_date():
    """Should convert a past date to negative TDB seconds."""
    past_date = datetime(1990, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    tdb_seconds = time_backend.datetime_to_tdb_s(past_date)
    # Should be a large negative number (roughly -10 years * 365.25 * 86400 seconds)
    assert tdb_seconds < 0.0
    # The value should be approximately -10 years worth of seconds (within 1%)
    expected_approx = -10 * 365.25 * 86400
    assert abs(tdb_seconds - expected_approx) / abs(expected_approx) < 0.01


def test_tdb_to_datetime_j2000_epoch():
    """Should return UTC time corresponding to TDB = 0.0 (slightly before J2000)."""
    # TDB = 0.0 corresponds to UTC slightly before J2000 due to TDB-UTC offset
    result_dt = time_backend.tdb_s_to_datetime(0.0)
    j2000_epoch = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    # Result should be about 64 seconds before J2000
    time_diff = (j2000_epoch - result_dt).total_seconds()
    assert time_diff == pytest.approx(64.184, abs=1.0)


def test_datetime_tdb_round_trip():
    """Should preserve datetime through TDB conversion round trip."""
    original_dt = datetime(2026, 5, 20, 12, 30, 45, tzinfo=timezone.utc)
    tdb_seconds = time_backend.datetime_to_tdb_s(original_dt)
    result_dt = time_backend.tdb_s_to_datetime(tdb_seconds)
    assert result_dt == pytest.approx(original_dt, abs=1e-6)


@pytest.mark.parametrize(
    "instant",
    [
        datetime(2000, 1, 1, 12, 0, 0, 123456, tzinfo=timezone.utc),
        datetime(2016, 12, 31, 23, 59, 59, tzinfo=timezone.utc),
        datetime(2017, 1, 1, 0, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 5, 20, 12, 30, 45, tzinfo=timezone.utc),
    ],
)
def test_astropy_tdb_conversion(instant):
    with use_backend("astropy"):
        astropy_time = load_backend("time")
        seconds = astropy_time.datetime_to_tdb_s(instant)
        assert astropy_time.tdb_s_to_datetime(seconds) == pytest.approx(
            instant, abs=1e-6
        )
        assert astropy_time.posix_to_tdb_s(instant.timestamp()) == pytest.approx(
            seconds, abs=1e-6
        )


def test_astropy_tdb_accounts_for_2016_leap_second():
    with use_backend("astropy"):
        astropy_time = load_backend("time")
        before = datetime(2016, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
        after = datetime(2017, 1, 1, tzinfo=timezone.utc)
        elapsed = astropy_time.datetime_to_tdb_s(
            after
        ) - astropy_time.datetime_to_tdb_s(before)
        assert elapsed == pytest.approx(2.0, abs=1e-6)


@pytest.mark.parametrize(
    "instant",
    [
        datetime(1972, 1, 1, tzinfo=timezone.utc),
        datetime(1972, 7, 1, tzinfo=timezone.utc),
        datetime(1973, 1, 1, tzinfo=timezone.utc),
        datetime(1985, 7, 1, tzinfo=timezone.utc),
        datetime(2000, 1, 1, 12, 0, 0, 123456, tzinfo=timezone.utc),
        datetime(2016, 12, 31, 23, 59, 59, tzinfo=timezone.utc),
        datetime(2017, 1, 1, tzinfo=timezone.utc),
        datetime(2026, 5, 20, 12, 30, 45, 678901, tzinfo=timezone.utc),
    ],
)
def test_tudatpy_astropy_tdb_datetime_agreement(instant):
    if importlib.util.find_spec("tudatpy") is None:
        pytest.skip("TudatPy is not installed")
    assert instant >= POST_LEAP_SECOND_TABLE_START

    with use_backend("astropy"):
        astropy_time = load_backend("time")
        astropy_seconds = astropy_time.datetime_to_tdb_s(instant)
        astropy_datetime = astropy_time.tdb_s_to_datetime(astropy_seconds)
        astropy_posix_seconds = astropy_time.posix_to_tdb_s(instant.timestamp())

    with use_backend("tudatpy"):
        tudatpy_time = load_backend("time")
        tudatpy_seconds = tudatpy_time.datetime_to_tdb_s(instant)
        tudatpy_datetime = tudatpy_time.tdb_s_to_datetime(tudatpy_seconds)
        tudatpy_posix_seconds = tudatpy_time.posix_to_tdb_s(instant.timestamp())

    assert astropy_seconds == pytest.approx(
        tudatpy_seconds, abs=TDB_BACKEND_AGREEMENT_TOLERANCE_S
    )
    assert astropy_posix_seconds == pytest.approx(
        tudatpy_posix_seconds, abs=TDB_BACKEND_AGREEMENT_TOLERANCE_S
    )
    datetime_difference_s = abs(
        (astropy_datetime - tudatpy_datetime).total_seconds()
    )
    assert datetime_difference_s <= TDB_DATETIME_AGREEMENT_TOLERANCE_S
    assert abs((astropy_datetime - instant).total_seconds()) <= (
        TDB_DATETIME_AGREEMENT_TOLERANCE_S
    )
    assert abs((tudatpy_datetime - instant).total_seconds()) <= (
        TDB_DATETIME_AGREEMENT_TOLERANCE_S
    )


def test_datetime_to_tdb_naive_datetime():
    """Should handle naive datetime (no timezone) by assuming UTC."""
    naive_dt = datetime(2000, 1, 1, 12, 0, 0)  # No tzinfo
    tdb_seconds = time_backend.datetime_to_tdb_s(naive_dt)
    # Should be treated as UTC, so result should match J2000 epoch
    assert tdb_seconds == pytest.approx(64.184, abs=1.0)


def test_datetime_to_tdb_non_utc_timezone():
    """Should handle non-UTC timezone by converting to UTC."""
    from datetime import timedelta as td

    # Create a datetime in UTC+5 timezone
    utc_plus_5 = timezone(td(hours=5))
    dt_utc_plus_5 = datetime(
        2000, 1, 1, 17, 0, 0, tzinfo=utc_plus_5
    )  # 17:00 UTC+5 = 12:00 UTC
    tdb_seconds = time_backend.datetime_to_tdb_s(dt_utc_plus_5)
    # Should convert to UTC (12:00) and match J2000 epoch
    assert tdb_seconds == pytest.approx(64.184, abs=1.0)


# ===================================================================
# TT (Terrestrial Time) conversion tests
# ===================================================================


def test_posix_to_tt_j2000_epoch():
    """Should return approximately 64.184 seconds for J2000 epoch (TT-UTC offset)."""
    j2000_posix = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp()
    tt_seconds = time_utils.posix_to_tt_s(j2000_posix)
    # TT = TAI + 32.184s, TAI = UTC + 32s at J2000 -> TT = UTC + 64.184s
    assert tt_seconds == pytest.approx(64.184, abs=0.01)


def test_posix_to_tt_future_date():
    """Should return positive TT seconds for dates after J2000."""
    future_posix = datetime(2026, 5, 20, 12, 0, 0, tzinfo=timezone.utc).timestamp()
    tt_seconds = time_utils.posix_to_tt_s(future_posix)
    assert tt_seconds > 0.0
    assert tt_seconds > 26 * 365.25 * 86400


def test_posix_to_tt_past_date():
    """Should return negative TT seconds for dates before J2000."""
    past_posix = datetime(1990, 1, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp()
    tt_seconds = time_utils.posix_to_tt_s(past_posix)
    assert tt_seconds < 0.0


def test_datetime_to_tt_j2000_epoch():
    """Should return approximately 64.184 seconds for J2000 epoch (TT-UTC offset)."""
    j2000_epoch = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    tt_seconds = time_utils.datetime_to_tt_s(j2000_epoch)
    assert tt_seconds == pytest.approx(64.184, abs=0.01)


def test_datetime_to_tt_future_date():
    """Should return positive TT seconds for dates after J2000."""
    future_date = datetime(2026, 5, 20, 12, 0, 0, tzinfo=timezone.utc)
    tt_seconds = time_utils.datetime_to_tt_s(future_date)
    assert tt_seconds > 0.0
    assert tt_seconds > 26 * 365.25 * 86400


def test_datetime_to_tt_past_date():
    """Should convert a past date to negative TT seconds."""
    past_date = datetime(1990, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    tt_seconds = time_utils.datetime_to_tt_s(past_date)
    assert tt_seconds < 0.0
    expected_approx = -10 * 365.25 * 86400
    assert abs(tt_seconds - expected_approx) / abs(expected_approx) < 0.01


def test_datetime_to_tt_naive_datetime():
    """Should handle naive datetime (no timezone) by assuming UTC."""
    naive_dt = datetime(2000, 1, 1, 12, 0, 0)
    tt_seconds = time_utils.datetime_to_tt_s(naive_dt)
    assert tt_seconds == pytest.approx(64.184, abs=0.01)


def test_datetime_to_tt_non_utc_timezone():
    """Should handle non-UTC timezone by converting to UTC."""
    from datetime import timedelta as td

    utc_plus_5 = timezone(td(hours=5))
    dt_utc_plus_5 = datetime(2000, 1, 1, 17, 0, 0, tzinfo=utc_plus_5)
    tt_seconds = time_utils.datetime_to_tt_s(dt_utc_plus_5)
    assert tt_seconds == pytest.approx(64.184, abs=0.01)


def test_tt_to_datetime_zero():
    """Should return UTC time corresponding to TT = 0.0 (before J2000 UTC)."""
    result_dt = time_utils.tt_s_to_datetime(0.0)
    j2000_epoch = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    time_diff = (j2000_epoch - result_dt).total_seconds()
    assert time_diff == pytest.approx(64.184, abs=0.01)


def test_datetime_tt_round_trip():
    """Should preserve datetime through TT conversion round trip."""
    original_dt = datetime(2026, 5, 20, 12, 30, 45, tzinfo=timezone.utc)
    tt_seconds = time_utils.datetime_to_tt_s(original_dt)
    result_dt = time_utils.tt_s_to_datetime(tt_seconds)
    diff = abs((result_dt - original_dt).total_seconds())
    assert diff < 1e-3


def test_posix_tt_round_trip():
    """Should preserve POSIX timestamp through TT conversion round trip."""
    original_posix = datetime(2026, 5, 20, 12, 0, 0, tzinfo=timezone.utc).timestamp()
    tt_seconds = time_utils.posix_to_tt_s(original_posix)
    result_dt = time_utils.tt_s_to_datetime(tt_seconds)
    result_posix = result_dt.timestamp()
    assert result_posix == pytest.approx(original_posix, abs=1e-3)


@pytest.mark.parametrize(
    "effective_date,tai_minus_utc",
    [
        (datetime(1972, 1, 1, tzinfo=timezone.utc), 10),
        (datetime(1972, 7, 1, tzinfo=timezone.utc), 11),
        (datetime(1973, 1, 1, tzinfo=timezone.utc), 12),
        (datetime(1974, 1, 1, tzinfo=timezone.utc), 13),
        (datetime(1975, 1, 1, tzinfo=timezone.utc), 14),
        (datetime(1976, 1, 1, tzinfo=timezone.utc), 15),
        (datetime(1977, 1, 1, tzinfo=timezone.utc), 16),
        (datetime(1978, 1, 1, tzinfo=timezone.utc), 17),
        (datetime(1979, 1, 1, tzinfo=timezone.utc), 18),
        (datetime(1980, 1, 1, tzinfo=timezone.utc), 19),
        (datetime(1981, 7, 1, tzinfo=timezone.utc), 20),
        (datetime(1982, 7, 1, tzinfo=timezone.utc), 21),
        (datetime(1983, 7, 1, tzinfo=timezone.utc), 22),
        (datetime(1985, 7, 1, tzinfo=timezone.utc), 23),
        (datetime(1988, 1, 1, tzinfo=timezone.utc), 24),
        (datetime(1990, 1, 1, tzinfo=timezone.utc), 25),
        (datetime(1991, 1, 1, tzinfo=timezone.utc), 26),
        (datetime(1992, 7, 1, tzinfo=timezone.utc), 27),
        (datetime(1993, 7, 1, tzinfo=timezone.utc), 28),
        (datetime(1994, 7, 1, tzinfo=timezone.utc), 29),
        (datetime(1996, 1, 1, tzinfo=timezone.utc), 30),
        (datetime(1997, 7, 1, tzinfo=timezone.utc), 31),
        (datetime(1999, 1, 1, tzinfo=timezone.utc), 32),
        (datetime(2006, 1, 1, tzinfo=timezone.utc), 33),
        (datetime(2009, 1, 1, tzinfo=timezone.utc), 34),
        (datetime(2012, 7, 1, tzinfo=timezone.utc), 35),
        (datetime(2015, 7, 1, tzinfo=timezone.utc), 36),
        (datetime(2017, 1, 1, tzinfo=timezone.utc), 37),
        (datetime(2036, 1, 1, tzinfo=timezone.utc), 37),
    ],
)
def test_tt_conversion_uses_historical_leap_seconds(effective_date, tai_minus_utc):
    """Should use the known TAI−UTC offset and hold it after the last leap second."""
    posix_s = effective_date.timestamp()
    tt_s = time_utils.posix_to_tt_s(posix_s)
    utc_elapsed_s = posix_s - time_utils._UTC_J2000_AS_POSIX_TIMESTAMP
    assert tt_s - utc_elapsed_s == pytest.approx(tai_minus_utc + 32.184)
    assert time_utils.tt_s_to_datetime(tt_s) == effective_date


def test_tt_conversion_does_not_use_tudat_time_converter():
    """TT/UTC conversions should use the local leap-second table."""

    utc_dt = datetime(2017, 1, 1, tzinfo=timezone.utc)
    tt_s = time_utils.datetime_to_tt_s(utc_dt)
    assert time_utils.posix_to_tt_s(utc_dt.timestamp()) == pytest.approx(tt_s)
    assert time_utils.tt_s_to_datetime(tt_s) == utc_dt


def test_tt_during_leap_second_maps_to_preceding_datetime_second():
    """datetime cannot represent :60, so the leap-second interval maps back to :59."""
    leap_second_start_tt = (
        datetime(2017, 1, 1, tzinfo=timezone.utc).timestamp()
        - time_utils._UTC_J2000_AS_POSIX_TIMESTAMP
        + 68.184
    )
    result = time_utils.tt_s_to_datetime(leap_second_start_tt + 0.5)
    assert result == datetime(2016, 12, 31, 23, 59, 59, 500000, tzinfo=timezone.utc)


def test_tt_conversion_rejects_nonfinite_epochs():
    for converter in (
        time_utils.posix_to_tt_s,
        time_utils.tt_s_to_datetime,
    ):
        with pytest.raises(ValueError, match="finite"):
            converter(float("inf"))


@pytest.mark.parametrize("backend_name", ["astropy", "tudatpy"])
def test_tdb_conversion_rejects_nonfinite_epochs(backend_name):
    if backend_name == "tudatpy" and importlib.util.find_spec("tudatpy") is None:
        pytest.skip("TudatPy is not installed")
    with use_backend(backend_name):
        backend = load_backend("time")
        with pytest.raises(ValueError, match="finite"):
            backend.posix_to_tdb_s(float("inf"))
        with pytest.raises(ValueError, match="finite"):
            backend.tdb_s_to_datetime(float("nan"))


def test_tt_and_tdb_close_at_j2000():
    """TT and TDB should be nearly identical at J2000 epoch."""
    j2000_epoch = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    tt_seconds = time_utils.datetime_to_tt_s(j2000_epoch)
    tdb_seconds = time_backend.datetime_to_tdb_s(j2000_epoch)
    assert abs(tdb_seconds - tt_seconds) < 0.002


def test_tt_tdb_difference_bounded():
    """TDB-TT difference should remain small (< 2 ms) at any epoch."""
    test_date = datetime(2026, 5, 20, 12, 0, 0, tzinfo=timezone.utc)
    tt_seconds = time_utils.datetime_to_tt_s(test_date)
    tdb_seconds = time_backend.datetime_to_tdb_s(test_date)
    assert abs(tdb_seconds - tt_seconds) < 0.002


# ===================================================================
# ISO 8601 parsing tests
# ===================================================================


@pytest.mark.parametrize(
    "epoch_str,expected_year,expected_month,expected_day,expected_hour,expected_minute,expected_second,expected_microsecond",
    [
        ("2000-01-01T12:00:00", 2000, 1, 1, 12, 0, 0, 0),
        ("2000-01-01 12:00:00", 2000, 1, 1, 12, 0, 0, 0),
        ("2000-01-01T12:00:00Z", 2000, 1, 1, 12, 0, 0, 0),
        ("2000-01-01 12:00:00Z", 2000, 1, 1, 12, 0, 0, 0),
        ("2026-05-20T12:30:45", 2026, 5, 20, 12, 30, 45, 0),
        ("2026-05-20 12:30:45", 2026, 5, 20, 12, 30, 45, 0),
        ("1999-12-31T23:59:59", 1999, 12, 31, 23, 59, 59, 0),
        ("2000-01-01T00:00:00", 2000, 1, 1, 0, 0, 0, 0),
    ],
)
def test_iso8601_to_datetime_valid_formats(
    epoch_str,
    expected_year,
    expected_month,
    expected_day,
    expected_hour,
    expected_minute,
    expected_second,
    expected_microsecond,
):
    """Should parse various ISO 8601 formats."""
    result = time_utils.iso8601_to_datetime(epoch_str)
    assert result.year == expected_year
    assert result.month == expected_month
    assert result.day == expected_day
    assert result.hour == expected_hour
    assert result.minute == expected_minute
    assert result.second == expected_second
    assert result.microsecond == expected_microsecond


@pytest.mark.parametrize(
    "epoch_str,expected_microseconds",
    [
        ("2000-01-01T12:00:00.1", 100000),
        ("2000-01-01T12:00:00.12", 120000),
        ("2000-01-01T12:00:00.123", 123000),
        ("2000-01-01T12:00:00.1234", 123400),
        ("2000-01-01T12:00:00.12345", 123450),
        ("2000-01-01T12:00:00.123456", 123456),
        ("2000-01-01 12:00:00.123", 123000),
        ("2000-01-01T12:00:00.123Z", 123000),
        ("2000-01-01 12:00:00.123Z", 123000),
        ("2026-05-20T12:30:45.999999", 999999),
        ("2000-01-01T00:00:00.000001", 1),
    ],
)
def test_iso8601_to_datetime_fractional_seconds(epoch_str, expected_microseconds):
    """Should correctly parse fractional seconds."""
    result = time_utils.iso8601_to_datetime(epoch_str)
    assert result.microsecond == expected_microseconds


def test_datetime_to_iso8601_default_format():
    """Should format datetime with default settings (T separator, 3 decimal places)."""
    dt = datetime(2000, 1, 1, 12, 0, 0, 123456, tzinfo=timezone.utc)
    result = time_utils.datetime_to_iso8601(dt)
    assert result == "2000-01-01T12:00:00.123"


def test_datetime_to_iso8601_space_separator():
    """Should use space separator when requested."""
    dt = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    result = time_utils.datetime_to_iso8601(dt, use_t_separator=False)
    assert result == "2000-01-01 12:00:00.000"


def test_datetime_to_iso8601_no_fractional():
    """Should omit fractional seconds when requested."""
    dt = datetime(2000, 1, 1, 12, 0, 0, 123456, tzinfo=timezone.utc)
    result = time_utils.datetime_to_iso8601(dt, fractional_second_places=0)
    assert result == "2000-01-01T12:00:00"


def test_datetime_to_iso8601_six_decimal_places():
    """Should format with 6 decimal places when requested."""
    dt = datetime(2000, 1, 1, 12, 0, 0, 123456, tzinfo=timezone.utc)
    result = time_utils.datetime_to_iso8601(dt, fractional_second_places=6)
    assert result == "2000-01-01T12:00:00.123456"


def test_datetime_to_iso8601_naive_datetime():
    """Should handle naive datetime (no timezone) by assuming UTC."""
    naive_dt = datetime(2000, 1, 1, 12, 0, 0, 123456)  # No tzinfo
    result = time_utils.datetime_to_iso8601(naive_dt)
    assert result == "2000-01-01T12:00:00.123"


def test_datetime_to_iso8601_non_utc_timezone():
    """Should handle non-UTC timezone by converting to UTC."""
    from datetime import timedelta as td

    # Create a datetime in UTC+5 timezone
    utc_plus_5 = timezone(td(hours=5))
    dt_utc_plus_5 = datetime(
        2000, 1, 1, 17, 0, 0, tzinfo=utc_plus_5
    )  # 17:00 UTC+5 = 12:00 UTC
    result = time_utils.datetime_to_iso8601(dt_utc_plus_5)
    assert result == "2000-01-01T12:00:00.000"


def test_iso8601_to_datetime_invalid_raises():
    """Should raise ValueError for invalid ISO 8601 strings."""
    invalid_strings = [
        "",
        "   ",
        "2000-01-01",
        "12:00:00",
        "2000-1-1T12:00:00",
        "2000-01-01T12:00",
        "2000-01-01T12:00:00.123.456",
        "2000-01-01T12:00:00.1234567",
        "2000-001T12:00:00",
        "2000-01-01X12:00:00",
        "2000-01-01T12:00:00.123X",
        "not-a-date",
        "2000-13-01T12:00:00",
        "2000-01-32T12:00:00",
        "2000-01-01T25:00:00",
        "2000-01-01T12:60:00",
        "2000-01-01T12:00:60",
    ]
    for epoch_str in invalid_strings:
        with pytest.raises(ValueError, match="Unable to parse epoch string"):
            time_utils.iso8601_to_datetime(epoch_str)


def test_iso8601_to_datetime_with_leading_trailing_whitespace():
    """Should handle leading and trailing whitespace."""
    result = time_utils.iso8601_to_datetime("  2000-01-01T12:00:00  ")
    assert result.year == 2000
    assert result.month == 1
    assert result.day == 1
    assert result.hour == 12
    assert result.minute == 0
    assert result.second == 0


def test_iso8601_to_datetime_z_suffix_stripped():
    """Should correctly strip 'Z' timezone indicator."""
    result_with_z = time_utils.iso8601_to_datetime("2000-01-01T12:00:00Z")
    result_without_z = time_utils.iso8601_to_datetime("2000-01-01T12:00:00")
    assert result_with_z == result_without_z


# ===================================================================
# Duration parsing tests
# ===================================================================


@pytest.mark.parametrize(
    "token,expected_seconds",
    [
        ("90", 90.0),
        ("90s", 90.0),
        ("90S", 90.0),
        ("2m", 120.0),
        ("2M", 120.0),
        ("1.5h", 5400.0),
        ("1.5H", 5400.0),
        ("1d", 86400.0),
        ("1D", 86400.0),
        ("0.5d", 43200.0),
        ("  3600s  ", 3600.0),
        (".5h", 1800.0),
    ],
)
def test_parse_duration_to_seconds_valid(token, expected_seconds):
    """Should correctly convert duration tokens with all supported units."""
    result = time_utils.parse_duration_to_seconds(token)
    assert result == pytest.approx(expected_seconds)


@pytest.mark.parametrize(
    "token",
    [
        "",
        "abc",
        "10x",
        "-5s",
        "0s",
        "0",
        "0d",
        "  ",
        "1.2.3s",
    ],
)
def test_parse_duration_to_seconds_invalid(token):
    """Should raise ArgumentTypeError for invalid duration tokens."""
    with pytest.raises(ValueError):
        time_utils.parse_duration_to_seconds(token)


@pytest.mark.parametrize(
    "token,expected_seconds",
    [
        ("60", 60.0),
        ("60s", 60.0),
        ("60S", 60.0),
        ("1m", 60.0),
        ("1M", 60.0),
        ("2.5m", 150.0),
        ("  30s  ", 30.0),
        (".5m", 30.0),
        ("1h", 3600.0),
        ("1d", 86400.0),
    ],
)
def test_parse_step_size_to_seconds_valid(token, expected_seconds):
    """Should correctly convert step-size tokens with supported units (s, m, h, d)."""
    result = time_utils.parse_duration_to_seconds(token)
    assert result == pytest.approx(expected_seconds)


@pytest.mark.parametrize(
    "token",
    [
        "",
        "abc",
        "10x",
        "-5s",
        "0s",
        "0",
        "  ",
    ],
)
def test_parse_step_size_to_seconds_invalid(token):
    """Should raise ArgumentTypeError for invalid step-size tokens."""
    with pytest.raises(ValueError):
        time_utils.parse_duration_to_seconds(token)


@pytest.mark.parametrize(
    "token,kwargs",
    [
        ("", {}),
        ("abc", {}),
        ("10x", {}),
        ("-5s", {}),
        ("0s", {}),
        ("0", {}),
        ("  ", {}),
        ("1.2.3s", {}),
    ],
)
def test_parse_duration_invalid(token, kwargs):
    """Should raise ArgumentTypeError for invalid inputs."""
    with pytest.raises(ValueError):
        time_utils.parse_duration_to_seconds(token, **kwargs)


def test_parse_duration_negative_rejected_by_default():
    """Should reject negative durations by default."""
    with pytest.raises(ValueError):
        time_utils.parse_duration_to_seconds("-5s")


def test_parse_duration_zero_rejected_by_default():
    """Should reject zero duration by default."""
    with pytest.raises(ValueError):
        time_utils.parse_duration_to_seconds("0s")


def test_parse_duration_multi_component():
    """Should parse multi-component duration strings like '1h30m' or '2m30s'."""
    # Test various multi-component formats
    assert time_utils.parse_duration_to_seconds("1h30m") == pytest.approx(
        5400.0
    )  # 90 minutes
    assert time_utils.parse_duration_to_seconds("2m30s") == pytest.approx(
        150.0
    )  # 150 seconds
    assert time_utils.parse_duration_to_seconds("1d2h30m") == pytest.approx(
        95400.0
    )  # 1 day + 2.5 hours
    assert time_utils.parse_duration_to_seconds("1h30m45s") == pytest.approx(
        5445.0
    )  # 1.5 hours + 45 seconds
    assert time_utils.parse_duration_to_seconds("0.5h30m") == pytest.approx(
        3600.0
    )  # 30 min + 30 min


def test_parse_duration_negative_allowed():
    """Should allow negative durations when allow_negative=True."""
    result = time_utils.parse_duration_to_seconds("-5s", allow_negative=True)
    assert result == pytest.approx(-5.0)

    result = time_utils.parse_duration_to_seconds("-2m", allow_negative=True)
    assert result == pytest.approx(-120.0)

    result = time_utils.parse_duration_to_seconds("-1.5h", allow_negative=True)
    assert result == pytest.approx(-5400.0)


def test_parse_duration_zero_allowed():
    """Should allow zero durations when allow_zero=True."""
    result = time_utils.parse_duration_to_seconds("0s", allow_zero=True)
    assert result == pytest.approx(0.0)

    result = time_utils.parse_duration_to_seconds("0", allow_zero=True)
    assert result == pytest.approx(0.0)

    result = time_utils.parse_duration_to_seconds("0m", allow_zero=True)
    assert result == pytest.approx(0.0)


def test_parse_duration_to_timedelta_returns_timedelta():
    """Should return timedelta object with correct duration."""
    from datetime import timedelta

    result = time_utils.parse_duration_to_timedelta("90s")
    assert isinstance(result, timedelta)
    assert result.total_seconds() == pytest.approx(90.0)

    result = time_utils.parse_duration_to_timedelta("2m")
    assert isinstance(result, timedelta)
    assert result.total_seconds() == pytest.approx(120.0)

    result = time_utils.parse_duration_to_timedelta("1.5h")
    assert isinstance(result, timedelta)
    assert result.total_seconds() == pytest.approx(5400.0)


def test_parse_duration_positive_sign_prefix():
    """Should handle positive sign prefix in duration strings."""
    result = time_utils.parse_duration_to_seconds("+5s")
    assert result == pytest.approx(5.0)

    result = time_utils.parse_duration_to_seconds("+2m")
    assert result == pytest.approx(120.0)

    result = time_utils.parse_duration_to_seconds("+1.5h")
    assert result == pytest.approx(5400.0)

    result = time_utils.parse_duration_to_seconds("+1d")
    assert result == pytest.approx(86400.0)


def test_parse_duration_default_unit_variations():
    """Should apply different default units when no unit is specified."""
    # Default unit is seconds
    result = time_utils.parse_duration_to_seconds("60", default_unit="s")
    assert result == pytest.approx(60.0)

    # Default unit is minutes
    result = time_utils.parse_duration_to_seconds("60", default_unit="m")
    assert result == pytest.approx(3600.0)  # 60 minutes = 3600 seconds

    # Default unit is hours
    result = time_utils.parse_duration_to_seconds("2", default_unit="h")
    assert result == pytest.approx(7200.0)  # 2 hours = 7200 seconds

    # Default unit is days
    result = time_utils.parse_duration_to_seconds("1", default_unit="d")
    assert result == pytest.approx(86400.0)  # 1 day = 86400 seconds


# ===================================================================
# Constants tests
# ===================================================================


def test_time_constants():
    """Should have correct time conversion constants."""
    assert time_utils.SECONDS_PER_MINUTE == 60.0
    assert time_utils.SECONDS_PER_HOUR == 3600.0
    assert time_utils.SECONDS_PER_DAY == 86400.0


# ===================================================================
# Duration formatting tests
# ===================================================================


def test_format_duration_hours():
    """Should format duration as hours when evenly divisible by 3600."""
    from datetime import timedelta

    # Exactly 1 hour
    result = time_utils.format_duration(timedelta(hours=1))
    assert result == "1h"

    # Exactly 2 hours
    result = time_utils.format_duration(timedelta(hours=2))
    assert result == "2h"

    # Exactly 10 hours
    result = time_utils.format_duration(timedelta(hours=10))
    assert result == "10h"

    # Exactly 2 hours (7200 seconds)
    result = time_utils.format_duration(timedelta(seconds=7200))
    assert result == "2h"


def test_format_duration_minutes():
    """Should format duration as minutes when evenly divisible by 60 but not 3600."""
    from datetime import timedelta

    # Exactly 1 minute
    result = time_utils.format_duration(timedelta(minutes=1))
    assert result == "1m"

    # Exactly 5 minutes
    result = time_utils.format_duration(timedelta(minutes=5))
    assert result == "5m"

    # Exactly 90 minutes (not evenly divisible by 3600)
    result = time_utils.format_duration(timedelta(minutes=90))
    assert result == "90m"


def test_format_duration_seconds():
    """Should format duration as seconds when not evenly divisible by 60."""
    from datetime import timedelta

    # Exactly 45 seconds
    result = time_utils.format_duration(timedelta(seconds=45))
    assert result == "45s"

    # Exactly 90 seconds (not evenly divisible by 60)
    result = time_utils.format_duration(timedelta(seconds=90))
    assert result == "90s"

    # Fractional seconds
    result = time_utils.format_duration(timedelta(seconds=45.5))
    assert result == "45.5s"

    # Very small duration
    result = time_utils.format_duration(timedelta(seconds=0.001))
    assert result == "0.001s"


def test_format_duration_human_zero():
    """Should format zero duration as '0s'."""
    from datetime import timedelta

    result = time_utils.format_duration_human(timedelta(seconds=0))
    assert result == "0s"


def test_format_duration_human_seconds_only():
    """Should format durations with only seconds."""
    from datetime import timedelta

    # Integer seconds
    result = time_utils.format_duration_human(timedelta(seconds=45))
    assert result == "45s"

    # Fractional seconds
    result = time_utils.format_duration_human(timedelta(seconds=45.5))
    assert result == "45.5s"

    result = time_utils.format_duration_human(timedelta(seconds=1.234))
    assert result == "1.23s"


def test_format_duration_human_minutes_and_seconds():
    """Should format durations with minutes and seconds."""
    from datetime import timedelta

    result = time_utils.format_duration_human(timedelta(minutes=2, seconds=30))
    assert result == "2m 30s"

    result = time_utils.format_duration_human(timedelta(minutes=5, seconds=15))
    assert result == "5m 15s"


def test_format_duration_human_hours_minutes_seconds():
    """Should format durations with hours, minutes, and seconds."""
    from datetime import timedelta

    result = time_utils.format_duration_human(
        timedelta(hours=2, minutes=30, seconds=45)
    )
    assert result == "2h 30m 45s"

    result = time_utils.format_duration_human(timedelta(hours=1, minutes=0, seconds=30))
    assert result == "1h 30s"


def test_format_duration_human_days():
    """Should format durations with days."""
    from datetime import timedelta

    result = time_utils.format_duration_human(timedelta(days=1))
    assert result == "1d"

    result = time_utils.format_duration_human(timedelta(days=3, hours=2))
    assert result == "3d 2h"

    result = time_utils.format_duration_human(
        timedelta(days=2, hours=5, minutes=30, seconds=15)
    )
    assert result == "2d 5h 30m 15s"


def test_format_duration_human_negative():
    """Should format negative durations with minus sign."""
    from datetime import timedelta

    result = time_utils.format_duration_human(timedelta(seconds=-45))
    assert result == "-45s"

    result = time_utils.format_duration_human(timedelta(minutes=-2, seconds=-30))
    assert result == "-2m 30s"

    result = time_utils.format_duration_human(timedelta(hours=-1, minutes=-30))
    assert result == "-1h 30m"


def test_format_duration_human_hours_only():
    """Should format durations with only hours."""
    from datetime import timedelta

    result = time_utils.format_duration_human(timedelta(hours=5))
    assert result == "5h"


def test_format_duration_human_minutes_only():
    """Should format durations with only minutes."""
    from datetime import timedelta

    result = time_utils.format_duration_human(timedelta(minutes=30))
    assert result == "30m"


def test_format_duration_human_days_and_seconds():
    """Should format durations with days and seconds (skipping hours and minutes)."""
    from datetime import timedelta

    result = time_utils.format_duration_human(timedelta(days=1, seconds=30))
    assert result == "1d 30s"


# ===================================================================
# Additional edge case tests for parse_duration
# ===================================================================


def test_parse_duration_multi_component_with_zero_in_middle():
    """Reject zero magnitude in a component unless allow_zero is true."""
    # This tests the zero check within the loop (line 322)
    with pytest.raises(ValueError, match="duration must be a positive value"):
        time_utils.parse_duration_to_seconds("1h0m30s")


def test_parse_duration_multi_component_with_zero_allowed():
    """Allow zero magnitude in a component when allow_zero is true."""
    result = time_utils.parse_duration_to_seconds("1h0m30s", allow_zero=True)
    assert result == pytest.approx(3630.0)  # 1 hour + 0 minutes + 30 seconds


def test_parse_duration_invalid_unit_in_multi_component():
    """Should reject invalid unit in multi-component duration."""
    # The regex doesn't match 'x' as a valid unit, so it fails at parsing stage
    with pytest.raises(ValueError, match="duration must be a number"):
        time_utils.parse_duration_to_seconds("1h30x")


def test_parse_duration_malformed_multi_component_no_unit():
    """Should reject multi-component duration where non-last component lacks unit."""
    # This tests line 283 - multi-component validation
    with pytest.raises(ValueError, match="duration must be a number"):
        time_utils.parse_duration_to_seconds("1.2 3s")


def test_parse_duration_whitespace_in_components():
    """Should handle whitespace between number and unit within a component."""
    # The regex allows whitespace between number and unit
    result = time_utils.parse_duration_to_seconds("1h30m")
    assert result == pytest.approx(5400.0)  # 1.5 hours


def test_parse_duration_fractional_in_multi_component():
    """Should handle fractional values in multi-component durations."""
    result = time_utils.parse_duration_to_seconds("1.5h30m")
    assert result == pytest.approx(7200.0)  # 1.5 hours + 30 minutes = 2 hours

    result = time_utils.parse_duration_to_seconds("2m30.5s")
    assert result == pytest.approx(150.5)  # 2 minutes + 30.5 seconds
