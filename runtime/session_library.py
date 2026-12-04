"""
Library of recorded LIGHTHOUSE sessions in a folder or on the board SD card: list, describe, copy.

Module Metadata
---------------
Layer          : runtime
Domain / Units : session folders; sizes in bytes; UTC start time; duration in s
Timing         : offline, on request; two 64 KB reads per session
Depends On     : core.ubx_frame, models.ubx_messages
"""

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from core.ubx_frame import read_ubx_frame_at
from models.ubx_messages import NAV_CLASS_ND, NAV_PVT_ID_ND, NAV_PVT_LEN_BYTES, decode_nav_pvt_utc

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 10, file types a session folder holds]
SESSION_FILE_SUFFIXES: Final[frozenset[str]] = frozenset({".ubx", ".bin", ".nmea", ".csv", ".txt", ".gpx"})

# [UNIT: bytes] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 10, bytes read at each end of a log for its time span]
TIME_PROBE_BYTES: Final[int] = 65536

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 10, most sessions listed from one card]
MAX_SESSIONS_ND: Final[int] = 5000

# [UNIT: bytes] [REF: IEC 80000-13:2008, Sec. 4, one megabyte is 10^6 bytes]
BYTES_PER_MB_BYTES: Final[float] = 1.0e6

# [UNIT: s] [REF: ISO 80000-3:2019, Sec. 3-7, seconds per hour]
SEC_PER_HOUR_SEC: Final[int] = 3600

# [UNIT: s] [REF: ISO 80000-3:2019, Sec. 3-7, seconds per minute]
SEC_PER_MINUTE_SEC: Final[int] = 60

# [UNIT: ND] [REF: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.2, sync pair]
UBX_SYNC_PAIR_BYTES: Final[bytes] = bytes((0xB5, 0x62))

# [UNIT: ND] [REF: ISO 8601-1:2019, Sec. 5.4, date and time shown in the session list]
START_TIME_FORMAT: Final[str] = "%Y-%m-%d %H:%M:%S UTC"


@dataclass(frozen=True)
class SessionEntry:
    """
    One recorded session folder.

    Parameters
    ----------
    folder : Path
        Session folder. [Unit: ND] [Domain: folder path] [Range: N/A]
    size_bytes : int
        Total size of its files. [Unit: bytes] [Domain: Scalar] [Range: 0, 2**63]
    file_count_nd : int
        Number of session files; 0 marks a folder that is not a session. [Unit: ND] [Domain: Scalar]
        [Range: 0, 10000]
    start_utc : datetime | None
        First UTC time found in its receiver logs. [Unit: s] [Domain: UTC] [Range: N/A]
    duration_sec : float
        Last minus first UTC time, 0.0 when unknown. [Unit: s] [Domain: Scalar] [Range: 0.0, 1.0e7]
    replay_path : Path | None
        Largest receiver log, for showing the session on the map. [Unit: ND] [Domain: file path] [Range: N/A]
    """

    folder: Path
    size_bytes: int
    file_count_nd: int
    start_utc: datetime | None
    duration_sec: float
    replay_path: Path | None


