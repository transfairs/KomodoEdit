"""Komodo's dynamic buttons in #side-top-toolbar: the lintresults
module's "Syntax Checking Result", uilayout's "View in Browser" and
share/sources/editor.js's "Share" (share.py; the tool is Slack with the
user's own credentials, share_slack.py, since kopy.io is gone), and
Komodo IDE's "Format Current File/Selection" (formatters/view.py). As in
Komodo IDE, the syntax checking button is in the "linters" group.

The callables get the main window (toolbar.DynamicButton)."""

from qtedit import lint, preview, runinline, share, share_slack, toolbar
from qtedit.formatters import view as formatters

LINT_ID = "dynamic-button-syntax-checking-result"
PREVIEW_ID = "dynamic-button-view-in-browser"
MAX_LENGTH_PREF = "linter-popup-max-length"

_SEVERITY = {lint.SEV_ERROR: "ERROR", lint.SEV_WARNING: "WARNING"}


def severity_name(result):
    return _SEVERITY.get(result.severity, "INFO")


def _lint_buffer(window):
    from qtedit.editor import CodeEditor
    editor = window._editor()
    if not isinstance(editor, CodeEditor) or editor.lint is None:
        return None, None
    return editor, editor.lint


def lint_enabled(window):
    """lintresults.isEnabled: an editor with a lint buffer and
    editUseLinting on."""
    _editor, buffer = _lint_buffer(window)
    return buffer is not None and buffer.enabled()


def lint_state(window):
    """lintresults.update: (counter, state)."""
    _editor, buffer = _lint_buffer(window)
    if buffer is None:
        return 0, "ok"
    if buffer.error:
        return "?", "error"
    results = buffer.results
    if not results:
        return 0, "ok"
    errors, warnings = results.num_errors(), results.num_warnings()
    if errors > 0:
        return errors + warnings, "error"
    if warnings > 0:
        return errors + warnings, "warning"
    return 0, "ok"


def goto_result(editor, result):
    """editor.setCursor({line: lineStart, ch: columnStart})."""
    target = lint.position_at_char(editor, editor.positionFromLine(result.line_start - 1),
                                   result.column_start - 1)
    editor.ensureVisibleEnforcePolicy(result.line_start - 1)
    editor.gotoPos(target)
    from PySide6.QtWidgets import QWidget
    QWidget.setFocus(editor)


def _line_prefix(result):
    prefix = str(result.line_start)
    if result.line_end != result.line_start:
        prefix += f"-{result.line_end}"
    return prefix


def lint_menuitems(window, prefs=None):
    """lintresults.updateMenu: the commands, then the results."""
    items = [
        {"label": "Check Syntax Now", "command": "cmd_lintNow"},
        {"label": "Jump to Next Result", "command": "cmd_nextLintResult"},
        {"label": "Clear Results", "command": "cmd_lintClearResults"},
    ]
    editor, buffer = _lint_buffer(window)
    if buffer is None or not buffer.results:
        return items
    items.append(None)
    results = []
    for result in buffer.results:
        text = f"{_line_prefix(result)}:{result.description}"
        results.append({"label": text, "tooltip": text, "acceltext": severity_name(result),
                        "command": lambda e=editor, r=result: goto_result(e, r)})
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    max_length = int(prefs.get(MAX_LENGTH_PREF) or 10)
    if len(results) > max_length:
        results = results[:max_length] + [{"label": "...", "enabled": False}]
    return items + results


def check_for_new(window, editor):
    """lintresults.checkForNew: after a check, the most severe result on
    the cursor's line goes to the notification box."""
    if window._editor() is not editor or editor.lint is None:
        return None
    results = editor.lint.results
    if not results:
        return None
    line = editor.lineFromPosition(editor.currentPos()) + 1
    top = None
    for result in results:
        if result.line_start == line or result.line_end == line:
            if top is None or top.severity < result.severity:
                top = result
    if top is None:
        return None
    text = f"Ln: {_line_prefix(top)}, {top.description} ({severity_name(top)})"
    window.status_bar.showMessage(text, 5000)
    return text


def preview_menuitems(window, browsers=None):
    """uilayout.populatePreviewToolbarButton (Linux): the internal
    browser, then each browser on the PATH."""
    items = []
    for label, browser_type in preview.browser_items(browsers):
        tooltip = ("Preview using the internal Komodo browser previewer."
                   if browser_type == preview.KOMODO else label.rsplit("/", 1)[-1])
        items.append({"label": label, "tooltip": tooltip,
                      "command": lambda t=browser_type: window._browser_preview(t)})
    return items


def share_meta(window, editor):
    """sources/editor.js share(): the view's title and language."""
    title = window.tabs.tabText(window.tabs.indexOf(editor)) if editor is not None else ""
    language = editor.language_name() if editor is not None and hasattr(editor, "language_name") else "Text"
    return {"title": title, "language": language or "text"}


def share_menuitems(window):
    """The Share button's menu: one item per sharing tool, on the
    selection or the whole file."""
    editor = window._editor()
    if editor is None:
        return []
    items = share.menu_items(lambda: share.editor_content(editor), lambda: share_meta(window, editor), window,
                             message=lambda text: window.notifier.send(text, share.CATEGORY))
    return [{"label": label, "command": run} for label, run in items]


def share_enabled(window):
    return window._editor() is not None and bool(share.MODULES)


def register():
    """The buttons, for every window."""
    share.register_category()
    toolbar.ensure_add_button()  # Komodo IDE's
    share_slack.register()
    toolbar.register_dynamic(toolbar.DynamicButton(
        LINT_ID, "Syntax Checking Result", "Jump to next syntax checking result",
        icon="circle-code", command="cmd_nextLintResult", menuitems=lint_menuitems,
        is_enabled=lint_enabled, state=lint_state, group="linters", group_ordinal=100))
    # Komodo IDE's formatters: "Format Current File/Selection".
    formatters.register_button()
    toolbar.register_dynamic(toolbar.DynamicButton(
        PREVIEW_ID, "View in Browser", "View in Browser", icon="earth2",
        command="cmd_browserPreview", menuitems=preview_menuitems, group="preview",
        group_ordinal=200, ordinal=100))
    # Komodo IDE's runinline add-on.
    toolbar.register_dynamic(toolbar.DynamicButton(
        runinline.BUTTON_ID, runinline.LABEL, runinline.LABEL, icon="power2", command=runinline.COMMAND,
        is_enabled=lambda window: runinline.is_enabled(window._editor()), group="preview",
        group_ordinal=200, ordinal=300))
    toolbar.register_dynamic(toolbar.DynamicButton(
        share.SHARE_BUTTON_ID, "Share", "Share Current File ..", icon="share-alt",
        menuitems=share_menuitems, is_enabled=share_enabled, group_ordinal=900))
