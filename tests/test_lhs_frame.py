"""
Unit tests of core.lhs_frame: reading one LAB-SPEC-002 frame at a preamble.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte sequences
Timing         : offline
Depends On     : core.lhs_frame, frame_builders, pytest
"""

import struct

import pytest
from frame_builders import lhs_frame_bytes, message_follows_standard

from core.lhs_frame import LHS_PREAMBLE_BYTES, read_lhs_frame_at


def test_read_lhs_frame_at_returns_fields_and_end_offset():
    """
    A complete frame after two stray bytes decodes to its type, source, sequence and payload.

    Raises
    ------
    AssertionError
        If a header field, the payload or the returned offset is wrong.
    """
    frame_bytes = lhs_frame_bytes(0x06, 3, 200, b"hello")
    frame, next_offset = read_lhs_frame_at(b"zz" + frame_bytes, 2)
    assert (frame.frame_type, frame.source_index, frame.sequence_nd, frame.payload) == (0x06, 3, 200, b"hello")
    assert next_offset == 2 + len(frame_bytes)


def test_read_lhs_frame_at_waits_for_missing_bytes():
    """
    A frame cut inside its header, or one byte before its end, is reported as incomplete.

    Raises
    ------
    AssertionError
        If the reader consumes bytes of a frame that has not fully arrived.
    """
    frame_bytes = lhs_frame_bytes(0x06, 0, 1, b"hello")
    assert read_lhs_frame_at(frame_bytes[:6], 0) == (None, 0)
    assert read_lhs_frame_at(frame_bytes[:-1], 0) == (None, 0)


def test_read_lhs_frame_at_skips_preamble_of_corrupt_frame():
    """
    A frame with a wrong checksum is dropped by stepping past its 4-byte preamble.

    Raises
    ------
    AssertionError
        If a corrupt frame is returned or the step is not 4 bytes.
    """
    corrupt = bytearray(lhs_frame_bytes(0x06, 0, 1, b"hello"))
    corrupt[-1] ^= 0xFF
    assert read_lhs_frame_at(bytes(corrupt), 0) == (None, 4)


def test_read_lhs_frame_at_skips_preamble_of_oversize_length():
    """
    A length field above the 2056-byte limit is treated as corruption, not waited for.

    Raises
    ------
    AssertionError
        If the reader waits for 5000 payload bytes.
    """
    oversize = LHS_PREAMBLE_BYTES + struct.pack("<BBBH", 1, 0, 0, 5000)
    assert read_lhs_frame_at(oversize, 0) == (None, 4)


def test_read_lhs_frame_at_rejects_negative_offset():
    """
    A negative start offset raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        read_lhs_frame_at(LHS_PREAMBLE_BYTES, -1)
    assert message_follows_standard(caught.value)


def test_read_lhs_frame_at_rejects_offset_without_preamble():
    """
    A start offset that does not hold the preamble raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        read_lhs_frame_at(bytes(12), 0)
    assert message_follows_standard(caught.value)
