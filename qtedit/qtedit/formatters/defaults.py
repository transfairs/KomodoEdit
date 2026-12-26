"""Komodo IDE's default formatter configurations (prefs/prefs.p.xml):
the ordered "configuredFormatters" list of configuration ids and one
preference set per id, stored as plain dicts.

Kept free of Qt so prefs.py can take these into its defaults.

Differences from Komodo:
- Komodo bundled HTML Tidy (%(path:supportDir)/html/tidy); qtedit runs
  the tidy on the PATH;
- Python Reindent runs qtedit's Python 3 port of reindent.py under
  %(python3) (Komodo's ran under %(python), Python 2);
- "Python3 Reindent" is new: Komodo 12 opened .py files as Python3,
  for which it had no formatter configured;
- GoFmt is in the list (Komodo declared it but never listed it, and its
  "%(go)fmt" executable used an interpolation code Komodo didn't have).
"""

CONFIGURED_PREF = "configuredFormatters"

_TIDY = "tidy"
_HTML5_TAGS = ("--new-blocklevel-tags section,header,footer,article,aside,summary,hgroup,main,nav,dialog,"
               "datalist,details,figcaption,figure,mark,meter,output,progress --new-inline-tags video,audio,"
               "canvas,source,embed,ruby,rt,rp,keygen,menu,command,time")
_REINDENT_ARGS = '"%(path:komodoPythonLibDir)/reindent.py" -i %(pref:indentWidth)'


def _generic(lang, name, executable, arguments):
    return {"formatter_name": "generic", "lang": lang, "name": name,
            "genericFormatterPrefs": {"executable": executable, "arguments": arguments}}


DEFAULT_CONFIGURATIONS = {
    # HTML formatters
    "{e58137f6-341f-4363-a43d-afdece483c5d}": _generic(
        "HTML", "Tidy Document", _TIDY,
        "-i -w 1000 --indent-spaces %(pref:indentWidth) --tidy-mark no --char-encoding utf8"),
    "{a9042652-2625-40a2-84c6-98db281b5918}": _generic(
        "HTML", "Tidy Fragment", _TIDY,
        "-i -w 1000 --show-body-only yes --indent-spaces %(pref:indentWidth) --char-encoding utf8"),
    "{bbac2aaa-2fb8-4f34-bf56-768da39a3c74}": _generic(
        "HTML", "Convert Document to XHTML", _TIDY,
        "-asxhtml -i -w 1000 --indent-spaces %(pref:indentWidth) --tidy-mark no --char-encoding utf8"),
    # HTML5 formatters
    "{2c9252e1-9bd6-4a62-9c3d-bea90fe3f770}": _generic(
        "HTML5", "HTML5 Document", _TIDY,
        "-i -w 1000 --indent-spaces %(pref:indentWidth) --tidy-mark no --char-encoding utf8 " + _HTML5_TAGS),
    "{f2dfde76-b9e9-4884-bb54-4c69b1d98e4f}": _generic(
        "HTML5", "HTML5 Fragment", _TIDY,
        "-i -w 1000 --show-body-only yes --indent-spaces %(pref:indentWidth) --char-encoding utf8 "
        + _HTML5_TAGS),
    # CSS formatter
    "{d800c5d0-4d6e-4160-9d0b-a5b6437a640a}": {
        "formatter_name": "css_beautify", "lang": "CSS", "name": "CSS Beautify"},
    # JavaScript formatter
    "{466cb9a4-5d74-46b9-8fdf-eacfc6faf260}": {
        "formatter_name": "js_beautifier", "lang": "JavaScript", "name": "JS Beautify"},
    # JSON formatter
    "{e57f53b1-49ea-4a84-9f07-6332af94648f}": {
        "formatter_name": "js_beautifier", "lang": "JSON", "name": "JSON Beautify"},
    # Python formatters
    "{a5b90f01-8d7b-4006-8b44-e59ea21c968d}": _generic(
        "Python", "Python Reindent", "%(python3)", _REINDENT_ARGS),
    "{0d057c23-28f0-415c-b4d6-e5ac061a69c9}": _generic(
        "Python3", "Python3 Reindent", "%(python3)", _REINDENT_ARGS),
    # XML formatter
    "{d5c8c06d-ffc6-4022-82e8-cbbe8a6cd1d6}": _generic(
        "XML", "XML Tidy", _TIDY, "-i -xml -w 1000 --indent-spaces %(pref:indentWidth) --char-encoding utf8"),
    # XUL formatter
    "{f6d2e6f0-958a-4d3b-afc8-faa5fe0df170}": _generic(
        "XUL", "XUL Tidy", _TIDY,
        "-i -xml -w 1000 --preserve-entities yes --indent-spaces %(pref:indentWidth) --char-encoding utf8"),
    # Go formatter
    "{cf500001-ec59-4047-86e7-369d257f4b80}": _generic("Go", "GoFmt", "gofmt", "-w=false"),
}

# prefs.p.xml's order (the first configuration for a language is its
# default), then the ones qtedit adds.
DEFAULT_ORDER = [
    "{e58137f6-341f-4363-a43d-afdece483c5d}",
    "{a9042652-2625-40a2-84c6-98db281b5918}",
    "{f6d2e6f0-958a-4d3b-afc8-faa5fe0df170}",
    "{d5c8c06d-ffc6-4022-82e8-cbbe8a6cd1d6}",
    "{a5b90f01-8d7b-4006-8b44-e59ea21c968d}",
    "{e57f53b1-49ea-4a84-9f07-6332af94648f}",
    "{bbac2aaa-2fb8-4f34-bf56-768da39a3c74}",
    "{2c9252e1-9bd6-4a62-9c3d-bea90fe3f770}",
    "{f2dfde76-b9e9-4884-bb54-4c69b1d98e4f}",
    "{466cb9a4-5d74-46b9-8fdf-eacfc6faf260}",
    "{d800c5d0-4d6e-4160-9d0b-a5b6437a640a}",
    "{0d057c23-28f0-415c-b4d6-e5ac061a69c9}",
    "{cf500001-ec59-4047-86e7-369d257f4b80}",
]

# How many lines around the old caret line the caret search looks at
# after formatting a whole document (formatters.js).
SCAN_MAX_LINES_PREF = "formatter_context_scan_max_lines"

DEFAULT_PREFS = {
    CONFIGURED_PREF: list(DEFAULT_ORDER),
    SCAN_MAX_LINES_PREF: 50,
    **DEFAULT_CONFIGURATIONS,
}
