"""
Combine the fixes of the five LIGHTHOUSE receivers into one position and one NMEA GGA sentence.

Module Metadata
---------------
Layer          : runtime
Domain / Units : WGS84 geodetic position (deg, m); 1-sigma horizontal accuracy (m)
Timing         : periodic real-time, once per poll at 5 Hz, O(1) for five receivers
Depends On     : core.nmea_checksum, models.nmea_messages, runtime.stream_decoder
"""

import math
from dataclasses import dataclass
from typing import Final

from core.nmea_checksum import nmea_xor_checksum
from models.nmea_messages import LAT_LIMIT_DEG, MIN_PER_DEG_ND, RECEIVER_COUNT_ND
from runtime.stream_decoder import ReceiverState

# [UNIT: m] [REF: Kaplan & Hegarty, Understanding GPS/GNSS, 3rd Ed., 2017, Table 11.2, single-frequency UERE]
UERE_SIGMA_M: Final[float] = 4.8

# [UNIT: m] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 5, floor that stops one receiver taking all weight]
MIN_SIGMA_M: Final[float] = 0.005

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13, fixType 3 is 3D]
PVT_FIX_3D_ND: Final[int] = 3

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, GGA quality by carrier solution 0, 1, 2]
GGA_QUALITY_BY_CARRIER_ND: Final[tuple[int, int, int]] = (1, 5, 4)

# [UNIT: ms] [REF: IS-GPS-200N, 2022, Sec. 20.3.3.5.2.4, milliseconds per day]
MSEC_PER_DAY_MSEC: Final[int] = 86400000

# [UNIT: ms] [REF: IERS Bulletin C 72, 2026, GPS minus UTC is 18 s]
GPS_MINUS_UTC_MSEC: Final[int] = 18000

# [UNIT: ms] [REF: ISO 80000-3:2019, Sec. 3-7, milliseconds per hour]
MSEC_PER_HOUR_MSEC: Final[int] = 3600000

# [UNIT: ms] [REF: ISO 80000-3:2019, Sec. 3-7, milliseconds per minute]
MSEC_PER_MINUTE_MSEC: Final[int] = 60000

# [UNIT: ms] [REF: ISO 80000-3:2019, Sec. 3-7, milliseconds per second]
MSEC_PER_SEC_MSEC: Final[float] = 1000.0

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, GGA field layout, high-precision minutes]
GGA_TEMPLATE_ND: Final[str] = (
    "GNGGA,{hh:02d}{mm:02d}{ss:05.2f},{lat_d:02d}{lat_m:011.8f},{ns},{lon_d:03d}{lon_m:011.8f},{ew},"
    "{quality},{sats:02d},{hdop:.2f},{alt:.3f},M,{geoid:.3f},M,,"
)


@dataclass(frozen=True)
class FusedFix:
    """
    One fused position for one epoch.

    Parameters
    ----------
    lat_deg : float
        Geodetic latitude. [Unit: deg] [Domain: WGS84] [Range: -90.0, 90.0]
    lon_deg : float
        Geodetic longitude. [Unit: deg] [Domain: WGS84] [Range: -180.0, 180.0]
    height_msl_m : float
        Height above mean sea level. [Unit: m] [Domain: WGS84 orthometric] [Range: -1000.0, 50000.0]
    sigma_m : float
        1-sigma horizontal accuracy of the weighted mean. [Unit: m] [Domain: Scalar] [Range: 0.0, 1.0e6]
    quality_nd : int
        Best GGA quality among the receivers used. [Unit: ND] [Domain: Scalar] [Range: 0, 8]
    sat_count_nd : int
        Largest satellite count among the receivers used. [Unit: ND] [Domain: Scalar] [Range: 0, 99]
    receivers_used_nd : int
        Receivers that contributed. [Unit: ND] [Domain: Scalar] [Range: 1, 5]
    gga_sentence : str
        Complete GGA line with checksum and no line ending. [Unit: ND] [Domain: ASCII text] [Range: N/A]
    """

    lat_deg: float
    lon_deg: float
    height_msl_m: float
    sigma_m: float
    quality_nd: int
    sat_count_nd: int
    receivers_used_nd: int
    gga_sentence: str


