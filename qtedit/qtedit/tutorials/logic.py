"""A tutorial's logic, run as JavaScript.

In Komodo IDE a tutorial's logic is a CommonJS module (tutorials.js
loadLogic wrote it to a temporary file and require()d it): lifecycle
hooks (start, preStep, step, preClose, close), callbacks for the
Markdown's [label][callback:name] links and validation functions a step
names in "Validate", all set on module.exports, usually by
`(function () { this.name = function () {...}; }).apply(module.exports)`.

qtedit runs it the same way, in a QJSEngine of its own per tutorial: the
macro engine of js_macros.py (its `ko`, require(), alert/confirm,
setTimeout and the Python objects bridged into JavaScript), with what
tutorial logic used of Komodo on top, each part on the TutorialHost
(host.py):

  require("tutorials"), require("tutorials/tutorials")
      logicCallout(name or {element, message, fail}), logicCallback(name),
      nextStep(force), prevStep(), close(), _getActive() (step, title,
      isSuccessStep, opts)
  require("ko/windows")
      getMain() (the global object: w.ko, w.require), getMostRecent()
      (another object while a window other than the main one or the
      tutorial's is active), getWindowByUrl(url) (the Preferences
      window's pref.xul, while it is open), getWindows()
  require("ko/dom"), $(selector[, context])
      the widgets a "#id" selector names: length, visible(), attr(name)
      and attr(name, value) (kohidden, hidden, collapsed: shown or
      hidden; id, label, value, tooltiptext read), text(), show(),
      hide(), element(), each(fn), first(), plus the no-ops a script may
      chain (addClass, removeClass, on, off, focus)
  require("chrome")
      Cc, Ci, Cu, components: Components as macros have it, plus
      koPartService's currentProject
  require("ko/dialogs") alert / confirm, alert(), confirm(),
  require("notify/notify") send / interact (the tutorials notifications)
  ko.uilayout.ensureTabShown(id), isTabShown(id),
      setToolbarsVisibility(visible, id)
  ko.widgets.getWidget(id) (show(), tab.selected, visible)
  ko.commands.doCommand(id) / doCommandAsync(id)
  ko.browse.openUrlInDefaultBrowser(url), ko.open.URI(uri)
  ko.scc.getCurrentService() (null outside version control)
  and what macros have: ko.views.manager (currentView.scimoz,
  koDoc, ...), require("ko/views") and require("ko/editor") (Komodo's
  own), ko.prefs and require("ko/prefs"), ko.dialogs, ko.interpolate,
  ko.logging, setTimeout and friends.

Komodo's semantics: a validator gets the editor's text and returns true
to pass, or a message (HTML; a javascript: link to logicCallback works
as in Komodo); anything else fails with the step's Validate Message. A
hook that returns false vetoes (preStep the next step, preClose
closing). An exception in the logic, in loading it, a hook, a callback,
a validator or a timer, is reported as a tutorials notification with its
message and the logic's line; a hook that threw does not veto (a
preClose that always throws must not keep the tutorial open) and a
validator that threw fails with the error as its message.

Not there: the rest of XPCOM (Components.utils, services other than
koInfoService, koWebbrowser and koPartService), DOM nodes (a widget is
not an element: no children, styles, events or new elements),
contrib/underscore and the other Komodo SDK modules qtedit doesn't
have (require() throws "qtedit has no module ...").

load(tutorial, code) loads the logic of a running tutorial (runtime.py);
parse(code) loads it on its own, to see what it exports.
"""
import copy
import logging
import re

from qtedit import js_macros, macro_api

log = logging.getLogger("qtedit.tutorials")

__all__ = ["Logic", "LogicError", "load", "parse", "HOOKS"]

HOOKS = ("start", "preStep", "step", "preClose", "close")
FILE_NAME = "tutorial logic"
# koPartService, the one more XPCOM service tutorial logic asks for.
PART_SERVICE = "@activestate.com/koPartService;1"
_PREFS_URL_RE = re.compile(r"/pref/pref\.xul$|^chrome://komodo/content/pref/")
_NO_VALUE = object()


class LogicError(Exception):
    """An exception in the logic: its message and line (in the logic,
    else None)."""

    def __init__(self, message, line=None):
        super().__init__(message)
        self.message = message
        self.line = line

    def __str__(self):
        return f"{self.message} (line {self.line})" if self.line else self.message


