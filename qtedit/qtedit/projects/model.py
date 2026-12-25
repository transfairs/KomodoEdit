"""Pure project data model -- no Qt, no XPCOM.

Format reference (not ported, just spec-compatible for the fields used
here): Komodo's legacy `.komodoproject` XML files, kpf_version 5 (see
src/samples/sample_project.p.komodoproject for a real minimal example, and
src/projects/koProject.p.py's `_serializeHeader` for the attribute layout
richer real-world .kpf fixtures use -- `<file url="relative/path"
name="..">`/`<folder url="relative/path/" name="..">...</folder>`, relative
URLs, plus an `<preference-set idref="...">` sibling). Komodo's own
`koProject.p.py` (~1981 LOC) mutates live XPCOM `koIPart` objects inline
while SAX-parsing and has no separable pure-logic core -- this is a
from-scratch reimplementation against a plain XML tree
(xml.etree.ElementTree), not a port.

The embedded `<preference-set>` is kept element by element (round-trips
losslessly, nested sets included); its scalar prefs are what
project_prefs() reads and set_project_pref() writes, the values a
project's PrefSet hands down to the files in it.

Deliberately not implemented here (see plan doc's Projects-MVP section):
continuous
live-folder import/sync (only a one-shot snapshot import), project-scoped
toolbox tools (`.komodotools/`, a Toolbox-module extension).
"""
import os
import re
import pathlib
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

PROJECT_EXTENSION = ".komodoproject"
KPF_VERSION = "5"

# One-shot snapshot import skips these -- same spirit as the
# import_exclude_matches defaults in the real sample_project.p.komodoproject,
# just as a fixed list rather than configurable glob patterns.
IMPORT_SKIP_NAMES = {
    ".git", ".hg", ".bzr", ".svn", "__pycache__", "node_modules",
    ".DS_Store", ".komodotools",
}
IMPORT_SKIP_SUFFIXES = (".pyc", ".pyo", "~", ".bak", ".tmp")


@dataclass
class ProjectFile:
    name: str
    url: str  # path relative to the project file's directory, or a remote URI


@dataclass
class ProjectFolder:
    name: str
    url: str = ""  # relative disk path for an imported folder; "" for a virtual group
    folders: list = field(default_factory=list)  # list[ProjectFolder]
    files: list = field(default_factory=list)  # list[ProjectFile]


@dataclass
class Project:
    path: str  # absolute path to the .komodoproject file
    name: str
    id: str
    folders: list = field(default_factory=list)  # list[ProjectFolder]
    files: list = field(default_factory=list)  # list[ProjectFile]
    # The <preference-set>'s children by id, as ET.Elements.
    raw_prefs: dict = field(default_factory=dict)

    @property
    def base_dir(self):
        return os.path.dirname(self.path)


_SCALAR_TAGS = ("string", "long", "double", "boolean")
# koXMLPrefs._xmlencode %-escapes control characters and "%".
_PCT_CHARS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f%]")


def _decode(elem, base_dir):
    text = elem.text or ""
    if elem.tag == "string":
        text = urllib.parse.unquote(text)
        relative = elem.get("relative")
        if relative == "path" and base_dir:
            text = os.path.normpath(os.path.join(base_dir, text))
        elif relative == "url" and base_dir:
            text = urllib.parse.urljoin(pathlib.Path(base_dir).as_uri().rstrip("/") + "/", text)
        return text
    text = text.strip()
    if elem.tag == "long":
        return int(text)
    if elem.tag == "double":
        return float(text)
    try:  # _convert_boolean
        return bool(int(text))
    except ValueError:
        return text.lower() == "true"


def project_prefs(project):
    """The project's own scalar prefs, typed (koXMLPrefs' _ds_*)."""
    values = {}
    for pref_id, elem in project.raw_prefs.items():
        if elem.tag not in _SCALAR_TAGS:
            continue
        if elem.tag != "string" and not (elem.text or "").strip():
            continue  # "pretending it doesnt exist"
        try:
            values[pref_id] = _decode(elem, project.base_dir)
        except ValueError:
            continue
    return values


def _encode(name, value):
    if isinstance(value, bool):
        elem = ET.Element("boolean", {"id": name})
        elem.text = str(int(value))
    elif isinstance(value, int):
        elem = ET.Element("long", {"id": name})
        elem.text = str(value)
    elif isinstance(value, float):
        elem = ET.Element("double", {"id": name})
        elem.text = repr(value)
    else:
        elem = ET.Element("string", {"id": name})
        elem.text = _PCT_CHARS.sub(lambda m: "%%%02x" % ord(m.group(0)), str(value))
    return elem


