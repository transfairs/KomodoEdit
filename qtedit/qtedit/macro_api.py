"""The `komodo` object of macros (peMacro.js _KomodoJSMacroAPI and the
Python macros' komodo module, src/projects/komodo.py), for JavaScript
and Python macros alike.

komodo.editor is the view's SciMoz (scimoz.py), komodo.view and
komodo.koDoc stand for Komodo's view and koIDocument with the members
macros used, komodo.macro for the running toolbox item. XPCOM
(komodo.components, komodo.domdocument) has no counterpart in qtedit:
touching it raises a MacroError that says so.

komodo.components answers the ISciMoz and nsIFilePicker constants,
koIInfoService (macros checked Komodo's version with it) and
koIWebbrowser (the browsers found); other XPCOM components raise a
MacroError that says they aren't available.

A MacroHost is what the API needs of the window; main_window.py gives
one for itself.
"""
import ast
import os
import sys
import types

from qtedit import eol as eol_module
from qtedit.macros import CURRENT_MACRO_VERSION, MacroError
from qtedit.scimoz import SciMoz

# koIDocument's EOL constants (eol.py) <-> Scintilla's EOL modes.
_SC_EOL = {eol_module.EOL_CRLF: 0, eol_module.EOL_CR: 1, eol_module.EOL_LF: 2}
_DOC_EOL = {value: key for key, value in _SC_EOL.items()}


class MacroHost:
    """What the macro API asks of the window; main_window.py implements
    these on itself."""

    def __init__(self, run_command, open_uri, toolbox_trees, current_editor, editors=lambda: [],
                 editor_title=lambda editor: "", save_editor=lambda editor: True,
                 set_language=None, global_prefs=None, project=None, parent=None, brace_match=None,
                 status_message=None, add_tool=None, project_prefs=None, add_mapped_uri=None):
        self.run_command = run_command
        self.open_uri = open_uri
        self.toolbox_trees = toolbox_trees
        self.current_editor = current_editor
        self.editors = editors
        self.editor_title = editor_title
        self.save_editor = save_editor
        self.set_language = set_language
        self.global_prefs = global_prefs
        self.project = project
        self.parent = parent
        self.brace_match = brace_match
        self.status_message = status_message
        self.add_tool = add_tool  # add_tool(data) -> path: a new tool in the toolbox
        self.project_prefs = project_prefs  # the current project's prefs (before the global ones)
        # add_mapped_uri(uri, path) -> bool: uriparse.js addMappedURI's dialog, saved.
        self.add_mapped_uri = add_mapped_uri


class _Unavailable:
    """komodo.components and komodo.domdocument."""

    def __init__(self, what):
        object.__setattr__(self, "_what", what)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise MacroError(f"{self._what} ({name}) isn't available in qtedit: it is Mozilla's XPCOM.")

    def __bool__(self):
        return False


# What koIInfoService.version tells macros that check Komodo's version.
KOMODO_VERSION = "12.10.0"


class _InfoService:
    """koIInfoService, the one XPCOM service macros asked for most (to
    check Komodo's version)."""
    version = KOMODO_VERSION
    buildNumber = "0"
    buildType = "release"
    productType = "Edit"
    prettyProductType = "Edit"
    platform = {"win32": "win32-x86", "darwin": "macosx"}.get(sys.platform, "linux-x86_64")
    buildPlatform = platform
    osSystem = {"win32": "Windows", "darwin": "Darwin"}.get(sys.platform, "Linux")


class _Webbrowser:
    """koIWebbrowser: the browsers found on the PATH."""

    def get_possible_browsers(self, *args):
        from qtedit import preview
        return [path for path, _type in preview.possible_browsers()]

    def get_possible_browsers_and_types(self, *args):
        from qtedit import preview
        return [[path, kind] for path, kind in preview.possible_browsers()]


_SERVICES = {"@activestate.com/koInfoService;1": _InfoService,
             "@activestate.com/koWebbrowser;1": _Webbrowser}
