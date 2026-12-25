"""Microsoft's JavaScript debugger (vscode-js-debug, MIT licensed), the
debug adapter for Node.js: downloaded once, on the first Node.js debug
session, into qtedit's data directory.

The release is pinned with its SHA-256, so what runs is what was
checked; installing a newer one means changing VERSION and SHA256.
The archive is unpacked into a fresh directory, without links or paths
outside it, and moved into place when complete.
"""

import hashlib
import os
import shutil
import tarfile
import tempfile

from PySide6.QtCore import QStandardPaths

from qtedit import userdata

VERSION = "1.151.0"
SHA256 = "e106f4b93e28240a6d02587709c9b243b866f0fa4a2db3fc44d6e7f69bef27d4"
URL = (f"https://github.com/microsoft/vscode-js-debug/releases/download/v{VERSION}/"
       f"js-debug-dap-v{VERSION}.tar.gz")
SIZE_TEXT = "1.3 MB"
SERVER = os.path.join("js-debug", "src", "dapDebugServer.js")

# Tests point this at an unpacked copy (QTEDIT_JS_DEBUG: the directory
# that holds js-debug/).
ENV_OVERRIDE = "QTEDIT_JS_DEBUG"


class InstallError(Exception):
    pass


def install_dir():
    data = userdata.location(QStandardPaths.StandardLocation.AppDataLocation)
    return os.path.join(data, "js-debug", VERSION)


def server_script():
    """dapDebugServer.js of the installed release, or None."""
    for base in (os.environ.get(ENV_OVERRIDE), install_dir()):
        if base:
            path = os.path.join(base, SERVER)
            if os.path.isfile(path):
                return path
    return None


def installed():
    return server_script() is not None


def install_archive(data):
    """Checks the downloaded archive and unpacks it into install_dir().
    Raises InstallError."""
    digest = hashlib.sha256(data).hexdigest()
    if digest != SHA256:
        raise InstallError(f"the download's checksum is wrong ({digest})")
    target = install_dir()
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    staging = tempfile.mkdtemp(prefix=".js-debug-", dir=parent)
    try:
        archive_path = os.path.join(staging, "archive.tar.gz")
        with open(archive_path, "wb") as f:
            f.write(data)
        unpacked = os.path.join(staging, "unpacked")
        os.makedirs(unpacked)
        if not hasattr(tarfile, "data_filter"):
            raise InstallError("this Python can't unpack archives safely (3.11.4 or later can)")
        try:
            with tarfile.open(archive_path, "r:gz") as archive:
                # "data": no links out, no absolute paths, no devices.
                archive.extractall(unpacked, filter="data")
        except (tarfile.TarError, OSError) as error:
            raise InstallError(f"the archive could not be unpacked: {error}") from error
        if not os.path.isfile(os.path.join(unpacked, SERVER)):
            raise InstallError("the archive has no js-debug/src/dapDebugServer.js")
        if os.path.isdir(target):
            shutil.rmtree(target)
        os.replace(unpacked, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return os.path.join(target, SERVER)


def download(parent=None):
    """Downloads and installs the release with a progress dialog; the
    path of the server script, or None (cancelled or failed, said in a
    message box)."""
    from PySide6.QtCore import QEventLoop, QUrl
    from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
    from PySide6.QtWidgets import QMessageBox, QProgressDialog

    manager = QNetworkAccessManager(parent)
    request = QNetworkRequest(QUrl(URL))
    request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                         QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy)
    reply = manager.get(request)
    progress = QProgressDialog(f"Downloading js-debug {VERSION}...", "Cancel", 0, 0, parent)
    progress.setWindowTitle("Node.js Debugging")
    progress.setMinimumDuration(0)
    loop = QEventLoop()

    def on_progress(received, total):
        if total > 0:
            progress.setMaximum(total)
            progress.setValue(received)
    reply.downloadProgress.connect(on_progress)
    reply.finished.connect(loop.quit)
    progress.canceled.connect(reply.abort)
    progress.show()
    loop.exec()
    progress.close()
    try:
        if reply.error() == QNetworkReply.NetworkError.OperationCanceledError:
            return None
        if reply.error() != QNetworkReply.NetworkError.NoError:
            raise InstallError(reply.errorString())
        return install_archive(bytes(reply.readAll()))
    except InstallError as error:
        QMessageBox.warning(parent, "Node.js Debugging", f"js-debug could not be installed: {error}.")
        return None
    finally:
        reply.deleteLater()
        manager.deleteLater()


def offer(parent=None):
    """Asks before downloading (the first Node.js debug session); the
    server script's path, or None."""
    from PySide6.QtWidgets import QMessageBox
    answer = QMessageBox.question(
        parent, "Node.js Debugging",
        f"Debugging Node.js needs Microsoft's JavaScript debugger (js-debug {VERSION}, "
        f"{SIZE_TEXT}, MIT license), which is downloaded once from GitHub.\n\nDownload it now?")
    if answer != QMessageBox.StandardButton.Yes:
        return None
    return download(parent)
