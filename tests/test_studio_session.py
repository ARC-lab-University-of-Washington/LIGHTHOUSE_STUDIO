"""
Unit tests of runtime.studio_session: connect, poll, capture, map projection, track and export.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte streams, WGS84 deg, px, files
Timing         : offline
Depends On     : runtime.studio_session, runtime.byte_sources, frame_builders, pytest
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from frame_builders import board_stream_bytes, message_follows_standard

from runtime import byte_sources, studio_session
from runtime.studio_session import StudioSession

# [UNIT: deg, deg, m, m, ND, ND] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, one track point near Makai pier]
TRACK_POINT = (21.3196, -157.6665, 2.0, 0.006, 4, 24)


def replaying_session(tmp_path: Path) -> StudioSession:
    """
    Session that replays the one-second board stream and captures under the test's own folder.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Returns
    -------
    StudioSession
        Session with the replay open and nothing polled yet. [Unit: ND] [Domain: StudioSession]

    Raises
    ------
    OSError
        If the folder is not writable.
    """
    log_path = tmp_path / "board_stream.bin"
    log_path.write_bytes(board_stream_bytes())
    session = StudioSession()
    session.capture_root = tmp_path / "captures"
    session.open_replay(log_path)
    return session


def test_new_session_reports_idle():
    """
    A session with nothing open polls to an empty label, no fix, no receiver reporting and three idle device rows.

    Raises
    ------
    AssertionError
        If an idle session reports a source, a fix or a reporting sensor.
    """
    snapshot = StudioSession().poll()
    assert (snapshot.source_label, snapshot.fused_fix, snapshot.fix_quality_text) == ("", None, "-")
    assert (snapshot.capturing, snapshot.reporting_count_nd) == (False, 0)
    assert [row.detail_text for row in snapshot.device_rows] == ["No data"] * 3


def test_poll_reports_all_sources_of_board_stream(tmp_path):
    """
    One poll of a replayed board stream reports five receivers, RTK fixed from five receivers, both IMUs and the board.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If a receiver, an IMU or the board row is missing, or the fused sigma is not 14 mm over root 5.
    """
    session = replaying_session(tmp_path)
    snapshot = session.poll()
    assert (snapshot.reporting_count_nd, snapshot.fix_quality_text) == (5, "RTK fixed")
    assert snapshot.fused_fix.receivers_used_nd == 5
    assert snapshot.fused_fix.sigma_m == pytest.approx(0.014 / 5 ** 0.5)
    assert [row.name_text for row in snapshot.receiver_rows] == ["GPS1", "GPS2", "GPS3", "GPS4", "GPS5"]
    assert [row.reporting for row in snapshot.device_rows] == [True, True, True]
    assert "fw 0.4.0" in snapshot.device_rows[2].detail_text
    assert snapshot.nmea_lines == (snapshot.fused_fix.gga_sentence,)
    assert snapshot.console_lines == ("[SD] Mounted at /fs", "bring-up text line", "done")


def test_capture_writes_raw_bytes_and_track_files(tmp_path):
    """
    A capture around one poll saves exactly the bytes read, the fused sentence, and the three track files.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If a capture file is missing or the raw file differs from the stream.
    """
    session = replaying_session(tmp_path)
    capture_dir = session.start_capture()
    snapshot = session.poll()
    session.stop_capture()
    assert snapshot.capturing
    assert (capture_dir / "raw_stream.bin").read_bytes() == board_stream_bytes()
    assert (capture_dir / "fused.nmea").read_bytes() == (snapshot.fused_fix.gga_sentence + "\r\n").encode("ascii")
    assert sorted(path.name for path in capture_dir.iterdir()) == [
        "fused.nmea", "raw_stream.bin", "track.csv", "track.gpx", "track.nmea"]
    assert session.poll().capturing is False


def test_open_serial_connects_to_named_port(monkeypatch):
    """
    Opening a serial port returns its device path as the label and makes it the session's source.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If the label is wrong or no source is set.
    """
    port = SimpleNamespace(is_open=True, in_waiting=0, read=lambda size: b"", close=lambda: None)
    monkeypatch.setattr(byte_sources.serial, "Serial", lambda *args, **kwargs: port)
    session = StudioSession()
    assert session.open_serial("/dev/cu.usbmodem1", 921600) == "/dev/cu.usbmodem1"
    assert session.poll().source_label == "/dev/cu.usbmodem1"


def test_stop_capture_without_a_fix_writes_no_track_files(tmp_path):
    """
    Stopping a capture during which no position arrived closes the files quietly and writes no track files.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If stopping raises, or track files appear for an empty track.
    """
    session = replaying_session(tmp_path)
    capture_dir = session.start_capture()
    session.stop_capture()
    assert sorted(path.name for path in capture_dir.iterdir()) == ["fused.nmea", "raw_stream.bin"]


def test_disconnect_clears_source_track_and_receivers(tmp_path):
    """
    After a poll with data, disconnect leaves no source, no fix, an empty track and five empty receivers.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If state from the closed source survives the disconnect.
    """
    session = replaying_session(tmp_path)
    session.poll()
    session.disconnect()
    snapshot = session.poll()
    assert (snapshot.source_label, snapshot.fused_fix, snapshot.reporting_count_nd) == ("", None, 0)
    assert (session.track_llh, session.nmea_history) == ([], [])


def test_track_polyline_px_keeps_points_inside_margin():
    """
    A 100 m north-south track projects inside the 24 px margin of a 400 by 300 box, north at the top.

    Raises
    ------
    AssertionError
        If a point leaves the margin or north is drawn downward.
    """
    session = StudioSession()
    session.track_llh = [TRACK_POINT, (21.3205,) + TRACK_POINT[1:]]
    polyline = session.track_polyline_px(400.0, 300.0)
    assert all(23.999 <= x_px <= 376.001 and 23.999 <= y_px <= 276.001 for x_px, y_px in polyline)
    assert polyline[1][1] < polyline[0][1]
    assert polyline[0][0] == pytest.approx(polyline[1][0])
    assert StudioSession().track_polyline_px(400.0, 300.0) == []


def test_track_points_since_returns_only_new_points():
    """
    With three points recorded, asking from 2 returns the third; asking from 5, past the end, returns all three.

    Raises
    ------
    AssertionError
        If old points are repeated or a cleared track is not resent.
    """
    session = StudioSession()
    session.track_llh = [TRACK_POINT, TRACK_POINT, (21.33,) + TRACK_POINT[1:]]
    assert session.track_points_since(2) == [(21.33, -157.6665, 4)]
    assert len(session.track_points_since(0)) == 3
    assert len(session.track_points_since(5)) == 3


def test_track_table_text_formats_each_cell():
    """
    A track point becomes six text cells: 9-decimal degrees, 3-decimal meters and whole counts.

    Raises
    ------
    AssertionError
        If a cell has the wrong number of decimals.
    """
    session = StudioSession()
    session.track_llh = [TRACK_POINT]
    assert session.track_table_text() == [("21.319600000", "-157.666500000", "2.000", "0.006", "4", "24")]


def test_write_track_files_writes_nmea_gpx_and_csv(tmp_path):
    """
    After a poll with a fix, the three track files are written with one point each.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If a file is missing or does not hold the fused point.
    """
    session = replaying_session(tmp_path)
    snapshot = session.poll()
    written = session.write_track_files(tmp_path)
    assert [path.name for path in written] == ["track.gpx", "track.csv", "track.nmea"]
    assert written[0].read_text().count("<trkpt") == 1
    assert written[1].read_text().splitlines()[0].startswith("lat_deg,lon_deg,height_msl_m")
    assert written[2].read_bytes() == (snapshot.fused_fix.gga_sentence + "\r\n").encode("ascii")


def test_export_raw_copies_finished_capture(tmp_path):
    """
    A finished capture folder is copied whole into the chosen folder.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the copy lacks the raw stream.
    """
    session = replaying_session(tmp_path)
    session.start_capture()
    session.poll()
    session.stop_capture()
    target = tmp_path / "export"
    target.mkdir()
    copied = session.export_raw(target)
    assert (copied / "raw_stream.bin").read_bytes() == board_stream_bytes()


def test_session_rejects_receiver_count_of_zero(monkeypatch):
    """
    Building a session with RECEIVER_COUNT_ND set to 0 raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    monkeypatch.setattr(studio_session, "RECEIVER_COUNT_ND", 0)
    with pytest.raises(RuntimeError) as caught:
        StudioSession()
    assert message_follows_standard(caught.value)


