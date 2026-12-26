"""Pure toolbox data model -- no Qt, no XPCOM.

Format reference (not ported, just spec-compatible for the fields used
here): Komodo's legacy `.komodotool` JSON files, e.g.
src/samples/tools/Sample_Snippet_-_Double_Click_to_Insert.komodotool
(type "snippet") and src/samples/tools/Find_in_Files.komodotool.std (type
"command"). Both real-world samples carry many more fields than used here
(interactive `[[%ask:...]]`/`%(ask:...)` prompts, snippet cursor-position
markup, regex-parsed command output, per-tool keyboard shortcuts) -- this
is a subset: `name` + `value` (all of a tool's fields are kept in
ToolboxItem.data, which snippets.py reads its options from), plus `cwd`
for commands.
"""
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field

from qtedit import paths

ITEM_EXTENSION = ".komodotool"
CLEAN_EXTENSION = ".ktf"  # koToolbox2.TOOL_EXTENSION_CLEAN
SNIPPET = "snippet"
COMMAND = "command"
MACRO = "macro"
TEMPLATE = "template"
FOLDER_TEMPLATE = "folder_template"  # folder_templates.py
URL = "URL"  # peURL.js: opened in the browser
TUTORIAL = "tutorial"  # Komodo IDE's tutorials (qtedit/tutorials); its logic is data["logic"]
# A tutorial's logic in an editor tab (invoke_editTutorialLogic): saving it
# writes the tutorial's "logic" field, not its value.
TUTORIAL_LOGIC = "tutorial_logic"
# koToolbox2 macro defaults (macros.js saveToToolbox).
_MACRO_FIELDS = {"language": "JavaScript", "async": False, "trigger_enabled": False,
                 "trigger": "trigger_postopen"}


@dataclass
class ToolboxItem:
    name: str
    type: str  # SNIPPET or COMMAND
    value: str
    cwd: str = ""
    path: str = ""
    language: str = ""
    # All of the tool's fields (snippets' set_selection, indent_relative,
    # auto_abbreviation, treat_as_ejs, ...).
    data: dict = field(default_factory=dict, repr=False, compare=False)


@dataclass
class ToolboxFolder:
    name: str
    path: str
    # "folder", or a custom "menu" or "toolbar" (.folderdata "type").
    type: str = "folder"
    data: dict = field(default_factory=dict, repr=False, compare=False)
    folders: list = field(default_factory=list)  # list[ToolboxFolder]
    items: list = field(default_factory=list)  # list[ToolboxItem]


# peSnippet.js addSnippet's attributes.
_SNIPPET_FIELDS = {"set_selection": "false", "indent_relative": "false", "auto_abbreviation": "false",
                   "language": "Text", "treat_as_ejs": "false"}


def ensure_default_toolbox(root_path):
    """The toolbox folder, made on first run."""
    os.makedirs(root_path, exist_ok=True)


TOOL_META_START = "komodo tool: "
_META_RE = re.compile(r"(\w+):\s*(.*)\n")
_SUB_META_RE = re.compile(r"komodo meta:\s*(.*)\n")


def _is_separator(line):
    return "===" in line and line.strip().endswith("=")


def _parse_clean(text, path=""):
    """read_clean_data, and the number of header lines before the value."""
    data = {"value": "", "is_clean": "true"}
    lines = text.splitlines(keepends=True)
    start = None
    for num, line in enumerate(lines[:2]):
        at = line.lower().find(TOOL_META_START)
        if at != -1:
            data["name"] = line[at + len(TOOL_META_START):]
            start = num + 2  # skip the underline
            break
    if start is None:
        return None, 0
    i = start
    while i < len(lines):
        line = lines[i]
        i += 1
        match = _META_RE.search(line if line.endswith("\n") else line + "\n")
        if match:
            data[match.group(1)] = match.group(2)
        elif "===" in line:
            break
    header = i
    key, parts = "value", []
    while i < len(lines):
        line = lines[i]
        sub = _SUB_META_RE.search(lines[i + 1]) if _is_separator(line) and i + 1 < len(lines) else None
        if sub:
            # writeCleanData put a newline before the sub-section's separator.
            data[key] = _drop_one_newline("".join(parts))
            key, parts = sub.group(1).strip(), []
            i += 2
            if i < len(lines) and _is_separator(lines[i]):
                i += 1  # its closing separator
            continue
        parts.append(line)
        i += 1
    data[key] = "".join(parts)
    data["name"] = (data.get("name") or os.path.splitext(os.path.basename(path))[0]).strip()
    return data, header


