"""
One LIGHTHOUSE Studio session: the open source, decoded receiver states, the fused track, capture and export.

Module Metadata
---------------
Layer          : runtime
Domain / Units : WGS84 track (deg, m); screen polyline (px); elapsed time (s); file sizes (bytes)
Timing         : periodic real-time, poll at 5 Hz, under 10 ms per poll
Depends On     : runtime.byte_sources, runtime.stream_decoder, runtime.receiver_fusion, models.nmea_messages
"""

import math
import shutil
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Final, TextIO

from models.lhs_messages import IMU_COUNT_ND
from models.nmea_messages import RECEIVER_COUNT_ND
from runtime.byte_sources import ReplayByteSource, SerialByteSource
from runtime.receiver_fusion import FusedFix, fuse_receiver_fixes
from runtime.stream_decoder import MAX_LINK_CHUNK_BYTES, ReceiverState, StreamDecoder

# [UNIT: points] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, track points kept for the map, one hour at 2 Hz]
MAX_TRACK_POINTS_ND: Final[int] = 7200

# [UNIT: lines] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, fused sentences kept for display]
MAX_NMEA_HISTORY_ND: Final[int] = 40

# [UNIT: m] [REF: NIMA TR8350.2, 3rd Ed., 2000, Table 3.1, WGS84 semi-major axis]
WGS84_SEMI_MAJOR_M: Final[float] = 6378137.0

# [UNIT: px] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, map margin around the track]
MAP_MARGIN_PX: Final[float] = 24.0

# [UNIT: m] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, smallest map extent, so a static fix is not a point]
MIN_MAP_EXTENT_M: Final[float] = 10.0

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38, GGA quality indicator meanings]
FIX_QUALITY_TEXT: Final[dict[int, str]] = {
    0: "No fix", 1: "GNSS", 2: "DGNSS", 3: "PPS", 4: "RTK fixed", 5: "RTK float", 6: "Dead reckoning",
}

# [UNIT: ND] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, track table cell formats, 1e-9 deg is 0.1 mm]
TRACK_CELL_FORMATS: Final[tuple[str, ...]] = ("{:.9f}", "{:.9f}", "{:.3f}", "{:.3f}", "{:d}", "{:d}")

# [UNIT: s] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 4, STATUS at 1 Hz; three missed means a silent port]
SILENT_AFTER_SEC: Final[float] = 3.0

# [UNIT: s] [REF: ISO 80000-3:2019, Sec. 3-7, seconds per minute]
SEC_PER_MINUTE_SEC: Final[float] = 60.0

# [UNIT: ND] [REF: ISO 8601-1:2019, Sec. 5.4, basic date and time, used for session folder names]
SESSION_STAMP_FORMAT: Final[str] = "%Y-%m-%d_%H-%M-%S"

# [UNIT: ND] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 8, capture folder under the user home]
CAPTURE_ROOT_DIR: Final[str] = "LIGHTHOUSE Studio/Sessions"

# [UNIT: ND] [REF: GPX 1.1 Schema, topografix.com/GPX/1/1, 2004, gpx, trk, trkseg, trkpt elements]
GPX_HEADER_TEXT: Final[str] = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<gpx version="1.1" creator="LIGHTHOUSE Studio" xmlns="http://www.topografix.com/GPX/1/1">\n'
    "<trk><name>{name}</name><trkseg>\n"
)

# [UNIT: ND] [REF: GPX 1.1 Schema, topografix.com/GPX/1/1, 2004, trkpt with ele]
GPX_POINT_TEXT: Final[str] = '<trkpt lat="{lat:.9f}" lon="{lon:.9f}"><ele>{ele:.3f}</ele></trkpt>\n'

# [UNIT: ND] [REF: GPX 1.1 Schema, topografix.com/GPX/1/1, 2004, closing elements]
GPX_FOOTER_TEXT: Final[str] = "</trkseg></trk>\n</gpx>\n"

# [UNIT: ND] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 8, CSV columns with units]
CSV_HEADER_TEXT: Final[str] = "lat_deg,lon_deg,height_msl_m,sigma_m,gga_quality,sat_count\n"


@dataclass(frozen=True)
class ReceiverRow:
    """
    Display row of one receiver.

    Parameters
    ----------
    name_text : str
        'GPS1' to 'GPS5'. [Unit: ND] [Domain: text] [Range: N/A]
    reporting : bool
        Whether the receiver sent anything since connect. [Unit: ND] [Domain: Flag] [Range: N/A]
    detail_text : str
        Satellites, C/N0, frames and rate as one line. [Unit: ND] [Domain: text] [Range: N/A]
    """

    name_text: str
    reporting: bool
    detail_text: str


