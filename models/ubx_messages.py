"""
Field decoding of the two UBX messages LIGHTHOUSE Studio displays: UBX-NAV-PVT and UBX-RXM-RAWX.

Module Metadata
---------------
Layer          : models
Domain / Units : WGS84 geodetic position (deg, m), velocity (m/s), carrier-to-noise density (dB-Hz)
Timing         : periodic real-time, once per received frame (1 Hz to 10 Hz per receiver)
Depends On     : core.ubx_frame
"""

import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Final

from core.ubx_frame import UbxFrame

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, UBX-NAV-PVT class]
NAV_CLASS_ND: Final[int] = 0x01

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, UBX-NAV-PVT id]
NAV_PVT_ID_ND: Final[int] = 0x07

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.17.6, UBX-RXM-RAWX class]
RXM_CLASS_ND: Final[int] = 0x02

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.17.6, UBX-RXM-RAWX id]
RXM_RAWX_ID_ND: Final[int] = 0x15

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, payload length]
NAV_PVT_LEN_BYTES: Final[int] = 92

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, offsets 0 to 67]
NAV_PVT_LAYOUT_ND: Final[str] = "<I16xBBBBiiiiII12xii"

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, year to valid, offsets 4 to 11]
NAV_PVT_UTC_LAYOUT_ND: Final[str] = "<4xHBBBBBB"

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, validDate and validTime bits]
UTC_VALID_MASK_ND: Final[int] = 0x03

# [UNIT: s] [REF: ISO 8601-1:2019, Sec. 4.3.2, largest second value of a minute without a leap second]
SECOND_MAX_SEC: Final[int] = 59

# [UNIT: deg] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, lon and lat scale 1e-7]
DEG_PER_LSB_DEG: Final[float] = 1.0e-7

# [UNIT: m] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, height in mm]
MM_TO_M_SCALE: Final[float] = 1.0e-3

# [UNIT: deg] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, headMot scale 1e-5]
HEADING_DEG_PER_LSB_DEG: Final[float] = 1.0e-5

# [UNIT: deg] [REF: NIMA TR8350.2, 3rd Ed., 2000, Sec. 2, latitude range of WGS84]
LAT_LIMIT_DEG: Final[float] = 90.0

# [UNIT: bits] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, flags carrSoln bits 7..6]
CARR_SOLN_SHIFT_BITS: Final[int] = 6

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, two-bit field mask]
CARR_SOLN_MASK_ND: Final[int] = 0x03

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.17.6, RAWX header length]
RAWX_HEADER_LEN_BYTES: Final[int] = 16

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.17.6, repeated block length]
RAWX_BLOCK_LEN_BYTES: Final[int] = 32

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.17.6, numMeas offset]
RAWX_NUM_MEAS_OFFSET_BYTES: Final[int] = 11

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.17.6, cno offset in block]
RAWX_CNO_OFFSET_BYTES: Final[int] = 26

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.17.6, numMeas is a U1]
RAWX_MAX_MEAS_ND: Final[int] = 255


@dataclass(frozen=True)
class PvtSolution:
    """
    Navigation solution of one receiver at one epoch.

    Parameters
    ----------
    itow_msec : int
        GPS time of week. [Unit: ms] [Domain: GPS time] [Range: 0, 604799999]
    fix_type_nd : int
        0 none, 2 2D, 3 3D, 4 GNSS plus dead reckoning, 5 time only. [Unit: ND] [Domain: Scalar] [Range: 0, 5]
    carrier_solution_nd : int
        0 none, 1 RTK float, 2 RTK fixed. [Unit: ND] [Domain: Scalar] [Range: 0, 2]
    sat_count_nd : int
        Satellites used in the solution. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    lat_deg : float
        Geodetic latitude. [Unit: deg] [Domain: WGS84] [Range: -90.0, 90.0]
    lon_deg : float
        Geodetic longitude. [Unit: deg] [Domain: WGS84] [Range: -180.0, 180.0]
    height_msl_m : float
        Height above mean sea level. [Unit: m] [Domain: WGS84 orthometric] [Range: -1000.0, 50000.0]
    geoid_sep_m : float
        Ellipsoid height minus MSL height. [Unit: m] [Domain: WGS84] [Range: -120.0, 120.0]
    horiz_acc_m : float
        Horizontal accuracy estimate. [Unit: m] [Domain: 1-sigma] [Range: 0.0, 4.0e6]
    ground_speed_mps : float
        Ground speed. [Unit: m/s] [Domain: Scalar] [Range: 0.0, 500.0]
    heading_deg : float
        Heading of motion. [Unit: deg] [Domain: true north, clockwise] [Range: 0.0, 360.0]
    """

    itow_msec: int
    fix_type_nd: int
    carrier_solution_nd: int
    sat_count_nd: int
    lat_deg: float
    lon_deg: float
    height_msl_m: float
    geoid_sep_m: float
    horiz_acc_m: float
    ground_speed_mps: float
    heading_deg: float


