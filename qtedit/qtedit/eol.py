"""End-of-line handling after Komodo's eollib.py and koDocument.

Files are read and written with their line endings untouched (Python's
universal-newline mode would silently turn CRLF into LF). The buffer's
Scintilla EOL mode, used for new lines, follows the file like
koDocument._loadFromFile: the detected EOL, for mixed line endings the
`endOfLine` pref, for an empty file the global `endOfLine` pref
(assignEmptyFilesSpecifiedEOL) and otherwise the platform's EOL.
"""
import sys

from qtedit import remotefiles

EOL_LF = 0
EOL_CR = 1
EOL_CRLF = 2
EOL_MIXED = 3
EOL_NOEOL = 4
EOL_PLATFORM = EOL_CRLF if sys.platform.startswith("win") else EOL_LF

PREF_TO_EOL = {"CR": EOL_CR, "CRLF": EOL_CRLF, "LF": EOL_LF}  # eolPref2eol
SCINTILLA_EOL = {EOL_CRLF: 0, EOL_CR: 1, EOL_LF: 2}  # SC_EOL_*


def detect_eol_format(buffer):
    r"""eollib.detectEOLFormat: (detected, suggested).

    >>> detect_eol_format('test\r\n\n\n') == (EOL_MIXED, EOL_LF)
    True
    >>> detect_eol_format('') == (EOL_NOEOL, -1)
    True
    """
    crlf = buffer.count("\r\n")
    cr = buffer.count("\r") - crlf
    lf = buffer.count("\n") - crlf
    if crlf == lf == cr == 0:
        return EOL_NOEOL, -1
    # Sorted like Komodo's tuples: a tie goes to the higher constant.
    eols = sorted([(crlf, EOL_CRLF), (cr, EOL_CR), (lf, EOL_LF)])
    if eols[0][0] or eols[1][0]:
        return EOL_MIXED, eols[2][1]
    return eols[2][1], eols[2][1]


def new_line_endings(text, pref="LF", empty_pref=None):
    """koDocument._loadFromFile: the EOL new lines in `text` get. A file
    without line endings keeps the document's default, the platform EOL,
    unless it is empty and `empty_pref` is given (_loadfile's
    assignEmptyFilesSpecifiedEOL)."""
    detected, _suggested = detect_eol_format(text)
    if detected == EOL_NOEOL:
        if not text and empty_pref is not None:
            return PREF_TO_EOL.get(empty_pref, EOL_PLATFORM)
        return EOL_PLATFORM
    if detected == EOL_MIXED:
        return PREF_TO_EOL.get(pref, EOL_LF)
    return detected


def file_line_endings(text, prefs, global_prefs=None):
    """koDocument._loadFromFile: the file's own endOfLine pref (Current
    File Settings, .editorconfig) wins, else new_line_endings; an empty
    file gets the global endOfLine pref when assignEmptyFilesSpecifiedEOL
    is set."""
    if prefs.has_local("endOfLine") and prefs.get("endOfLine") in PREF_TO_EOL:
        return PREF_TO_EOL[prefs.get("endOfLine")]
    global_prefs = global_prefs if global_prefs is not None else prefs
    empty_pref = (global_prefs.get("endOfLine") if global_prefs.get("assignEmptyFilesSpecifiedEOL")
                  else None)
    return new_line_endings(text, prefs.get("endOfLine"), empty_pref)


def read_bytes(path):
    if remotefiles.is_remote(path):
        return remotefiles.service().read_bytes(path)
    with open(path, "rb") as f:
        return f.read()


def read_document(path, prefs=None, language=None):
    """The file's text, encoding and whether it has a BOM
    (file_encoding.detect); undecodable bytes as U+FFFD as a last resort."""
    from qtedit import file_encoding
    from qtedit.prefs import get_global_prefs

    data = read_bytes(path)
    try:
        return file_encoding.detect(data, prefs if prefs is not None else get_global_prefs(), language)
    except UnicodeError:
        return data.decode("utf-8", "replace"), "utf-8", False


def read_text(path, prefs=None):
    return read_document(path, prefs)[0]


def write_text(path, text, encoding="utf-8", bom=False, errors="strict"):
    """Raises UnicodeEncodeError (before touching the file) when `text`
    can't be written in `encoding`."""
    from qtedit import file_encoding

    data = file_encoding.encode(text, encoding, bom, errors)
    if remotefiles.is_remote(path):
        remotefiles.service().write_bytes(path, data)
        return
    with open(path, "wb") as f:
        f.write(data)