def fuse_receiver_fixes(receivers: list[ReceiverState]) -> FusedFix | None:
    """
    Inverse-variance weighted mean of the latest receiver positions, as one fix and one GGA sentence.

    Parameters
    ----------
    receivers : list[ReceiverState]
        Receiver states, GPS1 first. [Unit: ND] [Domain: sequence of RECEIVER_COUNT_ND] [Range: N/A]

    Returns
    -------
    FusedFix | None
        The fused fix, or None when no receiver has a position. [Unit: see FusedFix] [Domain: WGS84]
        The GGA sentence of a returned fix carries a valid checksum.

    Raises
    ------
    ValueError
        If receivers does not hold RECEIVER_COUNT_ND states.
    ArithmeticError
        If the fused position is not finite.

    Notes
    -----
    Pre-conditions: positions of all receivers lie within a few kilometers, so a mean in degrees is exact to mm.
    Post-conditions: sigma_m >= MIN_SIGMA_M / sqrt(receivers_used_nd).
    Complexity: O(n) time in receiver count, O(1) auxiliary space.
    References: Kay, Fundamentals of Statistical Signal Processing Vol. I, 1993, Sec. 6.5, Eq. (6.20).
    """
    if len(receivers) != RECEIVER_COUNT_ND:
        raise ValueError(
            f"[receiver_fusion.fuse_receiver_fixes]: {len(receivers)} receiver states given, "
            f"RECEIVER_COUNT_ND={RECEIVER_COUNT_ND} required. This occurred because the list was not taken from "
            "a StreamDecoder. To resolve this, pass StreamDecoder.receivers."
        )
    # [SPEC-REF]: Kay, Fundamentals of Statistical Signal Processing Vol. I, 1993, Sec. 6.5, Eq. (6.20), BLUE mean.
    # [DOMAIN]: WGS84 deg and m; weights 1 / sigma^2 in 1/m^2; sigma from hAcc or HDOP times UERE.
    weight_sum = 0.0
    lat_acc = 0.0
    lon_acc = 0.0
    height_acc = 0.0
    quality_nd = 0
    sat_count_nd = 0
    used_nd = 0
    utc_msec = 0
    geoid_sep_m = 0.0
    for receiver in receivers:
        measurement = _measurement_of(receiver)
        if measurement is None:
            continue
        lat_deg, lon_deg, height_m, sigma_m, rx_quality, rx_sats, rx_utc_msec, rx_geoid_m = measurement
        utc_msec = utc_msec or rx_utc_msec
        geoid_sep_m = geoid_sep_m or rx_geoid_m
        weight = 1.0 / (sigma_m * sigma_m)
        # [OVERFLOW-GUARD]: float64; at most 5 terms per epoch, reset every call; no precision loss.
        weight_sum += weight
        lat_acc += weight * lat_deg
        lon_acc += weight * lon_deg
        height_acc += weight * height_m
        quality_nd = max(quality_nd, rx_quality)
        sat_count_nd = max(sat_count_nd, rx_sats)
        used_nd += 1
    if used_nd == 0:
        return None
    lat_deg = lat_acc / weight_sum
    lon_deg = lon_acc / weight_sum
    height_m = height_acc / weight_sum
    if not (math.isfinite(lat_deg) and math.isfinite(lon_deg) and math.isfinite(height_m)):
        raise ArithmeticError(
            f"[receiver_fusion.fuse_receiver_fixes]: Fused position lat={lat_deg:.9e} lon={lon_deg:.9e} "
            f"height={height_m:.9e} is not finite. This occurred because a receiver reported a non-finite "
            "coordinate. To resolve this, reject non-finite coordinates when decoding."
        )
    sigma_m = math.sqrt(1.0 / weight_sum)
    position_llh = (lat_deg, lon_deg, height_m)
    gga_body = _gga_body_of(position_llh, geoid_sep_m, utc_msec, quality_nd, sat_count_nd, sigma_m / UERE_SIGMA_M)
    return FusedFix(
        lat_deg=lat_deg, lon_deg=lon_deg, height_msl_m=height_m, sigma_m=sigma_m,
        quality_nd=quality_nd, sat_count_nd=sat_count_nd, receivers_used_nd=used_nd,
        gga_sentence=f"${gga_body}*{nmea_xor_checksum(gga_body)}",
    )


