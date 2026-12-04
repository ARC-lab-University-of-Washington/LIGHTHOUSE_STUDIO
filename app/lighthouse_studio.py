"""
LIGHTHOUSE Studio desktop window in the macOS design language: connect, map, health, track, export.

Module Metadata
---------------
Layer          : app
Domain / Units : display only; every number comes from runtime.studio_session
Timing         : periodic real-time, Qt timer poll every 200 ms
Depends On     : PySide6 (QtWidgets, QtWebEngineWidgets); runtime.studio_session, runtime.byte_sources
"""

import json
import sys
from functools import partial
from pathlib import Path
from typing import Final

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QIcon, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWebEngineCore import (
    QWebEngineProfile, QWebEngineUrlRequestJob, QWebEngineUrlScheme, QWebEngineUrlSchemeHandler,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QToolBar, QVBoxLayout, QWidget,
)

from runtime.byte_sources import BOARD_BAUD_BPS, list_serial_ports
from runtime.session_library import SessionEntry, copy_sessions, list_sessions, session_table_text
from runtime.studio_session import SessionSnapshot, StudioSession
from runtime.tile_store import TILE_CACHE_DIR, store_tile, tile_mime_type, tile_request_of

# [UNIT: ms] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 3, poll period]
POLL_PERIOD_MSEC: Final[int] = 200

# [UNIT: ms] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, map and list refresh period; decoding stays at 200 ms]
DISPLAY_PERIOD_MSEC: Final[int] = 1000

# [UNIT: ND] [REF: app/map_view.html, URL scheme the map page requests its tiles through]
TILE_SCHEME: Final[bytes] = b"lhtile"

# [UNIT: ND] [REF: app/map_view.html, files of the map page served under lhtile://app/, with their MIME types]
MAP_PAGE_FILES: Final[dict[str, bytes]] = {
    "/map_view.html": b"text/html", "/leaflet/leaflet.js": b"text/javascript", "/leaflet/leaflet.css": b"text/css",
}

# [UNIT: ND] [REF: OpenStreetMap Tile Usage Policy, 2024, clients identify themselves]
TILE_USER_AGENT: Final[bytes] = b"LIGHTHOUSE-Studio/0.1"

# [UNIT: ND] [REF: Project AETHER brand sheet, AETHER orange, used as the app tint color]
TINT_HEX: Final[str] = "#E3813C"

# [UNIT: ND] [REF: Apple Human Interface Guidelines, Color, macOS system green, orange, blue, gray]
QUALITY_COLOR_HEX: Final[dict[str, str]] = {
    "RTK fixed": "#34C759", "RTK float": "#E3813C", "DGNSS": "#0A84FF", "GNSS": "#8E8E93",
}

# [UNIT: ND] [REF: app/map_view.html, Leaflet 1.9.4 page with Esri World Imagery and OpenStreetMap tiles]
MAP_PAGE_PATH: Final[Path] = Path(__file__).resolve().parent / "map_view.html"

# [UNIT: deg] [REF: Lab notebook GN-2026-11-14, Oahu sites near SEA Engineering, approximate, from public maps]
TEST_SITES: Final[tuple[dict[str, str | float], ...]] = (
    {"name": "Makai Research Pier", "lat": 21.3196, "lon": -157.6665},
    {"name": "Waimanalo Bay", "lat": 21.3420, "lon": -157.6930},
    {"name": "Kaneohe Bay", "lat": 21.4330, "lon": -157.7870},
    {"name": "Kewalo Basin", "lat": 21.2925, "lon": -157.8570},
    {"name": "Honolulu Harbor", "lat": 21.3069, "lon": -157.8700},
    {"name": "Ko Olina", "lat": 21.3369, "lon": -158.1225},
)

# [UNIT: ND] [REF: app/affiliation_logos.png, 441 px wide, shown 176 points wide in the 220 point sidebar]
AFFILIATION_PIXEL_RATIO_ND: Final[float] = 2.5

# [UNIT: ND] [REF: Apple Human Interface Guidelines, Sidebars; line icons drawn in the SF Symbols style]
SIDEBAR_PAGES: Final[tuple[tuple[str, str], ...]] = (
    ("Map", '<path d="M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3z"/><path d="M9 3v15M15 6v15"/>'),
    ("Sensor Health", '<path d="M3 12h4l3-7 4 14 3-7h4"/>'),
    ("Tracks", '<path d="M4 6h16M4 12h16M4 18h16"/>'),
    ("Export", '<path d="M12 3v12M7 8l5-5 5 5"/><path d="M5 14v6h14v-6"/>'),
)