def _drop_one_newline(text):
    if text.endswith("\r\n"):
        return text[:-2]
    return text[:-1] if text.endswith("\n") else text


def read_clean_data(text, path=""):
    """koToolbox2.DataParser.readCleanData: the "komodo tool: <name>" line
    (within the first two), its "===" underline, "key: value" lines in the
    language's comments up to the closing "===" line, then the value, and
    "komodo meta: <key>" sub-sections (a tutorial's logic) between "==="
    lines. None if it isn't a tool.

    Unlike Komodo, a "===" line in the value that doesn't start a
    sub-section keeps the line after it (Komodo dropped it), and a value
    read back doesn't grow by the newline written before a sub-section."""
    return _parse_clean(text, path)[0]


def _clean_separator(name, prefix="// "):
    return prefix + "=" * len(TOOL_META_START + name)


def write_clean_tool(path, name, fields, value, sub_sections=(), prefix="// "):
    """writeCleanData for a tool without a language (a tutorial): the
    name line, the fields, the value and its sub-sections."""
    separator = _clean_separator(name, prefix)
    out = f"{prefix}{TOOL_META_START}{name}\n{separator}\n"
    for key in sorted(fields):
        field_value = fields[key]
        if key in ("name", "value") or field_value in ("", None) or "\n" in str(field_value):
            continue
        out += f"{prefix}{key}: {field_value}\n"
    out += separator + "\n" + value
    for key, content in sub_sections:
        out += f"\n{separator}\n{prefix}komodo meta: {key}\n{separator}\n{content}"
    with open(path, "w", encoding="utf-8") as f:
        f.write(out)


def _read_data(path):
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    if path.endswith(CLEAN_EXTENSION):
        return read_clean_data(text, path)
    return json.loads(text)


def _parse_item(path):
    try:
        data = _read_data(path)
    except (OSError, ValueError):
        return None
    if not data:
        return None
    item_type = data.get("type")
    if item_type not in (SNIPPET, COMMAND, MACRO, TEMPLATE, FOLDER_TEMPLATE, URL, TUTORIAL):
        return None
    if item_type == TUTORIAL:
        logic = data.get("logic") or ""
        data["logic"] = logic if isinstance(logic, str) else "\n".join(logic)
    if item_type == SNIPPET and "language" not in data:
        data["language"] = abbreviation_language(path)
    value = data.get("value") or [""]
    return ToolboxItem(
        name=data.get("name", os.path.basename(path)),
        type=item_type,
        # koTools writes value.splitlines(); clean files hold the text.
        value=value if isinstance(value, str) else "\n".join(value),
        cwd=data.get("cwd", ""),
        path=path,
        language=data.get("language", ""),
        data=data,
    )


def abbreviation_language(path):
    """koToolbox2 _add_lang_field_to_snippets: a snippet below an
    "Abbreviations" folder without a language gets that of the nearest
    folder named after a language (or a "-common" group)."""
    from qtedit import language_menu
    if "Abbreviations" not in path:
        return ""
    names = language_menu._languages()
    folder = os.path.dirname(path)
    while True:
        base = os.path.basename(folder)
        if base == "Abbreviations" or not base:
            return ""
        if base in names or "common" in base:
            return base
        folder = os.path.dirname(folder)


def scan_toolbox(root_path):
    """Walk `root_path` into a ToolboxFolder tree. Only bare `.komodotool`
    files are read as items -- not the `.win`/`.std` platform-variant
    siblings Komodo also uses, matching its own preference for the base
    file when present."""
    folder = ToolboxFolder(name=os.path.basename(root_path) or root_path, path=root_path)
    if not os.path.isdir(root_path):
        return folder
    try:
        # A folder's own name (the samples' "_" folders are "*").
        with open(os.path.join(root_path, ".folderdata"), encoding="utf-8") as f:
            data = json.load(f)
        folder.name = data.get("name") or folder.name
        if data.get("type") in ("menu", "toolbar"):
            folder.type = data["type"]
        folder.data = data
    except (OSError, ValueError, AttributeError):
        pass
    for entry in sorted(os.listdir(root_path)):
        full_path = os.path.join(root_path, entry)
        if os.path.isdir(full_path):
            folder.folders.append(scan_toolbox(full_path))
        elif entry.endswith(ITEM_EXTENSION) and os.path.exists(
                full_path[:-len(ITEM_EXTENSION)] + CLEAN_EXTENSION):
            continue  # the same tool in both formats: the clean one
        elif entry.endswith((ITEM_EXTENSION, CLEAN_EXTENSION)):
            item = _parse_item(full_path)
            if item is not None:
                folder.items.append(item)
    return folder


