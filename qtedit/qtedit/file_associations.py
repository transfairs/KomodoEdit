"""Komodo's language-from-filename lookup (koLanguageRegistryService in
src/languages/koLanguage.py), from the snapshot that
tools/extract_komodo_file_associations.py takes of an installed Komodo.

Associations come from factoryFileAssociations, then, where a pattern isn't
taken yet, each language's defaultExtension ("*" + ext) and
extraFileAssociations. On top of these "factory" associations, the pref
'fileAssociationDiffs' holds the user's changes: the repr of a list of
('+' or '-', pattern, language).
"""
import ast
import fnmatch
import json
import os

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "skin", "komodo12", "file_associations.json")

DIFFS_PREF = "fileAssociationDiffs"

_tables = None
_user_tables = (None, None)  # (diffs repr, tables)


def _add(tables, pattern, language, override=True):
    """_addOneFileAssociation."""
    from_pattern, from_ext_or_basename, from_other = tables
    if not override and pattern in from_pattern:
        return
    from_pattern[pattern] = language
    # Not splitext: "*.django.html" keeps its whole extension (bug 97967).
    base, _dot, ext = pattern.partition(".")
    if base == "*" and ext and "*" not in ext:
        from_ext_or_basename[ext.lower()] = language
    elif "*" not in pattern:  # "Makefile", "Conscript"
        from_ext_or_basename[pattern.lower()] = language
    else:
        from_other[pattern] = language


def _remove(tables, pattern, language):
    """_removeOneFileAssociation."""
    from_pattern, from_ext_or_basename, from_other = tables
    if from_pattern.get(pattern) != language:
        return
    del from_pattern[pattern]
    from_other.pop(pattern, None)
    base, _dot, ext = pattern.partition(".")
    if base == "*" and ext and "*" not in ext:
        if from_ext_or_basename.get(ext.lower()) == language:
            del from_ext_or_basename[ext.lower()]
    elif "*" not in pattern:
        if from_ext_or_basename.get(pattern.lower()) == language:
            del from_ext_or_basename[pattern.lower()]


def parse_diffs(text):
    try:
        diffs = ast.literal_eval(text or "[]")
    except (ValueError, SyntaxError):
        return []
    return [tuple(d) for d in diffs if isinstance(d, (list, tuple)) and len(d) == 3]


def _diffs_text(prefs):
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    return prefs.get(DIFFS_PREF, "") or ""


def _tables_with_diffs(prefs=None):
    """_resetFileAssociationData: the factory tables with the user's diffs."""
    global _user_tables
    text = _diffs_text(prefs)
    if _user_tables[0] == text:
        return _user_tables[1]
    factory = _load()
    tables = tuple(dict(t) for t in factory)
    for action, pattern, language in parse_diffs(text):
        if action == "+":
            _add(tables, pattern, language)
        elif action == "-":
            _remove(tables, pattern, language)
    _user_tables = (text, tables)
    return tables


def factory_associations():
    return dict(_load()[0])


def associations(prefs=None):
    """getFileAssociations: sorted (pattern, language) pairs."""
    return sorted(_tables_with_diffs(prefs)[0].items())


def create_pref_string(pairs):
    """createFileAssociationPrefString: the diff against the factory set."""
    factory = set(factory_associations().items())
    current = set(pairs)
    additions = [("+", p, ln) for (p, ln) in current if (p, ln) not in factory]
    deletions = [("-", p, ln) for (p, ln) in factory if (p, ln) not in current]
    return repr(sorted(additions) + sorted(deletions))


def _load():
    global _tables
    if _tables is None:
        with open(PATH, encoding="utf-8") as f:
            data = json.load(f)
        tables = ({}, {}, {})
        for pattern, language in data["factory"].items():
            _add(tables, pattern, language)
        for language, info in sorted(data["languages"].items()):
            if info.get("defaultExtension", "").startswith("."):
                _add(tables, "*" + info["defaultExtension"], language, override=False)
        for language, info in sorted(data["languages"].items()):
            for pattern in info.get("extraFileAssociations", []):
                _add(tables, pattern, language, override=False)
        _tables = tables
    return _tables


def language_tables(prefs=None):
    """The association tables in effect, for suggest_language_for_file
    off the main thread (where the prefs are not to be read)."""
    return _tables_with_diffs(prefs)


def suggest_language_for_file(path, tables=None):
    """suggestLanguageForFile: Komodo's language name for a file name, or
    "" if it has no association. The longest compound extension wins
    ("foo.html.erb" tries "html.erb" before "erb"). tables: from
    language_tables(), else the current ones."""
    _from_pattern, from_ext_or_basename, from_other = tables if tables is not None else _tables_with_diffs()
    basename = os.path.basename(path).lower()
    parts = basename.split(".")[1:]
    exts = [".".join(parts[i:]) for i in range(len(parts))]
    for ext in exts:
        language = from_ext_or_basename.get(ext)
        if language is not None:
            return language
    language = from_ext_or_basename.get(basename)
    if language is not None:
        return language
    for pattern, language in from_other.items():
        if fnmatch.fnmatch(basename, pattern):
            return language
    return ""
