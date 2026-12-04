"""
Unit tests of the LAB-SPEC-002 USB frames: core.lhs_frame, models.lhs_messages, and the link decoder.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte streams, raw counts, WGS84 deg
Timing         : offline
Depends On     : core.lhs_frame, core.ubx_frame, models.lhs_messages, runtime, pytest
"""

import re
import struct

import pytest

from core.lhs_frame import LHS_PREAMBLE_BYTES, LhsFrame, read_lhs_frame_at
from core.ubx_frame import fletcher8_checksum
from models.lhs_messages import decode_device_info, decode_device_status, decode_imu_sample
from runtime.stream_decoder import StreamDecoder
from runtime.studio_session import StudioSession

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.4, three-sentence message pattern]
MESSAGE_PATTERN = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+$"
# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 8, STATUS test vector fields]
STATUS_FIELDS = (123456, 0x0B, 30000, 1000, 1001, 1002, 1003, 1004, 0, 1, 0, 0, 2, 12340, 12341, 3)
# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 8, STATUS test vector, 63 bytes]
STATUS_VECTOR_HEX = (
    "ae544852040007340040e201000b0030750000e8030000e9030000ea030000eb"
    "030000ec0300000000010000000000020034300000353000000300000082b5"
)
# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 8, LOG test vector]
LOG_VECTOR_HEX = "ae54485206000813005b53445d204d6f756e746564206174202f66738994"


def build_lhs_frame(frame_type: int, source_index: int, sequence_nd: int, payload: bytes) -> bytes:
    """
    Complete LAB-SPEC-002 frame bytes with a correct checksum.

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


def build_nav_pvt(lat_deg: float, lon_deg: float) -> bytes:
    """
    Complete UBX-NAV-PVT frame with an RTK fixed 3D solution at a position.

    Parameters
    ----------
    lat_deg : float
        Latitude. [Unit: deg] [Domain: WGS84] [Range: -90.0, 90.0]
    lon_deg : float
        Longitude. [Unit: deg] [Domain: WGS84] [Range: -180.0, 180.0]

    Returns
    -------
    bytes
        UBX frame, 100 bytes. [Unit: bytes] [Domain: byte sequence] Carrier solution is 2, hAcc is 14 mm.

    Raises
    ------
    struct.error
        If a coordinate does not fit a signed 32-bit field.
    """
    payload = bytearray(92)
    struct.pack_into("<I16xBBBBiiiiII12xii", payload, 0, 500000, 3, 0x80, 0, 24,
                     round(lon_deg * 1e7), round(lat_deg * 1e7), 20000, 4000, 14, 20, 1200, 9000000)
    body = bytes((0x01, 0x07)) + len(payload).to_bytes(2, "little") + bytes(payload)
    return b"\xb5\x62" + body + bytes(fletcher8_checksum(body))


def build_board_stream() -> bytes:
    """
    One second of a LAB-SPEC-002 stream: INFO, LOG, five receivers, two IMUs, STATUS, and one plain text line.

    Returns
    -------
    bytes
        Stream with sequence numbers 0 to 10. [Unit: bytes] [Domain: byte sequence] Eleven frames.

    Raises
    ------
    struct.error
        If a field does not fit its width.
    """
    frames = [build_lhs_frame(0x05, 0, 0, b"proto=1\nfw=0.4.0\nhw=LIGHTHOUSEv3\nsession=\n"),
              build_lhs_frame(0x06, 0, 1, b"[SD] Mounted at /fs")]
    for receiver_idx in range(5):
        frames.append(build_lhs_frame(0x01, receiver_idx, 2 + receiver_idx,
                                      build_nav_pvt(21.3196 + receiver_idx * 1e-7, -157.6665)))
    for imu_idx in range(2):
        imu_payload = struct.pack("<I9h", 1000, 1, 2, 16384, 4, 5, 6, 7, 8, 9)
        frames.append(build_lhs_frame(0x03, imu_idx, 7 + imu_idx, imu_payload))
    frames.append(build_lhs_frame(0x04, 0, 9, struct.pack("<IBxI5I5H2II", *STATUS_FIELDS)))
    frames.append(b"bring-up text line\n")
    frames.append(build_lhs_frame(0x06, 0, 10, b"done"))
    return b"".join(frames)


def test_spec_vectors_match_builder_and_decode():
    """
    Behavior under test: spec vectors match builder and decode.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    status_bytes = build_lhs_frame(0x04, 0, 7, struct.pack("<IBxI5I5H2II", *STATUS_FIELDS))
    assert status_bytes.hex() == STATUS_VECTOR_HEX
    assert build_lhs_frame(0x06, 0, 8, b"[SD] Mounted at /fs").hex() == LOG_VECTOR_HEX
    frame, next_offset = read_lhs_frame_at(bytes.fromhex(STATUS_VECTOR_HEX), 0)
    status = decode_device_status(frame)
    assert next_offset == 63
    assert status.state_names == ("sensors on", "capturing", "SD mounted")
    assert (status.sd_free_mb, status.rx_frames[4], status.rx_bad[4], status.usb_dropped_nd) == (30000, 1004, 2, 3)
    assert status.imu_sample_counts == (12340, 12341)


