"""Project > New From Template > Create Komodo Language, after
src/modules/koextgen (createKoExtProject.js, koextgen_lib.js and its
setup.xul wizard) and the SDK's koext startlang / startcodeintel
(src/sdk/pylib/koextlib.py), whose templates in src/sdk/share are used
as they are.

The result is a Komodo language extension project: install.rdf and
chrome.manifest, a UDL lexer, the language service component, "New
File" templates, optionally the codeintel stubs, and the project
toolbox's Build/Reconfigure/... macros.
"""
import json
import os
import re
import string
import uuid

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWizard,
    QWizardPage,
)

from qtedit.icons import KOMODO_ROOT

SDK_SHARE = os.path.join(KOMODO_ROOT, "src", "sdk", "share")
RESOURCES = os.path.join(KOMODO_ROOT, "src", "modules", "koextgen", "content", "resources")
TARGET_PREF = "koextgen.target"
KOMODOLANG = "komodolang"

# setup.dtd
TITLE = "New Komodo Extension"
DOMAIN_DEFAULT = "yourdomain.org"
CUSTOMIZING = [
    ("components/ko*.py", "Controls the registration of the language within Komodo, provides the base "
                          "information about the language."),
    ("pylib/codeintel_*.py", "Provides code intelligence facilities, for code completion popups, calltips "
                             "and code browser information."),
    ("udl/*.udl", "The UDL files provide syntax highlighting (coloring) for your language, including "
                  "keyword, strings, numbers and comment styling."),
    ("templates/*", "The templates folder holds the custom language templates that are availalbe in "
                    "Komodo's New File from Template dialogs."),
]
LINE_COMMENTS = [  # (id, label, tooltip, commented-out marker in the templates)
    ("line_comment_slashslash", "//", "C-style one-line comments.", "#'//'"),
    ("line_comment_hash", "#", "Perl/Python one-line hash comments.", "#'#'"),
    ("line_comment_dashdash", "--", "SQL style one-line comments.", "#'--'"),
    ("line_comment_semicolan", ";", "Lisp style one-line comments.", "#';'"),
    ("line_comment_percent", "%", "Erlang style one-line comments.", "#'%'"),
]
BLOCK_COMMENTS = [
    ("block_comment_c", "/* ... */", "C-style block comments.", "#'/*'", "#('/*'"),
    ("block_comment_pascal", "(* ... *)", "Pascal-style block comments.", "#'(*'", "#('(*'"),
]
# createKoExtProject.js macroInfo: (file or code, name, from file)
MACROS = [
    ("build.js", "Build", True),
    ("reconfigure.js", "Reconfigure", True),
    ("buildandinstall.js", "Build and Install", True),
    ("ko.help.open('extensions.html');", "Docs - Extensions", False),
    ("ko.help.open('udl.html','sdk/');", "Docs - UDL", False),
    ("udl_visualize.py", "UDL Visualization", True),
]


class KoExtError(Exception):
    pass


def nice_name(name):
    """setup.xul get_nice_name."""
    return re.sub(r"\W", "_", name.strip()).lower()


def code_safe_lang(lang):
    """koextlib._code_safe_lang_from_lang."""
    return re.sub(r"[^-_.\w\d]+", "_", lang.replace("+", "P"))


