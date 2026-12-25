"""ko/share (src/chrome/komodo/content/sdk/share.js): sharing tools and
the places that offer them.

A sharing tool registers a name, a label and share(content, meta,
parent), meta being {"title": ..., "language": ...}. The places are
those of share.js's sources: the editor's context menu ("Share .."),
the Share button in the side toolbar, the Track Changes panel, the diff
window's context menu and the log (Watch File) window's context menu.
Each shares the selection, or all of the text without one.

Komodo's own tools, kopy.io and Slack, needed services that are gone
(kopy.io) or ActiveState's Slack app; qtedit's Slack tool
(share_slack.py) uses the user's own token or webhook.
"""
from dataclasses import dataclass
from typing import Callable, Dict

from qtedit import notify

CATEGORY = "Share"
SHARE_BUTTON_ID = "dynamic-button-share"


@dataclass
class ShareModule:
    name: str
    label: str
    share: Callable  # share(content, meta, parent)


MODULES: Dict[str, ShareModule] = {}
_listeners = []


def register(name, label, share):
    """koShare.register: the tool, in every share menu."""
    MODULES[name] = ShareModule(name, label, share)
    _changed()


def unregister(name):
    if MODULES.pop(name, None) is not None:
        _changed()


def on_change(callback):
    _listeners.append(callback)


def _changed():
    for callback in list(_listeners):
        callback()


def share(name, content, meta=None, parent=None):
    """koShare.share."""
    MODULES[name].share(content, meta or {}, parent)


def editor_content(editor):
    """sources/editor.js getContent: the selection, else the whole text."""
    if editor.selectionEmpty():
        return editor.getText()
    return editor.getSelText()


def menu_items(content, meta, parent=None, message=None):
    """One menu item per tool: (label, callable). content() is read when
    the item is chosen; message(text) reports an empty buffer."""
    def run(name):
        text = content()
        if not text:
            if message is not None:
                message("Your file is empty")
            return
        share(name, text, meta() if callable(meta) else meta, parent)
    return [(module.label, lambda n=module.name: run(n)) for module in MODULES.values()]


def add_menu(menu, title, content, meta, parent=None, message=None):
    """The "Share .." submenu, or None without tools."""
    items = menu_items(content, meta, parent, message)
    if not items:
        return None
    submenu = menu.addMenu(title)
    for label, run in items:
        submenu.addAction(label, run)
    return submenu


def register_category():
    notify.register_category(CATEGORY, "Komodo Share")
