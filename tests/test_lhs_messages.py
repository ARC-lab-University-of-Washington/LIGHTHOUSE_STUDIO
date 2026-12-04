"""
Unit tests of models.lhs_messages: IMU, STATUS and INFO payloads, and the LAB-SPEC-002 test vector.

Module Metadata
---------------
Layer          : tests
Domain / Units : raw counts, ms, MB, frame counts
Timing         : offline
Depends On     : core.lhs_frame, models.lhs_messages, frame_builders, pytest
"""

import struct

import pytest
from frame_builders import lhs_frame_bytes, message_follows_standard

from core.lhs_frame import LhsFrame, read_lhs_frame_at
from models.lhs_messages import decode_device_info, decode_device_status, decode_imu_sample

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 8, STATUS test vector fields]
STATUS_FIELDS = (123456, 0x0B, 30000, 1000, 1001, 1002, 1003, 1004, 0, 1, 0, 0, 2, 12340, 12341, 3)
# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 8, STATUS test vector, 63 bytes]
STATUS_VECTOR_HEX = (
    "ae544852040007340040e201000b0030750000e8030000e9030000ea030000eb"
    "030000ec0300000000010000000000020034300000353000000300000082b5"
)
# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 8, LOG test vector]
LOG_VECTOR_HEX = "ae54485206000813005b53445d204d6f756e746564206174202f66738994"


def test_spec_test_vectors_match_the_frame_builder():
    """
    The STATUS and LOG frames printed in LAB-SPEC-002 Section 8 are byte-for-byte what the builder produces.

    Raises
    ------
    AssertionError
        If the specification and the code disagree on a single byte.
    """
    status_payload = struct.pack("<IBxI5I5H2II", *STATUS_FIELDS)
    assert lhs_frame_bytes(0x04, 0, 7, status_payload).hex() == STATUS_VECTOR_HEX
    assert lhs_frame_bytes(0x06, 0, 8, b"[SD] Mounted at /fs").hex() == LOG_VECTOR_HEX


def test_decode_device_status_reads_the_spec_vector():
    """
    The STATUS vector decodes to its state names, SD space, per-receiver counters and dropped count.

    Raises
    ------
    AssertionError
        If a decoded field differs from the vector's stated contents.
    """
    frame, next_offset = read_lhs_frame_at(bytes.fromhex(STATUS_VECTOR_HEX), 0)
    status = decode_device_status(frame)
    assert next_offset == 63
    assert status.uptime_msec == 123456
    assert status.state_names == ("sensors on", "capturing", "SD mounted")
    assert (status.sd_free_mb, status.usb_dropped_nd) == (30000, 3)
    assert status.rx_frames == (1000, 1001, 1002, 1003, 1004)
    assert status.rx_bad == (0, 1, 0, 0, 2)
    assert status.imu_sample_counts == (12340, 12341)


def test_decode_device_status_ignores_bytes_appended_by_later_versions():
    """
    A STATUS payload with 8 extra bytes still decodes its first 52.

    Raises
    ------
    AssertionError
        If appended bytes change the decoded fields or raise.
    """
    longer = LhsFrame(0x04, 0, 0, struct.pack("<IBxI5I5H2II", *STATUS_FIELDS) + bytes(8))
    assert decode_device_status(longer).sd_free_mb == 30000


def test_decode_device_status_rejects_imu_frame():
    """
    A frame of the IMU type raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_device_status(LhsFrame(0x03, 0, 0, bytes(52)))
    assert message_follows_standard(caught.value)


def test_decode_device_status_rejects_40_byte_payload():
    """
    A STATUS payload of 40 bytes raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_device_status(LhsFrame(0x04, 0, 0, bytes(40)))
    assert message_follows_standard(caught.value)


def test_decode_imu_sample_splits_accel_gyro_and_mag():
    """
    Nine packed counts come back as three triples in accelerometer, gyroscope, magnetometer order.

    Raises
    ------
    AssertionError
        If a triple is out of order or the timestamp is wrong.
    """
    sample = decode_imu_sample(LhsFrame(0x03, 1, 0, struct.pack("<I9h", 77, 1, 2, 3, 4, 5, 6, 7, 8, 9)))
    assert sample.timestamp_msec == 77
    assert (sample.accel_counts, sample.gyro_counts, sample.mag_counts) == ((1, 2, 3), (4, 5, 6), (7, 8, 9))


def test_decode_imu_sample_rejects_status_frame():
    """
    A frame of the STATUS type raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_imu_sample(LhsFrame(0x04, 0, 0, bytes(22)))
    assert message_follows_standard(caught.value)


def test_decode_imu_sample_rejects_26_byte_sd_card_layout():
    """
    The 26-byte SD-card sample layout, sent in place of the 22-byte USB layout, raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_imu_sample(LhsFrame(0x03, 0, 0, bytes(26)))
    assert message_follows_standard(caught.value)


def test_decode_device_info_reads_key_value_lines():
    """
    INFO text decodes to its keys in order, trims spaces, keeps empty values and drops lines without an equals sign.

    Raises
    ------
    AssertionError
        If a pair is missing, altered or a non-pair line is kept.
    """
    pairs = decode_device_info(LhsFrame(0x05, 0, 0, b"proto=1\nfw = 0.4.0\nnot a pair\nsession=\n"))
    assert pairs == {"proto": "1", "fw": "0.4.0", "session": ""}


def test_decode_device_info_rejects_log_frame():
    """
    A frame of the LOG type raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_device_info(LhsFrame(0x06, 0, 0, b"proto=1"))
    assert message_follows_standard(caught.value)


def test_decode_device_info_rejects_bytes_that_are_not_utf8():
    """
    An INFO payload of FF FE raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        decode_device_info(LhsFrame(0x05, 0, 0, b"\xff\xfe"))
    assert message_follows_standard(caught.value)
