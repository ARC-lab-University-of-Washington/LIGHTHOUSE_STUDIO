"""
Unit tests of runtime.session_library and models.ubx_messages.decode_nav_pvt_utc.

Module Metadata
---------------
Layer          : tests
Domain / Units : session folders, UTC time, bytes
Timing         : offline
Depends On     : core.ubx_frame, models.ubx_messages, runtime.session_library, pytest
"""

import re
import struct
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.ubx_frame import UbxFrame, fletcher8_checksum
from models.ubx_messages import decode_nav_pvt_utc
from runtime.session_library import copy_sessions, edge_utc_time, list_sessions, session_table_text

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.4, three-sentence message pattern]
MESSAGE_PATTERN = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+$"


def pvt_frame_bytes(hour: int, minute: int, valid_bits: int) -> bytes:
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
        UBX frame, 100 bytes. [Unit: bytes] [Domain: byte sequence] Checksum is correct.

    Raises
    ------
    struct.error
        If a field does not fit its width.
    """
    payload = bytearray(92)
    struct.pack_into("<4xHBBBBBB", payload, 0, 2026, 5, 30, hour, minute, 0, valid_bits)
    body = bytes((0x01, 0x07)) + (92).to_bytes(2, "little") + bytes(payload)
    return b"\xb5\x62" + body + bytes(fletcher8_checksum(body))


def make_library(root: Path) -> None:
    """
    Three session folders and one stray folder under a root.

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
    for name, (start_h, start_m, end_h, end_m) in spans.items():
        folder = root / name
        folder.mkdir()
        log_bytes = pvt_frame_bytes(start_h, start_m, 3) + b"noise" + pvt_frame_bytes(end_h, end_m, 3)
        (folder / "uart0.ubx").write_bytes(log_bytes)
        (folder / "uart1.ubx").write_bytes(b"")
        (folder / "imu0.bin").write_bytes(bytes(1000))
    (root / "LIGHTHOUSE_0003").mkdir()
    (root / "LIGHTHOUSE_0003" / "imu0.bin").write_bytes(bytes(10))
    (root / "not_a_session").mkdir()


def test_decode_nav_pvt_utc_reads_time_and_honors_valid_bits():
    """
    Behavior under test: decode nav pvt utc reads time and honors valid bits.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    valid_frame = UbxFrame(0x01, 0x07, pvt_frame_bytes(23, 26, 3)[6:98])
    assert decode_nav_pvt_utc(valid_frame) == datetime(2026, 5, 30, 23, 26, 0, tzinfo=timezone.utc)
    assert decode_nav_pvt_utc(UbxFrame(0x01, 0x07, pvt_frame_bytes(23, 26, 1)[6:98])) is None
    assert decode_nav_pvt_utc(UbxFrame(0x01, 0x07, pvt_frame_bytes(23, 26, 2)[6:98])) is None
    for bad_frame in (UbxFrame(0x02, 0x15, bytes(92)), UbxFrame(0x01, 0x07, bytes(20))):
        with pytest.raises(ValueError) as caught:
            decode_nav_pvt_utc(bad_frame)
        assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_edge_utc_time_picks_first_and_last():
    """
    Behavior under test: edge utc time picks first and last.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    block = b"xx" + pvt_frame_bytes(8, 0, 3) + pvt_frame_bytes(8, 1, 0) + pvt_frame_bytes(8, 2, 3)[:-5]
    assert edge_utc_time(block, False).minute == 0
    assert edge_utc_time(block + pvt_frame_bytes(8, 9, 3), True).minute == 9
    assert edge_utc_time(b"no frames here", True) is None
    for bad_args in ((bytes(200000), False), (b"", 1)):
        with pytest.raises(ValueError) as caught:
            edge_utc_time(*bad_args)
        assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_list_sessions_orders_newest_first_and_formats(tmp_path):
    """
    Behavior under test: list sessions orders newest first and formats.

    Parameters
    ----------
    tmp_path : Path
        Fresh folder from pytest. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    make_library(tmp_path)
    entries = list_sessions(tmp_path)
    assert [entry.folder.name for entry in entries] == ["LIGHTHOUSE_0002", "LIGHTHOUSE_0001", "LIGHTHOUSE_0003"]
    assert entries[0].replay_path.name == "uart0.ubx"
    assert entries[2].replay_path is None
    rows = session_table_text(entries)
    assert rows[0] == ("LIGHTHOUSE_0002", "2026-05-30 09:00:00 UTC", "2:15:00", "0.0 MB", "3")
    assert rows[2][1:3] == ("Unknown", "Unknown")


def test_list_sessions_rejects_missing_root(tmp_path):
    """
    Behavior under test: list sessions rejects missing root.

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
        list_sessions(tmp_path / "absent")
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_copy_sessions_copies_any_chosen_subset(tmp_path):
    """
    Behavior under test: copy sessions copies any chosen subset.

    Parameters
    ----------
    tmp_path : Path
        Fresh folder from pytest. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    card = tmp_path / "card"
    target = tmp_path / "target"
    card.mkdir()
    target.mkdir()
    make_library(card)
    entries = list_sessions(card)
    copied = copy_sessions([entries[1], entries[2]], target)
    assert sorted(path.name for path in copied) == ["LIGHTHOUSE_0001", "LIGHTHOUSE_0003"]
    assert (target / "LIGHTHOUSE_0001" / "imu0.bin").stat().st_size == 1000
    assert not (target / "LIGHTHOUSE_0002").exists()
    assert len(list_sessions(card)) == 3
    for bad_args in (([], target), (entries, tmp_path / "absent")):
        with pytest.raises(ValueError) as caught:
            copy_sessions(*bad_args)
        assert re.match(MESSAGE_PATTERN, str(caught.value))