# [UNIT: ND] [REF: Apple Human Interface Guidelines, macOS materials, system fonts and grouped lists]
STYLE_SHEET: Final[str] = """
* { font-family: -apple-system, '.AppleSystemUIFont', 'SF Pro Text', 'Helvetica Neue'; color: #1d1d1f; }
QMainWindow, QWidget#page { background: #f5f5f7; }
QToolBar { background: #f5f5f7; border: none; border-bottom: 1px solid #dcdce0; padding: 6px 10px; spacing: 8px; }
QWidget#sidebar { background: #ebebef; border-right: 1px solid #dcdce0; }
QLabel#sidebarHeader { color: #8e8e93; font-size: 11px; font-weight: 600; padding: 14px 18px 4px 18px; }
QListWidget#sidebarList { background: transparent; border: none; outline: 0; font-size: 13px; padding: 0 8px; }
QListWidget#sidebarList::item { height: 30px; padding-left: 6px; border-radius: 6px; color: #1d1d1f; }
QListWidget#sidebarList::item:selected { background: rgba(227,129,60,0.20); color: #1d1d1f; }
QLabel#largeTitle { font-size: 26px; font-weight: 700; }
QLabel#subtitle { font-size: 13px; color: #6e6e73; }
QLabel#sectionHeader { font-size: 11px; font-weight: 600; color: #8e8e93; padding: 12px 4px 4px 4px; }
QFrame#group { background: #ffffff; border-radius: 10px; border: 1px solid #e5e5ea; }
QFrame#row { background: transparent; border: none; border-bottom: 1px solid #ececf0; }
QFrame#row QLabel { border: none; }
QLabel#rowTitle { font-size: 13px; font-weight: 500; }
QLabel#rowDetail { font-size: 12px; color: #6e6e73; }
QToolButton { font-size: 13px; font-weight: 400; padding: 4px 8px; border-radius: 6px; }
QToolButton:hover { background: #e8e8ed; }
QFrame#hud { background: rgba(255,255,255,0.92); border-radius: 12px; border: 1px solid rgba(0,0,0,0.08); }
QLabel#hudValue { font-size: 22px; font-weight: 600; }
QLabel#hudCaption { font-size: 11px; color: #6e6e73; }
QLabel#pill { background: #ffffff; border: 1px solid #dcdce0; border-radius: 11px; padding: 3px 10px;
  font-size: 12px; }
QPushButton { background: #ffffff; border: 1px solid #d1d1d6; border-radius: 6px; padding: 4px 12px;
  font-size: 13px; min-height: 22px; }
QPushButton:hover { background: #f2f2f5; }
QPushButton:disabled { color: #aeaeb2; }
QPushButton#prominent { background: #E3813C; color: #ffffff; border: 1px solid #d4712c; font-weight: 600; }
QPushButton#prominent:hover { background: #d4712c; }
QPushButton#segment { border-radius: 0; padding: 4px 14px; background: rgba(255,255,255,0.95); }
QPushButton#segment:checked { background: #1d1d1f; color: #ffffff; }
QComboBox { background: #ffffff; border: 1px solid #d1d1d6; border-radius: 6px; padding: 3px 10px;
  min-height: 22px; font-size: 13px; }
QPlainTextEdit#console { background: #ffffff; border: none; border-radius: 10px; padding: 8px;
  font-family: 'SF Mono', 'Menlo'; font-size: 11px; color: #3a3a3c; }
QTableWidget { background: #ffffff; border: 1px solid #e5e5ea; border-radius: 10px; gridline-color: transparent;
  alternate-background-color: #f7f7f9; selection-background-color: #f6d9c4; selection-color: #1d1d1f; font-size: 12px; }
QHeaderView::section { background: #ffffff; border: none; border-bottom: 1px solid #e5e5ea; padding: 6px;
  font-size: 11px; font-weight: 600; color: #6e6e73; }
"""


def symbol_icon(svg_paths: str, color_hex: str) -> QIcon:
    """
    Line icon in the SF Symbols style from SVG path markup.

    Parameters
    ----------
    svg_paths : str
        SVG path elements in a 24 x 24 box. [Unit: ND] [Domain: SVG markup] [Range: N/A]
    color_hex : str
        Stroke color. [Unit: ND] [Domain: hex color] [Range: N/A]

    Returns
    -------
    QIcon
        Icon. [Unit: ND] [Domain: Qt icon] Renders at any size.

    Raises
    ------
    RuntimeError
        If Qt cannot rasterize SVG, raised by PySide6.
    """
    svg_text = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="48" height="48" fill="none" '
                f'stroke="{color_hex}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
                f"{svg_paths}</svg>")
    pixmap = QPixmap()
    pixmap.loadFromData(svg_text.encode("utf-8"), "SVG")
    return QIcon(pixmap)


def grouped_row(title_text: str, detail_text: str, trailing: QWidget | None) -> tuple[QFrame, QLabel, QLabel]:
    """
    One row of a grouped list, title over detail, with an optional trailing control.

    Parameters
    ----------
    title_text : str
        Row title. [Unit: ND] [Domain: text] [Range: N/A]
    detail_text : str
        Secondary text. [Unit: ND] [Domain: text] [Range: N/A]
    trailing : QWidget | None
        Control at the right edge. [Unit: ND] [Domain: Qt widget] [Range: N/A]

    Returns
    -------
    tuple[QFrame, QLabel, QLabel]
        (row, title label, detail label). [Unit: ND] [Domain: Qt widgets] Labels can be rewritten later.

    Raises
    ------
    RuntimeError
        If Qt cannot create a widget, raised by PySide6.
    """
    row = QFrame(objectName="row")
    row_layout = QHBoxLayout(row)
    row_layout.setContentsMargins(14, 7, 14, 7)
    text_column = QVBoxLayout()
    text_column.setSpacing(2)
    title_label = QLabel(title_text, objectName="rowTitle")
    detail_label = QLabel(detail_text, objectName="rowDetail", wordWrap=True)
    text_column.addWidget(title_label)
    text_column.addWidget(detail_label)
    row_layout.addLayout(text_column, 1)
    if trailing is not None:
        row_layout.addWidget(trailing, 0, Qt.AlignmentFlag.AlignVCenter)
    return row, title_label, detail_label


def page_frame(title_text: str, subtitle_text: str) -> tuple[QWidget, QVBoxLayout]:
    """
    Page with a large title and a subtitle, in the System Settings style.

    Parameters
    ----------
    title_text : str
        Large title. [Unit: ND] [Domain: text] [Range: N/A]
    subtitle_text : str
        One-line subtitle. [Unit: ND] [Domain: text] [Range: N/A]

    Returns
    -------
    tuple[QWidget, QVBoxLayout]
        (page, layout under the title). [Unit: ND] [Domain: Qt widgets] Content goes into the layout.

    Raises
    ------
    RuntimeError
        If Qt cannot create a widget, raised by PySide6.
    """
    page = QWidget(objectName="page")
    page_layout = QVBoxLayout(page)
    page_layout.setContentsMargins(28, 22, 28, 22)
    page_layout.setSpacing(6)
    page_layout.addWidget(QLabel(title_text, objectName="largeTitle"))
    page_layout.addWidget(QLabel(subtitle_text, objectName="subtitle"))
    return page, page_layout


