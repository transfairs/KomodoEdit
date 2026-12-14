"""Focus Mode, src/modules/focusmode (content/focusmode.js) for qtedit.

View > Toggle Focus Mode (cmd_focusmode, Shift+F11 in the Default and
VSCode keybinding schemes) and a toolbar button hide the toolbar, the
menubar and the side panes, and bring back what was showing before.
The state lives in the prefs focusmode_on and focusmode_state, as in
Komodo.
"""
import json
import sys

ON_PREF = "focusmode_on"
STATE_PREF = "focusmode_state"
IS_MAC = sys.platform == "darwin"
PANES = (("leftPane", "left_pane"), ("rightPane", "right_pane"), ("bottomPane", "bottom_pane"))

_addon = None


def activate(addon):
    global _addon
    _addon = addon
    addon.register_command("focusmode", toggle, label="Toggle Focus Mode")
    addon.register_menu("Toggle Focus Mode", "cmd_focusmode", menu="popup_view",
                        id="menu_toggleFocusMode", before="menu_view_tabs")
    addon.register_button("toggleFocusMode", "Toggle Focus Mode", "cmd_focusmode",
                          icon="eye-icon", before="toggleLeftPane")


def deactivate(addon):
    global _addon
    _addon = None


def _prefs():
    return _addon.prefs


def is_active():
    return bool(_prefs().get(ON_PREF, False))


def saved_state():
    try:
        return json.loads(_prefs().get(STATE_PREF, "{}") or "{}")
    except ValueError:
        return {}


def get_state(window):
    """What is showing now: the toolbar, the menubar and each pane."""
    state = {
        "toolbars": not window._toolbar.isHidden(),
        "menu": not window.menuBar().isHidden(),
    }
    for key, attribute in PANES:
        state[key] = not getattr(window, attribute).isHidden()
    return state


def toggle(window=None):
    window = window or _addon.window()
    if window is None:
        return
    if is_active():
        disable(window)
    else:
        enable(window)


def enable(window):
    state = get_state(window)
    _prefs().set(STATE_PREF, json.dumps(state))
    _prefs().set(ON_PREF, True)
    if state["toolbars"]:
        window._run_command_id("cmd_toggleToolbars")
    if state["menu"] and not IS_MAC:
        window._run_command_id("cmd_toggleMenubar")
    for _key, attribute in PANES:
        getattr(window, attribute).setVisible(False)


def disable(window):
    _prefs().set(ON_PREF, False)
    state = saved_state()
    current = get_state(window)
    if state.get("toolbars") and state["toolbars"] != current["toolbars"]:
        window._run_command_id("cmd_toggleToolbars")
    if not IS_MAC and state.get("menu") and state["menu"] != current["menu"]:
        window._run_command_id("cmd_toggleMenubar")
    for key, attribute in PANES:
        if state.get(key):
            getattr(window, attribute).setVisible(True)
