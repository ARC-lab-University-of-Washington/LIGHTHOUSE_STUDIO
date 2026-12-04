"""
Unit tests of runtime.byte_sources: the port list, the serial source and the replay source.

Module Metadata
---------------
Layer          : tests
Domain / Units : byte streams, device paths
Timing         : offline
Depends On     : runtime.byte_sources, frame_builders, data/samples, pytest
"""

from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
import serial
from frame_builders import message_follows_standard

from runtime import byte_sources
from runtime.byte_sources import (
    REPLAY_CHUNK_BYTES, ReplayByteSource, SerialByteSource, find_board_ports, list_serial_ports, preferred_port,
)

# [UNIT: ND] [REF: data/README.md, recorded NMEA sample]
NMEA_SAMPLE = Path(__file__).resolve().parents[1] / "data/samples/postcard_nmea_2026-07-22_excerpt.txt"


def open_scripted_port(monkeypatch, waiting_bytes: int) -> SerialByteSource:
    """
    SerialByteSource over a stand-in port that holds the bytes 'abcde' and reports a chosen waiting count.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps serial.Serial for the length of the test. [Unit: ND] [Domain: fixture] [Range: N/A]
    waiting_bytes : int
        Value the stand-in reports as in_waiting. [Unit: bytes] [Domain: Scalar] [Range: -1, 5]

    Returns
    -------
    SerialByteSource
        Source opened on '/dev/cu.usbmodem1'. [Unit: ND] [Domain: SerialByteSource]

    Raises
    ------
    ValueError
        If the source rejects the device path or the baud rate.
    """
    port = SimpleNamespace(is_open=True, in_waiting=waiting_bytes, read=lambda size: b"abcde"[:size])
    port.close = partial(setattr, port, "is_open", False)
    monkeypatch.setattr(byte_sources.serial, "Serial", lambda *args, **kwargs: port)
    return SerialByteSource("/dev/cu.usbmodem1", 921600)


def test_list_serial_ports_puts_usb_modem_first(monkeypatch):
    """
    With a Bluetooth port and a USB modem present, the USB modem, where the board appears, is listed first.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If the board's port is not first.
    """
    ports = [SimpleNamespace(device="/dev/cu.Bluetooth-Incoming-Port"), SimpleNamespace(device="/dev/cu.usbmodem14201")]
    monkeypatch.setattr(byte_sources.list_ports, "comports", lambda: ports)
    assert list_serial_ports() == ["/dev/cu.usbmodem14201", "/dev/cu.Bluetooth-Incoming-Port"]


def test_list_serial_ports_rejects_port_without_device_path(monkeypatch):
    """
    A listed port with an empty device path raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    monkeypatch.setattr(byte_sources.list_ports, "comports", lambda: [SimpleNamespace(device="")])
    with pytest.raises(RuntimeError) as caught:
        list_serial_ports()
    assert message_follows_standard(caught.value)


def test_list_serial_ports_rejects_listing_of_300_ports(monkeypatch):
    """
    A listing of 300 ports raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    ports = [SimpleNamespace(device=f"/dev/cu.port{idx}") for idx in range(300)]
    monkeypatch.setattr(byte_sources.list_ports, "comports", lambda: ports)
    with pytest.raises(RuntimeError) as caught:
        list_serial_ports()
    assert message_follows_standard(caught.value)


def test_serial_source_reads_what_is_waiting(monkeypatch):
    """
    With 5 bytes waiting in the port, read_available returns those 5 bytes and the label is the device path.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If the bytes or the label are wrong.
    """
    source = open_scripted_port(monkeypatch, 5)
    assert source.read_available() == b"abcde"
    assert source.label_text == "/dev/cu.usbmodem1"


def test_serial_source_rejects_read_after_close(monkeypatch):
    """
    Reading after close_source raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    source = open_scripted_port(monkeypatch, 5)
    source.close_source()
    with pytest.raises(RuntimeError) as caught:
        source.read_available()
    assert message_follows_standard(caught.value)


def test_serial_source_rejects_negative_waiting_count(monkeypatch):
    """
    A driver that reports -1 bytes waiting raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    source = open_scripted_port(monkeypatch, -1)
    with pytest.raises(RuntimeError) as caught:
        source.read_available()
    assert message_follows_standard(caught.value)


