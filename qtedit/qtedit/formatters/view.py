"""ko.formatters (formatters.js): formatting a view, the Format menus and
the format-on-save step.

- cmd_format formats the selection when it spans lines (or is a whole
  line), else the document, with the language's default configuration;
  cmd_formatSubLanguageBlock formats the block of the sub-language at
  the caret in a multi-language document (CSS or JavaScript in HTML,
  PHP, ...);
- the Format menus (Code > Format, the editor context menu's Format and
  the side toolbar's "Format Current File/Selection" button) list the
  configurations by region: "On File Save using" checkboxes, the
  selection, the sub-language block (highlighted while the mouse is
  over its items) and the document, each with a submenu for the other
  languages' configurations;
- the format-on-save choices are the file's "format-on-save-<language>"
  pref (configuration id -> on), from the project or global prefs until
  the file has its own ("Use global formatting preference" goes back to
  those, "Apply these settings to all <language> files" moves the
  file's choice up).

After formatting the caret goes back where it was: in a selection the
selection covers the result, in a block it stays in the block, in a
document it goes to the line where the text around it is found again
(up to formatter_context_scan_max_lines lines away), else to the end of
the old line number.
"""
import copy
import logging
import math
import re

from qtedit.formatters import service
from qtedit.formatters.defaults import SCAN_MAX_LINES_PREF
from qtedit.formatters.service import (FORMAT_BLOCK, FORMAT_SELECTION, FORMAT_TEXT, FormatterCancelled,
                                       FormatterContext, FormatterError)

log = logging.getLogger(__name__)

COMMAND = "cmd_format"
COMMAND_BLOCK = "cmd_formatSubLanguageBlock"
DESCRIPTIONS = {COMMAND: "Editor: Format Code or Text",
                COMMAND_BLOCK: "Editor: Format the Current Sub-Language Block"}
CATEGORY = "formatting"
MENU_LABEL = "Format"
CODE_MENU_ID = "popup_sourcecode_formatters_menu"
CODE_MENU_ANCHOR = "codeConvert_menu"  # insertafter
CONTEXT_MENU_ID = "editor_contextmenu_formatters_menu"
BUTTON_ID = "dynamic-button-format-current-file-selection"
BUTTON_LABEL = "Format Current File/Selection"

# formatters.properties
PREFIXES = {
    "document": "Document using {0}",
    "sublang": "{0} block using {1}",
    "selection": "Selection using {0}",
    "auto": "On File Save using {0}",
}
RECTANGULAR_NOT_SUPPORTED = "Formatting rectangular selections not supported"
RECTANGULAR_WARNING = "Formatting of a rectangular selection isn't supported"
USE_FROM_PARENT = "Use global formatting preference"
USE_ON_ALL = "Apply these settings to all {0} files"
NO_FORMATTER = "No formatter configured for language: {0}"
UNKNOWN_FORMATTER = "No formatter exists with the name: '{0}', from preference '{1}'"
ON_SAVE_PREF = "format-on-save-{0}"

# koILintResult.DECORATOR_TAG_MATCH_HIGHLIGHT
HIGHLIGHT_INDICATOR = 29
SC_SEL_STREAM, SC_SEL_RECTANGLE, SC_SEL_LINES, SC_SEL_THIN = 0, 1, 2, 3
_EOLS = {0: "\r\n", 1: "\r", 2: "\n"}
_EOL_RE = re.compile(r"\r\n|\n|\r")


def _byte_len(text):
    return len(text.encode("utf-8"))


def _is_editor(editor):
    from qtedit.editor import CodeEditor
    return isinstance(editor, CodeEditor)


def is_formatting_enabled(editor):
    """_is_formatting_enabled: an editor view without a rectangular
    selection."""
    if editor is None or not _is_editor(editor):
        return False
    return editor.selectionMode() not in (SC_SEL_RECTANGLE, SC_SEL_THIN)


