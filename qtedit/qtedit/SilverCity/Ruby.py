"""SilverCity's Ruby module: the RubyLexer that codeintel's ruby_lexer
uses (LexRuby.cxx in Python, see ruby_lexer.py)."""
from . import Keywords, Lexer, PropertySet, WordList, find_lexer_module_by_id
from .ScintillaConstants import SCLEX_RUBY


class RubyLexer(Lexer.Lexer):
    def __init__(self, properties=None):
        self._properties = properties if properties is not None else PropertySet()
        self._lexer = find_lexer_module_by_id(SCLEX_RUBY)
        self._keyword_lists = [WordList(Keywords.ruby_keywords)]
