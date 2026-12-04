"""
Unit tests of runtime.stream_decoder, runtime.receiver_fusion, runtime.byte_sources and runtime.studio_session.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte streams, WGS84 deg and m, px
Timing         : offline
Depends On     : runtime, data/samples, pytest
"""

import re
from pathlib import Path

import pytest

from core.nmea_checksum import nmea_sentence_is_valid, nmea_xor_checksum
from runtime.byte_sources import REPLAY_CHUNK_BYTES, ReplayByteSource
from runtime.receiver_fusion import fuse_receiver_fixes
from runtime.stream_decoder import StreamDecoder
from runtime.studio_session import StudioSession

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.4, three-sentence message pattern]
MESSAGE_PATTERN = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+$"
# [UNIT: ND] [REF: data/README.md, sample folder]
SAMPLES_DIR = Path(__file__).resolve().parents[1] / "data/samples"
# [UNIT: ND] [REF: data/README.md, recorded NMEA sample]
NMEA_SAMPLE = SAMPLES_DIR / "postcard_nmea_2026-07-22_excerpt.txt"
# [UNIT: ND] [REF: data/README.md, recorded UBX sample]
UBX_SAMPLE = SAMPLES_DIR / "lighthouse_gps0_ubx_2026-04-27_excerpt.ubx"


def test_feed_bytes_decodes_nmea_sample_in_odd_chunks():
    """
    Behavior under test: feed bytes decodes nmea sample in odd chunks.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    decoder = StreamDecoder()
    sample_bytes = NMEA_SAMPLE.read_bytes()
    for start in range(0, len(sample_bytes), 777):
        decoder.feed_bytes(sample_bytes[start:start + 777], 0)
    receiver = decoder.receivers[0]
    assert receiver.gga_fix is not None
    assert abs(receiver.gga_fix.lat_deg - 47.65) < 0.01
    assert receiver.bad_count_nd == 0


def test_feed_bytes_decodes_ubx_sample_rawx():
    """
    Behavior under test: feed bytes decodes ubx sample rawx.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    decoder = StreamDecoder()
    sample_bytes = UBX_SAMPLE.read_bytes()
    for start in range(0, len(sample_bytes), 4096):
        decoder.feed_bytes(sample_bytes[start:start + 4096], 1)
    assert decoder.receivers[1].rawx_summary is not None
    assert decoder.receivers[1].frame_count_nd > 1000


def test_feed_bytes_routes_status_lines_to_named_receiver():
    """
    Behavior under test: feed bytes routes status lines to named receiver.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    decoder = StreamDecoder()
    decoder.feed_bytes(b"GPS5 | VALID:9 BAD:1 | KB/s:0.4\nGNSS SYSTEM READY\n", 0)
    assert decoder.receivers[4].counters.valid_frames_nd == 9
    assert decoder.console_lines == ["GPS5 | VALID:9 BAD:1 | KB/s:0.4", "GNSS SYSTEM READY"]


def test_feed_bytes_rejects_oversize_chunk():
    """
    Behavior under test: feed bytes rejects oversize chunk.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        StreamDecoder().feed_bytes(bytes(300000), 0)
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_feed_bytes_rejects_unknown_receiver():
    """
    Behavior under test: feed bytes rejects unknown receiver.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        StreamDecoder().feed_bytes(b"", 5)
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_fuse_receiver_fixes_weights_by_hdop():
    """
    Behavior under test: fuse receiver fixes weights by hdop.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    decoder = StreamDecoder()
    for receiver_idx, lat_minutes, hdop_text in ((0, "4700.00000000", "1.00"), (1, "4700.00006000", "2.00")):
        body = f"GNGGA,000001.00,{lat_minutes},N,12200.00000000,W,1,10,{hdop_text},10.000,M,-20.000,M,,"
        decoder.feed_bytes(f"${body}*{nmea_xor_checksum(body)}\n".encode("ascii"), receiver_idx)
    fused = fuse_receiver_fixes(decoder.receivers)
    assert fused is not None
    assert fused.receivers_used_nd == 2
    assert fused.lat_deg == pytest.approx(47.0 + (0.00006 / 60.0) * 0.2, abs=1e-12)
    assert nmea_sentence_is_valid(fused.gga_sentence)


def test_fuse_receiver_fixes_none_without_positions():
    """
    Behavior under test: fuse receiver fixes none without positions.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    assert fuse_receiver_fixes(StreamDecoder().receivers) is None


def test_fuse_receiver_fixes_rejects_wrong_receiver_count():
    """
    Behavior under test: fuse receiver fixes rejects wrong receiver count.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        fuse_receiver_fixes(StreamDecoder().receivers[:2])
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_replay_source_hands_out_chunks():
    """
    Behavior under test: replay source hands out chunks.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    source = ReplayByteSource(NMEA_SAMPLE)
    assert len(source.read_available()) == REPLAY_CHUNK_BYTES
    source.close_source()
    with pytest.raises(RuntimeError) as caught:
        source.read_available()
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_replay_source_rejects_missing_file(tmp_path):
    """
    Behavior under test: replay source rejects missing file.

    Parameters
    ----------
    tmp_path : Path
        Fresh folder from pytest. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        ReplayByteSource(tmp_path / "absent.ubx")
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_session_replay_builds_track_and_exports(tmp_path):
    """
    Behavior under test: session replay builds track and exports.

    Parameters
    ----------
    tmp_path : Path
        Fresh folder from pytest. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    session = StudioSession()
    session.capture_root = tmp_path / "captures"
    session.open_replay(NMEA_SAMPLE)
    session.start_capture()
    for _ in range(80):
        snapshot = session.poll()
    session.stop_capture()
    assert snapshot.fused_fix is not None
    assert snapshot.reporting_count_nd == 1
    assert len(session.track_llh) > 10
    polyline = session.track_polyline_px(400.0, 300.0)
    assert all(24.0 <= x_px <= 376.0 and 24.0 <= y_px <= 276.0 for x_px, y_px in polyline)
    written = session.write_track_files(tmp_path)
    assert sorted(path.name for path in written) == ["track.csv", "track.gpx", "track.nmea"]
    copied = session.export_raw(tmp_path)
    assert (copied / "raw_stream.bin").stat().st_size > 0


def test_session_rejects_capture_without_source():
    """
    Behavior under test: session rejects capture without source.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(RuntimeError) as caught:
        StudioSession().start_capture()
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_session_rejects_tiny_map_box():
    """
    Behavior under test: session rejects tiny map box.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().track_polyline_px(10.0, 300.0)
    assert re.match(MESSAGE_PATTERN, str(caught.value))