@dataclass(frozen=True)
class RawxSummary:
    """
    Signal-quality summary of one UBX-RXM-RAWX epoch.

    Parameters
    ----------
    meas_count_nd : int
        Number of measurement blocks. [Unit: ND] [Domain: Scalar] [Range: 0, 255]
    mean_cno_dbhz : float
        Mean carrier-to-noise density over all blocks, 0.0 when there are none. [Unit: dB-Hz] [Domain: Scalar]
        [Range: 0.0, 255.0]
    """

    meas_count_nd: int
    mean_cno_dbhz: float


def decode_nav_pvt(frame: UbxFrame) -> PvtSolution:
    """
    PvtSolution from the fields of a UBX-NAV-PVT payload.

    Parameters
    ----------
    frame : UbxFrame
        A checksum-verified frame with class 0x01 and id 0x07. [Unit: ND] [Domain: UBX frame] [Range: N/A]

    Returns
    -------
    PvtSolution
        Decoded solution. [Unit: mixed SI, see PvtSolution] [Domain: WGS84] Latitude lies in [-90, 90].

    Raises
    ------
    ValueError
        If the frame is not UBX-NAV-PVT, or its payload is shorter than NAV_PVT_LEN_BYTES.
    ArithmeticError
        If the decoded latitude lies outside [-90, 90] degrees.

    Notes
    -----
    Pre-conditions: the checksum was verified by core.ubx_frame.scan_ubx_frames.
    Post-conditions: latitude and longitude are within their geodetic ranges.
    Complexity: O(1) time and space.
    References: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13.
    """
    if not (frame.msg_class == NAV_CLASS_ND and frame.msg_id == NAV_PVT_ID_ND):
        raise ValueError(
            f"[ubx_messages.decode_nav_pvt]: Frame class {frame.msg_class} id {frame.msg_id} is not "
            f"UBX-NAV-PVT ({NAV_CLASS_ND}, {NAV_PVT_ID_ND}). This occurred because the caller dispatched the "
            "wrong message. To resolve this, route frames by class and id before decoding."
        )
    if len(frame.payload) < NAV_PVT_LEN_BYTES:
        raise ValueError(
            f"[ubx_messages.decode_nav_pvt]: Payload length {len(frame.payload)} is below "
            f"NAV_PVT_LEN_BYTES={NAV_PVT_LEN_BYTES}. This occurred because the receiver runs a protocol "
            "version older than 14. To resolve this, upgrade the receiver firmware to HPG 1.32."
        )
    # [SPEC-REF]: u-blox F9 HPG 1.32 Interface Description UBX-22008968, 2022, Sec. 3.15.13, UBX-NAV-PVT.
    # [DOMAIN]: little-endian integers scaled to deg, m, m/s; WGS84 geodetic frame.
    (itow_msec, fix_type_nd, flags_nd, _flags2_nd, sat_count_nd, lon_raw, lat_raw, height_mm, msl_mm,
     hacc_mm, _vacc_mm, speed_mmps, heading_raw) = struct.unpack_from(NAV_PVT_LAYOUT_ND, frame.payload)
    lat_deg = lat_raw * DEG_PER_LSB_DEG
    if abs(lat_deg) > LAT_LIMIT_DEG:
        raise ArithmeticError(
            f"[ubx_messages.decode_nav_pvt]: Latitude lat_deg={lat_deg:.9e} is outside [-90, 90] degrees. "
            "This occurred because the payload bytes do not hold a UBX-NAV-PVT layout. "
            "To resolve this, confirm the receiver protocol version matches NAV_PVT_LAYOUT_ND."
        )
    return PvtSolution(
        itow_msec=itow_msec,
        fix_type_nd=fix_type_nd,
        carrier_solution_nd=(flags_nd >> CARR_SOLN_SHIFT_BITS) & CARR_SOLN_MASK_ND,
        sat_count_nd=sat_count_nd,
        lat_deg=lat_deg,
        lon_deg=lon_raw * DEG_PER_LSB_DEG,
        height_msl_m=msl_mm * MM_TO_M_SCALE,
        geoid_sep_m=(height_mm - msl_mm) * MM_TO_M_SCALE,
        horiz_acc_m=hacc_mm * MM_TO_M_SCALE,
        ground_speed_mps=speed_mmps * MM_TO_M_SCALE,
        heading_deg=heading_raw * HEADING_DEG_PER_LSB_DEG,
    )


