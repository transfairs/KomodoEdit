"""Tests for qtedit's pure-Python port of Scintilla's LexPerl.cxx
(qtedit/SilverCity/perl_lexer.py). The expected style runs were taken
from Komodo's compiled SilverCity (the real LexPerl) over the same text."""
import unittest

from qtedit import SilverCity
from qtedit.SilverCity import Keywords
from qtedit.SilverCity import ScintillaConstants as SC


def _lexer():
    return SilverCity.find_lexer_module_by_id(SC.SCLEX_PERL)


def _runs(text):
    """The style runs, with adjacent tokens of one style merged."""
    runs = []
    tokens = _lexer().tokenize_by_style(text, [SilverCity.WordList(Keywords.perl_keywords)],
                                        SilverCity.PropertySet())
    for tok in tokens:
        if runs and runs[-1][0] == tok["style"]:
            runs[-1][1] += tok["text"]
        else:
            runs.append([tok["style"], tok["text"]])
    return runs


class PerlLexerTestCase(unittest.TestCase):
    def test_heredoc_interpolation(self):
        self.assertEqual(_runs('my $x = <<"EOF";\nhi $name\nEOF\n'), [
            [5, "my"], [0, " "], [12, "$x"], [0, " "], [10, "="], [0, " "],
            [22, '<<"EOF"'], [10, ";"], [24, "\nhi "], [61, "$name"], [24, "\nEOF"],
            [0, "\n"]])

    def test_quote_like_operators(self):
        self.assertEqual(_runs("my @w = qw(a b);\n$s =~ s/a$x/b/g;\n"), [
            [5, "my"], [0, " "], [13, "@w"], [0, " "], [10, "="], [0, " "],
            [30, "qw(a b)"], [10, ";"], [0, "\n"], [12, "$s"], [0, " "], [10, "=~"],
            [0, " "], [18, "s/a"], [55, "$x"], [18, "/b/g"], [10, ";"], [0, "\n"]])

    def test_prototype_division_pod_and_data(self):
        self.assertEqual(_runs("sub f($$) { $a / 2 }\n=pod\n\ntext\n\n=cut\n__END__\nx\n"), [
            [5, "sub"], [0, " "], [11, "f"], [40, "($$)"], [0, " "], [10, "{"],
            [0, " "], [12, "$a"], [0, " "], [10, "/"], [0, " "], [4, "2"], [0, " "],
            [10, "}"], [0, "\n"], [3, "=pod\n\ntext\n\n=cut"], [0, "\n"],
            [21, "__END__\nx\n"]])

    def test_regex_after_keyword_and_bareword_hash_key(self):
        self.assertEqual(_runs("my $y = split /,/, $z; # c\nprint $h{s};\n"), [
            [5, "my"], [0, " "], [12, "$y"], [0, " "], [10, "="], [0, " "],
            [5, "split"], [0, " "], [17, "/,/"], [10, ","], [0, " "], [12, "$z"],
            [10, ";"], [0, " "], [2, "# c"], [0, "\n"], [5, "print"], [0, " "],
            [12, "$h"], [10, "{"], [11, "s"], [10, "};"], [0, "\n"]])

    def test_call_back(self):
        text = "print 1; # done\n"
        keyword_lists = [SilverCity.WordList(Keywords.perl_keywords)]
        expected = _lexer().tokenize_by_style(text, keyword_lists, SilverCity.PropertySet())
        seen = []
        result = _lexer().tokenize_by_style(text, keyword_lists, SilverCity.PropertySet(),
                                            lambda **tok: seen.append(tok))
        self.assertIsNone(result)
        self.assertEqual(seen, expected)
        self.assertEqual("".join(tok["text"] for tok in seen), text)
        self.assertEqual(seen[0]["style"], SC.SCE_PL_WORD)

    def test_empty_buffer(self):
        self.assertEqual(_runs(""), [])


if __name__ == "__main__":
    unittest.main()
