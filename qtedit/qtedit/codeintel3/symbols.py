"""The symbols of a buffer for the Symbol Browser, the Symbol List and
the section jumps of Komodo IDE (codeintel/feature/symbolbrowser.js and
friends), out of a buffer's CIX tree.

Every symbol is a dict in the shape Komodo IDE's codeintel service
answered getSymbolsInBuffer with: name, type (the codeintel image type,
e.g. CLS, FUN, MTH), line (1-based), lineend, pos (-1: unknown),
active, isScope, members (the same dicts) and api."""

# The CIX scope ilks and the symbol types they show as.
SCOPE_TYPES = {
    "class": "CLS",
    "function": "FUN",
    "interface": "IFC",
    "namespace": "NMSP",
    "trait": "CLS",
    "object": "STRU",
}


def _attributes(elem):
    return set((elem.get("attributes") or "").split())


def _symbol_type(elem, parent_type):
    attributes = _attributes(elem)
    if elem.tag == "scope":
        ilk = elem.get("ilk")
        if ilk == "function":
            if "__ctor__" in attributes:
                return "CTOR"
            if parent_type in ("CLS", "IFC"):
                if "__staticmethod__" in attributes or "static" in attributes:
                    return "SMTH"
                if "__classmethod__" in attributes:
                    return "CMTH"
                if "private" in attributes:
                    return "PMTH"
                if "protected" in attributes:
                    return "RMTH"
                return "MTH"
            return "FUN"
        return SCOPE_TYPES.get(ilk)
    if elem.tag == "variable":
        if elem.get("ilk") == "argument" or elem.get("name") == "self":
            return None
        if elem.get("ilk") == "constant" or "__const__" in attributes or "const" in attributes:
            return "CNST"
        if len(elem):
            # An object literal (JavaScript's var o = {...}): its members.
            return "STRU"
        if parent_type in ("CLS", "IFC"):
            instance = "__instancevar__" in attributes
            if "private" in attributes:
                return "PVIV" if instance else "PVCV"
            if "protected" in attributes:
                return "PTIV" if instance else "PTCV"
            return "IVAR" if instance else "CVAR"
        if parent_type is None:
            return "GVAR"
        return "VAR"
    if elem.tag == "import":
        return "IMP"
    return None


def _import_name(elem):
    symbol = elem.get("symbol")
    module = elem.get("module") or ""
    if symbol and symbol != "*":
        return elem.get("alias") or symbol
    return elem.get("alias") or module


def _int(value, default=-1):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def symbols_from_blob(blob, parent_type=None):
    """The symbols under a CIX scope (a blob, a class, a function), in
    file order."""
    result = []
    for elem in blob:
        typ = _symbol_type(elem, parent_type)
        if typ is None:
            continue
        name = _import_name(elem) if elem.tag == "import" else elem.get("name")
        if not name:
            continue
        line = _int(elem.get("line"))
        if line < 1:
            # Komodo's scanners put implicit things (the "*" import, a
            # module's own name) without a line: nothing to jump to.
            continue
        is_scope = elem.tag == "scope" or typ == "STRU"
        result.append({
            "name": name,
            "typehint": elem.get("citdl") or elem.get("signature"),
            "type": typ,
            "filename": None,
            "line": line,
            "lineend": _int(elem.get("lineend"), line),
            "pos": -1,
            "active": False,
            "isScope": is_scope,
            "members": symbols_from_blob(elem, typ) if is_scope else [],
            "api": "codeintel",
        })
    result.sort(key=lambda s: s["line"])
    return result


def symbols_from_tree(tree):
    """The symbols of a buffer's CIX tree (<codeintel><file><scope
    ilk="blob">...): its blobs' members, all languages of a multi-language
    buffer together, in file order."""
    result = []
    for file_elem in tree.iter("file"):
        for blob in file_elem:
            if blob.tag == "scope":
                result.extend(symbols_from_blob(blob))
    result.sort(key=lambda s: s["line"])
    return result