# nsIFilePicker's modes and return values (ko.filepicker's arguments).
NS_IFILEPICKER = {"modeOpen": 0, "modeSave": 1, "modeGetFolder": 2, "modeOpenMultiple": 3,
                  "returnOK": 0, "returnCancel": 1, "returnReplace": 2}


class _Component:
    def __init__(self, contract):
        self._contract = contract

    def getService(self, interface=None):
        factory = _SERVICES.get(self._contract)
        if factory is None:
            raise MacroError(f"The XPCOM component {self._contract} isn't available in qtedit.")
        return factory()

    createInstance = getService


class _Classes:
    """Components.classes["@activestate.com/...;1"]."""

    def __getattr__(self, contract):
        if contract.startswith("__"):
            raise AttributeError(contract)
        return _Component(contract)

    __getitem__ = __getattr__


class _Interfaces:
    """Components.interfaces: ISciMoz's constants, a name for the rest."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name in ("ISciMoz", "ISciMozLite"):
            from qtedit.scimoz import CONSTANTS
            return types.SimpleNamespace(**CONSTANTS)
        if name == "nsIFilePicker":
            return types.SimpleNamespace(name=name, **NS_IFILEPICKER)
        return types.SimpleNamespace(name=name)

    __getitem__ = __getattr__


class Components:
    """komodo.components (Components in JavaScript): no XPCOM, but the
    ISciMoz constants and koIInfoService."""

    def __init__(self):
        self.classes = _Classes()
        self.interfaces = _Interfaces()
        self.results = types.SimpleNamespace(NS_OK=0, NS_ERROR_FAILURE=0x80004005,
                                             NS_ERROR_NOT_IMPLEMENTED=0x80004001)
        self.utils = _Unavailable("Components.utils")

    def __bool__(self):
        return True


class Prefs:
    """A koIPreferenceSet on a qtedit PrefSet, with both Komodo's old
    (getStringPref) and new (getString) method names."""

    def __init__(self, prefset):
        self._prefs = prefset

    def _get(self, name, default, convert):
        value = self._prefs.get(name)
        if value is None:
            if default is None:
                raise MacroError(f"There is no preference {name!r}.")
            return default
        return convert(value)

    def getString(self, name, default=None):
        return self._get(name, default, str)

    def getBoolean(self, name, default=None):
        return self._get(name, default, lambda v: v if isinstance(v, bool) else str(v).lower() in ("1", "true"))

    def getLong(self, name, default=None):
        return self._get(name, default, int)

    def getDouble(self, name, default=None):
        return self._get(name, default, float)

    def setString(self, name, value):
        self._prefs.set(name, str(value))

    def setBoolean(self, name, value):
        self._prefs.set(name, bool(value))

    def setLong(self, name, value):
        self._prefs.set(name, int(value))

    def setDouble(self, name, value):
        self._prefs.set(name, float(value))

    def hasPref(self, name):
        return self._prefs.get(name) is not None

    def hasPrefHere(self, name):
        return self._prefs.has_local(name)

    def deletePref(self, name):
        self._prefs.delete(name)

    getStringPref, getBooleanPref, getLongPref, getDoublePref = getString, getBoolean, getLong, getDouble
    setStringPref, setBooleanPref, setLongPref, setDoublePref = setString, setBoolean, setLong, setDouble
    hasStringPref = hasBooleanPref = hasLongPref = hasDoublePref = hasPref


class KoFile:
    """koIFileEx for a path."""

    def __init__(self, path):
        self.path = path
        from qtedit import remotefiles
        self.isRemoteFile = remotefiles.is_remote(path)
        self.isLocal = not self.isRemoteFile
        if self.isRemoteFile:
            self.URI = path
            rest = path.split("://", 1)[1]
            self.scheme = path.split("://", 1)[0]
            self.server = rest.split("/", 1)[0]
            self.dirName = os.path.dirname(path)
        else:
            from qtedit.mapped_uris import path_to_uri
            self.URI = path_to_uri(path)
            self.scheme = "file"
            self.server = ""
            self.dirName = os.path.dirname(path)
        self.baseName = self.leafName = os.path.basename(path)
        self.ext = os.path.splitext(self.baseName)[1]
        self.displayPath = path

    @property
    def exists(self):
        return self.isLocal and os.path.exists(self.path)


class KoDoc:
    """koIDocument of an editor."""

    def __init__(self, host, editor):
        self._host = host
        self._editor = editor

    @property
    def file(self):
        return KoFile(self._editor.filepath) if self._editor.filepath else None

    @property
    def isUntitled(self):
        return not self._editor.filepath

    @property
    def displayPath(self):
        return self._editor.filepath or self.baseName

    @property
    def baseName(self):
        if self._editor.filepath:
            return os.path.basename(self._editor.filepath)
        return self._host.editor_title(self._editor)

    @property
    def language(self):
        name = self._editor.language_name() if hasattr(self._editor, "language_name") else None
        return name or "Text"

    @language.setter
    def language(self, name):
        if self._host.set_language is None:
            raise MacroError("The language can't be changed here.")
        self._host.set_language(self._editor, name)

    @property
    def isDirty(self):
        return bool(self._editor.modify())

    @isDirty.setter
    def isDirty(self, value):
        if value:
            self._editor.mark_dirty()
        else:
            self._editor.setSavePoint()

    @property
    def buffer(self):
        return self._editor.getText()

    @buffer.setter
    def buffer(self, text):
        self._editor.setText(text)

    @property
    def new_line_endings(self):
        return _DOC_EOL.get(self._editor.eOLMode(), eol_module.EOL_LF)

    @new_line_endings.setter
    def new_line_endings(self, value):
        self._editor.setEOLMode(_SC_EOL[value])

    @property
    def encoding(self):
        name = getattr(self._editor, "encoding", "utf-8")
        return types.SimpleNamespace(python_encoding_name=name, short_encoding_name=name.upper(),
                                     use_byte_order_marker=getattr(self._editor, "use_bom", False))

    @property
    def tabWidth(self):
        return self._editor.tabWidth()

    @tabWidth.setter
    def tabWidth(self, value):
        self._editor.setTabWidth(value)

    @property
    def indentWidth(self):
        return self._editor.indent()

    @indentWidth.setter
    def indentWidth(self, value):
        self._editor.setIndent(value)

    @property
    def useTabs(self):
        return bool(self._editor.useTabs())

    @useTabs.setter
    def useTabs(self, value):
        self._editor.setUseTabs(bool(value))

    @property
    def prefs(self):
        return Prefs(self._editor.prefs)

    def save(self, force=False):
        if not self._host.save_editor(self._editor):
            raise MacroError(f"{self.baseName} wasn't saved.")

    def getView(self):
        return View(self._host, self._editor)


class _Scintilla:
    def __init__(self, scimoz):
        self.scimoz = scimoz


class View:
    """A Komodo editor view."""

    def __init__(self, host, editor):
        self._host = host
        self._editor = editor
        self.scimoz = SciMoz(editor, host.brace_match and (lambda: host.brace_match(editor)))
        self.scintilla = _Scintilla(self.scimoz)
        self.koDoc = self.document = KoDoc(host, editor)

    def __eq__(self, other):
        return isinstance(other, View) and other._editor is self._editor

    def __hash__(self):
        return hash(id(self._editor))

    @property
    def widget(self):
        return self._editor

    @property
    def title(self):
        return self._host.editor_title(self._editor)

    @property
    def uid(self):
        return id(self._editor)

    @property
    def language(self):
        return self.koDoc.language

    @property
    def prefs(self):
        return self.koDoc.prefs

    @property
    def selection(self):
        return self._editor.getSelText()

    @selection.setter
    def selection(self, text):
        self._editor.replaceSel(text)

    def getAttribute(self, name):
        return {"type": "editor", "title": self.title}.get(name, "")

    def setFocus(self):
        from PySide6.QtWidgets import QWidget
        QWidget.setFocus(self._editor)  # CodeEditor.setFocus is Scintilla's SCI_SETFOCUS

    def save(self):
        self.koDoc.save()


class Part:
    """A toolbox item (koITool) as komodo.macro and findPart answer it,
    or a new one from ko.toolbox2.createPartFromType."""

    def __init__(self, item):
        self._item = item
        self.iconurl = item.data.get("icon", "")

    @property
    def item(self):
        return self._item

    @property
    def name(self):
        return self._item.name

    @name.setter
    def name(self, value):
        self._item.name = self._item.data["name"] = str(value)

    @property
    def type(self):
        return self._item.type

    @property
    def value(self):
        return self._item.value

    @value.setter
    def value(self, text):
        self._item.value = str(text)

    @property
    def id(self):
        return self._item.path

    @property
    def path(self):
        return self._item.path

    @property
    def url(self):
        return f"{self._item.type}2://{self._item.path}"

    def getStringAttribute(self, name):
        if name == "name":
            return self._item.name
        value = self._item.data.get(name, "")
        return value if isinstance(value, str) else str(value)

    def getBooleanAttribute(self, name):
        value = self._item.data.get(name)
        return value if isinstance(value, bool) else str(value).lower() in ("1", "true")

    def getLongAttribute(self, name):
        try:
            return int(self._item.data.get(name, 0))
        except (TypeError, ValueError):
            return 0

    def hasAttribute(self, name):
        return name in self._item.data

    def setStringAttribute(self, name, value):
        if name == "name":
            self.name = value
        else:
            self._item.data[name] = str(value)

    def setBooleanAttribute(self, name, value):
        self._item.data[name] = bool(value)

    def setLongAttribute(self, name, value):
        self._item.data[name] = int(value)

    def data(self):
        """The fields a .komodotool file holds."""
        data = dict(self._item.data)
        data.update(name=self._item.name, type=self._item.type, value=self._item.value.splitlines())
        if self.iconurl:
            data["icon"] = self.iconurl
        return data

    def save(self):
        if not self._item.path:
            raise MacroError("The tool isn't in a toolbox yet (ko.toolbox2.addItem).")
        from qtedit.toolbox import model as toolbox_model
        toolbox_model.set_item_fields(self._item.path, self.data())


# koToolbox2 tool defaults, for createPartFromType.
_NEW_TOOL_FIELDS = {
    "macro": {"language": "JavaScript", "async": False, "trigger_enabled": False, "trigger": "", "rank": 100},
    "snippet": {"set_selection": "false", "indent_relative": "false", "auto_abbreviation": "false",
                "treat_as_ejs": "false"},
    "command": {"cwd": "", "env": "", "insertOutput": False, "parseOutput": False, "runIn": "command-output-window"},
}


def new_part(tool_type):
    from qtedit.toolbox.model import ToolboxItem
    data = {"type": tool_type, **_NEW_TOOL_FIELDS.get(tool_type, {})}
    return Part(ToolboxItem(name="", type=tool_type, value="", data=data))


def iter_tool_items(folders):
    from qtedit.toolbox import model as toolbox_model
    for folder in folders:
        yield from toolbox_model.iter_items(folder)


def word_under_cursor(editor):
    """komodo.getWordUnderCursor (ko.interpolate.getWordUnderCursor)."""
    if editor is None:
        return ""
    pos = editor.currentPos()
    start = editor.wordStartPosition(pos, True)
    end = editor.wordEndPosition(pos, True)
    return editor.textRange(start, end) if end > start else ""


class KomodoAPI:
    """The `komodo` of one macro run."""

    def __init__(self, host, item=None, editor=None, subject=None, topic="", data=""):
        self._host = host
        editor = editor if editor is not None else host.current_editor()
        self.view = View(host, editor) if editor is not None else None
        self.editor = self.view.scimoz if self.view is not None else None
        self.koDoc = self.document = self.view.koDoc if self.view is not None else None
        self.macro = Part(item) if item is not None else None
        self.subject, self.topic, self.data = subject, topic, data
        # Run for a trigger or notification: the macro gets subject,
        # topic and data.
        self.observer = subject is not None or bool(topic)
        self.components = Components()
        self.domdocument = _Unavailable("komodo.domdocument")
        self.window = None

    @property
    def host(self):
        return self._host

    def assertMacroVersion(self, version):
        if int(version) > CURRENT_MACRO_VERSION:
            raise MacroError(f"This macro needs macro version {version}.")

    def doCommand(self, command_id):
        self._host.run_command(command_id)

    def findPart(self, part_type, name, where="*"):
        for item in iter_tool_items(self._host.toolbox_trees()):
            if item.type == part_type and item.name == name:
                return Part(item)
        return None

    def getWordUnderCursor(self):
        return word_under_cursor(self.view.widget if self.view is not None else None)

    def interpolate(self, s, bracketed=False):
        from qtedit import interpolate
        editor = self.view.widget if self.view is not None else None
        view_data = interpolate.view_data_for(editor, self._host.project)
        title = f"Macro '{self.macro.name}' Query" if self.macro is not None else None
        strings, bracketed_strings = ([], [s]) if bracketed else ([s], [])
        try:
            return interpolate.interpolate(strings, bracketed_strings, title=title, prefs=self._host.global_prefs,
                                           parent=self._host.parent, **view_data)[0][0]
        except interpolate.InterpolationCancelled as exc:
            raise MacroError(str(exc)) from exc

    def openURI(self, uri, *args):
        self._host.open_uri(uri)


# Python macros (projectUtils.evalPythonMacro) -------------------------------
def _python_module(api):
    """The `komodo` module a Python macro imports: komodo.py's functions
    plus this run's editor, view, koDoc, ..."""
    module = types.ModuleType("komodo")
    for name in ("editor", "view", "koDoc", "document", "macro", "components", "domdocument", "window"):
        setattr(module, name, getattr(api, name))
    for name in ("doCommand", "findPart", "getWordUnderCursor", "interpolate", "openURI",
                 "assertMacroVersion"):
        setattr(module, name, getattr(api, name))
    return module


