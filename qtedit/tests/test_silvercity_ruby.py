"""qtedit.SilverCity.ruby_lexer: LexRuby.cxx in Python. The expected
styles are what Komodo's compiled SilverCity gives for the same text."""
import unittest

from qtedit import SilverCity
from qtedit.SilverCity import Keywords
from qtedit.SilverCity import ScintillaConstants as SC


def runs(text):
    """The lexer's tokens as [style, text] runs, adjacent styles merged."""
    module = SilverCity.find_lexer_module_by_id(SC.SCLEX_RUBY)
    result = []
    for tok in module.tokenize_by_style(text, [SilverCity.WordList(Keywords.ruby_keywords)],
                                        SilverCity.PropertySet()):
        if result and result[-1][0] == tok["style"]:
            result[-1][1] += tok["text"]
        else:
            result.append([tok["style"], tok["text"]])
    return result


class RubyLexerTest(unittest.TestCase):
    def test_class_def_and_demoted_if(self):
        self.assertEqual(runs("class Foo\n  def bar?(x)\n    @y = x if x\n  end\nend\n"), [
            [SC.SCE_RB_WORD, "class"], [0, " "], [SC.SCE_RB_CLASSNAME, "Foo"], [0, "\n  "],
            [SC.SCE_RB_WORD, "def"], [0, " "], [SC.SCE_RB_DEFNAME, "bar?"],
            [SC.SCE_RB_OPERATOR, "("], [SC.SCE_RB_IDENTIFIER, "x"], [SC.SCE_RB_OPERATOR, ")"],
            [0, "\n    "], [SC.SCE_RB_INSTANCE_VAR, "@y"], [0, " "], [SC.SCE_RB_OPERATOR, "="],
            [0, " "], [SC.SCE_RB_IDENTIFIER, "x"], [0, " "], [SC.SCE_RB_WORD_DEMOTED, "if"],
            [0, " "], [SC.SCE_RB_IDENTIFIER, "x"], [0, "\n  "], [SC.SCE_RB_WORD, "end"],
            [0, "\n"], [SC.SCE_RB_WORD, "end"], [0, "\n"]])

    def test_heredoc_division_and_regex(self):
        self.assertEqual(runs("x = <<EOS\nhi #{there}\nEOS\ny = a / b\nz = /re/i\n"), [
            [SC.SCE_RB_IDENTIFIER, "x"], [0, " "], [SC.SCE_RB_OPERATOR, "="], [0, " "],
            [SC.SCE_RB_OPERATOR, "<<"], [SC.SCE_RB_HERE_DELIM, "EOS"],
            [SC.SCE_RB_HERE_Q, "\nhi #{there}\n"], [SC.SCE_RB_HERE_DELIM, "EOS"], [0, "\n"],
            [SC.SCE_RB_IDENTIFIER, "y"], [0, " "], [SC.SCE_RB_OPERATOR, "="], [0, " "],
            [SC.SCE_RB_IDENTIFIER, "a"], [0, " "], [SC.SCE_RB_OPERATOR, "/"], [0, " "],
            [SC.SCE_RB_IDENTIFIER, "b"], [0, "\n"], [SC.SCE_RB_IDENTIFIER, "z"], [0, " "],
            [SC.SCE_RB_OPERATOR, "="], [0, " "], [SC.SCE_RB_REGEX, "/re/i"], [0, "\n"]])

    def test_strings_symbols_pod_and_data(self):
        text = 's = "a #{b} c"\nt = %w(a b)\nu = :sym\nv = ?a\n=begin\ndoc\n=end\n__END__\ndata\n'
        self.assertEqual(runs(text), [
            [SC.SCE_RB_IDENTIFIER, "s"], [0, " "], [SC.SCE_RB_OPERATOR, "="], [0, " "],
            [SC.SCE_RB_STRING, '"a '], [SC.SCE_RB_OPERATOR, "#{"], [SC.SCE_RB_IDENTIFIER, "b"],
            [SC.SCE_RB_OPERATOR, "}"], [SC.SCE_RB_STRING, ' c"'], [0, "\n"],
            [SC.SCE_RB_IDENTIFIER, "t"], [0, " "], [SC.SCE_RB_OPERATOR, "="], [0, " "],
            [SC.SCE_RB_STRING_QW, "%w(a b)"], [0, "\n"],
            [SC.SCE_RB_IDENTIFIER, "u"], [0, " "], [SC.SCE_RB_OPERATOR, "="], [0, " "],
            [SC.SCE_RB_SYMBOL, ":sym"], [0, "\n"],
            [SC.SCE_RB_IDENTIFIER, "v"], [0, " "], [SC.SCE_RB_OPERATOR, "="], [0, " "],
            [SC.SCE_RB_NUMBER, "?a"], [0, "\n"], [SC.SCE_RB_POD, "=begin\ndoc\n=end"], [0, "\n"],
            [SC.SCE_RB_DATASECTION, "__END__\ndata\n"]])

    def test_call_back(self):
        module = SilverCity.find_lexer_module_by_id(SC.SCLEX_RUBY)
        seen = []

        def call_back(style, text, start_index, end_index, start_line, start_column,
                      end_line, end_column):
            seen.append((style, text, start_index, end_index, start_line, start_column,
                         end_line, end_column))

        result = module.tokenize_by_style("def f\n  1\nend", [SilverCity.WordList(
            Keywords.ruby_keywords)], SilverCity.PropertySet(), call_back)
        self.assertIsNone(result)
        self.assertEqual(seen, [
            (SC.SCE_RB_WORD, "def", 0, 2, 0, 0, 0, 2),
            (SC.SCE_RB_DEFAULT, " ", 3, 3, 0, 3, 0, 3),
            (SC.SCE_RB_DEFNAME, "f", 4, 4, 0, 4, 0, 4),
            (SC.SCE_RB_DEFAULT, "\n  ", 5, 7, 0, 5, 1, 1),
            (SC.SCE_RB_NUMBER, "1", 8, 8, 1, 2, 1, 2),
            (SC.SCE_RB_DEFAULT, "\n", 9, 9, 1, 3, 1, 3),
            (SC.SCE_RB_WORD, "end", 10, 12, 2, 0, 2, 2),
        ])


if __name__ == "__main__":
    unittest.main()
