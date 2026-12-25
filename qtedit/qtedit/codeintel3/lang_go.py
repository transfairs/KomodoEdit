"""Go support for codeintel3: completions from gocode, definitions from
godef, as Komodo's golang module did (src/modules/golang/pylib/
langinfo_go.py, GoLangIntel, which ran on Komodo 12's newer codeintel).

The tools are found as there: the gocodeDefaultLocation and
godefDefaultLocation prefs, then the PATH, then next to the go binary
(golangDefaultLocation or the PATH), then $GOPATH/bin. Unlike Komodo,
an unset GOPATH means Go's default, ~/go. Both read the
buffer on stdin and take byte offsets.

Trigger positions are characters, as everywhere in qtedit's codeintel
protocol, and converted to bytes for the tools.
"""
import json
import logging
import os
import re
import subprocess
import sys

import SilverCity
import styles
from SilverCity import ScintillaConstants
from SilverCity.Lexer import Lexer

from codeintel3.buffer import Buffer
from codeintel3.common import Definition, TRG_FORM_CPLN, TRG_FORM_DEFN, Trigger
from codeintel3.langintel import LangIntel

lang = "Go"
log = logging.getLogger("codeintel.go")

# langinfo_go.typeMap, as codeintel ilks
ILK_FROM_CLASS = {"func": "function", "package": "module", "var": "variable",
                  "const": "constant", "type": "class"}
TOOL_TIMEOUT = 10  # seconds

# langinfo_go: Go's styles are the C++ lexer's.
if lang not in styles.StateMap:
    _state_map = styles.StateMap["C++"].copy()
    styles.addSharedStyles(_state_map)
    styles.StateMap[lang] = _state_map
_WORD = re.compile(r"\w")


class GoLexer(Lexer):
    """Komodo styles Go with the C++ lexer (langinfo_go's StateMap)."""
    lang = lang

    def __init__(self, mgr):
        self._properties = SilverCity.PropertySet()
        self._lexer = SilverCity.find_lexer_module_by_id(ScintillaConstants.SCLEX_CPP)
        golang = mgr.lidb.langinfo_from_lang(lang)
        self._keyword_lists = [SilverCity.WordList(" ".join(sorted(golang.reserved_keywords))),
                               SilverCity.WordList(), SilverCity.WordList(),
                               SilverCity.WordList(), SilverCity.WordList()]


def _text(buf):
    text = buf.accessor.text
    return text.decode("utf-8", "replace") if isinstance(text, bytes) else text


def _byte_offset(text, pos):
    return len(text[:pos].encode("utf-8"))


def find_tool(tool, env, prefs):
    """GoLangIntel._get_gotool: `tool` is "gocode", "godef" or "golang"."""
    path = prefs.get(tool + "DefaultLocation") or ""
    if path:
        return path
    name = "go" if tool == "golang" else tool
    ext = ".exe" if sys.platform.startswith("win") else ""
    search = env.get("PATH", "")
    for directory in (d.strip() for d in search.split(os.pathsep)):
        candidate = os.path.join(directory, name + ext)
        if directory and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    if tool != "golang":
        go = find_tool("golang", env, prefs)
        if go and os.path.isabs(go):
            candidate = os.path.join(os.path.dirname(go), name + ext)
            if os.path.exists(candidate):
                return candidate
    gopath = env.get("GOPATH") or os.path.join(os.path.expanduser("~"), "go")
    for directory in gopath.split(os.pathsep):
        candidate = os.path.join(directory, "bin", name + ext)
        if directory and os.path.exists(candidate):
            return candidate
    return None


class _Prefs:
    def __init__(self, env):
        self.env = env

    def get(self, name):
        return self.env.get_pref(name) if self.env is not None and self.env.has_pref(name) else None


def _env_dict(buf):
    env = dict(os.environ)
    if buf.env is not None:
        env.update(buf.env.get_all_envvars() or {})
    return env


