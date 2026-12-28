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
getLine(line, out)) get their .value set. JavaScript functions reach
Python as JsFunction callables (ko.views.manager.doNewViewAsync's
callback, a selectFromList stringifier) and go back as themselves.
A Python method returning ArgUpdates sets properties on the objects
passed to it. Python names starting with "_" stay hidden from
JavaScript, except those a class lists in JS_NAMES. tutorials/logic.py
builds a tutorial's logic engine on JsMacroRunner. The global object (`window`) and cyclic references reach
Python as None.

render_ejs() renders an EJS snippet (ko.snippets.EJS, Komodo's
ejs_edited.js) with the same globals, ko.snippets among them.
"""
import inspect
import logging
import os
import re
import shutil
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
    var callbacks = [];  // the JavaScript functions Python was given

    // ko.snippets.RejectedSnippet, thrown for a Python method that
    // rejected the snippet (ko.snippets.verifyAtRightOfFirstKeyword).
    function RejectedSnippet(message) {
        this.name = "ko.snippets.RejectedSnippet";
        this.message = message;
    }
    RejectedSnippet.prototype.toString = function () { return this.name + ": " + this.message; };
    function check(r) {
        if (r !== null && typeof r === "object" && r.__error !== undefined) {
            if (r.__rejected) throw new RejectedSnippet(r.__error);
            throw new Error(r.__error);
        }
        return r;
    }
    function callbackIndex(f) {
        var i = callbacks.indexOf(f);
        if (i < 0) {
            callbacks.push(f);
            i = callbacks.length - 1;
        }
        return i;
    }
    function fromPy(v) {
        if (v === undefined) return null;  // Python's None
        if (v === null || typeof v !== "object") return v;
        if (v.__undefined) return undefined;
        if (v.__handle !== undefined) return wrap(v.__handle);
        if (v.__jsfunction !== undefined) return callbacks[v.__jsfunction];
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
        if (v === undefined) return null;
        if (typeof v === "function" && v[HANDLE] === undefined) return {__jsfunction: callbackIndex(v)};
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
    // A callback Python calls: its arguments come as an array.
    global.__callJs = function (index, args) {
        return toPy(callbacks[index].apply(global, args || []));
    };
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


class JsFunction:
    """A JavaScript function a macro gave Python: calling it runs it
    (with Python values as arguments) and answers what it returns."""

    def __init__(self, runner, index):
        self.runner = runner
        self.index = index

    def __call__(self, *args):
        return self.runner.call_function(self.index, args)


def _private(obj, name):
    """A Python name JavaScript doesn't see: "_" ones, except those the
    object's class lists in JS_NAMES (Komodo's own "_" names, like
    tutorials.js _getActive)."""
    return name.startswith("_") and name not in getattr(type(obj), "JS_NAMES", ())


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
        if isinstance(value, JsFunction) and value.runner is self._runner:
            return {"__jsfunction": value.index}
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
            if "__jsfunction" in value and len(value) == 1:
                return JsFunction(self._runner, int(value["__jsfunction"]))
            return {k: self.from_js(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.from_js(v) for v in value]
        if isinstance(value, float) and value.is_integer() and abs(value) < 2 ** 53:
            return int(value)
        return value

    def _guard(self, fn):
        from qtedit.snippets import RejectedSnippet
        try:
            return fn()
        except RejectedSnippet as exc:
            return {"__error": str(exc), "__rejected": True}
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
            if _private(obj, name):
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
        if obj is None or _private(obj, name):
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

    def doNewView(self, language=None, view_type=None, *args):
        """A new buffer, in `language` if given (Komodo's names, any case)."""
        self._runner.host.run_command("cmd_new")
        view = self.currentView
        if language and view is not None and self._runner.host.set_language is not None:
            from qtedit import language_menu
            names = {name.lower(): name for name in language_menu._languages()}
            name = names.get(str(language).lower())
            if name and name != view.koDoc.language:
                view.koDoc.language = name
        return view

    def doNewViewAsync(self, language=None, view_type=None, callback=None, *args):
        """doNewView, then callback(view) (Komodo opened it asynchronously)."""
        view = self.doNewView(language, view_type)
        if callable(callback):
            callback(view)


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
                                  internalError=self._internal_error, selectFromList=self._select_from_list)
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
        self.uriparse = _Uriparse(runner)
        self.browse = _Namespace(openUrlInDefaultBrowser=self._open_url_in_browser)
        self.dbg = _Namespace(listener=_DbgListener(runner))
        self.snippets = _Snippets(runner)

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

    def _select_from_list(self, title=None, prompt=None, items=None, selection_condition=None, stringifier=None,
                          do_not_ask_pref=None, yes_no_cancel=False, button_names=None, selected_index=None,
                          *args):
        """ko.dialogs.selectFromList: the chosen items, or null for Cancel."""
        items = list(items or [])
        condition = selection_condition or "one-or-more"
        if condition not in ("one", "one-or-more", "zero-or-more", "zero-or-more-default-none"):
            raise MacroError(f"illegal selection condition: '{condition}'")

        def label(item):
            if callable(stringifier):
                return str(stringifier(item))
            if isinstance(item, dict):
                return str(item.get("text", item.get("id", "")))
            return str(item)
        single = condition == "one"
        chosen = dialogs.select_from_list(
            self._prefs() or _global_prefs(), title, prompt, [label(item) for item in items],
            do_not_ask_pref=None if single else do_not_ask_pref, zero_ok=condition.startswith("zero"),
            parent=self._runner.host.parent, yes_no_cancel=bool(yes_no_cancel), buttons=button_names or None,
            default_none=condition == "zero-or-more-default-none", single=single,
            selected_index=None if selected_index is None else int(selected_index))
        return None if chosen is None else [items[i] for i in chosen]

    def _open_url_in_browser(self, url, browser=None, *args):
        """ko.browse.openUrlInDefaultBrowser: in `browser` (a program) if
        given, else the browser pref's or the desktop's."""
        from qtedit import help_menu, preview
        if browser:
            preview.open_external(str(url), str(browser))
        else:
            help_menu.open_url(str(url), self._prefs() or _global_prefs())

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

    def remoteFileBrowser(self, default_url=None, default_name=None, mode=0, title=None, *args):
        """The remote file browser (filebrowser.xul): its retvals, file
        null when cancelled."""
        from qtedit import remote_ui
        kind = {1: remote_ui.MODE_SAVE, 2: remote_ui.MODE_FOLDER}.get(int(mode or 0), remote_ui.MODE_OPEN)
        uris = remote_ui.browse(self._runner.host.parent, kind, default_url or "", default_name or "", title or None)
        if not uris:
            return {"file": None, "filepaths": None, "directory": None, "server": None,
                    "buttonStatus": macro_api.NS_IFILEPICKER["returnCancel"]}
        directory = uris[0] if kind == remote_ui.MODE_FOLDER else uris[0].rsplit("/", 1)[0]
        server = uris[0].split("://", 1)[-1].split("/", 1)[0]
        return {"file": uris[0], "filepaths": list(uris), "directory": directory, "server": server,
                "buttonStatus": macro_api.NS_IFILEPICKER["returnOK"]}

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
        """True for the "yes" button (opts.yes, "Ok" by default)."""
        opts = opts or {}
        yes, no = opts.get("yes") or "Ok", opts.get("no") or "Cancel"
        answer = dialogs.custom_buttons(self._runner.host.global_prefs or _global_prefs(), message, [yes, no],
                                        opts.get("response") or yes, opts.get("text"), opts.get("title"),
                                        parent=self._runner.host.parent)
        return answer == yes.replace("&", "")

    def open(self, message, opts=None):
        """The name of the button pressed (customButtons.xul): opts.buttons
        are labels or [label, accesskey, tooltip]."""
        opts = opts or {}
        labels, tooltips = [], {}
        for button in opts.get("buttons") or ["OK", "Cancel"]:
            if isinstance(button, (list, tuple)):
                label = str(button[0])
                key = str(button[1]) if len(button) > 1 and button[1] else ""
                if len(button) > 2 and button[2]:
                    tooltips[label] = str(button[2])
                at = label.lower().find(key.lower()) if key else -1
                labels.append(label[:at] + "&" + label[at:] if at >= 0 else label)
            else:
                labels.append(str(button))
        return dialogs.custom_buttons(self._runner.host.global_prefs or _global_prefs(), message, labels,
                                      opts.get("response"), opts.get("text"), opts.get("title"),
                                      tooltips=tooltips, parent=self._runner.host.parent)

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


