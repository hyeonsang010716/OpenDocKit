"""Whether a correction of a table still says what the page says (`_table_edits.corrected`).

The unit is the word as it stands between spaces, with every mark on it: `-1,250`, `0.52***`, `(4.8)`. Letters are not
counted alone: a digit lost in one place was made good by a copy in another. What may change is where words stand, and
three things besides: a label may be written once or on each row it covers, a word may be joined with the next one over the
border of a cell or a line, and the mark of a list item is dropped when the item goes into a cell.
"""

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from html import unescape
import re
from typing import NamedTuple
import unicodedata


class Cell(NamedTuple):
    row: int
    col: int
    rows: int
    cols: int
    text: str   # as a cell of the converter's Markdown holds it, its line breaks written out


Part = str | list[Cell]

HEADING = re.compile(r"\s{0,3}#{1,6}\s+(\S.*)")
LINK = re.compile(r"(?<!\\)\[((?:[^\[\]\\]|\\.)*)\]\(([^()\s]*(?:\([^()\s]*\)[^()\s]*)*)\)")
# Emphasis with a beginning and an end around a word. Any other star is one that is printed: `0.52***`, `5*`
_EMPHASIS = re.compile(r"(?<![\\*\w).,%])(\*{1,3})(?=[^\s*])([^*]*[^\s*\\])\1(?!\*)")
_ESCAPE = re.compile(r"\\(?=[!-/:-@\[-`{-~])")
_HYPHENS = str.maketrans({"\u2010": "-", "\u2011": "-"})   # the two a model cannot tell from '-' in a picture
_LIST_MARKS = frozenset("-*+")
# Alone before a number, these may be a dash for "nothing" or the mark of a list as well as a sign
_SIGNS = frozenset("-+.,\u00b1\u2010\u2011\u2012\u2013\u2014\u2212\u25b3\u25b2\u25bd\u25bc\uff0d\uff0b")
_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
# A number alone, with its signs
_VALUE = re.compile(r"[^\w\s]*\d[\d.,]*[^\w\s]*")
# A cell of this many words may be put together from parts of several lines: the rules read the two lines of a column title
# across the columns
_MAX_TITLE = 8
# Comparisons of one word with the places it stands at (`_runs`): what a page of one repeated word would cost
_MAX_STEPS = 2_000_000


def plain(text: str) -> str:
    """The text without emphasis, and a link as its words."""
    return without_emphasis(LINK.sub(r"\1", text))


def without_emphasis(text: str) -> str:
    return _EMPHASIS.sub(r"\2", text)


def same_content(before: Sequence[Part], after: Sequence[Part]) -> bool:
    """Whether `after` holds the words, numbers, marks and links of `before`, its running text in the same order."""
    old = _Text(before)
    if _links(before) != _links(after) or _miscounted(old, before, after):
        return False
    cells = [old.words(cell.text) for part in after if not isinstance(part, str) for cell in part]
    lines = [old.words(line) for part in after if isinstance(part, str) for line in _lines(part)]
    return (all(old.signs_stay(words) for words in (*cells, *lines)) and all(old.cell_in_runs(words) for words in cells)
            and old.text_in_runs(lines, {word for words in cells for word in words}))


def lost_and_added(before: Sequence[Part], after: Sequence[Part]) -> tuple[list[str], list[str]]:
    """The words only one of them has, for the model to look at again."""
    old = _Text(before)
    had, has = (_words_written(parts, old.words) for parts in (before, after))
    wrong = _miscounted(old, before, after)
    return [word for word in wrong if had[word] > has[word]], [word for word in wrong if had[word] < has[word]]


def old_forms(before: Sequence[Part]) -> Callable[[str], str]:
    """What writes the words of `before` in a text as they are there: a model adds and drops backslashes, writes a character as
    an entity and one hyphen for another, and means the same word."""
    forms = defaultdict(set)
    for line in _all_lines(before):
        for word in line.split():
            forms[_form_key(word)].add(word)
    known = {word for words in forms.values() for word in words}

    def old_form(match: re.Match[str]) -> str:
        word = match[0]
        found = () if word in known else forms.get(_form_key(word), ())
        return next(iter(found)) if len(found) == 1 else word
    return lambda text: re.sub(r"\S+", old_form, text)


