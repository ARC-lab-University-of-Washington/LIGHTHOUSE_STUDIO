"""
Unit tests of runtime.stream_decoder: plain streams, LAB-SPEC-002 links, and link counters.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte streams, WGS84 deg, frame counts
Timing         : offline
Depends On     : runtime.stream_decoder, frame_builders, data/samples, pytest
"""

from pathlib import Path

import pytest
from frame_builders import (
    board_stream_bytes, lhs_frame_bytes, message_follows_standard, nav_pvt_payload, ubx_frame_bytes,
)

from runtime.stream_decoder import ReceiverState, StreamDecoder

# [UNIT: ND] [REF: data/README.md, sample folder]
SAMPLES_DIR = Path(__file__).resolve().parents[1] / "data/samples"


def test_feed_bytes_decodes_recorded_nmea_in_777_byte_chunks():
    """
    The Postcard recording, fed in chunks that cut sentences apart, yields a Seattle fix and no rejected sentence.

    Raises
    ------
    AssertionError
        If a sentence split across two chunks is lost or rejected.
    """
    decoder = StreamDecoder()
    sample_bytes = (SAMPLES_DIR / "postcard_nmea_2026-07-22_excerpt.txt").read_bytes()
    for start in range(0, len(sample_bytes), 777):
        decoder.feed_bytes(sample_bytes[start:start + 777], 0)
    assert abs(decoder.receivers[0].gga_fix.lat_deg - 47.65) < 0.01
    assert decoder.receivers[0].bad_count_nd == 0


def test_feed_bytes_decodes_recorded_ubx_into_chosen_receiver():
    """
    The board's recorded UBX log, fed as receiver 1, fills only that receiver with frames and a RAWX summary.

    Raises
    ------
    AssertionError
        If frames land in another receiver or none are decoded.
    """
    decoder = StreamDecoder()
    sample_bytes = (SAMPLES_DIR / "lighthouse_gps0_ubx_2026-04-27_excerpt.ubx").read_bytes()
    for start in range(0, len(sample_bytes), 4096):
        decoder.feed_bytes(sample_bytes[start:start + 4096], 1)
    assert decoder.receivers[1].rawx_summary is not None
    assert decoder.receivers[1].frame_count_nd > 1000
    assert decoder.receivers[0].frame_count_nd == 0


def test_feed_bytes_sends_status_line_to_the_receiver_it_names():
    """
    A GPS5 status line arriving on link 0 updates receiver index 4, and both lines reach the console.

    Raises
    ------
    AssertionError
        If the counters go to the link's receiver or a console line is missing.
    """
    decoder = StreamDecoder()
    text_lines = decoder.feed_bytes(b"GPS5 | VALID:9 BAD:1 | KB/s:0.4\nGNSS SYSTEM READY\n", 0)
    assert decoder.receivers[4].counters.valid_frames_nd == 9
    assert text_lines == ["GPS5 | VALID:9 BAD:1 | KB/s:0.4", "GNSS SYSTEM READY"]
    assert decoder.console_lines == text_lines


def test_feed_bytes_counts_sentence_with_bad_checksum():
    """
    An NMEA line with a wrong checksum raises the rejected count by one and sets no fix.

    Raises
    ------
    AssertionError
        If a corrupt sentence is accepted or not counted.
    """
    decoder = StreamDecoder()
    decoder.feed_bytes(b"$GNGGA,1,2*00\n", 2)
    assert (decoder.receivers[2].bad_count_nd, decoder.receivers[2].gga_fix) == (1, None)


def test_feed_bytes_rejects_chunk_over_limit():
    """
    A 300000-byte chunk raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StreamDecoder().feed_bytes(bytes(300000), 0)
    assert message_follows_standard(caught.value)


def test_feed_bytes_rejects_sixth_receiver():
    """
    Receiver index 5 raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StreamDecoder().feed_bytes(b"", 5)
    assert message_follows_standard(caught.value)