def _global_prefs():
    from qtedit.prefs import get_global_prefs
    return get_global_prefs()


class _SdkFile:
    """require("ko/file") (sdk/file.js) on local paths."""

    separator = os.sep

    def basename(self, path):
        return str(path).split(self.separator).pop()

    def dirname(self, path):
        return self.separator.join(str(path).split(self.separator)[:-1])

    def exists(self, path):
        return os.path.exists(path)

    def isFile(self, path):
        return os.path.isfile(path)

    def isDir(self, path):
        return os.path.isdir(path)

    def isEmpty(self, path):
        return os.path.isdir(path) and not os.listdir(path)

    def join(self, *parts):
        bits = []
        for part in parts:
            bits.extend(re.split(r"[\\/]", str(part)))
        return self.separator.join(bits)

    def list(self, path):
        return sorted(os.listdir(path))

    def mkpath(self, path):
        os.makedirs(path, exist_ok=True)

    def read(self, path, mode="r"):
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()

    def remove(self, path):
        os.remove(path)

    def rmdir(self, path):
        os.rmdir(path)

    def create(self, path, name=None):
        if name:
            path = os.path.join(path, name)
        if os.path.exists(path):
            raise MacroError(f"File already exists: {os.path.basename(path)}")
        open(path, "w").close()
        return True

    def rename(self, path, new_name=None):
        if not new_name:
            new_name = dialogs.prompt(f"Renaming {path}\nNew Name: ", os.path.basename(path))
            if not new_name:
                return None
        target = os.path.join(os.path.dirname(path), new_name)
        os.rename(path, target)
        return target

    def copy(self, path, to_dirname=None):
        target = os.path.join(to_dirname, os.path.basename(path))
        if os.path.isdir(path):
            shutil.copytree(path, target)
        else:
            shutil.copy2(path, target)
        return target

    def move(self, path, to_dirname=None):
        target = os.path.join(to_dirname, os.path.basename(path))
        shutil.move(path, target)
        return target


