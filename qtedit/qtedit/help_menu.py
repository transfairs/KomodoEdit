"""The Help menu's web pages (controller.js, ko.browse, ko.help) and
List Key Bindings (Manager.makeCurrentKeyBindingTable)."""
import html
import os
import shlex
import tempfile

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices

from qtedit import keybindings

# koAppInfoEx webHelpURL, per app (ko.browse.webHelp).
WEB_HELP = {
    "Perl": "http://docs.activestate.com/activeperl/",
    "Python": "http://docs.activestate.com/activepython/",
    "Python3": "http://docs.activestate.com/activepython/3.2/",
    "PHP": "http://www.php.net/docs.php",
    "Ruby": "http://www.ruby-doc.org/",
    "Tcl": "http://docs.activestate.com/activetcl/",
}

# ko.browse tag2uri.
TAGS = {
    "mailLists": "https://code.activestate.com/lists/komodo-discuss/",
    "community": "http://community.komodoide.com/",
    "bugs": "https://github.com/Komodo/KomodoEdit/issues",
    "contactus": "https://www.activestate.com/company/contact-us",
}


def mailing_list(topic):
    """ko.browse.aspnMailingList."""
    return "http://code.activestate.com/lists/#" + topic


# Command id -> URL of the Help menu's plain web pages.
URLS = {
    "cmd_helpPerlRef_Web": WEB_HELP["Perl"],
    "cmd_helpPerlMailingLists": mailing_list("Perl"),
    "cmd_helpPythonRef_Web": WEB_HELP["Python"],
    "cmd_helpPythonMailingLists": mailing_list("Python"),
    "cmd_helpPython3Ref_Web": WEB_HELP["Python3"],
    "cmd_helpPHPRef_Web": WEB_HELP["PHP"],
    "cmd_helpPHPMailingLists": mailing_list("PHP"),
    "cmd_helpRubyRef_Web": WEB_HELP["Ruby"],
    "cmd_helpRubyMailingLists": mailing_list("Ruby"),
    "cmd_helpTclRef_Web": WEB_HELP["Tcl"],
    "cmd_helpTclMailingLists": mailing_list("Tcl"),
    "cmd_helpXSLTRef_Web": "http://developer.mozilla.org/en/docs/XSLT",
    "cmd_helpXSLTMailingLists": "http://www.biglist.com/lists/xsl-list/archives/",
    "cmd_helpCommunity": TAGS["community"],
    "cmd_helpViewBugs": TAGS["bugs"],
    "menu_tryKomodoIDE": "http://komodoide.com/download/",
}


def language_help_command(language, prefs, platform=None):
    """ko.help.language: (command, name) for looking the word at the
    caret up: the <language>HelpCommand pref, else the language's
    searchURL (a bare site through Google), else DefaultHelpCommand."""
    import sys
    from urllib.parse import quote

    from qtedit import editor_commands
    command = None
    if language:
        command = prefs.get(f"{language}HelpCommand", None) or None
        if command is None:
            url = editor_commands.search_url(language)
            if url:
                if "?" not in url:
                    url = "http://www.google.com/search?q=" + quote("site:" + url, safe="~()*!.'") + "+%W"
                command = ("open " if (platform or sys.platform) == "darwin" else "%(browser) ") + url
    if command:
        return command, f"{language} Help"
    return prefs.get("DefaultHelpCommand", "%(browser) http://www.google.com/search?q=%W"), "Help"


def open_url(url, prefs=None):
    """ko.browse.openUrlInDefaultBrowser: the browser pref's program if
    one is set, else the desktop's default browser. False if neither
    could be started."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    browser = prefs.get("browser", "") or ""
    if browser:
        args = shlex.split(browser)
        return bool(args) and QProcess.startDetached(args[0], args[1:] + [url])[0]
    return QDesktopServices.openUrl(QUrl(url))


def help_url(prefs=None):
    """ko.help.open() without a topic: the doc_site pref."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    return prefs.get("doc_site", "http://docs.activestate.com/komodo")


def open_help(topic=None, path="manual/", prefs=None):
    """ko.help.open(page): a URL as is, else openHelp's
    <doc_site>/<major version>/manual/<topic>."""
    if topic and topic.lower().startswith("http"):
        return open_url(topic, prefs)
    url = help_url(prefs)
    if topic:
        url += f"/12/{path}{topic}"
    return open_url(url, prefs)


_CSS = """
body { background: #FFFFFF; font-family: Verdana, Arial, Helvetica, sans-serif;
       font-weight: normal; font-size: 90%; }
td { font-family: Verdana, Arial, Helvetica, sans-serif; font-weight: normal;
     text-decoration: none; font-size: 90%; }
p { color: #000000; font-family: Verdana, Arial, Helvetica, sans-serif; font-weight: normal; }
h2 { color: #000000; font-family: Verdana, Arial, Helvetica, sans-serif; }
"""


def keybinding_table(name, bindings):
    """makeCurrentKeyBindingTable: per category (the desc before ': ')
    a table of commands and their key sequences, rows alternately
    shaded."""
    title = f"Komodo Keybindings [{html.escape(name)}]"
    parts = [f'<html><head><meta charset="utf-8"><title>{title}</title>'
             f'<style type="text/css" media="screen">{_CSS}</style></head>'
             f'<body><table width="100%"><h2>{title}</h2>']
    last_category = ""
    row = 0
    for desc, command in keybindings.command_items():
        keys = bindings.keys(command)
        if not keys:
            continue
        category, _sep, rest = desc.partition(": ")
        if not _sep:
            category, rest = "", desc
        if category != last_category:
            if last_category:
                parts.append("</table>")
            last_category = category
            parts.append(f'<h2>{html.escape(category)}</h2><table width="100%">')
            row = 0
        parts.append("<tr>" if row % 2 else '<tr bgcolor="#eeeeee">')
        row += 1
        cells = "".join(f"<tr><td><p>{html.escape(k)}</p></td></tr>" for k in keys)
        parts.append(f'<td width="50%"><p>{html.escape(rest)}</p></td>'
                     f'<td width="50%"><table>{cells}</table></td></tr>\n')
    parts.append("</table></body></html>")
    return "".join(parts)


def show_keybindings(prefs=None):
    """ko.browse.showKeybindings: the table in a temporary .html file,
    opened in the browser. Returns the file's path."""
    if prefs is None:
        from qtedit.prefs import get_global_prefs
        prefs = get_global_prefs()
    name = prefs.get(keybindings.PREF, "Default")
    fd, path = tempfile.mkstemp(suffix=".html", prefix="keybindings-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(keybinding_table(name, keybindings.current(prefs)))
    open_url(QUrl.fromLocalFile(path).toString(), prefs)
    return path