def set_project_pref(project, name, value):
    """Store a scalar pref (None deletes it). Returns whether it changed."""
    old = project.raw_prefs.get(name)
    if value is None:
        if old is None:
            return False
        del project.raw_prefs[name]
        return True
    if old is not None and old.tag in _SCALAR_TAGS:
        try:
            if _decode(old, project.base_dir) == value and type(_decode(old, project.base_dir)) is type(value):
                return False
        except ValueError:
            pass
    project.raw_prefs[name] = _encode(name, value)
    return True


def import_dir(project):
    """koProject.get_importDirectoryURI: the import_dirname pref (the
    "Project base directory"), else the project file's directory."""
    return project_prefs(project).get("import_dirname") or project.base_dir


def contains_path(project, path):
    """koProject.belongsToProject: a listed file, or anything under the
    project's directory or one of its folders."""
    path = os.path.abspath(path)
    base = project.base_dir
    roots = [base, import_dir(project)]

    def visit(folders):
        for folder in folders:
            if folder.url and not is_remote_url(folder.url):
                roots.append(os.path.normpath(os.path.join(base, folder.url)))
            visit(folder.folders)
    visit(project.folders)
    for root in roots:
        root = os.path.abspath(root)
        if path == root or path.startswith(root.rstrip(os.sep) + os.sep):
            return True

    def files(folders, listed):
        for folder in folders:
            listed.extend(folder.files)
            files(folder.folders, listed)
        return listed
    return any(not is_remote_url(f.url) and os.path.abspath(os.path.join(base, f.url)) == path
               for f in files(project.folders, list(project.files)))


def create_project(path, name):
    project = Project(path=path, name=name, id=str(uuid.uuid4()))
    save_project(project)
    return project


def _parse_folder(elem, base_dir):
    folder = ProjectFolder(name=elem.get("name", ""), url=elem.get("url", ""))
    for child in elem:
        if child.tag == "file":
            folder.files.append(
                ProjectFile(name=child.get("name", ""), url=child.get("url", ""))
            )
        elif child.tag == "folder":
            folder.folders.append(_parse_folder(child, base_dir))
    return folder


def load_project(path):
    tree = ET.parse(path)
    root = tree.getroot()
    project = Project(
        path=path,
        name=root.get("name", os.path.basename(path)),
        id=root.get("id", str(uuid.uuid4())),
    )
    for child in root:
        if child.tag == "preference-set":
            project.raw_prefs = {pref.get("id"): pref for pref in child if pref.get("id")}
        elif child.tag == "file":
            project.files.append(
                ProjectFile(name=child.get("name", ""), url=child.get("url", ""))
            )
        elif child.tag == "folder":
            project.folders.append(_parse_folder(child, project.base_dir))
    return project


def _write_folder(parent_elem, folder):
    folder_elem = ET.SubElement(
        parent_elem, "folder", {"name": folder.name, "url": folder.url}
    )
    for sub in folder.folders:
        _write_folder(folder_elem, sub)
    for file in folder.files:
        ET.SubElement(folder_elem, "file", {"name": file.name, "url": file.url})


def save_project(project):
    root = ET.Element(
        "project", {"id": project.id, "kpf_version": KPF_VERSION, "name": project.name}
    )
    if project.raw_prefs:
        prefset_elem = ET.SubElement(root, "preference-set", {"idref": project.id})
        # koPreferenceSetBase.serialize writes them sorted.
        for pref_id in sorted(project.raw_prefs):
            prefset_elem.append(project.raw_prefs[pref_id])
    for folder in project.folders:
        _write_folder(root, folder)
    for file in project.files:
        ET.SubElement(root, "file", {"name": file.name, "url": file.url})

    ET.indent(root, space="  ")
    tree = ET.ElementTree(root)
    with open(project.path, "wb") as f:
        f.write(b'<?xml version="1.0" encoding="UTF-8"?>\n')
        f.write(b"<!-- Komodo Project File - DO NOT EDIT -->\n")
        tree.write(f, encoding="utf-8")


def is_remote_url(url):
    """A remote file's URI (koIPart url "sftp://..."), kept as it is."""
    return bool(re.match(r"^(ftp|ftps|sftp|scp)://", url or "", re.I))


