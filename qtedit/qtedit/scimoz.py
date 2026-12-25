"""komodo.editor: Komodo's SciMoz interface on a qtedit editor.

Macros see the editor as SciMoz (src/SciMoz/ISciMoz.template.idl and
the part XPFacer.py generates from Scintilla.iface): attributes such as
currentPos, selText and text, and the Scintilla messages as methods in
Komodo's spelling. scimoz_api.py lists them; most map onto the
ScintillaEdit binding by name (Komodo's getLineEndPosition(line) is the
binding's lineEndPosition(line), its autoCAutoHide attribute the
binding's autoCAutoHide/autoCSetAutoHide), the rest are written out
here. Positions are bytes, as in Komodo.

Methods with out parameters answer as PyXPCOM did in Python macros:
getLine(n) gives (length, text). JavaScript macros pass an object
whose .value receives the text; call_js() reports those values for the
bridge to set (js_macros.py).
"""
from qtedit import scimoz_api

ATTRIBUTES = scimoz_api.ATTRIBUTES
METHODS = scimoz_api.METHODS
CONSTANTS = scimoz_api.CONSTANTS

# SciMoz members from Mozilla's plugin host, the old GTK/Windows
# drawing code and lexer loading: nothing they could do in qtedit.
_UNAVAILABLE = {"buttonDown", "buttonMove", "buttonUp", "hookEvents", "unhookEvents", "loadLexerLibrary",
                "setLexerLanguage"}
_NO_OPS = {"markClosed", "endDrop", "enablePluginVisibilityHack", "releaseMouseCapture", "sendUpdateCommands",
           "stopTimers"}
# Attributes of the plugin itself, kept on the wrapper.
_PLAIN_ATTRIBUTES = {"isOwned": True, "isTracking": False, "inDragSession": False, "name": "",
                     "dragPosition": -1, "rejectSelectionClaim": False, "suppressDragDrop": False,
                     "suppressZoomOnScrollWheel": False, "useCustomScrollBars": False, "styleBitsNeeded": 8,
                     # Scintilla dropped these; what they last were.
                     "keysUnicode": True, "styleBits": 8, "twoPhaseDraw": True, "usePalette": False}


class SciMozError(Exception):
    pass


def _upper(name):
    return name[:1].upper() + name[1:]


def _lower(name):
    return name[:1].lower() + name[1:]


def _inserted(name, word):
    """name with `word` put in before each capital: autoCAutoHide ->
    autoCSetAutoHide, ...; and in front."""
    yield _lower(word) + _upper(name)
    for i in range(1, len(name)):
        if name[i].isupper():
            yield name[:i] + word + name[i:]


def _without_get(name):
    if name.startswith("get") and name[3:4].isupper():
        return _lower(name[3:])
    if "Get" in name:
        return name.replace("Get", "", 1)
    return None


