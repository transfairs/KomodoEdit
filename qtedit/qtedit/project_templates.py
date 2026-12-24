"""Project > New From Template: Komodo's project templates, .kpz packages
(koTemplateService?type=project, projectManager.newProjectFromTemplate,
koProjectPackageService.newProjectFromPackage).

A .kpz is a zip with the project file package.kpf (kpf_version 4) and,
maybe, files that go next to the new project. The kpf's tools
(snippets, macros, commands, in folders) become the new project's
toolbox (.komodotools, as Komodo 6 moved them) and its preference-set
the project's prefs. Afterwards its "oncreate" macro runs.

The menu lists the templates of the active add-ons (extensions'
project-templates folders) and then, after a separator, the user's
(<profile>/project-templates).
"""
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile

from qtedit.toolbox import model as toolbox_model

USER_DIR_NAME = "project-templates"
PACKAGE_KPF = "package.kpf"
TOOL_TAGS = ("snippet", "macro", "command", "template", "URL")
ONCREATE = "oncreate"


class TemplateError(Exception):
    pass


def user_dir():
    from qtedit.addons import _config_dir
    return os.path.join(_config_dir(), USER_DIR_NAME)


def _kpz_below(dirname):
    """walkFuncForKPZOnly."""
    found = []
    for name in sorted(os.listdir(dirname)):
        path = os.path.join(dirname, name)
        if name.endswith(".kpz") and os.path.isfile(path):
            found.append(path)
        elif os.path.isdir(path):
            found += _kpz_below(path)
    return found


def _kpz_in_subdirs(dirname):
    """walkFuncForKPZ + _getLeaves: the .kpz files in dirname's folders
    (not dirname itself)."""
    if not os.path.isdir(dirname):
        return []
    found = []
    for name in sorted(os.listdir(dirname)):
        path = os.path.join(dirname, name)
        if os.path.isdir(path):
            found += _kpz_below(path)
    return found


def _sort_paths(paths):
    """_sortPaths: by name, a number in it compared as a number."""
    pattern = re.compile(r"([\W\D]*\w*)(\d*)(.*)")

    def key(path):
        m = pattern.match(os.path.basename(path))
        return (m.group(1).lower(), int(m.group(2) or "0"), m.group(3).lower(), path)
    return sorted(paths, key=key)


def template_tree(addon_dirs, user_templates_dir=None):
    """getJSONTree: [the add-ons' templates, the user's]."""
    system = []
    for directory in addon_dirs:
        system += _kpz_in_subdirs(directory)
    user = _kpz_in_subdirs(user_templates_dir) if user_templates_dir else []
    return [_sort_paths(system), _sort_paths(user)]


def template_label(path):
    """loadTemplateMenuItems: the file name without its extension."""
    base = os.path.basename(path)
    dot = base.rfind(".")
    return base[:dot] if dot > 0 else base


# The package -----------------------------------------------------------------

def read_package(path, with_dir=False):
    """(the package.kpf text, {other file name: bytes}), and with
    `with_dir` the kpf's folder in the package ("" at the top). A file
    that isn't a zip is taken as the kpf itself (_importPackage)."""
    kpf_dir = ""
    try:
        with zipfile.ZipFile(path) as zf:
            names = [i.filename for i in zf.infolist() if not i.is_dir()]
            # package.kpf, else (extractPackage) the first .kpf.
            kpf_name = next((n for n in names if os.path.basename(n) == PACKAGE_KPF),
                            next((n for n in names if n.endswith(".kpf")), None))
            kpf = None
            files = {}
            for name in names:
                data = zf.read(name)
                if name == kpf_name:
                    kpf = data.decode("utf-8")
                    kpf_dir = os.path.dirname(name)
                else:
                    files[name] = data
    except zipfile.BadZipFile:
        with open(path, encoding="utf-8") as f:
            kpf, files = f.read(), {}
    else:
        if kpf is None:
            raise TemplateError(f"{os.path.basename(path)} has no {PACKAGE_KPF}.")
    return (kpf, files, kpf_dir) if with_dir else (kpf, files)