class _Uriparse:
    """ko.uriparse (uriparse.js): URIs and paths, and the Mapped URIs
    preference (the current project's, then the global one)."""

    def __init__(self, runner):
        self._runner = runner

    def _layers(self):
        host = self._runner.host
        layers = [host.project_prefs] if host.project_prefs is not None else []
        return layers + [host.global_prefs or _global_prefs()]

    def localPathToURI(self, path):
        from qtedit import mapped_uris
        return mapped_uris.path_to_uri(str(path))

    pathToURI = localPathToURI

    def URIToLocalPath(self, uri):
        from qtedit import mapped_uris
        return mapped_uris.uri_to_local_path(str(uri))

    def baseName(self, file):
        return str(file).rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]

    def dirName(self, file):
        from qtedit import mapped_uris
        return os.path.dirname(mapped_uris.uri_to_local_path(str(file)))

    def getMappedURI(self, uri, prefs=None, *args):
        """The URI mapped to its local location, or `uri`."""
        from qtedit import mapped_uris
        for layer in self._layers():
            mapped = mapped_uris.get_mapped_uri(str(uri), layer)
            if mapped != uri:
                return mapped
        return uri

    def getMappedPath(self, path, prefs=None, *args):
        """The reverse: the URI a local path (or file URI) is mapped
        from, or `path`."""
        from qtedit import mapped_uris
        uri = mapped_uris.path_to_uri(str(path))
        for layer in self._layers():
            mapped_uri, mapped_path = "", ""
            for prefix, local in mapped_uris.parse(layer.get("mappedPaths", "") or ""):
                if uri.startswith(local) and len(local) > len(mapped_path):
                    mapped_uri, mapped_path = prefix, local
            if mapped_uri:
                return mapped_uri + uri[len(mapped_path):]
        return path

    def addMappedURI(self, uri, path=None, *args):
        """The URI mapping dialog for `uri` and `path`; true when a
        mapping was made."""
        host = self._runner.host
        if host.add_mapped_uri is not None:
            return bool(host.add_mapped_uri(uri, path))
        from qtedit import mapped_uris
        answer = mapped_uris.add_mapped_uri(uri, path and mapped_uris.path_to_uri(str(path)), None, host.parent)
        if not answer:
            return False
        mapped_uris.add_mapping(host.global_prefs or _global_prefs(), answer[0], answer[1])
        return True


