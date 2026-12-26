"""Komodo IDE's ActiveState State Tool integration (modules/state), on
ActiveState's `state` command line tool:

- tool.py: the SDK (tool.js): the binary, running it, reading its JSON,
  activestate.yaml, the language guess, the install;
- controller.py: a window's part (tool.js and button.js): activating
  the runtime of a project or place with an activestate.yaml (its
  variables apply to every process qtedit starts), the side toolbar
  button "State Tool" and its menus, scripts (edit, run), constants,
  packages, runtime updates, the install offer, notifications;
- secrets_dialog.py, platform_wizard.py, prefs_ui.py: the secrets
  dialog, the "add a Platform runtime" wizard, Preferences > State Tool.

The State Tool's own login (`state auth`) is used: Komodo logged the
tool in with the credentials of its own ActiveState account (ko/auth:
API key, private key, `state auth --username --password` and `state
export private-key` at every start) and set ACTIVESTATE_CLI_CONFIGDIR to
its profile. qtedit has no such account; when the Platform refuses a
command for want of a login, a notification says so and offers `state
auth` in a terminal.

Komodo bugs not copied:
- At every start without the State Tool, Komodo downloaded the
  installer and ran it unasked (tool.js load); the install is offered
  now (the button's "Install state tool", a notification, the wizards).
- saveEnv wrote the activated runtime's variables into the project's
  userEnvironmentStartupOverride, but getProjectEnv never read a line
  (`let k, v = line.split("=")`) and the merged variables were written
  as env[k] ("undefined" for the project's own ones), so the project's
  own environment overrides were lost; activating a place without a
  project failed ("Are you using a project?"). The runtime's variables
  are kept in memory for the open project or place and apply on top of
  the user environment (environ.set_activated_environment); the project
  file stays as it was.
- Every change of the Places directory activated the project's runtime
  again (current_place_opened ran reactivate); now only a different
  project or place directory activates, and a place with an
  activestate.yaml (without a project) has its runtime too.
- runExternal (Run Script) failed with a ReferenceError (`success` was
  never defined), so running a script always failed.
- The button's "Install state tool" called state.install, which did not
  exist (installBackground did).
- getUser ignored the caller's callbacks for failures
  (getDefaultCallbacks(callerCallbacks)); pull never reported a failure
  to its caller; getProjectURL failed on an activestate.yaml without a
  commitID.
- detectLanguage's walk kept one depth counter for the whole tree (it
  went negative and stopped limiting), followed symlinked folders, took
  the text after the first "." as the extension ("a.b.py" was "b") and
  never matched Makefile.PL and Build.PL (it looked for "Makefile.pl").
- The secrets dialog left every field disabled after a failed save or
  load.
- The platform wizard never showed "Please choose an organization to
  continue." (the label was not on the page), "No organizations
  available" never showed (an object's length), and without a current
  project it created no project file and then failed to open the
  undefined project.
- The "New!" before "ActiveState Platform Integration" showed after
  the platform_not_new date instead of before it.
"""

DYNAMIC_BUTTON_ID = "state"
DYNAMIC_BUTTON_LABEL = "State Tool"
# Komodo IDE's .icon-state glyph is not in Komodo Edit's icon font.
DYNAMIC_BUTTON_ICON = "server"

_registered = False


def _controller(window):
    return window.state_tool() if hasattr(window, "state_tool") else None


def register_dynamic_button():
    """button.js dynamicButton.register("State Tool")."""
    from qtedit import toolbar

    def enabled(window):
        controller = _controller(window)
        return controller is not None and controller.button_enabled()

    def state(window):
        controller = _controller(window)
        return controller.button_state() if controller is not None else None

    def menuitems(window):
        controller = _controller(window)
        return controller.menu_items() if controller is not None else []

    def initialize(window):
        controller = _controller(window)
        return controller.initialize_items() if controller is not None else []
    toolbar.register_dynamic(toolbar.DynamicButton(
        DYNAMIC_BUTTON_ID, DYNAMIC_BUTTON_LABEL, DYNAMIC_BUTTON_LABEL, icon=DYNAMIC_BUTTON_ICON,
        menuitems=menuitems, is_enabled=enabled, state=state, menuitems_initialize=initialize))


def ensure_registered():
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import prefs as prefs_module
    from qtedit.state import controller, prefs_ui, tool
    for name, value in tool.DEFAULT_PREFS.items():
        prefs_module.DEFAULT_PREFS.setdefault(name, value)
    controller.ensure_category()
    prefs_ui.register_panel()
    register_dynamic_button()
