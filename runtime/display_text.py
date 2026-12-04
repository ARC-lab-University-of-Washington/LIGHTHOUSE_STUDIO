"""
Display text of one session snapshot: every label, pill, row and map command the window shows.

Module Metadata
---------------
Layer          : runtime
Domain / Units : display text; WGS84 deg and m as formatted numbers; colors as hex text
Timing         : periodic real-time, once per display refresh at 1 Hz
Depends On     : models.nmea_messages, runtime.studio_session
"""

import json
import math
from dataclasses import dataclass
from typing import Final

from models.nmea_messages import RECEIVER_COUNT_ND
from runtime.studio_session import MAX_TRACK_POINTS_ND, SessionSnapshot

# [UNIT: ND] [REF: Apple Human Interface Guidelines, Color, macOS system green, orange, blue, gray]
QUALITY_COLOR_HEX: Final[dict[str, str]] = {
    "RTK fixed": "#34C759", "RTK float": "#E3813C", "DGNSS": "#0A84FF", "GNSS": "#8E8E93",
}

# [UNIT: ND] [REF: Apple Human Interface Guidelines, Color, macOS system gray for an inactive state]
IDLE_COLOR_HEX: Final[str] = "#8E8E93"

# [UNIT: ND] [REF: Apple Human Interface Guidelines, Color, macOS system green and gray 3 for a status dot]
ROW_DOT_COLOR_HEX: Final[dict[bool, str]] = {True: "#34C759", False: "#C7C7CC"}

# [UNIT: ND] [REF: LAB-SPEC-002-lighthouse-usb-output, Sec. 5.3 to 5.5, IMU0, IMU1 and Board rows]
DEVICE_ROW_COUNT_ND: Final[int] = 3


@dataclass(frozen=True)
class DisplayText:
    """
    Everything the window writes into its widgets for one snapshot.

    Parameters
    ----------
    connected : bool
        Whether a source is open. [Unit: ND] [Domain: Flag] [Range: N/A]
    connect_label : str
        Text of the connect button. [Unit: ND] [Domain: text] [Range: N/A]
    connect_style : str
        Style name of the connect button: 'prominent' or 'plain'. [Unit: ND] [Domain: text] [Range: N/A]
    record_label : str
        Text of the record button. [Unit: ND] [Domain: text] [Range: N/A]
    pill_texts : tuple[str, str, str]
        Fix pill (rich text with a colored dot), receivers pill, recording pill. [Unit: ND] [Domain: text]
        [Range: N/A]
    device_text : str
        Sidebar line naming the open source. [Unit: ND] [Domain: text] [Range: N/A]
    hud_texts : tuple[str, str, str, str]
        Fix, accuracy, satellites, receivers; '-' when there is no fix. [Unit: ND] [Domain: text] [Range: N/A]
    position_text : str
        Latitude, longitude and height line. [Unit: ND] [Domain: text] [Range: N/A]
    health_summary : str
        One-line answer to whether the sensors report. [Unit: ND] [Domain: text] [Range: N/A]
    row_texts : tuple[tuple[str, str, str], ...]
        (name, detail, dot color) for GPS1 to GPS5, IMU0, IMU1 and Board. [Unit: ND] [Domain: text]
        [Range: N/A]
    nmea_text : str
        Recent fused sentences, one per line. [Unit: ND] [Domain: text] [Range: N/A]
    console_text : str
        Recent board console lines, one per line. [Unit: ND] [Domain: text] [Range: N/A]
    """

    connected: bool
    connect_label: str
    connect_style: str
    record_label: str
    pill_texts: tuple[str, str, str]
    device_text: str
    hud_texts: tuple[str, str, str, str]
    position_text: str
    health_summary: str
    row_texts: tuple[tuple[str, str, str], ...]
    nmea_text: str
    console_text: str


