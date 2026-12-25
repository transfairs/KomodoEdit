"""Sharing on Slack, with the user's own credentials.

Komodo's Slack tool signed in through ActiveState's Slack app and a
redirect on komodo.activestate.com, both gone (and Komodo dropped it
from Edit in 2016). Here each user brings their own:

- a Slack token (an app installed in their workspace, with the scopes
  files:write, channels:read and groups:read): the content goes up as a
  file into a channel picked from the list, through Slack's current
  upload API (files.getUploadURLExternal, then
  files.completeUploadExternal);
- or an incoming webhook URL: the content goes as a code block into the
  webhook's channel.

The credential lives in the system keyring (as server passwords do);
without one it is kept for the session only. Nothing is built in.
"""
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QRadioButton, QVBoxLayout)

from qtedit import server_passwords, share

log = logging.getLogger(__name__)

NAME = "slack"
LABEL = "Slack"
SERVICE = "qtedit slack"
TOKEN, WEBHOOK = "token", "webhook"
API = "https://slack.com/api/"
WEBHOOK_PREFIX = "https://hooks.slack.com/"
# Slack's limit for a message's text; longer content is cut.
MAX_TEXT = 39000
TIMEOUT = 30

_session = {}  # credentials when there is no keyring
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="slack")


class SlackError(Exception):
    pass


# Credentials ------------------------------------------------------------------
def _backend():
    return server_passwords._keyring()


def credential():
    """(kind, secret) or (None, None)."""
    for kind in (TOKEN, WEBHOOK):
        secret = _session.get(kind)
        backend = _backend()
        if secret is None and backend is not None:
            try:
                secret = backend.get_password(SERVICE, kind)
            except Exception as error:  # noqa: BLE001 (locked, dismissed)
                log.warning("reading the Slack credential failed: %s", error)
        if secret:
            return kind, secret
    return None, None


def set_credential(kind, secret):
    """Stores it (replacing the other kind); False when only for this
    session."""
    clear_credential()
    backend = _backend()
    if backend is not None:
        try:
            backend.set_password(SERVICE, kind, secret)
            return True
        except Exception as error:  # noqa: BLE001
            log.warning("storing the Slack credential failed: %s", error)
    _session[kind] = secret
    return False


def clear_credential():
    _session.clear()
    backend = _backend()
    if backend is None:
        return
    for kind in (TOKEN, WEBHOOK):
        try:
            backend.delete_password(SERVICE, kind)
        except Exception:  # noqa: BLE001 (not there is fine)
            pass


# Slack's API --------------------------------------------------------------------
def _http(url, data=None, headers=None, method=None):
    """(status, body text) of one request."""
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as error:
        raise SlackError(f"Slack could not be reached: {getattr(error, 'reason', error)}") from error


_ERRORS = {
    "invalid_auth": "Slack doesn't accept the token.",
    "not_authed": "Slack doesn't accept the token.",
    "token_revoked": "The token was revoked.",
    "missing_scope": "The token lacks a scope (it needs files:write, channels:read and groups:read).",
    "not_in_channel": "The app isn't in that channel: invite it there first (/invite @app).",
    "channel_not_found": "Slack doesn't know that channel.",
}


def api(method, token, params=None, post=False):
    """A Slack Web API call's answer; SlackError unless it is ok."""
    params = {k: v for k, v in (params or {}).items() if v is not None}
    headers = {"Authorization": f"Bearer {token}"}
    if post:
        data = urllib.parse.urlencode(params).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        status, body = _http(API + method, data, headers, "POST")
    else:
        query = urllib.parse.urlencode(params)
        status, body = _http(API + method + (f"?{query}" if query else ""), None, headers, "GET")
    try:
        answer = json.loads(body)
    except ValueError:
        raise SlackError(f"Slack answered {status}: {body[:200]}") from None
    if not answer.get("ok"):
        error = answer.get("error", f"HTTP {status}")
        raise SlackError(_ERRORS.get(error, f"Slack: {error}"))
    return answer


def check_token(token):
    """auth.test: (team, user)."""
    answer = api("auth.test", token)
    return answer.get("team", ""), answer.get("user", "")