def edge_utc_time(log_block: bytes, from_end: bool) -> datetime | None:
    """
    UTC time of the first, or the last, UBX-NAV-PVT epoch in a block of a receiver log.

    Parameters
    ----------
    log_block : bytes
        Bytes from the start or the end of a .ubx log. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
    from_end : bool
        True for the last epoch, False for the first. [Unit: ND] [Domain: Flag] [Range: N/A]

    Returns
    -------
    datetime | None
        UTC time, or None when the block holds no NAV-PVT with a valid time. [Unit: s] [Domain: UTC]

    Raises
    ------
    ValueError
        If log_block is longer than twice TIME_PROBE_BYTES, or from_end is not a flag.

    Notes
    -----
    Pre-conditions: none; the block may start and end mid-frame.
    Post-conditions: none.
    Complexity: O(n) time in block length, O(1) auxiliary space.
    References: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13.
    """
    if len(log_block) > TIME_PROBE_BYTES * 2:
        raise ValueError(
            f"[session_library.edge_utc_time]: Block length {len(log_block)} exceeds twice "
            f"TIME_PROBE_BYTES={TIME_PROBE_BYTES}. This occurred because a whole log was passed. "
            "To resolve this, pass at most TIME_PROBE_BYTES from one end of the log."
        )
    if not isinstance(from_end, bool):
        raise ValueError(
            f"[session_library.edge_utc_time]: from_end={from_end!r} is not a flag. "
            "This occurred because a count was passed in its place. "
            "To resolve this, pass True for the last epoch or False for the first."
        )
    pvt_key = (NAV_CLASS_ND, NAV_PVT_ID_ND, NAV_PVT_LEN_BYTES)
    pvt_times: list[datetime | None] = []
    cursor_bytes = log_block.find(UBX_SYNC_PAIR_BYTES)
    for _ in range(len(log_block)):
        if not 0 <= cursor_bytes <= len(log_block) - 2:
            break
        frame, next_cursor = read_ubx_frame_at(log_block, cursor_bytes)
        cursor_bytes = log_block.find(UBX_SYNC_PAIR_BYTES, max(next_cursor, cursor_bytes + 2))
        if frame is not None and (frame.msg_class, frame.msg_id, len(frame.payload)) == pvt_key:
            pvt_times.append(decode_nav_pvt_utc(frame))
    valid_times = list(filter(None, pvt_times))
    edge_times = valid_times[-1:] if from_end else valid_times[:1]
    return edge_times[0] if edge_times else None


def list_sessions(library_root: Path) -> list[SessionEntry]:
    """
    Every session folder directly under a root, such as the board SD card or the app capture folder.

    Parameters
    ----------
    library_root : Path
        Folder that holds one sub-folder per session. [Unit: ND] [Domain: folder path] [Range: N/A]

    Returns
    -------
    list[SessionEntry]
        Sessions sorted by start time, newest first, unknown times last. [Unit: see SessionEntry]
        [Domain: sequence] May be empty.

    Raises
    ------
    ValueError
        If library_root is not a folder, or holds more than MAX_SESSIONS_ND session folders.

    Notes
    -----
    Pre-conditions: none.
    Post-conditions: a folder with no session file is left out.
    Complexity: O(n) folders, two reads of TIME_PROBE_BYTES each.
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 10.
    """
    if not library_root.is_dir():
        raise ValueError(
            f"[session_library.list_sessions]: {library_root} is not a folder. "
            "This occurred because the SD card was removed or the folder was moved. "
            "To resolve this, choose the SD card or a folder that holds session folders."
        )
    folders = sorted(child for child in library_root.iterdir() if child.is_dir() and not child.name.startswith("."))
    if len(folders) > MAX_SESSIONS_ND:
        raise ValueError(
            f"[session_library.list_sessions]: {len(folders)} folders found, above MAX_SESSIONS_ND={MAX_SESSIONS_ND}. "
            "This occurred because the chosen folder is not a session library. "
            "To resolve this, choose the folder that directly holds the session folders."
        )
    entries = [entry for entry in map(_entry_of, folders) if entry.file_count_nd > 0]
    entries.sort(key=_newest_first_key)
    return entries


