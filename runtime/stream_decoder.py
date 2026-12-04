"""
Split the LIGHTHOUSE USB byte stream into UBX frames, NMEA sentences and firmware status lines per receiver.

Module Metadata
---------------
Layer          : runtime
Domain / Units : byte stream in; receiver fixes (deg, m), C/N0 (dB-Hz), counters (frames) out
Timing         : periodic real-time, one call per serial read at 5 Hz, under 5 ms per call for 64 KB
Depends On     : core.ubx_frame, core.nmea_checksum, models.ubx_messages, models.nmea_messages
"""

from dataclasses import dataclass, field
from typing import Final

from core.lhs_frame import LHS_HEADER_LEN_BYTES, LHS_MAX_PAYLOAD_BYTES, LHS_PREAMBLE_BYTES, LhsFrame, read_lhs_frame_at
from core.nmea_checksum import SENTENCE_START_CHAR
from core.ubx_frame import (
    UBX_SYNC_FIRST_BYTES, UBX_SYNC_SECOND_BYTES, read_ubx_frame_at,
)
from models.lhs_messages import (
    IMU_COUNT_ND, TYPE_GNSS_NMEA_ND, TYPE_GNSS_UBX_ND, TYPE_IMU_ND, TYPE_INFO_ND, TYPE_LOG_ND, TYPE_STATUS_ND,
    DeviceStatus, ImuSample, decode_device_info, decode_device_status, decode_imu_sample,
)
from models.nmea_messages import RECEIVER_COUNT_ND, GgaFix, ReceiverCounters, decode_gga, decode_status_line
from models.ubx_messages import (
    NAV_CLASS_ND, NAV_PVT_ID_ND, RXM_CLASS_ND, RXM_RAWX_ID_ND, PvtSolution, RawxSummary, decode_nav_pvt,
    summarize_rxm_rawx,
)

# [UNIT: bytes] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 3, largest chunk read per poll]
MAX_CHUNK_BYTES: Final[int] = 262144

# [UNIT: bytes] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 3, largest chunk of an enveloped link per poll]
MAX_LINK_CHUNK_BYTES: Final[int] = 131072

# [UNIT: bytes] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 3, header, largest payload and checksum]
LHS_MAX_FRAME_BYTES: Final[int] = LHS_HEADER_LEN_BYTES + LHS_MAX_PAYLOAD_BYTES + 2

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 3, sequence counter modulus]
SEQUENCE_MASK_ND: Final[int] = 0xFF

# [UNIT: lines] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 4, console history kept for display]
CONSOLE_HISTORY_LINES: Final[int] = 200

# [UNIT: bytes] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 3, one maximum UBX frame plus one text line]
MAX_CARRY_BYTES: Final[int] = 2304

# [UNIT: bytes] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.2, sync pair]
UBX_SYNC_PAIR_BYTES: Final[bytes] = bytes((UBX_SYNC_FIRST_BYTES, UBX_SYNC_SECOND_BYTES))

# [UNIT: ND] [REF: ISO/IEC 8859-1:1998, Sec. 6, line feed code point]
LINE_FEED_BYTES: Final[bytes] = b"\n"


@dataclass
class ReceiverState:
    """
    Latest decoded quantities of one receiver.

    Parameters
    ----------
    gga_fix : GgaFix | None
        Last NMEA fix. [Unit: see GgaFix] [Domain: WGS84] [Range: N/A]
    pvt_solution : PvtSolution | None
        Last UBX-NAV-PVT solution. [Unit: see PvtSolution] [Domain: WGS84] [Range: N/A]
    rawx_summary : RawxSummary | None
        Last UBX-RXM-RAWX summary. [Unit: see RawxSummary] [Domain: Scalar] [Range: N/A]
    counters : ReceiverCounters | None
        Last firmware status counters. [Unit: see ReceiverCounters] [Domain: Scalar] [Range: N/A]
    frame_count_nd : int
        Frames and sentences decoded on the host. [Unit: frames] [Domain: Scalar] [Range: 0, 2**63]
    bad_count_nd : int
        Frames and sentences rejected on the host. [Unit: frames] [Domain: Scalar] [Range: 0, 2**63]
    """

    gga_fix: GgaFix | None = None
    pvt_solution: PvtSolution | None = None
    rawx_summary: RawxSummary | None = None
    counters: ReceiverCounters | None = None
    frame_count_nd: int = 0
    bad_count_nd: int = 0


