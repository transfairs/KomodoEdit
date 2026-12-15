"""The language of a file from its contents, after Komodo's
koLanguageRegistryService.guessLanguageFromContents (src/languages/
koLanguage.py) and the choice koDocument._guessLanguage makes between it
and the language of the file's name.

Content wins in this order: an Emacs mode ("-*- mode: tcl -*-" near the
top, or a "Local Variables:" block near the end;
emacsLocalModeVariableDetection), the XML declaration, the root element's
namespace and the DOCTYPE (xmlDeclDetection), Django-style template tags
in HTML, and the shebang line (shebangDetection). What each language is
detected by comes from skin/komodo12/languages.json ("detection",
tools/extract_komodo_languages.py).

Not ported: _distinguishPythonVersion (Komodo 12 opens *.py as Python3
already) and _distinguishJavaScriptOrNode (autoDetectJSvsNode).
"""
import json
import logging
import re

from qtedit import editor_commands

log = logging.getLogger(__name__)

HEAD_SIZE = TAIL_SIZE = 1000  # guessLanguageFromFullContents
COMMON_MARKUP_FORMATS = ("XML", "HTML", "HTML5", "XHTML")
DJANGO_LIKE = ("Django", "Twig", "Smarty")

_tables = None


def _load_tables():
    """registerLanguageData: mode names (each language's own name too),
    shebang patterns, namespaces and DOCTYPE ids to language names."""
    global _tables
    if _tables is None:
        with open(editor_commands.LANGUAGES_PATH, encoding="utf-8") as f:
            data = json.load(f)
        modes, shebangs, namespaces, public_ids, system_ids = {}, [], {}, {}, {}
        detection = data.get("detection", {})
        for name in data["names"]:
            info = detection.get(name, {})
            for mode in set(info.get("modeNames", [])) | {name}:
                modes[mode.lower()] = name
            for pattern, flags in info.get("shebangPatterns", []):
                shebangs.append((name, re.compile(pattern, flags)))
            namespaces.update((ns, name) for ns in info.get("namespaces", []))
            public_ids.update((i, name) for i in info.get("publicIdList", []))
            system_ids.update((i, name) for i in info.get("systemIdList", []))
        _tables = {"modes": modes, "shebangs": shebangs, "namespaces": namespaces,
                   "public_ids": public_ids, "system_ids": system_ids}
    return _tables


# Emacs local variables ----------------------------------------------------

_EMACS_ONE_LINE_RE = re.compile(r"-\*-\s*(.*?)\s*-\*-")
# PREFIX Local Variables: SUFFIX / PREFIX mode: Tcl SUFFIX / PREFIX End: SUFFIX
_EMACS_BLOCK_RE = re.compile(r"^(?P<prefix>(?:[^\r\n|\n|\r])*?)[ \t]*Local Variables:[ \t]*(?P<suffix>.*?)"
                             r"(?:\r\n|\n|\r)(?P<content>.*?\1End:)", re.IGNORECASE | re.MULTILINE | re.DOTALL)


def emacs_local_variables(head, tail):
    """_getEmacsLocalVariables: the "-*- ... -*-" line in `head` and the
    "Local Variables:" block in `tail`. Raises ValueError for a malformed
    one."""
    local_vars = {}
    if "-*-" in head:
        match = _EMACS_ONE_LINE_RE.search(head)
        if match:
            text = match.group(1)
            if "\n" in text:
                raise ValueError("local variables error: -*- not terminated before end of line")
            entries = [s.strip() for s in text.split(";") if s.strip()]
            if len(entries) == 1 and ":" not in entries[0]:
                local_vars["mode"] = entries[0]  # "-*- Tcl -*-"
            else:
                for entry in entries:
                    variable, colon, value = entry.partition(":")
                    if not colon:
                        raise ValueError("local variables error: malformed -*- line")
                    local_vars[variable.strip().lower()] = value.strip()
    match = _EMACS_BLOCK_RE.search(tail)
    if match:
        prefix, suffix = match.group("prefix"), match.group("suffix")
        lines = match.group("content").splitlines()
        for i, line in enumerate(lines):
            if not line.startswith(prefix):
                raise ValueError("local variables error: line '%s' does not use proper prefix '%s'"
                                 % (line, prefix))
            if i != len(lines) - 1 and not line.endswith(suffix):
                raise ValueError("local variables error: line '%s' does not use proper suffix '%s'"
                                 % (line, suffix))
        for line in lines[:-1]:  # no variable on the "End:" line
            if prefix:
                line = line[len(prefix):]
            if suffix:
                line = line[:-len(suffix)]
            variable, colon, value = line.strip().partition(":")
            if not colon:
                raise ValueError("local variables error: missing colon in local variables entry: '%s'"
                                 % line.strip())
            local_vars[variable] = value.strip()  # only "mode" here, not "Mode"
    return local_vars


# XML ----------------------------------------------------------------------

_QUOTED = r"\"[^\"]*\"|'[^']*'"
# koXMLTreeService's DOCTYPE: only with a PUBLIC or SYSTEM id.
_DOCTYPE_RE = re.compile(r"<!DOCTYPE\s+(?P<type>\S+)\s+(?P<ident>PUBLIC|SYSTEM)\s+(?P<data1>%s)\s*(?P<data2>%s)?\s*"
                         r"(?:\[|>)" % (_QUOTED, _QUOTED), re.S)