def _form_key(word: str) -> str:
    return unicodedata.normalize("NFC", unescape(_ESCAPE.sub("", word))).translate(_HYPHENS)


def _lines(part: str) -> Iterator[str]:
    for line in part.split("\n"):
        yield from _BREAK.split(match[1] if (match := HEADING.fullmatch(line)) else line)


def _all_lines(parts: Iterable[Part]) -> Iterator[str]:
    for part in parts:
        if isinstance(part, str):
            yield from _lines(part)
        else:
            for cell in part:
                yield from cell.text.split("\n")


def _links(parts: Iterable[Part]) -> dict[str, list[str]]:
    """The addresses each text of a link has, in their order and without copies that follow one another: nobody could see on the
    page that an address was changed."""
    found = defaultdict(list)
    for line in _all_lines(parts):
        for match in LINK.finditer(line):
            addresses = found["".join(without_emphasis(match[1]).split())]
            if addresses[-1:] != [match[2]]:
                addresses.append(match[2])
    return dict(found)


def _words_written(parts: Iterable[Part], words_of: Callable[[str], list[str]]) -> Counter:
    return Counter(word for line in _all_lines(parts) for word in words_of(line))


def _miscounted(old: "_Text", before: Sequence[Part], after: Sequence[Part]) -> list[str]:
    """The words that stand in `after` more or less often than in `before`, in none of three ways to count them: as written;
    a label that stands on each cell it covers counted once; and a merged cell counted for each cell it covers, where
    the other side has it written on each."""
    written = _words_written(before, old.words), _words_written(after, old.words)
    (had_once, had_copies), (has_once, has_copies) = _once(before, old.words, by_rules=True), _once(after, old.words, by_rules=False)
    counts = [written, (had_once, has_once), (_spread(before, after, old.words), _spread(after, before, old.words))]
    dropped = old.marks_dropped(after)
    had, has = written
    wrong = {word: None for word in [*had, *has] if not any(one[word] == other[word] for one, other in counts)
             and not (word in _LIST_MARKS and 0 <= had[word] - has[word] <= dropped[word])}
    # A copy is dropped or written as a whole: of two cells `12% -5`, one `-5` alone must not go. In a fixed order: the words
    # are listed in the question asked again, which is to be the same in every process (the order of a set of strings is not)
    # (Pinned by: test_table_edits.py::TestMistakes::test_the_words_are_listed_in_the_same_order_in_every_process)
    for words in sorted(had_copies | has_copies):
        if not any(all(one[word] == other[word] for word in words) for one, other in counts):
            wrong.update(dict.fromkeys(word for word in words if had[word] != has[word]))
    return list(wrong)


def _once(parts: Iterable[Part], words_of: Callable[[str], list[str]], *, by_rules: bool) -> tuple[Counter, set[tuple[str, ...]]]:
    """The words without the cells that are copies, and the words of each copy."""
    found, copies = Counter(), set()
    for part in parts:
        if isinstance(part, str):
            found.update(_words_written([part], words_of))
            continue
        at = {(cell.row + down, cell.col + over): cell.text for cell in part for down in range(cell.rows) for over in range(cell.cols)}
        for cell in part:
            words = [word for line in cell.text.split("\n") for word in words_of(line)]
            if _is_copy(cell, at, by_rules):
                copies.add(tuple(words))
            else:
                found.update(words)
    return found, copies


def _is_copy(cell: Cell, at: dict[tuple[int, int], str], by_rules: bool) -> bool:
    """Whether a cell says again what the one above or before it says: a label on each row it covers. With a digit in it that
    is so only in the first columns of a table, or over several lines where the rules wrote it: two equal values side by side are two values
    (`3 kg`, `3 kg`), and so are two marks."""
    if not any(char.isalnum() for char in cell.text):
        return False
    above = cell.row > 0 and at.get((cell.row - 1, cell.col)) == cell.text
    if (by_rules and "\n" in cell.text) or not any(char.isdigit() for char in cell.text):
        return above or (cell.col > 0 and at.get((cell.row, cell.col - 1)) == cell.text)
    if not above or any(at.get((cell.row, col)) != at.get((cell.row - 1, col)) for col in range(cell.col)):
        return False
    # Of two rows that are the same throughout, each is one: two payments on a day
    width = max(col for _, col in at) + 1
    return any(at.get((cell.row, col)) != at.get((cell.row - 1, col)) for col in range(cell.col + 1, width))