def notify(window, message, priority="warning"):
    notifier = getattr(window, "notifier", None) if window is not None else None
    if notifier is not None:
        notifier.send(message, CATEGORY, priority=priority)
    else:
        log.warning("%s", message)


def check_formatting_enabled(window, editor):
    """_check_formatting_enabled."""
    if is_formatting_enabled(editor):
        return True
    if editor is not None and _is_editor(editor):
        notify(window, RECTANGULAR_WARNING)
    return False


# Languages by position ----------------------------------------------------------------


def language_segments(editor):
    """[(start, end, language)] in bytes: where the UDL family (and so the
    sub-language) changes, or None outside a multi-language buffer."""
    from qtedit import indentation
    from qtedit.udl import styles as udl_styles
    if getattr(editor, "_udl_interpreter", None) is None:
        return None
    families = indentation.language_rules(editor.language_name() or "").get("udl_families")
    starts, styles = editor._udl_runs
    if not families or not starts:
        return None
    length = editor.length()
    segments = []
    for start, style in zip(starts, styles):
        family = udl_styles.family(style) or "M"
        language = families.get(family, family)
        if segments and segments[-1][2] == language:
            continue
        if segments:
            segments[-1][1] = start
        segments.append([start, length, language])
    if segments:
        segments[0][0] = 0
    return [tuple(s) for s in segments if s[1] > s[0]]


def _segment_index(segments, pos):
    for index, (start, end, _language) in enumerate(segments):
        if start <= pos < end:
            return index
    return len(segments) - 1


def transition_points(editor, start, end):
    """koDocument.getLanguageTransitionPoints: the start of the block at
    `start` and the end of each block up to the one at `end`; [0, length]
    for a buffer in one language."""
    segments = language_segments(editor)
    if not segments:
        return [0, editor.length()]
    first = _segment_index(segments, start)
    last = max(first, _segment_index(segments, end if end <= start else end - 1))
    return [segments[first][0]] + [segments[i][1] for i in range(first, last + 1)]


def block_at(editor, pos):
    """(start, end) of the sub-language block at `pos`: the block of the
    language sub_language() gives there (at a block's first character
    after another, the one before counts, as for the caret)."""
    segments = language_segments(editor)
    if not segments:
        return 0, editor.length()
    index = _segment_index(segments, pos)
    language = editor.sub_language(pos)
    if segments[index][2] != language and index > 0 and segments[index - 1][2] == language \
            and segments[index][0] == pos:
        index -= 1
    return segments[index][0], segments[index][1]


# Contexts ---------------------------------------------------------------------------


def _project_file(window):
    project = window.current_project() if window is not None and hasattr(window, "current_project") else None
    return getattr(project, "path", None) if project is not None else None


def _whole_text(editor):
    return editor.textRange(0, editor.length())


def context_from_editor(editor, window=None):
    """createFormatterContextFromView: the selection when it spans lines
    or is a whole line, else the document."""
    context = FormatterContext(lang=editor.language_name(), prefs=editor.prefs,
                               encoding=getattr(editor, "encoding", None) or None,
                               path=getattr(editor, "filepath", None) or None,
                               project_file=_project_file(window), parent=window)
    selection = False
    if not editor.selectionEmpty():
        anchor, current = sorted((editor.anchor(), editor.currentPos()))
        start_line = editor.lineFromPosition(anchor)
        end_line = editor.lineFromPosition(current)
        selection = end_line > start_line or (anchor == editor.positionFromLine(start_line)
                                              and current == editor.lineEndPosition(start_line))
    if selection:
        context.type = FORMAT_SELECTION
        context.text = editor.getSelText()
    else:
        context.type = FORMAT_TEXT
        context.text = _whole_text(editor)
    return context


# Formatting -------------------------------------------------------------------------