def test_serial_source_rejects_port_that_stays_open(monkeypatch):
    """
    A port that still reports open after close raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    source = open_scripted_port(monkeypatch, 0)
    source.port_link.close = partial(setattr, source.port_link, "is_open", True)
    with pytest.raises(RuntimeError) as caught:
        source.close_source()
    assert message_follows_standard(caught.value)


def test_serial_source_rejects_close_without_label(monkeypatch):
    """
    Closing a source whose label was cleared raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    source = open_scripted_port(monkeypatch, 0)
    source.label_text = ""
    with pytest.raises(RuntimeError) as caught:
        source.close_source()
    assert message_follows_standard(caught.value)


def test_serial_source_rejects_empty_device_path():
    """
    Opening with an empty device path raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        SerialByteSource("", 921600)
    assert message_follows_standard(caught.value)


def test_serial_source_rejects_zero_baud():
    """
    Opening at 0 baud raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        SerialByteSource("/dev/cu.usbmodem1", 0)
    assert message_follows_standard(caught.value)


def test_serial_source_passes_on_error_for_absent_port():
    """
    Opening a device path that does not exist raises pyserial's SerialException.

    Raises
    ------
    AssertionError
        If an absent port opens without error.
    """
    with pytest.raises(serial.SerialException):
        SerialByteSource("/dev/lighthouse-port-that-does-not-exist", 921600)


def test_replay_source_hands_out_one_chunk_per_read():
    """
    Each read of the recorded log returns REPLAY_CHUNK_BYTES, in file order.

    Raises
    ------
    AssertionError
        If a chunk has the wrong size or order.
    """
    source = ReplayByteSource(NMEA_SAMPLE)
    first_chunk = source.read_available()
    assert first_chunk + source.read_available() == NMEA_SAMPLE.read_bytes()[:REPLAY_CHUNK_BYTES * 2]
    assert source.label_text == NMEA_SAMPLE.name
    source.close_source()


def test_replay_source_returns_empty_at_end_of_log(tmp_path):
    """
    After a 10-byte log is read once, the next read returns no bytes.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the source repeats or invents bytes at the end.
    """
    log_path = tmp_path / "short.ubx"
    log_path.write_bytes(bytes(10))
    source = ReplayByteSource(log_path)
    assert (len(source.read_available()), source.read_available()) == (10, b"")
    source.close_source()


def test_replay_source_rejects_read_after_close():
    """
    Reading after close_source raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    source = ReplayByteSource(NMEA_SAMPLE)
    source.close_source()
    with pytest.raises(RuntimeError) as caught:
        source.read_available()
    assert message_follows_standard(caught.value)


def test_replay_source_rejects_read_longer_than_asked():
    """
    A file object that returns more bytes than asked raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    source = ReplayByteSource(NMEA_SAMPLE)
    source.log_file.close()
    source.log_file = SimpleNamespace(closed=False, read=lambda size: bytes(size + 1))
    with pytest.raises(RuntimeError) as caught:
        source.read_available()
    assert message_follows_standard(caught.value)


def test_replay_source_rejects_file_that_stays_open():
    """
    A file that still reports open after close raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    source = ReplayByteSource(NMEA_SAMPLE)
    source.log_file.close()
    source.log_file = SimpleNamespace(closed=False, close=lambda: None)
    with pytest.raises(RuntimeError) as caught:
        source.close_source()
    assert message_follows_standard(caught.value)


def test_replay_source_rejects_close_without_label():
    """
    Closing a source whose label was cleared raises RuntimeError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    source = ReplayByteSource(NMEA_SAMPLE)
    source.log_file.close()
    source.label_text = ""
    with pytest.raises(RuntimeError) as caught:
        source.close_source()
    assert message_follows_standard(caught.value)


