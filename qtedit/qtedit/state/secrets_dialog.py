"""The State Tool's secrets dialog (modules/state secretsDialog.xul/.js):
the project's secrets in a list, a secret's name, scope (user or
project) and value, set with `state secrets set`, read with `state
secrets` and `state secrets get`.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QProgressBar,
                               QPushButton, QRadioButton, QStyle, QVBoxLayout, QButtonGroup)

from qtedit.state import tool

TITLE = "State Tool Secrets"
# state.properties
NAME = "Name:"
SCOPE = "Scope:"
VALUE = "Value:"
USER = "User"
PROJECT = "Project"
SETTING = "Setting secret..."
SECRET_SET = "Secret set"
LOADING = "Loading secrets..."
LOADING_ONE = "Loading your secret..."
LOADED = "Secrets loaded"
LOADED_ONE = "Secret loaded"
MENU_LABEL = "Secret:"
NO_SECRETS = "Create a secret below"
SELECT_SECRET = "Create a New Secret"
VALUE_HELP = "Secrets values are client-side encrypted and stored on the ActiveState Platform."
SET_FAILED = "Could not set secret.  Please check the logs."
LOAD_FAILED = "Could not load data from state tool.  Please see logs for details."
MSG_LIMIT = 60
ERROR_STYLE = "border: 1px solid red;"


class SecretsDialog(QDialog):
    """secretsDialog.js."""

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setWindowTitle(TITLE)
        self.secrets = {}  # "scope" + "name" -> {name, scope, value, description}
        self.busy = False
        layout = QVBoxLayout(self)

        group = QGroupBox("Manage Secret")
        form = QVBoxLayout(group)
        row = QHBoxLayout()
        row.addWidget(QLabel(MENU_LABEL))
        self.menu = QComboBox()
        self.menu.setObjectName("secrets_menu")
        self.menu.activated.connect(self._menu_activated)
        row.addWidget(self.menu, 1)
        form.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel(NAME))
        self.name = QLineEdit()
        self.name.setObjectName("secret_name")
        self.name.textEdited.connect(self._name_edited)
        row.addWidget(self.name, 1)
        form.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel(SCOPE))
        self.scope_buttons = QButtonGroup(self)
        self.user_radio = QRadioButton(USER)
        self.project_radio = QRadioButton(PROJECT)
        self.user_radio.setChecked(True)
        for button in (self.user_radio, self.project_radio):
            self.scope_buttons.addButton(button)
            row.addWidget(button)
        row.addStretch(1)
        self.scope_buttons.buttonClicked.connect(lambda _b: self.scope_or_name_changed())
        form.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel(VALUE))
        self.value = QLineEdit()
        self.value.setObjectName("value_field")
        self.value.textEdited.connect(lambda _t: self.value.setStyleSheet(""))
        row.addWidget(self.value, 1)
        self.value_help = QLabel()
        self.value_help.setPixmap(self.style().standardIcon(
            QStyle.StandardPixmap.SP_MessageBoxQuestion).pixmap(16, 16))
        self.value_help.setToolTip(VALUE_HELP)
        self.value_help.setCursor(Qt.CursorShape.WhatsThisCursor)
        row.addWidget(self.value_help)
        form.addLayout(row)
        layout.addWidget(group)

        status = QGroupBox("Status")
        status.setObjectName("status")
        row = QHBoxLayout(status)
        self.message = QLabel("")
        self.message.setObjectName("secret_msg_field")
        row.addWidget(self.message, 1)
        self.symbol = QLabel()
        self.symbol.hide()
        row.addWidget(self.symbol)
        self.spinner = QProgressBar()
        self.spinner.setRange(0, 0)
        self.spinner.setFixedWidth(40)
        self.spinner.setTextVisible(False)
        self.spinner.hide()
        row.addWidget(self.spinner)
        layout.addWidget(status)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.save_button = QPushButton("Save")
        self.save_button.clicked.connect(self.save)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.reject)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)
        self.full_message = ""
        self.status_kind = "ok"

        self.disable_menu(NO_SECRETS)
        self.name.setFocus()
        self.load_secrets()

    # Fields ---------------------------------------------------------------------------

    def scope(self):
        return PROJECT.lower() if self.project_radio.isChecked() else USER.lower()

    def set_scope(self, scope):
        (self.project_radio if scope == PROJECT.lower() else self.user_radio).setChecked(True)

    def _set_fields_enabled(self, enabled):
        for widget in (self.save_button, self.name, self.menu, self.user_radio, self.project_radio, self.value):
            widget.setEnabled(enabled)

    def start_action(self, message):
        """startActionUI."""
        self.busy = True
        self._set_fields_enabled(False)
        self.symbol.hide()
        self.ok_message(message)
        self.spinner.show()

    def end_action(self, succeeded, message):
        """endActionUI. Unlike Komodo, a failure leaves the fields usable."""
        self.busy = False
        self._set_fields_enabled(True)
        self.spinner.hide()
        if succeeded:
            self.ok_message(message)
            self._show_symbol("ok")
        else:
            self.error(message or SET_FAILED)

    def _show_symbol(self, kind):
        icon = {"ok": QStyle.StandardPixmap.SP_DialogApplyButton,
                "error": QStyle.StandardPixmap.SP_MessageBoxCritical,
                "warning": QStyle.StandardPixmap.SP_MessageBoxWarning}[kind]
        self.symbol.setPixmap(self.style().standardIcon(icon).pixmap(16, 16))
        self.symbol.setToolTip(self.full_message)
        self.symbol.show()

    def _update_message(self, message, kind):
        """updateMsg: at most 60 characters, all of it in the tooltip."""
        self.full_message = message or ""
        self.status_kind = kind
        short = self.full_message[:MSG_LIMIT] + ("..." if len(self.full_message) > MSG_LIMIT else "")
        self.message.setText(short)
        self.message.setToolTip(self.full_message)
        color = {"ok": "", "error": "color: #d32f2f;", "warning": "color: #e69500;"}[kind]
        self.message.setStyleSheet(color)

    def ok_message(self, message):
        self._update_message(message, "ok")

    def error(self, message):
        if not message:
            return
        self.spinner.hide()
        self._update_message(message, "error")
        self._show_symbol("error")

    def warn(self, message):
        if not message:
            return
        self.spinner.hide()
        self._update_message(message, "warning")
        self._show_symbol("warning")

    # The secrets list -----------------------------------------------------------------

    def _menu_default(self, message, enabled):
        """updateSecretMenuDefault: the list reduced to a (disabled) entry
        with the message, then the secrets when there are some."""
        self.menu.clear()
        self.menu.addItem(message, None)
        model = self.menu.model()
        model.item(0).setEnabled(False)
        for key in self.secrets:
            secret = self.secrets[key]
            self.menu.addItem(f"{secret['scope']}.{secret['name']}", key)
        self.menu.setCurrentIndex(0)
        self.menu.setEnabled(enabled and not self.busy)

    def disable_menu(self, message):
        self._menu_default(message, False)

    def enable_menu(self, message):
        self._menu_default(message, True)

    def select_in_menu(self, namespace):
        index = self.menu.findText(namespace)
        if index >= 0:
            self.menu.setCurrentIndex(index)

    def cached(self, namespace, must_have_value=False):
        """getCachedSecret ("scope.name")."""
        key = namespace.replace(".", "", 1)
        secret = self.secrets.get(key)
        if secret is None or (must_have_value and not secret.get("value")):
            return None
        return secret

    def cache(self, secret):
        self.secrets[secret["scope"] + secret["name"]] = dict(secret)

    def fill(self, secret):
        """updateFieldsWithSecret."""
        self.name.setText(secret.get("name") or "")
        self.set_scope(secret.get("scope") or USER.lower())
        self.value.setText(secret.get("value") or "")
        self.cache(secret)

    def load_secrets(self):
        """getSecrets: `state secrets`."""
        self.disable_menu(LOADING)
        self.start_action(LOADING)

        def done(result):
            data = tool.load_json(result.stdout) if result.ok else None
            if not result.ok or data is None:
                message = (result.stderr or result.stdout).strip() if not result.ok else LOAD_FAILED
                self.end_action(False, message or LOAD_FAILED)
                self.disable_menu(NO_SECRETS)
                if not result.ok:
                    self.state.report_failure("secrets", result)
                return
            for secret in tool.secrets_from(data):
                self.cache(secret)
            self.end_action(True, LOADED)
            if self.secrets:
                self.enable_menu(SELECT_SECRET)
            else:
                self.disable_menu(NO_SECRETS)
        self.state.start(tool.SECRETS, done, cwd=self.state.project_dir())

    def _menu_activated(self, index):
        key = self.menu.itemData(index)
        if key is not None:
            self.load_selected(self.menu.itemText(index))

    def load_selected(self, namespace):
        """getSelectedSecret: from the cache, else `state secrets get`."""
        if self.cached(namespace) is None:
            return
        secret = self.cached(namespace, True)
        if secret is not None:
            self.fill(secret)
            return
        self.start_action(LOADING_ONE)

        def done(result):
            secret = tool.secret_from(tool.load_json(result.stdout)) if result.ok else None
            if secret is None and result.ok:
                data = tool.load_json(result.stdout)
                known = self.cached(namespace) or {}
                if isinstance(data, (str, int, float)):
                    secret = dict(known, value=str(data))
            if secret is None:
                self.end_action(False, (result.stderr or result.stdout).strip() or LOAD_FAILED)
                if not result.ok:
                    self.state.report_failure("get_secret", result)
                return
            if "." in namespace and not secret.get("scope"):
                secret["scope"] = namespace.split(".", 1)[0]
            self.fill(secret)
            self.end_action(True, LOADED_ONE)
            self.select_in_menu(namespace)
        self.state.start(tool.get_secret_args(namespace), done, cwd=self.state.project_dir())

    def _name_edited(self, _text):
        self.name.setStyleSheet("")
        self.scope_or_name_changed()

    def scope_or_name_changed(self):
        """onScopeOrNameChange: a known secret shows (and loads its value),
        else the list offers to create one."""
        namespace = f"{self.scope()}.{self.name.text()}"
        secret = self.cached(namespace)
        if secret is not None:
            self.enable_menu(SELECT_SECRET)
            self.select_in_menu(namespace)
            if secret.get("value"):
                self.fill(secret)
            else:
                self.load_selected(namespace)
            return
        if self.secrets:
            self.enable_menu(SELECT_SECRET)
        else:
            self.disable_menu(NO_SECRETS)

    # Save -------------------------------------------------------------------------------

    def valid(self):
        """valid: name and value must be filled in."""
        message = ""
        if not self.value.text():
            self.value.setStyleSheet(ERROR_STYLE)
            self.value.setFocus()
            message = "'value' field"
        if not self.name.text():
            self.name.setStyleSheet(ERROR_STYLE)
            self.name.setFocus()
            message = message + " and 'name' field" if message else "'name' field"
        if message:
            self.warn(message + " must be filled in")
            return False
        return True

    def save(self):
        """Save: `state secrets set <scope>.<name> <value>`."""
        if not self.valid():
            return False
        secret = {"name": self.name.text(), "scope": self.scope(), "value": self.value.text(), "description": ""}
        self.start_action(SETTING)

        def done(result):
            if not result.ok:
                self.end_action(False, (result.stderr or result.stdout).strip() or SET_FAILED)
                self.state.report_failure("set_secret", result)
                return
            self.end_action(True, SECRET_SET)
            self.cache(secret)
            self.enable_menu(SELECT_SECRET)
            self.select_in_menu(f"{secret['scope']}.{secret['name']}")
        self.state.start(tool.set_secret_args(secret["scope"], secret["name"], secret["value"]), done,
                         cwd=self.state.project_dir())
        return True
