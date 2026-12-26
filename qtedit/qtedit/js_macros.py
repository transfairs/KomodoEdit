"""JavaScript macros (peMacro.js evalAsJavaScript) on Qt's JavaScript
engine.

A macro runs as Komodo ran it, the body of
`function (komodo[, subject, topic, data])`, with Komodo's globals
around it: `ko` (the parts of Komodo's ko namespace macros used:
commands, views.manager, open, statusBar, dialogs, interpolate, macros,
toolbox2, projects, filepicker, prefs, logging, markers, and the
extensions registered with register_extension, ko.extensions.rails),
Components as komodo.components has it, alert/confirm/prompt,
setTimeout and friends, and require() for the Komodo SDK modules. ko/editor and
ko/views are Komodo's own sdk/editor.js and sdk/views.js, loaded from
the Komodo tree; the modules that were XPCOM underneath (ko/prefs,
ko/dialogs, notify/notify, ko/logging, ...) are written here.

Python objects reach JavaScript through one bridge object: a Proxy per
Python object asks the bridge for each property, which answers a value
or "method", and calls go back the same way. Out parameters (SciMoz's
getLine(line, out)) get their .value set. JavaScript functions don't
cross into Python, except as timer callbacks, which stay in JavaScript.
A Python method returning ArgUpdates sets properties on the objects
passed to it. The global object (`window`) and cyclic references reach
Python as None.
"""
import inspect
import logging
import os
import sys

from PySide6.QtCore import QLoggingCategory, QObject, QTimer, Slot
from PySide6.QtQml import QJSEngine

from qtedit import dialogs, macro_api, paths
from qtedit.macros import CURRENT_MACRO_VERSION, MacroError
from qtedit.scimoz import SciMoz

log = logging.getLogger("qtedit.macros")

# markers.js ko.markers.
MARKERS = {
    "MAX_MARKNUM": 18, "MARKNUM_BOOKMARK0": 18, "MARKNUM_BOOKMARK9": 17, "MARKNUM_BOOKMARK8": 16,
    "MARKNUM_BOOKMARK7": 15, "MARKNUM_BOOKMARK6": 14, "MARKNUM_HISTORYLOC": 13, "MARKNUM_STDERR": 12,
    "MARKNUM_BOOKMARK5": 12, "MARKNUM_STDOUT": 11, "MARKNUM_BOOKMARK4": 11,
    "MARKNUM_CURRENT_LINE_BACKGROUND": 10, "MARKNUM_STDIN_PROMPT": 9, "MARKNUM_BOOKMARK3": 9,
    "MARKNUM_INTERACTIVE_PROMPT_MORE": 8, "MARKNUM_BOOKMARK2": 8, "MARKNUM_INTERACTIVE_PROMPT": 7,
    "MARKNUM_BOOKMARK1": 7, "MARKNUM_BOOKMARK": 6, "MARKNUM_TRANSIENTMARK": 0,
}
# require() names served from Komodo's own SDK files.
SDK_MODULES = {"ko/editor": "editor.js", "ko/views": "views.js"}

