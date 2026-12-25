"""qtedit's Interactive Shell driver for Python (2 and 3).

Reads source lines from stdin, runs each complete statement in one
namespace and prints the prompt marker to stdout when it wants the next
line: STX "ISHELL" US <1 when more input is needed> US <prompt> ETX.
While a statement runs, stdin belongs to the program (input()).
"""
import code
import sys

READY = "\x02ISHELL\x1f%d\x1f%s\x03"


class Console(code.InteractiveConsole):
    def write(self, data):
        sys.stderr.write(data)
        sys.stderr.flush()


def ready(more):
    prompt = getattr(sys, "ps2" if more else "ps1", "... " if more else ">>> ")
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    out = sys.__stdout__
    out.write(READY % (1 if more else 0, prompt))
    out.flush()


def main():
    # The shell's directory, not this script's, comes first on sys.path.
    sys.path[0] = ""
    sys.argv = [""]
    sys.ps1 = ">>> "
    sys.ps2 = "... "
    console = Console({"__name__": "__console__", "__doc__": None})
    sys.stderr.write("Python %s on %s\n" % (sys.version, sys.platform))
    more = False
    while True:
        ready(more)
        try:
            line = sys.stdin.readline()
        except KeyboardInterrupt:
            console.resetbuffer()
            console.write("\nKeyboardInterrupt\n")
            more = False
            continue
        if not line:
            break
        if line.endswith("\n"):
            line = line[:-1]
        try:
            more = console.push(line)
        except KeyboardInterrupt:
            console.resetbuffer()
            console.write("\nKeyboardInterrupt\n")
            more = False
        except SystemExit:
            raise


if __name__ == "__main__":
    main()
