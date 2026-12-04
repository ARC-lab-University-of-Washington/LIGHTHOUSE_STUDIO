"""
Byte sources for the decoder: the LIGHTHOUSE board over USB serial, and a recorded log file replayed in chunks.

Module Metadata
---------------
Layer          : runtime
Domain / Units : byte streams; baud rate (bit/s); chunk sizes (bytes)
Timing         : periodic real-time, one non-blocking read per poll at 5 Hz
Depends On     : pyserial; runtime.stream_decoder
"""

from pathlib import Path
from typing import BinaryIO, Final

import serial
from serial.tools import list_ports

from runtime.stream_decoder import MAX_LINK_CHUNK_BYTES

# [UNIT: bit/s] [REF: LIGHTHOUSE_GNSSReciever.ino, setup, Serial.begin(921600)]
BOARD_BAUD_BPS: Final[int] = 921600

# [UNIT: bytes] [REF: Lab notebook GN-2026-11-14, Postcard log, about 2 KB per 0.5 s epoch]
REPLAY_CHUNK_BYTES: Final[int] = 2048

# [UNIT: s] [REF: pySerial 3.5 API, Serial.timeout, 0 gives a non-blocking read]
NON_BLOCKING_TIMEOUT_SEC: Final[float] = 0.0

# [UNIT: ND] [REF: macOS IOKit USB CDC naming, /dev/cu.usbmodem for USB serial devices]
USB_MODEM_MARKER: Final[str] = "usbmodem"

# [UNIT: ND] [REF: USB-IF vendor list, 0x2341 is Arduino SA, maker of the Portenta H7 on the LIGHTHOUSE board]
BOARD_USB_VENDOR_ID: Final[int] = 0x2341

# [UNIT: ND] [REF: Linux cdc-acm driver, USB serial boards appear as /dev/ttyACM<n>]
LINUX_ACM_MARKER: Final[str] = "ttyACM"

# [UNIT: ND] [REF: Lab notebook GN-2026-11-14, a laptop lists fewer than 256 serial ports]
MAX_PORTS_ND: Final[int] = 256


def list_serial_ports() -> list[str]:
    """
    Device paths of the serial ports present now, USB modems first.

    Returns
    -------
    list[str]
        Port device paths such as '/dev/cu.usbmodem14201'. [Unit: ND] [Domain: text] May be empty.

    Raises
    ------
    RuntimeError
        If the operating system port listing returns a port with an empty device path, or more than 256 ports.

    Notes
    -----
    Pre-conditions: none.
    Post-conditions: every entry is a non-empty string.
    Complexity: O(n log n) time in port count.
    References: pySerial 3.5 API, serial.tools.list_ports.comports.
    """
    port_infos = list_ports.comports()
    if len(port_infos) > MAX_PORTS_ND:
        raise RuntimeError(
            f"[byte_sources.list_serial_ports]: {len(port_infos)} ports listed, above MAX_PORTS_ND={MAX_PORTS_ND}. "
            "This occurred because the operating system reported virtual ports in a loop. "
            "To resolve this, unplug and replug the LIGHTHOUSE board."
        )
    device_paths = sorted((port_entry.device for port_entry in port_infos), key=_usb_first_key)
    if not all(device_paths):
        raise RuntimeError(
            "[byte_sources.list_serial_ports]: A port with an empty device path was listed. "
            "This occurred because the serial driver did not report the node name. "
            "To resolve this, reinstall the board USB driver."
        )
    return device_paths



