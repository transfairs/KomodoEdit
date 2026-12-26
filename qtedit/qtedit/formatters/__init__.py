"""Komodo IDE's code formatters (chrome/komodo/content/formatters,
formatters/): cmd_format and cmd_formatSubLanguageBlock, the Format
menus (Code > Format, the editor context menu, the side toolbar's
"Format Current File/Selection" button), formatting on file save, the
Formatters preferences page and its Formatter Configuration dialog.

- defaults.py: the default configurations (prefs.p.xml);
- service.py: koFormatterService, the configurations, and the generic
  (command line), JS Beautify and CSS Beautify formatters;
- cssbeautify.py: cssbeautify.js in Python;
- view.py: ko.formatters, formatting a view and the menus;
- prefs_ui.py: the preferences page and the dialog;
- qtedit/support/reindent.py: Python Reindent's script, in Python 3.

Kept free of Qt imports so prefs.py can read the defaults.

Komodo bugs not copied:
- the Format menu's "Other" items of a block or selection formatted
  the document (they got "other" as their region);
- "Document using" formatted only the selection when one spanned lines;
- format on save formatted the current view, not the one being saved
  (Save All formatted one view over and over);
- the format on save choices could only be reset from the "Other"
  submenu, which was missing when every configuration was for the
  file's language;
- "Apply these settings to all files" went to the current project's
  prefs, not to the file's parent (the project it belongs to, or the
  global prefs);
- in a selection, the indentation was added back to every line without
  being taken off for the formatter first, so formatters that keep
  indentation (reindent.py) indented it twice;
- the selection's last EOL was only kept when it had indentation, and
  the lines were joined with LF whatever the file's EOLs;
- the caret went to the end of the line before the remembered one
  (ko/editor's lines count from 1), the search for it started at line
  formatter_context_scan_max_lines instead of the caret's line when
  that was further down, a caret in the indentation made it search for
  the end of the line, the text around the caret was only found where
  the old line had whitespace (so not after "x=1" became "x = 1"), its
  column ignored whitespace the formatter changed and it counted
  characters as bytes;
- the caret and anchor before a formatted block moved by the block's
  change in length;
- restoring the scroll position after formatting could leave the caret
  out of view;
- an unchanged result still replaced the text (marking the file
  modified and adding an undo step);
- "No formatter configured" named the document's language for a block
  of another language;
- a selection was taken as covering several languages whenever the
  document had more than one (getLanguageTransitionPoints' list always
  had more than two entries then), and Lines selections used an unset
  start position;
- the generic formatter was listed under "Other" for every language
  (it supports "*", the service looked for "all");
- %(ask) codes in a generic formatter's command line were left in it
  instead of being asked for;
- JS Beautify's "End-Expand" brace style was saved as "end expand",
  which js_beautify didn't know, and useTabs was ignored (it took
  indent_char, not indent_with_tabs);
- CSS Beautify ignored useTabs and its autosemicolon option had no
  place to be set (it was read from the JS Beautify options);
- editing a configuration on the Formatters page moved it last, which
  could change its language's default, and the Default column never
  marked a "*" configuration though cmd_format used it;
- an editor dialog's language could be saved as "-" (the label of an
  unset language menu);
- GoFmt was declared but missing from the list, with an executable
  ("%(go)fmt") Komodo couldn't interpolate;
- warnings and alerts about unknown formatters used undefined names.
"""
