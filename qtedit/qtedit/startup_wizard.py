"""Help > Run First Start Wizard Again: startupWizard.xul / .js.

Three pages (Appearance and Integration; Indentation, Automation and
Analytics; where to go next), Back/Next/Finish/Cancel at the bottom, the
prefs written on Finish. Shown by itself when qtedit starts with a new
profile (no prefs.json yet), as Komodo does.

The color scheme sets the editor's scheme (qtedit's chrome keeps the
Komodo skin). The fields for what qtedit doesn't do yet stay visible
but disabled: Classic Mode, native window borders, auto fill-ups, wrapping a selection in typed delimiters, and
the analytics opt-in (qtedit sends nothing). Komodo's Linux build skips
the scheme preview, and so does this one. The browser goes to the
"browser" pref that opening URLs reads (Komodo's wizard wrote
"selectedbrowser", which nothing read), and its empty choice is the
desktop's default browser, which is what qtedit then uses.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from qtedit import help_menu, keybindings, minimap, preview, schemes
from qtedit.prefs import get_global_prefs
from qtedit.skin import qss
from qtedit.skin.menulist import Menulist

TITLE = "Komodo Edit - Let's Get Started"
NOT_SUPPORTED_TIP = "Not supported by qtedit yet"
ANALYTICS_TIP = "qtedit sends no usage statistics"

HELP_LINKS = [("Documentation", "http://docs.activestate.com/komodo"),
              ("Forums", "https://community.komodoide.com/"),
              ("Bug Tracker", "https://github.com/Komodo/KomodoEdit/issues")]
RESOURCE_LINKS = [("What's New?", "https://www.activestate.com/komodo-ide/whats-new"),
                  ("Packages", "http://community.komodoide.com/packages/"),
                  ("Blog", "https://www.activestate.com/blog?field_blog_tags_tid=komodo&published_year=All"),
                  ("Buy Komodo IDE", "https://www.activestate.com/komodo-ide/pricing")]


def _unsupported(widget, tip=NOT_SUPPORTED_TIP):
    widget.setEnabled(False)
    widget.setToolTip(tip)
    return widget


class _Groupbox(QFrame):
    """ko/ui/groupbox: a caption over a body of rows (label, field)."""

    def __init__(self, caption):
        super().__init__()
        self.setProperty("koGroupbox", True)
        self.setProperty("koTransparent", True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        title = QLabel(caption)
        title.setProperty("koCaption", True)
        layout.addWidget(title)
        body = QFrame()
        body.setProperty("koGroupboxBody", True)
        self.grid = QGridLayout(body)
        metrics = qss.groupbox_metrics(qss.rem_px())
        self.grid.setContentsMargins(*metrics["body_padding"])
        self.grid.setColumnMinimumWidth(0, 150)
        self.grid.setColumnStretch(2, 1)
        self.grid.setVerticalSpacing(4)
        layout.addWidget(body)
        layout.addSpacing(metrics["body_margin_bottom"])

    def add_row(self, label=None, field=None, span=False):
        row = self.grid.rowCount()
        if label is not None:
            text = QLabel(label)
            self.grid.addWidget(text, row, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if field is not None:
            if span:
                self.grid.addWidget(field, row, 0, 1, 3)
            else:
                self.grid.addWidget(field, row, 1, Qt.AlignmentFlag.AlignLeft)
        return row


def _text(text, center=False):
    label = QLabel(text)
    label.setWordWrap(True)
    if center:
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


def _links(links, open_url):
    """ko/ui/list of ko/ui/link."""
    items = "".join(f'<li style="margin-bottom: 6px"><a href="{url}">{name}</a></li>'
                    for name, url in links)
    label = QLabel(f"<ul style='margin: 0'>{items}</ul>")
    label.setTextFormat(Qt.TextFormat.RichText)
    label.linkActivated.connect(open_url)
    return label


class StartupWizard(QDialog):
    def __init__(self, parent=None, prefs=None, open_url=None, browsers=None):
        super().__init__(parent)
        self.setObjectName("startup-wizard")
        self.setProperty("koDialog", True)
        self.setWindowTitle(TITLE)
        self.prefs = prefs if prefs is not None else get_global_prefs()
        self._open_url = open_url or (lambda url: help_menu.open_url(url, self.prefs))
        self.fields = {}
        self._create_fields(browsers)

        self.pages = QStackedWidget()
        self.pages.setProperty("koTransparent", True)
        for page in (self._page_ui(), self._page_editor(), self._page_final()):
            self.pages.addWidget(page)

        self.cancel_button = QPushButton("Cancel")
        self.back_button = QPushButton("&Back")
        self.next_button = QPushButton("&Next")
        self.finish_button = QPushButton("Finish")
        self.cancel_button.clicked.connect(self.reject)
        self.back_button.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.next_button.clicked.connect(lambda: self.go(self.pages.currentIndex() + 1))
        self.finish_button.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addSpacing(24)
        for button in (self.back_button, self.next_button, self.finish_button):
            buttons.addWidget(button)

        layout = QVBoxLayout(self)
        layout.addWidget(self.pages, 1)
        layout.addLayout(buttons)
        self.go(0)
        self.resize(577, 590)

    # Fields (createFields) ---------------------------------------------------

    def _check(self, name, label, checked, supported=True, tip=NOT_SUPPORTED_TIP):
        box = QCheckBox(label)
        box.setChecked(bool(checked))
        if not supported:
            _unsupported(box, tip)
        self.fields[name] = box
        return box

    def _create_fields(self, browsers):
        prefs = self.prefs
        f = self.fields
        scheme = Menulist()
        schemes.fill_combo(scheme)
        index = scheme.findData(prefs.get(schemes.PREF) or schemes.DEFAULT_NAME)
        scheme.setCurrentIndex(max(index, 0))
        f["colorScheme"] = scheme
        self._check("classicMode", "Classic Mode (I'm happy with the way things were)",
                    prefs.get("ui.classic.mode"), supported=False)
        self._check("nativeBorders", "Use native window borders", not prefs.get("ui.hide.chrome"))
        self._check("minimap", "Use code minimap", prefs.get(minimap.PREF))

        keys = Menulist()
        current = prefs.get(keybindings.PREF) or "Default"
        for name in keybindings.scheme_names():
            keys.addItem(name, name)
        keys.setCurrentIndex(max(0, keys.findData(current)))
        f["keybinding"] = keys

        browser = Menulist()
        browser.addItem("System defined default browser", "")
        for path, _type in (preview.possible_browsers() if browsers is None else browsers):
            browser.addItem(path, path)
        current_browser = prefs.get("browser") or ""
        if current_browser and browser.findData(current_browser) < 0:
            browser.addItem(current_browser, current_browser)
        browser.setCurrentIndex(max(0, browser.findData(current_browser)))
        f["browser"] = browser

        width = QSpinBox()
        width.setRange(1, 16)
        width.setValue(int(prefs.get("tabWidth") or 4))
        f["indentWidth"] = width
        self._check("taborspace", "Prefer tabs over spaces for indentation", prefs.get("useTabs"))
        # "This is hard to detect given the way this is currently stored."
        behavior = QWidget()
        behavior_layout = QVBoxLayout(behavior)
        behavior_layout.setContentsMargins(0, 0, 0, 0)
        group = QButtonGroup(behavior)
        for value, label in (("auto", "Trigger automatically while typing"), ("tab", "Insert using TAB key")):
            radio = QRadioButton(label)
            radio.setProperty("value", value)
            radio.setChecked(value == "auto")
            group.addButton(radio)
            behavior_layout.addWidget(radio)
        behavior.group = group
        f["snippetBehavior"] = behavior
        self._check("autofill", "Automatically pick code completions using delimiters",
                    prefs.get("codeintel_completion_auto_fillups_enabled"))
        self._check("softchars", "Automatically insert ending delimiters and tags",
                    prefs.get("editSmartSoftCharacters"))
        self._check("autoDelimiters", "Wrap selection with typed delimiters (eg. quotes)",
                    prefs.get("editSmartWrapSelection"))
        self._check("showLineNumbers", "Show line numbers in Editor", prefs.get("showLineNumbers"))
        self._check("analytics", "Help make Komodo even better by providing anonymous statistics "
                    "about your usage", False, supported=False, tip=ANALYTICS_TIP)

    # Pages ------------------------------------------------------------------------

    def _page(self, groupboxes):
        page = QWidget()
        page.setProperty("koTransparent", True)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        for box in groupboxes:
            layout.addWidget(box)
        layout.addStretch(1)
        return page

    def _page_ui(self):
        f = self.fields
        appearance = _Groupbox("Appearance")
        appearance.add_row("Color Scheme: ", f["colorScheme"])
        appearance.add_row(None, f["classicMode"])
        note = _text("Enables native platform styling for various elements, and uses the classic "
                     "toolbar layout")
        note.setContentsMargins(16, 0, 0, 0)
        note.setFixedWidth(300)
        appearance.add_row(None, note)
        appearance.add_row(None, f["nativeBorders"])
        appearance.add_row(None, f["minimap"])
        integration = _Groupbox("Integration")
        integration.add_row("Key Bindings: ", f["keybinding"])
        integration.add_row("Default Browser: ", f["browser"])
        return self._page([appearance, integration])

    def _page_editor(self):
        f = self.fields
        indent = _Groupbox("Indentation")
        indent.add_row("Indentation Width: ", f["indentWidth"])
        indent.add_row(None, f["taborspace"])
        auto = _Groupbox("Automation")
        auto.add_row("Snippet Behavior: ", f["snippetBehavior"])
        for name in ("autofill", "softchars", "autoDelimiters", "showLineNumbers"):
            auto.add_row(None, f[name])
        analytics = _Groupbox("Analytics (Attention!)")
        analytics.add_row(None, f["analytics"], span=True)
        analytics.add_row(None, _text(
            "Komodo tracks very basic non-identifiable user data (such as what features or languages "
            "are used). This information is used to focus the development efforts for Komodo. The "
            "analytics code is open source and can be inspected on github.", center=True), span=True)
        link = QLabel('<a href="https://github.com/Komodo/KomodoEdit/tree/master/src/modules/analytics">'
                      "View Analytics Code</a>")
        link.setAlignment(Qt.AlignmentFlag.AlignCenter)
        link.linkActivated.connect(self._open_url)
        analytics.add_row(None, link, span=True)
        return self._page([indent, auto, analytics])

    def _page_final(self):
        more = _Groupbox("Customize Further?")
        more.add_row(None, _text("Want to Customize Komodo even further? Hit Edit > Preferences after "
                                 "this window closes in order to access all of Komodo Preferences."),
                     span=True)
        need_help = _Groupbox("Need Help?")
        need_help.add_row(None, _text("Need help getting started with Komodo?"), span=True)
        need_help.add_row(None, _links(HELP_LINKS, self._open_url), span=True)
        need_help.add_row(None, _text("You can find these links in the Help menu at any time."), span=True)
        resources = _Groupbox("Additional Resources")
        resources.add_row(None, _text("For additional resources check out"), span=True)
        resources.add_row(None, _links(RESOURCE_LINKS, self._open_url), span=True)
        return self._page([more, need_help, resources])

    # Navigation and Finish ------------------------------------------------------

    def go(self, index):
        index = max(0, min(index, self.pages.count() - 1))
        self.pages.setCurrentIndex(index)
        last = index == self.pages.count() - 1
        self.back_button.setVisible(index > 0)
        self.next_button.setVisible(not last)
        self.finish_button.setVisible(last)
        (self.finish_button if last else self.next_button).setDefault(True)

    def accept(self):
        """onFinish: the supported fields' prefs."""
        f, prefs = self.fields, self.prefs
        scheme = f["colorScheme"].currentData()
        if scheme:
            # applyEditor plus applyInterface(scheme, true): one scheme for
            # the editor, the interface and the widgets.
            for pref in ("widget-scheme", "interface-scheme", schemes.PREF):
                prefs.set(pref, scheme)
        prefs.set(keybindings.PREF, f["keybinding"].currentData())
        prefs.set("browser", f["browser"].currentData())
        prefs.set(minimap.PREF, f["minimap"].isChecked())
        prefs.set("ui.hide.chrome", not f["nativeBorders"].isChecked())
        prefs.set("useTabs", f["taborspace"].isChecked())
        prefs.set("showLineNumbers", f["showLineNumbers"].isChecked())
        prefs.set("codeintel_completion_auto_fillups_enabled", f["autofill"].isChecked())
        prefs.set("codeintelAutoInsertEndTag", f["softchars"].isChecked())
        prefs.set("editSmartSoftCharacters", f["softchars"].isChecked())
        prefs.set("tabWidth", f["indentWidth"].value())
        prefs.set("indentWidth", f["indentWidth"].value())
        prefs.set("editSmartWrapSelection", f["autoDelimiters"].isChecked())
        prefs.set("enableAutoAbbreviations", True)
        if f["snippetBehavior"].group.checkedButton().property("value") == "auto":
            prefs.delete("autoAbbreviationTriggerCharacters")
        else:
            prefs.set("autoAbbreviationTriggerCharacters", "\\t")
        super().accept()


def show(parent=None, prefs=None):
    wizard = StartupWizard(parent, prefs)
    wizard.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    wizard.show()
    return wizard


def is_new_profile():
    """Before the prefs are read: no prefs.json yet."""
    import os
    from qtedit.prefs import _prefs_file_path
    return not os.path.exists(_prefs_file_path())
