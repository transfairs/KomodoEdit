"""Komodo packages (.kpz) of projects and groups, after
koProjectPackageService (packageProject, packageParts, importPackage),
toolboxManager.p.js (exportItems, exportPackageItems) and partutils.js
(importFromPackage).

A .kpz is a zip holding a project file, package.kpf, and the files its
parts point at, by relative URLs:

- A package of parts (Export Package of a group or of a project's
  contents) keeps everything below a folder named after the package:
  <name>/package.kpf, <name>/<path relative to the parts' common folder>.
- A project package (Create Template From Project) keeps the project's
  folder layout at the top: package.kpf, the project's toolbox
  (.komodotools) and its files; a file from outside the project's
  folder goes in at the top under its own name.

Importing one into a group extracts it below the profile's extracted-kpz
folder and adds its parts there as a new group named after the package;
tools of an old (kpf_version 4) package go into the project's toolbox.
"""
import copy
import os
import tempfile
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
import zipfile

from qtedit.projects import model

PACKAGE_KPF = "package.kpf"
KPZ_EXTENSION = ".kpz"
EXTRACT_DIR_NAME = "extracted-kpz"
TOOLS_DIR = ".komodotools"
PART_TAGS = ("file", "folder", "livefolder")


class PackageError(Exception):
    pass


def kpz_path(path):
    """_packageParts: a package name gets .kpz unless it has it."""
    return path if KPZ_EXTENSION in path else path + KPZ_EXTENSION


def package_name(path):
    return os.path.splitext(os.path.basename(path))[0]


def walk(folders, files):
    """Every node of a part list, folders before their contents."""
    for folder in folders:
        yield folder
        yield from walk(folder.folders, folder.files)
    yield from files


def _local(node):
    return bool(node.url) and not model.is_remote_url(node.url)


def _absolute(node, base_dir):
    return os.path.normpath(os.path.join(base_dir, node.url.rstrip("/")))


def _relative(path, base_dir, is_folder):
    url = os.path.relpath(path, base_dir).replace(os.sep, "/")
    return url + "/" if is_folder else url


def _write_kpf(zf, arcname, name, folders, files, prefs=None):
    """The temporary project file the package carries, written into it."""
    with tempfile.TemporaryDirectory() as tmp:
        project = model.Project(path=os.path.join(tmp, PACKAGE_KPF), name=name, id=str(uuid.uuid4()),
                                folders=folders, files=files, raw_prefs=prefs or {})
        model.save_project(project)
        zf.write(project.path, arcname)


def _open_zip(path, overwrite):
    if os.path.exists(path):
        if not overwrite:
            raise PackageError("A package with the same name already exists at that location.")
        os.unlink(path)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED)


def package_items(items, path, overwrite=True):
    """packageParts: `items`, (project, group) pairs, a group None for a
    project's contents, as one package. Returns the package's path."""
    path = kpz_path(path)
    name = package_name(path)
    folders, files = [], []
    for project, group in items:
        parts = ([copy.deepcopy(group)], []) if group is not None else (
            copy.deepcopy(project.folders), copy.deepcopy(project.files))
        for node in walk(*parts):
            if _local(node):
                node.url = _absolute(node, project.base_dir) + ("/" if isinstance(node, model.ProjectFolder)
                                                                else "")
        folders += parts[0]
        files += parts[1]
    # The parts' common folder (newproject._relativeBasedir).
    dirs = [os.path.dirname(node.url.rstrip("/")) for node in walk(folders, files) if _local(node)]
    base = os.path.commonpath(dirs) if dirs else os.path.dirname(os.path.abspath(path))
    written = set()
    with _open_zip(path, overwrite) as zf:
        for node in walk(folders, files):
            if not _local(node):
                continue
            is_folder = isinstance(node, model.ProjectFolder)
            disk = node.url.rstrip("/")
            node.url = _relative(disk, base, is_folder)
            arcname = f"{name}/{node.url}"
            if not is_folder and os.path.isfile(disk) and arcname not in written:
                zf.write(disk, arcname)
                written.add(arcname)
        _write_kpf(zf, f"{name}/{PACKAGE_KPF}", name, folders, files)
    return path


def _archive_dir(zf, directory, root, written):
    for dirpath, dirnames, filenames in os.walk(directory):
        dirnames[:] = [d for d in dirnames if d not in (".svn", ".git", ".hg")]
        for filename in filenames:
            full = os.path.join(dirpath, filename)
            arcname = os.path.relpath(full, root).replace(os.sep, "/")
            if arcname not in written:
                zf.write(full, arcname)
                written.add(arcname)


def package_project(project, path, overwrite=True):
    """packageProject (saveProjectAsTemplate): the project, its toolbox
    and files, laid out as in its folder. Returns the package's path."""
    path = kpz_path(path)
    root = project.base_dir
    folders, files = copy.deepcopy(project.folders), copy.deepcopy(project.files)
    written = set()
    with _open_zip(path, overwrite) as zf:
        tools = os.path.join(root, TOOLS_DIR)
        if os.path.isdir(tools):
            _archive_dir(zf, tools, root, written)
        for node in walk(folders, files):
            if not _local(node):
                continue
            disk = _absolute(node, root)
            inside = disk == root or disk.startswith(root + os.sep)
            is_folder = isinstance(node, model.ProjectFolder)
            if not inside:
                # From elsewhere: at the top, under its own name.
                node.url = os.path.basename(disk) + ("/" if is_folder else "")
            if os.path.isfile(disk):
                arcname = node.url if not inside else os.path.relpath(disk, root).replace(os.sep, "/")
                if arcname not in written:
                    zf.write(disk, arcname)
                    written.add(arcname)
        _write_kpf(zf, PACKAGE_KPF, package_name(path), folders, files,
                   copy.deepcopy(project.raw_prefs))
    return path