def find_board_ports() -> list[str]:
    """
    Device paths of the ports that look like a LIGHTHOUSE board: an Arduino USB device, or a USB serial modem.

    Returns
    -------
    list[str]
        Board port paths, Arduino devices first. [Unit: ND] [Domain: text] Empty when no board is plugged in.

    Raises
    ------
    RuntimeError
        If the port listing holds more than MAX_PORTS_ND ports, or a port with an empty device path.

    Notes
    -----
    Pre-conditions: none.
    Post-conditions: every entry is also returned by list_serial_ports.
    Complexity: O(n log n) time in port count.
    References: pySerial 3.5 API, ListPortInfo.vid; USB-IF vendor list.
    """
    port_infos = list_ports.comports()
    if len(port_infos) > MAX_PORTS_ND:
        raise RuntimeError(
            f"[byte_sources.find_board_ports]: {len(port_infos)} ports listed, above MAX_PORTS_ND={MAX_PORTS_ND}. "
            "This occurred because the operating system reported virtual ports in a loop. "
            "To resolve this, unplug and replug the LIGHTHOUSE board."
        )
    if not all(port_entry.device for port_entry in port_infos):
        raise RuntimeError(
            "[byte_sources.find_board_ports]: A port with an empty device path was listed. "
            "This occurred because the serial driver did not report the node name. "
            "To resolve this, reinstall the board USB driver."
        )
    arduino_ports = [entry.device for entry in port_infos if getattr(entry, "vid", None) == BOARD_USB_VENDOR_ID]
    modem_ports = [entry.device for entry in port_infos
                   if USB_MODEM_MARKER in entry.device or LINUX_ACM_MARKER in entry.device]
    return sorted(set(arduino_ports)) + sorted(set(modem_ports) - set(arduino_ports))


def preferred_port(listed_ports: list[str], board_ports: list[str], current_port: str) -> str:
    """
    The port the picker should show: the user's choice while it is still a board, otherwise the first board,
    otherwise the user's choice if still present, otherwise the first port.

    Parameters
    ----------
    listed_ports : list[str]
        Every port present now. [Unit: ND] [Domain: text] [Range: N/A]
    board_ports : list[str]
        Ports that look like a LIGHTHOUSE board. [Unit: ND] [Domain: text] [Range: N/A]
    current_port : str
        Port shown in the picker now, '' when none. [Unit: ND] [Domain: text] [Range: N/A]

    Returns
    -------
    str
        A member of listed_ports, or '' when no port is present. [Unit: ND] [Domain: text]

    Raises
    ------
    ValueError
        If a board port is not among the listed ports, or more than MAX_PORTS_ND ports are given.

    Notes
    -----
    Pre-conditions: both lists come from the same moment.
    Post-conditions: a board is chosen over any other port.
    Complexity: O(n) time in port count.
    References: LAB-SPEC-001-lighthouse-stream, Sec. 2.
    """
    if len(listed_ports) > MAX_PORTS_ND:
        raise ValueError(
            f"[byte_sources.preferred_port]: {len(listed_ports)} ports given, above MAX_PORTS_ND={MAX_PORTS_ND}. "
            "This occurred because port lists were joined. "
            "To resolve this, pass the result of one list_serial_ports call."
        )
    if not set(board_ports) <= set(listed_ports):
        raise ValueError(
            f"[byte_sources.preferred_port]: Board ports {sorted(set(board_ports) - set(listed_ports))} are not "
            "among the listed ports. This occurred because the two lists were taken at different moments. "
            "To resolve this, list the ports and the boards one right after the other."
        )
    choice = listed_ports[0] if listed_ports else ""
    if current_port in listed_ports:
        choice = current_port
    if board_ports and current_port not in board_ports:
        choice = board_ports[0]
    return choice

def _usb_first_key(device_path: str) -> tuple[bool, str]:
    """
    Sort key that places USB modem ports, where the board appears, before other ports.

    Parameters
    ----------
    device_path : str
        One device path. [Unit: ND] [Domain: text] [Range: N/A]

    Returns
    -------
    tuple[bool, str]
        (not a USB modem, path). [Unit: ND] [Domain: sort key] Ascending order puts USB modems first.

    Raises
    ------
    ValueError
        If device_path holds a line break or a NUL character.

    Notes
    -----
    Parent : list_serial_ports
    Pre-conditions: none.
    Post-conditions: none.
    Complexity: O(n) time in path length.
    References: macOS IOKit USB CDC device naming.
    """
    # [SPEC-REF]: macOS IOKit, USB CDC ACM device node naming, /dev/cu.usbmodem<location>.
    # [DOMAIN]: device path text.
    if "\n" in device_path:
        raise ValueError(
            f"[byte_sources._usb_first_key]: Device path {device_path!r} holds a line break. "
            "This occurred because the driver reported a malformed name. "
            "To resolve this, reinstall the board USB driver."
        )
    if "\0" in device_path:
        raise ValueError(
            f"[byte_sources._usb_first_key]: Device path {device_path!r} holds a NUL character. "
            "This occurred because the driver reported a malformed name. "
            "To resolve this, reinstall the board USB driver."
        )
    return USB_MODEM_MARKER not in device_path, device_path


