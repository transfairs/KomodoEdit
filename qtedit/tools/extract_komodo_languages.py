#!/usr/bin/env python3
"""Snapshot Komodo's language names, comment delimiters, default extensions
whether its language menus list a language at the top (primary), under
"Other" or not at all (internal), and the attributes its smart indentation is driven by (supportsSmartIndent,
_indent_open_chars, _lineup_open_chars, _dedenting_statements, ...), and
the sample text the Color Scheme Editor shows.

Komodo defines `commentDelimiterInfo` as a class attribute on its language
classes (src/languages, src/udl/skel, src/modules), inheriting it through
base classes (Python3 gets Python's from KoPythonCommonLanguage). The files
are Python 2, so instead of importing them this scans class headers and the
attributes we need, evaluates the dict literals and resolves
inheritance by class name.

    python3 tools/extract_komodo_languages.py [KOMODO_SRC] > qtedit/skin/komodo12/languages.json
"""
import ast
import io
import json
import os
import re
import sys
import tokenize
import warnings

# Whole class lines only: koSwiftLanguage.py's sample text has "class Player: NSObject {".
CLASS_RE = re.compile(r"^class\s+(\w+)\s*(?:\(([^)]*)\))?\s*:[ \t]*(?:#.*)?$", re.M)
# Sample texts hold class lines too (koPythonLanguage's "class Class:").
TRIPLE_QUOTED_RE = re.compile(r'[rRuU]?("""|\'\'\')(?:\\.|(?!\1).)*?\1', re.S)
NAME_RE = re.compile(r"^    name\s*=\s*([\"'])(.+?)\1", re.M)
COMMENT_RE = re.compile(r"^    commentDelimiterInfo\s*=\s*", re.M)
FAMILY_RE = re.compile(r"^    lang_from_udl_family\s*=\s*", re.M)
EXT_RE = re.compile(r"^    defaultExtension\s*=\s*(None|([\"'])(.*?)\2)", re.M)
INDENT_ATTRS = ("supportsSmartIndent", "_indent_open_chars", "_indent_close_chars", "_lineup_open_chars",
                "_lineup_close_chars", "_dedenting_statements", "_indenting_statements", "isHTMLLanguage",
                "_keyword_dedenting_keywords")
# The Scintilla lexer and whether Komodo shows its fold margin
# (KoLexerLanguageService.supportsFolding, 0 unless set).
# Komodo's language menus: primary languages at the top, the rest under
# "Other", internal ones left out (koLanguageRegistryService.getLanguageHierarchy).
MENU_RE = re.compile(r"^    (primary|internal)\s*=\s*(\w+)", re.M)
ACCESSKEY_RE = re.compile(r"^    accessKey\s*=\s*([\"'])(.*?)\1", re.M)
FOLDABLE_RE = re.compile(r"supportsFolding\s*=\s*(\d)")
LEXER_RE = re.compile(r"SCLEX_([A-Z0-9_]+)")
LEXER_CLASS_RE = re.compile(r"self\._lexer\s*=\s*(\w+LexerLanguageService)\(\)")
SAMPLE_RE = re.compile(r"^    sample\s*=\s*", re.M)
INDENT_RE = re.compile(r"^    (%s)\s*=\s*" % "|".join(INDENT_ATTRS), re.M)
# What koLanguageRegistryService.guessLanguageFromContents detects a
# language by: emacs mode names, shebang patterns, XML namespaces and
# DOCTYPE ids. Like chromereg.py, each class's own attributes only.
DETECTION_LISTS = ("modeNames", "namespaces", "publicIdList", "systemIdList")
DETECTION_RE = re.compile(r"^    (%s)\s*=\s*" % "|".join(DETECTION_LISTS + ("shebangPatterns",)), re.M)
RE_COMPILE_RE = re.compile(r"re\.compile\(\s*([uU]?[rR]?(['\"]).*?(?<!\\)\2)\s*,\s*([\w.|\s]+)\)")
RE_FLAGS = {"I": "IGNORECASE", "M": "MULTILINE", "S": "DOTALL", "U": "UNICODE", "X": "VERBOSE"}

# ko.help.language's fallback URL and the word characters marking
# variables (koDocumentSettingsManager), both inherited.
STRING_ATTRS = ("searchURL", "variableIndicators")
STRING_ATTR_RE = re.compile(r"^    (%s)\s*=\s*([\"'])(.*?)\2" % "|".join(STRING_ATTRS), re.M)

# Test fixtures and the SDK template aren't real languages.
SKIP_DIRS = ("/test/", "/sdk/")