# The Komodo events a macro can be hooked to (macroProperties.js
# gTriggerTypes; trigger_observer, a Mozilla notification, has no
# counterpart in qtedit).
TRIGGERS = ("trigger_startup", "trigger_postopen", "trigger_presave", "trigger_postsave",
            "trigger_preclose", "trigger_postclose", "trigger_quit")


def _truthy(value):
    return value is True or str(value).lower() in ("true", "1")


def iter_items(folder):
    yield from folder.items
    for sub in folder.folders:
        yield from iter_items(sub)


def _rank(item):
    try:
        return int(item.data.get("rank"))
    except (TypeError, ValueError):
        return None


def hooked_macros(folders, trigger):
    """MacroEventHandler's _hookedMacrosByTrigger[trigger]: the macros
    of the toolbox `folders` with that trigger enabled, by ascending rank,
    the unranked after the ranked, otherwise in toolbox order."""
    macros = [item for folder in folders for item in iter_items(folder)
              if item.type == MACRO and _truthy(item.data.get("trigger_enabled"))
              and item.data.get("trigger") == trigger]
    ranked = sorted((m for m in macros if _rank(m) is not None), key=_rank)
    return ranked + [m for m in macros if _rank(m) is None]


def set_item_fields(path, fields):
    """A tool's other fields (a macro's trigger settings), in place."""
    data = _read_data(path)
    data.update(fields)
    for key in [k for k, v in fields.items() if v is None]:
        del data[key]  # not set (an empty rank)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def _item_data(name, item_type, value, cwd, language=""):
    if item_type == FOLDER_TEMPLATE:
        from qtedit import folder_templates
        return folder_templates.item_data(name, value)
    if item_type == TEMPLATE:
        # views.p.js do_cmd_saveAsTemplate's attributes.
        return {"name": name, "type": item_type, "value": value.splitlines(), "language": language,
                "treat_as_ejs": "false", "lang_default": "false"}
    if item_type == MACRO:
        return {"name": name, "type": item_type, "value": value.splitlines(), **_MACRO_FIELDS}
    if item_type == TUTORIAL:
        # peTutorial.js / koTools _KoTutorial: value and logic as lines.
        return {"name": name, "type": item_type, "value": value.splitlines(), "logic": [],
                "trigger_enabled": 0}
    data = {"name": name, "type": item_type, "value": [value]}
    if item_type == URL:
        return data
    if item_type == COMMAND:
        data["cwd"] = cwd
    if item_type == SNIPPET:
        data.update(_SNIPPET_FIELDS)
        data["language"] = language or data["language"]
    return data


_MAX_FILENAME_LEN = 32
_WORD_CHARS_RE = re.compile(r"(\w+)")


def unique_item_path(folder_path, name, ext=ITEM_EXTENSION):
    """koTools._prepareUniqueFileSystemName: the name slugified, cut
    after 32 characters (at a word break when one is near), then "-1",
    "-2", ... until it is free."""
    base = re.sub(r"[^\w\d\-=\+]+", "_", name)
    if len(base) > _MAX_FILENAME_LEN:
        match = _WORD_CHARS_RE.match(base, _MAX_FILENAME_LEN)
        tail = match.group(1) if match and len(match.group(1)) < 10 else ""
        base = base[:_MAX_FILENAME_LEN] + tail
    base = os.path.join(folder_path, base)
    candidate = base + ext
    number = 1
    while os.path.exists(candidate):
        candidate = f"{base}-{number}{ext}"
        number += 1
    return candidate


def snippet_display_name(text):
    """peSnippet.js snippetMakeDisplayName."""
    text = text.strip()
    if len(text) > 30:
        text = text[:20] + " ... " + text[-10:]
    return re.sub(r"\s+", " ", text)


