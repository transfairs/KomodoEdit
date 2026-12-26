"""What the Toolbox panel does to its files (toolbox2_command.p.js with
koToolbox2.py, koToolbox2HTreeView.py and koTools.py): containers of
the three kinds (folder, custom menu, custom toolbar, told apart by their
.folderdata), sorting and filtering the tree, renaming, pasting, saving
copies, zipping, and importing tools: files, a folder, a zip file or a
Komodo 5 package (.kpz, koMigrateV5Toolboxes.expand_toolbox).
"""
import json
import os
import re
import shutil
import tempfile
import zipfile
import xml.etree.ElementTree as ET

from qtedit.toolbox.model import CLEAN_EXTENSION, ITEM_EXTENSION, _read_data, unique_item_path

FOLDER = "folder"
MENU = "menu"
TOOLBAR = "toolbar"
CONTAINER_TYPES = (FOLDER, MENU, TOOLBAR)
URL = "URL"
FOLDER_DATA = ".folderdata"  # koToolbox2.UI_FOLDER_FILENAME

SORT_NATURAL = "natural"
SORT_ASCENDING = "ascending"
SORT_DESCENDING = "descending"
SORT_PREF = "toolbox_sortDirection"


class ToolboxError(Exception):
    pass


# Containers ------------------------------------------------------------