def _balanced(text, start):
    """The {...} literal starting at text[start]."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    raise ValueError("unbalanced dict literal")


def _string_literal(text):
    """The string literal (implicitly concatenated) at the start of
    text, or None."""
    parts = []
    warnings.simplefilter("ignore", SyntaxWarning)  # Python 2 escapes ("\$")
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.STRING:
                parts.append(ast.literal_eval(token.string))
            elif token.type in (tokenize.NL, tokenize.COMMENT) or (token.type == tokenize.OP and token.string in "()"):
                continue
            else:
                break
    except (tokenize.TokenError, ValueError, SyntaxError):
        pass
    return "".join(parts) if parts else None


def _strip_comments(literal):
    return "\n".join(re.sub(r"#[^\"'\n]*$", "", line) for line in literal.splitlines())


def _list_end(text):
    """The end of the [...] literal text starts with."""
    depth = 0
    for i, char in enumerate(text):
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _pattern(literal):
    """A Python 2 ur'' literal's pattern."""
    return ast.literal_eval(literal.lstrip("uU"))


def _flags(expr):
    """re flag names, as chromereg.py records them: the int value."""
    value = 0
    for name in re.findall(r"re\.(\w+)", expr):
        value |= getattr(re, RE_FLAGS.get(name, name), 0)
    return value