def prepared_text(editor, text):
    """views-buffer insertText's normalization: the view's EOLs, leading
    whitespace in tabs or spaces as the file wants."""
    eol = _EOLS.get(editor.eOLMode(), "\n")
    prefs = editor.prefs
    use_tabs = bool(prefs.get("useTabs", False))
    try:
        tab_width = int(prefs.get("tabWidth", 8) or 0)
    except (TypeError, ValueError):
        tab_width = 8
    lines = _EOL_RE.split(text)
    if tab_width > 0:
        spaces = " " * tab_width
        for i, line in enumerate(lines):
            m = re.match(r"(\s+)(.*)$", line, re.S)
            if m:
                whitespace = m.group(1).replace(spaces, "\t") if use_tabs else m.group(1).replace("\t", spaces)
                lines[i] = whitespace + m.group(2)
    return eol.join(lines)


def insert_text(editor, text):
    """views-buffer insertText: the prepared text over the selection."""
    editor.replaceSel(prepared_text(editor, text))


def _strip_one_eol(text):
    if text.endswith("\r\n"):
        return text[:-2]
    return text[:-1]


def _dedent(text, first, rest):
    """The selection's indentation off its lines (added back after the
    formatting), so a formatter that keeps indentation (reindent.py)
    doesn't indent it twice."""
    parts = re.split(r"(\r\n|\n|\r)", text)
    for i in range(0, len(parts), 2):
        prefix = first if i == 0 else rest
        line = parts[i]
        if prefix and line.startswith(prefix):
            parts[i] = line[len(prefix):]
        elif prefix and not line.strip():
            parts[i] = ""
    return "".join(parts)


def _scan_max_lines(prefs):
    try:
        return max(int(prefs.get(SCAN_MAX_LINES_PREF, 50)), 0)
    except (TypeError, ValueError):
        return 50


def _whitespace_relaxed(text):
    """The text as a regex that takes any whitespace (or none) between its
    characters: formatting changes whitespace only."""
    return r"\s*".join(re.escape(c) for c in text if not c.isspace())


def _without_whitespace(text):
    return re.sub(r"\s+", "", text)


def _set_cursor(editor, pos):
    editor.setSel(pos, pos)


def _line_text(editor, line):
    return editor.textRange(editor.positionFromLine(line), editor.lineEndPosition(line))


def find_caret(editor, original_line, caret_text, caret_col, max_lines):
    """The document branch of _formatViewWithFormatterAndContext: look for
    the caret's old line, then for smaller and smaller pieces of it
    around the caret, in the lines nearest to the old line number.
    caret_col is in characters. Returns the new position or None."""
    line_count = editor.lineCount()
    max_lines = min(max(min(original_line, line_count), line_count - original_line), max_lines)
    ltrimmed = caret_text.lstrip()
    col = max(0, caret_col - (len(caret_text) - len(ltrimmed)))
    base = caret_text.strip()
    col = min(col, len(base))
    after_caret = base[col:]
    line_start = min(original_line, line_count - 1)
    for x in range(1, 6):
        if math.ceil(len(caret_text) / x) < 2:
            break
        start = col - col // x
        before = base[start:col]
        after = after_caret[:math.ceil(len(after_caret) / x)]
        search = (before + after).strip()
        if not search:
            continue
        # The search trimmed as a whole; the caret stays between the parts.
        # Whitespace typed before the caret stays before it, otherwise the
        # caret sticks to the character before it.
        gap_before = before[-1:].isspace()
        before, after = _whitespace_relaxed(before), _whitespace_relaxed(after)
        if before and gap_before:
            pattern = re.compile(before + r"\s*()" + after)
        elif before and after:
            pattern = re.compile(before + r"()\s*" + after)
        else:
            pattern = re.compile(before + "()" + after)
        whole = _without_whitespace(search)
        iterations, upward = 0, True
        while iterations < max_lines:
            line_no = line_start - iterations if upward else line_start + iterations
            if upward:
                upward = False
            else:
                upward = True
                iterations += 1
            if line_no < 0 or line_no >= line_count:
                continue
            line = _line_text(editor, line_no)
            if not line:
                continue
            m = pattern.search(line)
            # The first try only takes the whole line.
            if m and (x != 1 or _without_whitespace(line) == whole):
                return editor.positionFromLine(line_no) + _byte_len(line[:m.start(1)])
    return None