_HELPERS = r"""
(function (global, tut, logicFile) {
    "use strict";
    var base = global.require;
    var other = {closed: false, document: null};
    var windows = {
        getMain: function () { return global; },
        getMostRecent: function () { return tut.mainWindowActive() ? global : other; },
        getWindows: function () { return [global]; },
        getWindowByUrl: function (url) { return tut.windowOpen(String(url)) ? other : null; },
        getWindowsByUrl: function (url) { return tut.windowOpen(String(url)) ? [other] : []; }
    };
    global.require = function (name) {
        if (name === "ko/windows") return windows;
        return base(name);
    };

    function line(e) {
        // The logic's line: the error's own, or its stack's first frame
        // in the logic (an error a Python method raised starts in the
        // bridge).
        if (e === null || typeof e !== "object") return null;
        if (String(e.fileName).replace(/^file:/, "") === logicFile && e.lineNumber) return e.lineNumber;
        var stack = String(e.stack || "").split("\n");
        for (var i = 0; i < stack.length; i++) {
            var at = stack[i].lastIndexOf(logicFile + ":");
            if (at >= 0) {
                var n = parseInt(stack[i].slice(at + logicFile.length + 1), 10);
                if (n > 0) return n;
            }
        }
        return null;
    }
    function failure(e) {
        var message;
        if (e !== null && typeof e === "object" && e.message !== undefined)
            message = (e.name ? e.name + ": " : "") + e.message;
        else
            message = String(e);
        return {ok: false, message: message, line: line(e)};
    }
    return {
        line: line,
        load: function (factory) {
            var module = {exports: {}, id: "tutorial"};
            try {
                factory.call(module.exports, global.require, module, module.exports);
            } catch (e) {
                return failure(e);
            }
            var exports = module.exports;
            if (exports === null || typeof exports !== "object" && typeof exports !== "function")
                exports = {};
            return {ok: true, value: exports};
        },
        has: function (logic, name) { return name in logic; },
        names: function (logic) {
            var names = [];
            for (var name in logic) names.push(name);
            return names;
        },
        truthy: function (logic, name) { return !!logic[name]; },
        call: function (logic, name, args) {
            try {
                return {ok: true, value: logic[name].apply(logic, args || [])};
            } catch (e) {
                return failure(e);
            }
        }
    };
})
"""


# -- what the logic's require() and ko get, on the TutorialHost ---------------------------

class _Elements:
    """ko/dom's $(selector): the widgets the selector names (one, by its
    "#id", or none)."""

    def __init__(self, host, selector):
        self._host = host
        self.selector = selector
        self._element = host.find_element(selector) if selector else None

    @property
    def length(self):
        return 0 if self._element is None else 1

    def element(self, *args):
        return self.selector if self._element is not None else None

    def visible(self):
        return self._element is not None and bool(self._host.element_shown(self._element))

    def attr(self, name, value=_NO_VALUE, *args):
        if value is _NO_VALUE:
            if self._element is None:
                return None
            return self._host.element_attribute(self._element, str(name))
        if self._element is not None or str(name) == "kohidden":
            self._host.set_element_attribute(self.selector, self._element, str(name), value)
        return self

    def removeAttr(self, name):
        return self.attr(name, None)

    def text(self, *args):
        return self.attr("label") or ""

    def show(self):
        return self.attr("hidden", "false")

    def hide(self):
        return self.attr("hidden", "true")

    def first(self):
        return self

    def each(self, callback):
        if self._element is not None and callable(callback):
            callback(self)
        return self

    def _chain(self, *args):
        return self

    addClass = removeClass = toggleClass = on = off = focus = _chain

    def exists(self):
        return self._element is not None


class _Tab:
    def __init__(self, host, widget_id):
        self._host = host
        self._id = widget_id

    @property
    def selected(self):
        return bool(self._host.widget_showing(self._id))


class _Widget:
    """ko.widgets.getWidget(id): a pane widget."""

    def __init__(self, host, widget_id):
        self._host = host
        self.id = widget_id
        self.tab = _Tab(host, widget_id)

    @property
    def visible(self):
        return self.tab.selected

    def show(self, *args):
        self._host.show_widget(self.id)


class _Active:
    """require("tutorials")._getActive(): the running tutorial."""

    def __init__(self, tutorial):
        self._tutorial = tutorial

    @property
    def step(self):
        return self._tutorial.step

    @property
    def title(self):
        return self._tutorial.title

    @property
    def isSuccessStep(self):
        return self._tutorial.is_success_step

    @property
    def opts(self):
        return copy.deepcopy(self._tutorial.opts)


class _TutorialsModule:
    """require("tutorials") (sdk/tutorials.js): the running tutorial."""

    JS_NAMES = ("_getActive",)

    def __init__(self, tutorial):
        self._tutorial = tutorial

    def logicCallout(self, callout):
        return self._tutorial.logic_callout(callout)

    def logicCallback(self, name):
        self._tutorial.logic_callback(str(name))

    def nextStep(self, force=False, *args):
        self._tutorial.next_step(force is True)

    def prevStep(self, *args):
        self._tutorial.prev_step()

    def close(self, *args):
        return self._tutorial.close()

    def nextTip(self, *args):
        self._tutorial.next_tip()

    def validateStep(self, *args):
        return self._tutorial.validate_step()

    def _getActive(self):
        return _Active(self._tutorial)

    def getActive(self):
        return _Active(self._tutorial)