def _entry_of(folder: Path) -> SessionEntry:
    """
    SessionEntry of one folder; file_count_nd is 0 when the folder holds no session file.

    Parameters
    ----------
    folder : Path
        Candidate session folder. [Unit: ND] [Domain: folder path] [Range: N/A]

    Returns
    -------
    SessionEntry
        Sizes, file count and time span. [Unit: see SessionEntry] [Domain: SessionEntry]

    Raises
    ------
    ValueError
        If folder is not a folder, or its name is empty.

    Notes
    -----
    Parent : list_sessions
    Pre-conditions: none.
    Post-conditions: the time span comes from the largest .ubx file.
    Complexity: O(k) in files of the folder.
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 10.
    """
    # [SPEC-REF]: LAB-SPEC-002-lighthouse-usb-output, Sec. 10, one folder per session.
    # [DOMAIN]: file sizes in bytes; UTC time span in s.
    if not folder.is_dir():
        raise ValueError(
            f"[session_library._entry_of]: {folder} is not a folder. "
            "This occurred because the SD card was removed while listing. "
            "To resolve this, list the sessions again."
        )
    if not folder.name:
        raise ValueError(
            f"[session_library._entry_of]: {folder} has no name. "
            "This occurred because a drive root was passed as a session. "
            "To resolve this, pass folders found under the library root."
        )
    files = [path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in SESSION_FILE_SUFFIXES]
    sizes = {path: path.stat().st_size for path in files}
    receiver_logs = sorted((path for path in files if path.suffix.lower() == ".ubx" and sizes[path] > 0), key=sizes.get)
    replay_path = receiver_logs[-1] if receiver_logs else None
    start_utc, end_utc = _time_span_of(replay_path) if replay_path is not None else (None, None)
    duration_sec = (end_utc - start_utc).total_seconds() if start_utc and end_utc else 0.0
    return SessionEntry(folder, sum(sizes.values()), len(files), start_utc, max(duration_sec, 0.0), replay_path)


def _newest_first_key(entry: SessionEntry) -> tuple[bool, float, str]:
    """
    Sort key: sessions with a known start time first, newest first, then by name.

    Parameters
    ----------
    entry : SessionEntry
        One session. [Unit: ND] [Domain: SessionEntry] [Range: N/A]

    Returns
    -------
    tuple[bool, float, str]
        (time unknown, negative start time in s, name). [Unit: ND, s, ND] [Domain: sort key]

    Raises
    ------
    ValueError
        If the entry has a negative size or a negative duration.

    Notes
    -----
    Parent : list_sessions
    Pre-conditions: none.
    Post-conditions: none.
    Complexity: O(1).
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 10.
    """
    # [SPEC-REF]: LAB-SPEC-002-lighthouse-usb-output, Sec. 10, session list order.
    # [DOMAIN]: POSIX seconds, UTC.
    if entry.size_bytes < 0:
        raise ValueError(
            f"[session_library._newest_first_key]: Session {entry.folder.name} has size {entry.size_bytes}. "
            "This occurred because a file size was read as negative. "
            "To resolve this, list the sessions again."
        )
    if entry.duration_sec < 0.0:
        raise ValueError(
            f"[session_library._newest_first_key]: Session {entry.folder.name} has duration "
            f"{entry.duration_sec:.9e} s. This occurred because the end time precedes the start time. "
            "To resolve this, clamp the duration at zero when building the entry."
        )
    start_sec = entry.start_utc.timestamp() if entry.start_utc is not None else 0.0
    return entry.start_utc is None, -start_sec, entry.folder.name


def _time_span_of(receiver_log: Path) -> tuple[datetime | None, datetime | None]:
    """
    First and last UTC time of a receiver log, read from its two ends only.

    Parameters
    ----------
    receiver_log : Path
        A .ubx file. [Unit: ND] [Domain: file path] [Range: N/A]

    Returns
    -------
    tuple[datetime | None, datetime | None]
        (start, end). [Unit: s] [Domain: UTC] None where no valid time was found.

    Raises
    ------
    ValueError
        If receiver_log is not a file, or is empty.

    Notes
    -----
    Parent : _entry_of
    Pre-conditions: the log holds UBX-NAV-PVT for a time to be found.
    Post-conditions: at most twice TIME_PROBE_BYTES are read.
    Complexity: O(1) in log size.
    References: u-blox F9 HPG 1.32 Interface Description UBX-22008968, Sec. 3.15.13.
    """
    # [SPEC-REF]: u-blox F9 HPG 1.32 Interface Description UBX-22008968, 2022, Sec. 3.15.13, UTC fields.
    # [DOMAIN]: UTC calendar time to the second.
    if not receiver_log.is_file():
        raise ValueError(
            f"[session_library._time_span_of]: {receiver_log} is not a file. "
            "This occurred because the SD card was removed while listing. "
            "To resolve this, list the sessions again."
        )
    log_size = receiver_log.stat().st_size
    if log_size == 0:
        raise ValueError(
            f"[session_library._time_span_of]: {receiver_log} is empty. "
            "This occurred because an empty log was chosen for the time probe. "
            "To resolve this, probe only logs with a size above zero."
        )
    with receiver_log.open("rb") as log_file:
        head_block = log_file.read(TIME_PROBE_BYTES)
        log_file.seek(max(0, log_size - TIME_PROBE_BYTES))
        tail_block = log_file.read(TIME_PROBE_BYTES)
    return edge_utc_time(head_block, False), edge_utc_time(tail_block, True)


