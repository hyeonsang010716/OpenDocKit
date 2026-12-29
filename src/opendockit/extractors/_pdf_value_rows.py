"""Rows of a ruled table that nothing drawn parts, read from its values: figures that stand side by side in two columns or
more, line for line, are the rows of a price list, a rate table or a statistic ruled only between its columns.
"""

from bisect import bisect_left, bisect_right
from itertools import pairwise
import math
import re
import statistics

from pdfplumber.table import Table

from opendockit._compat import sum
from opendockit.extractors._pdf_artifacts import _is_sideways
from opendockit.extractors._pdf_broken_rules import _is_value, _rows_of_cells
from opendockit.extractors._pdf_cell_text import _char_lines, _soft_wrapped
from opendockit.extractors._pdf_chars import _text_from_chars
from opendockit.extractors._pdf_model import _text_by_middle


# Lines of values side by side, at least, to be rows. Two are as well an amount over its share, or an estimate over its error.
_ROWS_MIN = 3
# Columns of values, at least, or one at the right of the names of its rows (`_are_named`).
_VALUE_COLUMNS_MIN = 2
# Share of the lines of a cell that hold a value at least, for it to be one of these columns.
_VALUES_SHARE = 0.8
# Lines stand side by side when their middles lie within this share of the height of a line.
_IN_STEP = 0.35
# Two lines are one when they share more than this share of the height of the lower one: a raised mark beside its word.
_SAME_LINE = 0.4
# Cells a row may be parted into for each line of text in it: a grid of hundreds of empty columns beside two of values is none.
_CELLS_FOR_A_LINE = 10
# What is written for a value that is not there.
_NO_VALUE = re.compile(r"n/?a|n\.a\.|nil|none|all", re.IGNORECASE)


def _with_rows_of_values(page: object, table: object) -> object:
    """The table with the rows of its cells that nothing drawn parts, or `table` itself when there are none.

    A rate table or a statistic is often ruled between its columns only, or under every fifth row: its rows became one row
    whose cells held a list of figures each, joined with spaces where the column is narrow, and nothing said any more which
    figure goes with which name. As many lines in every cell is no sign of rows (lists and forms have it everywhere): figures
    side by side at one height, three times or more, with nothing in the row out of step with them, are.

    Pinned by: test_pdf_value_rows.py."""
    if not getattr(table, "rows", None) or len(table.columns) < _VALUE_COLUMNS_MIN:
        return table
    parted: dict[tuple, list[float]] = {}
    for (upper, lower), cells in _rows_of_cells(table):
        if len(cells) >= _VALUE_COLUMNS_MIN:
            edges = _edges_between_values(page, cells, upper, lower)
            if edges:
                parted.update(dict.fromkeys(cells, edges))
    if not parted:
        return table
    return Table(table.page, [(cell[0], upper, cell[2], lower) for cell in table.cells
                              for upper, lower in pairwise(parted.get(cell, (cell[1], cell[3])))])


def _edges_between_values(page: object, cells: list[tuple], upper: float, lower: float) -> list[float]:
    """The edges of the rows of values in the `cells` of one row of the table from `upper` to `lower`, or []."""
    middles, ordered = _text_by_middle(page)
    first, last = bisect_left(middles, upper), bisect_right(middles, lower)
    # most rows of most tables hold one line or two
    if last - first < _ROWS_MIN or middles[last - 1] - middles[first] < (_ROWS_MIN - 1) * 2 * _IN_STEP * min(
            char["bottom"] - char["top"] for char in ordered[first:last]):
        return []
    chars = sorted((char for char in ordered[first:last] if char["text"].strip() and math.isfinite(_centre(char))), key=_centre)
    centres = [_centre(char) for char in chars]
    columns: list[tuple[tuple, list[list[dict]]]] = []
    for cell in cells:
        inside = chars[bisect_left(centres, cell[0]):bisect_right(centres, cell[2])]
        if any(map(_is_sideways, inside)):
            return []
        if inside:
            columns.append((cell, _lines(inside)))
    values = [lines for _, lines in columns if len(lines) >= _ROWS_MIN and _are_values(lines)]
    if len(values) < _VALUE_COLUMNS_MIN and not (values and _are_named(columns, values[0])):
        return []
    rows = max(values, key=len)
    heights = [_middle(line) for line in rows]
    height = statistics.median(line[0]["bottom"] - line[0]["top"] for line in rows)
    slack = height * _IN_STEP
    if any(below - above < slack * 2 for above, below in pairwise(heights)):
        return []
    # the names of the rows stand in the first cell: a line of them may have no value (the title of the rows under it), or go
    # on in the next line
    named = columns[0][1] is not rows and not _are_values(columns[0][1])
    if any(not _in_step(lines, heights, slack) for _, lines in columns[1 if named else 0:]):
        return []
    tops = [(line[0]["top"], line[0]["bottom"]) for line in rows]
    if named:
        entries = _entries(*columns[0], heights, slack)
        if any(row < 0 and _is_beside(tops, top, bottom) for top, bottom, row in entries):
            return []  # out of step with the values: the two sides of a balance sheet
        tops = _with_entries(tops, entries)
    if len(tops) * len(cells) > sum(len(lines) for _, lines in columns) * _CELLS_FOR_A_LINE:
        return []
    return [upper, *((above[1] + below[0]) / 2 for above, below in pairwise(tops)), lower]