def test_session_rejects_capture_root_outside_home(monkeypatch):
    """
    Building a session with an absolute capture folder outside the home folder raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    monkeypatch.setattr(studio_session, "CAPTURE_ROOT_DIR", "/outside-home")
    with pytest.raises(RuntimeError) as caught:
        StudioSession()
    assert message_follows_standard(caught.value)


def test_open_serial_rejects_empty_device_path():
    """
    Opening a serial port with no device path raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().open_serial("", 921600)
    assert message_follows_standard(caught.value)


def test_open_serial_rejects_zero_baud():
    """
    Opening a serial port at 0 baud raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().open_serial("/dev/cu.usbmodem1", 0)
    assert message_follows_standard(caught.value)


def test_open_replay_rejects_missing_file(tmp_path):
    """
    Replaying a path that does not exist raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().open_replay(tmp_path / "absent.bin")
    assert message_follows_standard(caught.value)


def test_open_replay_rejects_path_without_file_name():
    """
    Replaying the root folder, which has no file name, raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().open_replay(Path("/"))
    assert message_follows_standard(caught.value)


def test_disconnect_rejects_capture_left_open(monkeypatch):
    """
    If stopping capture leaves the raw file open, disconnect raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    monkeypatch.setattr(session, "stop_capture", lambda: None)
    session.raw_capture = object()
    with pytest.raises(RuntimeError) as caught:
        session.disconnect()
    assert message_follows_standard(caught.value)


