"""SilverCity's Perl module: the PerlLexer that codeintel's perl_lexer
uses (LexPerl.cxx in Python, see perl_lexer.py)."""
from . import Keywords, Lexer, PropertySet, WordList, find_lexer_module_by_id
from .ScintillaConstants import SCLEX_PERL


class PerlLexer(Lexer.Lexer):
    def __init__(self, properties=None):
        self._properties = properties if properties is not None else PropertySet()
        self._lexer = find_lexer_module_by_id(SCLEX_PERL)
        self._keyword_lists = [WordList(Keywords.perl_keywords)]
