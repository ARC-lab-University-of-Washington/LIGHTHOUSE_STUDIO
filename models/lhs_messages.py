"""
Payload decoding of the LIGHTHOUSE USB frames (LAB-SPEC-002): IMU sample, device status, device information.

Module Metadata
---------------
Layer          : models
Domain / Units : IMU raw counts; time in ms; storage in MB; counters in frames and samples
Timing         : periodic real-time, once per received frame (about 25 frames per second)
Depends On     : core.lhs_frame
"""

import struct
from itertools import islice
from dataclasses import dataclass
from typing import Final

from core.lhs_frame import LhsFrame
from models.nmea_messages import RECEIVER_COUNT_ND

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 4, GNSS_UBX frame type]
TYPE_GNSS_UBX_ND: Final[int] = 0x01

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 4, GNSS_NMEA frame type]
TYPE_GNSS_NMEA_ND: Final[int] = 0x02

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 4, IMU frame type]
TYPE_IMU_ND: Final[int] = 0x03

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 4, STATUS frame type]
TYPE_STATUS_ND: Final[int] = 0x04

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 4, INFO frame type]
TYPE_INFO_ND: Final[int] = 0x05

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 4, LOG frame type]
TYPE_LOG_ND: Final[int] = 0x06

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.3, timestamp then nine signed 16-bit counts]
IMU_LAYOUT_ND: Final[str] = "<I9h"

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.4, STATUS field layout, 52 bytes]
STATUS_LAYOUT_ND: Final[str] = "<IBxI5I5H2II"

# [UNIT: ND] [REF: RECON_DAQ.ino (5_GPS.ino), NUM_IMUS]
IMU_COUNT_ND: Final[int] = 2

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.4, state bit names, bit 0 first]
STATE_BIT_NAMES: Final[tuple[str, ...]] = (
    "sensors on", "capturing", "data transfer", "SD mounted", "SD error",
)

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.5, key and value separator]
INFO_SEPARATOR_CHAR: Final[str] = "="


@dataclass(frozen=True)
class ImuSample:
    """
    One IMU sample in raw counts.

    Parameters
    ----------
    timestamp_msec : int
        Board time of the sample. [Unit: ms] [Domain: board uptime] [Range: 0, 4294967295]
    accel_counts : tuple[int, int, int]
        Accelerometer x, y, z. [Unit: counts] [Domain: sensor frame] [Range: -32768, 32767]
    gyro_counts : tuple[int, int, int]
        Gyroscope x, y, z. [Unit: counts] [Domain: sensor frame] [Range: -32768, 32767]
    mag_counts : tuple[int, int, int]
        Magnetometer x, y, z. [Unit: counts] [Domain: sensor frame] [Range: -32768, 32767]
    """

    timestamp_msec: int
    accel_counts: tuple[int, int, int]
    gyro_counts: tuple[int, int, int]
    mag_counts: tuple[int, int, int]


@dataclass(frozen=True)
class DeviceStatus:
    """
    Board status from one STATUS frame.

    Parameters
    ----------
    uptime_msec : int
        Time since boot. [Unit: ms] [Domain: board uptime] [Range: 0, 4294967295]
    state_names : tuple[str, ...]
        Names of the state bits that are set. [Unit: ND] [Domain: text] [Range: N/A]
    sd_free_mb : int
        Free space on the SD card. [Unit: MB] [Domain: Scalar] [Range: 0, 4294967295]
    rx_frames : tuple[int, ...]
        Valid UBX frames per receiver since boot. [Unit: frames] [Domain: sequence of 5] [Range: 0, 4294967295]
    rx_bad : tuple[int, ...]
        Rejected UBX frames per receiver since boot. [Unit: frames] [Domain: sequence of 5] [Range: 0, 65535]
    imu_sample_counts : tuple[int, ...]
        Samples read per IMU since boot. [Unit: samples] [Domain: sequence of 2] [Range: 0, 4294967295]
    usb_dropped_nd : int
        USB frames the board dropped. [Unit: frames] [Domain: Scalar] [Range: 0, 4294967295]
    """

    uptime_msec: int
    state_names: tuple[str, ...]
    sd_free_mb: int
    rx_frames: tuple[int, ...]
    rx_bad: tuple[int, ...]
    imu_sample_counts: tuple[int, ...]
    usb_dropped_nd: int