def test_disconnect_rejects_decoder_with_no_receivers(monkeypatch):
    """
    If the fresh decoder holds no receivers, disconnect raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    real_decoder = studio_session.StreamDecoder
    session = StudioSession()
    monkeypatch.setattr(studio_session, "StreamDecoder", lambda: SimpleNamespace(receivers=[]))
    assert real_decoder is not studio_session.StreamDecoder
    with pytest.raises(RuntimeError) as caught:
        session.disconnect()
    assert message_follows_standard(caught.value)


def test_start_capture_rejects_session_without_source():
    """
    Starting a capture with nothing connected raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(RuntimeError) as caught:
        StudioSession().start_capture()
    assert message_follows_standard(caught.value)


def test_start_capture_rejects_second_start(tmp_path):
    """
    Starting a capture while one is running raises RuntimeError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = replaying_session(tmp_path)
    session.start_capture()
    with pytest.raises(RuntimeError) as caught:
        session.start_capture()
    assert message_follows_standard(caught.value)
    session.stop_capture()


def test_stop_capture_rejects_nmea_file_without_raw_file():
    """
    With only the NMEA capture file open, stopping raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    session.nmea_capture = object()
    with pytest.raises(RuntimeError) as caught:
        session.stop_capture()
    assert message_follows_standard(caught.value)


def test_stop_capture_rejects_capture_folder_that_vanished(tmp_path):
    """
    If the capture folder is no longer where capture started it, stopping raises RuntimeError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = replaying_session(tmp_path)
    session.start_capture()
    open_files = (session.raw_capture, session.nmea_capture)
    session.capture_dir = tmp_path / "moved_away"
    with pytest.raises(RuntimeError) as caught:
        session.stop_capture()
    assert message_follows_standard(caught.value)
    open_files[0].close()
    open_files[1].close()


def test_poll_rejects_decoder_that_lost_a_receiver():
    """
    Polling after a receiver state was removed from the decoder raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    session.decoder.receivers.pop()
    with pytest.raises(RuntimeError) as caught:
        session.poll()
    assert message_follows_standard(caught.value)


