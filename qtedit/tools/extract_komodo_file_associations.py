#!/usr/bin/env python3
"""Snapshot Komodo's file associations into
qtedit/qtedit/skin/komodo12/file_associations.json.

Dev-time tool, run against an installed Komodo (default ~/.komodo). It
collects what koLanguageRegistryService (src/languages/koLanguage.py)
reads at startup:

- the 'factoryFileAssociations' pref from lib/support/prefs.xml
- every `category komodo-language-info <lang> <json>` manifest line (in
  .manifest files on disk and inside .xpi archives): defaultExtension,
  extraFileAssociations and shebangPatterns per language

    python3 qtedit/tools/extract_komodo_file_associations.py [--komodo ~/.komodo]
"""
import argparse
import ast
import json
import os
import sys
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import unquote

OUT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "qtedit", "skin", "komodo12", "file_associations.json",
)
CATEGORY = "category komodo-language-info "


def _manifest_texts(root):
    for dirpath, _dirs, files in os.walk(root):
        for name in sorted(files):
            path = os.path.join(dirpath, name)
            if name.endswith(".manifest"):
                with open(path, encoding="utf-8", errors="replace") as f:
                    yield path, f.read()
            elif name.endswith(".xpi"):
                with zipfile.ZipFile(path) as xpi:
                    for member in xpi.namelist():
                        if member.endswith(".manifest"):
                            yield f"{path}!{member}", xpi.read(member).decode("utf-8", "replace")


def language_info(root):
    languages = {}
    for _source, text in _manifest_texts(root):
        for line in text.splitlines():
            if not line.startswith(CATEGORY):
                continue
            lang, data = (unquote(part) for part in line[len(CATEGORY):].split(" ", 1))
            info = json.loads(data)
            # Haml's manifest registers it twice, the second time without
            # its defaultExtension; merged here so *.haml still maps to it.
            languages.setdefault(lang, {}).update(
                {key: info[key] for key in
                 ("defaultExtension", "extraFileAssociations", "shebangPatterns") if key in info})
    return languages


def factory_associations(komodo):
    tree = ET.parse(os.path.join(komodo, "lib", "support", "prefs.xml"))
    for elem in tree.iter("string"):
        if elem.get("id") == "factoryFileAssociations":
            return ast.literal_eval(elem.text)
    raise SystemExit("factoryFileAssociations not found")


def main(argv):
    parser = argparse.ArgumentParser()
    parser.add_argument("--komodo", default=os.path.expanduser("~/.komodo"))
    args = parser.parse_args(argv)
    data = {
        "source": "Komodo 12.10 factoryFileAssociations and komodo-language-info",
        "factory": factory_associations(args.komodo),
        "languages": language_info(os.path.join(args.komodo, "lib")),
    }
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    print(f"{len(data['factory'])} associations, {len(data['languages'])} languages -> {OUT_PATH}")


if __name__ == "__main__":
    main(sys.argv[1:])
