"""
Unit tests of runtime.receiver_fusion: weighting, source choice, and the fused GGA sentence.

Module Metadata
---------------
Layer          : tests
Domain / Units : WGS84 deg and m, sigma in m
Timing         : offline
Depends On     : runtime.receiver_fusion, runtime.stream_decoder, models, frame_builders, pytest
"""

import dataclasses

import pytest
from frame_builders import gga_line, message_follows_standard, nav_pvt_payload

from core.nmea_checksum import nmea_sentence_is_valid
from core.ubx_frame import UbxFrame
from models.nmea_messages import decode_gga
from models.ubx_messages import decode_nav_pvt
from runtime.receiver_fusion import fuse_receiver_fixes
from runtime.stream_decoder import StreamDecoder

# [UNIT: calendar] [REF: IS-GPS-200N, 2022, Sec. 20.3.3.5.2.4, a UTC time with both valid bits set]
UTC_FIELDS = (2026, 12, 3, 20, 0, 0, 3)


def test_fuse_receiver_fixes_weights_two_gga_fixes_by_hdop():
    """
    Two fixes 0.00006 minutes apart with HDOP 1 and 2 fuse four-to-one toward the HDOP 1 fix.

    Raises
    ------
    AssertionError
        If the weights are not the inverse variances, or the fused sentence is not valid NMEA.
    """
    decoder = StreamDecoder()
    decoder.receivers[0].gga_fix = decode_gga(gga_line("4700.00000000", "1.00", "1"))
    decoder.receivers[1].gga_fix = decode_gga(gga_line("4700.00006000", "2.00", "1"))
    fused = fuse_receiver_fixes(decoder.receivers)
    assert fused.receivers_used_nd == 2
    assert fused.lat_deg == pytest.approx(47.0 + (0.00006 / 60.0) * 0.2, abs=1e-12)
    assert fused.sigma_m == pytest.approx(4.8 / (1.0 + 0.25) ** 0.5)
    assert nmea_sentence_is_valid(fused.gga_sentence)
    assert decode_gga(fused.gga_sentence).geoid_sep_m == -20.0


def test_fuse_receiver_fixes_combines_five_rtk_receivers():
    """
    Five fixed-RTK NAV-PVT solutions at 14 mm fuse to quality 4 with sigma 14 mm over root 5.

    Raises
    ------
    AssertionError
        If the quality, count or fused sigma is wrong.
    """
    decoder = StreamDecoder()
    pvt_frame = UbxFrame(0x01, 0x07, nav_pvt_payload(21.3196, -157.6665, 2, UTC_FIELDS))
    for receiver in decoder.receivers:
        receiver.pvt_solution = decode_nav_pvt(pvt_frame)
    fused = fuse_receiver_fixes(decoder.receivers)
    assert (fused.quality_nd, fused.receivers_used_nd, fused.sat_count_nd) == (4, 5, 24)
    assert fused.sigma_m == pytest.approx(0.014 / 5 ** 0.5)
    assert fused.lat_deg == pytest.approx(21.3196)


def test_fuse_receiver_fixes_prefers_nav_pvt_over_gga():
    """
    A receiver holding both a NAV-PVT solution and a GGA fix contributes the NAV-PVT position.

    Raises
    ------
    AssertionError
        If the GGA position is used while a 3D NAV-PVT solution exists.
    """
    decoder = StreamDecoder()
    pvt_frame = UbxFrame(0x01, 0x07, nav_pvt_payload(21.0, -157.0, 2, UTC_FIELDS))
    decoder.receivers[0].pvt_solution = decode_nav_pvt(pvt_frame)
    decoder.receivers[0].gga_fix = decode_gga(gga_line("4700.00000000", "1.00", "1"))
    assert fuse_receiver_fixes(decoder.receivers).lat_deg == pytest.approx(21.0)


def test_fuse_receiver_fixes_skips_gga_with_quality_zero():
    """
    A lone GGA fix with quality 0 gives no fused position.

    Raises
    ------
    AssertionError
        If an invalid fix is fused.
    """
    decoder = StreamDecoder()
    decoder.receivers[0].gga_fix = decode_gga(gga_line("4700.00000000", "1.00", "0"))
    assert fuse_receiver_fixes(decoder.receivers) is None


def test_fuse_receiver_fixes_gives_none_before_any_position():
    """
    A new decoder with no positions gives no fused fix.

    Raises
    ------
    AssertionError
        If a fix is produced from nothing.
    """
    assert fuse_receiver_fixes(StreamDecoder().receivers) is None


def test_fuse_receiver_fixes_rejects_list_of_two_receivers():
    """
    A list of two receiver states raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        fuse_receiver_fixes(StreamDecoder().receivers[:2])
    assert message_follows_standard(caught.value)


def test_fuse_receiver_fixes_rejects_not_a_number_latitude():
    """
    A receiver whose latitude is not a number raises ArithmeticError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    decoder = StreamDecoder()
    solution = decode_nav_pvt(UbxFrame(0x01, 0x07, nav_pvt_payload(21.0, -157.0, 2, UTC_FIELDS)))
    decoder.receivers[0].pvt_solution = dataclasses.replace(solution, lat_deg=float("nan"))
    with pytest.raises(ArithmeticError) as caught:
        fuse_receiver_fixes(decoder.receivers)
    assert message_follows_standard(caught.value)
