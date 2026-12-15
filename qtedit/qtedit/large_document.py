"""Komodo's large documents (koDocument._classifyDocumentBySize,
_isConsideredLargeDocument, _setAsLargeDocument): a file too big, with too
many lines or too long lines (documentByteCountThreshold,
documentLineCountThreshold, documentLineLengthThreshold) opens as Text
instead of its language; over half a threshold, only a UDL language is
avoided. A file new to Komodo with a line over 2000 characters gets word
wrap (bug 93790).
"""

NOT_LARGE = 0  # _DOCUMENT_SIZE_NOT_LARGE: open with its language
UDL_LARGE = 1  # open with its language unless that is UDL-based
ANY_LARGE = 2  # open as Text

LONG_LINE = 2000

PROMPT = "Large file encountered"  # newFileHasLongLines.prompt
TEXT_TEMPLATE = ("The file {} could cause performance problems when viewed as language {}, and is being "
                 "treated as a plain text file instead.  Possible reasons include large file size, long line "
                 "lengths, and/or too many lines.")  # newFileAddedAsText.template


def _threshold(prefs, name):
    try:
        return int(prefs.get(name) or 0)
    except (TypeError, ValueError):
        return 0


def classify(data, prefs, new_to_komodo=False):
    """_classifyDocumentBySize: (NOT_LARGE, UDL_LARGE or ANY_LARGE,
    whether a line is long enough for word wrap). `data` is the file's
    text as loaded."""
    factor = NOT_LARGE
    has_long_line = False
    byte_count = _threshold(prefs, "documentByteCountThreshold")
    if byte_count > 0:
        if len(data) > byte_count:
            return ANY_LARGE, has_long_line
        if len(data) > byte_count / 2:
            factor = UDL_LARGE
    line_lengths = [len(line) for line in data.splitlines()]
    line_count = _threshold(prefs, "documentLineCountThreshold")
    if line_count > 0:
        if len(line_lengths) > line_count:
            return ANY_LARGE, has_long_line
        if len(line_lengths) > line_count / 2:
            factor = UDL_LARGE
    if new_to_komodo:
        has_long_line = any(length > LONG_LINE for length in line_lengths)
    line_length = _threshold(prefs, "documentLineLengthThreshold")
    if line_length <= 0:
        return factor, has_long_line
    if any(length >= line_length for length in line_lengths):
        return ANY_LARGE, True
    if any(length >= line_length / 2 for length in line_lengths):
        return UDL_LARGE, True
    return factor, has_long_line


def is_large(factor, is_udl):
    """_isConsideredLargeDocument for a language that is (not) UDL-based."""
    if factor == NOT_LARGE:
        return False
    return factor == ANY_LARGE or is_udl