def _spread(parts: Iterable[Part], other: Iterable[Part], words_of: Callable[[str], list[str]]) -> Counter:
    runs = _runs(other)
    found = Counter()
    for part in parts:
        if isinstance(part, str):
            found.update(_words_written([part], words_of))
            continue
        for cell in part:
            down, over = runs.get(_one_line(cell.text), (1, 1))
            times = cell.rows * cell.cols if down >= cell.rows and over >= cell.cols else 1
            for word, count in _words_written([[cell]], words_of).items():
                found[word] += count * times
    return found


def _one_line(text: str) -> str:
    return " ".join(plain(text).split())


def _runs(parts: Iterable[Part]) -> dict[str, tuple[int, int]]:
    """For each text of a cell, how many cells under one another and side by side it stands in at the most."""
    longest: dict[str, tuple[int, int]] = {}
    for part in parts:
        if isinstance(part, str):
            continue
        lengths: dict[tuple[int, int], tuple[str, int, int]] = {}
        for cell in sorted(part):
            text = _one_line(cell.text)
            above, left = lengths.get((cell.row - 1, cell.col)), lengths.get((cell.row, cell.col - 1))
            down = above[1] + 1 if above and above[0] == text else 1
            over = left[2] + 1 if left and left[0] == text else 1
            lengths[cell.row, cell.col] = (text, down, over)
            most = longest.get(text, (1, 1))
            longest[text] = (max(most[0], down), max(most[1], over))
    return longest


