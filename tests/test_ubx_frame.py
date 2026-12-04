"""
Unit tests of core.ubx_frame against hand-built frames and the recorded LIGHTHOUSE sample.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte sequences
Timing         : offline
Depends On     : core.ubx_frame, pytest
"""

import re
from pathlib import Path

import pytest

from core.ubx_frame import UBX_MAX_PAYLOAD_BYTES, fletcher8_checksum, read_ubx_frame_at

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.4, three-sentence message pattern]
MESSAGE_PATTERN = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+$"
# [UNIT: ND] [REF: data/README.md, recorded UBX sample]
SAMPLE_PATH = Path(__file__).resolve().parents[1] / "data/samples/lighthouse_gps0_ubx_2026-04-27_excerpt.ubx"


def build_frame(msg_class: int, msg_id: int, payload: bytes) -> bytes:
    """
    Complete UBX frame bytes with a correct checksum.

    Parameters
    ----------
    msg_class : int
        Class byte. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    msg_id : int
        Id byte. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    payload : bytes
        Payload. [Unit: bytes] [Domain: byte sequence] [Range: N/A]

    Returns
    -------
    bytes
        Frame. [Unit: bytes] [Domain: byte sequence] Length is payload plus 8.

    Raises
    ------
    OverflowError
        If the payload is longer than 65535 bytes.
    """
    body = bytes((msg_class, msg_id)) + len(payload).to_bytes(2, "little") + payload
    return b"\xb5\x62" + body + bytes(fletcher8_checksum(body))


def test_fletcher8_checksum_matches_published_ack_frame():
    """
    Behavior under test: fletcher8 checksum matches published ack frame.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    assert fletcher8_checksum(bytes((0x05, 0x01, 0x02, 0x00, 0x06, 0x01))) == (0x0F, 0x38)


def test_fletcher8_checksum_rejects_short_body():
    """
    Behavior under test: fletcher8 checksum rejects short body.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        fletcher8_checksum(b"\x01\x02")
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_fletcher8_checksum_rejects_oversize_body():
    """
    Behavior under test: fletcher8 checksum rejects oversize body.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        fletcher8_checksum(bytes(UBX_MAX_PAYLOAD_BYTES * 3))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_read_ubx_frame_at_returns_frame_and_next_offset():
    """
    Behavior under test: read ubx frame at returns frame and next offset.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    frame_bytes = build_frame(0x01, 0x07, bytes(range(10)))
    frame, next_offset = read_ubx_frame_at(b"xx" + frame_bytes + b"yy", 2)
    assert (frame.msg_class, frame.msg_id, frame.payload) == (0x01, 0x07, bytes(range(10)))
    assert next_offset == 2 + len(frame_bytes)


def test_read_ubx_frame_at_waits_on_incomplete_frame():
    """
    Behavior under test: read ubx frame at waits on incomplete frame.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    frame_bytes = build_frame(0x02, 0x15, bytes(40))
    assert read_ubx_frame_at(frame_bytes[:-3], 0) == (None, 0)


def test_read_ubx_frame_at_skips_bad_checksum():
    """
    Behavior under test: read ubx frame at skips bad checksum.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    frame_bytes = bytearray(build_frame(0x02, 0x15, bytes(4)))
    frame_bytes[-1] ^= 0xFF
    assert read_ubx_frame_at(bytes(frame_bytes), 0) == (None, 2)


def test_read_ubx_frame_at_rejects_offset_outside_buffer():
    """
    Behavior under test: read ubx frame at rejects offset outside buffer.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        read_ubx_frame_at(b"\xb5\x62", 5)
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_read_ubx_frame_at_rejects_missing_sync_pair():
    """
    Behavior under test: read ubx frame at rejects missing sync pair.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        read_ubx_frame_at(b"\x00\x62\x01", 0)
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_read_ubx_frame_at_reads_recorded_sample_frame():
    """
    Behavior under test: read ubx frame at reads recorded sample frame.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    sample_bytes = SAMPLE_PATH.read_bytes()
    first_sync = sample_bytes.find(b"\xb5\x62")
    frame, next_offset = read_ubx_frame_at(sample_bytes, first_sync)
    assert frame is not None
    assert (frame.msg_class, frame.msg_id) in {(0x02, 0x15), (0x02, 0x13)}
    assert next_offset == first_sync + len(frame.payload) + 8
