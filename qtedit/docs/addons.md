# qtedit add-ons

qtedit add-ons are the Python counterpart of Komodo's bootstrapped
extensions. The interface follows Komodo's add-on SDK (`ko/commands`,
`ko/keybindings`, `ko/menu`, `ko/prefs`, `notify`, `ko.widgets`), so a
Komodo add-on can be converted piece by piece. The implementation is in
`qtedit/addons.py`, and the managers are in `qtedit/addons_ui.py`.
`examples/addons/wordcount/` is a complete example.

## Package layout

```
wordcount/
  addon.json     the manifest (Komodo: install.rdf)
  main.py        activate/deactivate (Komodo: bootstrap.js)
  helpers.py     more modules: `from . import helpers`
  icon.png       optional
```

`addon.json`:

| Key | Meaning |
|---|---|
| `id` | Unique id, e.g. `wordcount@example.org` (letters, digits, `._@+-`). Required. |
| `name`, `version`, `description`, `creator`, `homepage` | Shown in the managers. |
| `icon` | Image file inside the package. |
| `api` | Add-on API version the package was written for (currently `1`). A higher version is listed as outdated and not started. |
| `main` | The Python file to run. Leave it out for a data-only package. |
| `color_schemes` | A folder of `.ksf` color schemes. |
| `keybinding_schemes` | A folder of `.kkf` keybinding schemes. |

All paths must stay inside the package.

## Lifecycle

```python
def activate(addon):      # bootstrap.js startup + loadIntoWindow
    ...

def deactivate(addon):    # shutdown (optional)
    ...

def options(addon, parent):   # the Options button (optional)
    ...
```

Everything registered through `addon` is undone automatically when the
add-on is disabled, uninstalled or replaced. Enabling, disabling,
installing and uninstalling need no restart. Each start imports the
code afresh.

If `activate` raises, the error is shown in the managers ("Error: ..."),
and whatever the add-on had registered is removed again.

## The `addon` object

| qtedit | Komodo SDK |
|---|---|
| `addon.register_command(name, run, label=, enabled=, checked=, default_bind=, force_bind=)` returns the command id (`cmd_` prefix added). | `require("ko/commands").register(name, cb, {label, defaultBind, forceBind})`, plus `isEnabled` |
| `addon.unregister_command(name)` | `ko/commands unregister` |
| `addon.register_keybinding(command, "Ctrl+K, W", force=False)` | `require("ko/keybindings").register` |
| `addon.register_menu(label, command, menu="menu_tools", before=, after=, separator=)` | `require("ko/menu").register({label, command, context: [{select, before, after}]})` |
| `addon.register_widget(id, label, factory, pane="right", icon=)` | `ko.widgets.registerWidget` |
| `addon.register_button(id, label, command, icon=, tooltip=, before=, after=, checkbox=)` | `require("ko/button").register({id, label, command, classList, context})` |
| `addon.register_pref_default(name, value)` | `defaults/preferences`, `prefdefault` |
| `addon.register_pref_overlay(panel, node, before=, after=, parent=)` | `overlay chrome://komodo/content/pref/pref-<panel>.xul ...` in `chrome.manifest` |
| `addon.connect(signal, slot)` returns a handle, `addon.disconnect(handle)` | `addEventListener` on a view or scimoz, removed on unload |
| `addon.each_window(setup)`: `setup(window)` may return a cleanup callable | `loadIntoWindow` / `unloadFromWindow` |
| `addon.on(event, callback)`, `addon.off(...)` | `window.addEventListener("current_view_changed", ...)` and friends |
| `addon.prefs` (the global prefs: `get`, `set`, `changed` signal) | `require("ko/prefs")` |
| `addon.notify(message)` | `require("notify/notify").send` |
| `addon.window()`, `addon.windows()`, `addon.editor()` | `require("ko/windows").getMain()`, `ko.views.manager.currentView` |
| `addon.data_dir()` | the profile folder an add-on wrote into |
| `addon.path`, `addon.id`, `addon.manifest` | `startupData.installPath`, `startupData.id` |

Notes:

- **Commands** work like Komodo's. They can be bound in Preferences > Key
  Bindings, they appear in Commando's Commands scope, and `enabled`
  greys out their menu items.
- **Default keys** are applied only when the current keybinding scheme
  binds neither the command nor the keys. With `force_bind`, the default
  applies even if the keys are already in use. Komodo wrote add-on keys
  into the scheme file. qtedit keeps them separate, so they go away with
  the add-on.
- **Menus.** These are the menubar menus by Komodo id: `menu_file`,
  `menu_edit`, `menu_code`, `navigation_menu`, `menu_view`,
  `menu_project`, `menu_tools`, `help_menu`, any submenu id, or the popup
  ids (`popup_tools`, ...). `before`/`after` take a sibling's command id or
  submenu id. `command` is a command id or a callable.
- **Pane widgets.** The factory is called once per window, as
  `factory(window)`. `icon` is a glyph name from the skin's icon font
  (`code`, `inbox`, `paint-brush`, ...).
- **Toolbar buttons** go into the group of the button `before` or
  `after` names (`toggleLeftPane`, `saveButton`, `macroRecord`, ...),
  else before the pane toggles. `icon` is a skin CSS class such as
  `eye-icon`. View > Toolbars > Customize lists them.
- **Pref defaults** sit below qtedit's own defaults and above Komodo's.
  They go away with the add-on; values the user set stay.
- **Pref overlays** put a piece of a Preferences page in, written as a
  `prefs_ui.json` tree: `{"tag": "groupbox", "attrs": {...},
  "children": [...]}`. `panel` is `"editsmart"`, `"pref-editsmart.xul"`
  or the chrome URL. The node goes before or after the element with that
  id, else last in `parent` or the page. Prefs in it (`pref="true"` with
  `prefstring` or `id`) are loaded and saved like the page's own.
