"""File encodings: koUnicodeEncoding.autoDetectEncoding,
koDocument._detectEncoding / set_encoding and the encoding list of
koEncodingServices.

A file is read by trying, in order (each where its pref allows): an XML
declaration (encodingXMLDec), an HTML meta charset (encodingHTML), a
coding: modeline in the first two lines (encodingModeline), a BOM; then
UTF-8 for anything that isn't plain ASCII, the file's own encoding pref
(else its language's newEncoding, else encodingDefault), encodingDefault,
ASCII, Latin-1. (As in Komodo there is always an encoding to try, so
this runs whether or not encodingAutoDetect is set.)

Deviation: the HTML meta charset is searched for anywhere in the file,
not only at its very start (re.match in koUnicodeEncoding, a bug).
"""
import codecs
import re

# (Python name, friendly name, short name, BOM, ASCII superset), by category.
HIERARCHY = [
    ("ascii", "ASCII", "ASCII", b"", True),
    ("utf-8", "UTF-8", "UTF-8", codecs.BOM_UTF8, True),
    ("utf-16-be", "UTF-16 (Big Endian)", "UTF-16 (BE)", codecs.BOM_UTF16_BE, False),
    ("utf-16-le", "UTF-16 (Little Endian)", "UTF-16 (LE)", codecs.BOM_UTF16_LE, False),
    ("Eastern Europe", [
        ("iso8859-4", "Baltic (Latin-4/ISO-8859-4)", "8859-4", b"", True),
        ("iso8859-13", "Baltic (Latin-7/ISO-8859-13)", "8859-13", b"", True),
        ("cp1257", "Baltic (CP-1257)", "CP1257", b"", True),
        ("iso8859-2", "Central European (Latin-2/ISO-8859-2)", "8859-2", b"", True),
        ("cp1250", "Central European (CP-1250)", "CP1250", b"", True),
        ("mac-latin2", "Central European (Mac-Latin2)", "Mac-Latin2", b"", True),
        ("iso8859-5", "Cyrillic (ISO-8859-5)", "8859-5", b"", True),
        ("koi8-r", "Cyrillic (KOI8-R)", "KOI8-R", b"", True),
        ("cp1251", "Cyrillic (CP-1251)", "CP1251", b"", True),
        ("mac-cyrillic", "Cyrillic (Mac-Cyrillic)", "Mac-Cyrillic", b"", True),
        ("iso8859-9", "Turkish (Latin-5/ISO-8859-9)", "8859-9", b"", True),
        ("mac-turkish", "Turkish (Mac-Turkish)", "Mac-Turkish", b"", True),
    ]),
    ("Western Europe", [
        ("iso8859-1", "Western European (Latin-1/ISO-8859-1)", "Latin-1", b"", True),
        ("mac-roman", "Western European (Mac-Roman)", "Mac-Roman", b"", True),
        ("iso8859-15", "Western European (Latin-9/ISO-8859-15)", "8859-15", b"", True),
        ("cp1252", "Western European (CP-1252)", "CP1252", b"", True),
        ("iso8859-14", "Celtic (Latin-8/ISO-8859-14)", "8859-14", b"", True),
        ("iso8859-7", "Greek (ISO-8859-7)", "8859-7", b"", True),
        ("cp1253", "Greek (CP-1253)", "CP1253", b"", True),
        ("mac-greek", "Greek (Mac-Greek)", "Mac-Greek", b"", True),
        ("iso8859-10", "Nordic (Latin-6/ISO-8859-10)", "8859-10", b"", True),
        ("mac-iceland", "Iceland (Mac-Iceland)", "Mac-Iceland", b"", True),
        ("iso8859-4", "Northern European (ISO-8859-4)", "8859-4", b"", True),
        ("iso8859-3", "Southern European (ISO-8859-3)", "8859-3", b"", True),
    ]),
    ("Asia", [
        ("gb18030", "Simplified Chinese (GB18030)", "GB18030", b"", True),
        ("gb2312", "Simplified Chinese (GB2312-1980)", "GB2312-1980", b"", True),
        ("hz", "Simplified Chinese (Hz)", "Hz", b"", True),
        ("big5", "Traditional Chinese (Big5)", "Big5", b"", True),
        ("cp950", "Traditional Chinese (Microsoft CP-950)", "CP950", b"", True),
        ("big5hkscs", "Traditional Chinese (HKSCS)", "HKSCS", b"", True),
        ("iso_2022_jp", "Japanese (ISO-2022-JP)", "ISO-2022-JP", b"", True),
        ("shift_jis", "Shift JIS", "Shift JIS", b"", True),
        ("shift_jis_2004", "Shift JIS 2004", "Shift JIS 2004", b"", True),
        ("shift_jisx0213", "Shift JIS X 0208", "Shift JIS X 0208", b"", True),
        ("cp932", "Shift JIS (CP-932)", "CP932", b"", True),
        ("euc_jp", "Japanese (EUC-JP)", "EUC-JP", b"", True),
        ("euc_kr", "Korean (EUC-KR)", "EUC-KR", b"", True),
        ("cp949", "Korean (UHC)", "UHC", b"", True),
        ("johab", "Korean (JOHAB)", "JOHAB", b"", True),
        ("iso_2022_kr", "Korean (ISO-2022-KR)", "ISO-2022-KR", b"", True),
        ("gbk", "GBK (CP-936/GBK)", "CP936/GBK", b"", True),
    ]),
    ("Middle East", [
        ("cp1255", "Hebrew (CP-1255)", "CP1255", b"", True),
        ("iso8859-8", "Hebrew (ISO-8859-8)", "8859-8", b"", True),
        ("cp1256", "Arabic (CP-1256)", "CP1256", b"", True),
    ]),
]