def default_vars(project_path):
    """_createExtGenProject's data.vars, then setup()'s id and home page."""
    base = os.path.splitext(os.path.basename(project_path))[0]
    name = (base[:1].upper() + base[1:]) + " Language"
    ext_name = nice_name(name)
    return {
        "name": name,
        "version": "0.1",
        "description": "",
        "creator": "Me",
        "homepageURL": f"http://{DOMAIN_DEFAULT}/{ext_name}",
        "id": f"{ext_name}@{DOMAIN_DEFAULT}",
        "ext_name": ext_name,
    }


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def update_project(project_dir, target, ext_vars):
    """extensionLib.updateProject: the target's manifests with the
    %extension_*% variables filled in."""
    equivalents = {"creator": "author_name", "ext_name": "nice_name", "homepageURL": "homepage"}
    ext_vars = dict(ext_vars)
    ext_vars["name"] = re.sub(r"\W+", "", ext_vars["name"]).lower()
    ext_vars["id"] = ext_vars["id"].lower()
    replacements = {f"%extension_{equivalents.get(key, key)}%": value for key, value in ext_vars.items()}
    for fname in ("chrome.manifest", "chrome.p.manifest", "install.rdf"):
        content = _read(os.path.join(RESOURCES, target, fname))
        if not content:
            continue
        for pattern, value in replacements.items():
            content = content.replace(pattern, value)
        _write(os.path.join(project_dir, fname), content)


def is_ext_dir(path):
    return any(name.startswith("install.") and "rdf" in name for name in os.listdir(path))


def create_udl_lang_skel(base_dir, lang, ext=None, is_html_based=False, is_xml_based=False):
    """koextlib.create_udl_lang_skel (koext startlang). Returns the
    files it created."""
    if not is_ext_dir(base_dir):
        raise KoExtError(f"`{base_dir}' isn't an extension source dir: there is no 'install.rdf' file")
    if is_html_based and is_xml_based:
        raise KoExtError("a language cannot be both HTML- and XML-based")
    safe_lang = code_safe_lang(lang)
    created = []
    mainlex_path = os.path.join(base_dir, "udl", safe_lang.lower() + "-mainlex.udl")
    if not os.path.exists(mainlex_path):
        template = ("html_template.udl" if is_html_based else
                    "xml_template.udl" if is_xml_based else "ssl_template.udl")
        _write(mainlex_path, _read(os.path.join(SDK_SHARE, template)) % {"lang": lang})
        created.append(mainlex_path)

    lang_svc_path = os.path.join(base_dir, "components", f"ko{safe_lang}_UDL_Language.py")
    if not os.path.exists(lang_svc_path):
        if is_xml_based:
            base_module, base_class, families = "koXMLLanguageBase", "koXMLLanguageBase", {"M": "XML"}
        elif is_html_based:
            base_module, base_class, families = "koXMLLanguageBase", "koHTMLLanguageBase", \
                {"M": "HTML", "SSL": lang}
        else:
            base_module, base_class, families = "koUDLLanguageBase", "KoUDLLanguage", {"SSL": lang}
        values = {
            "lang": lang, "safe_lang": safe_lang, "guid": uuid.uuid4(),
            "default_ext_assign": "" if ext is None else f"defaultExtension = {ext!r}",
            "base_module": base_module, "base_class": base_class,
            "lang_from_udl_family": families,
        }
        _write(lang_svc_path, _read(os.path.join(SDK_SHARE, "koLANG_UDL_Language.py")) % values)
        created.append(lang_svc_path)

    if ext:
        for folder in ("All Languages", "Common"):
            path = os.path.join(base_dir, "templates", folder, safe_lang + ext)
            if not os.path.exists(path):
                _write(path, "")
                created.append(path)
    return created