def session_table_text(entries: list[SessionEntry]) -> list[tuple[str, str, str, str, str]]:
    """
    Session list as display text: name, start, duration, size, files.

    Parameters
    ----------
    entries : list[SessionEntry]
        Sessions to show. [Unit: ND] [Domain: sequence] [Range: N/A]

    Returns
    -------
    list[tuple[str, str, str, str, str]]
        One tuple per session, same order. [Unit: ND] [Domain: text] Duration reads h:mm:ss, size in MB.

    Raises
    ------
    ValueError
        If more than MAX_SESSIONS_ND entries are given, or a duration is negative.

    Notes
    -----
    Pre-conditions: none.
    Post-conditions: len(result) == len(entries).
    Complexity: O(n).
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 10.
    """
    if len(entries) > MAX_SESSIONS_ND:
        raise ValueError(
            f"[session_library.session_table_text]: {len(entries)} entries given, above "
            f"MAX_SESSIONS_ND={MAX_SESSIONS_ND}. This occurred because lists were joined. "
            "To resolve this, pass the result of one list_sessions call."
        )
    if any(entry.duration_sec < 0.0 for entry in entries):
        raise ValueError(
            "[session_library.session_table_text]: An entry has a negative duration. "
            "This occurred because an entry was built by hand. "
            "To resolve this, pass entries from list_sessions."
        )
    rows: list[tuple[str, str, str, str, str]] = []
    for entry in entries:
        whole_sec = int(entry.duration_sec)
        hours, rest_sec = divmod(whole_sec, SEC_PER_HOUR_SEC)
        duration_text = f"{hours}:{rest_sec // SEC_PER_MINUTE_SEC:02d}:{rest_sec % SEC_PER_MINUTE_SEC:02d}"
        rows.append((
            entry.folder.name,
            entry.start_utc.strftime(START_TIME_FORMAT) if entry.start_utc is not None else "Unknown",
            duration_text if entry.start_utc is not None else "Unknown",
            f"{entry.size_bytes / BYTES_PER_MB_BYTES:.1f} MB",
            str(entry.file_count_nd),
        ))
    return rows


def copy_sessions(entries: list[SessionEntry], target_dir: Path) -> list[Path]:
    """
    Copy the chosen session folders, whole, into a target folder.

    Parameters
    ----------
    entries : list[SessionEntry]
        Sessions to copy. [Unit: ND] [Domain: sequence] [Range: N/A]
    target_dir : Path
        Existing folder to copy into. [Unit: ND] [Domain: folder path] [Range: N/A]

    Returns
    -------
    list[Path]
        The copied folders. [Unit: ND] [Domain: folder paths] One per entry.

    Raises
    ------
    ValueError
        If no entry is given, or target_dir is not a folder.

    Notes
    -----
    Pre-conditions: the source folders are readable.
    Post-conditions: an existing copy of the same name is updated, never deleted.
    Complexity: O(n) in bytes copied.
    References: LAB-SPEC-002-lighthouse-usb-output, Sec. 10.
    """
    if not entries:
        raise ValueError(
            "[session_library.copy_sessions]: No session was chosen. "
            "This occurred because Export was pressed with nothing selected. "
            "To resolve this, select one or more sessions in the list first."
        )
    if not target_dir.is_dir():
        raise ValueError(
            f"[session_library.copy_sessions]: {target_dir} is not a folder. "
            "This occurred because the chosen folder was removed. "
            "To resolve this, choose an existing folder."
        )
    return [Path(shutil.copytree(entry.folder, target_dir / entry.folder.name, dirs_exist_ok=True))
            for entry in entries]
