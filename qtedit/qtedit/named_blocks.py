"""Navigation > Find Next/Previous Function and Find All Functions.

Komodo's FindController._findFunction (chrome/komodo/content/library/
findController.js) searches the current document with the language's
namedBlockRE, a case-sensitive Python regex with re.MULTILINE (koFinder
always adds it), and wraps around like Find Next. The patterns are the
languages' namedBlockRE/namedBlockDescription from src/languages,
src/modules and src/udl/skel; subclasses inherit them (Python3 from
KoPythonCommonLanguage, Node.js, JSON and TypeScript from JavaScript).
"""
import re

_JS = (r"^[ |\t]*?(?:([\w|\.|_]*?)\s*=\s*function|function\s*([\w|\_]*?)|([\w|\_]*?)\s*:\s*function).*?$",
       "JavaScript functions and classes")
_PYTHON = (r"^[ \t]*?(def\s+[^\(]+\([^\)]*?\):|class\s+[^:]*?:)", "Python functions and classes")

NAMED_BLOCKS = {
    "Python": _PYTHON,
    "Python3": _PYTHON,
    "JavaScript": _JS,
    "Node.js": _JS,
    "JSON": _JS,
    "TypeScript": _JS,
    "CoffeeScript": (r"^[ |\t]*?(?:([\w|\.|_]*?)\s*[=:]\s*\(.*\)\s*=>).*?$",
                     "CoffeeScript functions and classes"),
    "HLSL": (_JS[0], "HLSL functions and classes"),
    "ActionScript": (_JS[0], "ActiveScript functions and classes"),
    "Ruby": (r"^[ \t]*((?:def|module|class)\s+\w+)", "Ruby classes and methods"),
    "Perl": (r"^[ \t]*?(sub\s+\w+|package\s+\w)", "Perl subs and packages"),
    "Tcl": (r"^[ \t;]*(proc|class|method)\s+[\w:]+(.*\{\n)?", "Tcl procedures and [incr Tcl] classes"),
    "Go": (r"^[ \t]*?(func\s+(?:\(.*?\)\s*)?\w|package\s+\w)", "Go functions, methods and packages"),
    "Swift": (r"(func|class|struct|override)\s*([\w|\_]*?)", "Swift functions, classes, and structs"),
    "Matlab": (r"(?:\b(?:function|classdef)\s+\w+|^\s*%%\s+\w+.*)", "Matlab functions and classes"),
    "PHP": (r"^(.*?function\s+[&]*?\s*[\w_]*)|(^.*?(?<=\s)(?:class|interface)\s+[\w_]*)",
            "PHP functions and classes"),
    "XSLT": (r"(\<xsl:template.*?\>)", "XSL Templates"),
}


def regex_for(language):
    entry = NAMED_BLOCKS.get(language)
    return re.compile(entry[0], re.MULTILINE) if entry else None


def description_for(language):
    entry = NAMED_BLOCKS.get(language)
    return entry[1] if entry else ""


def find_function(text, regex, start, end, backward):
    """(start, end) character offsets of the next match after the
    selection [start, end) (or the previous one before it), wrapping
    around; None when there is none. Empty matches (Swift's pattern can
    match just "func") are skipped like koFinder skips them."""
    matches = [(m.start(), m.end()) for m in regex.finditer(text) if m.end() > m.start()]
    if not matches:
        return None
    if backward:
        before = [m for m in matches if m[0] < start]
        return before[-1] if before else matches[-1]
    after = [m for m in matches if m[0] >= end]
    return after[0] if after else matches[0]


def find_all(path, text, regex):
    """find_in_files.FileHit list of every named block."""
    from qtedit import find_in_files
    return [hit for hit, _m in find_in_files._hits_in_text(path, text, regex)
            if _m.end() > _m.start()]
