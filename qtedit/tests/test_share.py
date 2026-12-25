import json
import os
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from qtedit import diff_view, main_window, server_passwords, share, share_slack, side_buttons, tail  # noqa: E402
from qtedit.editor import CodeEditor  # noqa: E402

_app = QApplication.instance() or QApplication([])


class FakeKeyring:
    def __init__(self):
        self.store = {}

    def get_password(self, service, key):
        return self.store.get((service, key))

    def set_password(self, service, key, value):
        self.store[(service, key)] = value

    def delete_password(self, service, key):
        self.store.pop((service, key), None)


def wait_for(condition, seconds=3):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        _app.processEvents()
        time.sleep(0.01)
    return condition()


class Recorder:
    """share_slack._http: answers by URL, remembers the requests."""

    def __init__(self, answers):
        self.answers = answers
        self.requests = []

    def __call__(self, url, data=None, headers=None, method=None):
        self.requests.append((url, data, headers or {}, method))
        for prefix, answer in self.answers:
            if url.startswith(prefix):
                return answer() if callable(answer) else answer
        raise AssertionError(f"unexpected request {url}")


class RegistryTestCase(unittest.TestCase):
    def test_menu_items_and_empty_content(self):
        shared, messages = [], []
        with mock.patch.dict(share.MODULES, {"t": share.ShareModule("t", "Test", lambda *a: shared.append(a))},
                             clear=True):
            items = share.menu_items(lambda: "", {"title": "x"}, message=messages.append)
            self.assertEqual([label for label, _ in items], ["Test"])
            items[0][1]()
            self.assertEqual((shared, messages), ([], ["Your file is empty"]))
            share.menu_items(lambda: "code", lambda: {"title": "x"})[0][1]()
        self.assertEqual(shared, [("code", {"title": "x"}, None)])

    def test_editor_content(self):
        editor = CodeEditor()
        self.addCleanup(editor.deleteLater)
        editor.setText("one two")
        self.assertEqual(share.editor_content(editor), "one two")
        editor.setSelection(3, 0)
        self.assertEqual(share.editor_content(editor), "one")