class SerialByteSource:
    """
    Non-blocking reader of the LIGHTHOUSE board USB serial port.

    Parameters
    ----------
    device_path : str
        Serial device path. [Unit: ND] [Domain: text] [Range: N/A]
    baud_bps : int
        Line rate. [Unit: bit/s] [Domain: Scalar] [Range: 9600, 2000000]
    """

    def __init__(self, device_path: str, baud_bps: int) -> None:
        """
        Open the serial port without blocking reads.

        Parameters
        ----------
        device_path : str
            Serial device path. [Unit: ND] [Domain: text] [Range: N/A]
        baud_bps : int
            Line rate. [Unit: bit/s] [Domain: Scalar] [Range: 9600, 2000000]

        Raises
        ------
        ValueError
            If device_path is empty or baud_bps is not positive.
        serial.SerialException
            If the port is busy or absent.

        Notes
        -----
        Pre-conditions: no other program holds the port.
        Post-conditions: the port is open.
        Complexity: O(1).
        References: pySerial 3.5 API, serial.Serial.
        """
        if not device_path:
            raise ValueError(
                "[byte_sources.SerialByteSource.__init__]: device_path is empty. "
                "This occurred because no port was chosen in the port list. "
                "To resolve this, choose the usbmodem port of the board."
            )
        if baud_bps <= 0:
            raise ValueError(
                f"[byte_sources.SerialByteSource.__init__]: baud_bps={baud_bps} is not positive. "
                "This occurred because the baud field was cleared. "
                f"To resolve this, use BOARD_BAUD_BPS={BOARD_BAUD_BPS}."
            )
        self.port_link = serial.Serial(device_path, baud_bps, timeout=NON_BLOCKING_TIMEOUT_SEC)
        self.label_text = device_path

    def read_available(self) -> bytes:
        """
        Bytes waiting in the port, at most MAX_LINK_CHUNK_BYTES.

        Returns
        -------
        bytes
            Received bytes; empty when none are waiting. [Unit: bytes] [Domain: byte sequence]
            Length <= MAX_LINK_CHUNK_BYTES.

        Raises
        ------
        RuntimeError
            If the port was closed, or reports a negative waiting count.

        Notes
        -----
        Pre-conditions: the port is open.
        Post-conditions: never blocks.
        Complexity: O(n) in bytes read.
        References: pySerial 3.5 API, Serial.in_waiting and Serial.read.
        """
        if not self.port_link.is_open:
            raise RuntimeError(
                f"[byte_sources.SerialByteSource.read_available]: Port {self.label_text} is closed. "
                "This occurred because the cable was unplugged or the source was closed. "
                "To resolve this, press Quick connect again."
            )
        waiting_bytes = self.port_link.in_waiting
        if waiting_bytes < 0:
            raise RuntimeError(
                f"[byte_sources.SerialByteSource.read_available]: in_waiting={waiting_bytes} is negative. "
                "This occurred because the serial driver returned an error code. "
                "To resolve this, unplug and replug the board."
            )
        return self.port_link.read(min(waiting_bytes, MAX_LINK_CHUNK_BYTES))

    def close_source(self) -> None:
        """
        Close the serial port.

        Raises
        ------
        RuntimeError
            If the port reports open after closing, or the label is empty.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: the port is closed.
        Complexity: O(1).
        References: pySerial 3.5 API, Serial.close.
        """
        if not self.label_text:
            raise RuntimeError(
                "[byte_sources.SerialByteSource.close]: label_text is empty. "
                "This occurred because the source was built without a device path. "
                "To resolve this, build SerialByteSource with the board device path."
            )
        self.port_link.close()
        if self.port_link.is_open:
            raise RuntimeError(
                f"[byte_sources.SerialByteSource.close]: Port {self.label_text} is still open. "
                "This occurred because the driver refused the close request. "
                "To resolve this, unplug the board."
            )


