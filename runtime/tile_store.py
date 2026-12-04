"""
Map tile addressing and the on-disk tile cache that lets the map work without an internet connection.

Module Metadata
---------------
Layer          : runtime
Domain / Units : Web Mercator slippy-map tile indices (zoom, column, row); file paths; bytes
Timing         : on request, once per map tile shown
Depends On     : standard library only
"""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

# [UNIT: ND] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, tile servers by layer name, {z} {x} {y} placeholders]
TILE_URL_BY_LAYER: Final[dict[str, str]] = {
    "satellite": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    "streets": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
}

# [UNIT: ND] [REF: app/map_view.html, files of the map page served under the host "app", with their MIME types]
MAP_PAGE_FILES: Final[dict[str, str]] = {
    "/map_view.html": "text/html", "/leaflet/leaflet.js": "text/javascript", "/leaflet/leaflet.css": "text/css",
}

# [UNIT: ND] [REF: app/map_view.html, host name under which the map page's own files are requested]
MAP_PAGE_HOST: Final[str] = "app"

# [UNIT: ND] [REF: OpenStreetMap Wiki, Slippy map tilenames, 2024, deepest zoom the tile servers hold]
MAX_NATIVE_ZOOM_ND: Final[int] = 19

# [UNIT: bytes] [REF: ISO/IEC 15948:2004 (PNG), Sec. 5.2, file signature]
PNG_SIGNATURE_BYTES: Final[bytes] = b"\x89PNG"

# [UNIT: bytes] [REF: Lab notebook GN-2026-11-14, largest satellite tile seen is under 100 kB; 4 MB is the ceiling]
MAX_TILE_BYTES: Final[int] = 4194304

# [UNIT: ND] [REF: LAB-SPEC-001-lighthouse-stream, Sec. 7, tile cache folder under the user home]
TILE_CACHE_DIR: Final[str] = "LIGHTHOUSE Studio/MapCache"


@dataclass(frozen=True)
class TileRequest:
    """
    Where one map tile lives on disk and on the network.

    Parameters
    ----------
    cache_path : Path
        File of the tile in the cache. [Unit: ND] [Domain: file path] [Range: N/A]
    remote_url : str
        Address of the tile on its server. [Unit: ND] [Domain: URL] [Range: N/A]
    """

    cache_path: Path
    remote_url: str


def tile_request_of(layer_name: str, tile_path: str, cache_root: Path) -> TileRequest:
    """
    TileRequest for a layer and a '/zoom/column/row' path, as the map page asks for it.

    Parameters
    ----------
    layer_name : str
        'satellite' or 'streets'. [Unit: ND] [Domain: text] [Range: N/A]
    tile_path : str
        '/z/x/y' with integer parts. [Unit: ND] [Domain: slippy-map tile index] [Range: N/A]
    cache_root : Path
        Folder of the tile cache. [Unit: ND] [Domain: folder path] [Range: N/A]

    Returns
    -------
    TileRequest
        Cache file and server address. [Unit: ND] [Domain: TileRequest] The cache file lies under cache_root.

    Raises
    ------
    ValueError
        If the layer is unknown, the path is not three integers, or an index lies outside its zoom level.

    Notes
    -----
    Pre-conditions: none.
    Post-conditions: no file is touched.
    Complexity: O(1).
    References: OpenStreetMap Wiki, Slippy map tilenames, 2024.
    """
    if layer_name not in TILE_URL_BY_LAYER:
        raise ValueError(
            f"[tile_store.tile_request_of]: Layer {layer_name!r} is not one of {sorted(TILE_URL_BY_LAYER)}. "
            "This occurred because the map page asked for a layer the app does not know. "
            "To resolve this, use a layer name from TILE_URL_BY_LAYER in the map page."
        )
    parts = tile_path.strip("/").split("/")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        raise ValueError(
            f"[tile_store.tile_request_of]: Tile path {tile_path!r} is not '/zoom/column/row'. "
            "This occurred because the map page built a tile address in another form. "
            "To resolve this, request tiles as '/{z}/{x}/{y}'."
        )
    # [SPEC-REF]: OpenStreetMap Wiki, Slippy map tilenames, 2024, tile indices run from 0 to 2^zoom - 1.
    # [DOMAIN]: Web Mercator tile pyramid; integer zoom, column and row.
    zoom, column, row = (int(part) for part in parts)
    tiles_per_side = 2 ** min(zoom, MAX_NATIVE_ZOOM_ND)
    if zoom > MAX_NATIVE_ZOOM_ND or max(column, row) >= tiles_per_side:
        raise ValueError(
            f"[tile_store.tile_request_of]: Tile {zoom}/{column}/{row} lies outside zoom limit "
            f"MAX_NATIVE_ZOOM_ND={MAX_NATIVE_ZOOM_ND} or its {tiles_per_side} tiles per side. "
            "This occurred because the map zoomed past the imagery. "
            "To resolve this, cap the map layer at MAX_NATIVE_ZOOM_ND."
        )
    return TileRequest(
        cache_path=cache_root / layer_name / str(zoom) / str(column) / f"{row}.tile",
        remote_url=TILE_URL_BY_LAYER[layer_name].format(z=zoom, x=column, y=row),
    )


