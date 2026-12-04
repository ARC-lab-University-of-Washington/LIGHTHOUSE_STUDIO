"""
Unit tests of runtime.tile_store.

Module Metadata
---------------
Layer          : tests
Domain / Units : slippy-map tile indices, file paths, bytes
Timing         : offline
Depends On     : runtime.tile_store, pytest
"""

import re

import pytest

from runtime.tile_store import store_tile, tile_mime_type, tile_request_of

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.4, three-sentence message pattern]
MESSAGE_PATTERN = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+$"


def test_tile_request_of_builds_cache_path_and_address(tmp_path):
    """
    Behavior under test: tile request of builds cache path and address.

    Parameters
    ----------
    tmp_path : Path
        Fresh folder from pytest. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    satellite = tile_request_of("satellite", "/16/4067/28935", tmp_path)
    assert satellite.cache_path == tmp_path / "satellite" / "16" / "4067" / "28935.tile"
    assert satellite.remote_url.endswith("/tile/16/28935/4067")
    assert tile_request_of("streets", "/3/1/2", tmp_path).remote_url.endswith("/3/1/2.png")


def test_tile_request_of_rejects_bad_requests(tmp_path):
    """
    Behavior under test: tile request of rejects bad requests.

    Parameters
    ----------
    tmp_path : Path
        Fresh folder from pytest. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    for layer_name, tile_path in (("terrain", "/1/0/0"), ("streets", "/1/0"), ("streets", "/1/a/0"),
                                  ("streets", "/2/4/0"), ("streets", "/2/0/4"), ("streets", "/20/0/0")):
        with pytest.raises(ValueError) as caught:
            tile_request_of(layer_name, tile_path, tmp_path)
        assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_store_tile_writes_file_and_names_type(tmp_path):
    """
    Behavior under test: store tile writes file and names type.

    Parameters
    ----------
    tmp_path : Path
        Fresh folder from pytest. [Unit: ND] [Domain: folder path] [Range: N/A]

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    request = tile_request_of("streets", "/3/1/2", tmp_path)
    assert store_tile(request.cache_path, b"\x89PNG rest") == "image/png"
    assert request.cache_path.read_bytes() == b"\x89PNG rest"
    assert not request.cache_path.with_suffix(".part").exists()
    assert tile_mime_type(b"\xff\xd8 jpeg") == "image/jpeg"
    for bad_bytes in (b"", bytes(5000000)):
        with pytest.raises(ValueError) as caught:
            store_tile(request.cache_path, bad_bytes)
        assert re.match(MESSAGE_PATTERN, str(caught.value))
        with pytest.raises(ValueError) as caught:
            tile_mime_type(bad_bytes)
        assert re.match(MESSAGE_PATTERN, str(caught.value))
