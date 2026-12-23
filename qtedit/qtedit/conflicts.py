"""Merge conflict markers in a file's text -- no Qt.

git leaves a conflicted file with blocks like

    <<<<<<< HEAD
    our lines
    ||||||| base          (only with merge.conflictStyle diff3/zdiff3)
    the common ancestor's lines
    =======
    their lines
    >>>>>>> feature

parse() splits such a text into plain text and Conflict blocks;
render() puts it back together with each block resolved.
"""
from dataclasses import dataclass

OURS_MARKER = "<<<<<<<"
BASE_MARKER = "|||||||"
SEPARATOR = "======="
THEIRS_MARKER = ">>>>>>>"

# How a block is resolved.
OURS = "ours"
THEIRS = "theirs"
OURS_THEN_THEIRS = "ours-then-theirs"
THEIRS_THEN_OURS = "theirs-then-ours"
EDITED = "edited"  # hand-written text


@dataclass
class Conflict:
    ours: str
    theirs: str
    base: str = None  # None without a base section
    ours_label: str = ""
    theirs_label: str = ""
    original: str = ""  # the whole block, markers included

    def text_for(self, choice):
        if choice == OURS:
            return self.ours
        if choice == THEIRS:
            return self.theirs
        if choice == OURS_THEN_THEIRS:
            return _join(self.ours, self.theirs)
        if choice == THEIRS_THEN_OURS:
            return _join(self.theirs, self.ours)
        raise ValueError(choice)


def _join(first, second):
    if first and not first.endswith(("\n", "\r")):
        first += "\n"
    return first + second


def _marker(line, marker):
    """The label after a marker line's marker, or None if line isn't one."""
    if not line.startswith(marker):
        return None
    rest = line[len(marker):]
    if rest[:1] not in ("", " ", "\n", "\r"):
        return None  # "<<<<<<<<" is text
    return rest.strip()


def has_conflicts(text):
    return any(isinstance(part, Conflict) for part in parse(text))


def parse(text):
    """[str | Conflict]: the text in order. An unterminated block stays
    text."""
    parts = []
    plain = []
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        ours_label = _marker(lines[i], OURS_MARKER)
        if ours_label is None:
            plain.append(lines[i])
            i += 1
            continue
        block = _read_block(lines, i)
        if block is None:
            plain.append(lines[i])
            i += 1
            continue
        conflict, end = block
        if plain:
            parts.append("".join(plain))
            plain = []
        parts.append(conflict)
        i = end
    if plain:
        parts.append("".join(plain))
    return parts


def _read_block(lines, start):
    """(Conflict, index after it) for the block starting at lines[start],
    or None if it isn't closed."""
    ours_label = _marker(lines[start], OURS_MARKER)
    sections = {"ours": [], "base": None, "theirs": []}
    current = "ours"
    for i in range(start + 1, len(lines)):
        line = lines[i]
        if current == "ours" and _marker(line, BASE_MARKER) is not None:
            sections["base"] = []
            current = "base"
        elif current in ("ours", "base") and line.rstrip("\r\n") == SEPARATOR:
            current = "theirs"
        elif current == "theirs" and _marker(line, THEIRS_MARKER) is not None:
            base = sections["base"]
            return Conflict(
                ours="".join(sections["ours"]),
                theirs="".join(sections["theirs"]),
                base=None if base is None else "".join(base),
                ours_label=ours_label,
                theirs_label=_marker(line, THEIRS_MARKER),
                original="".join(lines[start:i + 1]),
            ), i + 1
        elif current == "ours" and _marker(line, OURS_MARKER) is not None:
            return None  # a new block before this one closed
        else:
            sections[current].append(line)
    return None


def conflicts_of(parts):
    return [part for part in parts if isinstance(part, Conflict)]


def render(parts, resolutions):
    """The text with each Conflict replaced by its resolution:
    resolutions[i] is the text for the i-th conflict, or None to keep the
    block as it is."""
    out = []
    index = 0
    for part in parts:
        if isinstance(part, Conflict):
            resolution = resolutions[index] if index < len(resolutions) else None
            out.append(part.original if resolution is None else resolution)
            index += 1
        else:
            out.append(part)
    return "".join(out)