class _PartService:
    """koIPartService: the current project."""

    def __init__(self, host):
        self._host = host

    @property
    def currentProject(self):
        return self._host.current_project() or None


class _Component:
    def __init__(self, host, contract, fallback):
        self._host = host
        self._contract = contract
        self._fallback = fallback

    def getService(self, interface=None):
        if self._contract == PART_SERVICE:
            return _PartService(self._host)
        return self._fallback.getService(interface)

    createInstance = getService


class _Classes:
    """Components.classes, with koPartService."""

    def __init__(self, host, classes):
        self._host = host
        self._classes = classes

    def __getattr__(self, contract):
        if contract.startswith("_"):
            raise AttributeError(contract)
        return _Component(self._host, contract, self._classes[contract])

    __getitem__ = __getattr__


class _WindowState:
    """What the JavaScript ko/windows asks."""

    def __init__(self, host):
        self._host = host

    def mainWindowActive(self):
        return bool(self._host.main_window_active())

    def windowOpen(self, url):
        if _PREFS_URL_RE.search(url or ""):
            return bool(self._host.prefs_open())
        return False


class _Uilayout:
    """ko.uilayout."""

    def __init__(self, host):
        self._host = host

    def ensureTabShown(self, widget_id, focus=False, *args):
        self._host.show_widget(str(widget_id))
        # Komodo's callbacks waited for the widget before their callout
        # (setTimeout); its layout is done here.
        self._host.settle()

    def isTabShown(self, widget_id, *args):
        return bool(self._host.widget_showing(str(widget_id)))

    def setToolbarsVisibility(self, visible, element_id=None, *args):
        if element_id is None:
            element_id = "main-toolboxrow-wrapper"
        if visible:
            self._host.show_toolbar(str(element_id))
        else:
            self._host.hide_toolbar(str(element_id))


class _Notify:
    """require("notify/notify"): the tutorials notifications."""

    P_INFO, P_WARNING, P_ERROR, P_NOW = "info", "warning", "error", "now"

    def __init__(self, host):
        self._host = host

    def _priority(self, opts):
        priority = (opts or {}).get("priority") if isinstance(opts, dict) else None
        return priority if priority in ("info", "warning", "error") else "info"

    def send(self, message, category=None, opts=None):
        self._host.notify(str(message), priority=self._priority(opts))

    def interact(self, message, category=None, opts=None):
        self._host.notify(str(message), priority=self._priority(opts), interact=True)


class _Dialogs(js_macros._SdkDialogs):
    """require("ko/dialogs"): alert and confirm as the tutorial's."""

    def __init__(self, runner, host):
        super().__init__(runner)
        self._host = host

    def alert(self, message, opts=None):
        self._host.alert(str(message))

    def confirm(self, message, opts=None):
        return bool(self._host.confirm(str(message)))


def _macro_host(host):
    """The macro API's view of the window: the window's own when it has
    one, else what the TutorialHost can do."""
    getter = getattr(type(host), "macro_host", None)
    found = getter(host) if getter is not None else None
    if isinstance(found, macro_api.MacroHost):
        return found
    return macro_api.MacroHost(run_command=host.run_command, open_uri=host.open_uri,
                               toolbox_trees=lambda: [], current_editor=lambda: None)