def create_codeintel_lang_skel(base_dir, lang):
    """koextlib.create_codeintel_lang_skel (koext startcodeintel)."""
    if not is_ext_dir(base_dir):
        raise KoExtError(f"`{base_dir}' isn't an extension source dir: there is no 'install.rdf' file")
    safe_lang = code_safe_lang(lang)
    values = {"lang": lang, "safe_lang": safe_lang, "safe_lang_lower": safe_lang.lower(),
              "safe_lang_upper": safe_lang.upper()}
    created = []
    lang_path = os.path.join(base_dir, "pylib", f"codeintel_{safe_lang.lower()}.py")
    if not os.path.exists(lang_path):
        contents = _read(os.path.join(SDK_SHARE, "codeintel_LANG.py"))
        buffer_subclass, cile_subclass = "CitadelBuffer", "CileDriver"
        if os.path.exists(os.path.join(base_dir, "udl")):
            buffer_subclass, cile_subclass = "UDLBuffer", "UDLCILEDriver"
            contents = contents.replace("# LexerClass", """
from codeintel2.udl import UDLLexer
class ${safe_lang}Lexer(UDLLexer):
        lang = lang
""")
        _write(lang_path, string.Template(contents).safe_substitute(
            values, buffer_subclass=buffer_subclass, cile_subclass=cile_subclass))
        created.append(lang_path)
    cile_path = os.path.join(base_dir, "pylib", f"cile_{safe_lang.lower()}.py")
    if not os.path.exists(cile_path):
        _write(cile_path, string.Template(_read(os.path.join(SDK_SHARE, "cile_LANG.py"))).safe_substitute(values))
        created.append(cile_path)
    return created


def _add_keywords(content, keywords):
    if not keywords:
        return content
    return content.replace("# Keywords", '# Keywords\n        "' + '",\n        "'.join(keywords) + '"\n', 1)


def generate_language(project_dir, data):
    """generateKomodoLanguage (and enableCodeIntelForLanguage): the
    skeleton, then the keywords and the chosen comment styles."""
    lang = data["lang"]
    safe_lang = code_safe_lang(lang)
    create_udl_lang_skel(project_dir, lang, data["ext"], data.get("is_html_based", False),
                         data.get("is_xml_based", False))
    udl_path = os.path.join(project_dir, "udl", safe_lang.lower() + "-mainlex.udl")
    kolang_path = os.path.join(project_dir, "components", f"ko{safe_lang}_UDL_Language.py")
    udl = _add_keywords(_read(udl_path), data.get("keywords", []))
    kolang = _read(kolang_path)
    markers = [(c[3], None) for c in LINE_COMMENTS if data.get(c[0])]
    markers += [(c[3], c[4]) for c in BLOCK_COMMENTS if data.get(c[0])]
    for marker, marker2 in markers:
        for m in filter(None, (marker, marker2)):  # uncomment: drop the leading "#"
            udl = udl.replace(m, m[1:], 1)
            kolang = kolang.replace(m, m[1:], 1)
    _write(udl_path, udl)
    _write(kolang_path, kolang)

    if data.get("enable_codeintel"):
        create_codeintel_lang_skel(project_dir, lang)
        path = os.path.join(project_dir, "pylib", f"codeintel_{safe_lang.lower()}.py")
        content = _add_keywords(_read(path), data.get("keywords", []))
        if data.get("is_html_based"):
            for old, new in (('#m_lang = "HTML"', 'm_lang = "HTML"'), ("#css_lang = ", "css_lang  = "),
                             ("#csl_lang = ", "csl_lang = "), ("#tpl_lang = ", "tpl_lang = ")):
                content = content.replace(old, new, 1)
        elif data.get("is_xml_based"):
            content = content.replace('#m_lang = "XML"', 'm_lang = "XML"', 1)
        else:
            content = content.replace("#ssl_lang = ", "ssl_lang = ", 1)
        _write(path, content)


def add_project_macros(project_dir):
    """createFn's macroInfo: macros in the project toolbox (.komodotools),
    the folder Komodo reads a project's tools from."""
    from qtedit.toolbox import model as toolbox_model
    folder = os.path.join(project_dir, ".komodotools")
    os.makedirs(folder, exist_ok=True)
    paths = []
    for source, name, from_file in MACROS:
        value = _read(os.path.join(RESOURCES, source)) if from_file else source
        path = toolbox_model.create_item(folder, name, toolbox_model.MACRO, value)
        with open(path, encoding="utf-8") as f:
            item = json.load(f)
        item["rank"] = 100
        if source.endswith(".py"):
            item["language"] = "Python"
        else:
            item["language"] = "JavaScript"
            item["async"] = True
        with open(path, "w", encoding="utf-8") as f:
            json.dump(item, f, indent=2)
        paths.append(path)
    return paths


