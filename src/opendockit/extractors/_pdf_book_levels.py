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


def _levels_in_a_book(pages: Sequence[_Page], headings: Sequence[tuple[_Page, _Key | None]], ranked: Sequence[_Key],
                      body_size: float) -> dict[_Key, int]:
    """Heading key → level in a document with a cover, empty for any other. `headings`: the page and the key of each
    heading, in order; `ranked`: their keys, the largest first.

    The pages before the text (`_pages_before_the_text`) repeat the title, the series and the publisher in sizes of their
    own. The largest is the title, `#`; the others, and a size met once behind them, take no level from the headings of
    the book. Each size of those stands one level under the size it most often follows, and never over a larger one.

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
    title = ranked[0] if ranked[0] not in sizes and any(key == ranked[0] for page, key in headings if id(page) in before) else None
    first = 2 if title else 1
    over = _followed_sizes(inside, sizes)
    levels: dict[_Key, int] = {}
    level = first
    for key in sizes:
        above = over[key]
        level = min(max(level, levels[above] + 1 if above else first), _BOOK_LEVELS_MAX)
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
    after it begins the text, and where no such pages are."""
    running = [sum(abs(line.size - body_size) <= 0.6 and line.x1 - line.x0 >= _RUNNING_WIDTH * body_size
                   for line in page.lines) >= _RUNNING_LINES for page in pages]
    start = next((at for at in range(len(running) - 1) if running[at] and running[at + 1]), 0)
    return start if start > 1 and not running[0] else 0


def _followed_sizes(headings: Sequence[_Key], sizes: Sequence[_Key]) -> dict[_Key, _Key | None]:
    """The larger size each of `sizes` most often stands under (None: under none of them)."""
    rank = {key: at for at, key in enumerate(sizes)}
    above: dict[_Key, Counter[_Key | None]] = defaultdict(Counter)
    open_sizes: list[_Key] = []
    for key in headings:
        if key not in rank:
            continue
        while open_sizes and rank[open_sizes[-1]] >= rank[key]:
            open_sizes.pop()
        above[key][open_sizes[-1] if open_sizes else None] += 1
        open_sizes.append(key)
    return {key: above[key].most_common(1)[0][0] for key in sizes}
