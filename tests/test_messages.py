"""
Unit tests of models.ubx_messages and models.nmea_messages.

Module Metadata
---------------
Layer          : tests
Domain / Units : WGS84 deg and m, dB-Hz, frame counts
Timing         : offline
Depends On     : core.ubx_frame, models.ubx_messages, models.nmea_messages, pytest
"""

import re
import struct

import pytest

from core.nmea_checksum import nmea_xor_checksum
from core.ubx_frame import UbxFrame
from models.nmea_messages import decode_gga, decode_status_line
from models.ubx_messages import decode_nav_pvt, summarize_rxm_rawx

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.4, three-sentence message pattern]
MESSAGE_PATTERN = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+$"
# [UNIT: ND] [REF: LIGHTHOUSE 07212026 Postcard log SFE_Postcard_260722_014323.txt, line 7]
RECORDED_GGA = "$GNGGA,014323.500,4739.11997925,N,12219.58108541,W,2,18,0.37,3.901,M,-20.838,M,,*46"


def nav_pvt_frame(lat_raw: int) -> UbxFrame:
    """
    UBX-NAV-PVT frame with an RTK fixed 3D solution at a given raw latitude.

    Parameters
    ----------
    lat_raw : int
        Latitude in 1e-7 deg. [Unit: 1e-7 deg] [Domain: WGS84] [Range: -2147483648, 2147483647]

    Returns
    -------
    UbxFrame
        Frame with a 92-byte payload. [Unit: ND] [Domain: UBX frame] Carrier solution is 2.

    Raises
    ------
    struct.error
        If lat_raw does not fit a signed 32-bit field.
    """
    payload = bytearray(92)
    struct.pack_into("<I16xBBBBiiiiII12xii", payload, 0, 500000, 3, 0x80, 0, 24,
                     -1223270000, lat_raw, 20000, 40000, 14, 20, 1200, 9000000)
    return UbxFrame(0x01, 0x07, bytes(payload))


def test_decode_nav_pvt_scales_fields():
    """
    Behavior under test: decode nav pvt scales fields.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    solution = decode_nav_pvt(nav_pvt_frame(476515000))
    assert solution.carrier_solution_nd == 2
    assert solution.sat_count_nd == 24
    assert solution.lat_deg == pytest.approx(47.6515)
    assert solution.height_msl_m == pytest.approx(40.0)
    assert solution.geoid_sep_m == pytest.approx(-20.0)
    assert solution.horiz_acc_m == pytest.approx(0.014)


def test_decode_nav_pvt_rejects_other_message():
    """
    Behavior under test: decode nav pvt rejects other message.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        decode_nav_pvt(UbxFrame(0x02, 0x15, bytes(92)))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_nav_pvt_rejects_short_payload():
    """
    Behavior under test: decode nav pvt rejects short payload.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        decode_nav_pvt(UbxFrame(0x01, 0x07, bytes(84)))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_nav_pvt_rejects_latitude_out_of_range():
    """
    Behavior under test: decode nav pvt rejects latitude out of range.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ArithmeticError) as caught:
        decode_nav_pvt(nav_pvt_frame(910000000))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_summarize_rxm_rawx_means_cno():
    """
    Behavior under test: summarize rxm rawx means cno.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    payload = bytearray(16 + 2 * 32)
    payload[11] = 2
    payload[16 + 26] = 40
    payload[48 + 26] = 30
    summary = summarize_rxm_rawx(UbxFrame(0x02, 0x15, bytes(payload)))
    assert (summary.meas_count_nd, summary.mean_cno_dbhz) == (2, 35.0)


def test_summarize_rxm_rawx_rejects_other_message():
    """
    Behavior under test: summarize rxm rawx rejects other message.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        summarize_rxm_rawx(UbxFrame(0x01, 0x07, bytes(16)))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_summarize_rxm_rawx_rejects_cut_payload():
    """
    Behavior under test: summarize rxm rawx rejects cut payload.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    payload = bytearray(20)
    payload[11] = 3
    with pytest.raises(ValueError) as caught:
        summarize_rxm_rawx(UbxFrame(0x02, 0x15, bytes(payload)))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_gga_converts_recorded_sentence():
    """
    Behavior under test: decode gga converts recorded sentence.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    fix = decode_gga(RECORDED_GGA)
    assert fix.lat_deg == pytest.approx(47.0 + 39.11997925 / 60.0)
    assert fix.lon_deg == pytest.approx(-(122.0 + 19.58108541 / 60.0))
    assert (fix.quality_nd, fix.sat_count_nd, fix.geoid_sep_m) == (2, 18, -20.838)


def test_decode_gga_ignores_other_sentence_and_empty_fix():
    """
    Behavior under test: decode gga ignores other sentence and empty fix.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    assert decode_gga("$GNTXT,01,01,00,ESP_RST_POWERON*1C") is None
    empty_body = "GNGGA,000000.00,,,,,0,00,99.99,,,,,,"
    assert decode_gga(f"${empty_body}*{nmea_xor_checksum(empty_body)}") is None


def test_decode_gga_rejects_bad_checksum():
    """
    Behavior under test: decode gga rejects bad checksum.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        decode_gga(RECORDED_GGA.replace("*46", "*47"))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_gga_rejects_truncated_sentence():
    """
    Behavior under test: decode gga rejects truncated sentence.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        decode_gga("$GNGGA,014323.500,4739.1,N*1A")
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_gga_rejects_latitude_out_of_range():
    """
    Behavior under test: decode gga rejects latitude out of range.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    body = "GNGGA,014323.500,9539.11997925,N,12219.58108541,W,2,18,0.37,3.901,M,-20.838,M,,"
    with pytest.raises(ArithmeticError) as caught:
        decode_gga(f"${body}*{nmea_xor_checksum(body)}")
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_status_line_reads_firmware_line():
    """
    Behavior under test: decode status line reads firmware line.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    counters = decode_status_line("GPS3 | VALID:120 BAD:2 | KB/s:3.4")
    assert (counters.receiver_index_nd, counters.valid_frames_nd, counters.bad_frames_nd) == (2, 120, 2)
    assert decode_status_line("GNSS SYSTEM READY") is None


def test_decode_status_line_rejects_unknown_receiver():
    """
    Behavior under test: decode status line rejects unknown receiver.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        decode_status_line("GPS7 | VALID:1 BAD:0 | KB/s:0.1")
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_status_line_rejects_inner_line_break():
    """
    Behavior under test: decode status line rejects inner line break.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        decode_status_line("GPS1 | VALID:1\nBAD:0")
    assert re.match(MESSAGE_PATTERN, str(caught.value))