class _DbgListener:
    """ko.dbg.listener (koIDBGPListener): Debug > Listen for Debugging
    Connections, as the Debugger preferences set it up."""

    def __init__(self, runner):
        self._runner = runner

    def _prefs(self):
        return self._runner.host.global_prefs or _global_prefs()

    @property
    def port(self):
        from qtedit.debugger import listener
        return listener.listener().port()

    @property
    def address(self):
        from qtedit.debugger import listener
        return "" if listener.listener().accepts_remote() else "127.0.0.1"

    def isListening(self):
        from qtedit.debugger import listener
        return listener.listener().is_listening()

    def start(self, *args):
        from qtedit.debugger import listener
        prefs = self._prefs()
        prefs.set(listener.LISTEN_PREF, True)
        current = listener.apply_prefs(prefs)
        if not current.is_listening():
            prefs.set(listener.LISTEN_PREF, False)
            raise MacroError(f"Komodo could not listen for debugging connections on port "
                             f"{listener.configured_port(prefs)}: {current.error}")

    def stop(self, *args):
        from qtedit.debugger import listener
        prefs = self._prefs()
        prefs.set(listener.LISTEN_PREF, False)
        listener.apply_prefs(prefs)


class _RejectedSnippetValue:
    """What `new ko.snippets.RejectedSnippet(message)` makes, to throw."""

    name = "ko.snippets.RejectedSnippet"
    fileName = ""
    lineNumber = 0
    stack = ""

    def __init__(self, message=""):
        self.message = "" if message is None else str(message)


_LEADING_KEYWORD_RE = re.compile(r"(?:^|[;=])\s*\w+$")
_LEADING_KEYWORD_EXPLICIT_RE = re.compile(r"(?:^|[;=])\s*$")


