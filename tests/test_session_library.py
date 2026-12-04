"""
Unit tests of runtime.session_library: listing sessions, their time span, the table text and copying.

Module Metadata
---------------
Layer          : tests
Domain / Units : session folders, UTC time, bytes
Timing         : offline
Depends On     : runtime.session_library, frame_builders, pytest
"""

import dataclasses
from datetime import datetime, timezone
from pathlib import Path

import pytest
from frame_builders import message_follows_standard, nav_pvt_payload, ubx_frame_bytes

from runtime import session_library
from runtime.session_library import copy_sessions, edge_utc_time, list_sessions, session_table_text


def pvt_bytes(hour: int, minute: int, valid_bits: int) -> bytes:
    """
    Complete UBX-NAV-PVT frame dated 2026-05-30 at a given hour and minute.

    Parameters
    ----------
    hour : int
        UTC hour. [Unit: h] [Domain: UTC] [Range: 0, 23]
    minute : int
        UTC minute. [Unit: min] [Domain: UTC] [Range: 0, 59]
    valid_bits : int
        The valid byte; 3 marks date and time valid. [Unit: ND] [Domain: Scalar] [Range: 0, 255]

    Returns
    -------
    bytes
        UBX frame, 100 bytes. [Unit: bytes] [Domain: byte sequence]

    Raises
    ------
    struct.error
        If a field does not fit its width.
    """
    return ubx_frame_bytes(0x01, 0x07, nav_pvt_payload(21.3, -157.7, 2, (2026, 5, 30, hour, minute, 0, valid_bits)))


def make_card(root: Path) -> None:
    """
    Card layout for these tests: two sessions with positions, one with IMU data only, one folder that is no session.

    Parameters
    ----------
    root : Path
        Existing empty folder. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    OSError
        If the folder is not writable.
    """
    spans = {"LIGHTHOUSE_0001": (8, 0, 8, 30), "LIGHTHOUSE_0002": (9, 0, 11, 15)}
    for name, (start_hour, start_minute, end_hour, end_minute) in spans.items():
        folder = root / name
        folder.mkdir()
        log_bytes = pvt_bytes(start_hour, start_minute, 3) + b"noise" + pvt_bytes(end_hour, end_minute, 3)
        (folder / "uart0.ubx").write_bytes(log_bytes)
        (folder / "uart1.ubx").write_bytes(b"")
        (folder / "imu0.bin").write_bytes(bytes(1000))
    (root / "LIGHTHOUSE_0003").mkdir()
    (root / "LIGHTHOUSE_0003" / "imu0.bin").write_bytes(bytes(10))
    (root / "not_a_session").mkdir()


def test_edge_utc_time_finds_first_and_last_valid_epoch():
    """
    In a block with epochs at 08:00, 08:01 (time not valid) and 08:09, the first is 08:00 and the last is 08:09.

    Raises
    ------
    AssertionError
        If an epoch without a valid time is used, or the wrong end is returned.
    """
    block = b"xx" + pvt_bytes(8, 0, 3) + pvt_bytes(8, 1, 0) + pvt_bytes(8, 9, 3) + pvt_bytes(8, 30, 3)[:-5]
    assert edge_utc_time(block, False) == datetime(2026, 5, 30, 8, 0, tzinfo=timezone.utc)
    assert edge_utc_time(block, True) == datetime(2026, 5, 30, 8, 9, tzinfo=timezone.utc)


def test_edge_utc_time_gives_none_without_position_messages():
    """
    A block with no NAV-PVT frame gives no time.

    Raises
    ------
    AssertionError
        If a time is invented for a log without positions.
    """
    assert edge_utc_time(b"no frames here", True) is None


def test_edge_utc_time_rejects_block_over_twice_the_probe():
    """
    A 200000-byte block raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        edge_utc_time(bytes(200000), False)
    assert message_follows_standard(caught.value)


def test_edge_utc_time_rejects_count_in_place_of_flag():
    """
    Passing 1 where the flag belongs raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        edge_utc_time(b"", 1)
    assert message_follows_standard(caught.value)