class SciMoz:
    """One editor as komodo.editor; `brace_match` is the window's
    (doBraceMatch)."""

    def __init__(self, editor, brace_match=None):
        object.__setattr__(self, "_editor", editor)
        object.__setattr__(self, "_brace_match", brace_match)
        object.__setattr__(self, "_plain", dict(_PLAIN_ATTRIBUTES))
        object.__setattr__(self, "_text_id", 0)
        object.__setattr__(self, "_last_text", None)

    # Python macros -----------------------------------------------------
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name in CONSTANTS:
            return CONSTANTS[name]
        if name in ATTRIBUTES:
            return self.get_attribute(name)
        if name in METHODS:
            return lambda *args: self.call_python(name, args)
        raise AttributeError(f"SciMoz has no attribute {name!r}")

    def __setattr__(self, name, value):
        if name in ATTRIBUTES:
            self.set_attribute(name, value)
        else:
            raise AttributeError(f"SciMoz has no attribute {name!r}")

    def __dir__(self):
        return sorted(set(ATTRIBUTES) | set(METHODS) | set(CONSTANTS))

    @property
    def widget(self):
        return self._editor

    def call_python(self, name, args):
        ret, outs = self.invoke(name, list(args))
        if not outs:
            return ret
        if METHODS[name][0] == "void":
            return outs[0][1] if len(outs) == 1 else tuple(value for _, value in outs)
        return (ret,) + tuple(value for _, value in outs)

    # JavaScript macros: out parameters are objects the bridge fills ----
    def call_js(self, name, args):
        """(return value, [(argument index, value)]) for `args` as a
        JavaScript caller passed them, out parameters included."""
        params = METHODS[name][1]
        in_args = [arg for arg, param in zip(args, params) if param[0] != "out"]
        in_args += args[len(params):]
        ret, outs = self.invoke(name, in_args)
        return ret, outs

    # Attributes --------------------------------------------------------
    def get_attribute(self, name):
        ed = self._editor
        if name in self._plain:
            return self._plain[name]
        if name == "text":
            return ed.getText()
        if name == "selText":
            return ed.getSelText()
        if name == "textId":
            return self._current_text_id()
        if name == "isFocused":
            return ed.hasFocus()
        if name == "visible":
            return ed.isVisible()
        if name in ("logPixelsX", "logPixelsY"):
            return round(ed.logicalDpiX() if name == "logPixelsX" else ed.logicalDpiY())
        for candidate in (name, "get" + _upper(name), "is" + _upper(name)):
            getter = getattr(ed, candidate, None)
            if callable(getter):
                return getter()
        raise SciMozError(f"komodo.editor.{name} isn't available in qtedit")

    def set_attribute(self, name, value):
        ed = self._editor
        if ATTRIBUTES[name]:
            raise SciMozError(f"komodo.editor.{name} is read-only")
        if name in self._plain:
            self._plain[name] = value
            return
        if name == "isFocused":
            if value:
                from PySide6.QtWidgets import QWidget
                QWidget.setFocus(ed)
            return
        if name == "visible":
            ed.setVisible(bool(value))
            return
        for candidate in _inserted(name, "Set"):
            setter = getattr(ed, candidate, None)
            if callable(setter):
                setter(value)
                return
        raise SciMozError(f"komodo.editor.{name} can't be set in qtedit")

    def _current_text_id(self):
        text = self._editor.getText()
        if text != self._last_text:
            object.__setattr__(self, "_text_id", self._text_id + 1)
            object.__setattr__(self, "_last_text", text)
        return self._text_id

    # Methods -----------------------------------------------------------
    def invoke(self, name, args):
        """(return value, [(index of the out parameter, value)])."""
        if name not in METHODS:
            raise SciMozError(f"komodo.editor has no method {name}")
        if name in _UNAVAILABLE:
            raise SciMozError(f"komodo.editor.{name}() isn't available in qtedit")
        if name in _NO_OPS:
            return None, []
        params = METHODS[name][1]
        out_index = [i for i, param in enumerate(params) if param[0] == "out"]
        manual = getattr(self, "_m_" + name, None)
        if manual is not None:
            result = manual(*args)
        else:
            result = self._binding_call(name, params, args)
        if not out_index:
            return result, []
        # The binding answers an out parameter's text (with getCurLine,
        # the caret column too); SciMoz answered the text's length.
        if isinstance(result, tuple) and len(result) == 2 and isinstance(result[0], str):
            text, ret = result
        else:
            text, ret = result, None
        if ret is None:
            ret = len(text.encode("utf-8")) if isinstance(text, str) else 0
        return ret, [(out_index[0], text)]

    def _binding_call(self, name, params, args):
        ed = self._editor
        names = [name]
        plain = _without_get(name)
        if plain:
            names.append(plain)
        method = next((getattr(ed, n) for n in names if callable(getattr(ed, n, None))), None)
        if method is None:
            raise SciMozError(f"komodo.editor.{name}() isn't available in qtedit")
        variant_text = params and params[0][1] == "nsIVariant"
        if variant_text:
            # addText(text) or the old addText(length, text).
            args = [args[1]] if len(args) > 1 else args[:1]
        try:
            return method(*args)
        except TypeError:
            # SciMoz kept a few Scintilla length parameters the binding
            # dropped (copyText(length, text)).
            if params and params[0][2] == "length" and len(args) >= 2:
                return method(*args[1:])
            raise

    # SciMoz's own methods (nsSciMoz.cxx) --------------------------------
    def _m_getTextRange(self, start, end):
        return self._editor.textRange(start, end)

    def _m_getWCharAt(self, pos):
        ed = self._editor
        end = ed.positionAfter(pos)
        return ed.textRange(pos, end)[:1] if end > pos else ""

    def _m_charPosAtPosition(self, pos):
        ed = self._editor
        if pos < 0:
            pos = ed.currentPos()
        pos = min(pos, ed.length())
        return len(ed.textRange(0, pos).encode("utf-16-le")) // 2

    def _m_positionAtChar(self, start, chars):
        return self._editor.positionRelative(start, chars) if chars > 0 else start

    def _m_positionAtColumn(self, line, column):
        return self._editor.findColumn(line, column)

    def _m_addChar(self, ch):
        self._editor.replaceSel(chr(ch))

    def _m_setWordChars(self, characters):
        self._editor.setWordChars(characters)

    def _m_annotationRemoveAtLine(self, line):
        self._editor.annotationSetText(line, None)

    def _m_doBraceMatch(self):
        if self._brace_match is not None:
            self._brace_match()

    def _m_updateMarginWidths(self):
        update = getattr(self._editor, "update_margin_widths", None)
        if callable(update):
            update()

    def _m_encodedFromUTF8(self, utf8):
        return utf8

    def _m_targetAsUTF8(self):
        return self._editor.targetText()

    def _m_getStyleRange(self, start, end):
        ed = self._editor
        return [ed.styleAt(pos) for pos in range(start, min(end, ed.length()))]

    def _m_getStyledText(self, start, end):
        ed = self._editor
        end = min(end, ed.length())
        data = ed.textRange(start, end).encode("utf-8")
        styled = []
        for offset, byte in enumerate(data):
            styled += [byte, ed.styleAt(start + offset)]
        return styled

    def _m_findStyleForwards(self, style, pos):
        ed = self._editor
        while pos < ed.length() and ed.styleAt(pos) != style:
            pos += 1
        return pos

    def _m_findStyleBackwards(self, style, pos):
        ed = self._editor
        while pos > 0 and ed.styleAt(pos) != style:
            pos -= 1
        return pos
