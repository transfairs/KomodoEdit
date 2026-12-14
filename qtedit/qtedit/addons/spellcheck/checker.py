"""The spell-checking session of koSpellCheck.js (KoSpellCheck and
finishStartup), without the dialog.

Komodo asked Mozilla's spell-checking engine (Hunspell with the
OpenOffice dictionaries); qtedit asks Enchant through pyenchant, which
uses the same Hunspell dictionaries the system has installed. Without
pyenchant or libenchant there are no dictionaries, and the dialog says
so.

Only words in the text styles are checked: comments, strings and, in
prose, the default style (getTextStylesFromLanguageObj, text_styles). Skipped as in Komodo: words
with a dot, an underscore or a digit, camelCase words, words quoted with
apostrophes, all-caps words, words shorter than two letters, the
words Ignore All collected in this session and the words of the
personal dictionary.
"""
import locale
import os
import re

try:
    import enchant
except (ImportError, OSError):  # pyenchant missing, or libenchant
    enchant = None

LANG_PREF = "spellcheckLangID"
PERSONAL_DICTIONARY = "persdict.dat"  # Mozilla's name, one word per line

# koSpellCheck.js FinalInit's word_match /[\w_][\w\d\.'_\-]*[\w_]/ with
# \w = a-zA-Z\x80-\xff on the UTF-8 bytes, so any non-ASCII character was
# a letter. Here a letter is a Unicode letter, so typographic quotes and
# dashes end a word instead of becoming part of it, and a word must not
# touch a word character on either side: Komodo's search took the "abc"
# of "abc1" and checked it.
_LETTER = r"[^\W\d_]"
WORD_RE = re.compile(rf"(?<![\w]){_LETTER}[\w.'\-]*{_LETTER}(?![\w])")
SKIP_RES = [re.compile(p) for p in (r"[._]", r"[a-z].*[A-Z]", r"\d", r"'.*'")]
ALL_CAPS_RE = re.compile(r"^[A-Z]+$")

# The common style numbers (schemes.STYLE_COMMON_NAMES) of comments and
# strings, always text.
TEXT_STYLES = frozenset({1, 2})
# The default styles: 0, and Scintilla's STYLE_DEFAULT (32), where qtedit's
# lexers leave unstyled text. Komodo's lexers gave identifiers a style of
# their own and checked the default style everywhere; qtedit's Pygments
# lexers leave identifiers in 32 too, so the default styles count as text
# only where they hold prose: unstyled buffers, UDL languages (HTML, PHP
# and the like, whose identifiers are styled) and the prose languages.
DEFAULT_STYLES = frozenset({0, 32})
PROSE_LANGUAGES = frozenset({"Text", "Markdown", "reStructuredText", "TeX", "LaTeX", "ConTeXt",
                             "POD", "Diff"})


def text_styles(ed):
    """getTextStylesFromLanguageObj for the editor's language."""
    prose = (getattr(ed, "_udl_interpreter", None) is not None
             or getattr(ed, "_lexer", None) is None
             or ed.language_name() in PROSE_LANGUAGES)
    return TEXT_STYLES | DEFAULT_STYLES if prose else TEXT_STYLES


# ko.spellcheck_skippedWords: Ignore All lasts as long as the application.
skipped_words = set()


def available():
    return enchant is not None


def dictionaries():
    """The installed dictionaries' language tags, sorted."""
    if enchant is None:
        return []
    try:
        return sorted(set(enchant.list_languages()))
    except Exception:  # noqa: BLE001 - a broken Enchant provider
        return []


def default_language(dicts, wanted=None):
    """The document's spellcheckLangID when installed. Komodo shipped
    only the en-US dictionary, so that is the default here too; without
    it, the user's locale, then the first dictionary."""
    if not dicts:
        return None
    if wanted in dicts:
        return wanted
    candidates = ["en_US", "en-US", "en"]
    try:
        loc = locale.getlocale()[0]
    except ValueError:
        loc = None
    if loc:
        candidates += [loc, loc.split("_")[0]]
    for tag in candidates:
        if tag in dicts:
            return tag
    return dicts[0]


def should_check(word):
    if len(word) < 2 or ALL_CAPS_RE.match(word):
        return False
    return not any(r.search(word) for r in SKIP_RES)


class PersonalDictionary:
    """mozIPersonalDictionary: the user's words, for every language."""

    def __init__(self, path):
        self.path = path
        self.words = set()
        self.load()

    def load(self):
        self.words = set()
        try:
            with open(self.path, encoding="utf-8") as f:
                self.words = {line.strip() for line in f if line.strip()}
        except OSError:
            pass

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            for word in sorted(self.words, key=str.lower):
                f.write(word + "\n")

    def check(self, word):
        return word in self.words

    def add(self, word):
        self.words.add(word)

    def remove(self, word):
        self.words.discard(word)


def _text(ed, start, end):
    data = ed.textRange(start, end)
    if not isinstance(data, str):
        data = bytes(data).decode("utf-8", "replace")
    return data


