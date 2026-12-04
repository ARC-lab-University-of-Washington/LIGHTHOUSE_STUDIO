"""
Locate and checksum u-blox UBX binary frames inside a raw byte buffer.

Module Metadata
---------------
Layer          : core
Domain / Units : byte sequences; frame offsets and lengths in bytes
Timing         : periodic real-time, called once per serial read (about 10 Hz), O(n) in frame length
Depends On     : standard library only
"""

from dataclasses import dataclass
from typing import Final

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.2, sync char 1]
UBX_SYNC_FIRST_BYTES: Final[int] = 0xB5

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.2, sync char 2]
UBX_SYNC_SECOND_BYTES: Final[int] = 0x62

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.2, header length]
UBX_HEADER_LEN_BYTES: Final[int] = 6

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.2, header plus checksum]
UBX_OVERHEAD_LEN_BYTES: Final[int] = 8

# [UNIT: bytes] [REF: LIGHTHOUSE_GNSSReciever.ino, UBX_BUFFER_SIZE, firmware payload limit]
UBX_MAX_PAYLOAD_BYTES: Final[int] = 2048

# [UNIT: bytes] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 3, longest checksummed span, rounded up to 4096]
FLETCHER_MAX_SPAN_BYTES: Final[int] = 4096

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.4, 8-bit modulus]
BYTE_MASK_ND: Final[int] = 0xFF


@dataclass(frozen=True)
class UbxFrame:
    """
    One checksum-verified UBX frame.

    Parameters
    ----------
    msg_class : int
        UBX message class byte. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    msg_id : int
        UBX message id byte. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    payload : bytes
        Message payload without header or checksum. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
    """

    msg_class: int
    msg_id: int
    payload: bytes


def fletcher8_checksum(frame_body: bytes) -> tuple[int, int]:
    """
    8-bit Fletcher checksum pair (CK_A, CK_B) over a UBX class, id, length and payload span.

    Parameters
    ----------
    frame_body : bytes
        Bytes from the class field through the last payload byte. [Unit: bytes] [Domain: byte sequence]
        [Range: N/A]

    Returns
    -------
    tuple[int, int]
        (ck_a, ck_b). [Unit: ND] [Domain: Scalar pair] Each element lies in [0, 255].

    Raises
    ------
    ValueError
        If frame_body is shorter than the 4-byte class, id and length span, or longer than the
        FLETCHER_MAX_SPAN_BYTES.

    Notes
    -----
    Pre-conditions: none beyond the type.
    Post-conditions: both sums are reduced modulo 256.
    Complexity: O(n) time, O(1) auxiliary space.
    References: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.4.
    """
    if len(frame_body) < 4:
        raise ValueError(
            f"[ubx_frame.fletcher8_checksum]: frame_body length {len(frame_body)} is below the 4-byte class, id "
            "and length span. This occurred because the slice was taken before the header arrived. "
            "To resolve this, wait for UBX_HEADER_LEN_BYTES bytes before checksumming."
        )
    if len(frame_body) > FLETCHER_MAX_SPAN_BYTES:
        raise ValueError(
            f"[ubx_frame.fletcher8_checksum]: frame_body length {len(frame_body)} exceeds "
            f"FLETCHER_MAX_SPAN_BYTES={FLETCHER_MAX_SPAN_BYTES}. "
            "This occurred because the length field was read from a corrupted frame. "
            "To resolve this, reject frames whose length field exceeds the payload limit of the protocol."
        )
    # [SPEC-REF]: u-blox F9 HPG 1.32 Interface Description UBX-22008968, 2022, Sec. 3.4, 8-bit Fletcher algorithm.
    # [DOMAIN]: unsigned 8-bit integers, modulo 256 arithmetic.
    ck_a = 0
    ck_b = 0
    for byte_nd in frame_body:
        # [OVERFLOW-GUARD]: unsigned 8-bit; wraps every byte; masked to 0xFF on every addition.
        ck_a = (ck_a + byte_nd) & BYTE_MASK_ND
        ck_b = (ck_b + ck_a) & BYTE_MASK_ND
    return ck_a, ck_b


def read_ubx_frame_at(stream_buf: bytes, start_bytes: int) -> tuple[UbxFrame | None, int]:
    """
    The UBX frame that starts at a sync pair, with the offset just past it.

    Parameters
    ----------
    stream_buf : bytes
        Raw bytes as received; may end mid-frame. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
    start_bytes : int
        Offset of the first sync byte. [Unit: bytes] [Domain: Scalar] [Range: 0, len(stream_buf) - 2]

    Returns
    -------
    tuple[UbxFrame | None, int]
        (frame, next_offset_bytes). [Unit: ND, bytes] [Domain: Scalar] A frame with next_offset past it when
        complete and valid; None with next_offset = start_bytes when the frame is still incomplete; None with
        next_offset = start_bytes + 2 when the length field or the checksum is bad.

    Raises
    ------
    ValueError
        If start_bytes is outside the buffer, or the bytes at start_bytes are not the UBX sync pair.

    Notes
    -----
    Pre-conditions: the caller located the sync pair.
    Post-conditions: next_offset >= start_bytes.
    Complexity: O(n) time in payload length, O(n) space for the payload copy.
    References: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.2.
    """
    if not 0 <= start_bytes < len(stream_buf) - 1:
        raise ValueError(
            f"[ubx_frame.read_ubx_frame_at]: start_bytes={start_bytes} is outside [0, {len(stream_buf) - 2}]. "
            "This occurred because the caller passed an offset past the buffer end. "
            "To resolve this, locate the sync pair inside the buffer before reading."
        )
    sync_pair = (stream_buf[start_bytes], stream_buf[start_bytes + 1])
    if sync_pair != (UBX_SYNC_FIRST_BYTES, UBX_SYNC_SECOND_BYTES):
        raise ValueError(
            f"[ubx_frame.read_ubx_frame_at]: Bytes {sync_pair} at start_bytes={start_bytes} are not the UBX sync "
            "pair. This occurred because the caller did not locate the sync pair first. "
            "To resolve this, search for UBX_SYNC_FIRST_BYTES followed by UBX_SYNC_SECOND_BYTES."
        )
    if start_bytes + UBX_HEADER_LEN_BYTES > len(stream_buf):
        return None, start_bytes
    payload_len_bytes = int.from_bytes(stream_buf[start_bytes + 4:start_bytes + UBX_HEADER_LEN_BYTES], "little")
    if payload_len_bytes > UBX_MAX_PAYLOAD_BYTES:
        return None, start_bytes + 2
    body_end = start_bytes + UBX_HEADER_LEN_BYTES + payload_len_bytes
    if body_end + 2 > len(stream_buf):
        return None, start_bytes
    ck_pair = fletcher8_checksum(stream_buf[start_bytes + 2:body_end])
    if ck_pair != (stream_buf[body_end], stream_buf[body_end + 1]):
        return None, start_bytes + 2
    frame = UbxFrame(
        msg_class=stream_buf[start_bytes + 2],
        msg_id=stream_buf[start_bytes + 3],
        payload=bytes(stream_buf[start_bytes + UBX_HEADER_LEN_BYTES:body_end]),
    )
    return frame, body_end + 2
