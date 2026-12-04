"""
Unit tests of core.nmea_checksum against a sentence recorded by the Postcard receiver.

Module Metadata
---------------
Layer          : tests
Domain / Units : ASCII text
Timing         : offline
Depends On     : core.nmea_checksum, frame_builders, pytest
"""

import pytest
from frame_builders import message_follows_standard

from core.nmea_checksum import MAX_SENTENCE_LEN_CHARS, nmea_sentence_is_valid, nmea_xor_checksum

# [UNIT: ND] [REF: LIGHTHOUSE 07212026 Postcard log SFE_Postcard_260722_014323.txt, line 7]
RECORDED_GGA = "$GNGGA,014323.500,4739.11997925,N,12219.58108541,W,2,18,0.37,3.901,M,-20.838,M,,*46"


def test_nmea_xor_checksum_matches_recorded_sentence():
    """
    The body of the recorded GGA sentence gives its recorded checksum, 46.

    Raises
    ------
    AssertionError
        If the computed checksum is not 46.
    """
    assert nmea_xor_checksum(RECORDED_GGA[1:].split("*")[0]) == "46"


def test_nmea_xor_checksum_rejects_non_ascii_body():
    """
    A body holding e-acute raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        nmea_xor_checksum("GNGGA," + chr(233))
    assert message_follows_standard(caught.value)


def test_nmea_xor_checksum_rejects_body_over_length_limit():
    """
    A body one character over MAX_SENTENCE_LEN_CHARS raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        nmea_xor_checksum("G" * (MAX_SENTENCE_LEN_CHARS + 1))
    assert message_follows_standard(caught.value)


def test_nmea_sentence_is_valid_accepts_recorded_line_with_crlf():
    """
    The recorded sentence is valid, with or without its line ending.

    Raises
    ------
    AssertionError
        If the recorded sentence is rejected.
    """
    assert nmea_sentence_is_valid(RECORDED_GGA)
    assert nmea_sentence_is_valid(RECORDED_GGA + "\r\n")


def test_nmea_sentence_is_valid_rejects_each_defect_alone():
    """
    One changed digit, a missing dollar sign, and a missing star each make the sentence invalid on their own.

    Raises
    ------
    AssertionError
        If a sentence with exactly one of the three defects is accepted.
    """
    assert not nmea_sentence_is_valid(RECORDED_GGA.replace("4739", "4738"))
    assert not nmea_sentence_is_valid(RECORDED_GGA[1:])
    assert not nmea_sentence_is_valid(RECORDED_GGA.replace("*", ","))


def test_nmea_sentence_is_valid_rejects_two_joined_lines():
    """
    Text that holds a line break inside it raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        nmea_sentence_is_valid("$GNGGA\n$GNRMC*00")
    assert message_follows_standard(caught.value)


def test_nmea_sentence_is_valid_rejects_line_over_twice_the_limit():
    """
    A 300-character line raises ValueError.

    Raises
    ------
    AssertionError
        If no error is raised or its message lacks the three sentences.
    """
    with pytest.raises(ValueError) as caught:
        nmea_sentence_is_valid("$" + "x" * 300)
    assert message_follows_standard(caught.value)