def scan_file(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    strings = [m.span() for m in TRIPLE_QUOTED_RE.finditer(text)]
    headers = [h for h in CLASS_RE.finditer(text)
               if not any(start < h.start() < end for start, end in strings)]
    classes = {}
    for index, header in enumerate(headers):
        body_end = headers[index + 1].start() if index + 1 < len(headers) else len(text)
        body = text[header.end():body_end]
        bases = [b.strip().split(".")[-1] for b in (header.group(2) or "").split(",") if b.strip()]
        info = {"bases": bases}
        name = NAME_RE.search(body)
        if name:
            info["name"] = name.group(2)
        ext = EXT_RE.search(body)
        if ext:
            # None (no extension) stays distinct from "not defined here".
            info["ext"] = ext.group(3) if ext.group(2) else ""
        for match in INDENT_RE.finditer(body):
            rest = body[match.end():]
            if rest.startswith("["):
                literal = rest[:rest.index("]") + 1]
            elif rest.startswith('"""'):
                # koLanguageKeywordBase: """loop next wend ...""".split()
                end = rest.index('"""', 3)
                if rest[end + 3:].startswith(".split()"):
                    info.setdefault(match.group(1), rest[3:end].split())
                continue
            else:
                literal = rest.split("\n", 1)[0].split("#", 1)[0].strip()
            try:
                info.setdefault(match.group(1), ast.literal_eval(literal))
            except (ValueError, SyntaxError):
                pass  # computed, not a literal
        for match in MENU_RE.finditer(body):
            # Komodo's build only records number literals: koErrorLanguage's
            # "internal = True" never reaches the registry, so Komodo 12.10
            # lists "Errors" under "Other".
            if match.group(2).isdigit():
                info.setdefault(match.group(1), match.group(2) != "0")
        sample = SAMPLE_RE.search(body)
        if sample:
            value = _string_literal(body[sample.end():])
            if value is not None:
                info["sample"] = value
        for match in STRING_ATTR_RE.finditer(body):
            info.setdefault(match.group(1), match.group(3))
        accesskey = ACCESSKEY_RE.search(body)
        if accesskey:
            info["accesskey"] = accesskey.group(2)
        folding = FOLDABLE_RE.search(body)
        if folding:
            info["foldable"] = folding.group(1) != "0"
        lexer = LEXER_RE.search(body)
        if lexer:
            info["lexer"] = lexer.group(1)
        lexer_class = LEXER_CLASS_RE.search(body)
        if lexer_class:
            info["lexer_class"] = lexer_class.group(1)
        if "self._setupIndentCheckSoftChar()" in body:
            # "{" gets no soft "}" above an indented line (C-like languages).
            info["soft_brace_check"] = True
        family = FAMILY_RE.search(body)
        if family:
            try:
                info["udl_families"] = ast.literal_eval(
                    _strip_comments(_balanced(body, body.index("{", family.end()))))
            except (ValueError, SyntaxError):
                pass  # {'CSL': name, ...}
        for match in DETECTION_RE.finditer(body):
            rest = body[match.end():]
            literal = _strip_comments(rest[:_list_end(rest)])
            if match.group(1) == "shebangPatterns":
                info["shebangPatterns"] = [[_pattern(m.group(1)), _flags(m.group(3))]
                                           for m in RE_COMPILE_RE.finditer(literal)]
            else:
                try:
                    info[match.group(1)] = ast.literal_eval(literal)
                except (ValueError, SyntaxError):
                    pass
        comment = COMMENT_RE.search(body)
        if comment:
            literal = _balanced(body, body.index("{", comment.end()))
            info["comment"] = ast.literal_eval(_strip_comments(literal))
        classes[header.group(1)] = info
    return classes


def collect(src):
    classes = {}
    for root, _dirs, files in os.walk(src):
        if any(skip in root + "/" for skip in SKIP_DIRS):
            continue
        for filename in sorted(files):
            if filename.endswith(".py") and "Language" in filename:
                classes.update(scan_file(os.path.join(root, filename)))
    return classes


UDL_LANGUAGE_RE = re.compile(r"language_name\s*=>\s*\"([^\"]+)\"")


def udl_languages(src):
    """The UDL languages Komodo builds (language_name in src/udl/Conscript).
    Luddite generates a language class for those without one in
    src/udl/skel (Smarty, Luddite), with no primary, internal or accessKey."""
    try:
        with open(os.path.join(src, "udl", "Conscript"), encoding="utf-8", errors="replace") as f:
            return set(UDL_LANGUAGE_RE.findall(f.read()))
    except OSError:
        return set()


LINTER_RE = re.compile(r"""^[ \t]*\(\s*["']category-komodo-linter["']\s*,\s*["']([^"'&]+)""", re.M)
BUILT_MODULE_RE = re.compile(r"\$build/modules/(\w+)/Conscript")


def linter_languages(src):
    """Languages Komodo has a linter for (koLintService: a
    category-komodo-linter entry, "&type=..." aside), from the modules
    Komodo's Construct builds; commented-out entries (C++) and the
    test linter don't count."""
    construct = os.path.join(os.path.dirname(src), "Construct")
    try:
        with open(construct, encoding="utf-8", errors="replace") as f:
            built = set(BUILT_MODULE_RE.findall(f.read()))
    except OSError:
        built = None
    languages = set()
    for root, _dirs, files in os.walk(src):
        parts = os.path.relpath(root, src).split(os.sep)
        if any(skip in root + "/" for skip in SKIP_DIRS):
            continue
        if parts[0] == "modules" and len(parts) > 1 and built is not None and parts[1] not in built:
            continue
        for filename in files:
            if not filename.endswith(".py") or "Test" in filename:
                continue
            with open(os.path.join(root, filename), encoding="utf-8", errors="replace") as f:
                languages.update(LINTER_RE.findall(f.read()))
    return sorted(languages, key=str.lower)


def resolve(classes, class_name, attr, seen=()):
    info = classes.get(class_name)
    if info is None or class_name in seen:
        return None
    if attr in info:
        return info[attr]
    for base in info["bases"]:
        value = resolve(classes, base, attr, seen + (class_name,))
        if value is not None:
            return value
    return None


def _jsonable(info):
    """Tuples (block delimiter pairs) become lists in JSON."""
    return {key: [list(v) if isinstance(v, tuple) else v for v in value]
            if isinstance(value, list) else value
            for key, value in info.items()}


def main(argv):
    src = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "..", "src")
    classes = collect(os.path.abspath(src))
    languages = {}
    for class_name, info in classes.items():
        if "name" not in info:
            continue
        comment = resolve(classes, class_name, "comment")
        if comment:
            languages[info["name"]] = _jsonable(comment)
    extensions = {}
    for class_name, info in classes.items():
        if "name" in info:
            ext = resolve(classes, class_name, "ext")
            if ext is not None:
                extensions[info["name"]] = ext
    indentation = {}
    for class_name, info in classes.items():
        if "name" in info:
            attrs = {attr.lstrip("_"): resolve(classes, class_name, attr)
                     for attr in INDENT_ATTRS + ("soft_brace_check", "udl_families")}
            indentation[info["name"]] = {k: v for k, v in attrs.items() if v is not None}
    folding = {}
    for class_name, info in classes.items():
        if "name" in info:
            # get_lexer() may build its own KoLexerLanguageService subclass.
            lexer_class = resolve(classes, class_name, "lexer_class")
            owner = lexer_class if lexer_class in classes and lexer_class != "KoLexerLanguageService" else class_name
            folding[info["name"]] = {"foldable": bool(resolve(classes, owner, "foldable")),
                                     "lexer": resolve(classes, owner, "lexer")}
    menu = {}
    for class_name, info in classes.items():
        if "name" in info:
            # Not inherited: Komodo's build (chromereg.py) records each
            # language class's own attributes only.
            menu[info["name"]] = {attr: info[attr] for attr in ("primary", "internal", "accesskey")
                                  if info.get(attr)}
    samples = {}
    for class_name, info in classes.items():
        if "name" in info:
            sample = resolve(classes, class_name, "sample")
            if sample:
                samples[info["name"]] = sample
    detection = {}
    for class_name, info in classes.items():
        if "name" in info:
            attrs = {attr: info[attr] for attr in DETECTION_LISTS + ("shebangPatterns",) if info.get(attr)}
            if attrs:
                detection[info["name"]] = attrs
    strings = {attr: {} for attr in STRING_ATTRS}
    for class_name, info in classes.items():
        if "name" in info:
            for attr in STRING_ATTRS:
                value = resolve(classes, class_name, attr)
                if value:
                    strings[attr][info["name"]] = value
    names = {info["name"] for info in classes.values() if "name" in info}
    for name in udl_languages(os.path.abspath(src)) - names:
        menu[name] = {}
    names = sorted(names | set(menu))
    json.dump({"source": "Komodo 12.10 src/ language classes", "names": names, "comments": languages,
               "extensions": extensions, "indentation": indentation,
               "folding": folding, "menu": menu, "detection": detection, "samples": samples,
               "searchURLs": strings["searchURL"], "variableIndicators": strings["variableIndicators"],
               "linters": linter_languages(os.path.abspath(src))},
              sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main(sys.argv)
