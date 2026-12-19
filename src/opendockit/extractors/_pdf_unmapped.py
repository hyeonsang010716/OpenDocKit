"""Pages whose fonts do not say what characters they draw.

A font cut down to the glyphs a document uses can be written without a table from its glyph numbers to Unicode. The page
looks right, and nothing in the file says what it reads: pdfminer writes such a glyph as `(cid:n)`, and it is left out of the
text. Most documents lose a few signs of a formula so and nothing else. Where a page loses its text, what is left of it is
headings without words and tables without values, and only its picture can be read.
"""

import re

from opendockit.extractors._pdf_links import relink_lines
from opendockit.extractors._pdf_model import _Page, _Table


_CID = re.compile(r"\(cid:\d+\)")
# A page that loses this share of its glyphs, and at least this many, has lost its text (`_unmapped_glyphs`). Of 8,730 real PDFs
# 318 hold a glyph without a mapping and 21 a page past this share: on each of them body text or the values of a table are
# gone. Between 10 % and 28 % the body is there, and the labels of a chart or the menu of a web page are not. No page loses
# its share with fewer than 26 glyphs; under a line of words it is bullets and signs (Pinned by:
# test_pdf_unmapped_glyphs.py).
_LOST_SHARE = 0.3
_LOST_MIN = 20


def _unmapped_glyphs(chars: list[dict]) -> tuple[int, bool]:
    """The number of glyphs without a mapping among the characters of a page, and whether it has lost its text so.

    A run of one glyph counts once in the share: the dots leading to a page number, or a border drawn with a sign, are many
    glyphs and no text."""
    lost = runs = seen = 0
    previous = None
    for char in chars:
        text = char["text"]
        unmapped = text.startswith("(cid:")
        lost += unmapped
        if text != previous and not text.isspace():
            previous = text
            seen += 1
            runs += unmapped
    return lost, runs >= _LOST_MIN and runs >= seen * _LOST_SHARE


def _is_lost_line(text: str) -> bool:
    """Whether the text of a line holds glyphs without a mapping and nothing else."""
    left, unmapped = _CID.subn("", text)
    return unmapped > 0 and not left.strip()


def _is_lost_table(table: _Table) -> bool:
    """Whether the cells of a table hold glyphs without a mapping and nothing else. Asked of the cells, not of the table as it
    is written: a value such as '<0.05>' or '---' reads like its markup (Pinned by:
    test_pdf_unmapped_glyphs.py::TestPageThatLostItsText::test_a_value_that_looks_like_markup_stays)."""
    cells = [cell for row in table.rows for cell in row if cell and cell.strip()]
    return bool(cells) and all(map(_is_lost_line, cells))


def _leave_out_lost_pieces(page: _Page) -> None:
    """Take the lines and tables of which nothing is left out of a page that has lost its text: they were written as headings
    without words (`###`) and tables of empty cells. One that holds a link stays for its address."""
    relink_lines(page.lines, page.link_entries)
    page.lines = [line for line in page.lines if line.links or not _is_lost_line(line.text)]
    page.tables = [table for table in page.tables if not _is_lost_table(table)
                   or any(table.x0 <= (x0 + x1) / 2 <= table.x1 and table.top <= (top + bottom) / 2 <= table.bottom
                          for _, _, x0, x1, top, bottom in page.link_entries)]
