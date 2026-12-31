"""Rows of a table without a grid whose cells run over several lines, told by the space between them."""

from collections.abc import Sequence
from itertools import pairwise
import re

from opendockit._compat import sum


# In sizes of the text: lines nearer than `_LINE_LEAST` are of cells set in the middle of their rows, which this does not read;
# the space before a row is larger than the space between the lines of a cell by `_ROW_SPACE`, and those are no further apart
# than `_LINE_MOST`
_LINE_LEAST, _LINE_MOST, _ROW_SPACE = 0.9, 1.45, 0.12
# The lines that go on with a cell begin with a small letter in this share of the cells, of this many at least
_SMALL_LETTERS, _CELLS_LEAST = 0.4, 4
# The cells of a row are not all of one length: of the lines that go on, no more than the first share fill every column the line
# above fills (but the first), and no more than the second those and the first column too (a name under a name)
_AS_FULL, _AS_FULL_WITH_A_NAME = 0.95, 0.5
# Of the lines that go on, no more than this share fill a column the line above leaves empty, or have a new name (`_is_a_new_name`)
_ODD_LINES = 0.1
# A cell of figures alone: '12.5 %', '71.2 (8.1)', '0.4-1.9'
_FIGURES = re.compile(r"[^\w\s]{0,2}\s*\d[\d\s.,%()\[\]/+\-\u2010-\u2014\u2212\u00b1]*")


def _lines_that_go_on(cells: Sequence[Sequence[str]], middles: Sequence[float], bands: Sequence[int], size: float) -> set[int]:
    """The numbers of the lines that go on with the row of the line above, for a table set with more space between its rows than
    between the lines of a cell; empty for any other table.

    `cells` are the lines by column, `middles` their heights and `bands` the space between two rules each stands in. The space
    alone does not tell: groups of rows are set apart so too, and a table may have more space after every fifth row. The
    lines of a cell go on with a sentence, so they begin with a small letter, and no figure stands right under another; and
    the cells of a row end at different lines, where rows of one line each fill the same columns line after line. A name in
    the first column under a line without one begins a row, whatever the space: the line above it was a title or the end of
    another row
    (Pinned by: test_pdf_wrapped_rows.py)."""
    apart = {index: (middles[index] - middles[index - 1]) / size for index in range(1, len(cells)) if bands[index] == bands[index - 1]}
    steps = sorted(apart.values())
    if not steps or steps[0] < _LINE_LEAST:
        return set()
    most = next((lower for lower, upper in pairwise(steps) if upper - lower >= _ROW_SPACE), None)
    if most is None or most > _LINE_MOST:
        return set()
    goes_on = {index for index, step in apart.items() if step <= most and (cells[index - 1][0] or not cells[index][0])}
    first = int(len(cells[0]) > 2)  # beside the name of a group stand rows of one line too; of two columns it is one of the two
    as_full = [index for index in goes_on
               if all(below for above, below in zip(cells[index - 1][first:], cells[index][first:], strict=True) if above)]
    if len(as_full) > _AS_FULL * len(goes_on) or sum(bool(cells[index][0]) for index in as_full) > _AS_FULL_WITH_A_NAME * len(goes_on):
        return set()
    # Cells begin at the top of their row, so a line that goes on has no cell under an empty one: rows of one line each with a cell
    # left out here and there do. Nor has it a name of its own beside other cells
    header = next(index for index in range(1, len(cells) + 1) if index not in goes_on)  # the names of columns do begin with a capital
    begins = [index for index in as_full if index > header and _is_a_new_name(cells[index][0]) and any(cells[index][1:])]
    odd = [index for index in goes_on if any(below and not above for above, below in zip(cells[index - 1], cells[index], strict=True))]
    if max(len(begins), len(odd)) > _ODD_LINES * len(goes_on):
        return set()
    goes_on.difference_update(begins)
    under = [(above, below) for index in goes_on for above, below in zip(cells[index - 1][1:], cells[index][1:], strict=True) if above and below]
    if any(_FIGURES.fullmatch(above) and _FIGURES.fullmatch(below) for above, below in under):
        return set()
    letters = [below[0] for _, below in under if below[0].isalpha()]
    if len(letters) < _CELLS_LEAST or sum(letter.islower() for letter in letters) < _SMALL_LETTERS * len(letters):
        return set()
    return goes_on


def _is_a_new_name(name: str) -> bool:
    """Whether the first cell of a line begins as the name of a row does: not with a small letter, nor with a bracket."""
    return bool(name) and not name[0].islower() and name[0] not in "(["
