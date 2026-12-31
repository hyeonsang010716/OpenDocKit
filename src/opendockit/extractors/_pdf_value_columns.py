"""Columns of a ruled table that nothing drawn parts, read from its values: figures that stand under each other behind one blank
strip, row for row, are a column of their own beside the names or the figures before the strip.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from itertools import pairwise
import re
import unicodedata

from pdfplumber.table import Table

from opendockit._compat import sum
from opendockit.extractors._pdf_broken_rules import _is_value
from opendockit.extractors._pdf_model import _text_by_middle


_ROWS_MIN = 4  # cells of the column with text on both sides of the strip
_BOTH = 0.8  # of its cells have it
_STRIP = 1.5  # heights of a letter: how wide the strip is at least
_VALUES = 0.8  # of the texts on one side of the strip are figures
_MAX_CELLS = 4000
_ALIGNED = 2.0  # pt: a text that begins or ends this near to one of the column stands in it
_SIGNS = frozenset("-\u2212\u2013\u2014+\u00b1<>\u2264\u2265~\u2248()[]*/:%\u2030\u00b0")  # that say something of the figure beside them
_CLOSING = frozenset(")]*%\u2030\u00b0")  # of them, that end a text
_DAY, _HOUR = re.compile(r"\d{1,4}[./-]\d{1,2}(?:[./-]\d{1,4})?\.?"), re.compile(r"\d{1,2}:\d\d")
_CODE = 3  # letters: 'kr', 'EUR', 'mg'
_COUNT = 4  # digits: '12.', '1.1'


def _with_columns_of_values(page: object, table: object) -> object:
    """The table with the columns of its cells that nothing drawn parts, or `table` itself when there are none.

    A statistic is often ruled between its rows, with a line only behind the names or around groups of figures: '1,234 6.9
    13.8' stood in one cell, and which of the names over them each figure belongs to was not said. The strip between two such
    columns is blank from the top to the bottom, as wide as a letter and a half is high, and has text on both sides in four
    cells of five; on one side at least that is a figure in as many. A text over the strip in one cell of five at most is a cell
    over the two columns, and so is a text on one side of it that is no more than their title: one over the first figures, or
    one that does not stand in line with them ('Women' over 'n' and '%'). Written over one column, it would be missing over the
    other. A line that other rows have in the strip is the edge between the two.

    Only cells of one line are looked at: the days of a calendar, a list with marks and a form have blank strips too. So has a
    number before the name it counts ('1  Berlin'), a sign or a currency before its amount and a unit behind it: they stay with
    what they belong to. A box of one column is not looked at either: it is the frame of a list that the searches for a table
    without a grid read whole, with the names over it.
    Pinned by: test_pdf_value_columns.py."""
    if not getattr(table, "rows", None) or not _ROWS_MIN <= len(table.cells) <= _MAX_CELLS:
        return table
    columns: dict[tuple[int, int], list[tuple]] = {}
    for cell in table.cells:
        columns.setdefault((round(cell[0]), round(cell[2])), []).append(cell)
    if len(columns) < 2:
        return table
    edges = sorted({edge for cell in table.cells for edge in (cell[0], cell[2])})
    parted: dict[tuple, list[float]] = {}
    for cells in columns.values():
        if len(cells) >= _ROWS_MIN:
            parted.update(_parted(page, cells, edges))
    if not parted:
        return table
    return Table(table.page, [(left, cell[1], right, cell[3]) for cell in table.cells
                              for left, right in pairwise(parted.get(cell, (cell[0], cell[2])))])


def _parted(page: object, cells: list[tuple], edges: list[float]) -> dict[tuple, list[float]]:
    """The edges (left to right) of the parts of each cell of one column, for the cells that have more than one. An edge that is
    not among `edges`, those of the table, is added to them, for the other columns."""
    middles, ordered = _text_by_middle(page)
    texts: dict[tuple, list[dict]] = {}
    for cell in cells:
        inside = [char for char in ordered[bisect_left(middles, cell[1]):bisect_right(middles, cell[3])]
                  if char["text"].strip() and cell[0] <= (char["x0"] + char["x1"]) / 2 <= cell[2]]
        if inside:
            if any(unicodedata.bidirectional(char["text"][0]) in ("R", "AL") for char in inside):
                return {}
            texts[cell] = sorted(inside, key=lambda char: char["x0"])
    if len(texts) < _ROWS_MIN:
        return {}
    heights = sorted(char["bottom"] - char["top"] for inside in texts.values() for char in inside)
    strips = _strips(list(texts.values()), heights[len(heights) // 2])
    parted: dict[tuple, list[float]] = {}
    start = float("-inf")
    for number, (left, right) in enumerate(strips):
        middle = min((edge for edge in edges if left - 1 <= edge <= right + 1), key=lambda edge: abs(edge - (left + right) / 2),
                     default=(left + right) / 2)
        end = strips[number + 1][0] if number + 1 < len(strips) else float("inf")
        parts = {cell: _sides(inside, middle) for cell, inside in texts.items()}
        both = {cell: sides for cell, sides in parts.items() if sides is not None and all(sides)}
        if len(both) < max(_ROWS_MIN, _BOTH * len(texts)) or not all(map(_is_one_line, (texts[cell] for cell in both))):
            continue
        if not _are_columns([("".join(char["text"] for char in before if char["x0"] >= start),
                              "".join(char["text"] for char in after if char["x0"] <= end)) for before, after in both.values()]):
            continue
        start = middle
        if middle not in edges:
            edges.append(middle)
        first = min(cell[1] for cell in both)
        for cell in cells:
            sides = parts.get(cell, ())
            if cell not in parts or sides is not None and (all(sides) or cell[1] >= first and _is_in_line(sides, both.values())):
                parted.setdefault(cell, [cell[0], cell[2]]).append(middle)
    return {cell: sorted(found) for cell, found in parted.items()}


def _is_in_line(sides: tuple[list[dict], list[dict]], both: Iterable[tuple[list[dict], list[dict]]]) -> bool:
    """Whether a text on one side of a strip begins or ends where one of the column on that side does."""
    place = 0 if sides[0] else 1
    text = sides[place]
    return any(abs(text[0]["x0"] - other[place][0]["x0"]) <= _ALIGNED or abs(text[-1]["x1"] - other[place][-1]["x1"]) <= _ALIGNED
               for other in both)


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
    """Whether the texts on the two sides of a strip are two columns: figures on one side at least, and neither side only what
    belongs to the other: a sign, a currency, a unit, or the count or the mark of a text."""
    enough = _VALUES * len(sides)
    if not any(sum(_is_value(side[place]) for side in sides) >= enough for place in (0, 1)):
        return False
    if sum(before[-1:] in _SIGNS - _CLOSING or bool(_DAY.fullmatch(before) and _HOUR.match(after)) for before, after in sides) * 2 > len(sides):
        return False  # '13.8 ±' before '0.3', '01.02.2024' before '10:01'
    for place in (0, 1):
        if place and all(before.startswith(after) for before, after in sides):
            break  # the currency of the next column, as the one before
        texts = [side[place] for side in sides]
        if sum(set(text) <= _SIGNS for text in texts) * 2 > len(texts) or place == 0 and sum(
                unicodedata.category(text[-1]) == "Sc" for text in texts if text) * 2 > len(texts):
            return False
        codes = {text.strip("-./") for text in texts}
        if len(codes) <= 2 and all(unicodedata.category(code[0]) == "Sc" if len(code) == 1 and not code.isalpha() else
                                   code.replace("/", "").isalpha() and len(code) <= _CODE for code in codes if code):
            return False  # 'kr', 'EUR', 'mg'
    if sum(_is_value(after) for _, after in sides) >= enough:
        return True
    counts = [re.sub(r"[().]", "", before) for before, _ in sides]
    return sum(count.isdigit() and len(count) <= _COUNT or not any(map(str.isalnum, count)) for count in counts) < enough
