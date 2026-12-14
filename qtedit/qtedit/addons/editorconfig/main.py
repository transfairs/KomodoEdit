"""EditorConfig, src/modules/editorconfig (content/editorconfig.js and
components/koEditorConfig.py) for qtedit.

When a file's view first becomes current, the .editorconfig files above
it are read (editorconfig_core, EditorConfig Python Core 0.12) and their
properties set on the file's prefs, as Current File Settings would:

    indent_style             useTabs
    indent_size              indentWidth (not when "tab")
    tab_width                tabWidth
    end_of_line              endOfLine (LF, CRLF, CR)
    charset                  encodingDefault
    trim_trailing_whitespace cleanLineEnds
    insert_final_newline     ensureFinalEOL
    max_line_length          editAutoWrapColumn (the edge line)

Any other property is taken as a Komodo pref name. As in Komodo, changes
to a .editorconfig apply when the file is opened again.
"""
import logging
import os

from . import editorconfig_core
from .editorconfig_core import exceptions

log = logging.getLogger("editorconfig")

PROCESSED = "_editorconfig_processed"

NAMES = {
    "tab_width": "tabWidth",
    "charset": "encodingDefault",
    "trim_trailing_whitespace": "cleanLineEnds",
    "insert_final_newline": "ensureFinalEOL",
    "max_line_length": "editAutoWrapColumn",
}
EOL_MODES = {"CRLF": 0, "CR": 1, "LF": 2}  # Scintilla's EOLMode values


def activate(addon):
    addon.on("current_view_changed", view_changed)


def get_properties(filename, interpret=True):
    """koEditorConfig.get_properties: {pref name: value} for a file, or
    {} when there is nothing to apply or a .editorconfig can't be read."""
    try:
        options = editorconfig_core.get_properties(filename)
    except exceptions.ParsingError:
        log.warning("Error parsing an .editorconfig file")
        return {}
    except exceptions.PathError:
        log.error("Invalid filename specified")
        return {}
    except exceptions.EditorConfigError:
        log.error("An unknown EditorConfig error occurred")
        return {}
    if not interpret:
        return dict(options)
    items = {}
    for key, value in options.items():
        if value.isdigit():
            value = int(value)
        elif value in ("true", "false"):
            value = value == "true"
        if key == "indent_style":
            items["useTabs"] = value == "tab"
        elif key == "indent_size":
            if value != "tab":
                items["indentWidth"] = value
        elif key == "end_of_line":
            if isinstance(value, str) and value.upper() in EOL_MODES:
                items["endOfLine"] = value.upper()
        elif key == "max_line_length":
            # Not quite the same: it sets the guide line ("off" leaves it).
            if isinstance(value, int):
                items["editAutoWrapColumn"] = value
        else:
            items[NAMES.get(key, key)] = value
    return items


def apply(editor):
    """Set a view's .editorconfig properties on its file's prefs, once."""
    path = getattr(editor, "filepath", None)
    if not path or getattr(editor, PROCESSED, False) or not hasattr(editor, "prefs"):
        return False
    setattr(editor, PROCESSED, True)
    if "://" in path:
        return False  # remote files have no .editorconfig to look for
    items = get_properties(os.path.abspath(path))
    if not items:
        return False
    log.debug("Setting editorconfig: %r", items)
    prefs = editor.prefs
    for name, value in items.items():
        if isinstance(value, (str, bool, int)):
            prefs.set(name, value)
        else:
            log.warning("Invalid pref type for: %s", name)
    if "endOfLine" in items:
        # koDocument takes a file's own endOfLine when it loads the
        # file; the view is loaded already, so new lines get it now.
        editor.setEOLMode(EOL_MODES[items["endOfLine"]])
    return True


def view_changed(window, editor):
    if editor is not None:
        apply(editor)
