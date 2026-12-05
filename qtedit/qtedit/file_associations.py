"""Komodo's language-from-filename lookup (koLanguageRegistryService in
src/languages/koLanguage.py), from the snapshot that
tools/extract_komodo_file_associations.py takes of an installed Komodo.

Associations come from factoryFileAssociations, then, where a pattern isn't
taken yet, each language's defaultExtension ("*" + ext) and
extraFileAssociations. The user-level 'fileAssociationDiffs' pref has no
qtedit equivalent yet.
"""
import fnmatch
import json
import os

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    "skin", "komodo12", "file_associations.json")

_tables = None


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


def suggest_language_for_file(path):
    """suggestLanguageForFile: Komodo's language name for a file name, or
    "" if it has no association. The longest compound extension wins
    ("foo.html.erb" tries "html.erb" before "erb")."""
    _from_pattern, from_ext_or_basename, from_other = _load()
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