def register_tile_scheme() -> None:
    """
    Declare the lhtile:// scheme to Qt WebEngine; must run before the QApplication is created.

    Raises
    ------
    RuntimeError
        If Qt WebEngine has already started, raised by PySide6.
    """
    scheme = QWebEngineUrlScheme(TILE_SCHEME)
    scheme.setSyntax(QWebEngineUrlScheme.Syntax.Host)
    scheme.setFlags(QWebEngineUrlScheme.Flag.SecureScheme | QWebEngineUrlScheme.Flag.CorsEnabled)
    QWebEngineUrlScheme.registerScheme(scheme)


class CachedTileSource(QWebEngineUrlSchemeHandler):
    """
    Serves map tiles from the on-disk cache, and downloads and saves the ones not yet cached.

    Parameters
    ----------
    cache_root : Path
        Tile cache folder, set right after construction. [Unit: ND] [Domain: folder path] [Range: N/A]
    network : QNetworkAccessManager
        Downloader, set right after construction. [Unit: ND] [Domain: Qt object] [Range: N/A]
    """

    cache_root: Path
    network: QNetworkAccessManager

    def requestStarted(self, job: QWebEngineUrlRequestJob) -> None:
        """
        Answer one tile request from the cache, or start its download.

        Parameters
        ----------
        job : QWebEngineUrlRequestJob
            Request from the map page. [Unit: ND] [Domain: Qt object] [Range: N/A]

        Raises
        ------
        OSError
            If a cached tile cannot be read from disk.
        """
        page_mime = MAP_PAGE_FILES.get(job.requestUrl().path()) if job.requestUrl().host() == "app" else None
        if page_mime is not None:
            self.reply_bytes(job, (MAP_PAGE_PATH.parent / job.requestUrl().path().lstrip("/")).read_bytes(), page_mime)
            return
        try:
            request = tile_request_of(job.requestUrl().host(), job.requestUrl().path(), self.cache_root)
        except ValueError:
            job.fail(QWebEngineUrlRequestJob.Error.UrlInvalid)
            return
        if request.cache_path.is_file():
            cached_bytes = request.cache_path.read_bytes()
            self.reply_bytes(job, cached_bytes, tile_mime_type(cached_bytes).encode("ascii"))
            return
        download = QNetworkRequest(QUrl(request.remote_url))
        download.setRawHeader(b"User-Agent", TILE_USER_AGENT)
        reply = self.network.get(download)
        job.destroyed.connect(reply.abort)
        reply.finished.connect(partial(self.on_downloaded, job, reply, request.cache_path))

    def on_downloaded(self, job: QWebEngineUrlRequestJob, reply: QNetworkReply, cache_path: Path) -> None:
        """
        Save a downloaded tile and hand it to the map page; fail the request when offline.

        Parameters
        ----------
        job : QWebEngineUrlRequestJob
            Request from the map page. [Unit: ND] [Domain: Qt object] [Range: N/A]
        reply : QNetworkReply
            Finished download. [Unit: ND] [Domain: Qt object] [Range: N/A]
        cache_path : Path
            Cache file for the tile. [Unit: ND] [Domain: file path] [Range: N/A]

        Raises
        ------
        OSError
            If the cache folder is not writable.
        """
        tile_bytes = bytes(reply.readAll())
        failed = reply.error() != QNetworkReply.NetworkError.NoError
        reply.deleteLater()
        if failed and reply.error() == QNetworkReply.NetworkError.OperationCanceledError:
            return
        if failed or not tile_bytes:
            job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
            return
        self.reply_bytes(job, tile_bytes, store_tile(cache_path, tile_bytes).encode("ascii"))

    def reply_bytes(self, job: QWebEngineUrlRequestJob, content: bytes, mime_type: bytes) -> None:
        """
        Hand bytes to the map page as the answer to one request.

        Parameters
        ----------
        job : QWebEngineUrlRequestJob
            Request from the map page. [Unit: ND] [Domain: Qt object] [Range: N/A]
        content : bytes
            File or image bytes. [Unit: bytes] [Domain: byte sequence] [Range: N/A]
        mime_type : bytes
            MIME type of the content. [Unit: ND] [Domain: MIME type] [Range: N/A]

        Raises
        ------
        RuntimeError
            If the request was deleted by Qt before the answer was ready.
        """
        content_buffer = QBuffer(job)
        content_buffer.setData(QByteArray(content))
        content_buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        job.reply(mime_type, content_buffer)