_TAG_RE = re.compile(r"<!--.*?-->|<(?![?!\-/>\s])(?:(?P<prefix>[^\s/>:]+):)?(?P<name>[^:\s/>]+)"
                     r"(?P<data>(?:[^<>\"']|\"[^\"]*\"|'[^']*')*)>", re.S)
_XMLNS_RE = re.compile(r"xmlns(?::(?P<prefix>\w+))?=(?:\"([^\"]*?)\"|'([^']*?)')", re.S)
_HTML_DOCTYPE_RE = re.compile(r"<!DOCTYPE\s+html", re.IGNORECASE)


def doctype(text):
    """koXMLTreeService.getdoctype: (name, PUBLIC or SYSTEM, public id,
    system id), or None."""
    match = _DOCTYPE_RE.search(text)
    if match is None:
        return None
    data1 = match.group("data1")[1:-1]
    data2 = match.group("data2")[1:-1] if match.group("data2") else match.group("data2")
    if match.group("ident") == "PUBLIC":
        return match.group("type"), "PUBLIC", data1, data2
    return match.group("type"), "SYSTEM", "", data1


def root_namespace(text):
    """The namespace of the first element (its prefix's, else the
    default one it declares), or None."""
    for match in _TAG_RE.finditer(text):
        if match.group(0).startswith("<!--"):
            continue
        declared = {m.group("prefix") or "": m.group(2) if m.group(2) is not None else m.group(3)
                    for m in _XMLNS_RE.finditer(match.group("data") or "")}
        return declared.get(match.group("prefix") or "")
    return None


# Guessing -----------------------------------------------------------------

def guess_from_contents(head, tail, prefs, report=None):
    """guessLanguageFromContents(returnDetails=True): (languages, most
    likely first; languages from a mode line; from the shebang line).
    `report(message)` gets Komodo's status messages (a malformed mode
    line, an ambiguous shebang)."""
    tables = _load_tables()
    langs, mode_langs, shebang_langs = [], [], []
    report = report or (lambda message: log.info("%s", message))

    if prefs.get("emacsLocalModeVariableDetection"):
        try:
            local_vars = emacs_local_variables(head, tail)
        except ValueError as ex:
            report(str(ex))
        else:
            if "mode" in local_vars:
                name = tables["modes"].get(local_vars["mode"].lower())
                if name is None:
                    log.warning("unknown emacs mode: '%s'", local_vars["mode"])
                else:
                    langs = [name]
                    mode_langs = [name]

    if prefs.get("xmlDeclDetection") and (not langs or "XML" in langs):
        lhead = head.lower()
        if lhead.startswith("<?xml"):
            langs.append("XML")
        namespace = root_namespace(head)
        if namespace in tables["namespaces"]:
            langs.append(tables["namespaces"][namespace])
        decl = doctype(head)
        if decl:
            if decl[2] in tables["public_ids"]:
                langs.append(tables["public_ids"][decl[2]])
            if decl[3] in tables["system_ids"]:
                langs.append(tables["system_ids"][decl[3]])
            if decl[0].lower() == "html":
                langs.append("HTML")
        elif _HTML_DOCTYPE_RE.search(lhead):
            langs.append("HTML5")
        langs.reverse()

    # Django-style tags in HTML (the Django, Twig and Smarty add-ons,
    # which Komodo enables by default).
    if not langs or langs[0] in ("HTML", "HTML5", "XHTML"):
        if "{%" in head and "%}" in head and ("{{" in head or "}}" in head
                                              or (head.count("{%") >= 2 and head.count("%}") >= 2)):
            langs.extend(DJANGO_LIKE)

    if prefs.get("shebangDetection") and not langs and head.startswith("#!"):
        shebang_langs = [name for name, pattern in tables["shebangs"] if pattern.match(head)]
        if len(shebang_langs) > 1:
            report("language determination error: ambiguous shebang (#!) line: indicates all of '%s'"
                   % "', '".join(shebang_langs))
        else:
            langs = shebang_langs
    return langs, mode_langs, shebang_langs


def guess_language(filename_language, text, prefs, report=None):
    """koDocument._guessLanguage, after a language pref of the file's own:
    the language for a file whose name suggests `filename_language` (None
    if it suggests none) and whose text is `text`; None when neither says
    anything (Komodo's "Text")."""
    content_langs = []
    if text:
        # guessLanguageFromFullContents: a .js file is JavaScript or
        # Node.js unless a mode or shebang line said otherwise. (Komodo
        # also asks for Python 2 or 3, but *.py is Python3 in 12.10.)
        content_langs, mode_langs, shebang_langs = guess_from_contents(
            text[:HEAD_SIZE], text[-TAIL_SIZE:], prefs, report)
        if filename_language == "JavaScript" and not mode_langs and not shebang_langs:
            from qtedit import js_distinguisher
            content_langs.insert(0, js_distinguisher.distinguish(text, prefs))
    if (content_langs and filename_language in content_langs
            and (filename_language not in COMMON_MARKUP_FORMATS or filename_language == content_langs[0])):
        return filename_language  # both agree
    if not content_langs:
        return filename_language
    language = content_langs[0]
    # A generic markup match defers to the file name; a specific one (XBL)
    # doesn't.
    if filename_language and language in COMMON_MARKUP_FORMATS and filename_language not in COMMON_MARKUP_FORMATS:
        return filename_language
    return language