@dataclass
class StreamDecoder:
    """
    Stateful splitter of the mixed binary and text stream of one LIGHTHOUSE USB link.

    Parameters
    ----------
    receivers : list[ReceiverState]
        One state per receiver, GPS1 first. [Unit: ND] [Domain: sequence of RECEIVER_COUNT_ND] [Range: N/A]
    console_lines : list[str]
        Recent text lines for display, oldest first. [Unit: ND] [Domain: text] [Range: N/A]
    pending_bytes : bytearray
        Bytes of an incomplete frame or line carried to the next call. [Unit: bytes] [Domain: byte sequence]
        [Range: N/A]
    link_pending : bytearray
        Bytes of an incomplete LAB-SPEC-002 frame carried to the next call. [Unit: bytes]
        [Domain: byte sequence] [Range: N/A]
    imu_samples : dict[int, ImuSample]
        Latest sample per IMU index. [Unit: counts] [Domain: sensor frame] [Range: N/A]
    imu_frame_counts : dict[int, int]
        IMU frames decoded per IMU index. [Unit: frames] [Domain: Scalar] [Range: 0, 2**63]
    device_status : DeviceStatus | None
        Latest STATUS frame. [Unit: see DeviceStatus] [Domain: Scalar] [Range: N/A]
    device_info : dict[str, str]
        Latest INFO keys and values. [Unit: ND] [Domain: text] [Range: N/A]
    link_counts : dict[str, int]
        Link counters: 'frames', 'rejected', 'gaps', and 'last_seq' (-1 before the first frame).
        [Unit: frames] [Domain: Scalar] [Range: -1, 2**63]
    """

    receivers: list[ReceiverState] = field(default_factory=list)
    console_lines: list[str] = field(default_factory=list)
    pending_bytes: bytearray = field(default_factory=bytearray)
    link_pending: bytearray = field(default_factory=bytearray)
    imu_samples: dict[int, ImuSample] = field(default_factory=dict)
    imu_frame_counts: dict[int, int] = field(default_factory=dict)
    device_status: DeviceStatus | None = None
    device_info: dict[str, str] = field(default_factory=dict)
    link_counts: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """
        One ReceiverState per board receiver when none were given.

        Raises
        ------
        ValueError
            If receivers was given with a length other than RECEIVER_COUNT_ND, or console_lines is over length.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: len(receivers) == RECEIVER_COUNT_ND.
        Complexity: O(1) time and space.
        References: LIGHTHOUSE_GNSSReciever.ino, TOTAL_GPS.
        """
        if not self.receivers:
            self.receivers.extend(ReceiverState() for _ in range(RECEIVER_COUNT_ND))
        if not self.link_counts:
            self.link_counts.update(frames=0, rejected=0, gaps=0, last_seq=-1)
        if len(self.receivers) != RECEIVER_COUNT_ND:
            raise ValueError(
                f"[stream_decoder.StreamDecoder.__post_init__]: {len(self.receivers)} receiver states given, "
                f"RECEIVER_COUNT_ND={RECEIVER_COUNT_ND} required. This occurred because the caller built the "
                "list by hand. To resolve this, construct StreamDecoder without the receivers argument."
            )
        if len(self.console_lines) > CONSOLE_HISTORY_LINES:
            raise ValueError(
                f"[stream_decoder.StreamDecoder.__post_init__]: {len(self.console_lines)} console lines given, "
                f"CONSOLE_HISTORY_LINES={CONSOLE_HISTORY_LINES} allowed. This occurred because history was "
                "passed in untrimmed. To resolve this, pass at most CONSOLE_HISTORY_LINES lines."
            )

    def feed_link_bytes(self, chunk: bytes) -> list[str]:
        """
        Decode one chunk of a board link: LAB-SPEC-002 frames by source, and any bytes outside frames as text.

        Parameters
        ----------
        chunk : bytes
            Bytes as read from the port or file. [Unit: bytes] [Domain: byte sequence] [Range: N/A]

        Returns
        -------
        list[str]
            Text lines found in this chunk, in arrival order. [Unit: ND] [Domain: text] May be empty.

        Raises
        ------
        ValueError
            If chunk is longer than MAX_LINK_CHUNK_BYTES.
        RuntimeError
            If the carried bytes exceed one maximum frame.

        Notes
        -----
        Pre-conditions: chunks arrive in stream order.
        Post-conditions: link_pending holds at most one incomplete frame; bytes outside frames go to receiver 0.
        Complexity: O(n) time and space in chunk length.
        References: LAB-SPEC-002-lighthouse-usb-output, Sec. 3 and 6.
        """
        if len(chunk) > MAX_LINK_CHUNK_BYTES:
            raise ValueError(
                f"[stream_decoder.StreamDecoder.feed_link_bytes]: Chunk length {len(chunk)} exceeds "
                f"MAX_LINK_CHUNK_BYTES={MAX_LINK_CHUNK_BYTES}. This occurred because the source read too much "
                "at once. To resolve this, read at most MAX_LINK_CHUNK_BYTES per poll."
            )
        if len(self.link_pending) > LHS_MAX_FRAME_BYTES:
            raise RuntimeError(
                f"[stream_decoder.StreamDecoder.feed_link_bytes]: {len(self.link_pending)} bytes are carried, "
                f"above LHS_MAX_FRAME_BYTES={LHS_MAX_FRAME_BYTES}. This occurred because an incomplete frame was "
                "never dropped. To resolve this, reconnect to reset the decoder."
            )
        self.link_pending.extend(chunk)
        link_buf = bytes(self.link_pending)
        text_lines: list[str] = []
        cursor_bytes = 0
        for _ in range(len(link_buf) + 1):
            sync_at = link_buf.find(LHS_PREAMBLE_BYTES, cursor_bytes)
            plain_end = sync_at if sync_at >= 0 else max(cursor_bytes, len(link_buf) - len(LHS_PREAMBLE_BYTES) + 1)
            if plain_end > cursor_bytes:
                text_lines.extend(self.feed_bytes(link_buf[cursor_bytes:plain_end], 0))
            cursor_bytes = plain_end
            frame, next_cursor = read_lhs_frame_at(link_buf, sync_at) if sync_at >= 0 else (None, cursor_bytes)
            if frame is None and next_cursor == cursor_bytes:
                break
            self.link_counts["rejected"] += int(frame is None)
            cursor_bytes = next_cursor
            if frame is not None:
                text_lines.extend(self._fold_envelope(frame))
        self.link_pending = bytearray(link_buf[cursor_bytes:])
        return text_lines

    def _fold_envelope(self, frame: LhsFrame) -> list[str]:
        """
        Fold one verified LAB-SPEC-002 frame into the state of its source.

        Parameters
        ----------
        frame : LhsFrame
            Checksum-verified frame. [Unit: ND] [Domain: LHS frame] [Range: N/A]

        Returns
        -------
        list[str]
            Text lines the frame carried. [Unit: ND] [Domain: text] May be empty.

        Raises
        ------
        ValueError
            If the payload is longer than LHS_MAX_PAYLOAD_BYTES, or the sequence number is outside one byte.

        Notes
        -----
        Parent : feed_link_bytes
        Pre-conditions: the checksum was verified.
        Post-conditions: a frame with an unknown type or a source outside the board is counted as rejected.
        Complexity: O(n) time in payload length.
        References: LAB-SPEC-002-lighthouse-usb-output, Sec. 4 and 5.
        """
        # [SPEC-REF]: LAB-SPEC-002-lighthouse-usb-output, Sec. 4 and 5, frame types and payloads.
        # [DOMAIN]: frame counters modulo 256; receiver index 0 to 4; IMU index 0 to 1.
        if len(frame.payload) > LHS_MAX_PAYLOAD_BYTES:
            raise ValueError(
                f"[stream_decoder.StreamDecoder._fold_envelope]: Payload length {len(frame.payload)} exceeds "
                f"LHS_MAX_PAYLOAD_BYTES={LHS_MAX_PAYLOAD_BYTES}. This occurred because the frame was not built by "
                "read_lhs_frame_at. To resolve this, obtain frames from read_lhs_frame_at only."
            )
        if not 0 <= frame.sequence_nd <= SEQUENCE_MASK_ND:
            raise ValueError(
                f"[stream_decoder.StreamDecoder._fold_envelope]: Sequence {frame.sequence_nd} is outside one byte. "
                "This occurred because the frame was not built by read_lhs_frame_at. "
                "To resolve this, obtain frames from read_lhs_frame_at only."
            )
        counts = self.link_counts
        expected_seq = (counts["last_seq"] + 1) & SEQUENCE_MASK_ND
        counts["gaps"] += (frame.sequence_nd - expected_seq) & SEQUENCE_MASK_ND if counts["last_seq"] >= 0 else 0
        counts["last_seq"] = frame.sequence_nd
        counts["frames"] += 1
        gnss_payloads = {TYPE_GNSS_UBX_ND: frame.payload, TYPE_GNSS_NMEA_ND: frame.payload + LINE_FEED_BYTES}
        is_gnss = frame.frame_type in gnss_payloads and frame.source_index < RECEIVER_COUNT_ND
        try:
            text_lines = (self.feed_bytes(gnss_payloads[frame.frame_type], frame.source_index) if is_gnss
                          else self._fold_device_frame(frame))
        except (ValueError, ArithmeticError):
            counts["rejected"] += 1
            text_lines = []
        return text_lines

    def _fold_device_frame(self, frame: LhsFrame) -> list[str]:
        """
        Fold one IMU, STATUS, INFO or LOG frame into the decoder state.

        Parameters
        ----------
        frame : LhsFrame
            Checksum-verified frame. [Unit: ND] [Domain: LHS frame] [Range: N/A]

        Returns
        -------
        list[str]
            The text line of a LOG frame, otherwise empty. [Unit: ND] [Domain: text] At most one line.

        Raises
        ------
        ValueError
            If the type is not IMU, STATUS, INFO or LOG, if an IMU index is outside the board, or if a
            payload does not match its layout.

        Notes
        -----
        Parent : _fold_envelope
        Pre-conditions: the checksum was verified.
        Post-conditions: exactly one of imu_samples, device_status, device_info, console_lines changes.
        Complexity: O(n) time in payload length.
        References: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.3 to 5.6.
        """
        # [SPEC-REF]: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.3 to 5.6, IMU, STATUS, INFO and LOG payloads.
        # [DOMAIN]: IMU index 0 to 1; raw counts; UTF-8 text.
        if frame.frame_type not in (TYPE_IMU_ND, TYPE_STATUS_ND, TYPE_INFO_ND, TYPE_LOG_ND):
            raise ValueError(
                f"[stream_decoder.StreamDecoder._fold_device_frame]: Frame type {frame.frame_type} with source "
                f"{frame.source_index} is not a known device frame. This occurred because the firmware sends a "
                "newer protocol version. To resolve this, update LIGHTHOUSE Studio to that protocol version."
            )
        if frame.frame_type == TYPE_IMU_ND and frame.source_index >= IMU_COUNT_ND:
            raise ValueError(
                f"[stream_decoder.StreamDecoder._fold_device_frame]: IMU index {frame.source_index} is outside "
                f"[0, {IMU_COUNT_ND - 1}]. This occurred because the firmware numbers IMUs differently. "
                "To resolve this, number the IMUs 0 and 1 per LAB-SPEC-002 Sec. 3."
            )
        text_lines: list[str] = []
        if frame.frame_type == TYPE_IMU_ND:
            self.imu_samples[frame.source_index] = decode_imu_sample(frame)
            self.imu_frame_counts[frame.source_index] = self.imu_frame_counts.get(frame.source_index, 0) + 1
        if frame.frame_type == TYPE_STATUS_ND:
            self.device_status = decode_device_status(frame)
        if frame.frame_type == TYPE_INFO_ND:
            self.device_info = decode_device_info(frame)
        if frame.frame_type == TYPE_LOG_ND:
            text_lines.append(frame.payload.decode("utf-8", "replace").strip())
            self.console_lines.extend(text_lines)
        return text_lines

    def feed_bytes(self, chunk: bytes, receiver_index_nd: int) -> list[str]:
        """
        Decode one chunk of the stream and fold it into the receiver states.

        Parameters
        ----------
        chunk : bytes
            Bytes as read from the port or file. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
        receiver_index_nd : int
            Receiver the binary frames and sentences of this link belong to. [Unit: ND] [Domain: Scalar]
            [Range: 0, 4]

        Returns
        -------
        list[str]
            Text lines found in this chunk, in arrival order. [Unit: ND] [Domain: text] May be empty.

        Raises
        ------
        ValueError
            If chunk is longer than MAX_CHUNK_BYTES, or receiver_index_nd is outside [0, 4].

        Notes
        -----
        Pre-conditions: chunks arrive in stream order.
        Post-conditions: pending_bytes holds only an incomplete frame or line, at most MAX_CARRY_BYTES long.
        Complexity: O(n) time and space in chunk length.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 3.
        """
        if len(chunk) > MAX_CHUNK_BYTES:
            raise ValueError(
                f"[stream_decoder.StreamDecoder.feed_bytes]: Chunk length {len(chunk)} exceeds "
                f"MAX_CHUNK_BYTES={MAX_CHUNK_BYTES}. This occurred because the port was not polled for too long. "
                "To resolve this, poll the source at least every 200 ms."
            )
        if not 0 <= receiver_index_nd < RECEIVER_COUNT_ND:
            raise ValueError(
                f"[stream_decoder.StreamDecoder.feed_bytes]: receiver_index_nd={receiver_index_nd} is outside "
                f"[0, {RECEIVER_COUNT_ND - 1}]. This occurred because the source was opened for a receiver the "
                "board does not have. To resolve this, open the source with an index from 0 to 4."
            )
        self.pending_bytes.extend(chunk)
        stream_buf = bytes(self.pending_bytes)
        receiver = self.receivers[receiver_index_nd]
        text_lines: list[str] = []
        cursor_bytes = 0
        step_count_nd = 0
        while cursor_bytes < len(stream_buf) and step_count_nd < MAX_CHUNK_BYTES:
            step_count_nd += 1
            next_cursor = self._consume_unit(stream_buf, cursor_bytes, receiver, text_lines)
            if next_cursor == cursor_bytes:
                break
            cursor_bytes = next_cursor
        carry_start = max(cursor_bytes, len(stream_buf) - MAX_CARRY_BYTES)
        self.pending_bytes = bytearray(stream_buf[carry_start:])
        self.console_lines.extend(text_lines)
        del self.console_lines[:-CONSOLE_HISTORY_LINES]
        return text_lines

    def _consume_unit(self, stream_buf: bytes, cursor_bytes: int, receiver: ReceiverState,
                      text_lines: list[str]) -> int:
        """
        Offset past the UBX frame, text line or stray bytes that start at the cursor.

        Parameters
        ----------
        stream_buf : bytes
            Carried bytes plus the new chunk. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
        cursor_bytes : int
            Offset of the next unread byte. [Unit: bytes] [Domain: Scalar] [Range: 0, len(stream_buf) - 1]
        receiver : ReceiverState
            State that frames and sentences of this link update. [Unit: ND] [Domain: ReceiverState] [Range: N/A]
        text_lines : list[str]
            Lines found so far in this chunk; a complete line is appended. [Unit: ND] [Domain: text] [Range: N/A]

        Returns
        -------
        int
            Next unread offset; equal to cursor_bytes when the unit is incomplete. [Unit: bytes] [Domain: Scalar]

        Raises
        ------
        ValueError
            If cursor_bytes is outside the buffer, or the buffer exceeds MAX_CHUNK_BYTES plus MAX_CARRY_BYTES.

        Notes
        -----
        Parent : feed_bytes
        Pre-conditions: cursor_bytes < len(stream_buf).
        Post-conditions: the result is >= cursor_bytes.
        Complexity: O(n) time in unit length.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 3.
        """
        # [SPEC-REF]: LAB-SPEC-001-lighthouse-stream, Sec. 3, demultiplexing of UBX frames and text lines.
        # [DOMAIN]: byte offsets into one received buffer.
        if not 0 <= cursor_bytes < len(stream_buf):
            raise ValueError(
                f"[stream_decoder.StreamDecoder._consume_unit]: cursor_bytes={cursor_bytes} is outside "
                f"[0, {len(stream_buf) - 1}]. This occurred because the caller advanced past the buffer end. "
                "To resolve this, stop the loop when the cursor reaches the buffer length."
            )
        if len(stream_buf) > MAX_CHUNK_BYTES + MAX_CARRY_BYTES:
            raise ValueError(
                f"[stream_decoder.StreamDecoder._consume_unit]: Buffer length {len(stream_buf)} exceeds "
                f"{MAX_CHUNK_BYTES + MAX_CARRY_BYTES} bytes. This occurred because the carry was not trimmed. "
                "To resolve this, trim pending_bytes to MAX_CARRY_BYTES after every chunk."
            )
        next_sync = stream_buf.find(UBX_SYNC_PAIR_BYTES, cursor_bytes)
        if next_sync == cursor_bytes:
            return self._take_frame(stream_buf, cursor_bytes, receiver)
        line_end = stream_buf.find(LINE_FEED_BYTES, cursor_bytes)
        if next_sync > cursor_bytes and (line_end < 0 or next_sync < line_end):
            return next_sync
        if line_end < 0:
            return cursor_bytes
        line_text = stream_buf[cursor_bytes:line_end].decode("latin-1").strip()
        if line_text and line_text.isprintable():
            text_lines.append(line_text)
            self._fold_line(line_text, receiver)
        return line_end + 1

    def _take_frame(self, stream_buf: bytes, cursor_bytes: int, receiver: ReceiverState) -> int:
        """
        Offset past the UBX frame at the cursor, with a valid frame folded into the receiver state.

        Parameters
        ----------
        stream_buf : bytes
            Carried bytes plus the new chunk. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
        cursor_bytes : int
            Offset of the sync pair. [Unit: bytes] [Domain: Scalar] [Range: 0, len(stream_buf) - 2]
        receiver : ReceiverState
            State the frame updates. [Unit: ND] [Domain: ReceiverState] [Range: N/A]

        Returns
        -------
        int
            Offset past the frame; cursor_bytes when incomplete; cursor_bytes + 2 when corrupt.
            [Unit: bytes] [Domain: Scalar]

        Raises
        ------
        ValueError
            If the cursor does not hold the sync pair, or is outside the buffer.

        Notes
        -----
        Parent : _consume_unit
        Pre-conditions: the sync pair starts at cursor_bytes.
        Post-conditions: a corrupt frame raises bad_count_nd by one.
        Complexity: O(n) time in payload length.
        References: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13 and 3.17.6.
        """
        # [SPEC-REF]: u-blox F9 HPG 1.32 Interface Description UBX-22008968, 2022, Sec. 3.15.13 and 3.17.6.
        # [DOMAIN]: UBX class and id routing; WGS84 solution and C/N0 summary.
        if not 0 <= cursor_bytes < len(stream_buf) - 1:
            raise ValueError(
                f"[stream_decoder.StreamDecoder._take_frame]: cursor_bytes={cursor_bytes} is outside "
                f"[0, {len(stream_buf) - 2}]. This occurred because the caller passed a cursor at the buffer end. "
                "To resolve this, call _take_frame only where the sync pair was found."
            )
        if stream_buf[cursor_bytes:cursor_bytes + 2] != UBX_SYNC_PAIR_BYTES:
            raise ValueError(
                f"[stream_decoder.StreamDecoder._take_frame]: Bytes at cursor_bytes={cursor_bytes} are not the "
                "UBX sync pair. This occurred because the caller did not search for the sync pair. "
                "To resolve this, call _take_frame only where the sync pair was found."
            )
        frame, next_cursor = read_ubx_frame_at(stream_buf, cursor_bytes)
        if frame is None:
            receiver.bad_count_nd += int(next_cursor > cursor_bytes)
            return next_cursor
        receiver.frame_count_nd += 1
        if frame.msg_class == NAV_CLASS_ND and frame.msg_id == NAV_PVT_ID_ND:
            receiver.pvt_solution = decode_nav_pvt(frame)
        if frame.msg_class == RXM_CLASS_ND and frame.msg_id == RXM_RAWX_ID_ND:
            receiver.rawx_summary = summarize_rxm_rawx(frame)
        return next_cursor

    def _fold_line(self, line_text: str, receiver: ReceiverState) -> None:
        """
        Fold one text line into the receiver states: a GGA fix for this link, or counters for any receiver.

        Parameters
        ----------
        line_text : str
            One printable stripped line. [Unit: ND] [Domain: text] [Range: N/A]
        receiver : ReceiverState
            State that NMEA sentences of this link update. [Unit: ND] [Domain: ReceiverState] [Range: N/A]

        Raises
        ------
        ValueError
            If line_text is empty, or holds an inner line break.

        Notes
        -----
        Parent : _text_lines_of
        Pre-conditions: line_text is stripped.
        Post-conditions: a sentence with a bad checksum raises bad_count_nd by one.
        Complexity: O(n) time in line length.
        References: NMEA 0183 Standard v4.11, 2018, Sec. 5.2.1; LIGHTHOUSE_GNSSReciever.ino, printStatus.
        """
        # [SPEC-REF]: LAB-SPEC-001-lighthouse-stream, Sec. 4, NMEA and status line routing.
        # [DOMAIN]: text lines; counters in frames.
        if not line_text:
            raise ValueError(
                "[stream_decoder.StreamDecoder._fold_line]: line_text is empty. "
                "This occurred because blank lines were not dropped by the caller. "
                "To resolve this, drop blank lines before folding."
            )
        if "\n" in line_text:
            raise ValueError(
                f"[stream_decoder.StreamDecoder._fold_line]: Line {line_text!r} holds an inner line break. "
                "This occurred because the region was not split on line feeds. "
                "To resolve this, split the region on LINE_FEED_BYTES first."
            )
        counters = decode_status_line(line_text)
        if counters is not None:
            self.receivers[counters.receiver_index_nd].counters = counters
        if not line_text.startswith(SENTENCE_START_CHAR):
            return
        try:
            gga_fix = decode_gga(line_text)
        except ValueError:
            receiver.bad_count_nd += 1
            return
        receiver.frame_count_nd += 1
        if gga_fix is not None:
            receiver.gga_fix = gga_fix