def format_with_context(editor, formatter, context, window=None):
    """_formatViewWithFormatterAndContext: format and put the result in
    place of the context's text. Returns whether the text was formatted."""
    per_line = first_line = preceding = ""
    pretext = context.text
    current, anchor = editor.currentPos(), editor.anchor()
    if context.type in (FORMAT_SELECTION, FORMAT_BLOCK):
        # Remember the preceding indentation (of the first line with text).
        m = re.match(r"\s+", pretext)
        if m:
            per_line = _EOL_RE.split(m.group(0))[-1]
        first_line = per_line
        if context.type == FORMAT_SELECTION:
            sel_pos = min(current, anchor)
            start_line_pos = editor.positionFromLine(editor.lineFromPosition(sel_pos))
            if start_line_pos < sel_pos:
                before = editor.textRange(start_line_pos, sel_pos)
                if not before.strip():
                    # The selection starts in the line's indentation: that
                    # part stays, the other lines get it too.
                    preceding = before
                    per_line = before + per_line
        context.text = _dedent(pretext, first_line, per_line)

    original_line = editor.lineFromPosition(current)
    line_pos = editor.positionFromLine(original_line)
    caret_text = _line_text(editor, original_line)
    caret_col = len(editor.textRange(line_pos, current))
    original_line_count = editor.lineCount()
    original_first_visible = editor.firstVisibleLine()
    original_length = editor.length()

    try:
        formatter.format(context)
    except FormatterCancelled:
        return False
    except FormatterError as exc:
        notify(window, str(exc), "error")
        return False
    except Exception as exc:  # a formatter's own failure
        log.exception("Formatting failed")
        notify(window, f"Formatting failed: {exc}", "error")
        return False
    text = context.text

    if context.type in (FORMAT_SELECTION, FORMAT_BLOCK):
        if per_line:
            lines = _EOL_RE.split(text)
            for i, line in enumerate(lines):
                if line:  # only lines that have some text
                    lines[i] = (first_line if i == 0 and preceding else per_line) + line
            text = "\n".join(lines)
        # The last line's EOL state does not change.
        if pretext and text:
            if pretext[-1] not in "\r\n" and text[-1] in "\r\n":
                text = _strip_one_eol(text)
            elif pretext[-1] in "\r\n" and text[-1] not in "\r\n":
                text += "\n"
        if context.type == FORMAT_BLOCK:
            editor.setSelectionMode(SC_SEL_STREAM)
            editor.setSel(context.pos_start, context.pos_end)
        old_text = pretext
    else:
        old_text = _whole_text(editor)
    text = prepared_text(editor, text)
    if text == old_text:
        editor.setSel(anchor, current)
        return True  # nothing to change: the buffer stays untouched
    if context.type == FORMAT_TEXT:
        editor.selectAll()
    editor.beginUndoAction()
    try:
        editor.replaceSel(text)
    finally:
        editor.endUndoAction()

    # Restore the line and possibly the position as best as possible.
    line_difference = editor.lineCount() - original_line_count
    if context.type == FORMAT_SELECTION:
        # The selection covers the formatted text.
        if current <= anchor:
            editor.setCurrentPos(current)
        else:
            editor.setAnchor(anchor)
    elif context.type == FORMAT_BLOCK:
        offset = editor.length() - original_length
        new_end = context.pos_end + offset

        def moved(pos):
            if pos < context.pos_start:
                return pos
            if pos > context.pos_end:
                return pos + offset
            return min(pos, new_end)
        editor.setSel(moved(anchor), moved(current))
    else:
        new_pos = None
        if current != 0 and current != original_length and caret_text.strip():
            new_pos = find_caret(editor, original_line, caret_text, caret_col, _scan_max_lines(editor.prefs))
        if new_pos is None:
            # Just the same line number, which may or may not be the same
            # line after the replacement.
            new_line = min(max(0, original_line + line_difference), editor.lineCount() - 1)
            new_pos = editor.lineEndPosition(new_line)
        _set_cursor(editor, new_pos)

    # The view stays where it was, unless the caret is out of it.
    editor.setFirstVisibleLine(original_first_visible)
    editor.scrollCaret()
    return True


