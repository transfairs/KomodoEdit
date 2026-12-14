"""SilverCity's CSS.py: the CSS, SCSS and Less lexers (the parts
codeintel2's css_linter uses), over css_lexer's LexCSS port."""
from . import Keywords, Lexer
from . import PropertySet, WordList, find_lexer_module_by_id
from .ScintillaConstants import SCLEX_CSS


class _CSSLexerTemplate(Lexer.Lexer):
    def __init__(self, properties):
        self._properties = properties
        self._lexer = find_lexer_module_by_id(SCLEX_CSS)
        self._keyword_lists = [
            WordList(Keywords.css_keywords),
            WordList(Keywords.css_pseudo_classes),
            WordList(Keywords.css_keywords_2),
            WordList(Keywords.css_properties_3),
            WordList(Keywords.css_pseudo_elements),
            WordList(Keywords.css_browser_specific_properties),
            WordList(Keywords.css_browser_specific_pseudo_classes),
            WordList(Keywords.css_browser_specific_pseudo_elements),
        ]


class CSSLexer(_CSSLexerTemplate):
    def __init__(self, properties=None):
        _CSSLexerTemplate.__init__(self, properties or PropertySet())


class SCSSLexer(_CSSLexerTemplate):
    def __init__(self, properties=None):
        _CSSLexerTemplate.__init__(self, properties or PropertySet())
        self._properties['lexer.css.scss.language'] = '1'


class LessLexer(_CSSLexerTemplate):
    def __init__(self, properties=None):
        _CSSLexerTemplate.__init__(self, properties or PropertySet())
        self._properties['lexer.css.less.language'] = '1'
