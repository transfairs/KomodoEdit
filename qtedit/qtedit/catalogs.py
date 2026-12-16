"""Code Intelligence API catalogs (koCatalogsTree.py, codeintel2's
CatalogsZone): the .cix files of Komodo's catalogs directory and of the
user's apicatalogs directory, the selected ones named in the pref
codeintel_selected_catalogs (the repr of a sorted list of names, or of
paths for unnamed ones).

qtedit's codeintel3 completes Python, JavaScript and Node.js; catalogs
for other languages are listed (as in Komodo) but have no effect.
"""
import ast
import glob
import os
import shutil
import xml.etree.ElementTree as ET

from qtedit import icons

PREF = "codeintel_selected_catalogs"
KOMODO_CATALOG_DIR = os.path.join(icons.KOMODO_ROOT, "src", "codeintel", "lib", "codeintel2", "catalogs")
# codeintel3's lang_python, lang_javascript and lang_nodejs (which
# reads the JavaScript catalogs too).
SUPPORTED_LANGS = {"Python", "JavaScript", "Node.js", "PHP", "Perl", "Ruby"}


# Called after catalog files were added or removed (the codeintel
# process rescans them).
listeners = []


def notify_changed():
    for listener in list(listeners):
        listener()


def user_catalog_dir():
    """<userDataDir>/apicatalogs (KoCodeIntelCatalogAdder)."""
    from qtedit.prefs import _prefs_file_path
    return os.path.join(os.path.dirname(_prefs_file_path()), "apicatalogs")


def catalog_dirs():
    return [user_catalog_dir(), KOMODO_CATALOG_DIR]


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


def available_catalogs(dirs=None):
    """CatalogsZone.avail_catalogs, as koCodeIntelService.available_catalogs
    hands them over: dicts of name, lang, description, cix_path and
    selection (the name, else the path)."""
    result = []
    for directory in dirs if dirs is not None else catalog_dirs():
        if not os.path.isdir(directory):
            continue
        for filename in sorted(os.listdir(directory)):
            if not filename.endswith(".cix"):
                continue
            cix_path = os.path.join(directory, filename)
            name = lang = description = None
            try:
                for _event, elem in ET.iterparse(cix_path, events=("start",)):
                    if elem.tag == "codeintel":
                        name = elem.get("name")
                        description = elem.get("description")
                    elif elem.tag == "file":
                        lang = elem.get("lang")
                        break
            except (ET.ParseError, OSError):
                continue
            if lang is None:
                continue
            name = name or os.path.splitext(filename)[0]
            result.append({"name": name, "lang": lang, "description": description or "",
                           "cix_path": cix_path, "selection": name or cix_path})
    return result


XML_CATALOGS_PREF = "xmlCatalogPaths"


def xml_catalogs(prefs):
    """koCodeIntel's xmlCatalogPaths observer: the user's XML catalogs
    (Preferences > XML Catalogs), the ones UDL languages bring (Komodo
    found those in its extensions' xmlcatalogs/ dirs) and Komodo's own
    root catalog, in that order."""
    paths = [p for p in (prefs.get(XML_CATALOGS_PREF) or "").split(os.pathsep) if p.strip()]
    paths += sorted(glob.glob(os.path.join(icons.KOMODO_ROOT, "build", "release", "udl", "build",
                                           "*", "xmlcatalogs", "catalog.xml")))
    paths.append(os.path.join(icons.KOMODO_ROOT, "src", "editor", "catalogs", "catalog.xml"))
    return paths


def selections(prefs):
    """The pref's list (koCatalogsTree.load evals it)."""
    try:
        value = ast.literal_eval(prefs.get(PREF, "[]") or "[]")
    except (ValueError, SyntaxError):
        return []
    return [str(v) for v in value] if isinstance(value, (list, tuple)) else []


def selection_string(names):
    """koCatalogsTree.save: repr of the sorted list."""
    return repr(sorted(names))


def is_removable(cix_path):
    """Only the user's own catalogs can be removed."""
    return os.path.dirname(_norm(cix_path)) == _norm(user_catalog_dir())


def add_catalogs(paths):
    """KoCodeIntelCatalogAdder: copies into the user's directory; the
    copies' paths, and the errors."""
    target_dir = user_catalog_dir()
    os.makedirs(target_dir, exist_ok=True)
    added, errors = [], []
    for path in paths:
        target = os.path.join(target_dir, os.path.basename(path))
        try:
            shutil.copy(path, target)
            added.append(target)
        except OSError as exc:
            errors.append(f"error adding `{path}' API catalog: {exc}")
    return added, errors


def remove_catalogs(paths):
    """KoCodeIntelCatalogRemover: deletes the user's catalog files."""
    removed, errors = [], []
    for path in paths:
        if not is_removable(path):
            errors.append(f"aborting attempt to remove API catalog not in user dir: `{path}'")
            continue
        try:
            os.remove(path)
            removed.append(path)
        except OSError as exc:
            errors.append(f"error removing `{path}' API catalog: {exc}")
    return removed, errors