class EncodingInfo:
    def __init__(self, python_name, friendly_name, short_name, bom, ascii_superset):
        self.python_name = python_name
        self.friendly_name = friendly_name
        self.short_name = short_name
        self.bom = bom
        self.ascii_superset = ascii_superset


def _flatten(items):
    for item in items:
        if isinstance(item[1], list):
            yield from _flatten(item[1])
        else:
            yield EncodingInfo(*item)


ENCODINGS = list(_flatten(HIERARCHY))


def _lookup(name):
    """The codec's canonical name (CodecInfo objects don't compare)."""
    try:
        return codecs.lookup(name).name
    except (LookupError, TypeError):
        return None


def info(name):
    """get_encoding_info: the listed encoding Python knows as `name`,
    else one made up for it."""
    codec = _lookup(name)
    if codec is None:
        name, codec = "utf-8", _lookup("utf-8")
    for encoding in ENCODINGS:
        if _lookup(encoding.python_name) == codec:
            return encoding
    try:
        superset = all(chr(i).encode(name) == bytes([i]) for i in range(128))
    except UnicodeError:
        superset = False
    return EncodingInfo(name, name, name, b"", superset)


def canonical(name):
    """get_canonical_python_encoding_name."""
    codec = _lookup(name)
    for encoding in ENCODINGS:
        if codec is not None and _lookup(encoding.python_name) == codec:
            return encoding.python_name
    return name


_BOMS = ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_BE, "utf-16-be"), (codecs.BOM_UTF16_LE, "utf-16-le"))


def check_bom(data):
    """checkBOM: (encoding, BOM length), or (None, 0)."""
    for bom, encoding in _BOMS:
        if data.startswith(bom):
            return encoding, len(bom)
    return None, 0


def try_decode(data, encoding):
    """tryEncoding: the text, or None."""
    try:
        return data.decode(encoding)
    except (LookupError, UnicodeError, TypeError):
        return None


_FIRST_LINE_RE = re.compile(r"(.*?)(?:\r|\n|$)")
_HTML_META_RE = re.compile(r"<meta.*?charset=(.*?)\">", re.I)
_PEP263_RE = re.compile(rb"coding[:=]\s*([\w\-_.]+)")


def _start(data):
    encoding, length = check_bom(data)
    bom = data[:length]
    if encoding:
        data = data[length:]
    else:
        encoding = "utf-8"
    return data, encoding, bom


def detect_xml(data):
    """autoDetectXMLEncoding: (text, encoding, bom) or (None, None, b"")."""
    data, encoding, bom = _start(data)
    decoded = try_decode(data, encoding)
    if decoded is None:
        return None, None, b""
    first = _FIRST_LINE_RE.match(decoded).group(1)
    if first.startswith("<?xml"):
        at = first.find("encoding")
        if at != -1:
            quote = first.find('"', at)
            if quote == -1:
                quote = first.find("'", at)
            if quote > -1:
                rest = first[quote + 1:]
                declared = rest[:rest.find(first[quote])]
                text = try_decode(data, declared)
                if text is not None:
                    return text, declared, bom
    return (decoded, encoding, bom) if bom else (None, None, b"")


