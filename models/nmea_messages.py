"""
Field decoding of NMEA 0183 GGA sentences into a geodetic fix, and the receiver status lines of the firmware.

Module Metadata
---------------
Layer          : models
Domain / Units : WGS84 geodetic position (deg, m); receiver counters (frames, KB/s)
Timing         : periodic real-time, once per received line (about 10 lines per second)
Depends On     : core.nmea_checksum
"""

import re
from dataclasses import dataclass
from typing import Final

from core.nmea_checksum import CHECKSUM_DELIM_CHAR, nmea_sentence_is_valid

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, GGA sentence formatter]
GGA_FORMATTER_ND: Final[str] = "GGA"

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, GGA holds 15 data fields after the address]
GGA_FIELD_COUNT_ND: Final[int] = 15

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, field positions of GGA after the address]
GGA_EW_FIELD_ND: Final[int] = 5

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, quality indicator field]
GGA_QUALITY_FIELD_ND: Final[int] = 6

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, satellites-in-use field]
GGA_SATS_FIELD_ND: Final[int] = 7

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, HDOP field]
GGA_HDOP_FIELD_ND: Final[int] = 8

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, altitude above MSL field]
GGA_ALT_FIELD_ND: Final[int] = 9

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, geoid separation field]
GGA_GEOID_FIELD_ND: Final[int] = 11

# [UNIT: deg] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 6.3, latitude ddmm.mm has two degree digits]
LAT_DEG_DIGITS_ND: Final[int] = 2

# [UNIT: deg] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 6.3, longitude dddmm.mm has three degree digits]
LON_DEG_DIGITS_ND: Final[int] = 3

# [UNIT: min] [REF: ISO 80000-3:2019, Sec. 3-5, one degree is sixty minutes of arc]
MIN_PER_DEG_ND: Final[float] = 60.0

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 6.3, hemisphere letters; south and west are negative]
HEMISPHERE_SIGN_ND: Final[dict[str, float]] = {"N": 1.0, "S": -1.0, "E": 1.0, "W": -1.0}

# [UNIT: deg] [REF: NIMA TR8350.2, 3rd Ed., 2000, Sec. 2, latitude range of WGS84]
LAT_LIMIT_DEG: Final[float] = 90.0

# [UNIT: ND] [REF: LIGHTHOUSE_GNSSReciever.ino, printStatus, one line per receiver]
STATUS_LINE_PATTERN: Final[str] = r"^GPS(\d)\s*\|\s*VALID:(\d+)\s+BAD:(\d+)\s*\|\s*KB/s:([0-9.]+)\s*$"

# [UNIT: ND] [REF: LIGHTHOUSE_GNSSReciever.ino, TOTAL_GPS, receivers on the board]
RECEIVER_COUNT_ND: Final[int] = 5


@dataclass(frozen=True)
class GgaFix:
    """
    Position fix carried by one GGA sentence.

    Parameters
    ----------
    utc_time_text : str
        UTC time field hhmmss.ss as sent. [Unit: ND] [Domain: UTC] [Range: N/A]
    lat_deg : float
        Geodetic latitude. [Unit: deg] [Domain: WGS84] [Range: -90.0, 90.0]
    lon_deg : float
        Geodetic longitude. [Unit: deg] [Domain: WGS84] [Range: -180.0, 180.0]
    quality_nd : int
        0 invalid, 1 GNSS, 2 DGNSS, 4 RTK fixed, 5 RTK float. [Unit: ND] [Domain: Scalar] [Range: 0, 8]
    sat_count_nd : int
        Satellites in use. [Unit: ND] [Domain: Scalar] [Range: 0, 99]
    hdop_nd : float
        Horizontal dilution of precision. [Unit: ND] [Domain: Scalar] [Range: 0.0, 99.9]
    height_msl_m : float
        Antenna height above mean sea level. [Unit: m] [Domain: WGS84 orthometric] [Range: -1000.0, 50000.0]
    geoid_sep_m : float
        Ellipsoid height minus MSL height, 0.0 when the field is empty. [Unit: m] [Domain: WGS84]
        [Range: -120.0, 120.0]
    """

    utc_time_text: str
    lat_deg: float
    lon_deg: float
    quality_nd: int
    sat_count_nd: int
    hdop_nd: float
    height_msl_m: float
    geoid_sep_m: float


@dataclass(frozen=True)
class ReceiverCounters:
    """
    Counters from one firmware status line.

    Parameters
    ----------
    receiver_index_nd : int
        Zero-based receiver index (GPS1 is 0). [Unit: ND] [Domain: Scalar] [Range: 0, 4]
    valid_frames_nd : int
        UBX frames framed since boot. [Unit: frames] [Domain: Scalar] [Range: 0, 4294967295]
    bad_frames_nd : int
        UBX frames rejected since boot. [Unit: frames] [Domain: Scalar] [Range: 0, 4294967295]
    rate_kbps : float
        Value the firmware prints as KB/s. [Unit: KB/s] [Domain: Scalar] [Range: 0.0, 1.0e7]
    """

    receiver_index_nd: int
    valid_frames_nd: int
    bad_frames_nd: int
    rate_kbps: float


