#!/usr/bin/env python3
"""Snapshot Komodo's Preferences dialog into qtedit/qtedit/skin/komodo12/:

- prefs_ui.json: the category trees of pref.xul and project.xul (labels,
  panel URLs, help tags, "advanced" flags) and every panel's XUL, overlays applied and
  entities resolved, as nested {"tag", "attrs", "text", "children"}.
- prefs_defaults.json: the scalar default prefs (lib/support/prefs.xml).

Dev-time tool, like extract_komodo_menus.py, whose chrome registry and
overlay handling it reuses. Inline <script>s and on* handlers are left
out: what they do is ported by hand in qtedit/prefs_panels.py.

    python3 qtedit/tools/extract_komodo_prefs.py [--komodo ~/.komodo]
"""
import argparse
import json
import os
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from extract_komodo_menus import ChromeRegistry, Document  # noqa: E402

OUT_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qtedit", "skin", "komodo12",
)
PREF_WINDOW = "chrome://komodo/content/pref/pref.xul"
# File > Properties and Project > Project Preferences (peFile.fileProperties).
PROJECT_WINDOW = "chrome://komodo/content/pref/project.xul"
_SKIPPED_TAGS = {"script", "stringbundleset", "stringbundle", "keyset", "commandset", "broadcasterset"}


def serialize(elem):
    node = {"tag": elem.tag}
    attrs = {k: v for k, v in elem.attrib.items()
             if not k.startswith("on") and "}" not in k and not k.startswith("xmlns")}
    if attrs:
        node["attrs"] = attrs
    text = (elem.text or "").strip()
    if text:
        node["text"] = " ".join(text.split())
    children = [serialize(c) for c in elem if isinstance(c.tag, str) and c.tag not in _SKIPPED_TAGS]
    if children:
        node["children"] = children
    return node


def category_tree(treechildren):
    items = []
    for item in treechildren:
        if item.tag != "treeitem":
            continue
        cell = item.find("treerow/treecell")
        if cell is None:
            continue
        entry = {
            "id": item.get("id"),
            "label": cell.get("label", ""),
            "url": cell.get("url"),
            "helptag": cell.get("helptag"),
        }
        if item.get("advanced") == "true" or "advanced" in (item.get("class") or "").split():
            entry["advanced"] = True
        if item.get("hidden") == "true":
            entry["hidden"] = True
        children = item.find("treechildren")
        if children is not None:
            entry["children"] = category_tree(children)
        items.append(entry)
    return items


def panel_urls(items):
    for item in items:
        if item.get("url"):
            yield item["url"]
        yield from panel_urls(item.get("children", []))


def load_defaults(path):
    defaults = {}
    root = ET.parse(path).getroot()
    for elem in root:
        name = elem.get("id")
        text = elem.text or ""
        if elem.tag == "boolean":
            # koXMLPrefs._convert_boolean: a number, else "true"/"false"
            try:
                defaults[name] = bool(int(text.strip()))
            except ValueError:
                defaults[name] = text.strip().lower() == "true"
        elif elem.tag == "long":
            defaults[name] = int(text.strip() or 0)
        elif elem.tag == "double":
            defaults[name] = float(text.strip() or 0)
        elif elem.tag == "string":
            defaults[name] = text
    return defaults


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--komodo", default=os.path.expanduser("~/.komodo"))
    parser.add_argument("--out-dir", default=OUT_DIR)
    args = parser.parse_args()

    registry = ChromeRegistry(os.path.join(args.komodo, "lib", "mozilla"))
    window = Document(registry, PREF_WINDOW)
    tree = category_tree(window.ids["panelChildren"])
    project_tree = category_tree(Document(registry, PROJECT_WINDOW).ids["panelChildren"])
    panels = {}
    for url in list(panel_urls(tree)) + list(panel_urls(project_tree)):
        if url in panels:
            continue
        try:
            panels[url] = serialize(Document(registry, url).root)
        except (KeyError, OSError, ET.ParseError) as exc:
            print(f"skipping panel {url}: {exc}", file=sys.stderr)
    snapshot = {
        "source": f"{args.komodo} ({PREF_WINDOW} + overlays)",
        "tree": tree,
        "project_tree": project_tree,
        "panels": panels,
    }
    with open(os.path.join(args.out_dir, "prefs_ui.json"), "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=1, ensure_ascii=False)
        f.write("\n")
    defaults = load_defaults(os.path.join(args.komodo, "lib", "support", "prefs.xml"))
    with open(os.path.join(args.out_dir, "prefs_defaults.json"), "w", encoding="utf-8") as f:
        json.dump(dict(sorted(defaults.items())), f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"{len(panels)} panels, {len(defaults)} default prefs")


if __name__ == "__main__":
    main()