_PRELUDE = r"""
(function (bridge, global) {
    "use strict";
    var HANDLE = "__pyHandle__";
    var cache = {};
    var slice = Array.prototype.slice;

    function check(r) {
        if (r !== null && typeof r === "object" && r.__error !== undefined)
            throw new Error(r.__error);
        return r;
    }
    function fromPy(v) {
        if (v === undefined) return null;  // Python's None
        if (v === null || typeof v !== "object") return v;
        if (v.__undefined) return undefined;
        if (v.__handle !== undefined) return wrap(v.__handle);
        if (v.__function !== undefined) return wrapFunction(v.__function);
        // A list a slot returns arrives array-like, not as an Array.
        if (Array.isArray(v) || typeof v.length === "number") return Array.prototype.map.call(v, fromPy);
        var o = {};
        for (var k in v) o[k] = fromPy(v[k]);
        return o;
    }
    // The global object (Komodo's `window`, which macros pass along as
    // the "editor" argument) and objects met again on the way down
    // (cycles) arrive as null.
    function toPy(v, seen) {
        if (v === undefined || typeof v === "function" && v[HANDLE] === undefined) return null;
        if (v === null || typeof v !== "object" && typeof v !== "function") return v;
        if (v[HANDLE] !== undefined) return {__handle: v[HANDLE]};
        if (v === global) return null;
        seen = seen || [];
        if (seen.indexOf(v) >= 0) return null;
        seen.push(v);
        var o;
        if (Array.isArray(v)) {
            o = v.map(function (item) { return toPy(item, seen); });
        } else {
            o = {};
            for (var k in v) o[k] = toPy(v[k], seen);
        }
        seen.pop();
        return o;
    }
    function result(r, args) {
        r = check(r);
        if (r !== null && typeof r === "object" && r.__out !== undefined) {
            r.__out.forEach(function (pair) {
                var arg = args[pair[0]];
                if (arg !== null && typeof arg === "object") arg.value = fromPy(pair[1]);
            });
            return fromPy(r.__ret);
        }
        if (r !== null && typeof r === "object" && r.__assign !== undefined) {
            // ArgUpdates: properties set on the objects passed in.
            r.__assign.forEach(function (pair) {
                var arg = args[pair[0]];
                if (arg === null || typeof arg !== "object") return;
                var values = fromPy(pair[1]);
                for (var k in values) arg[k] = values[k];
            });
            return fromPy(r.__ret);
        }
        return fromPy(r);
    }
    function wrapFunction(h) {
        var f = function () {
            var args = slice.call(arguments);
            return result(bridge.apply(h, args.map(function (a) { return toPy(a); })), args);
        };
        f[HANDLE] = h;
        return f;
    }
    function wrap(h) {
        if (cache[h]) return cache[h];
        var methods = {};
        var proxy = new Proxy({}, {
            get: function (target, name) {
                if (name === HANDLE) return h;
                if (typeof name === "symbol" || name === "then") return undefined;
                if (name === "toString" || name === "valueOf")
                    return function () { return "[object " + bridge.typeName(h) + "]"; };
                if (methods[name]) return methods[name];
                var r = check(bridge.get(h, name));
                if (r !== null && typeof r === "object" && r.__method) {
                    methods[name] = function () {
                        var args = slice.call(arguments);
                        return result(bridge.call(h, name, args.map(function (a) { return toPy(a); })), args);
                    };
                    return methods[name];
                }
                return fromPy(r);
            },
            set: function (target, name, value) {
                check(bridge.set(h, String(name), toPy(value)));
                return true;
            },
            has: function (target, name) {
                return typeof name === "string" && bridge.has(h, name);
            }
        });
        cache[h] = proxy;
        return proxy;
    }

    var timers = {};
    var nextTimer = 1;
    function addTimer(repeat, fn, ms, args) {
        var id = nextTimer++;
        timers[id] = {fn: fn, args: args};
        bridge.startTimer(id, Number(ms) || 0, repeat);
        return id;
    }
    function clearTimer(id) {
        delete timers[id];
        bridge.stopTimer(Number(id) || 0);
    }
    global.setTimeout = function (fn, ms) { return addTimer(false, fn, ms, slice.call(arguments, 2)); };
    global.setInterval = function (fn, ms) { return addTimer(true, fn, ms, slice.call(arguments, 2)); };
    global.clearTimeout = global.clearInterval = clearTimer;
    global.__fireTimer = function (id, repeat) {
        var t = timers[id];
        if (!t) return;
        if (!repeat) delete timers[id];
        if (typeof t.fn === "function") t.fn.apply(global, t.args);
        else (0, eval)(String(t.fn));
    };

    var modules = {};
    global.require = function (name) {
        if (Object.prototype.hasOwnProperty.call(modules, name)) return modules[name];
        if (name === "ko/windows") {
            var main = function () { return global; };
            modules[name] = {getMain: main, getMostRecent: main, getWindows: function () { return [global]; }};
            return modules[name];
        }
        var source = bridge.moduleSource(name);
        if (source !== null && source !== undefined) {
            var module = {exports: {}, id: name};
            modules[name] = module.exports;
            var factory = (0, eval)("(function (require, module, exports) {" + source + "\n})");
            factory.call(module.exports, global.require, module, module.exports);
            modules[name] = module.exports;
            return module.exports;
        }
        var py = check(bridge.module(name));
        if (py === null || py === undefined) throw new Error("qtedit has no module " + name);
        modules[name] = fromPy(py);
        return modules[name];
    };

    global.window = global;
    global.devicePixelRatio = 1;
    global.dispatchEvent = function () { return true; };
    global.addEventListener = global.removeEventListener = function () {};
    global.CustomEvent = function (type, options) {
        this.type = type;
        this.detail = options && options.detail;
    };
    global.dump = function (text) { bridge.dump(String(text)); };
    return {wrap: wrap, fromPy: fromPy, toPy: toPy};
})
"""