def decode_gga(sentence_line: str) -> GgaFix | None:
    """
    GgaFix from one GGA sentence, or None for a valid sentence of another type or with no position.

    Parameters
    ----------
    sentence_line : str
        One NMEA line with its checksum. [Unit: ND] [Domain: ASCII text] [Range: N/A]

    Returns
    -------
    GgaFix | None
        The fix, or None when the line is not GGA or its position fields are empty. [Unit: see GgaFix]
        [Domain: WGS84] Latitude of a returned fix lies in [-90, 90].

    Raises
    ------
    ValueError
        If the checksum does not match, or a GGA line holds fewer than GGA_FIELD_COUNT_ND fields.
    ArithmeticError
        If the decoded latitude lies outside [-90, 90] degrees.

    Notes
    -----
    Pre-conditions: the line was split from the stream on line breaks.
    Post-conditions: southern latitudes and western longitudes are negative.
    Complexity: O(n) time and space in line length.
    References: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38.
    """
    if not nmea_sentence_is_valid(sentence_line):
        raise ValueError(
            f"[nmea_messages.decode_gga]: Line {sentence_line.strip()!r} fails its NMEA checksum. "
            "This occurred because serial bytes were lost or changed in transit. "
            "To resolve this, drop the line and count it as a bad sentence."
        )
    fields = sentence_line.strip()[1:].split(CHECKSUM_DELIM_CHAR)[0].split(",")
    if not fields[0].endswith(GGA_FORMATTER_ND):
        return None
    if len(fields) < GGA_FIELD_COUNT_ND:
        raise ValueError(
            f"[nmea_messages.decode_gga]: GGA line holds {len(fields)} fields, below "
            f"GGA_FIELD_COUNT_ND={GGA_FIELD_COUNT_ND}. This occurred because the talker sends a truncated GGA. "
            "To resolve this, enable the full GGA sentence in the receiver configuration."
        )
    required_fields = (2, 4, GGA_QUALITY_FIELD_ND, GGA_SATS_FIELD_ND, GGA_HDOP_FIELD_ND, GGA_ALT_FIELD_ND)
    if not all(fields[idx] for idx in required_fields):
        return None
    # [SPEC-REF]: NMEA 0183 Standard v4.11, 2018, Sec. 6.3 and 8.3.38, ddmm.mmmm and dddmm.mmmm fields.
    # [DOMAIN]: degrees plus decimal minutes of arc to signed decimal degrees, WGS84.
    lat_text = fields[2]
    lon_text = fields[4]
    lat_abs_deg = float(lat_text[:LAT_DEG_DIGITS_ND]) + float(lat_text[LAT_DEG_DIGITS_ND:]) / MIN_PER_DEG_ND
    lon_abs_deg = float(lon_text[:LON_DEG_DIGITS_ND]) + float(lon_text[LON_DEG_DIGITS_ND:]) / MIN_PER_DEG_ND
    lat_deg = HEMISPHERE_SIGN_ND.get(fields[3], 1.0) * lat_abs_deg
    lon_deg = HEMISPHERE_SIGN_ND.get(fields[GGA_EW_FIELD_ND], 1.0) * lon_abs_deg
    if abs(lat_deg) > LAT_LIMIT_DEG:
        raise ArithmeticError(
            f"[nmea_messages.decode_gga]: Latitude lat_deg={lat_deg:.9e} exceeds LAT_LIMIT_DEG={LAT_LIMIT_DEG}. "
            "This occurred because the latitude field is not in ddmm.mmmm form. "
            "To resolve this, set the receiver NMEA output to standard high-precision mode."
        )
    return GgaFix(
        utc_time_text=fields[1],
        lat_deg=lat_deg,
        lon_deg=lon_deg,
        quality_nd=int(fields[GGA_QUALITY_FIELD_ND]),
        sat_count_nd=int(fields[GGA_SATS_FIELD_ND]),
        hdop_nd=float(fields[GGA_HDOP_FIELD_ND]),
        height_msl_m=float(fields[GGA_ALT_FIELD_ND]),
        geoid_sep_m=float(fields[GGA_GEOID_FIELD_ND] or 0.0),
    )


def decode_status_line(text_line: str) -> ReceiverCounters | None:
    """
    ReceiverCounters from one firmware status line, or None when the line is not a receiver line.

    Parameters
    ----------
    text_line : str
        One line of the firmware text output. [Unit: ND] [Domain: ASCII text] [Range: N/A]

    Returns
    -------
    ReceiverCounters | None
        Counters for one receiver, or None. [Unit: see ReceiverCounters] [Domain: Scalar]
        receiver_index_nd of a returned value lies in [0, RECEIVER_COUNT_ND - 1].

    Raises
    ------
    ValueError
        If a receiver line names a receiver outside GPS1 to GPS5, or the line holds an inner line break.

    Notes
    -----
    Pre-conditions: the line was split from the stream on line breaks.
    Post-conditions: counters are non-negative.
    Complexity: O(n) time in line length, O(1) auxiliary space.
    References: LIGHTHOUSE_GNSSReciever.ino, printStatus.
    """
    if "\n" in text_line.strip():
        raise ValueError(
            f"[nmea_messages.decode_status_line]: Line {text_line!r} holds an inner line break. "
            "This occurred because the stream was not split on line breaks. "
            "To resolve this, split the received text with splitlines before decoding."
        )
    line_match = re.match(STATUS_LINE_PATTERN, text_line.strip())
    if line_match is None:
        return None
    receiver_index_nd = int(line_match.group(1)) - 1
    if not 0 <= receiver_index_nd < RECEIVER_COUNT_ND:
        raise ValueError(
            f"[nmea_messages.decode_status_line]: Receiver index {receiver_index_nd} is outside "
            f"[0, {RECEIVER_COUNT_ND - 1}]. This occurred because the firmware TOTAL_GPS differs from "
            "RECEIVER_COUNT_ND. To resolve this, match RECEIVER_COUNT_ND to the firmware TOTAL_GPS."
        )
    return ReceiverCounters(
        receiver_index_nd=receiver_index_nd,
        valid_frames_nd=int(line_match.group(2)),
        bad_frames_nd=int(line_match.group(3)),
        rate_kbps=float(line_match.group(4)),
    )
