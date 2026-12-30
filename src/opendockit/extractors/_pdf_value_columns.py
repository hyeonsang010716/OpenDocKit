"""Columns of a ruled table that nothing drawn parts, read from its values: figures that stand under each other behind one blank
strip, row for row, are a column of their own beside the names or the figures before the strip.
"""

from bisect import bisect_left, bisect_right
from itertools import pairwise
import unicodedata

from pdfplumber.table import Table

from opendockit._compat import sum
from opendockit.extractors._pdf_artifacts import _is_sideways
from opendockit.extractors._pdf_broken_rules import _is_value
from opendockit.extractors._pdf_model import _text_by_middle


_ROWS_MIN = 4  # cells of the column with text on both sides of the strip
_BOTH = 0.8  # of its cells have it
_STRIP = 1.5  # heights of a letter: how wide the strip is at least
_VALUES = 0.8  # of the texts on one side of the strip are figures
_MAX_CELLS = 4000


def _with_columns_of_values(page: object, table: object) -> object:
    """The table with the columns of its cells that nothing drawn parts, or `table` itself when there are none.

    A statistic is often ruled between its rows, with a line only behind the names or around groups of figures: '1,234 6.9
    13.8' stood in one cell, and which of the names over them each figure belongs to was not said. The strip between two such
    columns is blank from the top to the bottom, as wide as a letter and a half is high, and has text on both sides in four
    cells of five; on one side at least that is a figure in as many. A text over the strip in one cell of five at most (the
    names over both columns, a title between the rows) is a cell over the two.

    Only cells of one line are looked at: the days of a calendar, a list with marks and a form have blank strips too. So has a
    number before the name it counts ('1  Berlin'), and the sign or the letters of a currency before its amount: both stay with
    what they stand before. A box of one column is not looked at either: it is the frame of a list that the searches for a table
    without a grid read whole, with the names over it.
    Pinned by: test_pdf_value_columns.py."""
    if not getattr(table, "rows", None) or not _ROWS_MIN <= len(table.cells) <= _MAX_CELLS:
        return table
    columns: dict[tuple[int, int], list[tuple]] = {}
    for cell in table.cells:
        columns.setdefault((round(cell[0]), round(cell[2])), []).append(cell)
    if len(columns) < 2:
        return table
    parted: dict[tuple, list[float]] = {}
    for cells in columns.values():
        if len(cells) >= _ROWS_MIN:
            parted.update(_parted(page, cells))
    if not parted:
        return table
    return Table(table.page, [(left, cell[1], right, cell[3]) for cell in table.cells
                              for left, right in pairwise(parted.get(cell, (cell[0], cell[2])))])


def _parted(page: object, cells: list[tuple]) -> dict[tuple, list[float]]:
    """The edges (left to right) of the parts of each cell of one column, for the cells that have more than one."""
    middles, ordered = _text_by_middle(page)
    texts: dict[tuple, list[dict]] = {}
    for cell in cells:
        inside = [char for char in ordered[bisect_left(middles, cell[1]):bisect_right(middles, cell[3])]
                  if char["text"].strip() and cell[0] <= (char["x0"] + char["x1"]) / 2 <= cell[2]]
        if inside:
            if any(map(_is_sideways, inside)):
                return {}
            texts[cell] = sorted(inside, key=lambda char: char["x0"])
    if len(texts) < _ROWS_MIN:
        return {}
    heights = sorted(char["bottom"] - char["top"] for inside in texts.values() for char in inside)
    height = heights[len(heights) // 2]
    parted: dict[tuple, list[float]] = {}
    start = float("-inf")
    for left, right in _strips(list(texts.values()), height):
        middle = (left + right) / 2
        parts = {cell: _sides(inside, middle) for cell, inside in texts.items()}
        both = {cell: sides for cell, sides in parts.items() if sides is not None and all(sides)}
        if len(both) < max(_ROWS_MIN, _BOTH * len(texts)) or not all(map(_is_one_line, (texts[cell] for cell in both))):
            continue
        if not _are_columns([("".join(char["text"] for char in before if char["x0"] >= start),
                              "".join(char["text"] for char in after)) for before, after in both.values()]):
            continue
        start = middle
        for cell in cells:
            if cell not in parts or parts[cell] is not None:
                parted.setdefault(cell, [cell[0], cell[2]]).append(middle)
    return {cell: sorted(edges) for cell, edges in parted.items()}


def _strips(texts: list[list[dict]], height: float) -> list[tuple[float, float]]:
    """The strips, wide enough, that the text of one cell of five at most stands in."""
    ends = []
    for inside in texts:
        start, end = inside[0]["x0"], inside[0]["x1"]
        for char in inside[1:]:
            if char["x0"] - end > height / 2:
                ends += [(start, 1), (end, -1)]
                start = char["x0"]
            end = max(end, char["x1"])
        ends += [(start, 1), (end, -1)]
    strips, held, left = [], 0, None
    limit = len(texts) * (1 - _BOTH)
    for x, step in sorted(ends):
        before, held = held, held + step
        if before > limit >= held:
            left = x
        elif held > limit >= before and left is not None:
            if x - left >= _STRIP * height:
                strips.append((left, x))
            left = None
    return strips


def _sides(inside: list[dict], middle: float) -> tuple[list[dict], list[dict]] | None:
    """The letters left and right of a strip, None where the text runs on over it."""
    left = [char for char in inside if char["x1"] <= middle]
    right = [char for char in inside if char["x0"] >= middle]
    if len(left) + len(right) < len(inside):
        return None
    if left and right and right[0]["x0"] - max(char["x1"] for char in left) < (right[0]["bottom"] - right[0]["top"]) * _STRIP / 2:
        return None
    return left, right


def _is_one_line(inside: list[dict]) -> bool:
    return max(char["top"] for char in inside) < min(char["bottom"] for char in inside)


def _are_columns(sides: list[tuple[str, str]]) -> bool:
    """Whether the texts on the two sides of a strip are two columns: figures on one side at least, and before the strip neither
    the sign of a currency nor a count or a mark that belongs to the text after it."""
    enough = _VALUES * len(sides)
    if not any(sum(_is_value(side[place]) for side in sides) >= enough for place in (0, 1)):
        return False
    if sum(before[-1:] != "" and unicodedata.category(before[-1]) == "Sc" for before, _ in sides) > len(sides) - enough:
        return False
    if len({before for before, _ in sides}) == 1 and sides[0][0].isalpha() and len(sides[0][0]) <= 3:
        return False  # 'kr', 'EUR'
    if sum(_is_value(after) for _, after in sides) >= enough:
        return True
    counts = [before.strip("().") for before, _ in sides]
    return sum(count.isdigit() and len(count) <= 3 or not any(map(str.isalnum, count)) for count in counts) < enough