class _Snippets:
    """ko.snippets (library/snippets.js): what EJS snippets call."""

    def __init__(self, runner):
        self._runner = runner

    @property
    def invokedExplicitly(self):
        from qtedit import snippets
        return snippets.invoked_explicitly

    @invokedExplicitly.setter
    def invokedExplicitly(self, value):
        from qtedit import snippets
        snippets.invoked_explicitly = bool(value)

    def RejectedSnippet(self, message="", ex=None):
        return _RejectedSnippetValue(message)

    def _editor(self, scimoz=None):
        if isinstance(scimoz, SciMoz):
            return scimoz.widget
        editor = self._runner.host.current_editor()
        if editor is None:
            raise MacroError("There is no editor.")
        return editor

    def getTextLine(self, scimoz=None, current_line=None):
        ed = self._editor(scimoz)
        line = ed.lineFromPosition(ed.currentPos()) if current_line is None else int(current_line)
        start, end = ed.positionFromLine(line), ed.lineEndPosition(line)
        return ed.textRange(start, end) if end > start else ""

    def rightOfFirstKeyword(self):
        regex = _LEADING_KEYWORD_EXPLICIT_RE if self.invokedExplicitly else _LEADING_KEYWORD_RE
        return bool(regex.search(self.getTextLine()))

    def verifyAtRightOfFirstKeyword(self):
        from qtedit.snippets import RejectedSnippet
        if not self.rightOfFirstKeyword():
            raise RejectedSnippet("not at start of line")

    rightOfFirstRubyKeyword = rightOfFirstKeyword
    verifyAtRightOfFirstRubyKeyword = verifyAtRightOfFirstKeyword

    def inPythonClass(self):
        """The caret's line is indented below a "class" line (comment
        lines and blank ones skipped)."""
        ed = self._editor()
        line = ed.lineFromPosition(ed.currentPos())

        def indent(text):
            return len(re.match(r"[ \t]*", text).group(0).replace("\t", "    "))
        current = indent(self.getTextLine(None, line))
        if current == 0:
            return False
        while line > 0:
            line -= 1
            text = self.getTextLine(None, line)
            body = text.strip()
            if indent(text) < current:
                if not body or body.startswith("#"):
                    continue
                return bool(re.match(r"class\b", body))
        return False

    def consumeLeadingNumericFactor(self, delimiter=":"):
        """A "<number><delimiter>" before the caret: removed, its number
        returned (0 without one)."""
        ed = self._editor()
        start = min(ed.anchor(), ed.currentPos())
        pos = ed.positionBefore(start)
        if pos < 0 or start == 0 or ed.textRange(pos, start) != (delimiter or ":"):
            return 0
        num_start = pos
        while num_start > 0:
            before = ed.positionBefore(num_start)
            if not ed.textRange(before, num_start).isdigit():
                break
            num_start = before
        if num_start == pos:
            return 0
        count = int(ed.textRange(num_start, pos))
        ed.setTargetRange(num_start, start)
        ed.replaceTarget("")
        return count

    def HTML_checkIsLessThanPresent(self):
        """The word before the caret is a tag name just typed after "<"."""
        ed = self._editor()
        end = max(ed.anchor(), ed.currentPos())
        line_start = ed.positionFromLine(ed.lineFromPosition(end))
        text = ed.textRange(line_start, end) if end > line_start else ""
        return bool(re.search(r"<[\w:.\-]+$", text))

    def HTML_emitLessThanIfNeeded(self):
        return "" if self.HTML_checkIsLessThanPresent() else "<"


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
        # The Komodo window's shorthands.
        glob.setProperty("Cc", self.js(api.components.classes))
        glob.setProperty("Ci", self.js(api.components.interfaces))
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
            "ko/file": _SdkFile,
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

    def call_function(self, index, args):
        """A JsFunction called from Python."""
        result = self.engine.globalObject().property("__callJs").call([index, self.js(list(args))])
        if result.isError():
            raise MacroError(self._error_text(result, None))
        return self.bridge.from_js(result.toVariant())

    def render_ejs(self, text):
        """An EJS template rendered (snippets.EjsError, RejectedSnippet)."""
        from qtedit.snippets import EjsError, RejectedSnippet
        glob = self.engine.globalObject()
        if not glob.hasProperty("__qteditEjs"):
            setup = self.engine.evaluate(_EJS, "<qtedit EJS>")
            setup.call([glob])
        result = glob.property("__qteditEjs").call([text])
        if result.isError():
            raise EjsError(result.toString())
        answer = result.toVariant() or {}
        if "text" in answer:
            return answer["text"]
        if answer.get("rejected"):
            raise RejectedSnippet(answer.get("error") or "")
        line = answer.get("line")
        raise EjsError(answer.get("error") or "Error in snippet",
                       int(line) if isinstance(line, (int, float)) and line > 0 else None)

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


