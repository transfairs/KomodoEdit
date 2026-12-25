"""Komodo IDE's lexregex test suite (src/python-sitelib/lexregex.py,
MPL 1.1), on the Python 3 port in qtedit/lexregex.py."""

import pprint
import unittest

import pytest

from qtedit.lexregex import LexRegexError, lexregex, lexreplacement


class LexRegexTestCase(unittest.TestCase):
    # TODO:
    # - add test cases for regex's ending in backslash, I think there
    #   might be bugs in my handling of that.
    # - test lexreplacement()
    def _assertRegexLexesTo(self, regex, language, expect):
        results = list(lexregex(regex, language=language))
        self.assertEqual(results, expect,
                         "failed lexing %r: expected:\n%s\ngot:\n%s"\
                         % (regex, pprint.pformat(expect),
                            pprint.pformat(results)))

    def _assertRegexLexRaises(self, regex, language, ex_class,
                              ex_startIndex=None, ex_endIndex=None,
                              strict=1):
        """Assert that lexing the given regex raises the given exception.
        
            ...
            "strict" (optional) specifies whether this assertion should be
                strict about validating the startIndex and endIndex with
                the given. The default is to be strict.
        """
        try:
            list(lexregex(regex, language=language))
        except ex_class as ex:
            if strict:
                if ex.startIndex:
                    self.assertEqual(ex.startIndex, ex_startIndex,
                                     "unexpected start index for LexRegexError "
                                     "lexing %r: expected %d, got %d"
                                     % (regex, ex_startIndex, ex.startIndex))
                if ex.endIndex:
                    self.assertEqual(ex.endIndex, ex_endIndex,
                                     "unexpected end index for LexRegexError "
                                     "lexing %r: expected %d, got %d"
                                     % (regex, ex_endIndex, ex.endIndex))
        else:
            self.fail("lexing %r did not raise %r"
                      % (regex, ex_class.__name__))

    def _assertRegexLexSucceeds(self, regex, language):
        list(lexregex(regex, language=language))

    def test_python_plain(self):
        self._assertRegexLexesTo("foo", "python", [("text", 2)])
    def test_python_non_grouping_group(self):
        self._assertRegexLexesTo("(?:foo)", "python",
            [ ("operator", 0), ("grouptag", 2), ("text", 5), ("operator", 6) ])
    def test_python_group(self):
        self._assertRegexLexesTo("(foo)", "python",
            [ ("operator", 0), ("text", 3), ("operator", 4) ])
        self._assertRegexLexesTo("abc(def)ghi", "python",
            [ ("text", 2), ("operator", 3), ("text", 6), ("operator", 7), ("text", 10)])
    def test_python_inline_flag(self):
        self._assertRegexLexesTo("(?i)", "python",
            [ ("operator", 0), ("grouptag", 2), ("operator", 3) ])
    def test_python_illegal_inline_flag(self):
        self._assertRegexLexRaises("(?w)", "python", LexRegexError, 2)
        self._assertRegexLexRaises("(?", "python", LexRegexError, 0, 2)
    def test_python_inline_flags(self):
        self._assertRegexLexesTo("(?iLmsux)", "python",
            [ ("operator", 0), ("grouptag", 7), ("operator", 8) ])
    def test_python_illegal_inline_flags(self):
        self._assertRegexLexRaises("(?iLw)", "python", LexRegexError, 4)
        self._assertRegexLexRaises("(?i", "python", LexRegexError, 0, 3)
    def test_python_named_group(self):
        self._assertRegexLexesTo("(?P<bar>foo)", "python",
            [ ("operator", 0), ("grouptag", 7), ("text", 10),
              ("operator", 11) ])
    def test_python_illegal_groups(self):
        self._assertRegexLexRaises("(?P<>foo)", "python", LexRegexError, 4)
        self._assertRegexLexRaises("(?P<2>foo)", "python", LexRegexError, 4)
        self._assertRegexLexRaises("(?P<bar%>foo)", "python", LexRegexError, 7)
        self._assertRegexLexRaises("(?P<bar", "python", LexRegexError, 3, 7)
        self._assertRegexLexRaises("(?P<bar", "python", LexRegexError, 3, 7)
        self._assertRegexLexRaises("(?P<", "python", LexRegexError, 3, 4)

        self._assertRegexLexRaises("(", "python", LexRegexError, 0, 1)
        self._assertRegexLexRaises("(foo", "python", LexRegexError, 0, 4)
        self._assertRegexLexRaises("(bar)(foo", "python", LexRegexError, 5, 9)
        self._assertRegexLexRaises("((bar)(foo", "python", LexRegexError, 6, 10)
        self._assertRegexLexRaises(")", "python", LexRegexError, 0)
        self._assertRegexLexRaises("foo)", "python", LexRegexError, 3)
        self._assertRegexLexRaises("(bar))", "python", LexRegexError, 5)
    def test_python_positive_lookahead_assertion(self):
        self._assertRegexLexesTo("(?=foo)", "python",
            [ ("operator", 0), ("grouptag", 2),
              ("text", 5), ("operator", 6) ])
    def test_python_negative_lookahead_assertion(self):
        self._assertRegexLexesTo("(?!foo)", "python",
            [ ("operator", 0), ("grouptag", 2),
              ("text", 5), ("operator", 6) ]
        )
    def test_python_positive_lookbehind_assertion(self):
        self._assertRegexLexesTo("(?<=foo)", "python",
            [ ("operator", 0), ("grouptag", 3),
              ("text", 6), ("operator", 7) ]
        )
    def test_python_negative_lookbehind_assertion(self):
        self._assertRegexLexesTo("(?<!foo)", "python",
            [ ("operator", 0), ("grouptag", 3),
              ("text", 6), ("operator", 7) ]
        )
    def test_python_dot(self):
        self._assertRegexLexesTo(".", "python", [("special", 0)])
        self._assertRegexLexesTo("foo.bar", "python",
            [("text", 2), ("special", 3), ("text", 6)])
        self._assertRegexLexesTo(".*", "python",
            [("special", 0), ("quantifier", 1)])
        self._assertRegexLexesTo("(.)*", "python",
            [("operator", 0), ("special", 1), ("operator", 2),
             ("quantifier", 3)])
    def test_python_caret(self):
        self._assertRegexLexesTo("^", "python", [("special", 0)])
        self._assertRegexLexesTo("foo^bar", "python",
            [("text", 2), ("special", 3), ("text", 6)])
        self._assertRegexLexesTo("^bar", "python",
            [("special", 0), ("text", 3)])
    def test_python_dollar(self):
        self._assertRegexLexesTo("$", "python", [("special", 0)])
        self._assertRegexLexesTo("foo$bar", "python",
            [("text", 2), ("special", 3), ("text", 6)])
        self._assertRegexLexesTo("foo$", "python",
            [("text", 2), ("special", 3)])
    def test_python_pipe(self):
        self._assertRegexLexesTo("a|b", "python",
            [("text", 0), ("special", 1), ("text", 2)])
    def test_python_star(self):
        self._assertRegexLexesTo("a*", "python",
            [("text", 0), ("quantifier", 1)])
        self._assertRegexLexesTo("a*?", "python",
            [("text", 0), ("quantifier", 2)])
        self._assertRegexLexesTo("(a*)", "python",
            [("operator", 0), ("text", 1), ("quantifier", 2),
             ("operator", 3)])
        self._assertRegexLexesTo("(a*?)", "python",
            [("operator", 0), ("text", 1), ("quantifier", 3),
             ("operator", 4)])
        self._assertRegexLexesTo("(a)*", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 3)])
        self._assertRegexLexesTo("(a)*?", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 4)])
    def test_python_plus(self):
        self._assertRegexLexesTo("a+", "python",
            [("text", 0), ("quantifier", 1)])
        self._assertRegexLexesTo("a+?", "python",
            [("text", 0), ("quantifier", 2)])
        self._assertRegexLexesTo("(a+)", "python",
            [("operator", 0), ("text", 1), ("quantifier", 2),
             ("operator", 3)])
        self._assertRegexLexesTo("(a+?)", "python",
            [("operator", 0), ("text", 1), ("quantifier", 3),
             ("operator", 4)])
        self._assertRegexLexesTo("(a)+", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 3)])
        self._assertRegexLexesTo("(a)+?", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 4)])
    def test_python_question(self):
        self._assertRegexLexesTo("a?", "python",
            [("text", 0), ("quantifier", 1)])
        self._assertRegexLexesTo("a??", "python",
            [("text", 0), ("quantifier", 2)])
        self._assertRegexLexesTo("(a?)", "python",
            [("operator", 0), ("text", 1), ("quantifier", 2),
             ("operator", 3)])
        self._assertRegexLexesTo("(a??)", "python",
            [("operator", 0), ("text", 1), ("quantifier", 3),
             ("operator", 4)])
        self._assertRegexLexesTo("(a)?", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 3)])
        self._assertRegexLexesTo("(a)??", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 4)])

    def test_python_repetitions(self):
        self._assertRegexLexesTo("a{2}", "python",
            [("text", 0), ("quantifier", 3)])
        self._assertRegexLexesTo("a{2}?", "python",
            [("text", 0), ("quantifier", 4)])
        self._assertRegexLexesTo("(a{2})", "python",
            [("operator", 0), ("text", 1), ("quantifier", 4),
             ("operator", 5)])
        self._assertRegexLexesTo("(a{2}?)", "python",
            [("operator", 0), ("text", 1), ("quantifier", 5),
             ("operator", 6)])
        self._assertRegexLexesTo("(a){2}", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 5)])
        self._assertRegexLexesTo("(a){2}?", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 6)])
        self._assertRegexLexesTo("[a]{2}", "python",
            [("charset_operator", 0), ("text", 1),
             ("charset_operator", 2), ("quantifier", 5)])
        self._assertRegexLexesTo("[a]{2}?", "python",
            [("charset_operator", 0), ("text", 1),
             ("charset_operator", 2), ("quantifier", 6)])
        # Python's re takes "a{}" literally (Komodo's test had a
        # quantifier).
        self._assertRegexLexesTo("a{}", "python", [("text", 2)])
        self._assertRegexLexesTo("a{,}", "python",
            [("text", 0), ("quantifier", 3)])
        self._assertRegexLexesTo("a{2,}", "python",
            [("text", 0), ("quantifier", 4)])
        self._assertRegexLexesTo("a{,2}", "python",
            [("text", 0), ("quantifier", 4)])
        self._assertRegexLexesTo("a{2,}?", "python",
            [("text", 0), ("quantifier", 5)])
        self._assertRegexLexesTo("a{2,4}", "python",
            [("text", 0), ("quantifier", 5)])
        self._assertRegexLexesTo("a{2,4}?", "python",
            [("text", 0), ("quantifier", 6)])
        self._assertRegexLexesTo("(a{2,4})", "python",
            [("operator", 0), ("text", 1), ("quantifier", 6),
             ("operator", 7)])
        self._assertRegexLexesTo("(a{2,4}?)", "python",
            [("operator", 0), ("text", 1), ("quantifier", 7),
             ("operator", 8)])
        self._assertRegexLexesTo("(a){2,4}", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 7)])
        self._assertRegexLexesTo("(a){2,4}?", "python",
            [("operator", 0), ("text", 1), ("operator", 2),
             ("quantifier", 8)])
        self._assertRegexLexesTo("a{12345}", "python",
            [("text", 0), ("quantifier", 7)])
        self._assertRegexLexesTo("a{12345,67890}", "python",
            [("text", 0), ("quantifier", 13)])

        # I had first thought that the following regexes would be
        # illegal: "incomplete/illegal repetition quantifier". But
        # apparently the algorithm is: it is a repetition quantifier if
        # it successfully parses as one, otherwise it is just a text
        # literal.
        self._assertRegexLexesTo(r"a{", "python", [("text", 1)])
        self._assertRegexLexesTo(r"a{,", "python", [("text", 2)])
        self._assertRegexLexesTo(r"a{1,", "python", [("text", 3)])
        self._assertRegexLexesTo(r"a{1,2", "python", [("text", 4)])
        self._assertRegexLexesTo(r"a{12345,67890", "python", [("text", 12)])
        self._assertRegexLexesTo("foo{a}", "python", [("text", 5)])
        self._assertRegexLexesTo("foo{b,4}", "python", [("text", 7)])
        self._assertRegexLexesTo("foo{2,c}", "python", [("text", 7)])
        self._assertRegexLexesTo("foo{d,e}", "python", [("text", 7)])
        self._assertRegexLexesTo(r"(a)\1{b}", "python",
            [("operator", 0), ("text", 1), ("operator", 2), ("groupref", 4), ("text", 7)])
        self._assertRegexLexesTo("(?#foo){b}", "python",
            [("operator", 0), ("comment", 5), ("operator", 6), ("text", 9)])
        self._assertRegexLexesTo("^{b}", "python",
            [("special", 0), ("text", 3)])
        self._assertRegexLexesTo(r"\w{b}", "python",
            [("charclass", 1), ("text", 4)])
        self._assertRegexLexesTo("(a){b}", "python",
            [("operator", 0), ("text", 1),
             ("operator", 2), ("text", 5)])
        self._assertRegexLexesTo("[a]{b}", "python",
            [("charset_operator", 0), ("text", 1),
             ("charset_operator", 2), ("text", 5)])

    def test_python_illegal_quantifiers(self):
        self._assertRegexLexRaises("+", "python", LexRegexError, 0)
        self._assertRegexLexRaises("*", "python", LexRegexError, 0)
        self._assertRegexLexRaises("?", "python", LexRegexError, 0)
        self._assertRegexLexRaises("{2}", "python", LexRegexError, 0)
        self._assertRegexLexRaises("{2,4}", "python", LexRegexError, 0)

        self._assertRegexLexRaises("foo++", "python", LexRegexError, 4)
        self._assertRegexLexRaises("foo*+", "python", LexRegexError, 4)
        self._assertRegexLexRaises("foo+?+", "python", LexRegexError, 5)
        self._assertRegexLexRaises("foo*?+", "python", LexRegexError, 5)
        self._assertRegexLexRaises("foo???", "python", LexRegexError, 5)

    def test_python_comment(self):
        self._assertRegexLexesTo("(?#foo)", "python",
            [("operator", 0), ("comment", 5), ("operator", 6)])
        self._assertRegexLexesTo("(?#)", "python",
            [("operator", 0), ("comment", 2), ("operator", 3)])
        self._assertRegexLexesTo("foo(?#)bar", "python",
            [("text", 2), ("operator", 3), ("comment", 5),
             ("operator", 6), ("text", 9)])
        self._assertRegexLexesTo(r"(?#(foo\)bar)", "python",
            [("operator", 0), ("comment", 11), ("operator", 12)])
        self._assertRegexLexRaises("(?#foo", "python", LexRegexError, 0, 6)

    def test_python_groupref(self):
        self._assertRegexLexesTo("(?P<foo>abc)(?P=foo)", "python",
            [("operator", 0), ("grouptag", 7), ("text", 10), ("operator", 11),
             ("operator", 12), ("groupref", 18), ("operator", 19)])
        self._assertRegexLexesTo("(?P<_fo>abc)(?P=_fo)", "python",
            [("operator", 0), ("grouptag", 7), ("text", 10), ("operator", 11),
             ("operator", 12), ("groupref", 18), ("operator", 19)])
        self._assertRegexLexesTo("(?P<_42>abc)(?P=_42)", "python",
            [("operator", 0), ("grouptag", 7), ("text", 10), ("operator", 11),
             ("operator", 12), ("groupref", 18), ("operator", 19)])
        self._assertRegexLexRaises("(?P=42", "python", LexRegexError, 4)
        self._assertRegexLexRaises("(?P=foo", "python", LexRegexError, 4, 7)
        self._assertRegexLexRaises(r"\1", "python", LexRegexError, 0, 2)
        self._assertRegexLexRaises(r"(?P=foo)", "python", LexRegexError, 1, 7)
        for groupnum in (1, 2, 9, 10, 99):
            regex = r"%s\%d" % ("(a)"*groupnum, groupnum)
            expect = []
            for j in range(groupnum):
                expect += [("operator", 3*j+0), ("text", 3*j+1), ("operator", 3*j+2)]
            expect += [("groupref", len(regex)-1)]
            self._assertRegexLexesTo(regex, "python", expect)

            regex = r"%sfoo\%dbar" % ("(a)"*groupnum, groupnum)
            expect = []
            for j in range(groupnum):
                expect += [("operator", 3*j+0), ("text", 3*j+1), ("operator", 3*j+2)]
            expect += [("text", len(regex)-4-len(str(groupnum))-1),
                       ("groupref", len(regex)-3-1),
                       ("text", len(regex)-1)]
            self._assertRegexLexesTo(regex, "python", expect)

        # These are NOT grouprefs:
        self._assertRegexLexesTo(r"\100", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"\0", "python", [("charescape", 1)])
        self._assertRegexLexesTo(r"\01", "python", [("charescape", 2)])
        self._assertRegexLexesTo(r"\001", "python", [("charescape", 3)])

        regex = r"%s\999" % ("(a)"*99)
        expect = []
        for j in range(99):
            expect += [("operator", 3*j+0), ("text", 3*j+1), ("operator", 3*j+2)]
        expect += [("groupref", len(regex)-1-1),
                   ("text", len(regex)-1)]
        self._assertRegexLexesTo(regex, "python", expect)

    def test_python_charescape(self):
        for ch in r"acCz\^$|.,(){}[]":
            self._assertRegexLexesTo(r"\%s" % ch, "python",
                                     [("charescape", 1)])
            for quant in ("+", "*", "?", "{2}", "{2,5}", "+?"):
                self._assertRegexLexesTo(r"\%s%s" % (ch, quant), "python",
                    [("charescape", 1), ("quantifier", len(quant)+1)])
            self._assertRegexLexesTo(r"(\%s)" % ch, "python",
                [("operator", 0), ("charescape", 2), ("operator", 3)])
            self._assertRegexLexesTo(r"foo\%sbar" % ch, "python",
                [("text", 2), ("charescape", 4), ("text", 7)])
        # octal escapes
        self._assertRegexLexesTo(r"\0", "python", [("charescape", 1)])
        self._assertRegexLexesTo(r"\01", "python", [("charescape", 2)])
        self._assertRegexLexesTo(r"\001", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"\100", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"(\100)", "python",
            [("operator", 0), ("charescape", 4), ("operator", 5)])
        self._assertRegexLexesTo(r"foo\100bar", "python",
            [("text", 2), ("charescape", 6), ("text", 9)])
        # hex escapes
        self._assertRegexLexesTo(r"\x00", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"\x42", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"\xa3", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"\x3a", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"\xA3", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"\x3A", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"\xFF", "python", [("charescape", 3)])
        self._assertRegexLexesTo(r"(\xFF)", "python",
            [("operator", 0), ("charescape", 4), ("operator", 5)])
        self._assertRegexLexesTo(r"foo\xFFbar", "python",
            [("text", 2), ("charescape", 6), ("text", 9)])
        self._assertRegexLexRaises(r"\x4", "python", LexRegexError, 0, 3)
        self._assertRegexLexRaises(r"\x", "python", LexRegexError, 0, 2)
        self._assertRegexLexRaises(r"\xG", "python", LexRegexError, 0, 2)
        self._assertRegexLexRaises(r"\x3G", "python", LexRegexError, 0, 3)

    def test_python_charclass(self):
        for ch in r"AbBdDsSwWZ":
            self._assertRegexLexesTo(r"\%s" % ch, "python",
                                     [("charclass", 1)])
            for quant in ("+", "*", "?", "{2}", "{2,5}", "+?"):
                self._assertRegexLexesTo(r"\%s%s" % (ch, quant), "python",
                    [("charclass", 1), ("quantifier", len(quant)+1)])

    def test_python_charset(self):
        # Good:
        #  [a] []] [[] [-] [a-] [ab]] [^abc] [a^bc] [a-c] ] [a]+ [\w]
        #  [abc\x42abc]
        # Bad:
        #  [c-a]    illegal range (backwards)
        #  [] [  [abc  foo[bar  foo[      incomplete charset
        #  [a-\w]
        self._assertRegexLexesTo(r"]", "python",
            [("text", 0)])

        self._assertRegexLexesTo(r"[a]", "python",
            [("charset_operator", 0), ("text", 1), ("charset_operator", 2)])
        self._assertRegexLexesTo(r"[abc]", "python",
            [("charset_operator", 0), ("text", 3), ("charset_operator", 4)])
        self._assertRegexLexesTo(r"[abc]+", "python",
            [("charset_operator", 0), ("text", 3), ("charset_operator", 4), ("quantifier", 5)])
        self._assertRegexLexesTo(r"[a]", "python",
            [("charset_operator", 0), ("text", 1), ("charset_operator", 2)])
        self._assertRegexLexesTo(r"[ab.]", "python",
            [("charset_operator", 0), ("text", 3), ("charset_operator", 4)])
        self._assertRegexLexesTo(r"[ab]]", "python",
            [("charset_operator", 0), ("text", 2), ("charset_operator", 3), ("text", 4)])
        self._assertRegexLexesTo(r"[]]", "python",
            [("charset_operator", 0), ("text", 1), ("charset_operator", 2)])
        self._assertRegexLexesTo(r"[[]", "python",
            [("charset_operator", 0), ("text", 1), ("charset_operator", 2)])

        # negating
        self._assertRegexLexesTo(r"[^a]", "python",
            [("charset_operator", 0), ("special", 1), ("text", 2), ("charset_operator", 3)])
        self._assertRegexLexesTo(r"[^abc]", "python",
            [("charset_operator", 0), ("special", 1), ("text", 4), ("charset_operator", 5)])
        self._assertRegexLexesTo(r"[^abc]+", "python",
            [("charset_operator", 0), ("special", 1), ("text", 4), ("charset_operator", 5), ("quantifier", 6)])
        self._assertRegexLexesTo(r"[^a]", "python",
            [("charset_operator", 0), ("special", 1), ("text", 2), ("charset_operator", 3)])
        for ch in ".+$^-*|{}()":
            self._assertRegexLexesTo(r"[^ab%s]" % ch, "python",
                [("charset_operator", 0), ("special", 1), ("text", 4), ("charset_operator", 5)])
        self._assertRegexLexesTo(r"[^ab]]", "python",
            [("charset_operator", 0), ("special", 1), ("text", 3), ("charset_operator", 4), ("text", 5)])
        self._assertRegexLexesTo(r"[^]]", "python",
            [("charset_operator", 0), ("special", 1), ("text", 2), ("charset_operator", 3)])
        self._assertRegexLexesTo(r"[^[]", "python",
            [("charset_operator", 0), ("special", 1), ("text", 2), ("charset_operator", 3)])

        # char classes in charsets
        for ch in r"ABdDsSwWZ":
            self._assertRegexLexesTo(r"[\%s]" % ch, "python",
                [("charset_operator", 0), ("charclass", 2), ("charset_operator", 3)])
            self._assertRegexLexesTo(r"[^\%s]" % ch, "python",
                [("charset_operator", 0), ("special", 1), ("charclass", 3), ("charset_operator", 4)])
            for quant in ("+", "*", "?", "{2}", "{2,5}", "+?"):
                self._assertRegexLexesTo(r"[\%s%s]" % (ch, quant), "python",
                    [("charset_operator", 0), ("charclass", 2),
                     ("text", len(quant)+2), ("charset_operator", len(quant)+3)])
                self._assertRegexLexesTo(r"[^\%s%s]" % (ch, quant), "python",
                    [("charset_operator", 0), ("special", 1), ("charclass", 3),
                     ("text", len(quant)+3), ("charset_operator", len(quant)+4)])
        self._assertRegexLexesTo(r"[\b]", "python",
            [("charset_operator", 0), ("charescape", 2), ("charset_operator", 3)])

        # escapes in charsets
        for i in range(1, 10):
            self._assertRegexLexesTo(r"[\%d]" % i, "python",
                [("charset_operator", 0), ("charescape", 2), ("charset_operator", 3)])
        for i in range(10, 100):
            self._assertRegexLexesTo(r"[\%d]" % i, "python",
                [("charset_operator", 0), ("charescape", 2), ("text", 3),
                 ("charset_operator", 4)])
        self._assertRegexLexesTo(r"[ab\1cd]", "python",
            [("charset_operator", 0), ("text", 2), ("charescape", 4),
             ("text", 6), ("charset_operator", 7)])
        self._assertRegexLexesTo(r"[ab\10cd]", "python",
            [("charset_operator", 0), ("text", 2), ("charescape", 4),
             ("text", 7), ("charset_operator", 8)])
        for ch in r"acCz\^$|.,(){}[]":
            self._assertRegexLexesTo(r"[\%s]" % ch, "python",
                [("charset_operator", 0), ("charescape", 2),
                 ("charset_operator", 3)])
            self._assertRegexLexesTo(r"[foo\%sbar]" % ch, "python",
                [("charset_operator", 0), ("text", 3), ("charescape", 5),
                 ("text", 8), ("charset_operator", 9)])
        # - octal escapes
        for octesc in (r"\0", r"\01", r"\001", r"\100"):
            length = len(octesc)
            self._assertRegexLexesTo(r"[%s]" % octesc, "python",
                [("charset_operator", 0), ("charescape", length),
                 ("charset_operator", length+1)])
        # - hex escapes
        for hexesc in (r"\x00", r"\x42", r"\xa3", r"\x3a", r"\xA3", r"\x3A",
                       r"\xFF"):
            self._assertRegexLexesTo(r"[%s]" % hexesc, "python",
                [("charset_operator", 0), ("charescape", 4),
                 ("charset_operator", 5)])
        self._assertRegexLexesTo(r"[foo\xFFbar]", "python",
            [("charset_operator", 0), ("text", 3), ("charescape", 7),
             ("text", 10), ("charset_operator", 11)])
        self._assertRegexLexRaises(r"[\xG]", "python", LexRegexError, 1, 3)
        self._assertRegexLexRaises(r"[\x3G]", "python", LexRegexError, 1, 4)

        # ranges in charsets
        self._assertRegexLexesTo(r"[a-b]", "python",
            [("charset_operator", 0), ("text", 1), ("special", 2),
             ("text", 3), ("charset_operator", 4)])
        self._assertRegexLexesTo(r"[a-zA-Z0-9]", "python",
            [("charset_operator", 0),
             ("text", 1), ("special", 2), ("text", 4),
                          ("special", 5), ("text", 7),
                          ("special", 8), ("text", 9),
             ("charset_operator", 10)])
        self._assertRegexLexesTo(r"[b-b]", "python",
            [("charset_operator", 0), ("text", 1), ("special", 2),
             ("text", 3), ("charset_operator", 4)])
        self._assertRegexLexesTo(r"[\b-b]", "python",
            [("charset_operator", 0), ("charescape", 2), ("special", 3),
             ("text", 4), ("charset_operator", 5)])
        self._assertRegexLexesTo(r"[\b-\t]", "python",
            [("charset_operator", 0), ("charescape", 2), ("special", 3),
             ("charescape", 5), ("charset_operator", 6)])
        self._assertRegexLexesTo(r"[\x08-b]", "python",
            [("charset_operator", 0), ("charescape", 4), ("special", 5),
             ("text", 6), ("charset_operator", 7)])
        for octesc in (r"\0", r"\01", r"\001", r"\100"):
            length = len(octesc)
            self._assertRegexLexesTo(r"[%s-b]" % octesc, "python",
                [("charset_operator", 0), ("charescape", length), ("special", length+1),
                 ("text", length+2), ("charset_operator", length+3)])
            self._assertRegexLexRaises(r"[b-%s]" % octesc, "python",
                                       LexRegexError, 1, length+3)
        self._assertRegexLexesTo(r"[b-]", "python",
            [("charset_operator", 0), ("text", 2), ("charset_operator", 3)])
        self._assertRegexLexesTo(r"[b]-", "python",
            [("charset_operator", 0), ("text", 1), ("charset_operator", 2),
             ("text", 3)])
        self._assertRegexLexesTo(r"a-b", "python", [("text", 2)])
        self._assertRegexLexRaises(r"[b-\w]", "python", LexRegexError, 1, 5)

        # illegal charsets
        self._assertRegexLexRaises(r"[", "python", LexRegexError, 0, 1)
        self._assertRegexLexRaises(r"[]", "python", LexRegexError, 0, 2)
        self._assertRegexLexRaises(r"[abc", "python", LexRegexError, 0, 4)
        self._assertRegexLexRaises(r"foo[", "python", LexRegexError, 3, 4)
        self._assertRegexLexRaises(r"foo[bar", "python", LexRegexError, 3, 7)

    def test_core_re_tests(self):
        # Python 2's Lib/test/re_tests.py: its patterns that must and
        # must not raise a syntax error. Python 3 dropped the module.
        re_tests = pytest.importorskip("test.re_tests")
        for testInfo in re_tests.tests:
            pattern, s, result = testInfo[:3]
            if result == re_tests.SYNTAX_ERROR:
                self._assertRegexLexRaises(pattern, "python", LexRegexError,
                                           strict=0)
            else:
                self._assertRegexLexSucceeds(pattern, "python")

    def test_weird_ones(self):
        # Test case found while playing with Rxx. Typically these are cases
        # where sre_parse.py and lexregex.py used to disagree on what was
        # valid.
        # Bug 32731:
        self._assertRegexLexesTo(r"[\+-.]", "python",
                                 [('charset_operator', 0),
                                  ('charescape', 2),
                                  ('special', 3),
                                  ('text', 4),
                                  ('charset_operator', 5)])
        # "/" comes after ".": re says "bad character range \/-." (Komodo
        # expected this to lex, its eval of "\/" never got an ord).
        self._assertRegexLexRaises(r"[\/-.]", "python", LexRegexError, 1, 5)

    #XXX:TODO:
    # - sre_constants.error: look-behind requires fixed-width pattern
    #       (?<!foo(bar)?)