def display_text_of(snapshot: SessionSnapshot) -> DisplayText:
    """
    DisplayText for one session snapshot.

    Parameters
    ----------
    snapshot : SessionSnapshot
        State after one poll. [Unit: see SessionSnapshot] [Domain: SessionSnapshot] [Range: N/A]

    Returns
    -------
    DisplayText
        Text for every widget. [Unit: ND] [Domain: text] row_texts holds eight rows.

    Raises
    ------
    ValueError
        If the snapshot does not hold five receiver rows, or does not hold three device rows.

    Notes
    -----
    Pre-conditions: the snapshot came from StudioSession.poll.
    Post-conditions: no text is empty except nmea_text, console_text and the tool tip source.
    Complexity: O(n) in console and NMEA lines.
    References: LAB-SPEC-001-lighthouse-stream, Sec. 7.
    """
    if len(snapshot.receiver_rows) != RECEIVER_COUNT_ND:
        raise ValueError(
            f"[display_text.display_text_of]: Snapshot holds {len(snapshot.receiver_rows)} receiver rows, "
            f"RECEIVER_COUNT_ND={RECEIVER_COUNT_ND} required. This occurred because the snapshot was built by "
            "hand. To resolve this, pass the snapshot returned by StudioSession.poll."
        )
    if len(snapshot.device_rows) != DEVICE_ROW_COUNT_ND:
        raise ValueError(
            f"[display_text.display_text_of]: Snapshot holds {len(snapshot.device_rows)} device rows, "
            f"DEVICE_ROW_COUNT_ND={DEVICE_ROW_COUNT_ND} required. This occurred because the snapshot was built "
            "by hand. To resolve this, pass the snapshot returned by StudioSession.poll."
        )
    connected = bool(snapshot.source_label)
    fix = snapshot.fused_fix
    reporting_text = f"{snapshot.reporting_count_nd} of {RECEIVER_COUNT_ND} receivers"
    by_connected = {
        True: ("Disconnect", "plain", f"Connected to {snapshot.source_label}",
               f"{reporting_text} reporting from {snapshot.source_label}"),
        False: ("Connect", "prominent", "No device", "Not connected. Plug in the board and press Connect."),
    }[connected]
    if connected and snapshot.silent_source:
        reporting_text = "No data"
        by_connected = by_connected[:3] + (
            f"Connected to {snapshot.source_label}, but nothing has arrived. Choose the port of the board "
            "(usbmodem on a Mac, COM on Windows, ttyACM on Linux), then Connect.",)
    by_capturing = {
        True: (f"Stop  {snapshot.capture_elapsed_text}", "Recording"),
        False: ("Record", "Not recording"),
    }[snapshot.capturing]
    fix_word = "No fix"
    hud_texts = ("-", "-", "-", "-")
    position_text = "Waiting for a position"
    if fix is not None:
        fix_word = snapshot.fix_quality_text
        hud_texts = (fix_word, f"{fix.sigma_m:.3f} m", str(fix.sat_count_nd), str(fix.receivers_used_nd))
        position_text = f"{fix.lat_deg:.8f}, {fix.lon_deg:.8f}   height {fix.height_msl_m:.2f} m MSL"
    dot_hex = QUALITY_COLOR_HEX.get(fix_word, IDLE_COLOR_HEX)
    return DisplayText(
        connected=connected,
        connect_label=by_connected[0],
        connect_style=by_connected[1],
        record_label=by_capturing[0],
        pill_texts=(f'<span style="color:{dot_hex}">&#9679;</span> {fix_word}', reporting_text, by_capturing[1]),
        device_text=by_connected[2],
        hud_texts=hud_texts,
        position_text=position_text,
        health_summary=by_connected[3],
        row_texts=tuple((row.name_text, row.detail_text, ROW_DOT_COLOR_HEX[row.reporting])
                        for row in snapshot.receiver_rows + snapshot.device_rows),
        nmea_text="\n".join(snapshot.nmea_lines),
        console_text="\n".join(snapshot.console_lines),
    )


def map_script_of(snapshot: SessionSnapshot, latest_points: list[tuple[float, float, int]], first_fix: bool) -> str:
    """
    JavaScript for the map page: draw the track points not yet drawn and move the position marker.

    Parameters
    ----------
    snapshot : SessionSnapshot
        State after one poll. [Unit: see SessionSnapshot] [Domain: SessionSnapshot] [Range: N/A]
    latest_points : list[tuple[float, float, int]]
        Track points not yet drawn, as (lat, lon, GGA quality). [Unit: deg, deg, ND] [Domain: WGS84]
        [Range: N/A]
    first_fix : bool
        Whether this is the first fix shown since connecting; the map then centers on it. [Unit: ND]
        [Domain: Flag] [Range: N/A]

    Returns
    -------
    str
        Calls to addPoints and setFix of app/map_view.html, or the calls that clear the map when the
        snapshot has no fix. [Unit: ND] [Domain: JavaScript text]

    Raises
    ------
    ValueError
        If more points are given than the track can hold.
    ArithmeticError
        If the fused accuracy is not a finite number.

    Notes
    -----
    Pre-conditions: latest_points came from StudioSession.track_points_since.
    Post-conditions: numbers are written with full float precision.
    Complexity: O(n) in points.
    References: app/map_view.html, functions addPoints, setFix, clearTrack, clearFix.
    """
    if len(latest_points) > MAX_TRACK_POINTS_ND:
        raise ValueError(
            f"[display_text.map_script_of]: {len(latest_points)} points given, above "
            f"MAX_TRACK_POINTS_ND={MAX_TRACK_POINTS_ND}. This occurred because the points were not taken from "
            "the session. To resolve this, pass the result of StudioSession.track_points_since."
        )
    fix = snapshot.fused_fix
    if fix is not None and not math.isfinite(fix.sigma_m):
        raise ArithmeticError(
            f"[display_text.map_script_of]: Fused accuracy sigma_m={fix.sigma_m:.9e} is not finite. "
            "This occurred because a receiver reported a zero or non-finite accuracy. "
            "To resolve this, keep the accuracy floor MIN_SIGMA_M in the fusion."
        )
    script = "clearTrack(); clearFix();"
    if fix is not None:
        script = (f"addPoints({json.dumps(latest_points)}); setFix({fix.lat_deg}, {fix.lon_deg}, {fix.sigma_m}, "
                  f"{fix.quality_nd}, {json.dumps(first_fix)});")
    return script