class SlackApiTestCase(unittest.TestCase):
    def setUp(self):
        self.keyring = FakeKeyring()
        patcher = mock.patch.object(server_passwords, "_keyring", return_value=self.keyring)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(share_slack._session.clear)

    def test_credentials_in_the_keyring(self):
        self.assertEqual(share_slack.credential(), (None, None))
        self.assertTrue(share_slack.set_credential(share_slack.TOKEN, "xoxb-1"))
        self.assertEqual(share_slack.credential(), ("token", "xoxb-1"))
        share_slack.set_credential(share_slack.WEBHOOK, "https://hooks.slack.com/x")
        self.assertEqual(share_slack.credential(), ("webhook", "https://hooks.slack.com/x"))
        self.assertNotIn(("qtedit slack", "token"), self.keyring.store)
        share_slack.clear_credential()
        self.assertEqual(share_slack.credential(), (None, None))

    def test_session_only_without_keyring(self):
        with mock.patch.object(server_passwords, "_keyring", return_value=None):
            self.assertFalse(share_slack.set_credential(share_slack.TOKEN, "xoxb-2"))
            self.assertEqual(share_slack.credential(), ("token", "xoxb-2"))

    def test_upload_uses_the_external_upload_api(self):
        http = Recorder([
            ("https://slack.com/api/files.getUploadURLExternal",
             (200, json.dumps({"ok": True, "upload_url": "https://files.slack.com/up/1", "file_id": "F1"}))),
            ("https://files.slack.com/up/1", (200, "OK - 4")),
            ("https://slack.com/api/files.completeUploadExternal",
             (200, json.dumps({"ok": True, "files": [{"id": "F1", "permalink": "https://x.slack.com/f/F1"}]}))),
        ])
        with mock.patch.object(share_slack, "_http", http):
            link = share_slack.upload("xoxb-1", "C1", "héllo", {"title": "a.py"}, "look")
        self.assertEqual(link, "https://x.slack.com/f/F1")
        first, upload, complete = http.requests
        self.assertEqual(first[2]["Authorization"], "Bearer xoxb-1")
        self.assertIn(b"filename=a.py", first[1])
        self.assertIn(b"length=6", first[1])
        self.assertEqual(upload[1], "héllo".encode("utf-8"))
        self.assertIn(b"channel_id=C1", complete[1])
        self.assertIn(b"initial_comment=look", complete[1])

    def test_channels_follow_the_cursor(self):
        pages = iter([{"ok": True, "channels": [{"id": "C2", "name": "zeta"}],
                       "response_metadata": {"next_cursor": "next"}},
                      {"ok": True, "channels": [{"id": "C1", "name": "Alpha"}], "response_metadata": {}}])
        http = Recorder([("https://slack.com/api/conversations.list", lambda: (200, json.dumps(next(pages))))])
        with mock.patch.object(share_slack, "_http", http):
            self.assertEqual(share_slack.channels("xoxb-1"), [("C1", "Alpha"), ("C2", "zeta")])
        self.assertIn("cursor=next", http.requests[1][0])

    def test_errors_explained(self):
        http = Recorder([("https://slack.com/api/", (200, json.dumps({"ok": False, "error": "not_in_channel"})))])
        with mock.patch.object(share_slack, "_http", http), self.assertRaises(share_slack.SlackError) as cm:
            share_slack.api("files.completeUploadExternal", "xoxb-1", post=True)
        self.assertIn("invite", str(cm.exception))

    def test_webhook_text_and_file_names(self):
        text = share_slack.webhook_text("x = 1", {"title": "a.py"}, "see")
        self.assertEqual(text, "*a.py*\nsee\n```\nx = 1\n```")
        long_text = share_slack.webhook_text("y" * 50000, {"title": "t"})
        self.assertLessEqual(len(long_text), share_slack.MAX_TEXT)
        self.assertIn("(truncated)", long_text)
        self.assertEqual(share_slack.file_name({"title": "Changeset of a.py", "language": "diff"}),
                         "Changeset of a.py")
        self.assertEqual(share_slack.file_name({"title": "Diff", "language": "diff"}), "Diff.diff")
        self.assertEqual(share_slack.file_name({"title": "Untitled-1"}), "Untitled-1.txt")


class SlackDialogTestCase(unittest.TestCase):
    def setUp(self):
        self.keyring = FakeKeyring()
        patcher = mock.patch.object(server_passwords, "_keyring", return_value=self.keyring)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(share_slack._session.clear)

    def test_webhook_share(self):
        share_slack.set_credential(share_slack.WEBHOOK, "https://hooks.slack.com/services/T/B/x")
        http = Recorder([("https://hooks.slack.com/", (200, "ok"))])
        with mock.patch.object(share_slack, "_http", http):
            dialog = share_slack.ShareDialog("code", {"title": "a.py"})
            self.addCleanup(dialog.deleteLater)
            self.assertFalse(dialog.channel.isEnabled())
            dialog.comment.setText("hi")
            dialog.share()
            self.assertTrue(wait_for(lambda: dialog.result() == QDialog.DialogCode.Accepted))
        body = json.loads(http.requests[0][1])
        self.assertEqual(body["text"], "*a.py*\nhi\n```\ncode\n```")

    def test_token_share_picks_a_channel(self):
        share_slack.set_credential(share_slack.TOKEN, "xoxb-1")
        http = Recorder([
            ("https://slack.com/api/conversations.list",
             (200, json.dumps({"ok": True, "channels": [{"id": "C9", "name": "dev"}]}))),
            ("https://slack.com/api/files.getUploadURLExternal",
             (200, json.dumps({"ok": True, "upload_url": "https://files.slack.com/u", "file_id": "F"}))),
            ("https://files.slack.com/u", (200, "OK")),
            ("https://slack.com/api/files.completeUploadExternal",
             (200, json.dumps({"ok": True, "files": [{"id": "F", "permalink": "https://p"}]}))),
        ])
        with mock.patch.object(share_slack, "_http", http):
            dialog = share_slack.ShareDialog("code", {"title": "a.py"})
            self.addCleanup(dialog.deleteLater)
            self.assertTrue(wait_for(lambda: dialog.share_button.isEnabled()))
            self.assertEqual(dialog.channel.currentText(), "#dev")
            dialog.share()
            self.assertTrue(wait_for(lambda: dialog.result() == QDialog.DialogCode.Accepted))
        self.assertEqual(dialog.permalink, "https://p")
        self.assertIn(b"channel_id=C9", http.requests[-1][1])

    def test_errors_stay_in_the_dialog(self):
        share_slack.set_credential(share_slack.TOKEN, "xoxb-bad")
        http = Recorder([("https://slack.com/api/", (200, json.dumps({"ok": False, "error": "invalid_auth"})))])
        with mock.patch.object(share_slack, "_http", http):
            dialog = share_slack.ShareDialog("code", {"title": "a.py"})
            self.addCleanup(dialog.deleteLater)
            self.assertTrue(wait_for(lambda: "token" in dialog.status.text()))
        self.assertFalse(dialog.share_button.isEnabled())

    def test_setup_checks_the_input(self):
        dialog = share_slack.SetupDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.webhook_radio.setChecked(True)
        dialog.secret.setText("https://example.com/hook")
        dialog.accept()
        self.assertIn("hooks.slack.com", dialog.status.text())
        dialog.secret.setText("https://hooks.slack.com/services/T/B/x")
        dialog.accept()
        self.assertEqual(share_slack.credential()[0], "webhook")
        dialog.remove()
        self.assertEqual(share_slack.credential(), (None, None))