def file_path(project, node):
    """The disk path (or remote URI) of a file or folder node."""
    if is_remote_url(node.url):
        return node.url
    return os.path.normpath(os.path.join(project.base_dir, node.url))


def relative_url(path, base_dir):
    """`path` as a project url: relative to base_dir with forward slashes,
    as Komodo wrote them; absolute where there is no relative path (on
    another Windows drive)."""
    try:
        return os.path.relpath(path, base_dir).replace(os.sep, "/")
    except ValueError:
        return path.replace(os.sep, "/")


def add_file(project, abs_path, parent=None):
    """addExistingFile / addRemoteFile: into the project, or into a
    group (`parent`)."""
    if is_remote_url(abs_path):
        name, url = abs_path.rstrip("/").rsplit("/", 1)[-1], abs_path
    else:
        name, url = os.path.basename(abs_path), relative_url(abs_path, project.base_dir)
    (parent.files if parent is not None else project.files).append(ProjectFile(name=name, url=url))
    save_project(project)


def add_group(project, name, parent=None):
    (parent.folders if parent is not None else project.folders).append(ProjectFolder(name=name))
    save_project(project)


def _should_skip(name):
    if name in IMPORT_SKIP_NAMES:
        return True
    return any(name.endswith(suffix) for suffix in IMPORT_SKIP_SUFFIXES)


def _snapshot_folder(abs_dir, base_dir):
    folder = ProjectFolder(
        name=os.path.basename(abs_dir),
        url=relative_url(abs_dir, base_dir) + "/",
    )
    for entry in sorted(os.listdir(abs_dir)):
        if _should_skip(entry):
            continue
        full_path = os.path.join(abs_dir, entry)
        if os.path.isdir(full_path):
            folder.folders.append(_snapshot_folder(full_path, base_dir))
        else:
            folder.files.append(
                ProjectFile(name=entry, url=relative_url(full_path, base_dir))
            )
    return folder


def import_folder_snapshot(project, abs_dir, parent=None):
    """One-shot recursive import of an existing directory's contents as
    explicit project members -- not a live/continuously-synced folder, see
    module docstring."""
    (parent.folders if parent is not None else project.folders).append(
        _snapshot_folder(abs_dir, project.base_dir))
    save_project(project)


def _snapshot_remote_folder(uri, list_dir):
    folder = ProjectFolder(name=uri.rstrip("/").rsplit("/", 1)[-1], url=uri.rstrip("/") + "/")
    for name, is_dir in sorted(list_dir(uri)):
        if _should_skip(name):
            continue
        child = uri.rstrip("/") + "/" + urllib.parse.quote(name)
        if is_dir:
            folder.folders.append(_snapshot_remote_folder(child, list_dir))
        else:
            folder.files.append(ProjectFile(name=name, url=child))
    return folder


def import_remote_folder(project, uri, list_dir, parent=None):
    """addRemoteFolder: the remote folder's contents as of now;
    list_dir(uri) gives (name, is_dir) pairs."""
    folder = _snapshot_remote_folder(uri, list_dir)
    (parent.folders if parent is not None else project.folders).append(folder)
    save_project(project)
    return folder


def remove_node(project, node):
    """Remove a ProjectFile/ProjectFolder from wherever it lives in the
    tree (top level or nested inside a folder). No-op if not found."""
    if _remove_from(project.files, project.folders, node):
        save_project(project)


def _remove_from(files, folders, node):
    # Identity comparison, not `in`/`.remove()` (dataclass `==` is by value,
    # and two distinct nodes can have identical name+url).
    for i, f in enumerate(files):
        if f is node:
            del files[i]
            return True
    for i, sub in enumerate(folders):
        if sub is node:
            del folders[i]
            return True
        if _remove_from(sub.files, sub.folders, node):
            return True
    return False


SAMPLES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))), "src", "samples")


def install_samples(dest_dir, src_dir=SAMPLES_DIR):
    """koInitService.installSamples(force): Komodo's samples, with the
    build's ".p" (preprocessed) infix dropped from their names."""
    import shutil
    if os.path.exists(dest_dir):
        shutil.rmtree(dest_dir)
    os.makedirs(dest_dir)
    for name in sorted(os.listdir(src_dir)):
        src = os.path.join(src_dir, name)
        if name == "Conscript" or os.path.isdir(src):
            continue  # the sample tools go to the toolbox, not here
        shutil.copyfile(src, os.path.join(dest_dir, name.replace(".p.", ".")))
