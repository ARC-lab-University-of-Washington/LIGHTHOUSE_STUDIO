"""
Unit tests of runtime.display_text: the window's labels and the map command for a snapshot.

Module Metadata
---------------
Layer          : tests
Domain / Units : display text
Timing         : offline
Depends On     : runtime.display_text, runtime.studio_session, frame_builders, pytest
"""

import dataclasses
from pathlib import Path

import pytest
from frame_builders import board_stream_bytes, message_follows_standard

from runtime.display_text import display_text_of, map_script_of
from runtime.studio_session import SessionSnapshot, StudioSession


def polled_snapshot(tmp_path: Path) -> SessionSnapshot:
    """
    Snapshot after one poll of the replayed one-second board stream.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Returns
    -------
    SessionSnapshot
        Snapshot with five receivers fused. [Unit: ND] [Domain: SessionSnapshot]

    Raises
    ------
    OSError
        If the folder is not writable.
    """
    log_path = tmp_path / "board_stream.bin"
    log_path.write_bytes(board_stream_bytes())
    session = StudioSession()
    session.open_replay(log_path)
    snapshot = session.poll()
    session.disconnect()
    return snapshot


def test_display_text_of_idle_session_invites_connecting():
    """
    With nothing open, the text offers Connect, shows No fix in gray, dashes in the fix panel and eight gray rows.

    Raises
    ------
    AssertionError
        If an idle session is described as connected or shows a reading.
    """
    text = display_text_of(StudioSession().poll())
    assert (text.connected, text.connect_label) == (False, "Connect")
    assert (text.connect_style, text.record_label) == ("prominent", "Record")
    assert text.pill_texts == ('<span style="color:#8E8E93">&#9679;</span> No fix', "0 of 5 receivers", "Not recording")
    assert (text.device_text, text.hud_texts) == ("No device", ("-", "-", "-", "-"))
    assert text.position_text == "Waiting for a position"
    assert text.health_summary == "Not connected. Plug in the board and press Connect."
    assert [row[2] for row in text.row_texts] == ["#C7C7CC"] * 8


def test_display_text_of_board_stream_shows_rtk_fix_in_green(tmp_path):
    """
    After the board stream, the text shows RTK fixed in green, 0.006 m, 24 satellites, 5 receivers and eight green rows.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If a reading or a row differs from the stream's contents.
    """
    text = display_text_of(polled_snapshot(tmp_path))
    assert (text.connected, text.connect_label, text.connect_style) == (True, "Disconnect", "plain")
    assert text.pill_texts[0] == '<span style="color:#34C759">&#9679;</span> RTK fixed'
    assert text.pill_texts[1:] == ("5 of 5 receivers", "Not recording")
    assert text.hud_texts == ("RTK fixed", "0.006 m", "24", "5")
    assert text.position_text == "21.31960020, -157.66650000   height 40.00 m MSL"
    assert text.device_text == "Connected to board_stream.bin"
    assert text.health_summary == "5 of 5 receivers reporting from board_stream.bin"
    row_names = ["GPS1", "GPS2", "GPS3", "GPS4", "GPS5", "IMU0", "IMU1", "Board"]
    assert [row[0] for row in text.row_texts] == row_names
    assert [row[2] for row in text.row_texts] == ["#34C759"] * 8
    assert text.nmea_text.startswith("$GNGGA,")
    assert text.console_text.splitlines() == ["[SD] Mounted at /fs", "bring-up text line", "done"]


def test_display_text_of_shows_elapsed_time_while_capturing(tmp_path):
    """
    While capturing, the record button reads Stop with the elapsed time and the pill reads Recording.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the capture state is not shown.
    """
    capturing = dataclasses.replace(polled_snapshot(tmp_path), capturing=True, capture_elapsed_text="01:05")
    text = display_text_of(capturing)
    assert (text.record_label, text.pill_texts[2]) == ("Stop  01:05", "Recording")


def test_display_text_of_rejects_snapshot_with_four_receiver_rows():
    """
    A snapshot holding four receiver rows raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    snapshot = StudioSession().poll()
    with pytest.raises(ValueError) as caught:
        display_text_of(dataclasses.replace(snapshot, receiver_rows=snapshot.receiver_rows[:4]))
    assert message_follows_standard(caught.value)


def test_display_text_of_rejects_snapshot_with_two_device_rows():
    """
    A snapshot holding two device rows raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    snapshot = StudioSession().poll()
    with pytest.raises(ValueError) as caught:
        display_text_of(dataclasses.replace(snapshot, device_rows=snapshot.device_rows[:2]))
    assert message_follows_standard(caught.value)


def test_map_script_of_draws_points_and_moves_marker(tmp_path):
    """
    With a fix, the command adds the given points and sets the marker, centering the map only on the first fix.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the command lacks a point, the marker call, or the first-fix flag.
    """
    snapshot = polled_snapshot(tmp_path)
    script = map_script_of(snapshot, [(21.3196, -157.6665, 4)], True)
    assert script.startswith("addPoints([[21.3196, -157.6665, 4]]); setFix(21.3196")
    assert script.endswith(", 4, true);")
    assert map_script_of(snapshot, [], False).endswith(", 4, false);")


def test_map_script_of_clears_map_without_fix():
    """
    Without a fix, the command clears the track and the marker.

    Raises
    ------
    AssertionError
        If the map keeps a stale track or marker.
    """
    assert map_script_of(StudioSession().poll(), [], False) == "clearTrack(); clearFix();"


def test_map_script_of_rejects_more_points_than_track_holds():
    """
    Passing 7201 points raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        map_script_of(StudioSession().poll(), [(21.0, -157.0, 4)] * 7201, False)
    assert message_follows_standard(caught.value)


def test_map_script_of_rejects_accuracy_that_is_not_finite(tmp_path):
    """
    A fix whose accuracy is infinite raises ArithmeticError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    snapshot = polled_snapshot(tmp_path)
    endless = dataclasses.replace(snapshot.fused_fix, sigma_m=float("inf"))
    with pytest.raises(ArithmeticError) as caught:
        map_script_of(dataclasses.replace(snapshot, fused_fix=endless), [], False)
    assert message_follows_standard(caught.value)


def test_display_text_tells_user_when_port_is_silent(tmp_path):
    """
    A connected but silent port shows No data in the toolbar and says which port to choose.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the user is not told that the chosen port sends nothing.
    """
    silent = dataclasses.replace(polled_snapshot(tmp_path), silent_source=True)
    text = display_text_of(silent)
    assert text.pill_texts[1] == "No data"
    assert text.health_summary.startswith("Connected to board_stream.bin, but nothing has arrived.")