def detect_html(data):
    """autoDetectHTMLEncoding."""
    data, encoding, bom = _start(data)
    decoded = try_decode(data, encoding)
    if decoded is None:
        return None, None, b""
    m = _HTML_META_RE.search(decoded)
    if m is not None:
        text = try_decode(data, m.group(1))
        if text is not None:
            return text, m.group(1), bom
    return (decoded, encoding, bom) if bom else (None, None, b"")


def auto_detect(data, xml_decl=False, html_meta=False, modeline=False, want=None, default="iso8859-1"):
    """autoDetectEncoding: (text, encoding, bom bytes)."""
    if len(data) > 2:
        if xml_decl:
            text, encoding, bom = detect_xml(data)
            if text is not None:
                return text, encoding, bom
        if html_meta:
            text, encoding, bom = detect_html(data)
            if text is not None:
                return text, encoding, bom
        if modeline:
            lines = data.split(b"\n", 2)
            m = _PEP263_RE.search(lines[0])
            if m is None and len(lines) > 1:
                m = _PEP263_RE.search(lines[1])
            if m is not None:
                name = m.group(1).decode("ascii", "replace")
                text = try_decode(data, name)
                if text:
                    return text, name, b""
                if name.startswith("windows-"):
                    name = "cp" + name[8:]
                    text = try_decode(data, name)
                    if text:
                        return text, name, b""
        encoding, length = check_bom(data)
        if encoding:
            text = try_decode(data[length:], encoding)
            if text is not None:
                return text, encoding, data[:length]
    ascii_text = try_decode(data, "ascii")
    if ascii_text is None:
        text = try_decode(data, "utf-8")
        if text is not None:
            return text, "utf-8", b""
    if want:
        text = try_decode(data, want)
        if text is not None:
            return text, want, b""
    text = try_decode(data, default)
    if text is not None:
        return text, default, b""
    if ascii_text is not None:
        return ascii_text, "ascii", b""
    return data.decode("iso8859-1"), "iso8859-1", b""


def new_file_encoding(prefs, language):
    """_getEncodingNameForNewFile."""
    encoding = prefs.get(f"languages/{language or 'Text'}/newEncoding")
    if encoding and encoding != "Default Encoding":
        return encoding
    return prefs.get("encodingDefault") or "utf-8"


def detect(data, prefs, language=None):
    """_detectEncoding: (text, canonical encoding name, uses a BOM).
    Raises UnicodeError when encodingDefault can't read the file."""
    default_name = prefs.get("encodingDefault") or "utf-8"
    encoding = info(default_name).python_name
    want = prefs.get("encoding")
    if not want or want == default_name:
        want = new_file_encoding(prefs, language)
    if prefs.get("encodingAutoDetect") or want:
        text, encoding, bom = auto_detect(data, bool(prefs.get("encodingXMLDec")), bool(prefs.get("encodingHTML")),
                                          bool(prefs.get("encodingModeline")), want, encoding)
        return text, canonical(encoding), bool(bom)
    if encoding.startswith("utf"):
        text = data.decode(encoding)
        if text.startswith("﻿"):
            return text[1:], canonical(encoding), True
        return text, canonical(encoding), False
    return data.decode(default_name), canonical(default_name), False


def encode(text, encoding, bom=False, errors="strict"):
    """_getEncodedBufferText."""
    data = text.encode(encoding, errors)
    return info(encoding).bom + data if bom else data


def is_encodable(text, encoding):
    try:
        text.encode(encoding)
        return True
    except UnicodeError:
        return False


def remove_unencodable(text, encoding):
    """removeUnencodeable: what can't be written in `encoding` becomes "?"."""
    return text.encode(encoding, "replace").decode(encoding)


_XML_LIKE = ("XML", "HTML", "HTML5", "XHTML", "XSLT", "XUL", "XBL", "SVG", "MXML", "RHTML", "Mason", "Django",
             "Twig", "Smarty", "EJS", "Komodo Snippet", "Apache", "Fortran", "Fortran 77")


def encoding_warning(language, encoding, bom):
    """koLanguage.getEncodingWarning."""
    name, enc_info = encoding, info(encoding)
    if language in _XML_LIKE:
        if not bom and (name.startswith("utf-16") or name.startswith("ucs-")):
            return f'Including a signature (BOM) is recommended for "{enc_info.friendly_name}".'
    elif language == "C#":
        if not bom and enc_info.bom:
            return "It is recommended that any C# file include a signature if it's encoding supports one"
    return ""


def changes_bytes(old, new):
    """set_encoding dirties the buffer unless both encodings are 8-bit:
    then the characters stay and so (for an ASCII-only text) do the
    bytes on disk."""
    return old.startswith("utf") or new.startswith("utf")