def format_view(editor, window=None, format_type=FORMAT_TEXT):
    """formatView: with the language's default configuration."""
    if editor is None or not _is_editor(editor):
        return False
    context = context_from_editor(editor, window)
    if format_type == FORMAT_SELECTION and not editor.selectionEmpty():
        context.type = FORMAT_SELECTION
        context.text = editor.getSelText()
    elif format_type == FORMAT_BLOCK:
        language = editor.language_name()
        sublang = editor.sub_language()
        if sublang and sublang != language and sublang != "XML":
            start, end = block_at(editor, editor.currentPos())
            context.type = FORMAT_BLOCK
            context.lang = sublang
            context.text = editor.textRange(start, end)
            context.pos_start, context.pos_end = start, end
    formatter = service.formatter_for_context(context)
    if formatter is None:
        notify(window, NO_FORMATTER.format(context.lang))
        return False
    return format_with_context(editor, formatter, context, window)


def format_sub_language_block(editor, window=None):
    return format_view(editor, window, FORMAT_BLOCK)


def format_view_using_config(editor, config, format_type="document", pos_start=0, pos_end=0, window=None):
    """formatViewUsingConfig: format_type "document", "selection" or
    "sublang" (the block from pos_start to pos_end)."""
    formatter = config.formatter
    if formatter is None:
        notify(window, UNKNOWN_FORMATTER.format(config.formatter_name, config.name), "error")
        return False
    context = context_from_editor(editor, window)
    if format_type == "selection":
        if context.type != FORMAT_SELECTION and not editor.selectionEmpty():
            context.type = FORMAT_SELECTION
            context.text = editor.getSelText()
    elif format_type == "sublang":
        context.type = FORMAT_BLOCK
        context.text = editor.textRange(pos_start, pos_end)
        context.pos_start, context.pos_end = pos_start, pos_end
    else:
        context.type = FORMAT_TEXT
        context.text = _whole_text(editor)
    context.formatter_prefs = copy.deepcopy(config.data)
    return format_with_context(editor, formatter, context, window)


def format_view_using_config_id(editor, config_id, format_type="document", pos_start=0, pos_end=0,
                                window=None):
    """formatViewUsingConfigUuid."""
    if editor is None:
        return False
    config = service.configuration_with_id(editor.prefs, config_id)
    if config is None:
        return False
    return format_view_using_config(editor, config, format_type, pos_start, pos_end, window)


def format_view_using_config_name(editor, name, window=None):
    """formatViewUsingConfigName."""
    if editor is None:
        return False
    for config in service.all_configurations(editor.prefs):
        if config.name == name:
            return format_view_using_config(editor, config, window=window)
    return False


# Format on save ---------------------------------------------------------------------


def on_save_pref(language):
    return ON_SAVE_PREF.format(language)


def on_save_choices(prefs, language):
    value = prefs.get(on_save_pref(language))
    return value if isinstance(value, dict) else {}


def set_on_save(prefs, language, config_id, on):
    """The checkbox: the file gets its own copy of the choices first."""
    name = on_save_pref(language)
    choices = dict(on_save_choices(prefs, language))
    choices[config_id] = bool(on)
    prefs.set(name, choices)


def use_from_parent(prefs, language):
    prefs.delete(on_save_pref(language))


def use_on_all(prefs, language):
    """The file's choices for every file of the language (in the
    project's prefs, or the global ones)."""
    name = on_save_pref(language)
    if not prefs.has_local(name):
        return
    parent = prefs.parent_prefs
    if parent is not None:
        parent.set(name, dict(on_save_choices(prefs, language)))
    prefs.delete(name)