def folder_data(path):
    """A folder's .folderdata ({} without one)."""
    try:
        with open(os.path.join(path, FOLDER_DATA), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def container_type(path):
    kind = folder_data(path).get("type")
    return kind if kind in CONTAINER_TYPES else FOLDER


def create_container(parent, name, kind=FOLDER):
    """add_folder / addMenu / addToolbar: a new folder under a free
    name; a custom menu (accesskey, priority 100) or toolbar (priority
    100) gets its .folderdata (_KoComplexContainer.saveNewToolToDisk)."""
    path = unique_item_path(parent, name, ext="")
    os.makedirs(path)
    data = {"name": name, "type": kind}
    if kind == MENU:
        data.update(accesskey="", priority=100)
    elif kind == TOOLBAR:
        data["priority"] = 100
    if kind != FOLDER or name != os.path.basename(path):
        with open(os.path.join(path, FOLDER_DATA), "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    return path


def set_folder_data(path, fields):
    """A container's .folderdata fields changed (properties, renames)."""
    data = folder_data(path)
    data.setdefault("name", os.path.basename(path))
    data.setdefault("type", FOLDER)
    data.update(fields)
    with open(os.path.join(path, FOLDER_DATA), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def in_menu_or_toolbar(path, root):
    """partAcceptsMenuToolbar's opposite: `path` is (in) a custom menu
    or toolbar below `root`."""
    path = os.path.abspath(path)
    root = os.path.abspath(root)
    while path.startswith(root) and path != root:
        if os.path.isdir(path) and container_type(path) in (MENU, TOOLBAR):
            return True
        path = os.path.dirname(path)
    return False


# Sorting and filtering (koToolbox2HTreeView) ----------------------------

def sort_key(direction):
    """_compareChildNode for (name, is_container) pairs: natural order
    puts containers first, then sorts by name like ascending."""
    def key(entry):
        name, is_container = entry
        if direction == SORT_NATURAL:
            return (not is_container, name.lower())
        return name.lower()
    return key


def sort_entries(entries, direction, name=lambda e: e[0], is_container=lambda e: e[1]):
    pairs = sorted(entries, key=lambda e: sort_key(direction)((name(e), is_container(e))),
                   reverse=direction == SORT_DESCENDING)
    return pairs


def name_matches(name, pattern):
    """getHierarchyMatch: `name like %pattern%` (case-insensitive)."""
    return pattern.lower() in name.lower()


# Renaming (koTools._renameObject) ---------------------------------------

def rename(path, new_name):
    """The tool's file (or folder) renamed after the new name, made
    unique, and its name field updated. Returns the new path."""
    if not new_name or not new_name.strip():
        raise ToolboxError("The tool name can't be empty")
    parent = os.path.dirname(path.rstrip(os.sep))
    if os.path.isdir(path):
        new_path = unique_item_path(parent, new_name, ext="")
        if os.path.normcase(new_path) != os.path.normcase(path):
            os.rename(path, new_path)
        if os.path.exists(os.path.join(new_path, FOLDER_DATA)) or new_name != os.path.basename(new_path):
            set_folder_data(new_path, {"name": new_name})
        return new_path
    ext = CLEAN_EXTENSION if path.endswith(CLEAN_EXTENSION) else ITEM_EXTENSION
    new_path = unique_item_path(parent, new_name, ext=ext)
    os.rename(path, new_path)
    set_tool_name(new_path, new_name)
    return new_path


def set_tool_name(path, name):
    """koToolbox2.updateToolName."""
    if path.endswith(CLEAN_EXTENSION):
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines(keepends=True)
        for num, line in enumerate(lines[:2]):
            at = line.lower().find("komodo tool: ")
            if at != -1:
                lines[num] = line[:at + len("komodo tool: ")] + name + "\n"
                break
        with open(path, "w", encoding="utf-8") as f:
            f.write("".join(lines))
        return
    try:
        data = _read_data(path) or {}
    except (OSError, ValueError):
        return
    data["name"] = name
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# Copying and moving ------------------------------------------------------

def suggested_copy_name(name, target_dir):
    """_getNewSuggestedName: "x.komodotool" -> "x_Copy.komodotool",
    then "_Copy_2", ...: (new name, selection start, selection end)."""
    copy = "_Copy"
    pattern = re.compile(r"^(.*?)(?:(" + copy + r")(?:_(\d+))?)?(\..*)?$")
    match = pattern.match(name)
    for _ in range(1000):
        stem, has_copy, number, ext = match.group(1), match.group(2), match.group(3), match.group(4) or ""
        if number is not None:
            new_name = f"{stem}{has_copy}_{int(number) + 1}{ext}"
        elif has_copy is not None:
            new_name = f"{stem}{has_copy}_2{ext}"
        else:
            new_name = f"{stem}{copy}{ext}"
        if not os.path.exists(os.path.join(target_dir, new_name)):
            return new_name, len(stem), len(new_name) - len(ext)
        match = pattern.match(new_name)
    return new_name, len(stem), len(new_name) - len(ext)


def _inside(path, folder):
    folder = os.path.abspath(folder).rstrip(os.sep) + os.sep
    return os.path.abspath(path).startswith(folder)


def paste(paths, target_dir, copying, new_name=None):
    """pasteItemsIntoTarget / copyItemIntoTargetWithNewName: the tools
    and folders copied (or moved) into `target_dir`; a folder never goes
    into itself. Returns the new paths."""
    done = []
    for path in paths:
        if not os.path.exists(path):
            continue
        if os.path.isdir(path) and (_inside(target_dir, path)
                                    or os.path.abspath(target_dir) == os.path.abspath(path)):
            continue
        destination = os.path.join(target_dir, new_name or os.path.basename(path.rstrip(os.sep)))
        if os.path.abspath(destination) == os.path.abspath(path):
            continue
        if os.path.isdir(path):
            shutil.copytree(path, destination, dirs_exist_ok=True)
            if not copying:
                shutil.rmtree(path)
        elif copying:
            shutil.copy(path, destination)
            if new_name:
                set_tool_name(destination, os.path.splitext(new_name)[0])
        else:
            shutil.move(path, destination)
        done.append(destination)
    return done


def save_as(paths, target):
    """saveToolsAs_aux: one tool to the file `target`, or several (or
    folders) into the folder `target`. Returns (files, folders) copied
    and the sources that would overwrite something there."""
    if len(paths) == 1 and os.path.isfile(paths[0]) and not os.path.isdir(target):
        shutil.copy(paths[0], target)
        return 1, 0, []
    files = folders = 0
    clashes = []
    for path in paths:
        destination = os.path.join(target, os.path.basename(path.rstrip(os.sep)))
        if os.path.exists(destination):
            clashes.append(path)
            continue
        if os.path.isdir(path):
            shutil.copytree(path, destination)
            folders += 1
        else:
            shutil.copy(path, destination)
            files += 1
    return files, folders, clashes


def overwrite(paths, target):
    """The clashing sources of save_as, copied over."""
    files = folders = 0
    for path in paths:
        destination = os.path.join(target, os.path.basename(path.rstrip(os.sep)))
        if os.path.isdir(path):
            shutil.copytree(path, destination, dirs_exist_ok=True)
            folders += 1
        else:
            shutil.copy(path, destination)
            files += 1
    return files, folders


# Zip files (zipSelectionToFile, _importZippedFiles) ---------------------

def export_zip(paths, target):
    """The tools and folders, each with its path from its parent, in a
    new zip file. Returns how many files went in."""
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in paths:
            path = path.rstrip(os.sep)
            root_len = len(os.path.dirname(path)) + 1
            if os.path.isfile(path):
                zf.write(path, path[root_len:])
                count += 1
                continue
            for folder, dirs, names in os.walk(path):
                dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(folder, d))]
                for name in sorted(names):
                    full = os.path.join(folder, name)
                    zf.write(full, full[root_len:])
                    count += 1
    return count


_UP_DIR_RE = re.compile(r"(?:^|[/\\])\.\.(?:$|[/\\])")


def _extract_tools(zip_path, target_dir):
    """The zip file's tools and folders into `target_dir`; names that
    would leave it are skipped."""
    with zipfile.ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if _UP_DIR_RE.search(name) or os.path.isabs(name) or name.startswith(("/", "\\")):
                continue
            destination = os.path.join(target_dir, name)
            if name.endswith("/"):
                os.makedirs(destination, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            with zf.open(name) as src, open(destination, "wb") as dst:
                shutil.copyfileobj(src, dst)


def import_files(parent, paths):
    """importFiles: tool files copied in, zip files unpacked; anything
    else is skipped. Returns the paths that were skipped."""
    skipped = []
    for path in paths:
        if path.endswith((ITEM_EXTENSION, CLEAN_EXTENSION)):
            shutil.copy(path, os.path.join(parent, os.path.basename(path)))
        elif path.lower().endswith(".zip"):
            _extract_tools(path, parent)
        else:
            skipped.append(path)
    return skipped


def import_directory(parent, folder):
    """importDirectory: the folder copied in (merged with one of the
    same name)."""
    destination = os.path.join(parent, os.path.basename(folder.rstrip(os.sep)))
    shutil.copytree(folder, destination, dirs_exist_ok=True)
    return destination


# Framework toolboxes (importFramework_<name>, importFramework_common):
# the tools Komodo IDE shipped in src/tools/<name>, offered in the Import
# menus as "<name> Tools", in toolboxPanel.p.xul's order.
FRAMEWORK_ORDER = ("Django", "Flask", "Rails", "Drupal", "WordPress", "Laravel")
_framework_tools = {}  # name -> (label, folder)


def register_framework_tools(name, label, folder):
    _framework_tools[name] = (label, folder)


def framework_tools():
    """[(name, label, folder)] of the registered framework toolboxes."""
    def order(name):
        return (FRAMEWORK_ORDER.index(name) if name in FRAMEWORK_ORDER else len(FRAMEWORK_ORDER), name)
    return [(name,) + _framework_tools[name] for name in sorted(_framework_tools, key=order)]


def import_framework(name, destination):
    """importFramework_common: the framework's tool folder copied into
    `destination` (merged with one of the same name)."""
    if name not in _framework_tools:
        raise ToolboxError(f"There are no {name} tools.")
    return import_directory(destination, _framework_tools[name][1])


# Komodo 5 packages (importV5Package, koMigrateV5Toolboxes) -------------

def import_v5_package(parent, kpz_path):
    """The .kpf in the .kpz expanded into tools, in a folder named after
    the package (its "Project" wrapper skipped), copied into `parent`."""
    with tempfile.TemporaryDirectory() as tmp:
        kpf = None
        with zipfile.ZipFile(kpz_path) as zf:
            for name in zf.namelist():
                if os.path.splitext(name)[1] == ".kpf":
                    kpf = os.path.join(tmp, "package.kpf")
                    with zf.open(name) as src, open(kpf, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    break
        if kpf is None:
            raise ToolboxError(f"No Komodo package file (.kpf) in {kpz_path}")
        name = os.path.splitext(os.path.basename(kpz_path))[0]
        tools_dir = os.path.join(tmp, "tools")
        expand_v5_toolbox(kpf, tools_dir, name)
        top = os.path.join(tools_dir, name)
        children = os.listdir(top)
        source = top
        if len(children) == 1 and os.path.isdir(os.path.join(top, children[0])):
            candidate = os.path.join(top, children[0])
            if children[0].lower() != "project":
                inner = os.listdir(candidate)
                if len(inner) == 1 and inner[0].lower() == "project" \
                        and os.path.isdir(os.path.join(candidate, inner[0])):
                    candidate = os.path.join(candidate, inner[0])
            source = candidate
        elif "Project" in children and os.path.isdir(os.path.join(top, "Project")):
            source = os.path.join(top, "Project")
        destination = os.path.join(parent, os.path.basename(source))
        if os.path.basename(source).lower() == "project":
            destination = os.path.join(parent, name)
        shutil.copytree(source, destination, dirs_exist_ok=True)
        return destination


def _unescape_whitespace(text):
    """unescapeWhitespace: kpf_version <= 3 macros and snippets."""
    out, i = [], 0
    while i < len(text):
        if text[i] == "\\" and i + 1 < len(text) and text[i + 1] in "nt\\":
            out.append({"n": "\n", "t": "\t", "\\": "\\"}[text[i + 1]])
            i += 2
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _lines(value):
    lines = re.split(r"\r?\n", value)
    if lines and not lines[-1]:
        del lines[-1]
    if lines and not lines[0]:
        del lines[0]
    return lines


def expand_v5_toolbox(kpf_path, outdir, dirname):
    """koMigrateV5Toolboxes.expand_toolbox: the kpf's parts, linked by
    idref, as a folder tree of tools under outdir/dirname. Returns the
    parts that have no Komodo 6 counterpart."""
    root = ET.parse(kpf_path).getroot()
    version = int(root.get("kpf_version") or 5)
    elements = {}
    children = {}
    top = None
    for elt in root.iter():
        if elt.tag == "preference-set" or elt.get("id") is None:
            continue
        elements[elt.get("id")] = elt
        idref = elt.get("idref")
        if idref is None:
            if top is None:
                top = elt
        else:
            children.setdefault(idref, []).append(elt)
    obsolete = []

    def unique(folder, name, ext):
        base = unique_item_path(folder, name, ext)
        return base

    def attributes(elt):
        return {k: v for k, v in elt.attrib.items() if k not in ("id", "idref")}

    def write_item(folder, elt, data):
        path = unique(folder, elt.get("name") or "tool", ITEM_EXTENSION)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=True, indent=2)

    def expand(elt, folder):
        tag = elt.tag
        kids = children.get(elt.get("id"), [])
        if tag == "project":
            for kid in kids:
                expand(kid, folder)
        elif tag in ("folder", "menu", "toolbar"):
            info = {"name": elt.get("name", ""), "type": tag}
            props = {"menu": ("accesskey", "priority"), "toolbar": ("priority",)}.get(tag, ())
            info.update({p: elt.get(p) for p in props if elt.get(p) is not None})
            if tag != "folder":
                info["children"] = [k.get("name") for k in kids]
            path = unique(folder, elt.get("name") or tag, "")
            os.makedirs(path, exist_ok=True)
            with open(os.path.join(path, FOLDER_DATA), "w", encoding="utf-8") as f:
                json.dump(info, f)
            for kid in kids:
                expand(kid, path)
        elif tag in ("webservice", "file", "livefolder", "changelist"):
            obsolete.append((tag, elt.get("name")))
        elif tag == "DirectoryShortcut":
            data = {"type": "macro", **attributes(elt)}
            data.update(language="JavaScript", trigger_enabled="0", rank="100", type="macro")
            data["value"] = [data.pop("url", "")]
            write_item(folder, elt, data)
        else:
            data = {"type": tag, **attributes(elt)}
            if "url" in data and tag == "template":
                payload = data.pop("url")
            else:
                payload = (elt.text or "") + (elt.tail or "")
                if version <= 3 and tag in ("macro", "snippet"):
                    payload = _unescape_whitespace(payload)
            data["value"] = _lines(payload.strip() if tag == "template" else payload)
            write_item(folder, elt, data)

    target = os.path.join(outdir, dirname)
    os.makedirs(target, exist_ok=True)
    if top is not None:
        expand(top, target)
    return obsolete
