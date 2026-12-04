"""
Unit tests of models.nmea_messages: the GGA fix and the firmware receiver status line.

Module Metadata
---------------
Layer          : tests
Domain / Units : WGS84 deg and m, frame counts
Timing         : offline
Depends On     : core.nmea_checksum, models.nmea_messages, frame_builders, pytest
"""

import pytest
from frame_builders import gga_line, message_follows_standard

from core.nmea_checksum import nmea_xor_checksum
from models.nmea_messages import decode_gga, decode_status_line

# [UNIT: ND] [REF: LIGHTHOUSE 07212026 Postcard log SFE_Postcard_260722_014323.txt, line 7]
RECORDED_GGA = "$GNGGA,014323.500,4739.11997925,N,12219.58108541,W,2,18,0.37,3.901,M,-20.838,M,,*46"


def test_decode_gga_converts_recorded_sentence():
    """
    The recorded Seattle sentence decodes to decimal degrees, west negative, with quality, satellites and geoid.

    Raises
    ------
    AssertionError
        If a decoded field differs from the sentence.
    """
    fix = decode_gga(RECORDED_GGA)
    assert fix.lat_deg == pytest.approx(47.0 + 39.11997925 / 60.0)
    assert fix.lon_deg == pytest.approx(-(122.0 + 19.58108541 / 60.0))
    assert (fix.utc_time_text, fix.quality_nd, fix.sat_count_nd) == ("014323.500", 2, 18)
    assert (fix.hdop_nd, fix.height_msl_m, fix.geoid_sep_m) == (0.37, 3.901, -20.838)


def test_decode_gga_makes_southern_latitude_negative():
    """
    The same position with hemisphere S decodes to a negative latitude.

    Raises
    ------
    AssertionError
        If the hemisphere letter is ignored.
    """
    south_body = RECORDED_GGA[1:].split("*")[0].replace(",N,", ",S,")
    assert decode_gga(f"${south_body}*{nmea_xor_checksum(south_body)}").lat_deg < 0.0


def test_decode_gga_skips_sentences_of_other_types():
    """
    A valid GNTXT sentence gives no fix.

    Raises
    ------
    AssertionError
        If a non-GGA sentence is decoded as a position.
    """
    assert decode_gga("$GNTXT,01,01,00,ESP_RST_POWERON*1C") is None


def test_decode_gga_skips_sentence_sent_before_first_fix():
    """
    A GGA sentence with empty position fields gives no fix.

    Raises
    ------
    AssertionError
        If an empty position raises or decodes.
    """
    empty_body = "GNGGA,000000.00,,,,,0,00,99.99,,,,,,"
    assert decode_gga(f"${empty_body}*{nmea_xor_checksum(empty_body)}") is None


def test_decode_gga_rejects_wrong_checksum():
    """
    The recorded sentence with checksum 47 in place of 46 raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_gga(RECORDED_GGA.replace("*46", "*47"))
    assert message_follows_standard(caught.value)


def test_decode_gga_rejects_sentence_with_four_fields():
    """
    A checksum-valid GGA with only four fields raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    short_body = "GNGGA,014323.500,4739.1,N"
    with pytest.raises(ValueError) as caught:
        decode_gga(f"${short_body}*{nmea_xor_checksum(short_body)}")
    assert message_follows_standard(caught.value)


def test_decode_gga_rejects_latitude_of_95_degrees():
    """
    A latitude field of 9539.12 raises ArithmeticError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ArithmeticError) as caught:
        decode_gga(gga_line("9539.11997925", "0.37", "2"))
    assert message_follows_standard(caught.value)


def test_decode_status_line_reads_counters_of_gps3():
    """
    The firmware line for GPS3 decodes to receiver index 2 with its counters and rate.

    Raises
    ------
    AssertionError
        If a counter or the index is wrong.
    """
    counters = decode_status_line("GPS3 | VALID:120 BAD:2 | KB/s:3.4")
    assert (counters.receiver_index_nd, counters.valid_frames_nd) == (2, 120)
    assert (counters.bad_frames_nd, counters.rate_kbps) == (2, 3.4)


def test_decode_status_line_ignores_other_console_text():
    """
    A console line that is not a receiver line gives no counters.

    Raises
    ------
    AssertionError
        If ordinary console text is decoded as counters.
    """
    assert decode_status_line("GNSS SYSTEM READY") is None


def test_decode_status_line_rejects_gps7():
    """
    A status line for a seventh receiver raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_status_line("GPS7 | VALID:1 BAD:0 | KB/s:0.1")
    assert message_follows_standard(caught.value)


def test_decode_status_line_rejects_two_joined_lines():
    """
    Text that holds a line break inside it raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_status_line("GPS1 | VALID:1\nBAD:0")
    assert message_follows_standard(caught.value)
