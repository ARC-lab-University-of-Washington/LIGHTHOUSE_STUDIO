"""
Unit tests of core.nmea_checksum against sentences recorded by the Postcard receiver.

Module Metadata
---------------
Layer          : tests
Domain / Units : ASCII text
Timing         : offline
Depends On     : core.nmea_checksum, pytest
"""

import re

import pytest

from core.nmea_checksum import nmea_sentence_is_valid, nmea_xor_checksum

# [UNIT: ND] [REF: LAB-CODE-001, Section 10.4, three-sentence message pattern]
MESSAGE_PATTERN = r"^\[[A-Za-z0-9_.]+\]: .+This occurred because .+To resolve this, .+$"
# [UNIT: ND] [REF: LIGHTHOUSE 07212026 Postcard log SFE_Postcard_260722_014323.txt, line 7]
RECORDED_GGA = "$GNGGA,014323.500,4739.11997925,N,12219.58108541,W,2,18,0.37,3.901,M,-20.838,M,,*46"


def test_nmea_xor_checksum_matches_recorded_sentence():
    """
    Behavior under test: nmea xor checksum matches recorded sentence.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    assert nmea_xor_checksum(RECORDED_GGA[1:].split("*")[0]) == "46"


def test_nmea_xor_checksum_rejects_non_ascii():
    """
    Behavior under test: nmea xor checksum rejects non ascii.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        nmea_xor_checksum("GNGGA," + chr(233))
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_nmea_xor_checksum_rejects_joined_lines():
    """
    Behavior under test: nmea xor checksum rejects joined lines.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        nmea_xor_checksum("G" * 200)
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_nmea_sentence_is_valid_accepts_recorded_and_rejects_altered():
    """
    Behavior under test: nmea sentence is valid accepts recorded and rejects altered.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    assert nmea_sentence_is_valid(RECORDED_GGA + "\r\n")
    assert not nmea_sentence_is_valid(RECORDED_GGA.replace("4739", "4738"))


def test_nmea_sentence_is_valid_flips_each_shape_condition():
    """
    Behavior under test: nmea sentence is valid flips each shape condition.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    assert not nmea_sentence_is_valid(RECORDED_GGA[1:])
    assert not nmea_sentence_is_valid(RECORDED_GGA.replace("*", ","))


def test_nmea_sentence_is_valid_rejects_inner_line_break():
    """
    Behavior under test: nmea sentence is valid rejects inner line break.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        nmea_sentence_is_valid("$GNGGA\n$GNRMC*00")
    assert re.match(MESSAGE_PATTERN, str(caught.value))


def test_nmea_sentence_is_valid_rejects_binary_line():
    """
    Behavior under test: nmea sentence is valid rejects binary line.

    Raises
    ------
    AssertionError
        If the behavior differs from the contract of the module under test.
    """
    with pytest.raises(ValueError) as caught:
        nmea_sentence_is_valid("$" + "x" * 300)
    assert re.match(MESSAGE_PATTERN, str(caught.value))