# ko.snippets.EJS (Komodo's contrib/ejs/ejs_edited.js, EJS's compiler):
# "<% code %>" runs, "<%= expression %>" is written, "<%# %>" is a
# comment, "<%%" and "%%>" are literal; the newline (and blanks) after a
# code tag goes. Unlike Komodo's, each code tag ends its line of the
# compiled script, so a "//" comment in one ends at its "%>".
_EJS = r"""
(function (global) {
    "use strict";
    var TOKEN = /(<%%)|(%%>)|(<%=)|(<%#)|(<%)|(%>)/;

    function toText(input) {
        if (input === null || input === undefined) return "";
        if (input instanceof Date) return input.toDateString();
        if (input.toString) return input.toString();
        return "";
    }
    function split(source) {
        var parts = [], m;
        while ((m = TOKEN.exec(source)) !== null) {
            if (m.index > 0) parts.push(source.slice(0, m.index));
            parts.push(m[0]);
            source = source.slice(m.index + m[0].length);
        }
        if (source) parts.push(source);
        return parts;
    }
    function compile(source) {
        source = source.replace(/\r\n?/g, "\n").replace(/(<%(?!=)(?:(?!%>)[\s\S])*%>)[ \t]*(?:$|\n)/g, "$1");
        var code = "", tag = null, content = "", line = 1, tagLine = 1;
        function text() {
            if (content) code += "___ViewO.push(" + JSON.stringify(content) + ");\n";
            content = "";
        }
        split(source).forEach(function (token) {
            if (tag === null) {
                if (token === "<%%") content += "<%";
                else if (token === "<%" || token === "<%=" || token === "<%#") {
                    text();
                    tag = token;
                    tagLine = line;
                } else content += token;
            } else if (token === "%>") {
                if (tag === "<%") code += content + "\n";
                else if (tag === "<%=") code += "___ViewO.push(__ejsText(" + content + "));\n";
                tag = null;
                content = "";
            } else if (token === "%%>") content += "%>";
            else content += token;
            line += (token.match(/\n/g) || []).length;
        });
        if (tag !== null) {
            var error = new SyntaxError("Unclosed EJS tag " + tag);
            error.ejsLine = tagLine;
            throw error;
        }
        text();
        return "var ___ViewO = [];\n" + code + "return ___ViewO.join('');";
    }
    var helpers = {
        __ejsText: toText,
        to_text: function (input, nullText) {
            if (input === null || input === undefined) return nullText || "";
            return toText(input).replace(/\n/g, "<br />").replace(/''/g, "'");
        },
        view: function (template) { return render(String(template)); }
    };
    function render(template) {
        var body = compile(template);
        var process = new Function("_CONTEXT", "_VIEW", "with (_VIEW) { with (_CONTEXT) {\n" + body + "\n}}");
        return process.call({}, {}, helpers);
    }
    global.__qteditEjs = function (template) {
        try {
            return {text: render(template)};
        } catch (e) {
            var isObject = e !== null && typeof e === "object";
            var rejected = isObject && e.name === "ko.snippets.RejectedSnippet";
            var message = isObject && e.message !== undefined ?
                (e.name && !rejected ? e.name + ": " : "") + e.message : String(e);
            return {error: message, rejected: rejected, line: isObject && e.ejsLine ? e.ejsLine : null};
        }
    };
})
"""


def render_ejs(text, api, name=None):
    """An EJS snippet's text rendered with the macros' globals (ko,
    require, ...): the text, or snippets.RejectedSnippet / EjsError."""
    runner = JsMacroRunner(api, name)
    try:
        return runner.render_ejs(text)
    finally:
        if not runner._timers:
            runner.deleteLater()


def run(code, api, name=None, invoke_tool=None):
    """Run a JavaScript macro; what it returns, as a bool."""
    runner = JsMacroRunner(api, name, invoke_tool)
    try:
        return runner.run(code)
    finally:
        if not runner._timers:
            runner.deleteLater()