def create_snippet_from_text(folder_path, text):
    """ko.projects.addSnippetFromText: a snippet of the text, its "%"
    escaped outside [[%...]] shortcuts, selected when inserted."""
    from qtedit.snippets import ANCHOR_MARKER, CURRENTPOS_MARKER
    parts = re.split(r"(\[\[%\w.*?\]\])", text)
    parts[::2] = [part.replace("%", "%%") for part in parts[::2]]
    data = _item_data(snippet_display_name(text), SNIPPET, ANCHOR_MARKER + "".join(parts) + CURRENTPOS_MARKER, "")
    data["set_selection"] = "true"
    path = unique_item_path(folder_path, data["name"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return path


def create_item(folder_path, name, item_type, value="", cwd="", language=""):
    """Write a new `.komodotool` file and return its path."""
    data = _item_data(name, item_type, value, cwd, language)
    path = os.path.join(folder_path, name + ITEM_EXTENSION)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return path


def write_data(folder_path, data):
    """A new tool from all its fields, under a free file name."""
    path = unique_item_path(folder_path, data["name"])
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return path


def rewrite_data(path, fields):
    """A tool's fields changed in place; the others stay."""
    data = _read_data(path) or {}
    data.update(fields)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def write_tutorial(path, name, value, logic):
    """A tutorial's value (its YAML) and logic, its other fields kept
    (koTools _KoTutorial.save)."""
    if path.endswith(CLEAN_EXTENSION):
        try:
            with open(path, "r", encoding="utf-8") as f:
                old = read_clean_data(f.read(), path) or {}
        except OSError:
            old = {}
        fields = {k: v for k, v in old.items() if k not in ("value", "logic", "name") and isinstance(v, str)}
        fields.setdefault("type", TUTORIAL)
        write_clean_tool(path, name, fields, value, [("logic", logic)] if logic else ())
        return
    try:
        old = _read_data(path) or {}
    except (OSError, ValueError):
        old = {}
    data = {**old, "name": name, "type": TUTORIAL, "value": value.splitlines(), "logic": logic.splitlines()}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def update_item(path, name, item_type, value, cwd="", language=""):
    """Overwrite an existing item file's content in place -- the path/
    filename stays the same, renaming isn't supported here. A clean
    (.ktf) file keeps its header and gets the new value after it. A
    tutorial keeps its logic; TUTORIAL_LOGIC writes a tutorial's logic."""
    if item_type in (TUTORIAL, TUTORIAL_LOGIC):
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        old = (read_clean_data(text, path) if path.endswith(CLEAN_EXTENSION) else json.loads(text)) or {}
        old_value = old.get("value") or ""
        old_value = old_value if isinstance(old_value, str) else "\n".join(old_value)
        old_logic = old.get("logic") or ""
        old_logic = old_logic if isinstance(old_logic, str) else "\n".join(old_logic)
        if item_type == TUTORIAL:
            write_tutorial(path, old.get("name") or name, value, old_logic)
        else:
            write_tutorial(path, old.get("name") or name, old_value, value)
        return
    if path.endswith(CLEAN_EXTENSION):
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        lines = text.splitlines(keepends=True)
        _data, head = _parse_clean(text, path)
        header = "".join(lines[:head])
        if not header.endswith("\n"):
            header += "\n"
        with open(path, "w", encoding="utf-8") as f:
            f.write(header + value)
        return
    data = _item_data(name, item_type, value, cwd, language)
    try:
        # The tool's other fields (keybindings, snippet options) stay.
        old = _read_data(path) or {}
    except (OSError, ValueError):
        old = {}
    keep = {key: value for key, value in old.items()
            if key not in ("name", "type", "value", "cwd") and (key != "language" or not language)}
    data = {**data, **keep}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


SAMPLE_TOOLS_DIR = os.path.join(paths.KOMODO_ROOT, "src", "samples", "tools")
FILE_TEMPLATES_DIR = os.path.join(SAMPLE_TOOLS_DIR, "File Templates")
_TEMPLATES_IMPORTED = ".file-templates-imported"


def import_file_templates(root_path, src_dir=FILE_TEMPLATES_DIR):
    """koToolbox2 _import_files_templates: Komodo's "File Templates"
    folder copied into the toolbox, once (a marker file remembers it, so
    a deleted folder stays deleted)."""
    marker = os.path.join(root_path, _TEMPLATES_IMPORTED)
    if os.path.exists(marker) or not os.path.isdir(src_dir):
        return False
    dest = os.path.join(root_path, "File Templates")
    if not os.path.exists(dest):
        shutil.copytree(src_dir, dest, ignore=shutil.ignore_patterns(".consign"))
    with open(marker, "w", encoding="utf-8"):
        pass
    return True


ABBREVIATIONS_DIR = os.path.join(os.path.dirname(FILE_TEMPLATES_DIR), "Abbreviations")
_ABBREVIATIONS_IMPORTED = ".abbreviations-imported"


def import_abbreviations(root_path, src_dir=ABBREVIATIONS_DIR):
    """koInitService.installSampleTools' "Abbreviations" folder, copied
    into the toolbox once (like import_file_templates)."""
    marker = os.path.join(root_path, _ABBREVIATIONS_IMPORTED)
    if os.path.exists(marker) or not os.path.isdir(src_dir):
        return False
    dest = os.path.join(root_path, "Abbreviations")
    if not os.path.exists(dest):
        shutil.copytree(src_dir, dest, ignore=shutil.ignore_patterns(".consign"))
    with open(marker, "w", encoding="utf-8"):
        pass
    return True


# src/samples/tools/Conscript: what Komodo installs of the sample tools
# besides Abbreviations and File Templates (imported above), by platform;
# "x.ktf.std" / "x.ktf.win" become x.ktf.
SAMPLE_FOLDERS = ("HTML", "Sample_Macros")
SAMPLE_FILES = ("http_stackoverflow_com_.ktf", "Open_New_Window.ktf",
                "Sample_Snippet_-_Double_Click_to_Insert.ktf", "toggle-word-wrap-edit.ktf")
SAMPLE_FILES_WIN = ("Perldoc_on_selection_for_builtin.ktf", "Perldoc_on_selection_for_modules_.ktf",
                    "Start_Browser.ktf", "pod2html_current_file.ktf")
SAMPLE_FILES_STD = ("Count_words_in_selection_using_wc_.ktf",)
SAMPLE_FILES_BY_PLATFORM = ("Find_in_Files.ktf", "Make_current_file_writeable.ktf")
_SAMPLES_IMPORTED = ".sample-tools-imported"


def import_sample_tools(root_path, src_dir=SAMPLE_TOOLS_DIR, windows=sys.platform.startswith("win")):
    """koInitService.installSampleTools: the sample macros, commands and
    HTML snippets copied into the toolbox, once (a marker file remembers
    it, so deleted samples stay deleted)."""
    marker = os.path.join(root_path, _SAMPLES_IMPORTED)
    if os.path.exists(marker) or not os.path.isdir(src_dir):
        return False
    os.makedirs(root_path, exist_ok=True)
    for folder in SAMPLE_FOLDERS:
        src = os.path.join(src_dir, folder)
        dest = os.path.join(root_path, folder)
        if os.path.isdir(src) and not os.path.exists(dest):
            shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".consign", "Conscript"))
    files = [(name, name) for name in SAMPLE_FILES + (SAMPLE_FILES_WIN if windows else SAMPLE_FILES_STD)]
    files += [(name + (".win" if windows else ".std"), name) for name in SAMPLE_FILES_BY_PLATFORM]
    for src_name, dest_name in files:
        src = os.path.join(src_dir, src_name)
        dest = os.path.join(root_path, dest_name)
        if os.path.isfile(src) and not os.path.exists(dest):
            shutil.copyfile(src, dest)
    with open(marker, "w", encoding="utf-8"):
        pass
    return True


def templates(folder, item_type=TEMPLATE):
    """Every TEMPLATE (or `item_type`) item below a scan_toolbox()
    folder, as (folder names, item)."""
    found = []

    def walk(node, trail):
        for item in node.items:
            if item.type == item_type:
                found.append((trail, item))
        for sub in node.folders:
            walk(sub, trail + [sub.name])
    walk(folder, [])
    return found


def create_folder(parent_path, name):
    path = os.path.join(parent_path, name)
    os.makedirs(path, exist_ok=True)
    return path


def delete_path(path):
    """Remove an item file or an empty folder. Raises OSError for a
    non-empty folder rather than silently deleting its contents -- callers
    should surface that to the user instead of forcing a recursive delete."""
    if os.path.isdir(path):
        os.rmdir(path)
    else:
        os.remove(path)
