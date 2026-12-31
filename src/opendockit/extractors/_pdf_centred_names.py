"""Names of groups of rows, each set in the middle of its rows, that stand in one cell for want of a line between them."""

from bisect import bisect_left, bisect_right
from itertools import pairwise

from opendockit.extractors._pdf_model import _text_by_middle


_NAME_GAP = 0.8  # of the height of a line: the space between two names; the lines of one name are closer
_ROW_SLACK = 0.15  # of the lowest row: how far from a side of a row the end of a group may come out


def _with_names_on_their_rows(page: object, table: object) -> object:
    """`table` found again with a line between the names that stand in one cell over several rows, each set in the middle of
    the rows it names. `table` itself when there is no such cell.

    A web page prints no line between two unshaded cells over several rows each: "Gender", "University" and "Academic year"
    were one cell beside seven rows, and every row was given all three names. Where a name stands says how far its rows
    reach: as far below it as above. The first group begins at the top of the cell, so its end follows, and from there the
    end of the next; the cell is parted only when each end falls on a side of a row and the last on the end of the cell.
    Not where every name would have one row: "Wire", "Size" and "(mm)" over a column are one name, and so is an address of
    four lines beside "Phone", "Fax", "E-mail" and "Web" (docs/decisions/core.md)
    (Pinned by: test_pdf_centred_names.py)."""
    sides = sorted({side for cell in table.cells for side in (cell[1], cell[3])})
    middles, ordered = _text_by_middle(page)
    cells, parted = [], False
    for cell in table.cells:
        x0, top, x1, bottom = cell
        inside = _sides_within(sides, top, bottom)
        ends = []
        if len(inside) >= 3:  # two rows at least
            chars = [char for char in ordered[bisect_right(middles, top):bisect_left(middles, bottom)]
                     if x0 < (char["x0"] + char["x1"]) / 2 < x1]
            ends = _ends_of_groups(_names(chars), inside)
            if len(ends) == len(inside) - 2:
                ends = []  # a line for each row: a name or an address over several lines stands so too
        parted = parted or bool(ends)
        cells += [(x0, above, x1, below) for above, below in pairwise([top, *ends, bottom])]
    return type(table)(table.page, cells) if parted else table


def _sides_within(sides: list[float], top: float, bottom: float) -> list[float]:
    """The sides of rows from `top` to `bottom`, those less than a point apart taken as one."""
    inside: list[float] = []
    for side in sides[bisect_left(sides, top - 1):bisect_right(sides, bottom + 1)]:
        if not inside or side - inside[-1] > 1:
            inside.append(side)
    return inside


def _names(chars: list[dict]) -> list[tuple[float, float]]:
    """(top, bottom) of each name in a cell: its lines, parted where the space between two is `_NAME_GAP` of a line."""
    names: list[list[float]] = []
    for char in sorted(chars, key=lambda char: char["top"]):
        if names and char["top"] - names[-1][1] < _NAME_GAP * (char["bottom"] - char["top"]):
            names[-1][1] = max(names[-1][1], char["bottom"])
        else:
            names.append([char["top"], char["bottom"]])
    return [(top, bottom) for top, bottom in names]


def _ends_of_groups(names: list[tuple[float, float]], sides: list[float]) -> list[float]:
    """The sides of rows (`sides`, those of the cell first and last) at which the groups of `names` end, without the last;
    empty when the names do not stand in the middle of groups of rows that fill the cell."""
    slack = _ROW_SLACK * min(below - above for above, below in pairwise(sides))
    ends = [sides[0]]
    for top, bottom in names:
        end = top + bottom - ends[-1]
        side = min(sides, key=lambda side: abs(side - end))
        if abs(side - end) > slack or side <= ends[-1]:
            return []
        ends.append(side)
    return ends[1:-1] if ends[-1] == sides[-1] else []