def test_feed_link_bytes_routes_all_sources_in_37_byte_chunks():
    """
    A board stream cut every 37 bytes fills five receivers, two IMUs, status and info, with no gap or rejection.

    Raises
    ------
    AssertionError
        If a frame split across chunks is lost, misrouted or counted as a gap.
    """
    decoder = StreamDecoder()
    stream = board_stream_bytes()
    text_lines: list[str] = []
    for start in range(0, len(stream), 37):
        text_lines.extend(decoder.feed_link_bytes(stream[start:start + 37]))
    assert [receiver.pvt_solution.carrier_solution_nd for receiver in decoder.receivers] == [2, 2, 2, 2, 2]
    assert decoder.receivers[4].pvt_solution.lat_deg == pytest.approx(21.3196004)
    assert decoder.imu_samples[1].accel_counts == (1, 2, 16384)
    assert decoder.imu_frame_counts == {0: 1, 1: 1}
    assert decoder.device_status.sd_free_mb == 30000
    assert decoder.device_info["fw"] == "0.4.0"
    assert text_lines == ["[SD] Mounted at /fs", "bring-up text line", "done"]
    assert decoder.link_counts == {"frames": 11, "rejected": 0, "gaps": 0, "last_seq": 10}


def test_feed_link_bytes_counts_sequence_gap_across_wraparound():
    """
    Sequence 250 followed by 2 counts the 7 frames missing across the 255-to-0 wrap.

    Raises
    ------
    AssertionError
        If the gap count is not 7.
    """
    decoder = StreamDecoder()
    decoder.feed_link_bytes(lhs_frame_bytes(0x06, 0, 250, b"a") + lhs_frame_bytes(0x06, 0, 2, b"b"))
    assert decoder.link_counts["gaps"] == 7


def test_feed_link_bytes_rejects_frames_it_cannot_place():
    """
    An unknown type, a tenth IMU, an eighth receiver and a corrupt frame are each rejected and change no state.

    Raises
    ------
    AssertionError
        If an unplaceable frame is folded into a receiver or not counted.
    """
    decoder = StreamDecoder()
    pvt_frame = ubx_frame_bytes(0x01, 0x07, nav_pvt_payload(21.0, -157.0, 2, (2026, 12, 3, 20, 0, 0, 3)))
    corrupt = bytearray(lhs_frame_bytes(0x06, 0, 3, b"x"))
    corrupt[-1] ^= 0xFF
    stream = (lhs_frame_bytes(0x7F, 0, 0, b"") + lhs_frame_bytes(0x03, 9, 1, bytes(22))
              + lhs_frame_bytes(0x01, 7, 2, pvt_frame) + bytes(corrupt))
    decoder.feed_link_bytes(stream)
    assert decoder.link_counts["rejected"] == 4
    assert all(receiver.pvt_solution is None for receiver in decoder.receivers)
    assert decoder.imu_samples == {}


def test_feed_link_bytes_rejects_chunk_over_limit():
    """
    A 140000-byte chunk raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StreamDecoder().feed_link_bytes(bytes(140000))
    assert message_follows_standard(caught.value)


def test_feed_link_bytes_rejects_carry_longer_than_one_frame():
    """
    With 5000 bytes already carried, the next call raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    decoder = StreamDecoder()
    decoder.link_pending.extend(bytes(5000))
    with pytest.raises(RuntimeError) as caught:
        decoder.feed_link_bytes(b"")
    assert message_follows_standard(caught.value)


def test_stream_decoder_starts_with_five_empty_receivers():
    """
    A new decoder holds five receivers with nothing decoded and link counters at their start values.

    Raises
    ------
    AssertionError
        If the receiver count or a starting counter is wrong.
    """
    decoder = StreamDecoder()
    assert len(decoder.receivers) == 5
    assert all(receiver == ReceiverState() for receiver in decoder.receivers)
    assert decoder.link_counts == {"frames": 0, "rejected": 0, "gaps": 0, "last_seq": -1}


def test_stream_decoder_rejects_hand_built_receiver_list():
    """
    Constructing a decoder with one receiver state raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StreamDecoder(receivers=[ReceiverState()])
    assert message_follows_standard(caught.value)


def test_stream_decoder_rejects_console_history_over_limit():
    """
    Constructing a decoder with 201 console lines raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StreamDecoder(console_lines=["line"] * 201)
    assert message_follows_standard(caught.value)
