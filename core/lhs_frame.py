"""
Locate and verify LIGHTHOUSE USB frames (LAB-SPEC-002) inside a raw byte buffer.

Module Metadata
---------------
Layer          : core
Domain / Units : byte sequences; frame offsets and lengths in bytes
Timing         : periodic real-time, called once per frame in a serial read, O(n) in frame length
Depends On     : core.ubx_frame
"""

import struct
from dataclasses import dataclass
from typing import Final

from core.ubx_frame import fletcher8_checksum

# [UNIT: bytes] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 3, preamble AE 54 48 52]
LHS_PREAMBLE_BYTES: Final[bytes] = bytes((0xAE, 0x54, 0x48, 0x52))

# [UNIT: bytes] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 3, preamble through length field]
LHS_HEADER_LEN_BYTES: Final[int] = 9

# [UNIT: bytes] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 3, largest payload, one full UBX frame]
LHS_MAX_PAYLOAD_BYTES: Final[int] = 2056

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 3, type, source, sequence, length after the preamble]
LHS_HEADER_LAYOUT_ND: Final[str] = "<4xBBBH"


@dataclass(frozen=True)
class LhsFrame:
    """
    One checksum-verified LIGHTHOUSE USB frame.

    Parameters
    ----------
    frame_type : int
        Type byte, LAB-SPEC-002 Sec. 4. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    source_index : int
        Receiver or IMU index. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    sequence_nd : int
        Frame counter modulo 256. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    payload : bytes
        Payload without header or checksum. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
    """

    frame_type: int
    source_index: int
    sequence_nd: int
    payload: bytes


def read_lhs_frame_at(link_buf: bytes, start_bytes: int) -> tuple[LhsFrame | None, int]:
    """
    The LIGHTHOUSE USB frame that starts at a preamble, with the offset just past it.

    Parameters
    ----------
    link_buf : bytes
        Raw bytes as received; may end mid-frame. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
    start_bytes : int
        Offset of the first preamble byte. [Unit: bytes] [Domain: Scalar] [Range: 0, len(link_buf) - 4]

    Returns
    -------
    tuple[LhsFrame | None, int]
        (frame, next_offset_bytes). [Unit: ND, bytes] [Domain: Scalar] A frame with next_offset past it when
        complete and valid; None with next_offset = start_bytes when incomplete; None with next_offset past the
        preamble when the length field or the checksum is bad.

    Raises
    ------
    ValueError
        If start_bytes is negative, or the bytes at start_bytes are not the preamble.

    Notes
    -----
    Pre-conditions: the caller located the preamble.
    Post-conditions: next_offset >= start_bytes.
    Complexity: O(n) time in payload length, O(n) space for the payload copy.
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 3.
    """
    if start_bytes < 0:
        raise ValueError(
            f"[lhs_frame.read_lhs_frame_at]: start_bytes={start_bytes} is negative. "
            "This occurred because the caller passed the result of a failed search. "
            "To resolve this, read a frame only where the preamble was found."
        )
    if not link_buf.startswith(LHS_PREAMBLE_BYTES, start_bytes):
        raise ValueError(
            f"[lhs_frame.read_lhs_frame_at]: Bytes at start_bytes={start_bytes} are not the preamble. "
            "This occurred because the caller did not search for LHS_PREAMBLE_BYTES first. "
            "To resolve this, read a frame only where the preamble was found."
        )
    if len(link_buf) - start_bytes < LHS_HEADER_LEN_BYTES:
        return None, start_bytes
    frame_type, source_index, sequence_nd, payload_len = struct.unpack_from(LHS_HEADER_LAYOUT_ND, link_buf, start_bytes)
    past_preamble = start_bytes + len(LHS_PREAMBLE_BYTES)
    frame_end = start_bytes + LHS_HEADER_LEN_BYTES + payload_len + 2
    if payload_len > LHS_MAX_PAYLOAD_BYTES:
        return None, past_preamble
    if frame_end > len(link_buf):
        return None, start_bytes
    if bytes(fletcher8_checksum(link_buf[past_preamble:frame_end - 2])) != link_buf[frame_end - 2:frame_end]:
        return None, past_preamble
    payload = bytes(link_buf[start_bytes + LHS_HEADER_LEN_BYTES:frame_end - 2])
    return LhsFrame(frame_type, source_index, sequence_nd, payload), frame_end
