"""Code Intelligence, Komodo IDE's src/modules/codeintel
(content/sdk/feature/*.js) for qtedit: the features built on the
symbols of a document (qtedit.symbols).

- The Symbol Browser (symbolbrowser.js): a right pane tab listing the
  classes, functions and sections of the current file, filterable,
  following the caret's scope; View > Show/Hide Symbol Browser Tab.
- The Symbol List (symbollist.js): the caret's scope in the statusbar,
  next to the breadcrumbs, opening a filterable menu of the symbols;
  Navigation > Show Symbol List.
- Find References (findreferences.js): the uses of the symbol at the
  caret under a directory, in Commando's Symbol References scope.
- Jump to Next/Previous Section (jumpsections.js) in the Navigation
  menu, F8 in the Legacy scheme.

Completions, calltips and go to definition are qtedit's own (Komodo
Edit had them too).
"""
from qtedit import symbols

from . import findreferences, symbolbrowser, symbollist

# prefs.p.xml's codeintel defaults (Komodo IDE).
PREF_DEFAULTS = {
    "codeintel.symbolbrowser.enabled": True,
    "codeintel.symbollist.enabled": True,
    "codeintel.symbollist.scope_update_delay": 500,
    "codeintel.symbollist.showall": False,
    "codeintel.symbollist.max_filesize": 100000,
    "codeintel.jumpsections.enabled": True,
    "codeintel.findreferences.enabled": True,
    "codeintel.symbolbrowser.debounce_delay": 200,
    "codeintel.symbolbrowser.scope_update_delay": 500,
    "codeintel.symbolbrowser.code_update_delay": 2000,
    "codeintel.symbolbrowser.showall": False,
    "codeintel.symbolbrowser.locate_scope": True,
    "codeintel.symbolbrowser.sort": "organic",
    "codeintel.symbolbrowser.max_filesize": 100000,
    "codeintel.symbolbrowser.buffer": 4,
}

JUMP_NEXT_LABEL = "Jump to Next Section"
JUMP_PREV_LABEL = "Jump to Previous Section"
JUMP_NEXT_COMMAND_LABEL = "CodeIntel: Jump to Next Section"
JUMP_PREV_COMMAND_LABEL = "CodeIntel: Jump to Previous Section"

_addon = None


def activate(addon):
    global _addon
    _addon = addon
    for name, value in PREF_DEFAULTS.items():
        addon.register_pref_default(name, value)
    if addon.prefs.get("codeintel.symbolbrowser.enabled", True):
        symbolbrowser.start(addon)
    if addon.prefs.get("codeintel.jumpsections.enabled", True):
        _start_jumpsections(addon)
    if addon.prefs.get("codeintel.symbollist.enabled", True):
        symbollist.start(addon)
    if addon.prefs.get("codeintel.findreferences.enabled", True):
        findreferences.start(addon)


def deactivate(addon):
    global _addon
    symbolbrowser.stop(addon)
    symbollist.stop(addon)
    findreferences.stop(addon)
    _addon = None


# -- jumpsections.js -------------------------------------------------------------

def _start_jumpsections(addon):
    addon.register_command("jumpToNextSection", lambda: jump(1), label=JUMP_NEXT_COMMAND_LABEL,
                           enabled=_jump_enabled)
    addon.register_command("jumpToPrevSection", lambda: jump(-1), label=JUMP_PREV_COMMAND_LABEL,
                           enabled=_jump_enabled)
    addon.register_menu(JUMP_NEXT_LABEL, "cmd_jumpToNextSection", menu="naviation_menupopup",
                        id="menu_jumpToNextScope", after="cmd_findAllFunctions")
    addon.register_menu(JUMP_PREV_LABEL, "cmd_jumpToPrevSection", menu="naviation_menupopup",
                        id="menu_jumpToPrevScope", after="cmd_jumpToNextSection")


def _current_editor():
    editor = _addon.editor() if _addon is not None else None
    return editor if editor is not None and hasattr(editor, "language_name") else None


def _jump_enabled():
    editor = _current_editor()
    return editor is not None and symbols.supported(editor.language_name())


def jump(direction, editor=None, window=None):
    """jumpToNextSection / jumpToPrevSection: the caret to the start of
    the next (previous) scope."""
    editor = editor or _current_editor()
    if editor is None or not symbols.supported(editor.language_name()):
        return
    window = window or (_addon.window() if _addon is not None else None)
    line = editor.lineFromPosition(editor.currentPos()) + 1

    def on_symbols(result, _error):
        if not result:
            return
        pick = symbols.next_scope if direction > 0 else symbols.prev_scope
        scope = pick(result, line)
        if scope is not None and scope.get("line"):
            editor.gotoLine(scope["line"] - 1)

    symbols.fetch(getattr(window, "codeintel", None), editor, on_symbols)