def test_replay_source_rejects_missing_file(tmp_path):
    """
    Opening a path that does not exist raises ValueError.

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
        ReplayByteSource(tmp_path / "absent.ubx")
    assert message_follows_standard(caught.value)


def test_replay_source_rejects_empty_file(tmp_path):
    """
    Opening a zero-byte log raises ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    empty_log = tmp_path / "empty.ubx"
    empty_log.write_bytes(b"")
    with pytest.raises(ValueError) as caught:
        ReplayByteSource(empty_log)
    assert message_follows_standard(caught.value)


def test_find_board_ports_finds_arduino_then_usb_modems(monkeypatch):
    """
    The Arduino board (vendor 0x2341) comes first, then other USB serial modems; system ports are left out.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If a system port is taken for a board, or the Arduino board is not first.
    """
    ports = [SimpleNamespace(device="/dev/cu.debug-console", vid=None),
             SimpleNamespace(device="/dev/cu.Bluetooth-Incoming-Port", vid=None),
             SimpleNamespace(device="/dev/cu.usbmodem102", vid=0x2341),
             SimpleNamespace(device="/dev/ttyACM0", vid=None)]
    monkeypatch.setattr(byte_sources.list_ports, "comports", lambda: ports)
    assert find_board_ports() == ["/dev/cu.usbmodem102", "/dev/ttyACM0"]


def test_find_board_ports_rejects_listing_of_300_ports(monkeypatch):
    """
    A listing of 300 ports raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    ports = [SimpleNamespace(device=f"/dev/cu.port{idx}", vid=None) for idx in range(300)]
    monkeypatch.setattr(byte_sources.list_ports, "comports", lambda: ports)
    with pytest.raises(RuntimeError) as caught:
        find_board_ports()
    assert message_follows_standard(caught.value)


def test_find_board_ports_rejects_port_without_device_path(monkeypatch):
    """
    A listed port with an empty device path raises RuntimeError.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Pytest tool that swaps an attribute for the length of this test. [Unit: ND] [Domain: fixture] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    monkeypatch.setattr(byte_sources.list_ports, "comports", lambda: [SimpleNamespace(device="", vid=None)])
    with pytest.raises(RuntimeError) as caught:
        find_board_ports()
    assert message_follows_standard(caught.value)


def test_preferred_port_moves_off_system_port_when_board_appears():
    """
    With debug-console chosen before the board was plugged in, the picker moves to the board once it appears.

    Raises
    ------
    AssertionError
        If the picker stays on a port that is not the board.
    """
    listed = ["/dev/cu.usbmodem102", "/dev/cu.debug-console"]
    assert preferred_port(listed, ["/dev/cu.usbmodem102"], "/dev/cu.debug-console") == "/dev/cu.usbmodem102"


def test_preferred_port_keeps_users_board_and_falls_back():
    """
    A chosen board is kept; with no board the chosen port is kept, or the first port when it vanished; nothing gives ''.

    Raises
    ------
    AssertionError
        If a valid choice is overridden or an absent port is returned.
    """
    listed = ["/dev/cu.usbmodem1", "/dev/cu.usbmodem2", "/dev/cu.debug-console"]
    boards = ["/dev/cu.usbmodem1", "/dev/cu.usbmodem2"]
    assert preferred_port(listed, boards, "/dev/cu.usbmodem2") == "/dev/cu.usbmodem2"
    assert preferred_port(["/dev/cu.a", "/dev/cu.b"], [], "/dev/cu.b") == "/dev/cu.b"
    assert preferred_port(["/dev/cu.a", "/dev/cu.b"], [], "/dev/cu.gone") == "/dev/cu.a"
    assert preferred_port([], [], "") == ""


def test_preferred_port_rejects_board_missing_from_list():
    """
    A board port that is not in the port list raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        preferred_port(["/dev/cu.a"], ["/dev/cu.usbmodem9"], "")
    assert message_follows_standard(caught.value)


def test_preferred_port_rejects_300_ports():
    """
    A list of 300 ports raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        preferred_port([f"/dev/cu.p{idx}" for idx in range(300)], [], "")
    assert message_follows_standard(caught.value)