def test_read_lhs_frame_at_waits_skips_and_rejects():
    """
    Behavior under test: read lhs frame at waits skips and rejects.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    frame_bytes = build_lhs_frame(0x06, 0, 1, b"hello")
    assert read_lhs_frame_at(frame_bytes[:-1], 0) == (None, 0)
    assert read_lhs_frame_at(frame_bytes[:6], 0) == (None, 0)
    corrupt = bytearray(frame_bytes)
    corrupt[-1] ^= 0xFF
    assert read_lhs_frame_at(bytes(corrupt), 0) == (None, 4)
    oversize = LHS_PREAMBLE_BYTES + struct.pack("<BBBH", 1, 0, 0, 5000)
    assert read_lhs_frame_at(oversize, 0) == (None, 4)


def test_read_lhs_frame_at_rejects_negative_offset():
    """
    Behavior under test: read lhs frame at rejects negative offset.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        read_lhs_frame_at(LHS_PREAMBLE_BYTES, -1)
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_read_lhs_frame_at_rejects_missing_preamble():
    """
    Behavior under test: read lhs frame at rejects missing preamble.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        read_lhs_frame_at(b"\x00" * 12, 0)
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_imu_sample_reads_counts_and_rejects_bad_frames():
    """
    Behavior under test: decode imu sample reads counts and rejects bad frames.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    sample = decode_imu_sample(LhsFrame(0x03, 1, 0, struct.pack("<I9h", 77, 1, 2, 3, 4, 5, 6, 7, 8, 9)))
    assert (sample.timestamp_msec, sample.accel_counts, sample.gyro_counts, sample.mag_counts) == (
        77, (1, 2, 3), (4, 5, 6), (7, 8, 9))
    for bad_frame in (LhsFrame(0x04, 0, 0, bytes(22)), LhsFrame(0x03, 0, 0, bytes(26))):
        with pytest.raises(ValueError) as caught:
            decode_imu_sample(bad_frame)
        assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_device_status_rejects_bad_frames():
    """
    Behavior under test: decode device status rejects bad frames.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    for bad_frame in (LhsFrame(0x03, 0, 0, bytes(52)), LhsFrame(0x04, 0, 0, bytes(40))):
        with pytest.raises(ValueError) as caught:
            decode_device_status(bad_frame)
        assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_decode_device_info_reads_pairs_and_rejects_bad_frames():
    """
    Behavior under test: decode device info reads pairs and rejects bad frames.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    pairs = decode_device_info(LhsFrame(0x05, 0, 0, b"proto=1\nfw = 0.4.0\nnot a pair\nsession=\n"))
    assert pairs == {"proto": "1", "fw": "0.4.0", "session": ""}
    for bad_frame in (LhsFrame(0x06, 0, 0, b"proto=1"), LhsFrame(0x05, 0, 0, b"\xff\xfe")):
        with pytest.raises(ValueError) as caught:
            decode_device_info(bad_frame)
        assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_feed_link_bytes_routes_every_source_in_odd_chunks():
    """
    Behavior under test: feed link bytes routes every source in odd chunks.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    decoder = StreamDecoder()
    stream = build_board_stream()
    text_lines: list[str] = []
    for start in range(0, len(stream), 37):
        text_lines.extend(decoder.feed_link_bytes(stream[start:start + 37]))
    assert [receiver.pvt_solution.carrier_solution_nd for receiver in decoder.receivers] == [2, 2, 2, 2, 2]
    assert decoder.receivers[4].pvt_solution.lat_deg == pytest.approx(21.3196004)
    assert sorted(decoder.imu_samples) == [0, 1]
    assert decoder.imu_samples[1].accel_counts == (1, 2, 16384)
    assert decoder.device_status.sd_free_mb == 30000
    assert decoder.device_info["fw"] == "0.4.0"
    assert text_lines == ["[SD] Mounted at /fs", "bring-up text line", "done"]
    assert decoder.link_counts == {"frames": 11, "rejected": 0, "gaps": 0, "last_seq": 10}


def test_feed_link_bytes_counts_gaps_and_unknown_frames():
    """
    Behavior under test: feed link bytes counts gaps and unknown frames.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    decoder = StreamDecoder()
    stream = (build_lhs_frame(0x06, 0, 250, b"a") + build_lhs_frame(0x06, 0, 2, b"b")
              + build_lhs_frame(0x7F, 0, 3, b"") + build_lhs_frame(0x03, 9, 4, bytes(22))
              + build_lhs_frame(0x01, 7, 5, build_nav_pvt(21.0, -157.0)))
    decoder.feed_link_bytes(stream)
    assert decoder.link_counts == {"frames": 5, "rejected": 3, "gaps": 7, "last_seq": 5}
    assert all(receiver.pvt_solution is None for receiver in decoder.receivers)


def test_feed_link_bytes_rejects_oversize_chunk():
    """
    Behavior under test: feed link bytes rejects oversize chunk.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        StreamDecoder().feed_link_bytes(bytes(140000))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_feed_link_bytes_rejects_overgrown_carry():
    """
    Behavior under test: feed link bytes rejects overgrown carry.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    decoder = StreamDecoder()
    decoder.link_pending.extend(bytes(5000))
    with pytest.raises(RuntimeError) as caught:
        decoder.feed_link_bytes(b"")
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_session_replays_board_stream_with_all_sources(tmp_path):
    """
    Behavior under test: session replays board stream with all sources.

    Parameters
    ----------
    tmp_path : Path
        Fresh folder from pytest. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    log_path = tmp_path / "board_stream.bin"
    log_path.write_bytes(build_board_stream())
    session = StudioSession()
    session.open_replay(log_path)
    snapshot = session.poll()
    assert snapshot.reporting_count_nd == 5
    assert snapshot.fix_quality_text == "RTK fixed"
    assert snapshot.fused_fix.receivers_used_nd == 5
    assert snapshot.fused_fix.sigma_m == pytest.approx(0.014 / 5 ** 0.5)
    assert [row.reporting for row in snapshot.device_rows] == [True, True, True]
    assert "fw 0.4.0" in snapshot.device_rows[2].detail_text