def channels(token):
    """conversations.list: [(id, name)] of the channels the token sees,
    by name."""
    found, cursor = [], None
    while True:
        answer = api("conversations.list", token, {"types": "public_channel,private_channel",
                                                   "exclude_archived": "true", "limit": 1000,
                                                   "cursor": cursor})
        found += [(c["id"], c.get("name", c["id"])) for c in answer.get("channels", [])]
        cursor = (answer.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            return sorted(found, key=lambda pair: pair[1].lower())


def file_name(meta):
    """The uploaded file's name: the title if it has an extension (Slack
    picks the snippet's language from it), else by language."""
    title = (meta.get("title") or "snippet").strip() or "snippet"
    if os.path.splitext(title)[1]:
        return title
    return title + (".diff" if (meta.get("language") or "").lower() == "diff" else ".txt")


def upload(token, channel, content, meta, comment=""):
    """The content as a file in the channel: its permalink, if Slack
    tells it."""
    data = content.encode("utf-8")
    name = file_name(meta)
    answer = api("files.getUploadURLExternal", token, {"filename": name, "length": len(data)}, post=True)
    status, body = _http(answer["upload_url"], data, {"Content-Type": "application/octet-stream"}, "POST")
    if status >= 300:
        raise SlackError(f"The upload failed ({status}): {body[:200]}")
    files = json.dumps([{"id": answer["file_id"], "title": meta.get("title") or name}])
    done = api("files.completeUploadExternal", token,
               {"files": files, "channel_id": channel, "initial_comment": comment or None}, post=True)
    uploaded = (done.get("files") or [{}])[0]
    return uploaded.get("permalink", "")


def webhook_text(content, meta, comment=""):
    """The webhook message: title, comment and the content as code."""
    head = f"*{meta.get('title')}*\n" if meta.get("title") else ""
    if comment:
        head += comment + "\n"
    room = MAX_TEXT - len(head) - 8
    if len(content) > room:
        content = content[:max(0, room - 20)] + "\n... (truncated)"
    return f"{head}```\n{content}\n```"


def post_webhook(url, content, meta, comment=""):
    body = json.dumps({"text": webhook_text(content, meta, comment)}).encode("utf-8")
    status, answer = _http(url, body, {"Content-Type": "application/json"}, "POST")
    if status >= 300:
        raise SlackError(f"The webhook answered {status}: {answer[:200]}")
    return ""


# Running in the background ---------------------------------------------------------
def in_background(fn, done, parent=None):
    """fn() on a worker thread, then done(result, error) on this one."""
    future = _executor.submit(fn)
    timer = QTimer(parent)
    timer.setInterval(30)

    def check():
        if not future.done():
            return
        timer.stop()
        timer.deleteLater()
        error = future.exception()
        done(None if error else future.result(), error)
    timer.timeout.connect(check)
    timer.start()
    return future


# Dialogs ---------------------------------------------------------------------------
class SetupDialog(QDialog):
    """The credential: a token or a webhook URL."""

    HELP = ("To share on Slack, qtedit uses your own access to your workspace:\n"
            "- Token: create an app at api.slack.com/apps, give it the scopes files:write, "
            "channels:read and groups:read, install it into your workspace and paste its token "
            "(xoxb-... or xoxp-...). Content goes up as a file into a channel you pick.\n"
            "- Webhook: add an incoming webhook for a channel and paste its URL. Content goes "
            "into that channel as a code block.")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Slack Sharing")
        layout = QVBoxLayout(self)
        help_label = QLabel(self.HELP)
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        kind, secret = credential()
        self.token_radio = QRadioButton("&Token")
        self.webhook_radio = QRadioButton("&Webhook URL")
        (self.webhook_radio if kind == WEBHOOK else self.token_radio).setChecked(True)
        row = QHBoxLayout()
        row.addWidget(self.token_radio)
        row.addWidget(self.webhook_radio)
        row.addStretch(1)
        layout.addLayout(row)
        self.secret = QLineEdit(secret or "")
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(self.secret)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.remove_button = buttons.addButton("&Remove", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.remove_button.setEnabled(kind is not None)
        self.remove_button.clicked.connect(self.remove)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(520, self.sizeHint().height())

    def kind(self):
        return WEBHOOK if self.webhook_radio.isChecked() else TOKEN

    def remove(self):
        clear_credential()
        self.secret.clear()
        self.remove_button.setEnabled(False)
        self.status.setText("Removed.")

    def accept(self):
        secret = self.secret.text().strip()
        if not secret:
            self.status.setText("Paste a token or a webhook URL.")
            return
        if self.kind() == WEBHOOK and not secret.startswith(WEBHOOK_PREFIX):
            self.status.setText(f"A webhook URL starts with {WEBHOOK_PREFIX}")
            return
        if self.kind() == TOKEN and not secret.startswith("xox"):
            self.status.setText("A Slack token starts with xoxb- or xoxp-.")
            return
        if not set_credential(self.kind(), secret):
            QMessageBox.information(self, "Slack Sharing",
                                    "There is no keyring to keep it in, so it is kept until qtedit quits.")
        super().accept()


class ShareDialog(QDialog):
    """Where to, a title and a comment, then Share."""

    def __init__(self, content, meta, parent=None):
        super().__init__(parent)
        self.content = content
        self.meta = dict(meta)
        self.permalink = ""
        self.setWindowTitle("Share on Slack")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.channel = QComboBox()
        form.addRow("&Channel:", self.channel)
        self.title = QLineEdit(self.meta.get("title") or "")
        form.addRow("&Title:", self.title)
        self.comment = QLineEdit()
        form.addRow("C&omment:", self.comment)
        layout.addLayout(form)
        preview = QPlainTextEdit(content)
        preview.setReadOnly(True)
        preview.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        preview.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(preview, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox()
        self.share_button = buttons.addButton("&Share", QDialogButtonBox.ButtonRole.AcceptRole)
        settings = buttons.addButton("S&ettings...", QDialogButtonBox.ButtonRole.ResetRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.share_button.clicked.connect(self.share)
        settings.clicked.connect(self.settings)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(560, 420)
        self.load()

    def load(self):
        """The channel list for a token; the webhook's channel otherwise."""
        self.kind, self.secret = credential()
        self.channel.clear()
        if self.kind == WEBHOOK:
            self.channel.addItem("The webhook's channel", None)
            self.channel.setEnabled(False)
            self.share_button.setEnabled(True)
            self.status.setText("")
            return
        self.channel.setEnabled(True)
        self.share_button.setEnabled(False)
        self.status.setText("Loading channels...")
        token = self.secret
        in_background(lambda: channels(token), self._channels_loaded, self)

    def _channels_loaded(self, found, error):
        if error is not None:
            self.status.setText(str(error))
            return
        for channel_id, name in found:
            self.channel.addItem(f"#{name}", channel_id)
        self.status.setText("" if found else "The token sees no channels.")
        self.share_button.setEnabled(bool(found))

    def settings(self):
        dialog = SetupDialog(self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.load()
        finally:
            dialog.deleteLater()

    def share(self):
        meta = dict(self.meta, title=self.title.text().strip() or self.meta.get("title"))
        comment = self.comment.text().strip()
        kind, secret, channel = self.kind, self.secret, self.channel.currentData()
        self.share_button.setEnabled(False)
        self.status.setText("Sharing...")
        if kind == WEBHOOK:
            job = lambda: post_webhook(secret, self.content, meta, comment)  # noqa: E731
        else:
            job = lambda: upload(secret, channel, self.content, meta, comment)  # noqa: E731
        in_background(job, self._shared, self)

    def _shared(self, permalink, error):
        if error is not None:
            self.status.setText(str(error))
            self.share_button.setEnabled(True)
            return
        self.permalink = permalink or ""
        self.accept()


def share_on_slack(content, meta, parent=None):
    """The tool's share(): set up first if needed, then the dialog; the
    link goes to the clipboard."""
    if credential()[0] is None:
        setup = SetupDialog(parent)
        try:
            if setup.exec() != QDialog.DialogCode.Accepted:
                return None
        finally:
            setup.deleteLater()
    dialog = ShareDialog(content, meta, parent)
    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        message = "Shared on Slack"
        if dialog.permalink:
            QGuiApplication.clipboard().setText(dialog.permalink)
            message += "; the link is on the clipboard"
        notifier = getattr(parent.window() if parent is not None else None, "notifier", None)
        if notifier is not None:
            notifier.send(message, share.CATEGORY)
        return dialog.permalink
    finally:
        dialog.deleteLater()


def register():
    share.register(NAME, LABEL, share_on_slack)
