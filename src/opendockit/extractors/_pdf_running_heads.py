"""Running heads and feet that change with the chapter: a line that stands at one height on a few pages in a row
(`_heads_of_chapters`). Those on half of all pages are told by `_pdf_margins._remove_repeated_margins` itself."""

from collections.abc import Sequence
import re

from opendockit.extractors._pdf_model import _Line, _Page, _visual_rows


# Pages a running line stands on, at least, and how many pages further the next of them may be: a book has one line on
# its left pages and another on its right ones
_RUN_PAGES, _RUN_STEP = 4, 2
_RUN_HEIGHT = 4.0    # points between two of them, at most
_CONTINUED = re.compile(r"(?i)\b(?:continued|cont(?:['\u2019]?d\b|\.)|continuaci[óo]n|continua[çc][ãa]o|continua|suite|fortsetzung)|계속|[续續続]")


def _heads_of_chapters(pages: Sequence[_Page], per_page: Sequence[dict[str, list[_Line]]], title_size: float) -> list[set[str]]:
    """Page → the keys (`_pdf_margins._row_key`) of its running lines. `per_page`: the rows at the edges of each page that
    may be one, by their keys.

    Deliberate: the title of a page, which slides one after the other share, is set larger (`title_size`) and stays, and so do
    the title and the names of the columns of a table that goes on over pages (`_belongs_to_a_table`) (Pinned by:
    test_pdf_running_heads.py)."""
    found: list[set[str]] = [set() for _ in per_page]
    runs: dict[str, list[int]] = {}
    done: list[tuple[str, list[int]]] = []
    for at, keys in enumerate(per_page):
        for key, lines in keys.items():
            if title_size and max(line.size for line in lines) >= title_size:
                continue
            run = runs.get(key)
            if run and at - run[-1] <= _RUN_STEP and abs(per_page[run[-1]][key][0].top - lines[0].top) <= _RUN_HEIGHT:
                run.append(at)
                continue
            if run:
                done.append((key, run))
            runs[key] = [at]
    for key, run in [*done, *runs.items()]:
        if len(run) >= _RUN_PAGES and 2 * sum(_belongs_to_a_table(pages[at], per_page[at][key]) for at in run) < len(run):
            for at in run:
                found[at].add(key)
    return found


def _belongs_to_a_table(page: _Page, lines: list[_Line]) -> bool:
    """Whether a row at the edge of the page is the title of a table that goes on ('Table 3 (continued)'), stands right
    under one, or holds the names of its columns: it is set in pieces, and so is the next row of the page."""
    rows = _visual_rows(page.lines)
    at = next((at for at, row in enumerate(rows) if any(line is lines[0] for line in row)), None)
    if at is None:
        return False
    if any(_CONTINUED.search(line.text) for row in rows[max(at - 1, 0):at + 1] for line in row):
        return True
    inward = at + 1 if 2 * at < len(rows) else at - 1
    return len(lines) > 1 and not any(line.text.strip(" -|").isdigit() for line in lines) and 0 <= inward < len(rows) and len(rows[inward]) > 1


class _Runs:
    """While the pages are read, which lines at their edges can be no running line of a chapter: those whose text stands on
    fewer than `_RUN_PAGES` pages near each other. That is known `_RUN_STEP` pages later."""

    def __init__(self) -> None:
        self._open: dict[str, tuple[int, int, list[_Line]]] = {}    # text → its last page, its pages in the run, its lines not yet told

    def told(self, number: int, left: int, texts: Sequence[str], lines: Sequence[_Line], may_count: Sequence[bool]) -> list[_Line]:
        """The lines up to page `number`, with `left` pages behind it, that are told now. `lines`: those at the edges of the
        page, `texts`: what each is compared by, `may_count`: whether it stays by every other rule."""
        told = []
        for text in dict.fromkeys(texts):
            page, count, held = self._open.pop(text, (number, 0, []))
            if number - page > _RUN_STEP:    # pages between them that were read for their text alone
                told += held
                count, held = 0, []
            own = [line for line, its, counts in zip(lines, texts, may_count, strict=True) if its == text and counts]
            self._open[text] = (number, count + 1, [] if count + 1 >= _RUN_PAGES else held + own)
        for text, (page, count, held) in list(self._open.items()):
            if number + 1 - page > _RUN_STEP or count + left < _RUN_PAGES:
                told += held
                if number + 1 - page > _RUN_STEP:
                    del self._open[text]
                else:
                    self._open[text] = (page, count, [])
        return told