def format_on_save(editor, window=None):
    """The file_saving handler: the configurations chosen for the file's
    language, each on the whole document."""
    if editor is None or not _is_editor(editor):
        return False
    language = editor.language_name()
    formatted = False
    for config_id, on in list(on_save_choices(editor.prefs, language).items()):
        if on:
            formatted = format_view_using_config_id(editor, config_id, "document", window=window) or formatted
    return formatted


# Highlighting -----------------------------------------------------------------------


class _Highlight:
    count = 0


def highlight_region(editor, pos_start, pos_end):
    """highlightRegion."""
    _Highlight.count += 1
    if editor is None:
        return
    editor.setIndicatorCurrent(HIGHLIGHT_INDICATOR)
    editor.indicatorFillRange(pos_start, pos_end - pos_start)


def unhighlight_region(editor):
    """unhighlightRegion: unless the region got highlighted again since."""
    _Highlight.count -= 1
    if _Highlight.count > 0 or editor is None:
        return
    editor.setIndicatorCurrent(HIGHLIGHT_INDICATOR)
    editor.indicatorClearRange(0, editor.length())


# Menus ------------------------------------------------------------------------------


def _label(region, name, sublang=None):
    if region == "other":
        return name
    if region == "sublang":
        return PREFIXES[region].format(sublang, name)
    return PREFIXES[region].format(name)


def _config_items(editor, window, configs, region, lang, sublang, pos_start, pos_end, highlight,
                  parent_region=None):
    """_createMenuitems."""
    prefs = editor.prefs
    items = []
    on_save = parent_region == "auto" or region == "auto"
    choices = on_save_choices(prefs, lang)
    for config in configs:
        formatter = config.formatter
        if formatter is None:
            log.warning("No formatter exists with the name: '%s', from preference '%s'",
                        config.formatter_name, config.name)
            continue
        item = {"label": _label(region, config.name, sublang),
                "tooltip": f"{formatter.pretty_name} ({config.lang})"}
        if on_save:
            checked = bool(choices.get(config.id, False))
            item["checked"] = checked
            item["command"] = lambda c=config, on=not checked: set_on_save(prefs, lang, c.id, on)
        else:
            # The other configurations format the region of their menu.
            item["command"] = lambda c=config, r=parent_region or region: format_view_using_config(
                editor, c, r, pos_start, pos_end, window)
        if highlight:
            item["hovered"] = lambda: highlight_region(editor, pos_start, pos_end)
            item["unhovered"] = lambda: unhighlight_region(editor)
        items.append(item)
    if parent_region == "auto":
        own = prefs.has_local(on_save_pref(lang))
        items.append(None)
        items.append({"label": USE_FROM_PARENT, "checked": not own,
                      "command": lambda: use_from_parent(prefs, lang)})
        if own:
            items.append({"label": USE_ON_ALL.format(lang), "command": lambda: use_on_all(prefs, lang)})
    return items


def _selection_range(editor):
    if editor.selectionMode() == SC_SEL_LINES:
        start = editor.positionFromLine(editor.lineFromPosition(editor.selectionStart()))
        end = editor.lineEndPosition(editor.lineFromPosition(editor.selectionEnd()))
        return start, end
    return editor.selectionStart(), editor.selectionEnd()


