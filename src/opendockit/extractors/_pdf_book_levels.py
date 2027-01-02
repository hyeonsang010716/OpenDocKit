"""The levels of the headings of a book, told from their sizes: what stands on its cover alone takes none of them
(`_levels_in_a_book`)."""

from collections import Counter, defaultdict
from collections.abc import Sequence

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _Page


_Key = tuple[float, bool]    # the size of a heading and whether it is told by its weight (`_pdf_paragraphs._HeadingKey`)
# A page holds running text where this many of its lines are of the size of the text and this wide, in letters of that size
_RUNNING_LINES, _RUNNING_WIDTH = 8, 20
# A size is one of the headings of a book when this many of them are set in it behind its cover
_HEADINGS_OF_A_SIZE = 2
_BOOK_LEVELS_MAX = 4
# The pages before the text are the front of a book where they are at most one in this many
_FRONT_SHARE = 3
# A size stands under sizes met once (the one title over the sections of a report) when this part of its headings do
_UNDER_ONE_TITLE = 0.75


def _levels_in_a_book(pages: Sequence[_Page], headings: Sequence[tuple[_Page, _Key | None]], ranked: Sequence[_Key],
                      body_size: float) -> dict[_Key, int]:
    """Heading key → level in a document with a cover, empty for any other. `headings`: the page and the key of each
    heading, in order; `ranked`: their keys, the largest first.

    The pages before the text (`_pages_before_the_text`) repeat the title, the series and the publisher in sizes of their
    own. The largest is the title, `#`; the others, and a size met once behind them, take no level from the headings of
    the book. Each size of those stands one level under the size it most often follows (`_size_over`), and never over a
    larger one.

    Deliberate: ranked with the others (`_heading_levels`), the sizes of the cover took `#` and `##`, and the chapters, the
    sections and what stands under them were all `###`. Only behind a cover: on the first page of an article the
    name of the journal, the kind of the article and its title are set in three sizes that follow no such order
    (Pinned by: test_pdf_book_levels.py)."""
    start = _pages_before_the_text(pages, body_size)
    if not start:
        return {}
    before = {id(page) for page in pages[:start]}
    inside = [key for page, key in headings if key and id(page) not in before]
    counts = Counter(inside)
    sizes = [key for key in ranked if counts[key] >= _HEADINGS_OF_A_SIZE]
    if not sizes:
        return {}
    on_the_cover = {key for page, key in headings if key and id(page) in before}
    title = next((key for key in ranked if key in on_the_cover and key not in sizes), None)
    if title and title[0] <= sizes[0][0]:
        title = None
    first = 2 if title else 1
    above = _sizes_above(inside, sizes)
    levels: dict[_Key, int] = {}
    level = first
    for key in sizes:
        level = min(max(level, _level_under(above[key], levels, first)), _BOOK_LEVELS_MAX)
        levels[key] = level
    alone = {}
    for key in ranked:
        if key not in levels:
            larger = [levels[size] for size in sizes if size[0] >= key[0]]
            smaller = [levels[size] for size in sizes if size[0] < key[0]]
            alone[key] = min([larger[-1] + 1 if larger else first, _BOOK_LEVELS_MAX, *smaller[:1]])
    if title:
        alone[title] = 1
    return levels | alone


def _pages_before_the_text(pages: Sequence[_Page], body_size: float) -> int:
    """How many pages stand before the text of a document with a cover: the text begins where two pages that hold it
    follow each other, as the back of the title page may hold a few lines on the book. 0 where the first page or the one
    after it begins the text, where no such pages are, and where they come late: a manual of short steps, or slides before
    a page of terms, has its headings on the pages before them."""
    running = [sum(abs(line.size - body_size) <= 0.6 and line.x1 - line.x0 >= _RUNNING_WIDTH * body_size
                   for line in page.lines) >= _RUNNING_LINES for page in pages]
    start = next((at for at in range(len(running) - 1) if running[at] and running[at + 1]), 0)
    return start if 1 < start <= len(pages) / _FRONT_SHARE and not running[0] else 0


def _sizes_above(headings: Sequence[_Key], sizes: Sequence[_Key]) -> dict[_Key, Counter[_Key | bool]]:
    """What the headings of each of `sizes` stand under, counted: the nearest larger one of `sizes`; True where only a
    size met once is over the heading, and False where nothing is."""
    rank = {key: at for at, key in enumerate(sizes)}
    above: dict[_Key, Counter[_Key | bool]] = defaultdict(Counter)
    over: list[_Key] = []
    for key in headings:
        while over and (over[-1][0], not over[-1][1]) <= (key[0], not key[1]):
            over.pop()
        if key in rank:
            above[key][next((size for size in reversed(over) if size in rank), bool(over))] += 1
        over.append(key)
    return above


def _level_under(above: Counter[_Key | bool], levels: dict[_Key, int], first: int) -> int:
    """The level of a size whose headings stand under `above` (`_sizes_above`).

    Headings under nothing do not count where others stand under a size of the book: they are its foreword and its
    summary, set like the sections of its chapters. A size met once counts where it stands over nearly all of them, as the
    title of a report behind its cover does, or the titles of the articles of a magazine, each in a size of its own. A
    quotation set large between two chapters stands over fewer."""
    sizes = [(count, levels[key]) for key, count in above.items() if not isinstance(key, bool)]
    if sizes:
        return max(sizes)[1] + 1
    return first + 1 if above[True] >= _UNDER_ONE_TITLE * sum(above.values()) else first