def parse_kpf(text):
    """(root project attributes, {pref id: value}, tree): tree is a list
    of ("folder", name, children) and ("tool", attributes, lines)."""
    root = ET.fromstring(text)
    project_id = root.get("id")
    children = {}  # idref -> [element]
    prefs = {}
    for element in root:
        if element.tag == "preference-set":
            if element.get("idref") == project_id:
                for pref in element:
                    if pref.get("id"):
                        prefs[pref.get("id")] = _pref_value(pref)
            continue
        children.setdefault(element.get("idref"), []).append(element)

    def build(parent_id, seen):
        result = []
        for element in children.get(parent_id, []):
            if element.tag == "folder":
                if element.get("id") in seen:
                    continue
                result.append(("folder", element.get("name", ""),
                               build(element.get("id"), seen | {element.get("id")})))
            elif element.tag in TOOL_TAGS:
                attrs = {k: v for k, v in element.attrib.items() if k not in ("id", "idref")}
                attrs["type"] = element.tag
                result.append(("tool", attrs, _tool_lines(element)))
        return result
    return dict(root.attrib), prefs, build(project_id, {project_id})


def _tool_lines(element):
    """koMigrateV5Toolboxes.expandItem: the text (and tail) as lines,
    without an empty first or last one."""
    lines = re.split(r"\r?\n", (element.text or "") + (element.tail or ""))
    if len(lines) > 1 and not lines[-1]:
        del lines[-1]
    if len(lines) > 1 and not lines[0]:
        del lines[0]
    return lines


def _pref_value(element):
    text = element.text or ""
    if element.tag == "boolean":
        return text.strip() in ("1", "true")
    if element.tag == "long":
        try:
            return int(text)
        except ValueError:
            return 0
    if element.tag == "double":
        try:
            return float(text)
        except ValueError:
            return 0.0
    return text


def _safe_name(name):
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip() or "tool"


def write_tools(tree, folder):
    """koToolbox2's tool files for the kpf's parts: a folder per folder,
    a .komodotool (JSON, value as lines) per tool. Returns the paths of
    the tools, by name."""
    paths = {}
    os.makedirs(folder, exist_ok=True)
    for entry in tree:
        if entry[0] == "folder":
            sub = os.path.join(folder, _safe_name(entry[1]))
            paths.update(write_tools(entry[2], sub))
        else:
            attrs, lines = entry[1], entry[2]
            data = dict(attrs)
            data["value"] = lines
            path = os.path.join(folder, _safe_name(attrs.get("name", "")) + toolbox_model.ITEM_EXTENSION)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            paths.setdefault(attrs.get("name", ""), path)
    return paths


def extract_files(files, directory):
    """extractPackage: the package's other files, next to the project
    (nothing outside it)."""
    root = os.path.realpath(directory)
    for name, data in files.items():
        target = os.path.realpath(os.path.join(directory, name))
        if target != root and not target.startswith(root + os.sep):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(data)


def create_project(template_path, project_path):
    """newProjectFromTemplate's packager part: the project at
    project_path (named after the file, bug 82385), its files, prefs and
    toolbox. Returns (project, {tool name: tool path})."""
    from qtedit.projects import model as project_model
    from qtedit.projects import package
    kpf, files, kpf_dir = read_package(template_path, with_dir=True)
    directory = os.path.dirname(os.path.abspath(project_path))
    try:
        _attrs, prefs, tree = parse_kpf(kpf)
        folders, project_files = package.kpf_parts(kpf, os.path.join(directory, kpf_dir))
    except ET.ParseError as exc:
        raise TemplateError(f"{os.path.basename(template_path)}: {exc}") from exc
    os.makedirs(directory, exist_ok=True)
    extract_files(files, directory)
    name = os.path.splitext(os.path.basename(project_path))[0]
    project = project_model.create_project(os.path.abspath(project_path), name)
    for pref, value in prefs.items():
        project_model.set_project_pref(project, pref, value)
    # The package's files and groups, now next to the project.
    package.rebase(folders, project_files, project.base_dir)
    project.folders, project.files = folders, project_files
    project_model.save_project(project)
    tools = write_tools(tree, os.path.join(project.base_dir, ".komodotools"))
    return project, tools


def find_tool(toolbox_dir, item_type, name):
    """ko.projects.findPart(type, name, '*', project) in a toolbox
    folder: the first such tool, as a ToolboxItem, else None."""
    def visit(folder):
        for item in folder.items:
            if item.type == item_type and item.name == name:
                return item
        for sub in folder.folders:
            found = visit(sub)
            if found is not None:
                return found
        return None
    return visit(toolbox_model.scan_toolbox(toolbox_dir))


def rename_tool(path, new_name):
    """part.name = ...: the tool's name, in its file and file name."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = new_name
    new_path = os.path.join(os.path.dirname(path), _safe_name(new_name) + toolbox_model.ITEM_EXTENSION)
    with open(new_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    if os.path.abspath(new_path) != os.path.abspath(path):
        os.remove(path)
    return new_path
