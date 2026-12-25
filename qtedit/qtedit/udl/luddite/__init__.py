"""Komodo's UDL compiler (src/udl/luddite.py, ludditelib), ported to
Python 3: a .udl language definition to the .lexres lexer resource that
qtedit.udl.lexres reads. Only `luddite compile`; the extension skeleton
Komodo built around it is not needed here.

lex.py and yacc.py are PLY 3.11 (BSD) in place of the PLY 1.7 Komodo
bundled; the generated lexers are byte for byte those Komodo's build made
(tests/test_luddite.py).
"""
import os

from qtedit.udl.luddite import constants, gen, parser
from qtedit.udl.luddite.common import LudditeError

__all__ = ["compile_udl", "LudditeError"]


def compile_udl(udl_path, output_dir=None, include_path=None):
    """ludditelib.commands.compile: `udl_path` to
    <output_dir>/<safe language name>.lexres (output_dir: the .udl's
    own). Returns that path."""
    output_dir = output_dir or os.path.dirname(udl_path) or os.curdir
    parse_tree = parser.parse_udl_path(udl_path, include_path=list(include_path or []))
    if parser.num_errs or parse_tree is None:
        raise LudditeError("could not parse '%s': %d error(s)" % (udl_path, parser.num_errs))
    main_obj = gen.MainObj()
    analyzer = gen.Analyzer(main_obj)
    analyzer.processTree(parse_tree)
    main_obj.calcUniqueStates()
    if analyzer.semanticCheck() is None:
        raise LudditeError("'%s' failed the semantic check" % udl_path)
    lexres_path = os.path.join(output_dir, main_obj.safeLangName + ".lexres")
    os.makedirs(output_dir, exist_ok=True)
    main_obj.dumpAsTable(constants.vals, lexres_path)
    return lexres_path
