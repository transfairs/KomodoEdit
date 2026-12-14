"""The add-on managers of Tools: Add-ons (Commando's Packages scope,
scope_packages) and Add-ons (Legacy) (the toolkit's Add-ons Manager
window, extensions.xul), both over addons.AddonManager.

Komodo's packages came from its online catalogue, which no longer
exists: here they are installed from a file (.zip or .qtaddon) or a
folder, after a warning that an add-on runs with the user's rights.
"""
import os

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMenu, QMessageBox, QPushButton, QSizePolicy, QToolButton,
    QVBoxLayout, QWidget,
)

from qtedit import addons, icons
from qtedit.commando import Result, Scope

SCOPE_ID = "scope-packages"
TRUST_WARNING = ("Add-ons run with the same permissions as qtedit: they can read and change your files. "
                 "Only install add-ons from sources you trust.")
FILE_FILTER = "qtedit Add-ons (*.qtaddon *.zip);;All Files (*)"


def _color():
    from qtedit.skin.css import load_colors
    return load_colors()["icons-special"]


def _svg(name, kind="icomoon"):
    return icons.ko_svg(kind, name, 16, _color())


# -- installing ---------------------------------------------------------------

def confirm_install(parent, manifest, manager):
    """xpinstall's confirmation: what is about to be installed, and from whom."""
    existing = manager.get(manifest.id)
    title = "Install Add-on"
    who = f" by {manifest.creator}" if manifest.creator else ""
    version = f" {manifest.version}" if manifest.version else ""
    text = f"Install \"{manifest.name}\"{version}{who}?"
    if existing is not None:
        text = (f"Replace \"{existing.name}\" {existing.version} with version "
                f"{manifest.version or '(none)'}?")
    box = QMessageBox(QMessageBox.Icon.Warning, title, text,
                      QMessageBox.StandardButton.Cancel, parent)
    box.setInformativeText(TRUST_WARNING)
    install = box.addButton("Install Now", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is install


def install_from(parent, source, manager=None, confirm=None):
    """Install the add-on at source (a folder or archive) after asking.
    Returns the Package, or None."""
    manager = manager or addons.manager()
    try:
        manifest, _root, cleanup = manager.read_source(source)
        cleanup()
    except addons.AddonError as exc:
        QMessageBox.warning(parent, "Install Add-on", f"{os.path.basename(source)}: {exc}")
        return None
    if not (confirm or confirm_install)(parent, manifest, manager):
        return None
    try:
        package = manager.install(source)
    except (addons.AddonError, OSError) as exc:
        QMessageBox.warning(parent, "Install Add-on", f"Installation for \"{manifest.name}\" failed: {exc}")
        return None
    if package.error:
        QMessageBox.warning(parent, "Install Add-on",
                            f"\"{package.name}\" was installed but could not be started:\n{package.error}")
    elif hasattr(parent, "status_bar"):
        parent.status_bar.showMessage(f"Package \"{package.name}\" succesfully installed", 5000)
    return package


def install_from_file(parent, manager=None):
    path, _ = QFileDialog.getOpenFileName(parent, "Install Add-on", "", FILE_FILTER)
    return install_from(parent, path, manager) if path else None


def install_from_folder(parent, manager=None):
    path = QFileDialog.getExistingDirectory(parent, "Install Add-on From Folder")
    return install_from(parent, path, manager) if path else None


def confirm_uninstall(parent, package):
    answer = QMessageBox.question(
        parent, "Uninstall Add-on", f"Uninstall \"{package.name}\"?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
    return answer == QMessageBox.StandardButton.Yes


def uninstall(parent, package, manager=None, confirm=None):
    manager = manager or addons.manager()
    if not (confirm or confirm_uninstall)(parent, package):
        return False
    try:
        manager.uninstall(package.id)
    except (addons.AddonError, OSError) as exc:
        QMessageBox.warning(parent, "Uninstall Add-on", f"Uninstall for \"{package.name}\" failed: {exc}")
        return False
    return True


def toggle(parent, package, manager=None):
    """manage.toggleAddon."""
    manager = manager or addons.manager()
    if manager.is_disabled(package.id):
        if not manager.enable(package.id) and package.error:
            QMessageBox.warning(parent, "Enable Add-on",
                                f"\"{package.name}\" could not be started:\n{package.error}")
    else:
        manager.disable(package.id)


def open_folder(manager=None):
    manager = manager or addons.manager()
    path = manager.user_dir()
    os.makedirs(path, exist_ok=True)
    QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def describe_state(package, manager):
    """_renderPackage's descriptionPrefix, without the kind."""
    states = []
    if not package.compatible or package.error:
        states.append("Outdated, may not work" if not package.compatible else "Error")
    if package.system:
        states.append("System Addon")
    if manager.is_disabled(package.id):
        states.append("Disabled")
    return states


# -- Tools > Add-ons: Commando's Packages scope -------------------------------

def _manage_scope(scope_id, name, tip=""):
    return Result(id="packages-" + scope_id, name=name, tip=tip, scope=SCOPE_ID, is_scope=True,
                  allow_expand=False)


MANAGE = [
    ("installed", "List Installed", ""),
    ("system", "List System Addons", "These addons come with qtedit and can be disabled but not uninstalled"),
    ("disabled", "List Disabled", ""),
    ("outdated", "List Outdated", "Packages that could potentially cause problems"),
]


class PackagesScope:
    """scope-packages/packages and /manage, over the installed packages."""

    def __init__(self, manager=None):
        self._manager = manager

    @property
    def manager(self):
        return self._manager or addons.manager()

    def _package_result(self, c, package):
        manager = self.manager
        kind = addons.KIND_LABELS.get(package.kind, package.kind)
        icon = "checkmark-circle2"
        if not package.compatible or package.error:
            icon = "clock4"
        if package.system:
            icon = "cog2"
        if manager.is_disabled(package.id):
            icon = "minus-circle2"
        prefix = " / ".join([*describe_state(package, manager), kind])
        description = package.description
        if package.error:
            description = package.error
        return Result(id=package.id, name=package.name, description=description,
                      description_prefix=prefix, icon=_svg(icon), scope=SCOPE_ID,
                      data={"package": package.id}, command=lambda: c.expand_result())

    def _packages(self, which="all", kind=None):
        manager = self.manager
        manager.scan()
        result = []
        for package in manager.packages.values():
            if which == "installed" and package.system:
                continue
            if which == "system" and not package.system:
                continue
            if which == "disabled" and not manager.is_disabled(package.id):
                continue
            if which == "outdated" and package.compatible and not package.error:
                continue
            if kind is not None and package.kind != kind:
                continue
            result.append(package)
        return result

    def _render_packages(self, c, packages, query, uuid):
        from qtedit.commando import filter_results
        results = [self._package_result(c, p) for p in packages]
        results = filter_results(results, query) if query else results
        results.sort(key=lambda r: r.name.lower())
        if results:
            c.render_results(results, uuid)

    def search(self, c, query, uuid, done):
        subscope = c.subscope
        if subscope is None and query == "":
            # The kind listing, then Manage Packages and the installers.
            kinds = [Result(id=kind, name=label, icon=_svg(icon), weight=weight, scope=SCOPE_ID,
                            is_scope=True, allow_expand=False)
                     for kind, label, icon, weight in (
                         (addons.ADDONS, "Addons", "plus-circle2", 10),
                         (addons.SCHEMES, "Color Schemes", "text-color", 7),
                         (addons.KEYBINDS, "Keybindings", "keyboard", 4))]
            c.render_results(kinds + [
                Result(id="packages-manage", name="Manage Packages", icon=_svg("cog"), scope=SCOPE_ID,
                       is_scope=True, allow_expand=False),
                Result(id="install-file", name="Install From File...", icon=_svg("file-zip"),
                       scope=SCOPE_ID, allow_expand=False,
                       command=lambda: self._install(c, install_from_file)),
                Result(id="install-folder", name="Install From Folder...", icon=_svg("folder-open"),
                       scope=SCOPE_ID, allow_expand=False,
                       command=lambda: self._install(c, install_from_folder)),
            ], uuid)
            done()
            return
        sub_id = subscope.id if subscope is not None else ""
        if sub_id == "packages-manage":
            from qtedit.commando import filter_results
            c.render_results(filter_results([_manage_scope(*m) for m in MANAGE], query), uuid)
        elif sub_id.startswith("packages-"):
            self._render_packages(c, self._packages(sub_id[len("packages-"):]), query, uuid)
        elif sub_id in addons.KIND_LABELS:
            self._render_packages(c, self._packages(kind=sub_id), query, uuid)
        else:
            self._render_packages(c, self._packages(), query, uuid)
        done()

    def _install(self, c, installer):
        c.hide()
        QTimer.singleShot(0, c.window, lambda: installer(c.window, self._manager))

    def expand_search(self, c, query, uuid, done):
        """scope-packages/commands: what can be done with a package."""
        package = self.manager.get(c.subscope.data.get("package"))
        if package is None:
            return False
        manager = self.manager
        results = []

        def back_after(func):
            def run():
                if func():
                    c.nav_back()
                else:
                    c.re_search()
            return run

        if not package.system:
            results.append(Result(id="pkg-uninstall", name="Uninstall", scope=SCOPE_ID, allow_expand=False,
                                  command=back_after(lambda: uninstall(c.window, package, manager))))
        results.append(Result(id="pkg-toggle", scope=SCOPE_ID, allow_expand=False,
                              name="Enable" if manager.is_disabled(package.id) else "Disable",
                              command=back_after(lambda: toggle(c.window, package, manager))))
        if package.has_options():
            def options():
                c.hide()
                manager.show_options(package.id, c.window)
            results.append(Result(id="pkg-options", name="Options", scope=SCOPE_ID, allow_expand=False,
                                  command=options))
        from qtedit.commando import filter_results
        results = filter_results(results, query)
        if results:
            c.render_results(results, uuid)
        done()

    def select(self, c, selected):
        """onSelectResult: a package opens its commands."""
        c.expand_result(selected[0])


def packages_scope():
    return Scope(SCOPE_ID, "Packages", PackagesScope(), ("fontawesome", "archive"),
                 description="Install qtedit packages")


def open_packages(window, kind="packages-installed", name="Installed Packages"):
    """launch.openAddonsMgr: Commando on the Packages scope, in a category."""
    c = window.commando()
    if SCOPE_ID not in c.scopes:
        c.register_scope(packages_scope())
    c.show_commando(SCOPE_ID)
    c.set_subscope(None, False)
    c.set_subscope(Result(id=kind, name=name, scope=SCOPE_ID, is_scope=True, allow_expand=False))


# -- Tools > Add-ons (Legacy): the Add-ons Manager window -----------------------

CATEGORIES = [
    (addons.ADDONS, "Extensions", "puzzle-piece"),
    (addons.SCHEMES, "Appearance", "paint-brush"),
    (addons.KEYBINDS, "Keybindings", "keyboard-o"),
]


class _AddonRow(QWidget):
    """An addon-list item: icon, name and version, description, and the
    Options / Disable / Remove buttons."""

    def __init__(self, dialog, package):
        super().__init__()
        self.package = package
        manager = dialog.manager
        disabled = manager.is_disabled(package.id)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        icon = QLabel()
        path = package.icon_path()
        fallback = dict((k, i) for k, _l, i in CATEGORIES).get(package.kind, "puzzle-piece")
        pixmap = (QIcon(path) if path else icons.ko_svg("fontawesome", fallback, 32, _color())).pixmap(32, 32)
        icon.setPixmap(pixmap)
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        icon.setEnabled(not disabled)
        layout.addWidget(icon)

        text = QVBoxLayout()
        title = QLabel(f"<b>{_escape(package.name)}</b> {_escape(package.version)}"
                       + (" <i>(disabled)</i>" if disabled else ""))
        title.setObjectName("addon-name")
        text.addWidget(title)
        description = package.description or ""
        if package.error:
            description = package.error
        states = describe_state(package, manager)
        if states:
            description = " / ".join(states) + (f": {description}" if description else "")
        desc = QLabel(_escape(description))
        desc.setWordWrap(True)
        desc.setObjectName("addon-description")
        desc.setEnabled(not disabled)
        text.addWidget(desc)
        layout.addLayout(text, 1)

        buttons = QHBoxLayout()
        buttons.setAlignment(Qt.AlignmentFlag.AlignTop)
        if package.has_options():
            options = QPushButton("Options")
            options.clicked.connect(lambda: manager.show_options(package.id, dialog))
            buttons.addWidget(options)
        self.toggle_button = QPushButton("Enable" if disabled else "Disable")
        self.toggle_button.clicked.connect(lambda: dialog.toggle(package))
        buttons.addWidget(self.toggle_button)
        if not package.system:
            self.remove_button = QPushButton("Remove")
            self.remove_button.clicked.connect(lambda: dialog.remove(package))
            buttons.addWidget(self.remove_button)
        layout.addLayout(buttons)


def _escape(text):
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class AddonsManagerDialog(QDialog):
    """extensions.xul (Addons:Manager), for the installed packages."""

    def __init__(self, parent=None, manager=None):
        super().__init__(parent)
        self.manager = manager or addons.manager()
        self.setWindowTitle("Add-ons Manager")
        self.resize(760, 480)
        outer = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addStretch(1)
        self.tools_button = QToolButton()
        self.tools_button.setIcon(icons.ko_svg("fontawesome", "cog", 16, _color()))
        self.tools_button.setToolTip("Tools for all add-ons")
        self.tools_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        tools = QMenu(self.tools_button)
        tools.addAction("Install Add-on From File...", lambda: self._install(install_from_file))
        tools.addAction("Install Add-on From Folder...", lambda: self._install(install_from_folder))
        tools.addSeparator()
        tools.addAction("Open Add-ons Folder", lambda: open_folder(self.manager))
        self.tools_button.setMenu(tools)
        top.addWidget(self.tools_button)
        outer.addLayout(top)

        body = QHBoxLayout()
        self.categories = QListWidget()
        self.categories.setObjectName("categories")
        self.categories.setIconSize(QSize(24, 24))
        self.categories.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.categories.setFixedWidth(180)
        for kind, label, icon in CATEGORIES:
            item = QListWidgetItem(icons.ko_svg("fontawesome", icon, 24, _color()), label)
            item.setData(Qt.ItemDataRole.UserRole, kind)
            self.categories.addItem(item)
        self.categories.currentRowChanged.connect(lambda _row: self.refresh())
        body.addWidget(self.categories)

        self.list = QListWidget()
        self.list.setObjectName("addon-list")
        self.list.setAlternatingRowColors(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        body.addWidget(self.list, 1)
        outer.addLayout(body, 1)

        self.empty_label = QLabel()
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.hide()
        outer.addWidget(self.empty_label)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self.manager.listeners.append(self._on_changed)
        self.finished.connect(lambda _r: self._on_changed in self.manager.listeners
                              and self.manager.listeners.remove(self._on_changed))
        self.categories.setCurrentRow(0)

    def _on_changed(self):
        QTimer.singleShot(0, self, self.refresh)

    def current_kind(self):
        item = self.categories.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else addons.ADDONS

    def rows(self):
        return [self.list.itemWidget(self.list.item(i)) for i in range(self.list.count())]

    def refresh(self):
        self.manager.scan()
        kind = self.current_kind()
        self.list.clear()
        packages = sorted((p for p in self.manager.packages.values() if p.kind == kind),
                          key=lambda p: p.name.lower())
        for package in packages:
            row = _AddonRow(self, package)
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, row.sizeHint().height()))
            item.setData(Qt.ItemDataRole.UserRole, package.id)
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
        label = dict((k, lbl) for k, lbl, _i in CATEGORIES)[kind]
        self.empty_label.setText(f"No {label.lower()} installed. Use the gear menu to install one from a file.")
        self.empty_label.setVisible(not packages)

    def toggle(self, package):
        toggle(self, package, self.manager)
        self.refresh()

    def remove(self, package):
        if uninstall(self, package, self.manager):
            self.refresh()

    def _install(self, installer):
        package = installer(self, self.manager)
        if package is not None:
            for row, (kind, _label, _icon) in enumerate(CATEGORIES):
                if kind == package.kind:
                    self.categories.setCurrentRow(row)
            self.refresh()


_dialog = None


def open_manager_dialog(window, manager=None):
    """ko.windowManager.openOrFocusDialog(extensions.xul, 'Addons:Manager')."""
    global _dialog
    if _dialog is not None:
        try:
            _dialog.refresh()
            _dialog.show()
            _dialog.raise_()
            _dialog.activateWindow()
            return _dialog
        except RuntimeError:  # its C++ object is gone
            _dialog = None
    _dialog = AddonsManagerDialog(window, manager)
    _dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    _dialog.destroyed.connect(_forget_dialog)
    _dialog.show()
    return _dialog


def _forget_dialog(*_args):
    global _dialog
    _dialog = None