class PlacesTestCase(unittest.TestCase):
    """Where Share shows: editor context menu, side button, diff and log
    windows (Track Changes: test_builtin_addons)."""

    def setUp(self):
        self.shared = []
        patcher = mock.patch.dict(share.MODULES, {"t": share.ShareModule(
            "t", "Test", lambda *a: self.shared.append(a))}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_slack_is_the_registered_tool(self):
        share.MODULES.clear()
        share_slack.register()
        self.assertEqual([m.label for m in share.MODULES.values()], ["Slack"])

    def test_editor_menu_and_side_button(self):
        window = main_window.MainWindow()
        self.addCleanup(lambda: (window.close_without_asking(), window.deleteLater()))
        window.new_file()
        editor = window._editor()
        editor.setText("abc def")
        menus = []
        build = window._menu_builder.context_menu

        def context_menu(*args, **kw):
            menu = build(*args, **kw)
            menu.exec = lambda *a: None
            menus.append(menu)
            return menu
        with mock.patch.object(window._menu_builder, "context_menu", context_menu):
            window._show_editor_context_menu(editor, editor.rect().center())
        share_menu = next(a.menu() for a in menus[0].actions() if a.text() == "Share ..")
        next(a for a in share_menu.actions() if a.text() == "Test").trigger()
        self.assertEqual(self.shared[0][0], "abc def")
        self.assertEqual(self.shared[0][1]["title"], window.tabs.tabText(window.tabs.indexOf(editor)))
        self.assertTrue(side_buttons.share_enabled(window))
        items = side_buttons.share_menuitems(window)
        self.assertIn("Test", [i["label"] for i in items])

    def test_diff_window(self):
        window = diff_view.DiffWindow("--- a\n+++ b\n@@ -1 +1 @@\n-x\n+y\n", "My Diff")
        self.addCleanup(window.deleteLater)
        menu = window.build_context_menu()
        share_menu = next(a.menu() for a in menu.actions() if a.text() == "Share")
        share_menu.actions()[0].trigger()
        self.assertIn("+y", self.shared[0][0])
        self.assertEqual(self.shared[0][1], {"title": "My Diff", "language": "diff"})

    def test_log_window(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("line 1\nline 2\n")
        self.addCleanup(os.remove, f.name)
        window = tail.TailWindow(f.name)
        self.addCleanup(window.deleteLater)
        menu = window.build_context_menu()
        self.assertEqual([a.text() for a in menu.actions() if a.text()][:2], ["Copy", "Select All"])
        share_menu = next(a.menu() for a in menu.actions() if a.text() == "Share")
        share_menu.actions()[0].trigger()
        self.assertEqual(self.shared[0][0], "line 1\nline 2\n")
        self.assertEqual(self.shared[0][1]["language"], "text")


if __name__ == "__main__":
    unittest.main()