def _measurement_of(receiver: ReceiverState) -> tuple[float, float, float, float, int, int, int, float] | None:
    """
    Position, sigma, quality, satellites, UTC and geoid separation of one receiver, NAV-PVT before GGA.

    Parameters
    ----------
    receiver : ReceiverState
        One receiver state. [Unit: ND] [Domain: ReceiverState] [Range: N/A]

    Returns
    -------
    tuple[float, float, float, float, int, int, int, float] | None
        (lat_deg, lon_deg, height_msl_m, sigma_m, gga_quality, sat_count, utc_msec, geoid_sep_m), or None when
        the receiver has no usable fix. [Unit: deg, deg, m, m, ND, ND, ms, m] [Domain: WGS84]
        sigma_m >= MIN_SIGMA_M.

    Raises
    ------
    ValueError
        If a NAV-PVT carrier solution is outside [0, 2], or a GGA HDOP is negative.

    Notes
    -----
    Parent : fuse_receiver_fixes
    Pre-conditions: states were filled by StreamDecoder.
    Post-conditions: a 2D or no-fix NAV-PVT falls back to the GGA fix.
    Complexity: O(1) time and space.
    References: Kaplan & Hegarty, Understanding GPS/GNSS, 3rd Ed., 2017, Sec. 11.2.1, sigma = HDOP x UERE.
    """
    # [SPEC-REF]: Kaplan & Hegarty, Understanding GPS/GNSS, 3rd Ed., 2017, Sec. 11.2.1, Eq. (11.24).
    # [DOMAIN]: WGS84 deg and m; horizontal sigma in m.
    pvt = receiver.pvt_solution
    gga = receiver.gga_fix
    if pvt is not None and pvt.fix_type_nd >= PVT_FIX_3D_ND:
        if not 0 <= pvt.carrier_solution_nd < len(GGA_QUALITY_BY_CARRIER_ND):
            raise ValueError(
                f"[receiver_fusion._measurement_of]: carrier_solution_nd={pvt.carrier_solution_nd} is outside "
                "[0, 2]. This occurred because the flags byte was decoded at the wrong offset. "
                "To resolve this, confirm NAV_PVT_LAYOUT_ND against the receiver protocol version."
            )
        utc_msec = (pvt.itow_msec - GPS_MINUS_UTC_MSEC) % MSEC_PER_DAY_MSEC
        return (pvt.lat_deg, pvt.lon_deg, pvt.height_msl_m, max(pvt.horiz_acc_m, MIN_SIGMA_M),
                GGA_QUALITY_BY_CARRIER_ND[pvt.carrier_solution_nd], pvt.sat_count_nd, utc_msec, pvt.geoid_sep_m)
    if gga is None or gga.quality_nd == 0:
        return None
    if gga.hdop_nd < 0.0:
        raise ValueError(
            f"[receiver_fusion._measurement_of]: hdop_nd={gga.hdop_nd:.9e} is negative. "
            "This occurred because the HDOP field was decoded from the wrong column. "
            "To resolve this, confirm GGA_HDOP_FIELD_ND against the sentence layout."
        )
    return (gga.lat_deg, gga.lon_deg, gga.height_msl_m, max(gga.hdop_nd * UERE_SIGMA_M, MIN_SIGMA_M),
            gga.quality_nd, gga.sat_count_nd, _utc_msec_of(gga.utc_time_text), gga.geoid_sep_m)


def _utc_msec_of(utc_time_text: str) -> int:
    """
    Milliseconds since UTC midnight from an NMEA hhmmss.ss field.

    Parameters
    ----------
    utc_time_text : str
        Time field as sent, such as '014323.500'. [Unit: ND] [Domain: UTC] [Range: N/A]

    Returns
    -------
    int
        Milliseconds since midnight. [Unit: ms] [Domain: UTC] [Range: 0, 86399999]

    Raises
    ------
    ValueError
        If the field is shorter than six digits, or its seconds part does not parse as a number.

    Notes
    -----
    Parent : _measurement_of
    Pre-conditions: the field came from a checksum-valid GGA.
    Post-conditions: result < MSEC_PER_DAY_MSEC.
    Complexity: O(1) time and space.
    References: NMEA 0183 Standard v4.11, 2018, Sec. 6.3, UTC time field.
    """
    # [SPEC-REF]: NMEA 0183 Standard v4.11, 2018, Sec. 6.3, hhmmss.ss time field.
    # [DOMAIN]: UTC hours, minutes, seconds to milliseconds since midnight.
    if len(utc_time_text) < len("hhmmss"):
        raise ValueError(
            f"[receiver_fusion._utc_msec_of]: Time field {utc_time_text!r} is shorter than six digits. "
            "This occurred because the receiver sent an empty time before its first fix. "
            "To resolve this, skip GGA sentences whose quality is 0."
        )
    seconds_text = utc_time_text[4:]
    if not seconds_text.replace(".", "", 1).isdigit():
        raise ValueError(
            f"[receiver_fusion._utc_msec_of]: Seconds part {seconds_text!r} is not a number. "
            "This occurred because the time field was corrupted in transit. "
            "To resolve this, drop sentences that fail the checksum before fusion."
        )
    hours_msec = int(utc_time_text[0:2]) * MSEC_PER_HOUR_MSEC
    minutes_msec = int(utc_time_text[2:4]) * MSEC_PER_MINUTE_MSEC
    return hours_msec + minutes_msec + int(float(seconds_text) * MSEC_PER_SEC_MSEC)