def create_language_project(project_dir, data):
    """createFn for the komodolang target."""
    update_project(project_dir, KOMODOLANG, data["vars"])
    generate_language(project_dir, data)
    add_project_macros(project_dir)


# -- setup.xul ------------------------------------------------------------

class _InfoPage(QWizardPage):
    """page1: Extension Information."""

    def __init__(self, ext_vars):
        super().__init__()
        self.setTitle("Extension Information")
        grid = QGridLayout(self)
        self.fields = {}
        row = 0
        for key, label in (("name", "Name:"), ("version", "Version:"), ("description", "Description:"),
                           ("creator", "Author:"), ("author-domain", "Domain:"),
                           ("homepageURL", "Home Page:")):
            field = QPlainTextEdit() if key == "description" else QLineEdit()
            if key == "description":
                field.setPlainText(ext_vars.get(key, ""))
                field.setFixedHeight(60)
            elif key == "author-domain":
                field.setText(ext_vars["id"].split("@", 1)[1] if "@" in ext_vars["id"] else DOMAIN_DEFAULT)
            else:
                field.setText(ext_vars.get(key, ""))
            grid.addWidget(QLabel(label), row, 0,
                           Qt.AlignmentFlag.AlignTop if key == "description" else Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(field, row, 1)
            self.fields[key] = field
            row += 1
        grid.addWidget(QLabel("Extension Id:"), row, 0)
        self.id_label = QLabel()
        font = self.id_label.font()
        font.setBold(True)
        self.id_label.setFont(font)
        grid.addWidget(self.id_label, row, 1)
        grid.setRowStretch(row + 1, 1)
        self.fields["name"].textChanged.connect(self.update_id)
        self.fields["author-domain"].textChanged.connect(self.update_id)
        self.update_id()

    def update_id(self):
        ext_name = nice_name(self.fields["name"].text())
        self.id_label.setText(f"{ext_name}@{self.fields['author-domain'].text()}")

    def values(self):
        result = {key: (field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text())
                  for key, field in self.fields.items() if key != "author-domain"}
        result["id"] = self.id_label.text()
        result["ext_name"] = nice_name(result["name"])
        return result


class _LanguagePage(QWizardPage):
    """page2: Language Settings."""

    def __init__(self):
        super().__init__()
        self.setTitle("Language Settings")
        layout = QVBoxLayout(self)
        grid = QGridLayout()
        self.lang = QLineEdit()
        self.lang.setPlaceholderText("Python")
        self.lang.setToolTip("The language name should begin with a capital letter.")
        self.ext = QLineEdit()
        self.ext.setPlaceholderText(".py")
        self.ext.setToolTip("Files with this extension will be associated to the above language name.")
        self.html_based = QCheckBox(" ")
        self.html_based.setToolTip("HTML based - like PHP, Django and Smarty. If unsure - leave unchecked.")
        self.xml_based = QCheckBox(" ")
        self.xml_based.setToolTip("XML based - like XSLT, XUL and MXML. If unsure - leave unchecked.")
        self.html_based.toggled.connect(lambda on: on and self.xml_based.setChecked(False))
        self.xml_based.toggled.connect(lambda on: on and self.html_based.setChecked(False))
        for row, (label, widget) in enumerate((("Language Name:", self.lang),
                                               ("Filename Extension:", self.ext),
                                               ("HTML based language", self.html_based),
                                               ("XML based language", self.xml_based))):
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(widget, row, 1)
        layout.addLayout(grid)

        self.checks = {}
        comments = QHBoxLayout()
        for caption, entries in (("Line Comments", LINE_COMMENTS), ("Block Comments", BLOCK_COMMENTS)):
            box = QGroupBox(caption)
            box_layout = QVBoxLayout(box)
            for entry in entries:
                check = QCheckBox(entry[1])
                check.setToolTip(entry[2])
                box_layout.addWidget(check)
                self.checks[entry[0]] = check
            box_layout.addStretch(1)
            comments.addWidget(box)
        layout.addLayout(comments)

        keywords_box = QGroupBox("Keywords")
        keywords_layout = QVBoxLayout(keywords_box)
        self.keywords = QPlainTextEdit()
        self.keywords.setPlaceholderText("Separate the keywords using spaces")
        self.keywords.setToolTip("Keywords are special identifiers for a programming language. "
                                 "Examples are 'import' for Python, or 'int' for C.")
        self.keywords.setFixedHeight(80)
        keywords_layout.addWidget(self.keywords)
        layout.addWidget(keywords_box)

        codeintel_box = QGroupBox("Code Intelligence")
        codeintel_layout = QVBoxLayout(codeintel_box)
        self.codeintel = QCheckBox("Enable Code Intelligence")
        self.codeintel.setToolTip("Code Intelligence will be enabled and provide completions for the "
                                  "above keywords.")
        codeintel_layout.addWidget(self.codeintel)
        layout.addWidget(codeintel_box)

    def validatePage(self):
        """validate_page2."""
        if not self.lang.text().strip():
            QMessageBox.warning(self, TITLE, "You must define a language name")
            return False
        if not self.ext.text().strip():
            QMessageBox.warning(self, TITLE, "You must define a filename extension")
            return False
        return True

    def values(self):
        data = {"lang": self.lang.text().strip(), "ext": self.ext.text().strip(),
                "is_html_based": self.html_based.isChecked(), "is_xml_based": self.xml_based.isChecked(),
                "keywords": self.keywords.toPlainText().split(),
                "enable_codeintel": self.codeintel.isChecked()}
        data.update({key: check.isChecked() for key, check in self.checks.items()})
        return data


class _AboutPage(QWizardPage):
    """page3: building, installing and customizing it."""

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        for caption, text in (
                ("Building it", 'After creating the extension, you can use the "Build" button in the bottom '
                                "of the Komodo toolbox (in the right pane) to build the extension (.xpi) file."),
                ("Installing it", "Once the xpi file is built, you can open (double-click) it from Places "
                                  "which will start the installation process.")):
            box = QGroupBox(caption)
            box_layout = QVBoxLayout(box)
            label = QLabel(text)
            label.setWordWrap(True)
            box_layout.addWidget(label)
            layout.addWidget(box)
        box = QGroupBox("Customizing it")
        box_layout = QVBoxLayout(box)
        intro = QLabel("You can customize the behaviour of your extension by modifing the project files and "
                       "then re-building and re-installing the add-on.")
        intro.setWordWrap(True)
        box_layout.addWidget(intro)
        for pattern, text in CUSTOMIZING:
            title = QLabel(pattern)
            font = title.font()
            font.setBold(True)
            title.setFont(font)
            box_layout.addWidget(title)
            description = QLabel(text)
            description.setWordWrap(True)
            description.setContentsMargins(20, 0, 0, 0)
            box_layout.addWidget(description)
        layout.addWidget(box)
        layout.addStretch(1)


class ExtGenWizard(QWizard):
    """chrome://koextgen/content/resources/setup.xul for komodolang."""

    def __init__(self, ext_vars, parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setWizardStyle(QWizard.WizardStyle.ClassicStyle)
        self.resize(600, 600)
        self.setButtonText(QWizard.WizardButton.FinishButton, "Save")
        self.setButtonText(QWizard.WizardButton.CancelButton, "Cancel")
        self.info_page = _InfoPage(ext_vars)
        self.language_page = _LanguagePage()
        self.addPage(self.info_page)
        self.addPage(self.language_page)
        self.addPage(_AboutPage())

    def data(self):
        """onWizardFinish's data."""
        data = self.language_page.values()
        data["vars"] = self.info_page.values()
        return data