def store_tile(cache_path: Path, tile_bytes: bytes) -> str:
    """
    Save one downloaded tile into the cache and name its image type.

    Parameters
    ----------
    cache_path : Path
        Cache file from tile_request_of. [Unit: ND] [Domain: file path] [Range: N/A]
    tile_bytes : bytes
        Image bytes as downloaded. [Unit: bytes] [Domain: PNG or JPEG image] [Range: N/A]

    Returns
    -------
    str
        'image/png' or 'image/jpeg'. [Unit: ND] [Domain: MIME type]

    Raises
    ------
    ValueError
        If tile_bytes is empty or longer than MAX_TILE_BYTES.

    Notes
    -----
    Pre-conditions: the folder of the cache is writable.
    Post-conditions: the file is complete or absent, never half written.
    Complexity: O(n) in tile size.
    References: ISO/IEC 15948:2004 (PNG), Sec. 5.2.
    """
    if not tile_bytes:
        raise ValueError(
            f"[tile_store.store_tile]: No bytes were given for {cache_path.name}. "
            "This occurred because the download failed or the computer is offline. "
            "To resolve this, store a tile only after a download that returned data."
        )
    if len(tile_bytes) > MAX_TILE_BYTES:
        raise ValueError(
            f"[tile_store.store_tile]: Tile size {len(tile_bytes)} exceeds MAX_TILE_BYTES={MAX_TILE_BYTES}. "
            "This occurred because the server returned something other than a map tile. "
            "To resolve this, check the tile address in TILE_URL_BY_LAYER."
        )
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    partial_path = cache_path.with_suffix(".part")
    partial_path.write_bytes(tile_bytes)
    os.replace(partial_path, cache_path)
    return tile_mime_type(tile_bytes)


def tile_mime_type(tile_bytes: bytes) -> str:
    """
    Image type of a tile from its first bytes.

    Parameters
    ----------
    tile_bytes : bytes
        Image bytes. [Unit: bytes] [Domain: PNG or JPEG image] [Range: N/A]

    Returns
    -------
    str
        'image/png' or 'image/jpeg'. [Unit: ND] [Domain: MIME type]

    Raises
    ------
    ValueError
        If tile_bytes is empty or longer than MAX_TILE_BYTES.

    Notes
    -----
    Pre-conditions: none.
    Post-conditions: none.
    Complexity: O(1).
    References: ISO/IEC 15948:2004 (PNG), Sec. 5.2.
    """
    if not tile_bytes:
        raise ValueError(
            "[tile_store.tile_mime_type]: No bytes were given. "
            "This occurred because an empty cache file was read. "
            "To resolve this, delete the empty file from the map cache."
        )
    if len(tile_bytes) > MAX_TILE_BYTES:
        raise ValueError(
            f"[tile_store.tile_mime_type]: Tile size {len(tile_bytes)} exceeds MAX_TILE_BYTES={MAX_TILE_BYTES}. "
            "This occurred because a file in the map cache is not a map tile. "
            "To resolve this, delete that file from the map cache."
        )
    return "image/png" if tile_bytes.startswith(PNG_SIGNATURE_BYTES) else "image/jpeg"


def local_answer_of(host_name: str, url_path: str, cache_root: Path, page_dir: Path) -> tuple[bytes, str] | None:
    """
    Content and MIME type for a map-page request that can be answered from disk, or None when it needs a download.

    Parameters
    ----------
    host_name : str
        Host of the request: 'app' for the page's own files, otherwise a tile layer name. [Unit: ND]
        [Domain: text] [Range: N/A]
    url_path : str
        Path of the request. [Unit: ND] [Domain: URL path] [Range: N/A]
    cache_root : Path
        Folder of the tile cache. [Unit: ND] [Domain: folder path] [Range: N/A]
    page_dir : Path
        Folder that holds map_view.html and leaflet/. [Unit: ND] [Domain: folder path] [Range: N/A]

    Returns
    -------
    tuple[bytes, str] | None
        (content, MIME type) for a page file or a cached tile; None for a tile not yet cached.
        [Unit: bytes, ND] [Domain: file content]

    Raises
    ------
    ValueError
        If page_dir is not a folder, if the host is 'app' and the path is not a file of the map page, or if a
        tile request is malformed.

    Notes
    -----
    Pre-conditions: none.
    Post-conditions: only the files named in MAP_PAGE_FILES are ever read from page_dir.
    Complexity: O(n) in file size.
    References: LAB-SPEC-001-lighthouse-stream, Sec. 7.
    """
    if not page_dir.is_dir():
        raise ValueError(
            f"[tile_store.local_answer_of]: {page_dir} is not a folder. "
            "This occurred because the app was started without its map page files. "
            "To resolve this, keep map_view.html and leaflet/ beside the app."
        )
    if host_name == MAP_PAGE_HOST and url_path not in MAP_PAGE_FILES:
        raise ValueError(
            f"[tile_store.local_answer_of]: {url_path!r} is not a file of the map page. "
            "This occurred because the map page asked for a file the app does not serve. "
            "To resolve this, add the file to MAP_PAGE_FILES."
        )
    answer: tuple[bytes, str] | None = None
    if host_name == MAP_PAGE_HOST:
        answer = ((page_dir / url_path.lstrip("/")).read_bytes(), MAP_PAGE_FILES[url_path])
    else:
        cache_path = tile_request_of(host_name, url_path, cache_root).cache_path
        if cache_path.is_file():
            cached_bytes = cache_path.read_bytes()
            answer = (cached_bytes, tile_mime_type(cached_bytes))
    return answer