def test_poll_rejects_track_over_point_limit():
    """
    Polling with 7201 track points, one over the limit, raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    session.track_llh = [TRACK_POINT] * 7201
    with pytest.raises(RuntimeError) as caught:
        session.poll()
    assert message_follows_standard(caught.value)


def test_fold_latest_fix_rejects_chunk_over_limit():
    """
    Folding a 140000-byte chunk raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(RuntimeError) as caught:
        StudioSession().fold_latest_fix(bytes(140000))
    assert message_follows_standard(caught.value)


def test_fold_latest_fix_rejects_single_open_capture_file():
    """
    Folding with the raw capture open and the NMEA capture closed raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    session.raw_capture = object()
    with pytest.raises(RuntimeError) as caught:
        session.fold_latest_fix(b"")
    assert message_follows_standard(caught.value)


def test_track_polyline_px_rejects_box_narrower_than_margins():
    """
    A 10 px wide box, narrower than two margins, raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().track_polyline_px(10.0, 300.0)
    assert message_follows_standard(caught.value)


def test_track_polyline_px_rejects_not_a_number_latitude():
    """
    A track point whose latitude is not a number raises ArithmeticError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    session.track_llh = [(float("nan"),) + TRACK_POINT[1:]]
    with pytest.raises(ArithmeticError) as caught:
        session.track_polyline_px(400.0, 300.0)
    assert message_follows_standard(caught.value)


def test_track_points_since_rejects_negative_start():
    """
    A start index of -1 raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().track_points_since(-1)
    assert message_follows_standard(caught.value)


def test_track_points_since_rejects_start_over_point_limit():
    """
    A start index of 7201 raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().track_points_since(7201)
    assert message_follows_standard(caught.value)


def test_track_table_text_rejects_track_over_point_limit():
    """
    Formatting 7201 track points raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    session.track_llh = [TRACK_POINT] * 7201
    with pytest.raises(RuntimeError) as caught:
        session.track_table_text()
    assert message_follows_standard(caught.value)


def test_track_table_text_rejects_point_with_three_fields():
    """
    A track point holding three fields in place of six raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    session.track_llh = [TRACK_POINT[:3]]
    with pytest.raises(RuntimeError) as caught:
        session.track_table_text()
    assert message_follows_standard(caught.value)


def test_write_track_files_rejects_missing_folder(tmp_path):
    """
    Writing track files into a folder that does not exist raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    session = StudioSession()
    session.track_llh = [TRACK_POINT]
    with pytest.raises(ValueError) as caught:
        session.write_track_files(tmp_path / "absent")
    assert message_follows_standard(caught.value)


def test_write_track_files_rejects_empty_track(tmp_path):
    """
    Writing track files before any position raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().write_track_files(tmp_path)
    assert message_follows_standard(caught.value)


def test_export_raw_rejects_missing_folder(tmp_path):
    """
    Exporting the raw capture into a folder that does not exist raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().export_raw(tmp_path / "absent")
    assert message_follows_standard(caught.value)


def test_export_raw_rejects_session_that_never_captured(tmp_path):
    """
    Exporting the raw capture before any capture was made raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        StudioSession().export_raw(tmp_path)
    assert message_follows_standard(caught.value)


def test_poll_flags_source_that_sends_nothing(tmp_path, monkeypatch):
    """
    A source open for more than three seconds with no byte received is flagged silent; one that sends is not.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If a silent port is not flagged, or a working one is.
    """
    empty_log = tmp_path / "one_byte.bin"
    empty_log.write_bytes(b"\x00")
    session = StudioSession()
    session.open_replay(empty_log)
    session.byte_source.read_available = lambda: b""
    monkeypatch.setattr(studio_session.time, "monotonic", lambda: session.source_open_sec + 4.0)
    assert session.poll().silent_source
    session.byte_source.read_available = lambda: b"x"
    assert not session.poll().silent_source
    session.disconnect()