def decode_imu_sample(frame: LhsFrame) -> ImuSample:
    """
    ImuSample from the payload of an IMU frame.

    Parameters
    ----------
    frame : LhsFrame
        Verified frame of type TYPE_IMU_ND. [Unit: ND] [Domain: LHS frame] [Range: N/A]

    Returns
    -------
    ImuSample
        Sample in raw counts. [Unit: ms, counts] [Domain: sensor frame] Three values per sensor.

    Raises
    ------
    ValueError
        If the frame is not an IMU frame, or its payload is not 22 bytes.

    Notes
    -----
    Pre-conditions: the checksum was verified by core.lhs_frame.read_lhs_frame_at.
    Post-conditions: none.
    Complexity: O(1) time and space.
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.3.
    """
    if frame.frame_type != TYPE_IMU_ND:
        raise ValueError(
            f"[lhs_messages.decode_imu_sample]: Frame type {frame.frame_type} is not TYPE_IMU_ND={TYPE_IMU_ND}. "
            "This occurred because the caller dispatched the wrong frame. "
            "To resolve this, route frames by type before decoding."
        )
    if len(frame.payload) != struct.calcsize(IMU_LAYOUT_ND):
        raise ValueError(
            f"[lhs_messages.decode_imu_sample]: Payload length {len(frame.payload)} is not "
            f"{struct.calcsize(IMU_LAYOUT_ND)} bytes. This occurred because the firmware packs a different "
            "IMU layout. To resolve this, match the firmware to LAB-SPEC-002 Sec. 5.3."
        )
    field_iter = iter(struct.unpack(IMU_LAYOUT_ND, frame.payload))
    return ImuSample(timestamp_msec=next(field_iter), accel_counts=tuple(islice(field_iter, 3)),
                     gyro_counts=tuple(islice(field_iter, 3)), mag_counts=tuple(islice(field_iter, 3)))


def decode_device_status(frame: LhsFrame) -> DeviceStatus:
    """
    DeviceStatus from the payload of a STATUS frame.

    Parameters
    ----------
    frame : LhsFrame
        Verified frame of type TYPE_STATUS_ND. [Unit: ND] [Domain: LHS frame] [Range: N/A]

    Returns
    -------
    DeviceStatus
        Decoded status. [Unit: see DeviceStatus] [Domain: Scalar] Five receiver and two IMU counters.

    Raises
    ------
    ValueError
        If the frame is not a STATUS frame, or its payload is shorter than 52 bytes.

    Notes
    -----
    Pre-conditions: the checksum was verified by core.lhs_frame.read_lhs_frame_at.
    Post-conditions: bytes past 52 are ignored, so later protocol versions may append fields.
    Complexity: O(1) time and space.
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.4.
    """
    if frame.frame_type != TYPE_STATUS_ND:
        raise ValueError(
            f"[lhs_messages.decode_device_status]: Frame type {frame.frame_type} is not "
            f"TYPE_STATUS_ND={TYPE_STATUS_ND}. This occurred because the caller dispatched the wrong frame. "
            "To resolve this, route frames by type before decoding."
        )
    if len(frame.payload) < struct.calcsize(STATUS_LAYOUT_ND):
        raise ValueError(
            f"[lhs_messages.decode_device_status]: Payload length {len(frame.payload)} is below "
            f"{struct.calcsize(STATUS_LAYOUT_ND)} bytes. This occurred because the firmware packs a shorter "
            "STATUS layout. To resolve this, match the firmware to LAB-SPEC-002 Sec. 5.4."
        )
    field_iter = iter(struct.unpack_from(STATUS_LAYOUT_ND, frame.payload))
    uptime_msec = next(field_iter)
    state_bits = next(field_iter)
    return DeviceStatus(
        uptime_msec=uptime_msec,
        state_names=tuple(name for bit, name in enumerate(STATE_BIT_NAMES) if state_bits >> bit & 1),
        sd_free_mb=next(field_iter),
        rx_frames=tuple(islice(field_iter, RECEIVER_COUNT_ND)),
        rx_bad=tuple(islice(field_iter, RECEIVER_COUNT_ND)),
        imu_sample_counts=tuple(islice(field_iter, IMU_COUNT_ND)),
        usb_dropped_nd=next(field_iter),
    )


def decode_device_info(frame: LhsFrame) -> dict[str, str]:
    """
    Key and value pairs from the text of an INFO frame.

    Parameters
    ----------
    frame : LhsFrame
        Verified frame of type TYPE_INFO_ND. [Unit: ND] [Domain: LHS frame] [Range: N/A]

    Returns
    -------
    dict[str, str]
        Keys to values, in the order sent. [Unit: ND] [Domain: text] Lines without '=' are left out.

    Raises
    ------
    ValueError
        If the frame is not an INFO frame, or its payload is not UTF-8.

    Notes
    -----
    Pre-conditions: the checksum was verified by core.lhs_frame.read_lhs_frame_at.
    Post-conditions: keys and values are stripped of surrounding spaces.
    Complexity: O(n) time and space in payload length.
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.5.
    """
    if frame.frame_type != TYPE_INFO_ND:
        raise ValueError(
            f"[lhs_messages.decode_device_info]: Frame type {frame.frame_type} is not TYPE_INFO_ND={TYPE_INFO_ND}. "
            "This occurred because the caller dispatched the wrong frame. "
            "To resolve this, route frames by type before decoding."
        )
    try:
        info_text = frame.payload.decode("utf-8")
    except UnicodeDecodeError as decode_error:
        raise ValueError(
            f"[lhs_messages.decode_device_info]: INFO payload is not UTF-8 at byte {decode_error.start}. "
            "This occurred because the firmware sent binary data in an INFO frame. "
            "To resolve this, send INFO as UTF-8 key=value lines per LAB-SPEC-002 Sec. 5.5."
        ) from decode_error
    pairs = (line.partition(INFO_SEPARATOR_CHAR) for line in info_text.splitlines())
    return {key.strip(): val_text.strip() for key, separator, val_text in pairs if separator}