class StudioShell:
    """
    Main window of LIGHTHOUSE Studio and the callbacks of its controls.
    """

    def __init__(self) -> None:
        """
        Window with toolbar, sidebar, four pages and the poll timer.

        Raises
        ------
        OSError
            If listing serial ports fails at start-up.
        """
        self.session = StudioSession()
        self.drawn_points = 0
        self.map_ready = False
        self.had_fix = False
        self.window = QMainWindow()
        self.window.setWindowTitle("LIGHTHOUSE Studio")
        self.window.resize(1400, 880)
        self.window.setUnifiedTitleAndToolBarOnMac(True)
        self.window.setStyleSheet(STYLE_SHEET)
        self.window.addToolBar(self.build_toolbar())
        root_widget = QWidget()
        root_layout = QHBoxLayout(root_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.pages = QStackedWidget()
        root_layout.addWidget(self.build_sidebar())
        for page in (self.build_map_page(), self.build_health_page(), self.build_track_page(),
                     self.build_export_page()):
            self.pages.addWidget(page)
        root_layout.addWidget(self.pages, 1)
        self.window.setCentralWidget(root_widget)
        self.poll_timer = QTimer(self.window)
        self.poll_timer.timeout.connect(self.on_poll)
        self.poll_timer.start(POLL_PERIOD_MSEC)
        self.display_timer = QTimer(self.window)
        self.display_timer.timeout.connect(self.on_display)
        self.display_timer.start(DISPLAY_PERIOD_MSEC)
        self.latest_snapshot: SessionSnapshot | None = None
        self.on_refresh_ports()

    def build_toolbar(self) -> QToolBar:
        """
        Unified toolbar: device picker, Connect, Open Log, Record, and status pills.

        Returns
        -------
        QToolBar
            The toolbar. [Unit: ND] [Domain: Qt widget] Not movable.

        Raises
        ------
        RuntimeError
            If Qt cannot create a widget, raised by PySide6.
        """
        toolbar = QToolBar(movable=False, floatable=False)
        self.port_box = QComboBox(minimumWidth=230, toolTip="LIGHTHOUSE board port")
        self.connect_button = QPushButton("Connect", objectName="prominent")
        self.connect_button.clicked.connect(self.on_connect_toggle)
        refresh_action = QAction("Refresh Ports", self.window)
        refresh_action.triggered.connect(self.on_refresh_ports)
        replay_action = QAction("Open Log...", self.window)
        replay_action.triggered.connect(self.on_open_replay)
        self.record_button = QPushButton("Record", enabled=False)
        self.record_button.setIcon(symbol_icon('<circle cx="12" cy="12" r="6" fill="#FF3B30" stroke="none"/>',
                                               "#FF3B30"))
        self.record_button.clicked.connect(self.on_capture_toggle)
        toolbar.addWidget(self.port_box)
        toolbar.addAction(refresh_action)
        toolbar.addWidget(self.connect_button)
        toolbar.addSeparator()
        toolbar.addAction(replay_action)
        toolbar.addWidget(self.record_button)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        self.status_pills = [QLabel(objectName="pill") for _ in range(3)]
        for pill in self.status_pills:
            toolbar.addWidget(pill)
        return toolbar

    def build_sidebar(self) -> QWidget:
        """
        Source-list sidebar with SF Symbols style icons.

        Returns
        -------
        QWidget
            The sidebar. [Unit: ND] [Domain: Qt widget] Row i selects page i.

        Raises
        ------
        RuntimeError
            If Qt cannot create a widget, raised by PySide6.
        """
        side = QWidget(objectName="sidebar")
        side.setFixedWidth(220)
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 14)
        side_layout.addWidget(QLabel("LIGHTHOUSE", objectName="sidebarHeader"))
        self.page_list = QListWidget(objectName="sidebarList")
        self.page_list.setIconSize(QSize(18, 18))
        for page_name, svg_paths in SIDEBAR_PAGES:
            self.page_list.addItem(QListWidgetItem(symbol_icon(svg_paths, TINT_HEX), page_name))
        self.page_list.currentRowChanged.connect(self.on_page_changed)
        side_layout.addWidget(self.page_list, 1)
        affiliation_pixmap = QPixmap(str(MAP_PAGE_PATH.parent / "affiliation_logos.png"))
        affiliation_pixmap.setDevicePixelRatio(AFFILIATION_PIXEL_RATIO_ND)
        affiliation_label = QLabel(toolTip="University of Washington, ARC lab")
        affiliation_label.setPixmap(affiliation_pixmap)
        affiliation_label.setContentsMargins(18, 0, 18, 10)
        side_layout.addWidget(affiliation_label)
        self.sidebar_device = QLabel("No device", objectName="rowDetail", wordWrap=True)
        self.sidebar_device.setContentsMargins(18, 0, 18, 0)
        side_layout.addWidget(self.sidebar_device)
        self.page_list.setCurrentRow(0)
        return side

    def build_map_page(self) -> QWidget:
        """
        Full-bleed map with floating fix panel, layer switch, site picker and NMEA panel.

        Returns
        -------
        QWidget
            The page. [Unit: ND] [Domain: Qt widget] The map fills it; panels float over it.

        Raises
        ------
        RuntimeError
            If Qt WebEngine cannot start, raised by PySide6.
        """
        page = QWidget(objectName="page")
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        self.tile_source = CachedTileSource(self.window)
        self.tile_source.cache_root = Path.home() / TILE_CACHE_DIR
        self.tile_source.network = QNetworkAccessManager(self.window)
        QWebEngineProfile.defaultProfile().installUrlSchemeHandler(TILE_SCHEME, self.tile_source)
        self.map_view = QWebEngineView()
        self.map_view.loadFinished.connect(self.on_map_loaded)
        self.map_view.setUrl(QUrl("lhtile://app/map_view.html"))
        grid.addWidget(self.map_view, 0, 0, 3, 3)
        grid.addWidget(self.build_hud(), 0, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.build_map_controls(), 0, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        grid.addWidget(self.build_nmea_panel(), 2, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        grid.setRowStretch(1, 1)
        grid.setColumnStretch(1, 1)
        return page

    def build_hud(self) -> QWidget:
        """
        Floating panel with fix type, accuracy, satellites, receivers and position.

        Returns
        -------
        QWidget
            The panel with its outer margin. [Unit: ND] [Domain: Qt widget] Values are rewritten every poll.

        Raises
        ------
        RuntimeError
            If Qt cannot create a widget, raised by PySide6.
        """
        hud = QFrame(objectName="hud")
        hud_layout = QGridLayout(hud)
        hud_layout.setContentsMargins(18, 14, 18, 14)
        hud_layout.setHorizontalSpacing(28)
        hud_layout.setVerticalSpacing(0)
        self.hud_values: list[QLabel] = []
        for col_idx, caption in enumerate(("Fix", "Est. accuracy (1 sigma)", "Satellites", "Receivers")):
            value_label = QLabel("-", objectName="hudValue")
            hud_layout.addWidget(value_label, 0, col_idx)
            hud_layout.addWidget(QLabel(caption, objectName="hudCaption"), 1, col_idx)
            self.hud_values.append(value_label)
        self.hud_position = QLabel("Waiting for a position", objectName="hudCaption")
        hud_layout.addWidget(self.hud_position, 2, 0, 1, 4)
        wrapper = QWidget()
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(16, 16, 0, 0)
        wrapper_layout.addWidget(hud)
        return wrapper

    def build_map_controls(self) -> QWidget:
        """
        Floating controls: Satellite / Map segmented switch, test-site picker, follow button.

        Returns
        -------
        QWidget
            The controls. [Unit: ND] [Domain: Qt widget] Stacked at the top right.

        Raises
        ------
        RuntimeError
            If Qt cannot create a widget, raised by PySide6.
        """
        controls = QWidget()
        controls_layout = QVBoxLayout(controls)
        controls_layout.setContentsMargins(0, 16, 16, 0)
        segment_row = QHBoxLayout()
        segment_row.setSpacing(0)
        self.layer_group = QButtonGroup(controls)
        for layer_name, label_text in (("satellite", "Satellite"), ("streets", "Map")):
            segment = QPushButton(label_text, objectName="segment", checkable=True)
            segment.setProperty("layer", layer_name)
            self.layer_group.addButton(segment)
            segment_row.addWidget(segment)
        self.layer_group.buttons()[0].setChecked(True)
        self.layer_group.buttonClicked.connect(self.on_layer_clicked)
        controls_layout.addLayout(segment_row)
        self.site_box = QComboBox()
        self.site_box.addItem("Go to test site...")
        self.site_box.addItems([str(site["name"]) for site in TEST_SITES])
        self.site_box.activated.connect(self.on_site_chosen)
        controls_layout.addWidget(self.site_box)
        follow_button = QPushButton("Follow Position")
        follow_button.clicked.connect(self.on_follow)
        controls_layout.addWidget(follow_button)
        return controls

    def build_nmea_panel(self) -> QWidget:
        """
        Floating legend and live fused NMEA output at the bottom right of the map.

        Returns
        -------
        QWidget
            The panel with its outer margin. [Unit: ND] [Domain: Qt widget] Shows the latest fused sentences.

        Raises
        ------
        RuntimeError
            If Qt cannot create a widget, raised by PySide6.
        """
        panel = QFrame(objectName="hud")
        panel.setFixedSize(500, 190)
        panel_layout = QVBoxLayout(panel)
        legend_text = "&nbsp;&nbsp;".join(f'<span style="color:{color_hex}">&#9679;</span> {name}'
                                          for name, color_hex in QUALITY_COLOR_HEX.items())
        panel_layout.addWidget(QLabel(f"<b>Fused NMEA output</b>&nbsp;&nbsp;&nbsp;{legend_text}",
                                      objectName="hudCaption"))
        self.nmea_view = QPlainTextEdit(objectName="console", readOnly=True)
        self.nmea_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        panel_layout.addWidget(self.nmea_view)
        wrapper = QWidget()
        wrapper_layout = QVBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 16, 30)
        wrapper_layout.addWidget(panel)
        return wrapper

    def build_health_page(self) -> QWidget:
        """
        Sensor Health page: overall status, a grouped list of receivers, and the board console.

        Returns
        -------
        QWidget
            The page. [Unit: ND] [Domain: Qt widget] Five receiver rows.

        Raises
        ------
        RuntimeError
            If Qt cannot create a widget, raised by PySide6.
        """
        page, page_layout = page_frame("Sensor Health", "Is every receiver on the board tracking and sending?")
        self.health_summary = QLabel("Not connected", objectName="rowTitle")
        page_layout.addSpacing(8)
        page_layout.addWidget(self.health_summary)
        page_layout.addWidget(QLabel("RECEIVERS, IMUS AND BOARD", objectName="sectionHeader"))
        group = QFrame(objectName="group")
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(0)
        self.health_rows: list[tuple[QLabel, QLabel, QLabel]] = []
        for receiver_name in ("GPS1", "GPS2", "GPS3", "GPS4", "GPS5", "IMU0", "IMU1", "Board"):
            dot_label = QLabel(chr(0x25CF))
            row, title_label, detail_label = grouped_row(receiver_name, "No data", dot_label)
            group_layout.addWidget(row)
            self.health_rows.append((dot_label, title_label, detail_label))
        page_layout.addWidget(group)
        page_layout.addWidget(QLabel("BOARD CONSOLE", objectName="sectionHeader"))
        self.console_view = QPlainTextEdit(objectName="console", readOnly=True)
        self.console_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        page_layout.addWidget(self.console_view, 1)
        return page

    def build_track_page(self) -> QWidget:
        """
        Track page: fused points of this session as a table.

        Returns
        -------
        QWidget
            The page. [Unit: ND] [Domain: Qt widget] Holds one table.

        Raises
        ------
        RuntimeError
            If Qt cannot create a widget, raised by PySide6.
        """
        page, page_layout = page_frame("Tracks", "Every session on the SD card or in a folder. Select any and export.")
        source_row = QHBoxLayout()
        self.library_label = QLabel("", objectName="rowDetail")
        choose_button = QPushButton("Choose SD Card or Folder...")
        choose_button.clicked.connect(self.on_choose_library)
        refresh_button = QPushButton("Refresh")
        refresh_button.clicked.connect(self.on_refresh_library)
        source_row.addWidget(self.library_label, 1)
        source_row.addWidget(refresh_button)
        source_row.addWidget(choose_button)
        page_layout.addSpacing(8)
        page_layout.addLayout(source_row)
        self.track_table = QTableWidget(0, 5, alternatingRowColors=True, showGrid=False)
        self.track_table.setHorizontalHeaderLabels(["Session", "Started", "Duration", "Size", "Files"])
        self.track_table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        self.track_table.verticalHeader().setVisible(False)
        self.track_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.track_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.track_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.track_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.track_table.itemSelectionChanged.connect(self.on_library_selection)
        page_layout.addWidget(self.track_table, 1)
        action_row = QHBoxLayout()
        self.selection_label = QLabel("No session selected", objectName="rowDetail")
        select_all_button = QPushButton("Select All")
        select_all_button.clicked.connect(self.track_table.selectAll)
        self.show_button = QPushButton("Show on Map", enabled=False)
        self.show_button.clicked.connect(self.on_show_session)
        self.export_button = QPushButton("Export Selected...", objectName="prominent", enabled=False)
        self.export_button.clicked.connect(self.on_export_sessions)
        action_row.addWidget(self.selection_label, 1)
        for button in (select_all_button, self.show_button, self.export_button):
            action_row.addWidget(button)
        page_layout.addLayout(action_row)
        self.library_root = self.session.capture_root
        self.library_entries: list[SessionEntry] = []
        self.on_refresh_library()
        return page

    def build_export_page(self) -> QWidget:
        """
        Export page as grouped settings rows: customer NMEA, lab raw capture, auto-upload.

        Returns
        -------
        QWidget
            The page. [Unit: ND] [Domain: Qt widget] Three groups.

        Raises
        ------
        RuntimeError
            If Qt cannot create a widget, raised by PySide6.
        """
        page, page_layout = page_frame("Export", "Hand the data to the customer or bring it back to the lab.")
        groups = (
            ("FOR THE CUSTOMER", "Fused NMEA", "One position stream, as if from one receiver: .nmea, .gpx and .csv.",
             "Export...", self.on_export_nmea, True),
            ("FOR AETHER", "Recorded sessions", "Raw receiver and IMU logs of any session on the SD card or this Mac.",
             "Choose in Tracks...", self.on_goto_tracks, True),
            ("SYNC", "Auto-upload", "Send each session to Google Drive or GitHub after sync. Not set up yet.",
             "Set Up...", self.on_goto_tracks, False),
        )
        for header_text, title_text, detail_text, button_text, slot, enabled in groups:
            page_layout.addWidget(QLabel(header_text, objectName="sectionHeader"))
            group = QFrame(objectName="group")
            group_layout = QVBoxLayout(group)
            group_layout.setContentsMargins(0, 0, 0, 0)
            button = QPushButton(button_text, enabled=enabled)
            button.clicked.connect(slot)
            group_layout.addWidget(grouped_row(title_text, detail_text, button)[0])
            page_layout.addWidget(group)
        page_layout.addStretch(1)
        return page

    def on_map_loaded(self, load_ok: bool) -> None:
        """
        Mark the map page ready and draw the test-site bookmarks.

        Parameters
        ----------
        load_ok : bool
            Whether the map page loaded. [Unit: ND] [Domain: Flag] [Range: N/A]

        Raises
        ------
        RuntimeError
            If the page lost its JavaScript context, raised by Qt WebEngine.
        """
        self.map_ready = load_ok
        self.map_view.page().runJavaScript(f"setSites({json.dumps(TEST_SITES)})")

    def on_page_changed(self, row_index: int) -> None:
        """
        Show the page picked in the sidebar.

        Parameters
        ----------
        row_index : int
            Sidebar row picked. [Unit: ND] [Domain: Scalar] [Range: 0, 3]

        Raises
        ------
        IndexError
            If row_index has no page; Qt ignores it.
        """
        self.pages.setCurrentIndex(row_index)

    def on_refresh_ports(self) -> None:
        """
        Fill the port picker with the serial ports present now, keeping the current choice.

        Raises
        ------
        RuntimeError
            If the port listing is malformed, raised by list_serial_ports.
        """
        chosen_port = self.port_box.currentText()
        self.port_box.clear()
        self.port_box.addItems(list_serial_ports())
        self.port_box.setCurrentText(chosen_port)

    def on_connect_toggle(self) -> None:
        """
        Open the chosen port, or disconnect when a source is open.

        Raises
        ------
        RuntimeError
            If closing the open source fails, raised by StudioSession.disconnect.
        """
        if self.session.byte_source is not None:
            self.session.disconnect()
            return
        try:
            self.session.open_serial(self.port_box.currentText(), BOARD_BAUD_BPS)
        except (ValueError, OSError) as open_error:
            QMessageBox.warning(self.window, "Could not connect", str(open_error))

    def on_open_replay(self) -> None:
        """
        Replay a recorded log as if the board were sending it.

        Raises
        ------
        ValueError
            If the chosen file vanished, raised by StudioSession.open_replay.
        """
        chosen_path, _ = QFileDialog.getOpenFileName(self.window, "Open a LIGHTHOUSE log", str(Path.home()),
                                                     "Logs (*.ubx *.txt *.nmea *.bin);;All files (*)")
        if chosen_path:
            self.session.open_replay(Path(chosen_path))

    def on_capture_toggle(self) -> None:
        """
        Start recording, or stop it and write the track files.

        Raises
        ------
        OSError
            If the capture folder cannot be created on disk.
        """
        try:
            self.session.stop_capture() if self.session.raw_capture is not None else self.session.start_capture()
        except (RuntimeError, ValueError) as capture_error:
            QMessageBox.warning(self.window, "Recording", str(capture_error))

    def on_layer_clicked(self, segment: QPushButton) -> None:
        """
        Switch the map between satellite imagery and the street map.

        Parameters
        ----------
        segment : QPushButton
            Segment clicked; its 'layer' property names the tile layer. [Unit: ND] [Domain: Qt widget]
            [Range: N/A]

        Raises
        ------
        RuntimeError
            If the page lost its JavaScript context, raised by Qt WebEngine.
        """
        self.map_view.page().runJavaScript(f"setLayer({json.dumps(segment.property('layer'))})")

    def on_site_chosen(self, item_index: int) -> None:
        """
        Fly the map to the chosen test site.

        Parameters
        ----------
        item_index : int
            Picker row; row 0 is the hint text. [Unit: ND] [Domain: Scalar] [Range: 0, 6]

        Raises
        ------
        IndexError
            If item_index has no site.
        """
        site = TEST_SITES[item_index - 1] if item_index > 0 else None
        if site is not None:
            self.map_view.page().runJavaScript(f"flyTo({site['lat']}, {site['lon']}, 16)")
        self.site_box.setCurrentIndex(0)

    def on_follow(self) -> None:
        """
        Keep the map centered on the latest fix.

        Raises
        ------
        RuntimeError
            If the page lost its JavaScript context, raised by Qt WebEngine.
        """
        self.map_view.page().runJavaScript("setFollow(true)")

    def on_export_nmea(self) -> None:
        """
        Write the fused track files into a chosen folder.

        Raises
        ------
        OSError
            If the chosen folder is not writable.
        """
        target_dir = QFileDialog.getExistingDirectory(self.window, "Export fused NMEA to", str(Path.home()))
        try:
            written_paths = self.session.write_track_files(Path(target_dir)) if target_dir else []
        except ValueError as export_error:
            QMessageBox.warning(self.window, "Nothing to export", str(export_error))
            return
        QMessageBox.information(self.window, "Exported", "\n".join(str(path) for path in written_paths))

    def on_goto_tracks(self) -> None:
        """
        Open the Tracks page, where sessions are chosen for export.

        Raises
        ------
        RuntimeError
            If the sidebar was deleted by Qt.
        """
        self.page_list.setCurrentRow(2)

    def on_choose_library(self) -> None:
        """
        Pick the SD card or a folder that holds session folders, then list it.

        Raises
        ------
        OSError
            If the chosen volume cannot be read.
        """
        chosen_dir = QFileDialog.getExistingDirectory(self.window, "Choose the SD card or a session folder",
                                                      "/Volumes")
        if chosen_dir:
            self.library_root = Path(chosen_dir)
            self.on_refresh_library()

    def on_refresh_library(self) -> None:
        """
        List the sessions under the current library folder into the table.

        Raises
        ------
        OSError
            If the volume disappears while it is read.
        """
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.library_entries = list_sessions(self.library_root) if self.library_root.is_dir() else []
        QApplication.restoreOverrideCursor()
        rows = session_table_text(self.library_entries)
        self.track_table.setRowCount(len(rows))
        for row_idx, cells in enumerate(rows):
            for col_idx, cell_text in enumerate(cells):
                self.track_table.setItem(row_idx, col_idx, QTableWidgetItem(cell_text))
        self.library_label.setText(f"{len(rows)} sessions in {self.library_root.name}")
        self.library_label.setToolTip(str(self.library_root))

    def chosen_entries(self) -> list[SessionEntry]:
        """
        Sessions whose rows are selected in the table.

        Returns
        -------
        list[SessionEntry]
            Selected sessions in table order. [Unit: ND] [Domain: sequence] May be empty.

        Raises
        ------
        IndexError
            If the table and the library list fell out of step.
        """
        selected_rows = sorted(index.row() for index in self.track_table.selectionModel().selectedRows())
        return [self.library_entries[row_idx] for row_idx in selected_rows]

    def on_library_selection(self) -> None:
        """
        Show how much is selected and enable the actions that apply.

        Raises
        ------
        IndexError
            If the table and the library list fell out of step.
        """
        chosen = self.chosen_entries()
        self.selection_label.setText(self.session_summary_text(chosen))
        self.export_button.setEnabled(bool(chosen))
        self.show_button.setEnabled(len(chosen) == 1 and chosen[0].replay_path is not None)

    def session_summary_text(self, chosen: list[SessionEntry]) -> str:
        """
        One line that names the count of the selected sessions.

        Parameters
        ----------
        chosen : list[SessionEntry]
            Selected sessions. [Unit: ND] [Domain: sequence] [Range: N/A]

        Returns
        -------
        str
            Summary line. [Unit: ND] [Domain: text] Never empty.

        Raises
        ------
        TypeError
            If chosen is not a sequence.
        """
        return f"{len(chosen)} of {len(self.library_entries)} sessions selected" if chosen else "No session selected"

    def on_show_session(self) -> None:
        """
        Replay the selected session on the map.

        Raises
        ------
        ValueError
            If the session log vanished, raised by StudioSession.open_replay.
        """
        chosen = self.chosen_entries()
        if len(chosen) == 1 and chosen[0].replay_path is not None:
            self.session.open_replay(chosen[0].replay_path)
            self.page_list.setCurrentRow(0)

    def on_export_sessions(self) -> None:
        """
        Copy every selected session into a chosen folder.

        Raises
        ------
        OSError
            If the chosen folder is not writable or runs out of space.
        """
        target_dir = QFileDialog.getExistingDirectory(self.window, "Export selected sessions to", str(Path.home()))
        if not target_dir:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        copied = copy_sessions(self.chosen_entries(), Path(target_dir))
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self.window, "Exported", f"{len(copied)} sessions copied to {target_dir}")

    def on_poll(self) -> None:
        """
        Read the source once and show the new state.

        Raises
        ------
        ValueError
            If the session rejects its own state, raised by StudioSession.poll.
        """
        try:
            snapshot = self.session.poll()
        except (RuntimeError, OSError) as poll_error:
            self.session.disconnect()
            QMessageBox.warning(self.window, "Connection lost", str(poll_error))
            return
        self.latest_snapshot = snapshot

    def on_display(self) -> None:
        """
        Show the latest snapshot once a second, and only on the page that is in view.

        Raises
        ------
        RuntimeError
            If a widget was deleted by Qt before the snapshot arrived.
        """
        snapshot = self.latest_snapshot
        if snapshot is None:
            return
        self.show_toolbar(snapshot)
        if self.pages.currentIndex() == 0:
            self.show_map(snapshot)
        if self.pages.currentIndex() == 1:
            self.show_lists(snapshot)

    def show_toolbar(self, snapshot: SessionSnapshot) -> None:
        """
        Toolbar buttons, status pills and the sidebar device line for one snapshot.

        Parameters
        ----------
        snapshot : SessionSnapshot
            Display state from the session. [Unit: ND] [Domain: SessionSnapshot] [Range: N/A]

        Raises
        ------
        RuntimeError
            If a widget was deleted by Qt before the snapshot arrived.
        """
        connected = bool(snapshot.source_label)
        self.connect_button.setText("Disconnect" if connected else "Connect")
        self.connect_button.setObjectName("plain" if connected else "prominent")
        self.connect_button.style().polish(self.connect_button)
        self.record_button.setEnabled(connected)
        self.record_button.setText(f"Stop  {snapshot.capture_elapsed_text}" if snapshot.capturing else "Record")
        dot_hex = QUALITY_COLOR_HEX.get(snapshot.fix_quality_text, "#8E8E93")
        pill_texts = (f'<span style="color:{dot_hex}">&#9679;</span> '
                      f'{snapshot.fix_quality_text if connected else "No fix"}',
                      f"{snapshot.reporting_count_nd} of 5 receivers",
                      "Recording" if snapshot.capturing else "Not recording")
        for pill, pill_text in zip(self.status_pills, pill_texts):
            pill.setText(pill_text)
        self.sidebar_device.setText(f"Connected to {snapshot.source_label}" if connected else "No device")
        self.sidebar_device.setToolTip(snapshot.source_label)

    def show_map(self, snapshot: SessionSnapshot) -> None:
        """
        Floating fix panel, fused NMEA, new track points and the accuracy circle for one snapshot.

        Parameters
        ----------
        snapshot : SessionSnapshot
            Display state from the session. [Unit: ND] [Domain: SessionSnapshot] [Range: N/A]

        Raises
        ------
        RuntimeError
            If the page lost its JavaScript context, raised by Qt WebEngine.
        """
        fix = snapshot.fused_fix
        if fix is None or not self.map_ready:
            self.reset_map_when_cleared(fix is None)
            return
        hud_texts = (snapshot.fix_quality_text, f"{fix.sigma_m:.3f} m", str(fix.sat_count_nd),
                     str(fix.receivers_used_nd))
        for value_label, value_text in zip(self.hud_values, hud_texts):
            value_label.setText(value_text)
        self.hud_position.setText(f"{fix.lat_deg:.8f}, {fix.lon_deg:.8f}   height {fix.height_msl_m:.2f} m MSL")
        new_points = self.session.track_points_since(self.drawn_points)
        self.drawn_points = len(self.session.track_llh)
        self.map_view.page().runJavaScript(
            f"addPoints({json.dumps(new_points)}); setFix({fix.lat_deg}, {fix.lon_deg}, {fix.sigma_m}, "
            f"{fix.quality_nd}, {json.dumps(not self.had_fix)});")
        self.had_fix = True
        nmea_text = "\n".join(snapshot.nmea_lines)
        if nmea_text != self.nmea_view.toPlainText():
            self.nmea_view.setPlainText(nmea_text)
            self.nmea_view.verticalScrollBar().setValue(self.nmea_view.verticalScrollBar().maximum())

    def reset_map_when_cleared(self, cleared: bool) -> None:
        """
        Clear the drawn track and fix marker after a disconnect.

        Parameters
        ----------
        cleared : bool
            Whether the session holds no fix. [Unit: ND] [Domain: Flag] [Range: N/A]

        Raises
        ------
        RuntimeError
            If the page lost its JavaScript context, raised by Qt WebEngine.
        """
        if not (cleared and self.had_fix):
            return
        self.had_fix = False
        self.drawn_points = 0
        self.map_view.page().runJavaScript("clearTrack(); clearFix();")
        for value_label in self.hud_values:
            value_label.setText("-")

    def show_lists(self, snapshot: SessionSnapshot) -> None:
        """
        Receiver rows, console and track table for one snapshot.

        Parameters
        ----------
        snapshot : SessionSnapshot
            Display state from the session. [Unit: ND] [Domain: SessionSnapshot] [Range: N/A]

        Raises
        ------
        RuntimeError
            If a widget was deleted by Qt before the snapshot arrived.
        """
        shown_rows = snapshot.receiver_rows + snapshot.device_rows
        for (dot_label, title_label, detail_label), row in zip(self.health_rows, shown_rows):
            dot_label.setStyleSheet(f"color: {'#34C759' if row.reporting else '#C7C7CC'}; font-size: 16px;")
            title_label.setText(row.name_text)
            detail_label.setText(row.detail_text)
        self.health_summary.setText(
            f"{snapshot.reporting_count_nd} of 5 receivers reporting from {snapshot.source_label}"
            if snapshot.source_label else "Not connected. Plug in the board and press Connect.")
        self.console_view.setPlainText("\n".join(snapshot.console_lines))


if __name__ == "__main__":
    register_tile_scheme()
    studio_app = QApplication(sys.argv)
    studio_app.setApplicationName("LIGHTHOUSE Studio")
    studio_shell = StudioShell()
    studio_shell.window.show()
    sys.exit(studio_app.exec())
