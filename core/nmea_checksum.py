"""
XOR checksum of NMEA 0183 sentences, for verifying input lines and closing output lines.

Module Metadata
---------------
Layer          : core
Domain / Units : ASCII text; checksum as two upper-case hexadecimal digits
Timing         : periodic real-time, once per sentence (about 10 sentences per second)
Depends On     : standard library only
"""

from typing import Final

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 5.2.1, sentence start delimiter]
SENTENCE_START_CHAR: Final[str] = "$"

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 5.2.1, checksum delimiter]
CHECKSUM_DELIM_CHAR: Final[str] = "*"

# [UNIT: chars] [REF: Lab notebook GN-2026-11-14, LIGHTHOUSE 07212026 Postcard, high-precision GGA is 90 chars]
MAX_SENTENCE_LEN_CHARS: Final[int] = 120

# [UNIT: ND] [REF: NMEA 0183 Standard v4.11, 2018, Sec. 5.2.1, two hex digits]
CHECKSUM_HEX_FORMAT: Final[str] = "{:02X}"


def nmea_xor_checksum(sentence_body: str) -> str:
    """
    Two-digit hexadecimal XOR of every character between the start delimiter and the checksum delimiter.

    Parameters
    ----------
    sentence_body : str
        Sentence text without the leading '$' and without '*hh'. [Unit: ND] [Domain: ASCII text] [Range: N/A]

    Returns
    -------
    str
        Checksum as two upper-case hexadecimal digits. [Unit: ND] [Domain: hex text] Always two characters.

    Raises
    ------
    ValueError
        If sentence_body holds a non-ASCII character or is longer than MAX_SENTENCE_LEN_CHARS.

    Notes
    -----
    Pre-conditions: delimiters are already stripped.
    Post-conditions: result has length 2.
    Complexity: O(n) time, O(1) auxiliary space.
    References: NMEA 0183 Standard v4.11, 2018, Sec. 5.2.1.
    """
    if not sentence_body.isascii():
        raise ValueError(
            f"[nmea_checksum.nmea_xor_checksum]: Sentence body {sentence_body!r} holds non-ASCII characters. "
            "This occurred because the serial bytes were decoded from a corrupted line. "
            "To resolve this, drop the line before computing its checksum."
        )
    if len(sentence_body) > MAX_SENTENCE_LEN_CHARS:
        raise ValueError(
            f"[nmea_checksum.nmea_xor_checksum]: Sentence body length {len(sentence_body)} exceeds "
            f"MAX_SENTENCE_LEN_CHARS={MAX_SENTENCE_LEN_CHARS}. This occurred because two lines were joined "
            "without a line break. To resolve this, split the stream on line breaks before checksumming."
        )
    # [SPEC-REF]: NMEA 0183 Standard v4.11, 2018, Sec. 5.2.1, checksum field definition.
    # [DOMAIN]: 8-bit character codes combined by bitwise exclusive-or.
    xor_sum_nd = 0
    for char_nd in sentence_body:
        xor_sum_nd ^= ord(char_nd)
    return CHECKSUM_HEX_FORMAT.format(xor_sum_nd)


def nmea_sentence_is_valid(sentence_line: str) -> bool:
    """
    Whether a full NMEA line carries a checksum that matches its body.

    Parameters
    ----------
    sentence_line : str
        One line such as '$GNGGA,...*46', trailing whitespace allowed. [Unit: ND] [Domain: ASCII text]
        [Range: N/A]

    Returns
    -------
    bool
        True when the line starts with '$', holds one '*', and the checksum matches. [Unit: ND] [Domain: Flag]

    Raises
    ------
    ValueError
        If sentence_line holds an inner line break, or is longer than twice MAX_SENTENCE_LEN_CHARS.

    Notes
    -----
    Pre-conditions: the caller splits the stream on line breaks.
    Post-conditions: a malformed but single line returns False.
    Complexity: O(n) time, O(n) auxiliary space.
    References: NMEA 0183 Standard v4.11, 2018, Sec. 5.2.1.
    """
    stripped_line = sentence_line.strip()
    if "\n" in stripped_line:
        raise ValueError(
            f"[nmea_checksum.nmea_sentence_is_valid]: Line {stripped_line!r} holds an inner line break. "
            "This occurred because the stream was not split on line breaks. "
            "To resolve this, split the received text with splitlines before validation."
        )
    if len(stripped_line) > MAX_SENTENCE_LEN_CHARS * 2:
        raise ValueError(
            f"[nmea_checksum.nmea_sentence_is_valid]: Line length {len(stripped_line)} exceeds twice "
            f"MAX_SENTENCE_LEN_CHARS={MAX_SENTENCE_LEN_CHARS}. This occurred because binary bytes were read "
            "as text. To resolve this, drop lines over the limit before validation."
        )
    body_text, delim_text, checksum_text = stripped_line[1:].partition(CHECKSUM_DELIM_CHAR)
    shape_valid = stripped_line.startswith(SENTENCE_START_CHAR) and delim_text == CHECKSUM_DELIM_CHAR
    body_fits = len(body_text) <= MAX_SENTENCE_LEN_CHARS and body_text.isascii()
    is_valid = shape_valid and body_fits and nmea_xor_checksum(body_text) == checksum_text.upper()
    return is_valid
