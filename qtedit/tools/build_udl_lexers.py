"""Compile the UDL languages (qtedit.udl.lexers.LANGUAGES) from Komodo's
src/udl with qtedit.udl.luddite into qtedit/udl/lexers/, where qtedit
reads them. Run after changing a .udl file or the compiler:

    python tools/build_udl_lexers.py [DEST]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from qtedit.paths import KOMODO_ROOT  # noqa: E402
from qtedit.udl import lexers  # noqa: E402
from qtedit.udl.luddite import compile_udl  # noqa: E402

UDL_DIR = os.path.join(KOMODO_ROOT, "src", "udl")


def build(dest=lexers.DIR):
    """Every language's .lexres into `dest`. Returns their paths."""
    # The included .udl files sit beside the main ones.
    return [compile_udl(os.path.join(UDL_DIR, "udl", udl), os.path.abspath(dest))
            for _language, udl in lexers.LANGUAGES]


def main(argv):
    for path in build(os.path.abspath(argv[1]) if len(argv) > 1 else lexers.DIR):
        print(path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