def menu_items(editor, window=None):
    """_createFormatterMenusForCurrentView: the Format menu's items (dicts
    as toolbar.DynamicButton's menuitems, None for a separator)."""
    if editor is None or not _is_editor(editor):
        return []
    if not is_formatting_enabled(editor):
        return [{"label": RECTANGULAR_NOT_SUPPORTED, "enabled": False}]
    prefs = editor.prefs
    lang = editor.language_name()
    length = editor.length()
    all_configs = service.all_configurations(prefs)
    lang_configs = [c for c in all_configs if c.lang == lang]
    regions = [("auto", lang_configs, 0, length)]
    pos_start, pos_end = _selection_range(editor)
    sublang = editor.sub_language(pos_start)
    if pos_start != pos_end:
        # With several languages in the selection only the document's
        # language's configurations, else the selection's language's.
        points = transition_points(editor, pos_start, pos_end)
        if len(points) > 2:
            selection_configs = lang_configs
        else:
            selection_configs = [c for c in all_configs if c.lang == sublang]
        regions.append(("selection", selection_configs, pos_start, pos_end))
    if sublang and sublang != lang and sublang != "XML":
        start, end = block_at(editor, pos_start)
        regions.append(("sublang", [c for c in all_configs if c.lang == sublang], start, end))
    regions.append(("document", lang_configs, 0, length))

    _Highlight.count = 0
    items = []
    for index, (region, configs, start, end) in enumerate(regions):
        highlight = region == "sublang"
        if index > 0 and all_configs:
            items.append(None)
        items.extend(_config_items(editor, window, configs, region, lang, sublang, start, end, highlight))
        others = [c for c in all_configs if c not in configs]
        if others or region == "auto":
            if region == "sublang":
                label = PREFIXES[region].format(sublang, "")
            else:
                label = PREFIXES[region].format("")
            submenu = {"label": label.rstrip(),
                       "items": _config_items(editor, window, others, "other", lang, sublang, start, end,
                                              False, region)}
            if highlight:
                submenu["shown"] = lambda s=start, e=end: highlight_region(editor, s, e)
                submenu["hidden"] = lambda: unhighlight_region(editor)
            items.append(submenu)
    return items


def fill_menu(menu, items):
    """A QMenu (Code > Format, the context menu's Format) with the items."""
    from qtedit.menus import reset_hover, track_hover
    reset_hover(menu)
    for item in items:
        if item is None:
            menu.addSeparator()
            continue
        if "items" in item:
            sub = menu.addMenu(item["label"].replace("&", "&&"))
            fill_menu(sub, item["items"])
            if item.get("shown") is not None:
                sub.aboutToShow.connect(item["shown"])
            if item.get("hidden") is not None:
                sub.aboutToHide.connect(item["hidden"])
            continue
        action = menu.addAction(item["label"].replace("&", "&&"))
        if item.get("tooltip"):
            action.setToolTip(item["tooltip"])
            menu.setToolTipsVisible(True)
        action.setEnabled(bool(item.get("enabled", True)))
        if "checked" in item:
            action.setCheckable(True)
            action.setChecked(bool(item["checked"]))
        if item.get("hovered") is not None or item.get("unhovered") is not None:
            track_hover(menu, action, item.get("hovered"), item.get("unhovered"))
        command = item.get("command")
        if command is not None:
            action.triggered.connect(lambda _checked=False, c=command: c())
    return menu


def menu_node(menu_id):
    """The Format submenu as a menus.json node (filled when shown)."""
    return {"type": "menu", "id": menu_id, "label": MENU_LABEL, "accesskey": "", "children": []}


def insert_menu(nodes):
    """menus.json's menubar nodes with Code > Format after Convert
    Selected Text (formatters-overlay.xul's insertafter)."""
    def walk(children):
        result = []
        for child in children:
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
            if child.get("id") == CODE_MENU_ANCHOR:
                result.append(menu_node(CODE_MENU_ID))
        return result
    return walk(nodes)


# The side toolbar's button -------------------------------------------------------


def button_menuitems(window):
    return menu_items(window._editor(), window)


def button_enabled(window):
    return is_formatting_enabled(window._editor())


def register_button():
    """formatters.js dynBtn.register("Format Current File/Selection")."""
    from qtedit import toolbar
    toolbar.register_dynamic(toolbar.DynamicButton(
        BUTTON_ID, BUTTON_LABEL, BUTTON_LABEL, icon="paragraph-left3", menuitems=button_menuitems,
        is_enabled=button_enabled, group="linters", group_ordinal=100, ordinal=200,
        menuitems_initialize=button_menuitems))


_registered = False


def ensure_registered():
    """The command descriptions and the Formatters preferences page,
    once."""
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings
    from qtedit.formatters import prefs_ui
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)
    prefs_ui.register_panel()