@dataclass(frozen=True)
class SessionSnapshot:
    """
    Everything the window shows after one poll.

    Parameters
    ----------
    source_label : str
        Port or log name, or '' when nothing is open. [Unit: ND] [Domain: text] [Range: N/A]
    capturing : bool
        Whether capture is writing to disk. [Unit: ND] [Domain: Flag] [Range: N/A]
    capture_elapsed_text : str
        Capture time as mm:ss. [Unit: ND] [Domain: text] [Range: N/A]
    fused_fix : FusedFix | None
        Latest fused fix. [Unit: see FusedFix] [Domain: WGS84] [Range: N/A]
    fix_quality_text : str
        Fix type in words, such as 'RTK fixed'. [Unit: ND] [Domain: text] [Range: N/A]
    receiver_rows : tuple[ReceiverRow, ...]
        One row per receiver. [Unit: ND] [Domain: sequence of 5] [Range: N/A]
    reporting_count_nd : int
        Receivers that reported. [Unit: ND] [Domain: Scalar] [Range: 0, 5]
    device_rows : tuple[ReceiverRow, ...]
        Rows for IMU0, IMU1 and the board itself. [Unit: ND] [Domain: sequence of 3] [Range: N/A]
    nmea_lines : tuple[str, ...]
        Recent fused GGA sentences, oldest first. [Unit: ND] [Domain: text] [Range: N/A]
    console_lines : tuple[str, ...]
        Recent text lines of the link. [Unit: ND] [Domain: text] [Range: N/A]
    silent_source : bool
        True when a source has been open longer than SILENT_AFTER_SEC and has sent no byte. [Unit: ND]
        [Domain: Flag] [Range: N/A]
    """

    source_label: str
    capturing: bool
    capture_elapsed_text: str
    fused_fix: FusedFix | None
    fix_quality_text: str
    receiver_rows: tuple[ReceiverRow, ...]
    reporting_count_nd: int
    device_rows: tuple[ReceiverRow, ...]
    nmea_lines: tuple[str, ...]
    console_lines: tuple[str, ...]
    silent_source: bool = False


