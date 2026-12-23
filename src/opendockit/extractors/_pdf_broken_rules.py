"""Rows of a ruled table that no horizontal rule parts, read from its vertical rules: a program that writes a table row by
row (TeX above all) draws them in pieces, one for each row, and where every one of them is broken a row ends.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Callable
from itertools import accumulate, pairwise
from operator import itemgetter
import statistics

from pdfplumber.table import Table

from opendockit._compat import sum
from opendockit.extractors._pdf_artifacts import _is_sideways
from opendockit.extractors._pdf_cell_text import _char_lines, _soft_wrapped
from opendockit.extractors._pdf_chars import _text_from_chars
from opendockit.extractors._pdf_model import _BoxIndex, _page_index, _text_by_middle


# Two pieces of a vertical rule meet when the lower one starts within this distance (pt) of the end of the upper one: TeX
# rounds the ends of its pieces. A dashed rule leaves more.
_PIECES_MEET = 1.0
# The vertical rules of a row break at one height when the breaks lie within this distance (pt).
_SAME_BREAK = 1.5
# Share of the height of a row a vertical rule covers at least to be one of its rules.
_THROUGH_THE_ROW = 0.8
# A character stands across a break when its middle lies within this share of its height of it.
_ACROSS_A_BREAK = 0.25
# A line is set over two rows when it lies between the lines the other cells have in them, this share of the way at least from
# either.
_BETWEEN_THE_LINES = 0.3
# The lines of a label are at most this many rows apart.
_LINES_OF_A_LABEL = 1.1
# Lines of a cell closer than this many rows, one of them across a break, are out of step with the rows; names set over groups
# of rows are further apart.
_LINES_OUT_OF_STEP = 1.5
# Share of the height of a cell over several rows that its lines cover when they are rows of their own.
_FILLS_THE_CELL = 0.7


# One place of a page where vertical rules run: its x position, and each stretch of touching pieces as (top, bottom, heights
# where two pieces meet).
_Column = tuple[float, list[tuple[float, float, list[float]]]]


class _Cell:
    """A cell of a row that may be parted: its box, its characters from the top down with their middles, and what is asked for
    each break of the row and so read once (a row of 800 lines took ten times as long)."""

    __slots__ = ("box", "chars", "line_middles", "lines", "margin", "middles", "pictures")

    def __init__(self, box: tuple, chars: list[dict], pictures: list[dict]) -> None:
        self.box, self.chars = box, chars
        self.middles = [(char["top"] + char["bottom"]) / 2 for char in chars]
        # a picture under the text of a cell says nothing about its rows
        self.pictures = [(picture["top"], picture["bottom"]) for picture in pictures if not chars
                         and box[0] - 2 <= picture["x0"] and picture["x1"] <= box[2] + 2]
        self.lines = _char_lines(chars)
        self.line_middles = list(accumulate(((line[0]["top"] + line[0]["bottom"]) / 2 for line in self.lines), max))
        self.margin = max(0.0, min(line[0]["x0"] for line in self.lines) - box[0]) if chars else 0.0

    def between(self, upper: float, lower: float) -> list[dict]:
        """The characters whose middle lies between two heights."""
        return self.chars[bisect_left(self.middles, upper):bisect_left(self.middles, lower)]


def _with_rows_between_breaks(page: object, table: object, verticals: Callable[[], list[dict]]) -> object:
    """The table with the rows of its cells that no horizontal rule parts, or `table` itself when there are none.
    `verticals` gives the page's vertical rules in order of their x position.

    A paper sets a table with rules above and under its header and at its end, and vertical rules between its columns: the
    pieces of those are joined before cells are looked for, and ten rows became one row whose cells held ten lines
    each, where nothing says any more which value goes with which name. The breaks between the pieces are the only trace of
    the rows on the page. The number of lines in the cells is none: cells of as many lines each stand side by side in
    forms and tables of text everywhere.

    A cell is parted where every vertical rule through its row is broken (`_breaks_of_row`), and stays whole where it is a label
    set over the rows beside it (`_is_label_over_rows`), so it is written on each of them as any merged cell. Pinned by:
    test_pdf_broken_rules.py.
    """
    if not getattr(table, "rows", None) or len(table.columns) < 2:
        return table
    columns = _page_index(page, "broken_verticals", lambda: _broken_columns(verticals()))
    x0, top, x1, bottom = table.bbox
    beside = columns[bisect_left(columns, x0 - 2, key=itemgetter(0)):bisect_right(columns, x1 + 2, key=itemgetter(0))]
    if not any(breaks for column in beside for _, _, breaks in _stretches_within(column, top, bottom)):
        return table
    nearby = _BoxIndex(table.cells)
    rows = _rows_of_cells(table)
    parted: dict[tuple, list[float]] = {}
    in_step: dict[tuple, bool] = {}  # of each cell over several rows, whether it holds no rows of its own
    for index, ((upper, lower), cells) in enumerate(rows):
        found = _breaks_of_row(beside, upper, lower)
        if not found or len(cells) < 2:
            continue
        higher = [cell for cell in nearby.near((x0, upper, x1, lower))
                  if cell[1] < upper + 1 and cell[3] > lower - 1 and cell[3] - cell[1] > lower - upper + 2]
        for cell in higher:
            if cell not in in_step:
                in_step[cell] = not _has_rows_of_its_own(page, cell)
        if all(in_step[cell] for cell in higher):
            # a header is as many rows deep as the cells of its first row ('School' beside 'Passed' over 'Distinc-/tion')
            heads = len(rows) > 1 and (index == 0 or any(cell[1] < top + 1 for cell in higher))
            parted.update(_parted_cells(page, cells, [upper, *found, lower], heads=heads,
                                        labelled=any(cell[0] < cells[0][0] for cell in higher)))
    if not parted:
        return table
    return Table(table.page, [(cell[0], upper, cell[2], lower) for cell in table.cells
                              for upper, lower in pairwise(parted.get(cell, (cell[1], cell[3])))])


def _broken_columns(verticals: list[dict]) -> list[_Column]:
    """The places of the page where vertical rules run (`_Column`), from the rules in order of their x position."""
    groups: list[list[dict]] = []
    for edge in verticals:
        if groups and edge["x0"] - groups[-1][-1]["x0"] <= 0.5:
            groups[-1].append(edge)
        else:
            groups.append([edge])
    columns = []
    for group in groups:
        stretches: list[tuple[float, float, list[float]]] = []
        for edge in sorted(group, key=lambda edge: (edge["top"], -edge["bottom"])):
            if not stretches or edge["top"] > stretches[-1][1] + _PIECES_MEET:
                stretches.append((edge["top"], edge["bottom"], []))
                continue
            start, end, breaks = stretches[-1]
            if edge["bottom"] <= end:
                continue  # drawn within a longer piece: the rule goes on there
            if edge["top"] >= end - _PIECES_MEET:
                breaks.append((edge["top"] + end) / 2)
            stretches[-1] = (start, edge["bottom"], breaks)
        columns.append((group[0]["x0"], stretches))
    return columns


def _rows_of_cells(table: object) -> list[tuple[tuple[float, float], list[tuple]]]:
    """The cells of the table by row, as ((top, bottom), cells): those of one top and one bottom, and no cell that a merge
    makes higher than its row."""
    edges: list[float] = []
    for y in sorted({y for cell in table.cells for y in (cell[1], cell[3])}):
        if not edges or y - edges[-1] > 1:
            edges.append(y)
    rows: dict[int, list[tuple]] = {index: [] for index in range(len(edges) - 1)}
    for cell in table.cells:
        index = bisect_right(edges, cell[1]) - 1
        if index + 1 < len(edges) and abs(cell[3] - edges[index + 1]) <= 1:
            rows[index].append(cell)
    return [((edges[index], edges[index + 1]), sorted(cells)) for index, cells in rows.items()]


def _stretches_within(column: _Column, upper: float, lower: float) -> list[tuple[float, float, list[float]]]:
    """The stretches of a column that reach between `upper` and `lower`, each with its breaks there, the two ends left out.
    The stretches lie one under another."""
    stretches = column[1]
    first = max(0, bisect_right(stretches, upper, key=itemgetter(0)) - 1)
    return [(start, end, breaks[bisect_right(breaks, upper + _SAME_BREAK):bisect_left(breaks, lower - _SAME_BREAK)])
            for start, end, breaks in stretches[first:bisect_left(stretches, lower, key=itemgetter(0))]]


def _breaks_of_row(columns: list[_Column], upper: float, lower: float) -> list[float]:
    """The heights between `upper` and `lower` at which every vertical rule that runs through that row is broken."""
    through = [breaks for column in columns for start, end, breaks in _stretches_within(column, upper, lower)
               if min(end, lower) - max(start, upper) >= (lower - upper) * _THROUGH_THE_ROW]
    if not through:
        return []
    return [y for y in through[0] if all(_has_near(breaks, y) for breaks in through[1:])]


def _has_near(heights: list[float], y: float) -> bool:
    """Whether one of the ascending `heights` lies within `_SAME_BREAK` of `y`."""
    index = bisect_left(heights, y - _SAME_BREAK)
    return index < len(heights) and heights[index] <= y + _SAME_BREAK


def _parted_cells(page: object, cells: list[tuple], edges: list[float], heads: bool, labelled: bool) -> dict[
        tuple, list[float]]:
    """The edges of the rows within each of the `cells` of one row of the table that is parted. `edges` are the top of the row,
    the heights where its vertical rules break, and its bottom; `heads` says that it may be of the header,
    `labelled` that a cell over several rows stands left of it.

    Nothing is parted unless two rows, and more than half of them, would hold two cells beside the labels set over
    them, or when a cell of several lines stands across a break: its lines are out of step with the rows (the two sides of a
    balance sheet). A stretch that only goes on with the cells above it (`_goes_on`) belongs to the row above, and one
    without text at the top to the row below (some programs draw the first 5pt of the sides of a cell on their own). The
    first row of a table is most often its header, of two lines as it may be ('First' / 'release'): it is parted only when
    two of its rows hold values, and so is a row a cell of the first one reaches into.
    """
    middles, ordered = _text_by_middle(page)
    chars = ordered[bisect_left(middles, edges[0]):bisect_right(middles, edges[-1])]
    inside = [_Cell(cell, [char for char in chars if cell[0] <= (char["x0"] + char["x1"]) / 2 <= cell[2]], page.images)
              for cell in cells]
    over = _set_over_two_rows(inside, edges)
    whole = [_is_label_over_rows(cell, edges, heights, first=index == 0)
             for index, (cell, heights) in enumerate(zip(inside, over, strict=True))]
    beside = [cell for cell, label in zip(inside, whole, strict=True) if not label]
    crossed = [heights for heights, label in zip(over, whole, strict=True) if not label]
    pitch = (edges[-1] - edges[0]) / (len(edges) - 1)
    if any(heights and any(below - above < pitch * _LINES_OUT_OF_STEP for above, below in pairwise(cell.line_middles))
           for cell, heights in zip(beside, crossed, strict=True)):
        return {}

    # Text that fills its cells runs on from line to line and from row to row alike: a table with cells of several lines
    # between two breaks is asked whether a row is only the next line of the one above (`_is_wrapped`)
    parts = [[cell.between(upper, lower) for cell in beside] for upper, lower in pairwise(edges)]
    in_lines = any(part and _has_lines(part) for row in parts for part in row)
    texts = [["".join(char["text"] for char in part) for part in row] for row in parts]
    kept, rows = [edges[0]], [texts[0]]
    for y, row in zip(edges[1:-1], texts[1:], strict=True):
        standing = [text if y not in heights else "" for text, heights in zip(row, crossed, strict=True)]
        valued = any(map(_is_value, standing))
        # a number set over the break beside words is that of one entry ('4.2.' beside a sentence of two lines)
        if not any(rows[-1]) or not valued and (
                y in crossed[0] or _goes_on(standing, rows[-1], labelled or whole[0]) or (in_lines or not standing[0]) and _is_wrapped(beside, y)):
            rows[-1] = [above + own for above, own in zip(rows[-1], row, strict=True)]
        else:
            rows.append(row)
            kept.append(y)
    full = sum(sum(map(bool, row)) >= 2 for row in rows)
    if full < 2 or full * 2 <= len(rows) or heads and sum(any(map(_is_value, row)) for row in rows) < 2:
        return {}
    kept.append(edges[-1])
    return {cell.box: [y for y in kept if y not in heights] for cell, heights in zip(beside, crossed, strict=True)}


def _set_over_two_rows(cells: list[_Cell], edges: list[float]) -> list[set[float]]:
    """For each of the cells the breaks that a character, a picture or a line of it stands across. A line does that when it
    lies between the lines of the other cells: a name set over two rows is seldom right on the break between them."""
    found = [{y for y in edges[1:-1] if _is_across(cell, y)} for cell in cells]
    lines = [[_line_of(part) if (part := cell.between(upper, lower)) else None for cell in cells]
             for upper, lower in pairwise(edges)]
    held = [[line for line in row if line is not None] for row in lines]
    totals = [sum(row) for row in held]  # NaN, near which nothing lies, where a cell has several lines
    for index, y in enumerate(edges[1:-1]):
        for number, heights in enumerate(found):
            upper, lower = lines[index][number], lines[index + 1][number]
            if (upper is None) == (lower is None):
                continue
            own = upper if lower is None else lower
            counts = len(held[index]) - (upper is not None), len(held[index + 1]) - (lower is not None)
            if all(counts):
                above, below = (totals[index] - (upper or 0)) / counts[0], (totals[index + 1] - (lower or 0)) / counts[1]
                if _BETWEEN_THE_LINES * (below - above) < min(own - above, below - own):
                    heights.add(y)
    return found


def _line_of(chars: list[dict]) -> float:
    """The middle of the one line the characters stand on, NaN when they stand on several."""
    return float("nan") if _has_lines(chars) else statistics.median((char["top"] + char["bottom"]) / 2 for char in chars)


def _is_across(cell: _Cell, y: float) -> bool:
    """Whether a character or a picture of the cell stands across the height `y`."""
    if any(top < y - _PIECES_MEET and bottom > y + _PIECES_MEET for top, bottom in cell.pictures):
        return True
    near = bisect_left(cell.middles, y)
    return any(abs(cell.middles[index] - y) < (cell.chars[index]["bottom"] - cell.chars[index]["top"]) * _ACROSS_A_BREAK
               for index in (near - 1, near) if 0 <= index < len(cell.chars))


def _is_label_over_rows(cell: _Cell, edges: list[float], across: set[float], first: bool) -> bool:
    """Whether the text of a cell is a label over all the rows beside it: turned on its side, or a block of lines in the middle
    of the height that stands `across` a break. One on the line of a row is the text of that row ('ours' beside the second
    of three), but in the `first` column, where it leaves the first row empty: a name over three rows."""
    chars = cell.chars
    if any(map(_is_sideways, chars)):
        return True
    if _fills(chars, edges[0], edges[-1]) or not across and not first or not any(char["text"].isalpha() for char in chars):
        return False
    upper, lower = min(char["top"] for char in chars), max(char["bottom"] for char in chars)
    row = (edges[-1] - edges[0]) / (len(edges) - 1)
    return ((bool(across) or not cell.between(edges[0], edges[1]))
            and abs(upper + lower - edges[0] - edges[-1]) / 2 <= row * _ACROSS_A_BREAK
            and all(below - above <= row * _LINES_OF_A_LABEL for above, below in pairwise(cell.line_middles)))


def _has_lines(chars: list[dict]) -> bool:
    """Whether the characters of a cell stand on more than one line: one lies wholly under another."""
    return max(char["top"] for char in chars) >= min(char["bottom"] for char in chars)


def _has_rows_of_its_own(page: object, cell: tuple) -> bool:
    """Whether a cell over several rows of the table holds rows out of step with those beside it (`_fills`)."""
    middles, ordered = _text_by_middle(page)
    return _fills([char for char in ordered[bisect_left(middles, cell[1]):bisect_right(middles, cell[3])]
                   if cell[0] <= (char["x0"] + char["x1"]) / 2 <= cell[2] and not _is_sideways(char)], cell[1], cell[3])


def _fills(chars: list[dict], upper: float, lower: float) -> bool:
    """Whether the text of a cell runs in lines from its top to its bottom: they are rows of their own, no label over the rows
    beside them, each of which would be given all of the lines."""
    return bool(chars) and _has_lines(chars) and (
        max(char["bottom"] for char in chars) - min(char["top"] for char in chars) > (lower - upper) * _FILLS_THE_CELL)


def _goes_on(row: list[str], above: list[str], labelled: bool) -> bool:
    """Whether a stretch between two breaks only goes on with the row `above` it. It holds no value. It
    is a row of its own when it starts with text in the first cell. When it does not, or stands beside a label over the rows
    (`labelled`), it is one when it fills again every cell filled above, two at least: the first rows of a group whose name
    stands lower ('| | carrot | orange |' over '| Root | beet | red |') are no part of the group above. The text of a cell that
    stands across the break is not in `row`."""
    if row[0] and not labelled:
        return False
    others = [(upper, own) for upper, own in zip(above, row, strict=True)][0 if row[0] else 1:]
    return sum(bool(own) for _, own in others) < 2 or any(upper and not own for upper, own in others)


def _is_wrapped(beside: list[_Cell], y: float) -> bool:
    """Whether the text of the cells runs on over the height `y`: in more than half of those with a line on both sides of it,
    the line above has no room left for the first word of the line below (`_soft_wrapped`). In a table as wide as its texts
    the longest text of a column leaves no room either, but seldom in most columns of one row."""
    wrapped = []
    for cell in beside:
        below = bisect_left(cell.line_middles, y)
        if 0 < below < len(cell.lines):
            wrapped.append(_soft_wrapped(cell.lines[below - 1], cell.lines[below], cell.box[2] - cell.margin,
                                         _text_from_chars(cell.lines[below])))
    return sum(wrapped) * 2 > len(wrapped)


def _is_value(text: str) -> bool:
    """Whether the text of a cell, without its spaces, is a value: digits, at least as many as letters ('0.84±0.02', '12ms'),
    or signs alone ('✓', '–')."""
    letters = sum(char.isalpha() for char in text)
    return bool(text) and (letters == 0 or letters <= sum(char.isdigit() for char in text))
