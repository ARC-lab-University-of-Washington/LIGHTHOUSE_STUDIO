"""
Unit tests of core.ubx_frame: the Fletcher checksum and reading one UBX frame at a sync pair.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte sequences
Timing         : offline
Depends On     : core.ubx_frame, frame_builders, data/samples, pytest
"""

from pathlib import Path

import pytest
from frame_builders import message_follows_standard, ubx_frame_bytes

from core.ubx_frame import FLETCHER_MAX_SPAN_BYTES, UBX_MAX_PAYLOAD_BYTES, fletcher8_checksum, read_ubx_frame_at

# [UNIT: ND] [REF: data/README.md, recorded UBX sample]
SAMPLE_PATH = Path(__file__).resolve().parents[1] / "data/samples/lighthouse_gps0_ubx_2026-04-27_excerpt.ubx"


def test_fletcher8_checksum_matches_u_blox_ack_example():
    """
    The UBX-ACK-ACK body 05 01 02 00 06 01 gives the published checksum 0F 38.

    Raises
    ------
    AssertionError
        If the checksum differs from the u-blox example.
    """
    assert fletcher8_checksum(bytes((0x05, 0x01, 0x02, 0x00, 0x06, 0x01))) == (0x0F, 0x38)


def test_fletcher8_checksum_rejects_body_shorter_than_header():
    """
    A body of 2 bytes, shorter than class, id and length, raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        fletcher8_checksum(b"\x01\x02")
    assert message_follows_standard(caught.value)


def test_fletcher8_checksum_rejects_body_over_span_limit():
    """
    A body one byte over FLETCHER_MAX_SPAN_BYTES raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        fletcher8_checksum(bytes(FLETCHER_MAX_SPAN_BYTES + 1))
    assert message_follows_standard(caught.value)


def test_read_ubx_frame_at_returns_frame_and_end_offset():
    """
    A NAV-PVT sized frame between stray bytes decodes with its class, id and payload.

    Raises
    ------
    AssertionError
        If a field or the returned offset is wrong.
    """
    frame_bytes = ubx_frame_bytes(0x01, 0x07, bytes(range(10)))
    frame, next_offset = read_ubx_frame_at(b"xx" + frame_bytes + b"yy", 2)
    assert (frame.msg_class, frame.msg_id, frame.payload) == (0x01, 0x07, bytes(range(10)))
    assert next_offset == 2 + len(frame_bytes)


def test_read_ubx_frame_at_waits_for_missing_bytes():
    """
    A frame missing its last 3 bytes is reported as incomplete.

    Raises
    ------
    AssertionError
        If the reader consumes bytes of an incomplete frame.
    """
    assert read_ubx_frame_at(ubx_frame_bytes(0x02, 0x15, bytes(40))[:-3], 0) == (None, 0)


def test_read_ubx_frame_at_skips_sync_of_corrupt_frame():
    """
    A frame with a wrong checksum, or a length above the payload limit, is dropped by stepping past the sync pair.

    Raises
    ------
    AssertionError
        If a corrupt frame is returned or the step is not 2 bytes.
    """
    corrupt = bytearray(ubx_frame_bytes(0x02, 0x15, bytes(4)))
    corrupt[-1] ^= 0xFF
    assert read_ubx_frame_at(bytes(corrupt), 0) == (None, 2)
    oversize = b"\xb5\x62\x02\x15" + (UBX_MAX_PAYLOAD_BYTES + 1).to_bytes(2, "little") + bytes(4)
    assert read_ubx_frame_at(oversize, 0) == (None, 2)


def test_read_ubx_frame_at_rejects_offset_past_buffer():
    """
    A start offset beyond the buffer raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        read_ubx_frame_at(b"\xb5\x62", 5)
    assert message_follows_standard(caught.value)


def test_read_ubx_frame_at_rejects_offset_without_sync():
    """
    A start offset that does not hold B5 62 raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        read_ubx_frame_at(b"\x00\x62\x01", 0)
    assert message_follows_standard(caught.value)


def test_read_ubx_frame_at_reads_first_frame_of_recorded_log():
    """
    The first frame of the 2026-04-27 board log is a valid RXM-RAWX or RXM-SFRBX frame.

    Raises
    ------
    AssertionError
        If the recorded frame fails its checksum or has another type.
    """
    sample_bytes = SAMPLE_PATH.read_bytes()
    first_sync = sample_bytes.find(b"\xb5\x62")
    frame, next_offset = read_ubx_frame_at(sample_bytes, first_sync)
    assert (frame.msg_class, frame.msg_id) in {(0x02, 0x15), (0x02, 0x13)}
    assert next_offset == first_sync + len(frame.payload) + 8