class StudioSession:
    """
    State of one open LIGHTHOUSE link or replay, owned by the window.
    """

    def __init__(self) -> None:
        """
        Empty session with no source.

        Raises
        ------
        RuntimeError
            If the capture root cannot be expressed under the user home, or the receiver count is zero.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: no file is open.
        Complexity: O(1).
        References: LAB-SPEC-001-lighthouse-stream, Sec. 8.
        """
        if RECEIVER_COUNT_ND <= 0:
            raise RuntimeError(
                f"[studio_session.StudioSession.__init__]: RECEIVER_COUNT_ND={RECEIVER_COUNT_ND} is not positive. "
                "This occurred because the board constant was edited. "
                "To resolve this, set RECEIVER_COUNT_ND to the firmware TOTAL_GPS."
            )
        self.capture_root = Path.home() / CAPTURE_ROOT_DIR
        if not self.capture_root.is_relative_to(Path.home()):
            raise RuntimeError(
                f"[studio_session.StudioSession.__init__]: Capture root {self.capture_root} is outside the home "
                "folder. This occurred because CAPTURE_ROOT_DIR is absolute. "
                "To resolve this, make CAPTURE_ROOT_DIR a relative path."
            )
        self.byte_source: SerialByteSource | ReplayByteSource | None = None
        self.decoder = StreamDecoder()
        self.fused_fix: FusedFix | None = None
        self.track_llh: list[tuple[float, float, float, float, int, int]] = []
        self.nmea_history: list[str] = []
        self.capture_dir: Path | None = None
        self.raw_capture: BinaryIO | None = None
        self.nmea_capture: TextIO | None = None
        self.capture_start_sec = 0.0
        self.source_open_sec = 0.0
        self.bytes_received_nd = 0

    def open_serial(self, device_path: str, baud_bps: int) -> str:
        """
        Close any open source and open the board serial port.

        Parameters
        ----------
        device_path : str
            Serial device path. [Unit: ND] [Domain: text] [Range: N/A]
        baud_bps : int
            Line rate. [Unit: bit/s] [Domain: Scalar] [Range: 9600, 2000000]

        Returns
        -------
        str
            Label of the open source. [Unit: ND] [Domain: text] Equal to device_path.

        Raises
        ------
        ValueError
            If device_path is empty, or baud_bps is not positive.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: receiver states are reset.
        Complexity: O(1).
        References: LAB-SPEC-001-lighthouse-stream, Sec. 2.
        """
        if not device_path:
            raise ValueError(
                "[studio_session.StudioSession.open_serial]: device_path is empty. "
                "This occurred because no port is listed. "
                "To resolve this, plug in the board and press Refresh."
            )
        if baud_bps <= 0:
            raise ValueError(
                f"[studio_session.StudioSession.open_serial]: baud_bps={baud_bps} is not positive. "
                "This occurred because the baud field was cleared. "
                "To resolve this, choose 921600."
            )
        self.disconnect()
        self.byte_source = SerialByteSource(device_path, baud_bps)
        self.source_open_sec = time.monotonic()
        self.bytes_received_nd = 0
        return self.byte_source.label_text

    def open_replay(self, log_path: Path) -> str:
        """
        Close any open source and replay a recorded log.

        Parameters
        ----------
        log_path : Path
            Recorded log file. [Unit: ND] [Domain: file path] [Range: N/A]

        Returns
        -------
        str
            Label of the open source. [Unit: ND] [Domain: text] Equal to the file name.

        Raises
        ------
        ValueError
            If log_path is not a file, or has no name.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: receiver states are reset.
        Complexity: O(1).
        References: LAB-SPEC-001-lighthouse-stream, Sec. 6.
        """
        if not log_path.name:
            raise ValueError(
                f"[studio_session.StudioSession.open_replay]: Path {log_path} has no file name. "
                "This occurred because a folder root was chosen. "
                "To resolve this, choose a log file."
            )
        if not log_path.is_file():
            raise ValueError(
                f"[studio_session.StudioSession.open_replay]: {log_path} is not a file. "
                "This occurred because the file was moved after it was chosen. "
                "To resolve this, choose the log again."
            )
        self.disconnect()
        self.byte_source = ReplayByteSource(log_path)
        self.source_open_sec = time.monotonic()
        self.bytes_received_nd = 0
        return self.byte_source.label_text

    def disconnect(self) -> None:
        """
        Stop capture, close the source and clear decoded state.

        Raises
        ------
        RuntimeError
            If capture files remain open after stopping, or the decoder could not be reset.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: byte_source is None and no capture file is open.
        Complexity: O(1).
        References: LAB-SPEC-001-lighthouse-stream, Sec. 2.
        """
        self.stop_capture()
        if self.raw_capture is not None:
            raise RuntimeError(
                "[studio_session.StudioSession.disconnect]: Raw capture file is still open. "
                "This occurred because stop_capture did not release it. "
                "To resolve this, restart LIGHTHOUSE Studio before reconnecting."
            )
        if self.byte_source is not None:
            self.byte_source.close_source()
        self.byte_source = None
        self.decoder = StreamDecoder()
        if len(self.decoder.receivers) != RECEIVER_COUNT_ND:
            raise RuntimeError(
                "[studio_session.StudioSession.disconnect]: Decoder holds the wrong receiver count. "
                "This occurred because StreamDecoder was built with a receiver list. "
                "To resolve this, build StreamDecoder with no arguments."
            )
        self.fused_fix = None
        self.track_llh.clear()
        self.nmea_history.clear()

    def start_capture(self) -> Path:
        """
        Open a new capture folder and start writing raw bytes and fused NMEA.

        Returns
        -------
        Path
            The capture folder. [Unit: ND] [Domain: folder path] The folder exists.

        Raises
        ------
        RuntimeError
            If no source is open, or capture is already running.

        Notes
        -----
        Pre-conditions: a source is open.
        Post-conditions: raw_capture and nmea_capture are open.
        Complexity: O(1).
        References: LAB-SPEC-001-lighthouse-stream, Sec. 8.
        """
        if self.byte_source is None:
            raise RuntimeError(
                "[studio_session.StudioSession.start_capture]: No source is open. "
                "This occurred because Capture was pressed before connecting. "
                "To resolve this, press Quick connect first."
            )
        if self.raw_capture is not None:
            raise RuntimeError(
                f"[studio_session.StudioSession.start_capture]: Capture is already running in {self.capture_dir}. "
                "This occurred because Capture was pressed twice. "
                "To resolve this, stop the running capture first."
            )
        self.capture_dir = self.capture_root / datetime.now().strftime(SESSION_STAMP_FORMAT)
        self.capture_dir.mkdir(parents=True, exist_ok=True)
        self.raw_capture = (self.capture_dir / "raw_stream.bin").open("wb")
        self.nmea_capture = (self.capture_dir / "fused.nmea").open("w", encoding="ascii", newline="")
        self.track_llh.clear()
        self.capture_start_sec = time.monotonic()
        return self.capture_dir

    def stop_capture(self) -> None:
        """
        Close the capture files and write the track as CSV and GPX beside them.

        Raises
        ------
        RuntimeError
            If the NMEA file is open without the raw file, or the capture folder vanished.

        Notes
        -----
        Pre-conditions: none; a call with no capture running does nothing.
        Post-conditions: raw_capture and nmea_capture are None; track files are written when a position was recorded.
        Complexity: O(n) in track points.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 8.
        """
        if self.raw_capture is None and self.nmea_capture is not None:
            raise RuntimeError(
                "[studio_session.StudioSession.stop_capture]: NMEA capture is open without raw capture. "
                "This occurred because a capture file failed to open. "
                "To resolve this, check free disk space and start capture again."
            )
        if self.raw_capture is None or self.nmea_capture is None:
            return
        if self.capture_dir is None or not self.capture_dir.is_dir():
            raise RuntimeError(
                f"[studio_session.StudioSession.stop_capture]: Capture folder {self.capture_dir} is missing. "
                "This occurred because the folder was moved while capturing. "
                "To resolve this, leave the session folder in place until capture stops."
            )
        self.raw_capture.close()
        self.nmea_capture.close()
        self.raw_capture = None
        self.nmea_capture = None
        if self.track_llh:
            self.write_track_files(self.capture_dir)

    def poll(self) -> SessionSnapshot:
        """
        Read the source once, decode, fuse, capture, and summarize for display.

        Returns
        -------
        SessionSnapshot
            Display state. [Unit: see SessionSnapshot] [Domain: display] Rows hold RECEIVER_COUNT_ND entries.

        Raises
        ------
        RuntimeError
            If the decoder lost receiver states, or the track exceeds MAX_TRACK_POINTS_ND.

        Notes
        -----
        Pre-conditions: none; with no source it reports an idle snapshot.
        Post-conditions: a new fused fix is appended to the track and the NMEA history.
        Complexity: O(n) in bytes read.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 3 to 7.
        """
        if len(self.decoder.receivers) != RECEIVER_COUNT_ND:
            raise RuntimeError(
                "[studio_session.StudioSession.poll]: Decoder holds the wrong receiver count. "
                "This occurred because the decoder was replaced from outside the session. "
                "To resolve this, reconnect through Quick connect."
            )
        chunk = self.byte_source.read_available() if self.byte_source is not None else b""
        self.bytes_received_nd += len(chunk)
        if chunk:
            self.decoder.feed_link_bytes(chunk)
            self.fold_latest_fix(chunk)
        if len(self.track_llh) > MAX_TRACK_POINTS_ND:
            raise RuntimeError(
                f"[studio_session.StudioSession.poll]: Track holds {len(self.track_llh)} points, above "
                f"MAX_TRACK_POINTS_ND={MAX_TRACK_POINTS_ND}. This occurred because trimming was skipped. "
                "To resolve this, trim the track in fold_latest_fix."
            )
        rows = tuple(_receiver_row(idx, receiver) for idx, receiver in enumerate(self.decoder.receivers))
        elapsed_sec = time.monotonic() - self.capture_start_sec if self.raw_capture is not None else 0.0
        elapsed_minutes = int(elapsed_sec // SEC_PER_MINUTE_SEC)
        elapsed_seconds = int(elapsed_sec % SEC_PER_MINUTE_SEC)
        fix = self.fused_fix
        fix_word = "-" if fix is None else FIX_QUALITY_TEXT.get(fix.quality_nd, "Other")
        return SessionSnapshot(
            source_label=self.byte_source.label_text if self.byte_source is not None else "",
            capturing=self.raw_capture is not None,
            capture_elapsed_text=f"{elapsed_minutes:02d}:{elapsed_seconds:02d}",
            fused_fix=self.fused_fix,
            fix_quality_text=fix_word,
            receiver_rows=rows,
            reporting_count_nd=sum(row.reporting for row in rows),
            device_rows=_device_rows(self.decoder),
            nmea_lines=tuple(self.nmea_history),
            console_lines=tuple(self.decoder.console_lines[-MAX_NMEA_HISTORY_ND:]),
            silent_source=(self.byte_source is not None and self.bytes_received_nd == 0
                           and time.monotonic() - self.source_open_sec > SILENT_AFTER_SEC),
        )

    def fold_latest_fix(self, chunk: bytes) -> None:
        """
        Fuse the receivers, and record the fix and the raw chunk when the fused sentence changed.

        Parameters
        ----------
        chunk : bytes
            Bytes just read from the source. [Unit: bytes] [Domain: byte sequence] [Range: N/A]

        Raises
        ------
        RuntimeError
            If the chunk is longer than MAX_LINK_CHUNK_BYTES, or only one of the two capture files is open.

        Notes
        -----
        Pre-conditions: the chunk was fed to the decoder.
        Post-conditions: the track and history stay within their limits.
        Complexity: O(1) amortized.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 5 and 7.
        """
        if len(chunk) > MAX_LINK_CHUNK_BYTES:
            raise RuntimeError(
                f"[studio_session.StudioSession.fold_latest_fix]: Chunk length {len(chunk)} exceeds "
                f"MAX_LINK_CHUNK_BYTES={MAX_LINK_CHUNK_BYTES}. This occurred because the chunk was not the one "
                "just read from the source. To resolve this, pass the chunk returned by read_available."
            )
        if (self.raw_capture is None) != (self.nmea_capture is None):
            raise RuntimeError(
                "[studio_session.StudioSession.fold_latest_fix]: Only one capture file is open. "
                "This occurred because a capture file failed to open. "
                "To resolve this, stop and start capture again."
            )
        if self.raw_capture is not None:
            self.raw_capture.write(chunk)
        latest_fix = fuse_receiver_fixes(self.decoder.receivers)
        previous_sentence = self.fused_fix.gga_sentence if self.fused_fix is not None else ""
        changed = latest_fix is not None and latest_fix.gga_sentence != previous_sentence
        self.fused_fix = latest_fix
        if not changed:
            return
        self.nmea_history.append(latest_fix.gga_sentence)
        del self.nmea_history[:-MAX_NMEA_HISTORY_ND]
        self.track_llh.append((latest_fix.lat_deg, latest_fix.lon_deg, latest_fix.height_msl_m, latest_fix.sigma_m,
                               latest_fix.quality_nd, latest_fix.sat_count_nd))
        del self.track_llh[:-MAX_TRACK_POINTS_ND]
        if self.nmea_capture is not None:
            self.nmea_capture.write(latest_fix.gga_sentence + "\r\n")

    def track_polyline_px(self, width_px: float, height_px: float) -> list[tuple[float, float]]:
        """
        Track points projected into a width x height pixel box, north up, scale equal on both axes.

        Parameters
        ----------
        width_px : float
            Box width. [Unit: px] [Domain: Scalar] [Range: 1.0, 10000.0]
        height_px : float
            Box height. [Unit: px] [Domain: Scalar] [Range: 1.0, 10000.0]

        Returns
        -------
        list[tuple[float, float]]
            (x, y) pixel coordinates, y down. [Unit: px] [Domain: screen] Every point lies inside the box margin.

        Raises
        ------
        ValueError
            If the box is smaller than twice MAP_MARGIN_PX on either side.
        ArithmeticError
            If a projected coordinate is not finite.

        Notes
        -----
        Pre-conditions: none; an empty track gives an empty list.
        Post-conditions: the track is centered in the box.
        Complexity: O(n) time and space in track points.
        References: Snyder, Map Projections: A Working Manual, USGS PP 1395, 1987, Sec. 12, Eq. (12-1), (12-2).
        """
        if width_px <= MAP_MARGIN_PX * 2.0 or height_px <= MAP_MARGIN_PX * 2.0:
            raise ValueError(
                f"[studio_session.StudioSession.track_polyline_px]: Box {width_px:.9e} x {height_px:.9e} px is "
                f"not above twice MAP_MARGIN_PX={MAP_MARGIN_PX:.9e}. This occurred because the map was drawn "
                "before layout. To resolve this, draw the map only after the window is shown."
            )
        if not self.track_llh:
            return []
        # [SPEC-REF]: Snyder, Map Projections: A Working Manual, USGS PP 1395, 1987, Sec. 12, Eq. (12-1), (12-2).
        # [DOMAIN]: WGS84 deg to local equirectangular east and north in m, then to px with y down.
        lat0_rad = math.radians(self.track_llh[-1][0])
        lon0_deg = self.track_llh[-1][1]
        lat0_deg = self.track_llh[-1][0]
        east_north_m = [
            (math.radians(lon - lon0_deg) * math.cos(lat0_rad) * WGS84_SEMI_MAJOR_M,
             math.radians(lat - lat0_deg) * WGS84_SEMI_MAJOR_M)
            for lat, lon, *_ in self.track_llh
        ]
        east_min = min(p[0] for p in east_north_m)
        east_max = max(p[0] for p in east_north_m)
        north_min = min(p[1] for p in east_north_m)
        north_max = max(p[1] for p in east_north_m)
        extent_m = max(east_max - east_min, north_max - north_min, MIN_MAP_EXTENT_M)
        scale_px_per_m = min(width_px, height_px) / extent_m - MAP_MARGIN_PX * 2.0 / extent_m
        center_east = 0.5 * (east_min + east_max)
        center_north = 0.5 * (north_min + north_max)
        polyline_px = [
            (0.5 * width_px + (east - center_east) * scale_px_per_m,
             0.5 * height_px - (north - center_north) * scale_px_per_m)
            for east, north in east_north_m
        ]
        if not all(math.isfinite(x_px) and math.isfinite(y_px) for x_px, y_px in polyline_px):
            raise ArithmeticError(
                f"[studio_session.StudioSession.track_polyline_px]: A projected point is not finite with "
                f"scale_px_per_m={scale_px_per_m:.9e}. This occurred because a track latitude is at a pole. "
                "To resolve this, drop fixes with |lat| near 90 degrees."
            )
        return polyline_px

    def track_points_since(self, start_index_nd: int) -> list[tuple[float, float, int]]:
        """
        Track points from an index on, as (lat, lon, GGA quality), for drawing new segments on the map.

        Parameters
        ----------
        start_index_nd : int
            Number of points the caller already drew. [Unit: points] [Domain: Scalar] [Range: 0, 7200]

        Returns
        -------
        list[tuple[float, float, int]]
            New points, oldest first; all points when the track was trimmed or cleared below start_index_nd.
            [Unit: deg, deg, ND] [Domain: WGS84] May be empty.

        Raises
        ------
        ValueError
            If start_index_nd is negative, or above MAX_TRACK_POINTS_ND.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: none.
        Complexity: O(k) in new points.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 7.
        """
        if start_index_nd < 0:
            raise ValueError(
                f"[studio_session.StudioSession.track_points_since]: start_index_nd={start_index_nd} is negative. "
                "This occurred because the caller counter was not reset on clear. "
                "To resolve this, pass the length of the track the caller drew."
            )
        if start_index_nd > MAX_TRACK_POINTS_ND:
            raise ValueError(
                f"[studio_session.StudioSession.track_points_since]: start_index_nd={start_index_nd} exceeds "
                f"MAX_TRACK_POINTS_ND={MAX_TRACK_POINTS_ND}. This occurred because the caller counted past the "
                "track limit. To resolve this, cap the caller counter at the track length."
            )
        first_index = start_index_nd if start_index_nd <= len(self.track_llh) else 0
        return [(point[0], point[1], point[4]) for point in self.track_llh[first_index:]]

    def track_table_text(self) -> list[tuple[str, ...]]:
        """
        Track points as display text, one tuple of six cells per point, oldest first.

        Returns
        -------
        list[tuple[str, ...]]
            Cells: lat, lon (9 decimals), height, sigma (3 decimals), quality, satellites.
            [Unit: deg, deg, m, m, ND, ND, ND] [Domain: text] One entry per track point.

        Raises
        ------
        RuntimeError
            If a track point does not hold six fields, or the track exceeds MAX_TRACK_POINTS_ND.

        Notes
        -----
        Pre-conditions: none.
        Post-conditions: len(result) == len(track_llh).
        Complexity: O(n) in track points.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 7.
        """
        if len(self.track_llh) > MAX_TRACK_POINTS_ND:
            raise RuntimeError(
                f"[studio_session.StudioSession.track_table_text]: Track holds {len(self.track_llh)} points. "
                "This occurred because trimming was skipped. "
                "To resolve this, trim the track in fold_new_fix."
            )
        if any(len(point) != len(TRACK_CELL_FORMATS) for point in self.track_llh):
            raise RuntimeError(
                "[studio_session.StudioSession.track_table_text]: A track point does not hold six fields. "
                "This occurred because the track tuple layout changed. "
                "To resolve this, keep TRACK_CELL_FORMATS in step with the track tuple."
            )
        return [tuple(fmt.format(cell) for fmt, cell in zip(TRACK_CELL_FORMATS, point)) for point in self.track_llh]

    def write_track_files(self, target_dir: Path) -> list[Path]:
        """
        Fused NMEA, GPX and CSV of the current track, written into a folder.

        Parameters
        ----------
        target_dir : Path
            Existing folder. [Unit: ND] [Domain: folder path] [Range: N/A]

        Returns
        -------
        list[Path]
            Files written. [Unit: ND] [Domain: file paths] Three files.

        Raises
        ------
        ValueError
            If target_dir is not an existing folder, or the track is empty.

        Notes
        -----
        Pre-conditions: a track was recorded.
        Post-conditions: files are complete and closed.
        Complexity: O(n) in track points.
        References: GPX 1.1 Schema, 2004; NMEA 0183 Standard v4.11, 2018, Sec. 8.3.38.
        """
        if not target_dir.is_dir():
            raise ValueError(
                f"[studio_session.StudioSession.write_track_files]: {target_dir} is not a folder. "
                "This occurred because the chosen folder was removed. "
                "To resolve this, choose an existing folder."
            )
        if not self.track_llh:
            raise ValueError(
                "[studio_session.StudioSession.write_track_files]: The track is empty. "
                "This occurred because no receiver reported a position. "
                "To resolve this, wait for a fix before exporting."
            )
        gpx_path = target_dir / "track.gpx"
        csv_path = target_dir / "track.csv"
        nmea_path = target_dir / "track.nmea"
        gpx_points = "".join(GPX_POINT_TEXT.format(lat=pt[0], lon=pt[1], ele=pt[2]) for pt in self.track_llh)
        gpx_text = GPX_HEADER_TEXT.format(name=target_dir.name) + gpx_points + GPX_FOOTER_TEXT
        gpx_path.write_text(gpx_text, "utf-8", newline="")
        csv_rows = "".join(",".join(str(field_val) for field_val in pt) + "\n" for pt in self.track_llh)
        csv_path.write_text(CSV_HEADER_TEXT + csv_rows, "ascii", newline="")
        nmea_path.write_text("".join(line + "\r\n" for line in self.nmea_history), "ascii", newline="")
        return [gpx_path, csv_path, nmea_path]

    def export_raw(self, target_dir: Path) -> Path:
        """
        Copy of the last capture folder, with raw bytes for lab processing, into a chosen folder.

        Parameters
        ----------
        target_dir : Path
            Existing folder. [Unit: ND] [Domain: folder path] [Range: N/A]

        Returns
        -------
        Path
            The copied folder. [Unit: ND] [Domain: folder path] Holds raw_stream.bin.

        Raises
        ------
        ValueError
            If target_dir is not a folder, or no capture was made.

        Notes
        -----
        Pre-conditions: a capture was stopped.
        Post-conditions: the copy matches the capture folder.
        Complexity: O(n) in captured bytes.
        References: LAB-SPEC-001-lighthouse-stream, Sec. 8.
        """
        if not target_dir.is_dir():
            raise ValueError(
                f"[studio_session.StudioSession.export_raw]: {target_dir} is not a folder. "
                "This occurred because the chosen folder was removed. "
                "To resolve this, choose an existing folder."
            )
        if self.capture_dir is None or self.raw_capture is not None:
            raise ValueError(
                "[studio_session.StudioSession.export_raw]: No finished capture exists. "
                "This occurred because capture was never started or is still running. "
                "To resolve this, start and stop a capture before exporting raw logs."
            )
        return Path(shutil.copytree(self.capture_dir, target_dir / self.capture_dir.name, dirs_exist_ok=True))


def _device_rows(decoder: StreamDecoder) -> tuple[ReceiverRow, ...]:
    """
    Display rows for the two IMUs and the board, from the LAB-SPEC-002 frames decoded so far.

    Parameters
    ----------
    decoder : StreamDecoder
        Decoder of the open link. [Unit: ND] [Domain: StreamDecoder] [Range: N/A]

    Returns
    -------
    tuple[ReceiverRow, ...]
        IMU0, IMU1, then Board. [Unit: ND] [Domain: display] Three rows.

    Raises
    ------
    ValueError
        If the decoder holds an IMU index outside the board, or negative link counters.

    Notes
    -----
    Parent : StudioSession.poll
    Pre-conditions: states were filled by StreamDecoder.feed_link_bytes.
    Post-conditions: a source that sent nothing reads 'No data'.
    Complexity: O(1).
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.3 to 5.5.
    """
    # [SPEC-REF]: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.3 to 5.5, IMU, STATUS and INFO fields.
    # [DOMAIN]: raw counts; MB; frame counters.
    if any(not 0 <= imu_idx < IMU_COUNT_ND for imu_idx in decoder.imu_samples):
        raise ValueError(
            f"[studio_session._device_rows]: IMU indices {sorted(decoder.imu_samples)} leave "
            f"[0, {IMU_COUNT_ND - 1}]. This occurred because a sample was stored without the index test. "
            "To resolve this, store IMU samples through StreamDecoder.feed_link_bytes only."
        )
    if min(decoder.link_counts["frames"], decoder.link_counts["rejected"], decoder.link_counts["gaps"]) < 0:
        raise ValueError(
            f"[studio_session._device_rows]: Link counters {decoder.link_counts} hold a negative count. "
            "This occurred because a counter was decremented. "
            "To resolve this, only increment link counters."
        )
    rows: list[ReceiverRow] = []
    for imu_idx in range(IMU_COUNT_ND):
        sample = decoder.imu_samples.get(imu_idx)
        detail = (f"accel {sample.accel_counts}  gyro {sample.gyro_counts}  mag {sample.mag_counts} counts | "
                  f"{decoder.imu_frame_counts[imu_idx]} samples" if sample is not None else "No data")
        rows.append(ReceiverRow(f"IMU{imu_idx}", sample is not None, detail))
    status = decoder.device_status
    board_parts = [f"{key} {val_text}" for key, val_text in decoder.device_info.items() if val_text]
    if status is not None:
        board_parts.append(f"{', '.join(status.state_names) or 'idle'} | SD {status.sd_free_mb} MB free | "
                           f"board dropped {status.usb_dropped_nd}")
    if decoder.link_counts["frames"]:
        board_parts.append(f"link {decoder.link_counts['frames']} frames, {decoder.link_counts['gaps']} gaps, "
                           f"{decoder.link_counts['rejected']} rejected")
    rows.append(ReceiverRow("Board", bool(board_parts), " | ".join(board_parts) if board_parts else "No data"))
    return tuple(rows)


def _receiver_row(receiver_index_nd: int, receiver: ReceiverState) -> ReceiverRow:
    """
    Display row of one receiver from its decoded state.

    Parameters
    ----------
    receiver_index_nd : int
        Zero-based receiver index. [Unit: ND] [Domain: Scalar] [Range: 0, 4]
    receiver : ReceiverState
        Decoded state. [Unit: ND] [Domain: ReceiverState] [Range: N/A]

    Returns
    -------
    ReceiverRow
        Name, reporting flag and a one-line detail. [Unit: ND] [Domain: display] Name is GPS1 to GPS5.

    Raises
    ------
    ValueError
        If receiver_index_nd is outside [0, 4], or the state carries negative counts.

    Notes
    -----
    Parent : StudioSession.poll
    Pre-conditions: states were filled by StreamDecoder.
    Post-conditions: none.
    Complexity: O(1).
    References: LAB-SPEC-001-lighthouse-stream, Sec. 7.
    """
    # [SPEC-REF]: LAB-SPEC-001-lighthouse-stream, Sec. 7, receiver health row.
    # [DOMAIN]: counts in frames, C/N0 in dB-Hz, rate in KB/s as printed by the firmware.
    if not 0 <= receiver_index_nd < RECEIVER_COUNT_ND:
        raise ValueError(
            f"[studio_session._receiver_row]: receiver_index_nd={receiver_index_nd} is outside "
            f"[0, {RECEIVER_COUNT_ND - 1}]. This occurred because rows were built from a longer list. "
            "To resolve this, build rows from StreamDecoder.receivers."
        )
    if min(receiver.frame_count_nd, receiver.bad_count_nd) < 0:
        raise ValueError(
            f"[studio_session._receiver_row]: Counts {receiver.frame_count_nd}, {receiver.bad_count_nd} are "
            "negative. This occurred because a counter was decremented. "
            "To resolve this, only increment receiver counters."
        )
    parts: list[str] = []
    sat_source = receiver.pvt_solution or receiver.gga_fix
    if sat_source is not None:
        parts.append(f"{sat_source.sat_count_nd} SVs")
    if receiver.rawx_summary is not None:
        parts.append(f"{receiver.rawx_summary.meas_count_nd} signals, {receiver.rawx_summary.mean_cno_dbhz:.0f} dB-Hz")
    if receiver.counters is not None:
        parts.append(f"{receiver.counters.valid_frames_nd} ok, {receiver.counters.bad_frames_nd} bad, "
                     f"{receiver.counters.rate_kbps:.1f} KB/s")
    if receiver.frame_count_nd + receiver.bad_count_nd > 0:
        parts.append(f"{receiver.frame_count_nd} decoded, {receiver.bad_count_nd} rejected")
    return ReceiverRow(
        name_text=f"GPS{receiver_index_nd + 1}",
        reporting=bool(parts),
        detail_text=" | ".join(parts) if parts else "No data",
    )
