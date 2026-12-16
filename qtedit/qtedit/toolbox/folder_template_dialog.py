"""folderTemplateProperties.xul: a folder template's name, its URL (a
folder or a ZIP, local or not, with pickers for local ones), author,
website and license."""
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QPushButton, QWidget)

NEW_NAME = "New Folder Template"


class FolderTemplateDialog(QDialog):
    def __init__(self, name=NEW_NAME, url="", author="", website="", license="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(name)
        self.resize(520, 0)
        form = QFormLayout(self)
        self.name_edit = QLineEdit(name)
        form.addRow("Name:", self.name_edit)
        self.url_edit = QLineEdit(url)
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.addWidget(self.url_edit, 1)
        folder_button = QPushButton("Folder..")
        folder_button.clicked.connect(self._pick_folder)
        row_layout.addWidget(folder_button)
        zip_button = QPushButton("ZIP..")
        zip_button.clicked.connect(self._pick_zip)
        row_layout.addWidget(zip_button)
        form.addRow("Value:", row)
        self.author_edit = QLineEdit(author)
        form.addRow("Author", self.author_edit)
        self.website_edit = QLineEdit(website)
        form.addRow("Website", self.website_edit)
        self.license_edit = QLineEdit(license)
        form.addRow("License", self.license_edit)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _start_dir(self):
        url = QUrl(self.url_edit.text())
        return url.toLocalFile() if url.isLocalFile() else ""

    def _pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Folder", self._start_dir())
        if path:
            self.url_edit.setText(QUrl.fromLocalFile(path).toString())

    def _pick_zip(self):
        path, _ = QFileDialog.getOpenFileName(self, "ZIP", self._start_dir(), "ZIP (*.zip)")
        if path:
            self.url_edit.setText(QUrl.fromLocalFile(path).toString())

    def values(self):
        return {"name": self.name_edit.text().strip(), "url": self.url_edit.text().strip(),
                "author": self.author_edit.text(), "website": self.website_edit.text(),
                "license": self.license_edit.text()}