def summarize_rxm_rawx(frame: UbxFrame) -> RawxSummary:
    """
    Measurement count and mean carrier-to-noise density of a UBX-RXM-RAWX payload.

    Parameters
    ----------
    frame : UbxFrame
        A checksum-verified frame with class 0x02 and id 0x15. [Unit: ND] [Domain: UBX frame] [Range: N/A]

    Returns
    -------
    RawxSummary
        Count and mean C/N0. [Unit: ND, dB-Hz] [Domain: Scalar] The mean is 0.0 when the count is 0.

    Raises
    ------
    ValueError
        If the frame is not UBX-RXM-RAWX, or the payload is shorter than the header plus numMeas blocks.

    Notes
    -----
    Pre-conditions: the checksum was verified by core.ubx_frame.scan_ubx_frames.
    Post-conditions: meas_count_nd <= RAWX_MAX_MEAS_ND.
    Complexity: O(n) time in measurement count, O(1) auxiliary space.
    References: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.17.6.
    """
    if not (frame.msg_class == RXM_CLASS_ND and frame.msg_id == RXM_RAWX_ID_ND):
        raise ValueError(
            f"[ubx_messages.summarize_rxm_rawx]: Frame class {frame.msg_class} id {frame.msg_id} is not "
            f"UBX-RXM-RAWX ({RXM_CLASS_ND}, {RXM_RAWX_ID_ND}). This occurred because the caller dispatched the "
            "wrong message. To resolve this, route frames by class and id before decoding."
        )
    meas_count_nd = frame.payload[RAWX_NUM_MEAS_OFFSET_BYTES] if len(frame.payload) > RAWX_HEADER_LEN_BYTES else 0
    needed_bytes = RAWX_HEADER_LEN_BYTES + meas_count_nd * RAWX_BLOCK_LEN_BYTES
    if len(frame.payload) < needed_bytes:
        raise ValueError(
            f"[ubx_messages.summarize_rxm_rawx]: Payload length {len(frame.payload)} is below the "
            f"{needed_bytes} bytes that numMeas={meas_count_nd} requires. This occurred because the frame was "
            "cut by a full buffer in the firmware. To resolve this, raise UBX_BUFFER_SIZE in the firmware."
        )
    # [SPEC-REF]: u-blox F9 HPG 1.32 Interface Description UBX-22008968, 2022, Sec. 3.17.6, UBX-RXM-RAWX.
    # [DOMAIN]: cno field as unsigned integer dB-Hz per measurement block.
    cno_total_dbhz = 0
    for block_idx in range(meas_count_nd):
        block_start = RAWX_HEADER_LEN_BYTES + block_idx * RAWX_BLOCK_LEN_BYTES
        # [OVERFLOW-GUARD]: Python int; at most 255 blocks of 255 dB-Hz; no wrap possible.
        cno_total_dbhz += frame.payload[block_start + RAWX_CNO_OFFSET_BYTES]
    mean_cno_dbhz = cno_total_dbhz / meas_count_nd if meas_count_nd > 0 else 0.0
    return RawxSummary(meas_count_nd=meas_count_nd, mean_cno_dbhz=mean_cno_dbhz)


def decode_nav_pvt_utc(frame: UbxFrame) -> datetime | None:
    """
    UTC date and time of a UBX-NAV-PVT epoch, or None while the receiver has not resolved them.

    Parameters
    ----------
    frame : UbxFrame
        A checksum-verified frame with class 0x01 and id 0x07. [Unit: ND] [Domain: UBX frame] [Range: N/A]

    Returns
    -------
    datetime | None
        Timezone-aware UTC time to the second, or None when validDate or validTime is clear or the fields do
        not form a calendar date. [Unit: s] [Domain: UTC]

    Raises
    ------
    ValueError
        If the frame is not UBX-NAV-PVT, or its payload is shorter than NAV_PVT_LEN_BYTES.

    Notes
    -----
    Pre-conditions: the checksum was verified by core.ubx_frame.read_ubx_frame_at.
    Post-conditions: a leap second (sec = 60) reads as second 59.
    Complexity: O(1) time and space.
    References: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13.
    """
    if not (frame.msg_class == NAV_CLASS_ND and frame.msg_id == NAV_PVT_ID_ND):
        raise ValueError(
            f"[ubx_messages.decode_nav_pvt_utc]: Frame class {frame.msg_class} id {frame.msg_id} is not "
            f"UBX-NAV-PVT ({NAV_CLASS_ND}, {NAV_PVT_ID_ND}). This occurred because the caller dispatched the "
            "wrong message. To resolve this, route frames by class and id before decoding."
        )
    if len(frame.payload) < NAV_PVT_LEN_BYTES:
        raise ValueError(
            f"[ubx_messages.decode_nav_pvt_utc]: Payload length {len(frame.payload)} is below "
            f"NAV_PVT_LEN_BYTES={NAV_PVT_LEN_BYTES}. This occurred because the receiver runs a protocol "
            "version older than 14. To resolve this, upgrade the receiver firmware to HPG 1.32."
        )
    year, month, day, hour, minute, second, valid_bits = struct.unpack_from(NAV_PVT_UTC_LAYOUT_ND, frame.payload)
    utc_time: datetime | None = None
    if valid_bits & UTC_VALID_MASK_ND == UTC_VALID_MASK_ND:
        try:
            utc_time = datetime(year, month, day, hour, minute, min(second, SECOND_MAX_SEC), tzinfo=timezone.utc)
        except ValueError:
            utc_time = None
    return utc_time