class ReplayByteSource:
    """
    Reader of a recorded LIGHTHOUSE log that hands out REPLAY_CHUNK_BYTES per poll, as the board would.

    Parameters
    ----------
    log_path : Path
        Recorded .ubx, .txt or .nmea log. [Unit: ND] [Domain: file path] [Range: N/A]
    """

    def __init__(self, log_path: Path) -> None:
        """
        Open the log for reading.

        Parameters
        ----------
        log_path : Path
            Recorded log file. [Unit: ND] [Domain: file path] [Range: N/A]

        Raises
        ------
        ValueError
            If log_path is not a file, or the file is empty.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: the file is open at its start.
        Complexity: O(1).
        References: LAB-SPEC-001-lighthouse-stream, Sec. 6.
        """
        if not log_path.is_file():
            raise ValueError(
                f"[byte_sources.ReplayByteSource.__init__]: {log_path} is not a file. "
                "This occurred because the chosen path was moved or is a folder. "
                "To resolve this, choose a .ubx, .txt or .nmea log file."
            )
        if log_path.stat().st_size == 0:
            raise ValueError(
                f"[byte_sources.ReplayByteSource.__init__]: {log_path} is empty. "
                "This occurred because the receiver wrote no bytes to this log. "
                "To resolve this, choose a log from a receiver that was tracking."
            )
        self.log_file: BinaryIO = log_path.open("rb")
        self.label_text = log_path.name

    def read_available(self) -> bytes:
        """
        Next REPLAY_CHUNK_BYTES of the log; empty at the end.

        Returns
        -------
        bytes
            Next chunk. [Unit: bytes] [Domain: byte sequence] Length <= REPLAY_CHUNK_BYTES.

        Raises
        ------
        RuntimeError
            If the log was closed, or the read returned more than REPLAY_CHUNK_BYTES.

        Notes
        -----
        Pre-conditions: the log is open.
        Post-conditions: never blocks on a local file.
        Complexity: O(n) in chunk length.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 6.
        """
        if self.log_file.closed:
            raise RuntimeError(
                f"[byte_sources.ReplayByteSource.read_available]: Log {self.label_text} is closed. "
                "This occurred because the replay was stopped. "
                "To resolve this, open the log again."
            )
        chunk = self.log_file.read(REPLAY_CHUNK_BYTES)
        if len(chunk) > REPLAY_CHUNK_BYTES:
            raise RuntimeError(
                f"[byte_sources.ReplayByteSource.read_available]: Read {len(chunk)} bytes, above "
                f"REPLAY_CHUNK_BYTES={REPLAY_CHUNK_BYTES}. This occurred because the file object ignored the "
                "size argument. To resolve this, open the log in binary mode."
            )
        return chunk

    def close_source(self) -> None:
        """
        Close the log.

        Raises
        ------
        RuntimeError
            If the log reports open after closing, or the label is empty.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: the log is closed.
        Complexity: O(1).
        References: Python 3.13 Library Reference, io.BufferedReader.close.
        """
        if not self.label_text:
            raise RuntimeError(
                "[byte_sources.ReplayByteSource.close]: label_text is empty. "
                "This occurred because the source was built without a path. "
                "To resolve this, build ReplayByteSource with a log path."
            )
        self.log_file.close()
        if not self.log_file.closed:
            raise RuntimeError(
                f"[byte_sources.ReplayByteSource.close]: Log {self.label_text} is still open. "
                "This occurred because the operating system refused the close. "
                "To resolve this, restart LIGHTHOUSE Studio."
            )