def _run(argv, text, env, cwd=None):
    try:
        proc = subprocess.run(argv, input=text.encode("utf-8"), capture_output=True, env=env,
                              cwd=cwd, timeout=TOOL_TIMEOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as ex:
        log.warning("could not run %s: %s", argv[0], ex)
        return None, str(ex)
    error = proc.stderr.decode("utf-8", "replace")
    if error:
        log.debug("%s stderr: %s", argv[0], error)
    return proc.stdout.decode("utf-8", "replace"), error


class GoLangIntel(LangIntel):
    lang = lang

    def trg_from_pos(self, buf, pos, implicit=True):
        """`foo.` members (implicit); explicitly also the names at a word
        and `import "` packages."""
        text = _text(buf)
        if pos <= 0 or pos > len(text):
            return None
        if text[pos - 1] == ".":
            if pos >= 2 and (_WORD.match(text[pos - 2]) or text[pos - 2] in ")]"):
                return Trigger(lang, TRG_FORM_CPLN, "members", pos, implicit)
            return None
        if implicit:
            return None
        return self._names_trigger(text, pos, implicit)

    def preceding_trg_from_pos(self, buf, pos, curr_pos):
        text = _text(buf)
        start = pos
        while start > 0 and _WORD.match(text[start - 1]):
            start -= 1
        if start > 0 and text[start - 1] == ".":
            return self.trg_from_pos(buf, start, implicit=False)
        return self._names_trigger(text, start, False)

    def _names_trigger(self, text, pos, implicit):
        start = pos
        while start > 0 and _WORD.match(text[start - 1]):
            start -= 1
        line_start = text.rfind("\n", 0, start) + 1
        line = text[line_start:start]
        if re.search(r'\bimport\s*\(?\s*"$', line) or re.fullmatch(r'\s*"', line):
            # import "fmt" or a line of an import ( ... ) block
            return Trigger(lang, TRG_FORM_CPLN, "imports", start, implicit)
        if start == pos and not line.strip():
            return None  # langinfo_go: nothing typed on an empty line
        return Trigger(lang, TRG_FORM_CPLN, "names", start, implicit)

    def async_eval_at_trg(self, buf, trg, ctlr):
        ctlr.start(buf, trg)
        try:
            if trg.form == TRG_FORM_DEFN:
                ctlr.set_desc("godef")
                defns = self.defns(buf, trg.pos)
                if defns:
                    ctlr.set_defns(defns)
            elif trg.type == "imports":
                ctlr.set_desc("go list std")
                cplns = self.import_cplns(buf)
                if cplns:
                    ctlr.set_cplns(cplns)
            else:
                ctlr.set_desc("gocode")
                cplns = self.cplns(buf, trg.pos)
                if cplns:
                    ctlr.set_cplns(cplns)
        finally:
            ctlr.done("success")

    def cplns(self, buf, pos):
        """GoLangIntel._getCompletions: gocode's json, PANIC entries out."""
        env = _env_dict(buf)
        gocode = find_tool("gocode", env, _Prefs(buf.env))
        if not gocode:
            log.info("gocode not found")
            return None
        text = _text(buf)
        out, _err = _run([gocode, "-f=json", "autocomplete", buf.path or "", str(_byte_offset(text, pos))],
                         text, env)
        try:
            entries = json.loads(out)[1]
        except (TypeError, ValueError, IndexError):
            return None
        return [(ILK_FROM_CLASS.get(e.get("class"), e.get("class")), e["name"])
                for e in entries if e.get("class") != "PANIC" and e.get("name")]

    def import_cplns(self, buf):
        """GoLangIntel._getImportCompletions: `go list std`."""
        env = _env_dict(buf)
        go = find_tool("golang", env, _Prefs(buf.env))
        if not go:
            return None
        cwd = os.path.dirname(buf.path) if buf.path and os.path.isdir(os.path.dirname(buf.path)) else None
        out, _err = _run([go, "list", "std"], "", env, cwd=cwd)
        return [("module", name.strip()) for name in (out or "").splitlines() if name.strip()]

    def defns(self, buf, pos):
        """GoLangIntel.getDefinition: godef's "path:line:col" (or
        "line:col" in this buffer) and "name type" lines."""
        env = _env_dict(buf)
        godef = find_tool("godef", env, _Prefs(buf.env))
        if not godef:
            log.info("godef not found")
            return None
        text = _text(buf)
        out, _err = _run([godef, "-i=true", "-t=true", "-f=%s" % (buf.path or ""),
                          "-o=%d" % _byte_offset(text, pos)], text, env)
        lines = (out or "").splitlines()
        if not lines:
            return None
        parts = lines[0].rsplit(":", 2)
        if len(parts) == 3:
            path, line = parts[0], parts[1]
        elif len(parts) == 2:
            path, line = buf.path, parts[0]
        else:
            return None
        try:
            line = int(line)
        except ValueError:
            return None
        name, _sep, citdl = (lines[1] if len(lines) > 1 else "").partition(" ")
        ilk = "function" if citdl.startswith("func") else "variable"
        return [Definition(lang, path, None, [], name or None, line, ilk, citdl or None, None)]


class GoBuffer(Buffer):
    lang = lang
    cpln_fillup_chars = "~`!@#$%^&*()-=+{}[]|\\;:'\",.<>?/ "
    cpln_stop_chars = "~`!@#$%^&*()-=+{}[]|\\;:'\",.<>?/ "

    def defn_trg_from_pos(self, pos, lang=None):
        return Trigger(self.lang, TRG_FORM_DEFN, "defn", pos, False, length=0)

    def defns_from_trg(self, trg, timeout=None, ctlr=None):
        self.async_eval_at_trg(trg, ctlr)
        return ctlr.defns

    @property
    def libs(self):
        return []


def register(mgr):
    """Register language support with the Manager."""
    mgr.set_lang_info(lang,
                      silvercity_lexer=GoLexer(mgr),
                      buf_class=GoBuffer,
                      langintel_class=GoLangIntel,
                      is_cpln_lang=True)
