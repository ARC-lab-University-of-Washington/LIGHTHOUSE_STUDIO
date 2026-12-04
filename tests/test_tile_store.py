"""
Unit tests of runtime.tile_store: tile addresses, the cache file, and the image type.

Module Metadata
---------------
Layer          : tests
Domain / Units : slippy-map tile indices, file paths, bytes
Timing         : offline
Depends On     : runtime.tile_store, frame_builders, pytest
"""

import pytest
from frame_builders import message_follows_standard

from runtime.tile_store import MAX_TILE_BYTES, local_answer_of, store_tile, tile_mime_type, tile_request_of


def test_tile_request_of_swaps_row_and_column_for_esri(tmp_path):
    """
    A satellite tile at zoom 16, column 4067, row 28935 maps to a z/x/y cache file and Esri's z/y/x address.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the cache path or the server address is wrong.
    """
    request = tile_request_of("satellite", "/16/4067/28935", tmp_path)
    assert request.cache_path == tmp_path / "satellite" / "16" / "4067" / "28935.tile"
    assert request.remote_url.endswith("/World_Imagery/MapServer/tile/16/28935/4067")


def test_tile_request_of_keeps_xyz_order_for_openstreetmap(tmp_path):
    """
    A street tile at 3/1/2 maps to OpenStreetMap's /3/1/2.png.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the street address is wrong.
    """
    assert tile_request_of("streets", "/3/1/2", tmp_path).remote_url == "https://tile.openstreetmap.org/3/1/2.png"


def test_tile_request_of_rejects_unknown_layer(tmp_path):
    """
    A layer named 'terrain' raises ValueError.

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
        tile_request_of("terrain", "/1/0/0", tmp_path)
    assert message_follows_standard(caught.value)


def test_tile_request_of_rejects_path_that_is_not_three_integers(tmp_path):
    """
    A two-part path, and a path with a letter in it, each raise ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    for tile_path in ("/1/0", "/1/a/0"):
        with pytest.raises(ValueError) as caught:
            tile_request_of("streets", tile_path, tmp_path)
        assert message_follows_standard(caught.value)


def test_tile_request_of_rejects_index_outside_zoom_level(tmp_path):
    """
    Column 4 or row 4 at zoom 2, and zoom 20 past the imagery, each raise ValueError.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    for tile_path in ("/2/4/0", "/2/0/4", "/20/0/0"):
        with pytest.raises(ValueError) as caught:
            tile_request_of("streets", tile_path, tmp_path)
        assert message_follows_standard(caught.value)


def test_store_tile_writes_whole_file_and_names_png(tmp_path):
    """
    Storing PNG bytes creates the cache folders, writes the file whole and returns image/png.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the file differs, a .part file is left behind, or the type is wrong.
    """
    request = tile_request_of("streets", "/3/1/2", tmp_path)
    assert store_tile(request.cache_path, b"\x89PNG rest") == "image/png"
    assert request.cache_path.read_bytes() == b"\x89PNG rest"
    assert not request.cache_path.with_suffix(".part").exists()


def test_store_tile_rejects_empty_download(tmp_path):
    """
    Storing zero bytes raises ValueError.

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
        store_tile(tmp_path / "0.tile", b"")
    assert message_follows_standard(caught.value)


def test_store_tile_rejects_download_over_size_limit(tmp_path):
    """
    Storing one byte more than MAX_TILE_BYTES raises ValueError.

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
        store_tile(tmp_path / "0.tile", bytes(MAX_TILE_BYTES + 1))
    assert message_follows_standard(caught.value)


def test_tile_mime_type_tells_png_from_jpeg():
    """
    Bytes that start with the PNG signature are image/png; anything else is image/jpeg.

    Raises
    ------
    AssertionError
        If the image type is wrong.
    """
    assert tile_mime_type(b"\x89PNG rest") == "image/png"
    assert tile_mime_type(b"\xff\xd8 jpeg") == "image/jpeg"


def test_tile_mime_type_rejects_empty_bytes():
    """
    Typing zero bytes raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        tile_mime_type(b"")
    assert message_follows_standard(caught.value)


def test_tile_mime_type_rejects_bytes_over_size_limit():
    """
    Typing one byte more than MAX_TILE_BYTES raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        tile_mime_type(bytes(MAX_TILE_BYTES + 1))
    assert message_follows_standard(caught.value)


def test_local_answer_of_serves_page_file_and_cached_tile(tmp_path):
    """
    The map page's own file and a tile already in the cache are answered from disk with their types.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the page file or the cached tile is not returned, or its type is wrong.
    """
    (tmp_path / "map_view.html").write_text("<html></html>")
    store_tile(tile_request_of("streets", "/3/1/2", tmp_path).cache_path, b"\x89PNG rest")
    assert local_answer_of("app", "/map_view.html", tmp_path, tmp_path) == (b"<html></html>", "text/html")
    assert local_answer_of("streets", "/3/1/2", tmp_path, tmp_path) == (b"\x89PNG rest", "image/png")


def test_local_answer_of_gives_none_for_tile_not_cached(tmp_path):
    """
    A well-formed tile request with nothing in the cache needs a download.

    Parameters
    ----------
    tmp_path : Path
        Empty folder made by pytest for this test. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If content is returned for a tile that was never stored.
    """
    assert local_answer_of("satellite", "/3/1/2", tmp_path, tmp_path) is None


def test_local_answer_of_rejects_missing_page_folder(tmp_path):
    """
    A page folder that does not exist raises ValueError.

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
        local_answer_of("app", "/map_view.html", tmp_path, tmp_path / "absent")
    assert message_follows_standard(caught.value)


def test_local_answer_of_rejects_file_outside_the_map_page(tmp_path):
    """
    Asking the page host for a file that is not part of the map page raises ValueError.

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
        local_answer_of("app", "/../pyproject.toml", tmp_path, tmp_path)
    assert message_follows_standard(caught.value)


def test_local_answer_of_rejects_malformed_tile_request(tmp_path):
    """
    A tile request for an unknown layer raises ValueError.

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
        local_answer_of("terrain", "/1/0/0", tmp_path, tmp_path)
    assert message_follows_standard(caught.value)