- **Signals.** `addon.connect` is for Qt signals of objects qtedit gives
  an add-on, such as an editor's `modified` or `marginClicked`, or
  `addon.prefs.changed`. Whatever is still connected is disconnected when
  the add-on stops.

## Events

Callbacks get the window first.

| Event | Arguments |
|---|---|
| `window_opened` | `(window)` (`komodo-ui-started`) |
| `window_closed` | `(window)` |
| `view_opened` | `(window, editor)` |
| `view_closed` | `(window, editor)` |
| `current_view_changed` | `(window, editor or None)` |
| `file_saved` | `(window, editor, path)` |
| `current_view_language_changed` | `(window, editor)` |

## Where add-ons live

- `<profile>/addons/<id>/`: installed by the user. These can be uninstalled.
  `<profile>` is qtedit's config directory, the one that holds `prefs.json`.
- `qtedit/addons/<id>/`: system add-ons that ship with qtedit. These can be
  disabled but not uninstalled.
- Disabled ids are stored in the `addons_disabled` pref.
- `<profile>/addon-data/<id>/` is `addon.data_dir()`. It is kept when an
  add-on is uninstalled.
- Help > Troubleshooting > Restart Without Addons starts qtedit once
  without the profile's add-ons.

## System add-ons

These Komodo modules ship converted, in `qtedit/addons/`:

- **Focus Mode** (`focusmode@activestate.com`): View > Toggle Focus Mode,
  the eye button on the toolbar, `cmd_focusmode` (Shift+F11 in the
  Default and VSCode schemes). It hides the toolbar, the menubar and the
  side panes and brings back what was showing.
- **Track Changes** (`trackchanges@activestate.com`): a 6px margin marks
  the lines that differ from the file on disk (new, changed, deleted, in
  the skin's `@scc-*` colors). Clicking a mark shows the change with
  Revert Changes. `cmd_trackchanges_nextChange` and
  `cmd_trackchanges_previousChange` move between changes. Preferences >
  Editor > Smart Editing has the on/off switch (`trackchanges_enabled`).
  Like Komodo Edit it compares with the file on disk, not with source
  control.
- **.editorconfig Support** (`editorconfig@activestate.com`): when a file
  first becomes current, the `.editorconfig` files above it set its file
  preferences (indentation, tab width, line endings, trailing
  whitespace, final newline, edge line). It bundles EditorConfig Python
  Core 0.12 (see `editorconfig_core/CHANGES.txt`).
- **Komodo Spellchecker** (`komodospellchecker@ActiveState.com`): Tools >
  Check Spelling... and the editor context menu's Check Spelling... run
  `cmd_checkSpelling`, the Check Spelling dialog over the document (from
  the caret, then around from the top) or over the selection. It checks
  comments, strings and, in prose and markup, plain text; it skips
  all-caps, camelCase and words with digits, dots or underscores. Ignore
  All lasts until qtedit quits, Add Word goes to the personal dictionary
  (`persdict.dat` in the add-on's data folder, edited with Edit...). The
  language is kept in the `spellcheckLangID` pref of the file and the
  global prefs; the default is en_US, as Komodo shipped only that
  dictionary. It needs pyenchant and libenchant with the system's
  Hunspell dictionaries (hunspell-en-us and the like). Unlike Komodo,
  Replace All leaves identifiers in code alone.

Menu items a Komodo module's overlay added (they carry `"package"` in
`menus.json`) show only while their command is registered, so they
disappear with the add-on, as they did in Komodo.

## Managers and installing

- **Tools > Add-ons**: Commando's Packages scope, opened on "Installed
  Packages". It also offers the package kinds, Manage Packages (List
  Installed / System Addons / Disabled / Outdated), and Install From
  File / Folder. Expanding a package (right arrow) offers Uninstall,
  Enable/Disable and Options.
- **Tools > Add-ons (Legacy)**: the Add-ons Manager window, with the
  Extensions, Appearance and Keybindings categories and the gear menu for
  installing.

Packages are installed from a folder or from a `.zip` / `.qtaddon` archive
that has `addon.json` at its root or in a single top folder. Archives
with paths outside the package or with symbolic links are refused.
Before installing, qtedit warns that an add-on runs with the user's
permissions. Komodo's online package catalogue no longer exists, so
there is nothing to browse or update from.

## Converting a Komodo add-on

The Komodo add-ons in the repository (`src/modules/*`, each with an
`install.rdf`) are the material for conversion. Typical steps:

1. **Manifest.** Copy `install.rdf`'s `em:id`, `em:name`, `em:version`,
   `em:description` and `em:creator` into `addon.json`.
2. **Startup.** Port the code `bootstrap.js` runs in `loadIntoWindow` into
   `activate`. Per-window DOM work becomes `addon.each_window`.
3. **Registrations.** Replace `ko/commands`, `ko/keybindings`,
   `ko/menu` and `ko/button` calls with the `addon` methods above.
   Replace XUL overlays with `register_menu` and `register_widget` (the
   panel rebuilt in Qt), and Preferences overlays with
   `register_pref_overlay`.
4. **Editor access.** Replace `ko.views.manager.currentView.scimoz` calls
   with calls on the editor, which is a ScintillaEdit with the same
   method names in camelCase.
5. **Prefs.** Keep the add-on's pref names, read and written through
   `addon.prefs`.
6. **Components.** Python XPCOM components (`components/*.py`) usually
   carry over as plain modules of the package.