# Reading a package's project file ---------------------------------------------

def _part_url(url, kpf_dir):
    """A part's URL in a kpf: a file:// URI, a remote one or a path
    relative to the kpf; the local ones as absolute paths."""
    if model.is_remote_url(url):
        return url
    if url.startswith("file:"):
        return os.path.normpath(urllib.parse.unquote(urllib.parse.urlparse(url).path))
    return os.path.normpath(os.path.join(kpf_dir, urllib.parse.unquote(url)))


def kpf_parts(text, kpf_dir):
    """The file and folder parts of a kpf, nested (kpf_version 5) or
    flat, children naming their parent by idref (kpf_version 4), as
    (folders, files) with absolute local URLs (a folder's ending in /).
    Folders holding nothing but tools (they go to the toolbox) are left
    out, and so is the package's own project file."""
    root = ET.fromstring(text)
    children = {}
    for element in root.iter():
        if element.get("idref") and element.tag != "preference-set":
            children.setdefault(element.get("idref"), []).append(element)

    def kids_of(element):
        return list(element) + children.get(element.get("id"), []) if element.get("id") else list(element)

    def has_tools(element, seen):
        for kid in kids_of(element):
            if kid.tag in ("folder", "livefolder"):
                if (kid.get("id") is None or kid.get("id") not in seen) and has_tools(kid, seen | {kid.get("id")}):
                    return True
            elif kid.tag not in PART_TAGS and kid.tag != "preference-set":
                return True
        return False

    def build(elements, seen):
        folders, files = [], []
        for element in elements:
            kids = kids_of(element)
            if element.tag == "file":
                url = _part_url(element.get("url", ""), kpf_dir)
                name = element.get("name") or os.path.basename(url.rstrip("/"))
                if name != PACKAGE_KPF:
                    files.append(model.ProjectFile(name=name, url=url))
            elif element.tag in ("folder", "livefolder"):
                if element.get("id") is not None and element.get("id") in seen:
                    continue
                sub_folders, sub_files = build([k for k in kids if k.tag in PART_TAGS],
                                               seen | {element.get("id")})
                if not (sub_folders or sub_files) and has_tools(element, seen | {element.get("id")}):
                    continue
                url = element.get("url", "")
                url = _part_url(url, kpf_dir).rstrip("/") + "/" if url else ""
                folders.append(model.ProjectFolder(name=element.get("name", ""), url=url,
                                                   folders=sub_folders, files=sub_files))
        return folders, files

    top = [e for e in root if e.tag in PART_TAGS and e.get("idref") in (None, root.get("id"))]
    return build(top, {root.get("id")})


def rebase(folders, files, base_dir):
    """Absolute local URLs made relative to a project's folder."""
    for node in walk(folders, files):
        if _local(node) and os.path.isabs(node.url):
            node.url = _relative(node.url.rstrip("/"), base_dir, isinstance(node, model.ProjectFolder))


# Importing ---------------------------------------------------------------------

def _extract(path, directory):
    """extractPackage: the files below `directory` (nothing outside it);
    returns the project file's path, package.kpf before any other kpf."""
    root = os.path.realpath(directory)
    kpfs = []
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            target = os.path.realpath(os.path.join(directory, info.filename))
            if not target.startswith(root + os.sep):
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as f:
                f.write(zf.read(info))
            if target.endswith(".kpf"):
                kpfs.append(target)
    kpf = next((k for k in kpfs if os.path.basename(k) == PACKAGE_KPF), kpfs[0] if kpfs else None)
    if kpf is None:
        raise PackageError(f"{os.path.basename(path)} has no {PACKAGE_KPF}.")
    return kpf


def import_package(path, project, group, extract_root):
    """importFromPackage: the package's parts in a new group, named
    after the package, in `group` (None: the project). Returns
    (the new group, {tool name: tool path})."""
    from qtedit import project_templates
    name = package_name(path)
    os.makedirs(extract_root, exist_ok=True)
    try:
        kpf = _extract(path, extract_root)
        temporary = True
    except zipfile.BadZipFile:
        kpf, temporary = path, False  # a kpf already, not a kpz
    with open(kpf, encoding="utf-8") as f:
        text = f.read()
    if temporary:
        os.unlink(kpf)
    try:
        folders, files = kpf_parts(text, os.path.dirname(kpf))
        _attrs, _prefs, tools = project_templates.parse_kpf(text)
    except ET.ParseError as exc:
        raise PackageError(f"{os.path.basename(path)}: {exc}") from exc
    rebase(folders, files, project.base_dir)
    new_group = model.ProjectFolder(name=name, folders=folders, files=files)
    (group.folders if group is not None else project.folders).append(new_group)
    model.save_project(project)
    tool_paths = {}
    if tools:
        tool_paths = project_templates.write_tools(tools, os.path.join(project.base_dir, TOOLS_DIR, name))
    # The extracted folder goes if it is empty.
    try:
        os.rmdir(os.path.join(extract_root, name))
    except OSError:
        pass
    return new_group, tool_paths


def export_as_project_file(project, group, path):
    """exportItems: a new project file holding a copy of the group, its
    URLs pointing at the same files, not importing live."""
    path = os.path.abspath(path)
    parts = copy.deepcopy(group)
    for node in walk([parts], []):
        if _local(node):
            node.url = _absolute(node, project.base_dir) + ("/" if isinstance(node, model.ProjectFolder) else "")
    rebase([parts], [], os.path.dirname(path))
    new = model.Project(path=path, name=os.path.basename(path), id=str(uuid.uuid4()), folders=[parts])
    model.set_project_pref(new, "import_live", False)
    model.save_project(new)
    return new
