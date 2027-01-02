"""Running heads and feet that change with the chapter of a book (`_heads_of_chapters`). Those on half of all pages are told
by `_pdf_margins._remove_repeated_margins` itself."""

from collections import defaultdict
from collections.abc import Iterator, Sequence
import re
from typing import NamedTuple

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _REPEAT_RATIO, _Line, _Page, _visual_rows


# Pages a running head stands on, at least, and how many pages further the next of them may be: a book has one head on
# its left pages and another on its right ones
_RUN_PAGES, _RUN_STEP = 4, 2
_RUN_HEIGHT = 4.0    # points between two heads of one place, at most
# A page holds running text where this many of its lines are this wide, in letters of their size
_TEXT_LINES, _TEXT_WIDTH = 8, 20
_TEXT_SHARE = 0.75   # of the pages of a head, those that hold running text at least
_NUMERAL = r"(?P<number>\d{1,4}|[ivxlc]{1,8})"
_NUMBER_FIRST = re.compile(rf"[\s|\u00b7\u2013-]*{_NUMERAL}(?:[\s|\u00b7\u2013-]+(?P<rest>.+))?$")
_NUMBER_LAST = re.compile(rf"(?P<rest>.*?[\s|\u00b7\u2013-]+){_NUMERAL}[\s|\u00b7\u2013-]*$")
_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


class _Row(NamedTuple):
    """A row at the edge of a page, which may be a running head."""

    page: int
    top: float
    upper: bool           # in the upper half of the page
    text: str
    lines: list[_Line]


def _heads_of_chapters(pages: Sequence[_Page], per_page: Sequence[dict[str, list[_Line]]], title_size: float) -> list[tuple[str, list[_Row]]]:
    """The running heads, each with its text without the number of the page and the rows it is on, one run after the other.
    `per_page`: the rows at the edges of each page that may be taken out, by their keys.

    Deliberate: asked of a book, not of a line. A line on a few pages in a row may be the title of a part of a price list, the
    question of an exam, the name on a label or the unit over a table, and taken out it is lost. What tells a head is its
    place: at one height of the pages one head follows the other, on half of the pages of the document or more, over running
    text. Its words are compared as they are; a number at either end is that of the page only where it counts with the
    pages under two different heads (`_page_steps`): 'Question 1', 'Question 2' count with them too (Pinned by:
    test_pdf_running_heads.py)."""
    rows = [row for at, keys in enumerate(per_page) for row in _rows_at_the_edges(at, pages[at], keys, title_size)]
    steps = _page_steps(rows)
    heads = [run for run in _runs_of(rows, steps) if len(run) >= _RUN_PAGES]
    texts = {at: _holds_running_text(pages[at].lines) for at in {row.page for run in heads for row in run}}
    heads = [run for run in heads if sum(texts[row.page] for row in run) >= _TEXT_SHARE * len(run)]
    places = {top: len({row.page for run in heads if abs(run[0].top - top) <= _RUN_HEIGHT for row in run}) for top in {run[0].top for run in heads}}
    return [(_without_the_number(run[0], steps), run) for run in heads if places[run[0].top] >= _REPEAT_RATIO * len(pages)]


def _rows_at_the_edges(at: int, page: _Page, keys: dict[str, list[_Line]], title_size: float) -> Iterator[_Row]:
    lines = list({id(line): line for group in keys.values() for line in group}.values())
    _, top, _, bottom = page.text_view or (0.0, 0.0, page.width, page.height)
    for row in _visual_rows(lines):
        if not title_size or max(line.size for line in row) < title_size:
            yield _Row(at, row[0].top, row[0].top < (top + bottom) / 2, " ".join(" ".join(line.text for line in row).split()), row)


def _numbers_of(text: str) -> Iterator[tuple[int, str]]:
    """The numbers a row begins and ends with, each with the text it leaves."""
    for pattern in (_NUMBER_FIRST, _NUMBER_LAST):
        found = pattern.match(text)
        if found:
            yield _value(found["number"]), (found["rest"] or "").strip(" |\u00b7\u2013-")


