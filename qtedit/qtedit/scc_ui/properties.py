"""Komodo IDE's scc-properties.xul: the Source Code Control page of the
file and project properties (project.p.xul's sccProperties, under
fileProperties after Mapped URIs). It shows, read only, the file's
name, its source code control system, status and the depot and local
revisions; a revision row is hidden when there is none ("?" or empty).
For a project it is the project file's.

Komodo bugs not copied:
- the Name field stayed empty for a file without source code control
  (it was only filled in with a system); it now always shows the name.
"""
from PySide6.QtCore import QObject

from qtedit.prefs_panels import PANEL_SCRIPTS, register_child_panel

URL = "chrome://komodo/content/pref/scc-properties.xul"
ENTRY = {"id": "sccProperties", "label": "Source Code Control", "url": URL,
         "helptag": "source_code_control_preferences"}
NA = "N/A"
SYSTEM_NAMES = {"p4": "Perforce", "cvs": "CVS", "svn": "Subversion", "git": "Git", "hg": "Mercurial",
                "bzr": "Bazaar", "svn_remote": "Subversion"}


def _el(tag, attrs=None, children=None):
    node = {"tag": tag, "attrs": dict(attrs or {})}
    if children:
        node["children"] = children
    return node


def _row(label, element_id, row_id=None):
    return _el("row", {"align": "center"}, [
        _el("label", {"id": (row_id or element_id) + "-label", "value": label}),
        _el("label", {"id": element_id, "value": NA, "crop": "middle"}),
    ])


def node():
    return _el("window", {"id": "scc-properties-window", "orient": "vertical"}, [
        _el("groupbox", {"id": "scc-properties-groupbox", "orient": "vertical"}, [
            _el("caption", {"label": "Source Code Control Properties"}),
            _el("grid", {"flex": "1"}, [
                _el("columns", {}, [_el("column", {"style": "min-width: 90px;"}), _el("column", {"flex": "1"})]),
                _el("rows", {}, [
                    _el("row", {"align": "center"}, [
                        _el("label", {"value": "Name:"}),
                        _el("textbox", {"id": "scc-name", "readonly": "true", "flex": "1"}),
                    ]),
                    _el("separator", {"class": "thin"}),
                    _row("SCC System:", "scc-type"),
                    _row("Status:", "scc-status"),
                    _row("Depot Revision:", "scc-depotRevision"),
                    _row("Local Revision:", "scc-localRevision"),
                ]),
            ]),
        ]),
    ])


def system_name(scc_type):
    return SYSTEM_NAMES.get(scc_type, scc_type)


def file_path(context):
    """parent.part.getFile() (the project's file), else the view's."""
    project = context.get("project")
    if context.get("kind") == "project" and project is not None:
        return getattr(project, "path", None)
    view = context.get("view")
    return getattr(view, "filepath", None) if view is not None else None


class SccPropertiesScript(QObject):
    """scc-properties.xul's OnPreferencePageLoading."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel

    def info(self, path):
        from qtedit.scc_ui.service import service
        return service().info(path) if path else None

    def loaded(self):
        import os
        e = self.panel.elements
        path = file_path(getattr(self.panel, "context", None) or {})
        name = e.get("scc-name")
        if name is not None:
            name.setText(os.path.basename(path) if path else "")
            name.setReadOnly(True)
        info = self.info(path) or {}
        scc_type = info.get("sccType") or ""
        if not scc_type:
            return
        e["scc-type"].setText(system_name(scc_type))
        e["scc-status"].setText(info.get("sccAction") or info.get("sccStatus") or NA)
        for key, element_id in (("sccDepotRevision", "scc-depotRevision"), ("sccLocalRevision", "scc-localRevision")):
            value = info.get(key) or ""
            shown = bool(value) and value != "?"
            e[element_id].setText(value if shown else NA)
            e[element_id].setVisible(shown)
            label = e.get(element_id + "-label")
            if label is not None:
                label.setVisible(shown)

    def changes(self, prefs):
        return {}


def register():
    PANEL_SCRIPTS[URL] = SccPropertiesScript
    register_child_panel(dict(ENTRY), node(), ["fileProperties"], after="mappedURIsItem", tree="project_tree")