def _lines(chars: list[dict]) -> list[list[dict]]:
    """The lines of a cell, a raised or lowered mark in the line it stands beside."""
    lines: list[list[dict]] = []
    for line in _char_lines(chars):
        if lines:
            above = lines[-1]
            top, bottom = _extent(above)
            own_top, own_bottom = _extent(line)
            if min(bottom, own_bottom) - max(top, own_top) > min(bottom - top, own_bottom - own_top) * _SAME_LINE:
                above.extend(line)
                above.sort(key=lambda char: char["x0"])
                continue
        lines.append(line)
    return lines


def _extent(line: list[dict]) -> tuple[float, float]:
    return min(char["top"] for char in line), max(char["bottom"] for char in line)


def _entries(cell: tuple, lines: list[list[dict]], heights: list[float], slack: float) -> list[tuple[float, float, int]]:
    """The names in the first cell, each as (top, bottom, the number of its row of values or -1 when it has
    none). A line that wrapped goes on in the next one (`_soft_wrapped`)."""
    right = cell[2] - max(0.0, min(line[0]["x0"] for line in lines) - cell[0])
    found: list[tuple[float, float, int]] = []
    wrapped = False
    for number, line in enumerate(lines):
        middle, (top, bottom) = _middle(line), _extent(line)
        row = _row_at(heights, middle, slack)
        if wrapped and (row < 0 or found[-1][2] < 0):
            found[-1] = (found[-1][0], bottom, max(row, found[-1][2]))
        else:
            found.append((top, bottom, row))
        following = lines[number + 1] if number + 1 < len(lines) else None
        wrapped = following is not None and _soft_wrapped(line, following, right, _text_from_chars(following))
    # the values of a name of several lines may stand at its middle
    return [(top, bottom, row if row >= 0 else _row_at(heights, (top + bottom) / 2, slack)) for top, bottom, row in found]


def _is_beside(rows: list[tuple[float, float]], top: float, bottom: float) -> bool:
    """Whether a text from `top` to `bottom` stands beside one of the rows of values, more than touching it."""
    index = bisect_left(rows, (top, bottom))
    return any(min(rows[near][1], bottom) - max(rows[near][0], top) > (rows[near][1] - rows[near][0]) * _SAME_LINE
               for near in (index - 1, index) if 0 <= near < len(rows))


def _with_entries(rows: list[tuple[float, float]], entries: list[tuple[float, float, int]]) -> list[tuple[float, float]]:
    """The top and the bottom of every row: those of values, as high as their names, and the names without a value."""
    reach = list(rows)
    for top, bottom, row in entries:
        if row >= 0:
            reach[row] = min(reach[row][0], top), max(reach[row][1], bottom)
    return sorted([*reach, *((top, bottom) for top, bottom, row in entries if row < 0)])


def _are_named(columns: list[tuple[tuple, list[list[dict]]]], values: list[list[dict]]) -> bool:
    """Whether the cells with text are two, names and one column of `values` at their right: each line of the first has a
    word, and there are as many as values at least. Numbers at the left of words are those of the lines of a text."""
    return (len(columns) == 2 and columns[1][1] is values and len(columns[0][1]) >= len(values)
            and all(any(char["text"].isalpha() for char in line) for line in columns[0][1]))


def _are_values(lines: list[list[dict]]) -> bool:
    texts = ["".join(char["text"] for char in line) for line in lines]
    return sum(_is_value(text) or bool(_NO_VALUE.fullmatch(text)) for text in texts) >= len(texts) * _VALUES_SHARE


def _centre(char: dict) -> float:
    return (char["x0"] + char["x1"]) / 2


def _middle(line: list[dict]) -> float:
    return statistics.median((char["top"] + char["bottom"]) / 2 for char in line)


def _in_step(lines: list[list[dict]], heights: list[float], slack: float) -> bool:
    """Whether every one of the lines stands at one of the ascending `heights`."""
    return all(_row_at(heights, _middle(line), slack) >= 0 for line in lines)


def _row_at(heights: list[float], middle: float, slack: float) -> int:
    """The number of the height nearest to `middle`, -1 when none lies within `slack` of it."""
    index = bisect_left(heights, middle)
    near = [at for at in (index - 1, index) if 0 <= at < len(heights) and abs(heights[at] - middle) <= slack]
    return min(near, key=lambda at: abs(heights[at] - middle), default=-1)