def _gga_body_of(position_llh: tuple[float, float, float], geoid_sep_m: float, utc_msec: int,
                 quality_nd: int, sat_count_nd: int, hdop_nd: float) -> str:
    """
    GGA sentence body, between '$' and '*', for one fused fix.

    Parameters
    ----------
    position_llh : tuple[float, float, float]
        Latitude (deg), longitude (deg), height above mean sea level (m). [Unit: deg, deg, m]
        [Domain: WGS84] [Range: -180.0, 50000.0]
    geoid_sep_m : float
        Geoid separation. [Unit: m] [Domain: WGS84] [Range: -120.0, 120.0]
    utc_msec : int
        Milliseconds since UTC midnight. [Unit: ms] [Domain: UTC] [Range: 0, 86399999]
    quality_nd : int
        GGA quality indicator. [Unit: ND] [Domain: Scalar] [Range: 0, 8]
    sat_count_nd : int
        Satellites in use. [Unit: ND] [Domain: Scalar] [Range: 0, 99]
    hdop_nd : float
        Equivalent HDOP, fused sigma over UERE_SIGMA_M. [Unit: ND] [Domain: Scalar] [Range: 0.0, 99.9]

    Returns
    -------
    str
        Sentence body. [Unit: ND] [Domain: ASCII text] Shorter than MAX_SENTENCE_LEN_CHARS.

    Raises
    ------
    ValueError
        If utc_msec is outside one day, or the latitude is outside [-90, 90].

    Notes
    -----
    Parent : fuse_receiver_fixes
    Pre-conditions: inputs are finite.
    Post-conditions: minutes are in [0, 60).
    Complexity: O(1) time and space.
    References: NMEA 0183 Standard v4.11, 2018, Sec. 6.3 and 8.3.38.
    """
    # [SPEC-REF]: NMEA 0183 Standard v4.11, 2018, Sec. 6.3 and 8.3.38, GGA fields.
    # [DOMAIN]: signed decimal degrees to hemisphere letter plus degrees and decimal minutes.
    lat_deg, lon_deg, height_m = position_llh
    if not 0 <= utc_msec < MSEC_PER_DAY_MSEC:
        raise ValueError(
            f"[receiver_fusion._gga_body_of]: utc_msec={utc_msec} is outside [0, {MSEC_PER_DAY_MSEC}). "
            "This occurred because the time of week was not reduced to one day. "
            "To resolve this, take utc_msec modulo MSEC_PER_DAY_MSEC."
        )
    if abs(lat_deg) > LAT_LIMIT_DEG:
        raise ValueError(
            f"[receiver_fusion._gga_body_of]: lat_deg={lat_deg:.9e} is outside [-90, 90]. "
            "This occurred because longitude and latitude were swapped. "
            "To resolve this, pass latitude first."
        )
    lat_abs = abs(lat_deg)
    lon_abs = abs(lon_deg)
    return GGA_TEMPLATE_ND.format(
        hh=utc_msec // MSEC_PER_HOUR_MSEC,
        mm=(utc_msec % MSEC_PER_HOUR_MSEC) // MSEC_PER_MINUTE_MSEC,
        ss=(utc_msec % MSEC_PER_MINUTE_MSEC) / MSEC_PER_SEC_MSEC,
        lat_d=int(lat_abs), lat_m=(lat_abs - int(lat_abs)) * MIN_PER_DEG_ND, ns="N" if lat_deg >= 0.0 else "S",
        lon_d=int(lon_abs), lon_m=(lon_abs - int(lon_abs)) * MIN_PER_DEG_ND, ew="E" if lon_deg >= 0.0 else "W",
        quality=quality_nd, sats=sat_count_nd, hdop=hdop_nd, alt=height_m, geoid=geoid_sep_m,
    )
