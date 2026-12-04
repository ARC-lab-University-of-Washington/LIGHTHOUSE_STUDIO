"""
Byte builders shared by the unit tests: UBX frames, LAB-SPEC-002 frames, GGA lines, and the message check.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte sequences; WGS84 deg; UTC calendar fields
Timing         : offline
Depends On     : core.nmea_checksum, core.ubx_frame, core.lhs_frame
"""

import re
import struct

from core.lhs_frame import LHS_PREAMBLE_BYTES
from core.nmea_checksum import nmea_xor_checksum
from core.ubx_frame import fletcher8_checksum

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.4, three-sentence message pattern]
MESSAGE_PATTERN = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+$"


def message_follows_standard(raised: BaseException) -> bool:
    """
    Whether an exception message has the three sentences LAB-CODE-001 Section 10 requires.

    Parameters
    ----------
    raised : BaseException
        Exception caught by a test. [Unit: ND] [Domain: exception] [Range: N/A]

    Returns
    -------
    bool
        True when the message matches MESSAGE_PATTERN. [Unit: ND] [Domain: Flag]

    Raises
    ------
    TypeError
        If raised cannot be turned into text.
    """
    return re.match(MESSAGE_PATTERN, str(raised), re.S) is not None


def ubx_frame_bytes(msg_class: int, msg_id: int, payload: bytes) -> bytes:
    """
    Complete UBX frame with a correct checksum.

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


def nav_pvt_payload(lat_deg: float, lon_deg: float, carrier_nd: int, utc_fields: tuple[int, ...]) -> bytes:
    """
    UBX-NAV-PVT payload: 3D fix, 24 satellites, hAcc 14 mm, MSL height 40 m, ellipsoid height 20 m.

    Parameters
    ----------
    lat_deg : float
        Latitude. [Unit: deg] [Domain: WGS84] [Range: -214.0, 214.0]
    lon_deg : float
        Longitude. [Unit: deg] [Domain: WGS84] [Range: -180.0, 180.0]
    carrier_nd : int
        Carrier solution: 0 none, 1 float, 2 fixed. [Unit: ND] [Domain: Scalar] [Range: 0, 3]
    utc_fields : tuple[int, ...]
        (year, month, day, hour, minute, second, valid byte). [Unit: calendar] [Domain: UTC] [Range: N/A]

    Returns
    -------
    bytes
        Payload, 92 bytes. [Unit: bytes] [Domain: byte sequence]

    Raises
    ------
    struct.error
        If a field does not fit its width.
    """
    payload = bytearray(92)
    struct.pack_into("<IHBBBBBB", payload, 0, 500000, *utc_fields)
    struct.pack_into("<BBBBiiiiII12xii", payload, 20, 3, carrier_nd << 6, 0, 24, round(lon_deg * 1e7),
                     round(lat_deg * 1e7), 20000, 40000, 14, 20, 1200, 9000000)
    return bytes(payload)


def lhs_frame_bytes(frame_type: int, source_index: int, sequence_nd: int, payload: bytes) -> bytes:
    """
    Complete LAB-SPEC-002 frame with a correct checksum.

    Parameters
    ----------
    frame_type : int
        Type byte. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    source_index : int
        Receiver or IMU index. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    sequence_nd : int
        Frame counter. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    payload : bytes
        Payload. [Unit: bytes] [Domain: byte sequence] [Range: N/A]

    Returns
    -------
    bytes
        Frame. [Unit: bytes] [Domain: byte sequence] Length is payload plus 11.

    Raises
    ------
    struct.error
        If a header field does not fit its width.
    """
    body = struct.pack("<BBBH", frame_type, source_index, sequence_nd, len(payload)) + payload
    return LHS_PREAMBLE_BYTES + body + bytes(fletcher8_checksum(body))


def gga_line(lat_field: str, hdop_field: str, quality_field: str) -> str:
    """
    GGA sentence at 122 deg W with 10 satellites, height 10 m and geoid separation -20 m, checksum included.

    Parameters
    ----------
    lat_field : str
        Latitude as ddmm.mmmm. [Unit: deg and min] [Domain: WGS84] [Range: N/A]
    hdop_field : str
        HDOP field text. [Unit: ND] [Domain: text] [Range: N/A]
    quality_field : str
        Quality indicator text. [Unit: ND] [Domain: text] [Range: N/A]

    Returns
    -------
    str
        Sentence without a line ending. [Unit: ND] [Domain: ASCII text]

    Raises
    ------
    ValueError
        If a field holds a non-ASCII character.
    """
    body = f"GNGGA,000001.00,{lat_field},N,12200.00000000,W,{quality_field},10,{hdop_field},10.000,M,-20.000,M,,"
    return f"${body}*{nmea_xor_checksum(body)}"


def board_stream_bytes() -> bytes:
    """
    One second of a LAB-SPEC-002 stream near Makai pier: INFO, LOG, five receivers, two IMUs, STATUS, a plain
    text line and a closing LOG, with sequence numbers 0 to 10.

    Returns
    -------
    bytes
        Eleven frames and one unframed text line. [Unit: bytes] [Domain: byte sequence]

    Raises
    ------
    struct.error
        If a field does not fit its width.
    """
    utc_fields = (2026, 12, 3, 20, 0, 0, 3)
    frames = [lhs_frame_bytes(0x05, 0, 0, b"proto=1\nfw=0.4.0\nhw=LIGHTHOUSEv3\nsession=\n"),
              lhs_frame_bytes(0x06, 0, 1, b"[SD] Mounted at /fs")]
    for receiver_idx in range(5):
        pvt_payload = nav_pvt_payload(21.3196 + receiver_idx * 1e-7, -157.6665, 2, utc_fields)
        frames.append(lhs_frame_bytes(0x01, receiver_idx, 2 + receiver_idx, ubx_frame_bytes(0x01, 0x07, pvt_payload)))
    for imu_idx in range(2):
        imu_payload = struct.pack("<I9h", 1000, 1, 2, 16384, 4, 5, 6, 7, 8, 9)
        frames.append(lhs_frame_bytes(0x03, imu_idx, 7 + imu_idx, imu_payload))
    status_fields = (123456, 0x0B, 30000, 1000, 1001, 1002, 1003, 1004, 0, 1, 0, 0, 2, 12340, 12341, 3)
    frames.append(lhs_frame_bytes(0x04, 0, 9, struct.pack("<IBxI5I5H2II", *status_fields)))
    frames.append(b"bring-up text line\n")
    frames.append(lhs_frame_bytes(0x06, 0, 10, b"done"))
    return b"".join(frames)