def test_list_sessions_orders_newest_first_with_unknown_last(tmp_path):
    """
    Three sessions list newest first, the one without positions last, and a folder with no session file is left out.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the order is wrong or a non-session folder is listed.
    """
    make_card(tmp_path)
    entries = list_sessions(tmp_path)
    assert [entry.folder.name for entry in entries] == ["LIGHTHOUSE_0002", "LIGHTHOUSE_0001", "LIGHTHOUSE_0003"]
    assert entries[0].duration_sec == 2 * 3600 + 15 * 60
    assert (entries[0].file_count_nd, entries[0].size_bytes) == (3, 1205)
    assert entries[0].replay_path.name == "uart0.ubx"
    assert (entries[2].start_utc, entries[2].replay_path) == (None, None)


def test_list_sessions_rejects_missing_folder(tmp_path):
    """
    Listing a folder that does not exist raises ValueError.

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
        list_sessions(tmp_path / "absent")
    assert message_follows_standard(caught.value)


def test_list_sessions_rejects_more_folders_than_limit(tmp_path, monkeypatch):
    """
    With the session limit set to 2, a card holding 4 folders raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    make_card(tmp_path)
    monkeypatch.setattr(session_library, "MAX_SESSIONS_ND", 2)
    with pytest.raises(ValueError) as caught:
        list_sessions(tmp_path)
    assert message_follows_standard(caught.value)


def test_session_table_text_formats_time_duration_and_size(tmp_path):
    """
    A 2 h 15 min session reads as its UTC start, 2:15:00 and megabytes; a session without positions reads Unknown.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If a cell is formatted differently.
    """
    make_card(tmp_path)
    rows = session_table_text(list_sessions(tmp_path))
    assert rows[0] == ("LIGHTHOUSE_0002", "2026-05-30 09:00:00 UTC", "2:15:00", "0.0 MB", "3")
    assert rows[2][:3] == ("LIGHTHOUSE_0003", "Unknown", "Unknown")


def test_session_table_text_rejects_more_entries_than_limit(tmp_path, monkeypatch):
    """
    With the session limit set to 2, formatting 3 entries raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    make_card(tmp_path)
    entries = list_sessions(tmp_path)
    monkeypatch.setattr(session_library, "MAX_SESSIONS_ND", 2)
    with pytest.raises(ValueError) as caught:
        session_table_text(entries)
    assert message_follows_standard(caught.value)


def test_session_table_text_rejects_negative_duration(tmp_path):
    """
    An entry with a duration of -1 s raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    make_card(tmp_path)
    entry = list_sessions(tmp_path)[0]
    with pytest.raises(ValueError) as caught:
        session_table_text([dataclasses.replace(entry, duration_sec=-1.0)])
    assert message_follows_standard(caught.value)


def test_copy_sessions_copies_only_the_chosen_sessions(tmp_path):
    """
    Copying the second and third of three sessions leaves the first uncopied and the card unchanged.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If an unchosen session is copied, a file is missing, or the card changes.
    """
    card = tmp_path / "card"
    target = tmp_path / "target"
    card.mkdir()
    target.mkdir()
    make_card(card)
    entries = list_sessions(card)
    copied = copy_sessions([entries[1], entries[2]], target)
    assert sorted(path.name for path in copied) == ["LIGHTHOUSE_0001", "LIGHTHOUSE_0003"]
    assert (target / "LIGHTHOUSE_0001" / "imu0.bin").stat().st_size == 1000
    assert not (target / "LIGHTHOUSE_0002").exists()
    assert len(list_sessions(card)) == 3


def test_copy_sessions_rejects_empty_selection(tmp_path):
    """
    Copying with no session chosen raises ValueError.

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
        copy_sessions([], tmp_path)
    assert message_follows_standard(caught.value)


def test_copy_sessions_rejects_missing_target_folder(tmp_path):
    """
    Copying into a folder that does not exist raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    make_card(tmp_path)
    with pytest.raises(ValueError) as caught:
        copy_sessions(list_sessions(tmp_path), tmp_path / "absent")
    assert message_follows_standard(caught.value)
