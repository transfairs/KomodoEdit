"""A tutorial tool's meta information (tutorials.js onInvoke, start,
normalizeMeta): its YAML, keys in camel case, Komodo's defaults.

Komodo bugs not copied:
- normalizeMeta camel cased a key with spaces only where the next word
  started in lower case ("Hide Buttons" stayed "hide Buttons"): every
  word after a space is capitalized now.
- a step's "Tip:" (Getting Started's Focus Mode step) was ignored, as
  only "Tips:" was read: a single Tip (text or list) counts as Tips.
- Steps that were not a list, or steps that were not mappings, failed
  later with a JavaScript error; they are reported as invalid meta.
"""
import copy
import re

from qtedit.tutorials.yamlish import YamlError, load

__all__ = ["MetaError", "parse", "normalize_meta", "DEFAULTS"]

# tutorials.js start(): _.extend({...}, options), a shallow merge.
DEFAULTS = {
    "title": "Untitled",
    "author": "anonymous",
    "version": "0.1",
    "placement": "docked",
    "placementOptions": {"orientation": "vertical"},
}
PLACEMENTS = ("docked", "floating")
ORIENTATIONS = ("vertical", "horizontal")


class MetaError(ValueError):
    pass


def _camel(key):
    key = str(key)
    key = key[:1].lower() + key[1:]
    return re.sub(r"\s+(\w)", lambda m: m.group(1).upper(), key)


def normalize_meta(meta):
    """normalizeMeta: mapping keys camel cased ("Placement Options" ->
    placementOptions), recursively, except below "files"."""
    if isinstance(meta, list):
        return [normalize_meta(item) for item in meta]
    if not isinstance(meta, dict):
        return meta
    result = {}
    for key, value in meta.items():
        name = _camel(key)
        result[name] = value if name == "files" else normalize_meta(value)
    return result


def _as_list(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def parse(value, title="", logic=""):
    """The tutorial's options from its tool value (the YAML), name and
    logic. Raises MetaError."""
    try:
        meta = load(value or "", markdown_blocks=True)
    except YamlError as exc:
        raise MetaError(str(exc)) from exc
    if not isinstance(meta, dict):
        raise MetaError("Missing Meta Information")
    meta = normalize_meta(meta)
    steps = meta.get("steps")
    if steps is None:
        steps = []
    if not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps):
        raise MetaError("Steps must be a list of steps")
    for step in steps:
        if "tip" in step and "tips" not in step:
            step["tips"] = step.pop("tip")
        if "tips" in step:
            step["tips"] = [str(t) if t is not None else "" for t in _as_list(step["tips"])]
    options = copy.deepcopy(DEFAULTS)
    options.update(meta)
    options["steps"] = steps
    if not isinstance(options.get("placementOptions"), dict):
        options["placementOptions"] = {}
    if options.get("placement") not in PLACEMENTS:
        options["placement"] = "docked"
    if options["placementOptions"].get("orientation") not in ORIENTATIONS:
        options["placementOptions"]["orientation"] = "vertical"
    callouts = options.get("callouts")
    options["callouts"] = callouts if isinstance(callouts, dict) else {}
    options["title"] = title or options.get("title") or DEFAULTS["title"]
    options["logic"] = logic or ""
    return options