def _quiet_qml_warnings():
    # Komodo's SDK files use functions before their declaration, which
    # is fine JavaScript the engine still warns about.
    QLoggingCategory.setFilterRules("qt.qml.usedbeforedeclared=false")


_UNDEFINED = {"__undefined": True}


class ArgUpdates:
    """What a Python method returns to set properties on the objects a
    macro passed it (Komodo's API filled in objects like that:
    ko.extensions.rails.setup_associated_paths_env(obj)): `ret` is the
    return value, `updates` {argument index: {name: value}}."""

    def __init__(self, ret=None, updates=None):
        self.ret = ret
        self.updates = updates or {}


# ko.extensions in macros: name -> factory(runner) giving the object
# (an add-on's or Komodo IDE module's macro API, ko.extensions.rails).
EXTENSIONS = {}


def register_extension(name, factory):
    EXTENSIONS[name] = factory


def _is_method(value):
    return inspect.ismethod(value) or inspect.isfunction(value) or inspect.isbuiltin(value)


class _Bridge(QObject):
    """What the prelude's Proxies call."""

    def __init__(self, runner):
        super().__init__()
        self._runner = runner
        self._objects = {}
        self._handles = {}

    # Python -> JavaScript ----------------------------------------------
    def register(self, obj):
        key = id(obj)
        handle = self._handles.get(key)
        if handle is None:
            handle = len(self._objects) + 1
            self._objects[handle] = obj
            self._handles[key] = handle
        return handle

    def to_js(self, value):
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, ArgUpdates):
            return {"__ret": self.to_js(value.ret),
                    "__assign": [[int(i), self.to_js(dict(v))] for i, v in value.updates.items()]}
        if isinstance(value, (list, tuple)):
            return [self.to_js(v) for v in value]
        if isinstance(value, dict):
            return {str(k): self.to_js(v) for k, v in value.items()}
        if _is_method(value):
            return {"__function": self.register(value)}
        return {"__handle": self.register(value)}

    def from_js(self, value):
        if isinstance(value, dict):
            if "__handle" in value and len(value) == 1:
                return self._objects.get(int(value["__handle"]))
            return {k: self.from_js(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.from_js(v) for v in value]
        if isinstance(value, float) and value.is_integer() and abs(value) < 2 ** 53:
            return int(value)
        return value

    def _guard(self, fn):
        try:
            return fn()
        except MacroError as exc:
            return {"__error": str(exc)}
        except Exception as exc:  # reported to the macro as a JavaScript Error
            return {"__error": f"{type(exc).__name__}: {exc}"}

    # Slots ---------------------------------------------------------------
    @Slot(int, result=str)
    def typeName(self, handle):
        return type(self._objects.get(handle)).__name__

    @Slot(int, str, result="QVariant")
    def get(self, handle, name):
        def get():
            obj = self._objects[handle]
            if name.startswith("_"):
                return _UNDEFINED
            if isinstance(obj, SciMoz):
                if name in SciMoz.__dict__ or name in ("widget",):
                    return _UNDEFINED
                from qtedit.scimoz import ATTRIBUTES, CONSTANTS, METHODS
                if name in METHODS:
                    return {"__method": True}
                if name in ATTRIBUTES or name in CONSTANTS:
                    return self.to_js(getattr(obj, name))
                return _UNDEFINED
            if isinstance(obj, dict):
                return self.to_js(obj[name]) if name in obj else _UNDEFINED
            try:
                value = getattr(obj, name)
            except AttributeError:
                return _UNDEFINED
            if _is_method(value):
                return {"__method": True}
            return self.to_js(value)
        return self._guard(get)

    @Slot(int, str, result=bool)
    def has(self, handle, name):
        obj = self._objects.get(handle)
        if name.startswith("_") or obj is None:
            return False
        if isinstance(obj, dict):
            return name in obj
        try:
            return hasattr(obj, name)
        except Exception:
            return False

    @Slot(int, str, "QVariant", result="QVariant")
    def set(self, handle, name, value):
        def set_():
            obj = self._objects[handle]
            if name.startswith("_"):
                raise MacroError(f"{name} can't be set")
            if isinstance(obj, dict):
                obj[name] = self.from_js(value)
            else:
                setattr(obj, name, self.from_js(value))
            return None
        return self._guard(set_)

    @Slot(int, str, "QVariantList", result="QVariant")
    def call(self, handle, name, args):
        def call():
            obj = self._objects[handle]
            values = [self.from_js(a) for a in args]
            if isinstance(obj, SciMoz):
                ret, outs = obj.call_js(name, values)
                if outs:
                    return {"__ret": self.to_js(ret), "__out": [[i, self.to_js(v)] for i, v in outs]}
                return self.to_js(ret)
            return self.to_js(getattr(obj, name)(*values))
        return self._guard(call)

    @Slot(int, "QVariantList", result="QVariant")
    def apply(self, handle, args):
        return self._guard(lambda: self.to_js(self._objects[handle](*[self.from_js(a) for a in args])))

    @Slot(int, int, bool)
    def startTimer(self, timer_id, ms, repeat):
        self._runner.start_timer(timer_id, ms, repeat)

    @Slot(int)
    def stopTimer(self, timer_id):
        self._runner.stop_timer(timer_id)

    @Slot(str, result="QVariant")
    def moduleSource(self, name):
        file_name = SDK_MODULES.get(name)
        if file_name is None:
            return None
        path = os.path.join(paths.KOMODO_ROOT, "src", "chrome", "komodo", "content", "sdk", file_name)
        try:
            with open(path, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None

    @Slot(str, result="QVariant")
    def module(self, name):
        return self._guard(lambda: self.to_js(self._runner.sdk_module(name)))

    @Slot(str)
    def dump(self, text):
        sys.stdout.write(text)


# ko and the SDK modules written in Python -----------------------------------
class _Namespace:
    def __init__(self, **members):
        self.__dict__.update(members)


class _Logger:
    """ko.logging.getLogger(name)."""

    def __init__(self, name):
        self._log = logging.getLogger(f"qtedit.macros.{name}")

    def debug(self, message, *args):
        self._log.debug(str(message))

    def info(self, message, *args):
        self._log.info(str(message))

    def warn(self, message, *args):
        self._log.warning(str(message))

    warning = warn

    def error(self, message, *args):
        self._log.error(str(message))

    def critical(self, message, *args):
        self._log.critical(str(message))

    def exception(self, error, message="", *args):
        self._log.error(f"{message} {error}".strip())

    def setLevel(self, level):
        pass

    def getEffectiveLevel(self):
        return self._log.getEffectiveLevel()


def _logging_module():
    levels = {"LOG_NOTSET": 0, "LOG_DEBUG": 10, "LOG_INFO": 20, "LOG_WARN": 30, "LOG_ERROR": 40,
              "LOG_CRITICAL": 50}
    return _Namespace(getLogger=lambda name="": _Logger(name), **levels)


class _ViewsManager:
    """ko.views.manager."""

    def __init__(self, runner):
        self._runner = runner

    @property
    def currentView(self):
        return self._runner.current_view()

    def getAllViews(self, view_type=None):
        if view_type not in (None, "", "editor"):
            return []
        return [self._runner.view_for(editor) for editor in self._runner.host.editors()]

    def doFileOpen(self, uri, *args):
        self._runner.host.open_uri(uri)
        return self.currentView

    def doFileOpenAsync(self, uri, *args):
        self.doFileOpen(uri)

    def doNewView(self, *args):
        self._runner.host.run_command("cmd_new")
        return self.currentView

    def doNewViewAsync(self, *args):
        self.doNewView()


class _Ko:
    """The `ko` macros see."""

    CURRENT_MACRO_VERSION = CURRENT_MACRO_VERSION

    def __init__(self, runner):
        host = runner.host
        self._runner = runner
        self.commands = _Namespace(doCommand=host.run_command, doCommandAsync=host.run_command)
        self.views = _Namespace(manager=_ViewsManager(runner))
        self.open = _Namespace(URI=lambda uri, *args: host.open_uri(uri),
                               multipleURIs=lambda uris, *args: [host.open_uri(u) for u in uris] and None)
        self.statusBar = _Namespace(AddMessage=self._status_message, clear=lambda: self._status_message(""))
        self.dialogs = _Namespace(alert=self._alert, yesNo=self._yes_no, yesNoCancel=self._yes_no_cancel,
                                  okCancel=self._ok_cancel, prompt=self._prompt,
                                  internalError=self._internal_error)
        self.filepicker = _FilePicker(runner)
        self.interpolate = _Namespace(interpolateString=self._interpolate,
                                      getWordUnderCursor=self._word_under_cursor)
        self.macros = _Namespace(CURRENT_MACRO_VERSION=CURRENT_MACRO_VERSION, current=runner.api.macro)
        self.toolbox2 = _Namespace(getToolsByTypeAndName=self._tools, invokeTool=self._invoke_tool,
                                   createPartFromType=macro_api.new_part, addItem=self._add_item,
                                   addNewItemToParent=self._add_item)
        self.projects = _Namespace(executeMacro=lambda part, *args: self._invoke_tool(part),
                                   invokePart=self._invoke_tool,
                                   executeMacroById=self._execute_macro_by_id,
                                   invokePartById=self._execute_macro_by_id)
        self.logging = _logging_module()
        self.markers = _Namespace(**MARKERS)
        self.prefs = macro_api.Prefs(host.global_prefs) if host.global_prefs is not None else None
        self.extensions = _Namespace(**{name: factory(runner) for name, factory in EXTENSIONS.items()})

    def _status_message(self, message, category=None, timeout=5000, *args):
        if self._runner.host.status_message is not None:
            self._runner.host.status_message(str(message or ""), int(timeout or 0))

    def _prefs(self):
        return self._runner.host.global_prefs

    def _alert(self, prompt, text=None, title=None, *args):
        dialogs.alert(self._prefs(), prompt, text, title, parent=self._runner.host.parent)

    def _yes_no(self, prompt, response="Yes", text=None, title=None, *args):
        return dialogs.yes_no(self._prefs(), prompt, response or "Yes", text, title, parent=self._runner.host.parent)

    def _yes_no_cancel(self, prompt, response="Yes", text=None, title=None, *args):
        return dialogs.yes_no_cancel(self._prefs(), prompt, response or "Yes", text, title,
                                     parent=self._runner.host.parent)

    def _ok_cancel(self, prompt, response="OK", text=None, title=None, *args):
        return dialogs.custom_buttons(self._prefs(), prompt, ["OK", "Cancel"], response or "OK", text, title,
                                      parent=self._runner.host.parent)

    def _prompt(self, prompt, label=None, value="", title=None, *args):
        text = "\n".join(t for t in (prompt, label) if t)
        return dialogs.prompt(text, value or "", title, parent=self._runner.host.parent)

    def _internal_error(self, error, text=None, *args):
        dialogs.alert(self._prefs(), str(error), text, "Internal Error", parent=self._runner.host.parent)

    def _add_item(self, part, parent=None, *args):
        """ko.toolbox2.addItem: the new tool into the toolbox."""
        if self._runner.host.add_tool is None:
            raise MacroError("Tools can't be added here.")
        path = self._runner.host.add_tool(part.data())
        part.item.path = path

    def _execute_macro_by_id(self, tool_id, *args):
        for item in macro_api.iter_tool_items(self._runner.host.toolbox_trees()):
            if item.path == tool_id:
                return self._invoke_tool(macro_api.Part(item))
        raise MacroError(f"There is no tool {tool_id}.")

    def _interpolate(self, s, bracketed=False, *args):
        return self._runner.api.interpolate(s, bracketed)

    def _word_under_cursor(self, scimoz=None):
        editor = scimoz.widget if isinstance(scimoz, SciMoz) else None
        if editor is None:
            return self._runner.api.getWordUnderCursor()
        return macro_api.word_under_cursor(editor)

    def _tools(self, tool_type, name):
        return [macro_api.Part(item) for item in macro_api.iter_tool_items(self._runner.host.toolbox_trees())
                if item.type == tool_type and item.name == name]

    def _invoke_tool(self, part):
        if not isinstance(part, macro_api.Part):
            raise MacroError("invokeTool needs a tool")
        if self._runner.invoke_tool is None:
            raise MacroError("Tools can't be invoked here.")
        self._runner.invoke_tool(part.item)


class _FilePicker:
    """ko.filepicker (filepickers.js): paths, or null for Cancel."""

    def __init__(self, runner):
        self._runner = runner

    def _start(self, directory, name=None):
        directory = directory or ""
        return os.path.join(directory, name) if name else directory

    def getFolder(self, default_dir=None, prompt=None, *args):
        from PySide6.QtWidgets import QFileDialog
        return QFileDialog.getExistingDirectory(self._runner.host.parent, prompt or "", default_dir or "") or None

    browseForDir = getFolder

    def browseForFile(self, default_dir=None, default_name=None, title=None, *args):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self._runner.host.parent, title or "Open File",
                                              self._start(default_dir, default_name))
        return path or None

    browseForExeFile = browseForFile

    def browseForFiles(self, default_dir=None, default_name=None, title=None, *args):
        from PySide6.QtWidgets import QFileDialog
        paths, _ = QFileDialog.getOpenFileNames(self._runner.host.parent, title or "Open Files",
                                                self._start(default_dir, default_name))
        return paths or None

    def saveFile(self, default_dir=None, default_name=None, title=None, *args):
        from PySide6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(self._runner.host.parent, title or "Save File",
                                              self._start(default_dir, default_name))
        return path or None


class _SdkDialogs:
    """require("ko/dialogs") (sdk/dialogs.js): message plus an options
    object."""

    def __init__(self, runner):
        self._runner = runner

    def alert(self, message, opts=None):
        opts = opts or {}
        dialogs.alert(self._runner.host.global_prefs, message, opts.get("text"), opts.get("title"),
                      parent=self._runner.host.parent)

    def confirm(self, message, opts=None):
        opts = opts or {}
        answer = dialogs.custom_buttons(self._runner.host.global_prefs, message, ["OK", "Cancel"],
                                        opts.get("response") or "OK", opts.get("text"), opts.get("title"),
                                        parent=self._runner.host.parent)
        return answer == "OK"

    def prompt(self, message, opts=None):
        opts = opts or {}
        text = "\n".join(t for t in (message, opts.get("label")) if t)
        return dialogs.prompt(text, opts.get("value") or "", opts.get("title"), parent=self._runner.host.parent)


def _notify(runner):
    """require("notify/notify").send(message, category, opts): the
    status bar's message."""
    def send(message, category=None, opts=None):
        if runner.host.status_message is not None:
            runner.host.status_message(str(message), 5000)
    return _Namespace(send=send, P_INFO="info", P_WARNING="warning", P_ERROR="error", P_NOW="now")


def _shell():
    def exec_(command, opts=None, callback=None):
        raise MacroError("ko/shell isn't available in qtedit macros.")
    return _Namespace(exec=exec_)


def _system():
    platform = {"win32": "winnt", "darwin": "darwin"}.get(sys.platform, "linux")
    return _Namespace(platform=platform)


# Running --------------------------------------------------------------------
_ACTIVE = set()  # runners with timers still pending


class JsMacroRunner(QObject):
    """One macro run: an engine with the prelude, the API objects and
    the timers the macro started (it stays alive while they're pending)."""

    def __init__(self, api, name=None, invoke_tool=None):
        super().__init__()
        _quiet_qml_warnings()
        self.api = api
        self.host = api.host
        self.name = name
        self.invoke_tool = invoke_tool
        self._views = {}
        self._timers = {}
        self.engine = QJSEngine()
        self.engine.installExtensions(QJSEngine.Extension.ConsoleExtension)
        self.bridge = _Bridge(self)
        self._bridge_value = self.engine.newQObject(self.bridge)
        glob = self.engine.globalObject()
        prelude = self.engine.evaluate(_PRELUDE, "<qtedit macro prelude>")
        self._helpers = prelude.call([self._bridge_value, glob])
        self.ko = _Ko(self)
        glob.setProperty("ko", self.js(self.ko))
        glob.setProperty("alert", self.js(self._alert))
        glob.setProperty("confirm", self.js(self._confirm))
        glob.setProperty("prompt", self.js(self._prompt))
        glob.setProperty("Components", self.js(api.components))
        from qtedit import macros
        for name, obj in macros.GLOBALS.items():
            glob.setProperty(name, self.js(obj))

    def js(self, value):
        """A Python value as JavaScript (a Proxy for objects)."""
        return self._helpers.property("fromPy").call([self.engine.toScriptValue(self.bridge.to_js(value))])

    def current_view(self):
        editor = self.host.current_editor()
        return self.view_for(editor) if editor is not None else None

    def view_for(self, editor):
        if self.api.view is not None and self.api.view.widget is editor:
            return self.api.view
        view = self._views.get(id(editor))
        if view is None:
            view = self._views[id(editor)] = macro_api.View(self.host, editor)
        return view

    def sdk_module(self, name):
        modules = {
            "ko/prefs": lambda: self.ko.prefs,
            "ko/logging": _logging_module,
            "ko/dialogs": lambda: _SdkDialogs(self),
            "notify/notify": lambda: _notify(self),
            "ko/shell": _shell,
            "sdk/system": _system,
            "ko/commands": lambda: _Namespace(exec=self.host.run_command),
        }
        factory = modules.get(name)
        return factory() if factory is not None else None

    def _alert(self, message=""):
        dialogs.alert(self.host.global_prefs, str(message), parent=self.host.parent)

    def _confirm(self, message=""):
        answer = dialogs.custom_buttons(self.host.global_prefs, str(message), ["OK", "Cancel"], "OK",
                                        parent=self.host.parent)
        return answer == "OK"

    def _prompt(self, message="", value=""):
        return dialogs.prompt(str(message), "" if value is None else str(value), parent=self.host.parent)

    # Timers --------------------------------------------------------------
    def start_timer(self, timer_id, ms, repeat):
        timer = QTimer(self)
        timer.setSingleShot(not repeat)
        timer.timeout.connect(lambda: self._fire(timer_id, repeat))
        self._timers[timer_id] = timer
        _ACTIVE.add(self)
        timer.start(max(0, ms))

    def stop_timer(self, timer_id):
        timer = self._timers.pop(timer_id, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        if not self._timers:
            _ACTIVE.discard(self)

    def _fire(self, timer_id, repeat):
        if not repeat:
            self.stop_timer(timer_id)
        fire = self.engine.globalObject().property("__fireTimer")
        result = fire.call([timer_id, repeat])
        if result.isError():
            self.report(self._error_text(result, None))

    def report(self, message):
        """An error after the macro returned (in a timer callback)."""
        from qtedit.prefs import get_global_prefs
        title = f"There was a problem executing the userscript: {self.name}" if self.name else \
            "There was a problem executing the userscript."
        dialogs.alert(self.host.global_prefs or get_global_prefs(), title, message, parent=self.host.parent)

    # The macro -------------------------------------------------------------
    def run(self, code):
        observer = self.api.observer
        params = "komodo, subject, topic, data" if observer else "komodo"
        source = f"(function ({params}) {{\n{code}\n}})"
        function = self.engine.evaluate(source, self.name or "The current userscript", 0)
        if function.isError():
            raise MacroError(self._error_text(function, code))
        args = [self.js(self.api)]
        if observer:
            args += [self.js(self.api.subject), self.js(self.api.topic), self.js(self.api.data)]
        result = function.call(args)
        if result.isError():
            raise MacroError(self._error_text(result, code))
        if result.isBool():
            return result.toBool()
        if result.isUndefined() or result.isNull():
            return False
        return bool(result.toVariant())

    def _error_text(self, error, code):
        line = error.property("lineNumber").toInt()
        message = error.toString()
        lines = code.splitlines() if code else []
        if 1 <= line <= len(lines):
            return f"Line {line}: {message}\n{lines[line - 1].strip()}"
        return message


def run(code, api, name=None, invoke_tool=None):
    """Run a JavaScript macro; what it returns, as a bool."""
    runner = JsMacroRunner(api, name, invoke_tool)
    try:
        return runner.run(code)
    finally:
        if not runner._timers:
            runner.deleteLater()
