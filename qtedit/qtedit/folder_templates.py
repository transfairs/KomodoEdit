"""peFolderTemplate.js: folder templates, toolbox items (type
"folder_template") whose value is the URL of a folder or a ZIP file. Using
one copies the folder (or unpacks the ZIP) into a folder chosen, and
"New Template from this Folder" copies a folder below the profile's
folder-templates directory and adds a tool for it.
"""
import os
import re
import shutil
import tempfile
import urllib.parse
import zipfile

from PySide6.QtCore import QUrl

FOLDER_TEMPLATE = "folder_template"
UNPACK_PROMPT = "Select unpack location. Conflicting files will be overwritten."


class TemplateError(Exception):
    """A message for an alert, as peFolderTemplate.js shows them."""


def item_data(name, url, author="", website="", license=""):  # noqa: A002  (Komodo's attribute)
    """addFolderTemplate / createFolderTemplateFromDir's attributes."""
    return {"name": name, "type": FOLDER_TEMPLATE, "value": [url], "language": "Text",
            "author": author, "license": license, "website": website}


def unique_target(templates_dir, name):
    """createFolderTemplateFromDir: <dir>/<name>, else <name>-1, -2..."""
    target = os.path.join(templates_dir, name)
    count = 1
    while os.path.exists(target):
        target = os.path.join(templates_dir, f"{name}-{count}")
        count += 1
    return target


def copytree(path, target):
    """koUtils._doCopytree: `path`'s contents into `target`, which may
    exist; files already there are overwritten."""
    if os.path.isdir(path):
        os.makedirs(target, exist_ok=True)
        for name in os.listdir(path):
            copytree(os.path.join(path, name), os.path.join(target, name))
    else:
        shutil.copyfile(path, target)


def create_from_dir(directory, templates_dir, name):
    """createFolderTemplateFromDir: a copy of `directory`; its URL."""
    if not os.path.isdir(directory):
        raise TemplateError("Invalid location: " + directory)
    target = unique_target(templates_dir, name)
    try:
        copytree(directory, target)
    except OSError as exc:
        raise TemplateError("Copying failed with message: " + str(exc)) from exc
    return QUrl.fromLocalFile(target).toString()


def _inside(target, path):
    target = os.path.realpath(target)
    return os.path.realpath(path).startswith(target + os.sep)


def unzip(path, subfolder, target):
    """koUtils._unzip: the files below `subfolder/` in the archive (by
    default the folder named like the ZIP), else all of it, into
    `target`. Unlike Komodo, nothing is written outside `target`."""
    if not subfolder:
        subfolder = os.path.splitext(os.path.basename(path))[0]
    prefix = subfolder + "/"
    try:
        with zipfile.ZipFile(path) as archive:
            members = [m for m in archive.infolist() if m.filename.startswith(prefix)]
            if not members:
                for member in archive.infolist():
                    if not _inside(target, os.path.join(target, member.filename)):
                        raise TemplateError("Unzipping failed with message: unsafe path " + member.filename)
                archive.extractall(target)
                return
            for member in members:
                relative = member.filename[len(prefix):]
                if not relative:
                    continue
                destination = os.path.join(target, *relative.split("/"))
                if not _inside(target, destination):
                    raise TemplateError("Unzipping failed with message: unsafe path " + member.filename)
                if member.is_dir():
                    os.makedirs(destination, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(destination), exist_ok=True)
                with archive.open(member) as source, open(destination, "wb") as out:
                    shutil.copyfileobj(source, out)
    except (OSError, zipfile.BadZipFile) as exc:
        raise TemplateError("Unzipping failed with message: " + str(exc)) from exc


def github_subfolder(url):
    """_useUrl: GitHub's archive ZIPs hold a <repo>-<branch> folder."""
    parsed = urllib.parse.urlparse(url)
    if parsed.netloc != "github.com":
        return ""
    match = re.search(r"([\w.\-]+)/archive/([\w.\-]+)\.zip", parsed.path)
    return f"{match.group(1)}-{match.group(2)}" if match else ""


def use(url, target, fetch):
    """useFolderTemplate after the target was chosen. `fetch(url)` gives
    the bytes of a ZIP that is not local."""
    qurl = QUrl(url)
    # os.path.isabs: QUrl takes the drive of C:\... for a scheme.
    if os.path.isabs(url) or qurl.isLocalFile() or not qurl.scheme():
        path = qurl.toLocalFile() if qurl.isLocalFile() and not os.path.isabs(url) else url
        if not path:
            raise TemplateError("Could not resolve path for: " + url)
        if not os.path.exists(path):
            raise TemplateError("Local path does not exist: " + path)
        if os.path.isfile(path):
            unzip(path, "", target)
            return
        try:
            copytree(path, target)
        except OSError as exc:
            raise TemplateError("Copying failed with message: " + str(exc)) from exc
        return
    if qurl.scheme() not in ("http", "https"):
        raise TemplateError("Could not resolve path for: " + url)
    try:
        data = fetch(url)
    except Exception as exc:  # noqa: BLE001  any download failure is reported
        raise TemplateError("Download of folder template failed with message: " + str(exc)) from exc
    name = os.path.basename(urllib.parse.urlparse(url).path) or "template.zip"
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, name)
        with open(path, "wb") as f:
            f.write(data)
        unzip(path, github_subfolder(url), target)