class Session:
    """One run of the dialog over the document (or the selection).

    Positions are Scintilla's byte positions. find_next() moves to the
    next misspelled word and selects it, or returns None at the end."""

    def __init__(self, ed, personal, language=None, dictionary_factory=None):
        self.ed = ed
        self.personal = personal
        self._factory = dictionary_factory or (lambda tag: enchant.Dict(tag))
        self.language = None
        self.dictionary = None
        if language:
            self.set_language(language)
        self.misspelled = None
        self.word_start = self.word_end = None
        self.text_styles = text_styles(ed)
        self._start_range()

    def set_language(self, tag):
        self.dictionary = self._factory(tag)
        self.language = tag

    def _start_range(self):
        """finishStartup: from the start of the word at the selection (or
        the caret) to the selection's end, else to the end of the buffer
        and then around from the top to where it started."""
        ed = self.ed
        sel_start, sel_end = ed.selectionStart(), ed.selectionEnd()
        length = ed.length()
        self.in_selection = sel_start < sel_end
        if not self.in_selection:
            sel_end = length
            self.wrap = sel_start > 0
        else:
            self.wrap = False
        line_start = ed.positionFromLine(ed.lineFromPosition(sel_start))
        before = _text(ed, line_start, sel_start)
        cut = max(before.rfind(" "), before.rfind("\t"), before.rfind("\r"))
        self.start = line_start + len(before[:cut + 1].encode("utf-8"))
        self.end = sel_end
        self.position = self.start
        ed.colourise(line_start, self.end)

    def check(self, word):
        """CheckWord's test: the dictionary, then the personal one."""
        return bool(self.dictionary.check(word)) or self.personal.check(word)

    def suggest(self, word):
        try:
            return list(self.dictionary.suggest(word))
        except Exception:  # noqa: BLE001 - Enchant rejects some input
            return []

    def _misspelled_in(self, line_start, text, offset):
        """The first misspelled word in text (which starts at byte
        line_start) from character offset on: (start, end, word)."""
        ed = self.ed
        for match in WORD_RE.finditer(text, offset):
            word = match.group()
            start = line_start + len(text[:match.start()].encode("utf-8"))
            end = start + len(word.encode("utf-8"))
            if end > self.end:
                return None
            if not should_check(word):
                continue
            style = ed.styleAt(end - 1)
            if style not in self.text_styles or ed.styleAt(start) != style:
                continue
            if word in skipped_words or self.check(word):
                continue
            return start, end, word
        return None

    def find_next(self):
        """FindNextWord: the next misspelled word from self.position,
        selected in the editor; None (and nothing selected) at the end."""
        self.misspelled = None
        if self.dictionary is None:
            return None
        ed = self.ed
        while True:
            pos = self.position
            line = ed.lineFromPosition(pos)
            while pos < self.end:
                line_start = ed.positionFromLine(line)
                line_end = min(ed.lineEndPosition(line), self.end)
                text = _text(ed, line_start, line_end)
                offset = len(_text(ed, line_start, pos)) if pos > line_start else 0
                found = self._misspelled_in(line_start, text, offset)
                if found is not None:
                    self.word_start, self.word_end, self.misspelled = found
                    self.position = self.word_start
                    ed.setSel(self.word_start, self.word_end)
                    ed.scrollRange(self.word_end, self.word_start)
                    return self.misspelled
                line += 1
                if line >= ed.lineCount():
                    break
                pos = ed.positionFromLine(line)
            if not self.wrap:
                self.position = self.end
                return None
            # Around from the top to where the check started.
            self.wrap = False
            self.end = self.start
            self.start = self.position = 0
            ed.colourise(0, self.end)

    def skip(self):
        """Ignore: on after the current word."""
        if self.misspelled is not None:
            self.position = self.word_end
        else:
            self.position += 1
        return self.find_next()

    def ignore_all(self):
        if self.misspelled is not None:
            skipped_words.add(self.misspelled)
        return self.skip()

    def add_to_dictionary(self):
        if self.misspelled is not None:
            self.personal.add(self.misspelled)
        return self.skip()

    def replace(self, new_word):
        """Replace: the current word becomes new_word, on after it."""
        if self.misspelled is None or new_word == self.misspelled:
            return self.skip()
        end = self._replace_range(self.word_start, self.word_end, new_word)
        self.position = end
        return self.find_next()

    def replace_all(self, new_word):
        """Replace All: every whole-word, case-sensitive occurrence of
        the misspelled word up to the end of the range. Komodo replaced
        them in code too; qtedit only where the check looks (an
        identifier spelled like the word stays)."""
        if self.misspelled is None or new_word == self.misspelled:
            return self.skip()
        ed = self.ed
        old = self.misspelled
        pattern = re.compile(rf"(?<![\w'\-]){re.escape(old)}(?![\w'\-])")
        text = _text(ed, self.word_start, self.end)
        old_bytes = len(old.encode("utf-8"))
        # From the end, so earlier positions stay valid.
        starts = [self.word_start + len(text[:m.start()].encode("utf-8"))
                  for m in pattern.finditer(text)]
        starts = [p for p in starts if ed.styleAt(p) in self.text_styles]
        ed.beginUndoAction()
        try:
            for start in reversed(starts):
                self._replace_range(start, start + old_bytes, new_word)
        finally:
            ed.endUndoAction()
        self.position = self.word_start + len(new_word.encode("utf-8"))
        return self.find_next()

    def _replace_range(self, start, end, new_word):
        ed = self.ed
        ed.setTargetRange(start, end)
        ed.replaceTarget(len(new_word.encode("utf-8")), new_word)
        new_end = start + len(new_word.encode("utf-8"))
        self.end += new_end - end
        return new_end

    def recheck(self):
        """Recheck Page: from where the check started."""
        self.position = self.start
        return self.find_next()

    def change_language(self, tag):
        """The Language list: the current word is checked again in the
        new language."""
        self.set_language(tag)
        if self.misspelled is not None:
            self.position = self.word_start
        return self.find_next()