def _value(numeral: str) -> int:
    if numeral.isdigit():
        return int(numeral)
    values = [_ROMAN[letter] for letter in numeral]
    return sum(-value if value < max(values[at:]) else value for at, value in enumerate(values))


def _page_steps(rows: Sequence[_Row]) -> frozenset[int]:
    """How far the numbers of the pages are from their places in the file, each met beside two different texts at least."""
    beside: defaultdict[int, defaultdict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in rows:
        for value, rest in _numbers_of(row.text):
            beside[value - row.page][rest] += 1
    return frozenset(step for step, texts in beside.items() if sum(times > 1 for times in texts.values()) > 1)


def _without_the_number(row: _Row, steps: frozenset[int]) -> str:
    return next((rest for value, rest in _numbers_of(row.text) if value - row.page in steps), row.text)


def _runs_of(rows: Sequence[_Row], steps: frozenset[int]) -> list[list[_Row]]:
    """The rows of one text and one height that follow each other."""
    runs: list[list[_Row]] = []
    last: dict[tuple[str, bool], list[_Row]] = {}    # the head of a page may be its foot too
    for row in rows:
        text = _without_the_number(row, steps)
        if not text:
            continue
        run = last.get((text, row.upper))
        if run and 0 < row.page - run[-1].page <= _RUN_STEP and abs(row.top - run[0].top) <= _RUN_HEIGHT:
            run.append(row)
        else:
            last[text, row.upper] = [row]
            runs.append(last[text, row.upper])
    return runs


def _holds_running_text(lines: Sequence[_Line]) -> bool:
    return sum(line.x1 - line.x0 >= _TEXT_WIDTH * line.size for line in lines) >= _TEXT_LINES


def _may_hold_running_text(lines: Sequence[_Line]) -> bool:
    """The same of a page as it is read, whose lines may still be in pieces: half of the width those lines have."""
    return 2 * sum((line.x1 - line.x0) / line.size for line in lines if line.size) >= _TEXT_LINES * _TEXT_WIDTH


class _Runs:
    """While the pages are read, which lines at their edges can be no running head: those whose text stands on fewer than
    `_RUN_PAGES` pages near each other, or on pages without running text. That is known `_RUN_STEP` pages later."""

    def __init__(self) -> None:
        # text → its last page, its pages in the run, whether one of them holds running text, its lines not yet told
        self._open: dict[str, tuple[int, int, bool, list[_Line]]] = {}

    def told(self, number: int, left: int, lines: Sequence[_Line], may_count: Sequence[bool], text: bool) -> list[_Line]:
        """The lines up to page `number`, with `left` pages behind it, that are told now. `lines`: those at the edges of the
        page, `may_count`: whether each stays by every other rule, `text`: whether the page may hold running text."""
        told: list[_Line] = []
        here: defaultdict[str, list[_Line]] = defaultdict(list)
        counting = {id(line) for line, counts in zip(lines, may_count, strict=True) if counts}
        for row in _visual_rows(list(lines)):    # a row may be in other pieces on the next page
            here[self._key(" ".join(line.text for line in row))] += [line for line in row if id(line) in counting]
        for key, own in here.items():
            page, count, over_text, held = self._open.pop(key, (number, 0, False, []))
            if number - page > _RUN_STEP:    # pages between them that were read for their text alone
                told += held if count < _RUN_PAGES or not over_text else []
                count, over_text, held = 0, False, []
            self._open[key] = (number, count + 1, over_text or text, held + own)
        for key, (page, count, over_text, held) in list(self._open.items()):
            ended = number + 1 - page > _RUN_STEP
            if count + left < _RUN_PAGES or (ended or not left) and (count < _RUN_PAGES or not over_text):
                told += held
                self._open[key] = (page, count, over_text, [])
            if ended:
                del self._open[key]
        return told

    @staticmethod
    def _key(text: str) -> str:
        """The text without the numbers it begins and ends with, whatever they are: rows alike as heads are alike here."""
        text = " ".join(text.split())
        for pattern in (_NUMBER_FIRST, _NUMBER_LAST):
            found = pattern.match(text)
            text = (found["rest"] or "").strip(" |\u00b7\u2013-") if found else text
        return text