class _Text:
    """The words of the old text in their order, and where a line, a cell and a paragraph of it begins and ends."""

    def __init__(self, parts: Sequence[Part]) -> None:
        self._words: list[str] = []
        self._line: list[int] = []        # the number of the line each word stands in
        self._paragraph: list[int] = []   # and of the paragraph or cell
        self._marks: set[int] = set()     # the places of the marks of lists
        line_number = paragraph = 0
        for part in parts:
            for text in re.split(r"\n\s*\n", part) if isinstance(part, str) else (cell.text for cell in part):
                paragraph += 1
                for line in _lines(text) if isinstance(part, str) else text.split("\n"):
                    line_number += 1
                    words = plain(line).split()
                    if isinstance(part, str) and len(words) > 1 and words[0] in _LIST_MARKS and words[1][0].isalpha():
                        self._marks.add(len(self._words))
                    self._words += words
                    self._line += [line_number] * len(words)
                    self._paragraph += [paragraph] * len(words)
        self._places = defaultdict(list)
        for place, word in enumerate(self._words):
            self._places[word].append(place)
        self._joined = {one + other: (one, other) for one, other in self._neighbours(parts) if _may_join(one, other)}
        self._steps = 0

    def _starts(self, place: int, numbers: list[int]) -> bool:
        return place == 0 or numbers[place] != numbers[place - 1]

    def _ends(self, place: int, numbers: list[int]) -> bool:
        return place + 1 == len(numbers) or numbers[place] != numbers[place + 1]

    def _neighbours(self, parts: Sequence[Part]) -> Iterator[tuple[str, str]]:
        """The last word of each line or cell with the first of the next, and of the cell below."""
        for place, word in enumerate(self._words[:-1]):
            if self._ends(place, self._line):
                yield word, self._words[place + 1]
        for part in parts:
            if not isinstance(part, str):
                at = {(cell.row, cell.col): cell.text for cell in part}
                for cell in part:
                    if (above := plain(cell.text).split()) and (below := plain(at.get((cell.row + cell.rows, cell.col), "")).split()):
                        yield above[-1], below[0]

    def words(self, text: str) -> list[str]:
        """The words of a text, one that is two of the old text joined as these two."""
        return [part for word in plain(text).split()
                for part in ((word,) if word in self._places else self._joined.get(word, (word,)))]

    def marks_dropped(self, after: Iterable[Part]) -> Counter:
        """How many items of a list lost their mark on the way into a cell, by the mark."""
        items = Counter((self._words[place], self._words[place + 1]) for place in self._marks)
        marks = {word: mark for mark, word in items}
        found = Counter(words[0] for part in after if not isinstance(part, str) for cell in part
                        for line in cell.text.split("\n") if (words := self.words(line)))
        dropped = Counter()
        for word, mark in marks.items():
            dropped[mark] += min(found[word], items[mark, word])
        return dropped

    def signs_stay(self, line: list[str]) -> bool:
        """Whether no dash or sign that stood alone has come to stand before a number: `Loss -`, `Gain 980` is not `-980`."""
        for sign, number in zip(line, line[1:], strict=False):
            if (all(char in _SIGNS for char in sign) and any(char.isdigit() for char in number)
                    and not any(self._words[place + 1:place + 2] == [number] and not self._ends(place, self._line)
                                for place in self._places.get(sign, ()))):
                return False
        return True

    def _found(self, word: str) -> Sequence[int]:
        found = self._places.get(word, ())
        self._steps += len(found)
        return found if self._steps <= _MAX_STEPS else ()

    def cell_in_runs(self, words: list[str]) -> bool:
        """Whether a cell is made of pieces of the old text, each from the beginning of a line or cell to the end of one, or a part
        of one alone. A title of a column, which is no value with its unit or mark, may go on in any
        later line."""
        if len(words) < 2:
            return not words or words[0] in self._places
        title = len(words) <= _MAX_TITLE and (not any(_VALUE.fullmatch(word) for word in words)
                                              or (len(words) > 2 and words[0].isalpha()))   # `March 31, 2010`
        places = self._found(words[0])
        for word in words[1:]:
            after, first_line = {place + 1 for place in places}, min((self._line[place] for place in places), default=0)
            ended = any(self._ends(place, self._line) for place in places)
            places = [place for place in self._found(word) if place in after or (ended and self._starts(place, self._line))
                      or (title and self._line[place] > first_line)]
        return bool(places)

    def text_in_runs(self, lines: list[list[str]], tables: set[str]) -> bool:
        """Whether the running text is made of pieces of the old one in its order, whole paragraphs aside: "A is not safe. B is
        safe." must not become "A is safe." A line is cut short only where the rest of it went into a table (`tables`: the words
        that did)."""
        places: list[int] | None = None   # where the last word may stand
        for line in lines:
            for index, word in enumerate(line):
                found = self._found(word)
                places = ([place for place in found if self._may_start(place, tables)] if places is None
                          else self._next_in_text(places, found, index == 0, tables))
                if not places:
                    return False
        return places is None or any(self._may_end(place, tables) for place in places)

    def _next_in_text(self, before: list[int], found: Sequence[int], new_line: bool, tables: set[str]) -> list[int]:
        after = {place + 1 for place in before}
        cut = min((place for place in before if self._ends(place, self._line) or (new_line and self._may_end(place, tables))), default=None)
        last_line = None if cut is None else self._line[cut]
        paragraph_ended = new_line and any(self._ends(place, self._paragraph) or self._may_end(place, tables) for place in before)

        def follows(place: int) -> bool:
            if place in after or (paragraph_ended and self._starts(place, self._paragraph)):
                return True
            # Not twice from one line: what went into the table may be its beginning or its end, and not a word of its middle
            return cut is not None and place > cut and self._line[place] != last_line and self._may_start(place, tables)
        return [place for place in found if follows(place)]

    def _may_start(self, place: int, tables: set[str]) -> bool:
        return self._starts(place, self._line) or place - 1 in self._marks or self._words[place - 1] in tables

    def _may_end(self, place: int, tables: set[str]) -> bool:
        return self._ends(place, self._line) or self._words[place + 1] in tables


def _may_join(one: str, other: str) -> bool:
    """Whether the two can be one word that a border cut. Two values are not, nor a sign and the number after it."""
    if one[-1] == "-" and one[0].isalpha():
        return True
    digits = any(char.isdigit() or unicodedata.category(char) == "No" for char in other)
    if digits or all(char in _SIGNS for char in one) or all(char in _SIGNS for char in other):
        return False
    return not (one[-1].isdigit() and not other[0].isalpha()) and not (one[-1].isdigit() and other.isascii())