def compile_python(code, filename="<macro>"):
    """The macro's code as the body of a function _code() (as
    wrapPythonMacro did), so it may `return`, with its own line numbers."""
    tree = ast.parse(code, filename)
    function = ast.FunctionDef(name="_code", args=ast.arguments(posonlyargs=[], args=[], kwonlyargs=[],
                                                                kw_defaults=[], defaults=[]),
                               body=tree.body or [ast.Pass()], decorator_list=[], returns=None,
                               type_params=[])
    function.lineno, function.col_offset = 1, 0
    module = ast.Module(body=[function], type_ignores=[])
    ast.fix_missing_locations(module)
    return compile(module, filename, "exec")


def run_python(code, api, name=None):
    """Run a Python macro; its return value. Errors become a MacroError
    with the traceback lines of the macro itself."""
    filename = f"<macro {name}>" if name else "<macro>"
    module = _python_module(api)
    macro_globals = {"__name__": "__komodo_macro__", "komodo": module, "window": api.window}
    if api.observer:
        # Komodo left `subject` out for trigger macros (topic null);
        # they get it here, as JavaScript macros did.
        macro_globals.update(subject=api.subject, topic=api.topic, data=api.data)
    previous = sys.modules.get("komodo")
    sys.modules["komodo"] = module
    try:
        try:
            compiled = compile_python(code, filename)
        except SyntaxError as exc:
            # Komodo ran Python macros on Python 2.
            hint = "\nqtedit runs Python macros on Python 3; Komodo's were Python 2."
            raise MacroError(f"Line {exc.lineno}: {exc.msg}"
                             + (f"\n{exc.text.rstrip()}" if exc.text else "") + hint) from exc
        exec(compiled, macro_globals)
        try:
            return macro_globals["_code"]()
        except MacroError:
            raise
        except Exception as exc:
            raise MacroError(_python_error(exc, filename, code)) from exc
    finally:
        if previous is None:
            sys.modules.pop("komodo", None)
        else:
            sys.modules["komodo"] = previous


def _python_error(exc, filename, code):
    import traceback
    lines = code.splitlines()
    frames = [frame for frame in traceback.extract_tb(exc.__traceback__) if frame.filename == filename]
    message = f"{type(exc).__name__}: {exc}"
    if frames:
        line = frames[-1].lineno
        source = lines[line - 1].strip() if 0 < line <= len(lines) else ""
        message = f"Line {line}: {message}" + (f"\n{source}" if source else "")
    return message
