"""
Unit tests of models.ubx_messages: NAV-PVT solution, NAV-PVT time, and the RAWX signal summary.

Module Metadata
---------------
Layer          : tests
Domain / Units : WGS84 deg and m, UTC, dB-Hz
Timing         : offline
Depends On     : core.ubx_frame, models.ubx_messages, frame_builders, pytest
"""

from datetime import datetime, timezone

import pytest
from frame_builders import message_follows_standard, nav_pvt_payload

from core.ubx_frame import UbxFrame
from models.ubx_messages import decode_nav_pvt, decode_nav_pvt_utc, summarize_rxm_rawx

# [UNIT: calendar] [REF: LIGHTHOUSE_BACKUP_YILE_053026, session LIGHTHOUSE_0082 start time, with both valid bits]
VALID_UTC_FIELDS = (2026, 5, 30, 23, 26, 10, 3)


def test_decode_nav_pvt_scales_every_field():
    """
    A fixed-RTK payload at 47.6515 N, 122.327 W decodes to degrees and meters with the right carrier solution.

    Raises
    ------
    AssertionError
        If a decoded field differs from the value packed into the payload.
    """
    solution = decode_nav_pvt(UbxFrame(0x01, 0x07, nav_pvt_payload(47.6515, -122.327, 2, VALID_UTC_FIELDS)))
    assert (solution.fix_type_nd, solution.carrier_solution_nd, solution.sat_count_nd) == (3, 2, 24)
    assert solution.lat_deg == pytest.approx(47.6515)
    assert solution.lon_deg == pytest.approx(-122.327)
    assert solution.height_msl_m == pytest.approx(40.0)
    assert solution.geoid_sep_m == pytest.approx(-20.0)
    assert solution.horiz_acc_m == pytest.approx(0.014)
    assert solution.ground_speed_mps == pytest.approx(1.2)
    assert solution.heading_deg == pytest.approx(90.0)


def test_decode_nav_pvt_rejects_rawx_frame():
    """
    A frame with the RAWX class and id raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_nav_pvt(UbxFrame(0x02, 0x15, bytes(92)))
    assert message_follows_standard(caught.value)


def test_decode_nav_pvt_rejects_84_byte_payload():
    """
    A payload of the older 84-byte NAV-PVT raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_nav_pvt(UbxFrame(0x01, 0x07, bytes(84)))
    assert message_follows_standard(caught.value)


def test_decode_nav_pvt_rejects_latitude_of_91_degrees():
    """
    A payload whose latitude field is 91 degrees raises ArithmeticError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ArithmeticError) as caught:
        decode_nav_pvt(UbxFrame(0x01, 0x07, nav_pvt_payload(91.0, 0.0, 0, VALID_UTC_FIELDS)))
    assert message_follows_standard(caught.value)


def test_decode_nav_pvt_utc_reads_calendar_time():
    """
    The UTC fields 2026-05-30 23:26:10 with both valid bits set decode to that instant.

    Raises
    ------
    AssertionError
        If the decoded time differs or lacks the UTC zone.
    """
    frame = UbxFrame(0x01, 0x07, nav_pvt_payload(0.0, 0.0, 0, VALID_UTC_FIELDS))
    assert decode_nav_pvt_utc(frame) == datetime(2026, 5, 30, 23, 26, 10, tzinfo=timezone.utc)


def test_decode_nav_pvt_utc_needs_both_valid_bits():
    """
    With only the date bit, only the time bit, or neither, no time is returned.

    Raises
    ------
    AssertionError
        If a time is returned while the receiver has not resolved date and time.
    """
    for valid_bits in (0, 1, 2):
        fields = VALID_UTC_FIELDS[:6] + (valid_bits,)
        assert decode_nav_pvt_utc(UbxFrame(0x01, 0x07, nav_pvt_payload(0.0, 0.0, 0, fields))) is None


def test_decode_nav_pvt_utc_returns_none_for_month_zero():
    """
    Valid bits set on an impossible date (month 0) give no time instead of an error.

    Raises
    ------
    AssertionError
        If an impossible calendar date raises or returns a time.
    """
    fields = (2026, 0, 30, 23, 26, 10, 3)
    assert decode_nav_pvt_utc(UbxFrame(0x01, 0x07, nav_pvt_payload(0.0, 0.0, 0, fields))) is None


def test_decode_nav_pvt_utc_rejects_rawx_frame():
    """
    A frame with the RAWX class and id raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_nav_pvt_utc(UbxFrame(0x02, 0x15, bytes(92)))
    assert message_follows_standard(caught.value)


def test_decode_nav_pvt_utc_rejects_short_payload():
    """
    A 20-byte payload raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_nav_pvt_utc(UbxFrame(0x01, 0x07, bytes(20)))
    assert message_follows_standard(caught.value)


def test_summarize_rxm_rawx_averages_cno_of_two_signals():
    """
    Two measurement blocks at 40 and 30 dB-Hz summarize to a count of 2 and a mean of 35.

    Raises
    ------
    AssertionError
        If the count or the mean is wrong.
    """
    payload = bytearray(16 + 2 * 32)
    payload[11] = 2
    payload[16 + 26] = 40
    payload[48 + 26] = 30
    summary = summarize_rxm_rawx(UbxFrame(0x02, 0x15, bytes(payload)))
    assert (summary.meas_count_nd, summary.mean_cno_dbhz) == (2, 35.0)


def test_summarize_rxm_rawx_gives_zero_mean_without_signals():
    """
    A header-only payload summarizes to no signals and a mean of 0.

    Raises
    ------
    AssertionError
        If an empty epoch divides by zero or reports a signal.
    """
    summary = summarize_rxm_rawx(UbxFrame(0x02, 0x15, bytes(16)))
    assert (summary.meas_count_nd, summary.mean_cno_dbhz) == (0, 0.0)


def test_summarize_rxm_rawx_rejects_nav_pvt_frame():
    """
    A frame with the NAV-PVT class and id raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        summarize_rxm_rawx(UbxFrame(0x01, 0x07, bytes(16)))
    assert message_follows_standard(caught.value)


def test_summarize_rxm_rawx_rejects_payload_cut_before_its_blocks():
    """
    A payload that declares 3 signals but holds 4 bytes of them raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    cut_payload = bytearray(20)
    cut_payload[11] = 3
    with pytest.raises(ValueError) as caught:
        summarize_rxm_rawx(UbxFrame(0x02, 0x15, bytes(cut_payload)))
    assert message_follows_standard(caught.value)
