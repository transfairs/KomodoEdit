"""Pure-Python drop-in for the pieces of the SilverCity package that
qtedit's ported codeintel3 (Python-language slice) actually needs.

Not a general SilverCity reimplementation. Real SilverCity only exists in
this repo as a Python-2-compiled C extension (_SilverCity.so, built
against Python 2's C API) -- there's no PyPI package and no Python 3
build, so it simply cannot be imported under Python 3 (confirmed: its own
__init__.py does `import _SilverCity` at module load time, so even the
constants/wrapper modules are unusable without the compiled part). This
shim exists instead of attempting a C-level Python-3 port of
PySilverCity.cxx (which uses Python 2's C API directly, e.g. PyString_* --
a real C-porting project, not a Python fix) -- backed by Pygments instead,
which qtedit already depends on for editor syntax highlighting (see
qtedit/qtedit/editor.py). SCLEX_PYTHON is that; SCLEX_CSS (css_lexer.py,
for the CSS linter) and SCLEX_CPP (cpp_lexer.py, for codeintel3's
lang_javascript.py and lang_nodejs.py) are Scintilla's own lexers
ported to Python, SCLEX_UDL (udl_lexer.py) runs qtedit's UDL interpreter. Nothing else is requested (see manager.py's dynamic
lang-module discovery).

ScintillaConstants.py itself is copied verbatim from the real SilverCity
source (src/silvercity/PySilverCity/SilverCity/ScintillaConstants.py) --
it's pure generated data (Scintilla style-id constants), no C dependency
at all, so no replacement was needed there.
"""
from .ScintillaConstants import *
from . import ScintillaConstants


class PropertySet:
    """Lexer-configuration property bag. Real SilverCity lexers read
    things like tab width from this; the Pygments-backed Python lexer
    doesn't need any of them, so this only exists to satisfy the
    PythonLexer(SilverCity.Lexer.Lexer).__init__ call shape."""

    def __init__(self):
        self._props = {}

    def set(self, name, value):
        self._props[name] = value

    def __getitem__(self, name):
        return self._props.get(name, "")

    def __setitem__(self, name, value):
        self._props[name] = value


class WordList:
    """For UDL lexers the "words" are the escaped .lexres path, which
    udl_lexer.py reads back from `raw`."""

    def __init__(self, words=""):
        self.raw = words if isinstance(words, str) else " ".join(words)
        self.words = set(words.split()) if isinstance(words, str) else set(words)

    def __contains__(self, word):
        return word in self.words


def find_lexer_module_by_id(lexer_id):
    if lexer_id == ScintillaConstants.SCLEX_PYTHON:
        from .python_lexer import PygmentsPythonLexerModule
        return PygmentsPythonLexerModule()
    if lexer_id == ScintillaConstants.SCLEX_CSS:
        # LexCSS.cxx in Python, for codeintel2's css_linter.
        from .css_lexer import CSSLexerModule
        return CSSLexerModule()
    if lexer_id == ScintillaConstants.SCLEX_CPP:
        # LexCPP.cxx in Python, for codeintel's JavaScript and Node.js.
        from .cpp_lexer import CPPLexerModule
        return CPPLexerModule()
    if lexer_id == ScintillaConstants.SCLEX_UDL:
        # LexUDL.cxx: qtedit's own UDL runtime, for HTML, PHP and co.
        from .udl_lexer import UDLLexerModule
        return UDLLexerModule()
    if lexer_id == ScintillaConstants.SCLEX_PERL:
        # LexPerl.cxx in Python, for codeintel's Perl.
        from .perl_lexer import PerlLexerModule
        return PerlLexerModule()
    if lexer_id == ScintillaConstants.SCLEX_RUBY:
        # LexRuby.cxx in Python, for codeintel's Ruby and RHTML.
        from .ruby_lexer import RubyLexerModule
        return RubyLexerModule()
    raise NotImplementedError(
        "SilverCity shim only implements SCLEX_PYTHON, SCLEX_CSS, SCLEX_CPP, SCLEX_UDL, "
        "SCLEX_PERL and SCLEX_RUBY (lexer id %r requested) "
        "-- see the codeintel Python-3 port's scope in the plan doc" % (lexer_id,)
    )