class _Runner(js_macros.JsMacroRunner):
    """The macro engine with what tutorial logic has on top."""

    def __init__(self, tutorial):
        self.tutorial = tutorial
        self.thost = tutorial.host
        api = macro_api.KomodoAPI(_macro_host(self.thost))
        super().__init__(api, f"{FILE_NAME}: {tutorial.title}")
        host = self.thost
        ko = self.ko
        ko.uilayout = _Uilayout(host)
        ko.commands = js_macros._Namespace(doCommand=host.run_command, doCommandAsync=host.run_command)
        ko.browse = js_macros._Namespace(openUrlInDefaultBrowser=lambda url, *args: host.open_url(str(url)),
                                         openUrl=lambda url, *args: host.open_url(str(url)))
        ko.open = js_macros._Namespace(URI=lambda uri, *args: host.open_uri(str(uri)),
                                       multipleURIs=lambda uris, *args: [host.open_uri(str(u)) for u in uris]
                                       and None)
        ko.widgets = js_macros._Namespace(getWidget=lambda widget_id, *args: _Widget(host, str(widget_id)))
        ko.scc = js_macros._Namespace(getCurrentService=self._scc_service)
        self.classes = _Classes(host, api.components.classes)
        glob = self.engine.globalObject()
        glob.setProperty("Cc", self.js(self.classes))
        glob.setProperty("$", self.js(self.dom))
        setup = self.engine.evaluate(_HELPERS, "<qtedit tutorial helpers>")
        self.helpers = setup.call([glob, self.js(_WindowState(host)), FILE_NAME])

    def _scc_service(self, *args):
        return js_macros._Namespace(name="scc") if self.thost.under_vcs() else None

    def dom(self, selector=None, context=None, *args):
        if isinstance(selector, _Elements):
            return selector
        return _Elements(self.thost, selector if isinstance(selector, str) else "")

    def sdk_module(self, name):
        host = self.thost
        if name in ("tutorials", "tutorials/tutorials"):
            return _TutorialsModule(self.tutorial)
        if name == "ko/dom":
            return self.dom
        if name == "chrome":
            components = self.api.components
            return {"Cc": self.classes, "Ci": components.interfaces, "Cu": components.utils,
                    "Cr": components.results, "components": components}
        if name == "ko/dialogs":
            return _Dialogs(self, host)
        if name == "notify/notify":
            return _Notify(host)
        if name == "ko/uilayout":
            return self.ko.uilayout
        return super().sdk_module(name)

    def _alert(self, message=""):
        self.thost.alert(str(message))

    def _confirm(self, message=""):
        return bool(self.thost.confirm(str(message)))

    def _error_text(self, error, code):
        line = self.helpers.property("line").call([error])
        message = error.toString()
        return f"{message} (line {line.toInt()})" if line.isNumber() and line.toInt() > 0 else message

    def report(self, message):
        """An error in a timer's function."""
        self.thost.notify(f"Error in the tutorial logic: {message}", priority="error")

    # -- the logic ------------------------------------------------------------------

    def _answer(self, answer):
        if not answer.property("ok").toBool():
            line = answer.property("line")
            raise LogicError(answer.property("message").toString(),
                             line.toInt() if line.isNumber() and line.toInt() > 0 else None)
        return answer.property("value")

    def load(self, code):
        """The module's exports (a QJSValue); raises LogicError."""
        source = "(function (require, module, exports) {" + code + "\n})"
        factory = self.engine.evaluate(source, FILE_NAME, 1)
        if factory.isError():
            line = factory.property("lineNumber").toInt()
            raise LogicError(factory.toString(), line or None)
        return self._answer(self.helpers.property("load").call([factory]))

    def has(self, exports, name):
        return self.helpers.property("has").call([exports, name]).toBool()

    def names(self, exports):
        return [str(n) for n in self.helpers.property("names").call([exports]).toVariant() or []]

    def truthy(self, exports, name):
        return self.helpers.property("truthy").call([exports, name]).toBool()

    def call(self, exports, name, args):
        answer = self.helpers.property("call").call([exports, name, self.js(list(args))])
        return self._answer(answer)


def _python(value):
    """A JavaScript result as Python: True/False, a str, None, a
    number, else True for any other (object) value."""
    if value.isBool():
        return value.toBool()
    if value.isString():
        return value.toString()
    if value.isUndefined() or value.isNull():
        return None
    if value.isNumber():
        return value.toNumber()
    return value


class Logic:
    """A tutorial's loaded logic; empty (false) without any."""

    def __init__(self, runner=None, exports=None):
        self._runner = runner
        self._exports = exports

    def __bool__(self):
        return self._runner is not None

    def __contains__(self, name):
        """`name in logic`, as tutorials.js asks for links and validators."""
        return self._runner is not None and self._runner.has(self._exports, name)

    def defines(self, name):
        """The logic's `name` is set (tutorials.js `if (logic.name)`, for
        the hooks)."""
        return self._runner is not None and self._runner.truthy(self._exports, name)

    def call(self, name, *args):
        """logic[name](...args) with the logic as `this`: its result as
        Python (True, False, a str, None, a number, or the QJSValue);
        raises LogicError."""
        if self._runner is None:
            raise LogicError(f"{name} missing from tutorial logic.")
        return _python(self._runner.call(self._exports, name, args))

    @property
    def functions(self):
        """The names the logic exports."""
        return self._runner.names(self._exports) if self._runner is not None else []

    @property
    def runner(self):
        return self._runner


def load(tutorial, code):
    """The tutorial's logic, loaded (its module code run); raises
    LogicError. An empty Logic for no code."""
    if not (code or "").strip():
        return Logic()
    runner = _Runner(tutorial)
    return Logic(runner, runner.load(code))


class _NullHost:
    """A host that does nothing, for parse()."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kwargs: None


class _Detached:
    """parse()'s stand-in for a running tutorial."""

    title = "Untitled"
    step = 0
    is_success_step = False

    def __init__(self):
        self.host = _NullHost()
        self.opts = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *args, **kwargs: None


def parse(code):
    """The logic loaded on its own, without a tutorial or window (to see
    what it exports: Logic.functions); raises LogicError."""
    return load(_Detached(), code)
