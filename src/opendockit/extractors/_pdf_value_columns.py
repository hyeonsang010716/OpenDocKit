"""Columns of a ruled table that nothing drawn parts, read from its values: figures that stand under each other behind one blank
strip, row for row, are a column of their own beside the names or the figures before the strip.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Iterable
from itertools import dropwhile, pairwise
from operator import itemgetter
import re
import unicodedata

from pdfplumber.table import Table

from opendockit._compat import sum
from opendockit.extractors._pdf_broken_rules import _is_value
from opendockit.extractors._pdf_model import _text_by_middle
from opendockit.extractors._pdf_value_rows import _lines, _with_rows_of_values


_ROWS_MIN = 4  # cells of the column with text on both sides of the strip
_BOTH = 0.8  # of its cells have it
_STRIP = 1.5  # heights of a letter: how wide the strip is at least
_VALUES = 0.8  # of the texts on one side of the strip are figures
_MAX_CELLS = 4000
_ALIGNED = 2.0  # pt: a text that begins or ends this near to one of the column stands in it
_SIGNS = frozenset("-\u2212\u2013\u2014+\u00b1<>\u2264\u2265~\u2248()[]*/:%\u2030\u00b0")  # that say something of the figure beside them
_CLOSING = frozenset(")]*%\u2030\u00b0")  # of them, that end a text
_DAY, _HOUR = re.compile(r"\d{1,4}[./-]\d{1,2}(?:[./-]\d{1,4})?\.?"), re.compile(r"\d{1,2}:\d\d")
_DIGIT = re.compile(r"\d")
_CODE = 3  # letters: 'kr', 'EUR', 'mg'
_COUNT = 4  # digits: '12.', '1.1'


class _Texts:
    """The text of the cells of a page: the letters between two heights are put in order once for all the cells that stand there."""

    __slots__ = ("_bands", "_middles", "_ordered")

    def __init__(self, page: object) -> None:
        self._middles, self._ordered = _text_by_middle(page)
        self._bands: dict[tuple[float, float], tuple[list[float], list[dict]]] = {}

    def of(self, cell: tuple) -> list[dict]:
        """The letters of a cell from left to right."""
        band = self._bands.get((cell[1], cell[3]))
        if band is None:
            letters = [((char["x0"] + char["x1"]) / 2, char) for char in self._ordered[
                bisect_left(self._middles, cell[1]):bisect_right(self._middles, cell[3])] if char["text"].strip()]
            letters.sort(key=itemgetter(0))
            band = self._bands[cell[1], cell[3]] = [centre for centre, _ in letters], [char for _, char in letters]
        return band[1][bisect_left(band[0], cell[0]):bisect_right(band[0], cell[2])]

    def lines(self, cell: tuple) -> list[list[dict]]:
        inside = self.of(cell)
        return [inside] if inside and _is_one_line(inside) else _lines(sorted(inside, key=_height_of))


def _height_of(char: dict) -> float:
    return (char["top"] + char["bottom"]) / 2


def _with_columns_of_values(page: object, table: object) -> object:
    """The table with the columns of its cells that nothing drawn parts, or `table` itself when there are none.

    A statistic is often ruled between its rows, with a line only behind the names or around groups of figures: '1,234 6.9
    13.8' stood in one cell, and which of the names over them each figure belongs to was not said. The strip between two such
    columns is blank from the top to the bottom, as wide as a letter and a half is high, and has text on both sides in four
    cells of five; on one side at least that is a figure in as many. A text over the strip in one cell of five at most is a cell
    over the two columns, and so is a text on one side of it that is no more than their title: one over the first figures, or
    one that does not stand in line with them ('Women' over 'n' and '%'). Written over one column, it would be missing over the
    other. A line that other rows have in the strip is the edge between the two.

    Cells of several lines are looked at line by line, once the others are parted (`_with_stacked_columns`). A number before the
    name it counts ('1  Berlin'), a sign or a currency before its amount and a unit behind it stay with what they belong to. A
    box of one column is not looked at either: it is the frame of a list that the searches for a table without a grid read whole,
    with the names over it.
    Pinned by: test_pdf_value_columns.py."""
    if not getattr(table, "rows", None) or not 2 <= len(table.cells) <= _MAX_CELLS:
        return table
    texts = _Texts(page)
    return _with_stacked_columns(page, _with_edges(table, _parted_columns(texts, table)), texts)


def _with_stacked_columns(page: object, table: object, texts: _Texts) -> object:
    """The table with the columns that stand in cells of several lines, one row of figures on each, or `table` itself.

    Where neither the rows nor the columns of a statistic are ruled apart, one cell holds a block of figures: '13.33 16.57 19.37'
    over '35.37 37.63 39.27'. The lines are asked as the cells are, and the columns are kept only where the figures then say the rows too
    (`_with_rows_of_values`), row by row of the table, or where the cells are single lines but for the names over them. The lines
    of a form and of a list have strips as well, and one long cell for each of two columns says less than the block did: which
    figure a line lacks ('75' of '500 500', '75', '20 18') is no longer seen.

    Pinned by: test_pdf_stacked_columns.py."""
    stacked = _parted_columns(texts, table, stacked=True)
    if not stacked:
        return table
    apart = _with_edges(table, stacked)
    rows = _with_rows_of_values(page, apart, stacked=True)
    if rows is apart and not _are_mostly_single(texts, stacked):
        return table
    whole = {(cell[1], cell[3]) for cell in rows.cells}
    kept = {cell: edges for cell, edges in stacked.items() if (cell[1], cell[3]) not in whole or not _holds_rows(texts, cell)}
    return rows if len(kept) == len(stacked) else _with_rows_of_values(page, _with_edges(table, kept), stacked=True)


def _holds_rows(texts: _Texts, cell: tuple) -> bool:
    """Whether two lines or more of a cell hold a figure."""
    return sum(any(char["text"].isdigit() for char in line) for line in texts.lines(cell)) > 1


def _with_edges(table: object, parted: dict[tuple, list[float]]) -> object:
    if not parted:
        return table
    return Table(table.page, [(left, cell[1], right, cell[3]) for cell in table.cells
                              for left, right in pairwise(parted.get(cell, (cell[0], cell[2])))])


def _are_mostly_single(texts: _Texts, cells: Iterable[tuple]) -> bool:
    """Whether four of five of the cells with text hold one line: the others are the names over them, on several lines."""
    filled = [inside for cell in cells if (inside := texts.of(cell))]
    return sum(map(_is_one_line, filled)) >= _BOTH * len(filled)


def _parted_columns(texts: _Texts, table: object, stacked: bool = False) -> dict[tuple, list[float]]:
    columns: dict[tuple[int, int], list[tuple]] = {}
    for cell in table.cells:
        columns.setdefault((round(cell[0]), round(cell[2])), []).append(cell)
    if len(columns) < 2:
        return {}
    edges = sorted({edge for cell in table.cells for edge in (cell[0], cell[2])})
    parted: dict[tuple, list[float]] = {}
    for cells in columns.values():
        if stacked or len(cells) >= _ROWS_MIN:
            parted.update(_parted(texts, cells, edges, stacked))
    return parted


def _parted(texts: _Texts, cells: list[tuple], edges: list[float], stacked: bool = False) -> dict[tuple, list[float]]:
    """The edges (left to right) of the parts of each cell of one column, for the cells that have more than one. An edge that is
    not among `edges`, those of the table, is added to them, for the other columns.

    Each cell is asked as a whole, or line by line (`stacked`)."""
    filled = {cell: inside for cell in sorted(cells, key=itemgetter(1)) if (inside := texts.of(cell))}
    if any(unicodedata.bidirectional(char["text"][0]) in ("R", "AL") for inside in filled.values() for char in inside):
        return {}
    if not stacked:
        return _parted_by(cells, {(cell, 0): inside for cell, inside in filled.items()}, edges)
    if all(map(_is_one_line, filled.values())):
        return {}
    return _parted_by(cells, {(cell, number): line for cell in filled for number, line in enumerate(texts.lines(cell))}, edges, stacked=True)


def _parted_by(cells: list[tuple], texts: dict[tuple[tuple, int], list[dict]], edges: list[float],
               stacked: bool = False) -> dict[tuple, list[float]]:
    """`_parted`, by the texts of the cells: each one's whole text, or its lines by their number (`stacked`)."""
    if len(texts) < _ROWS_MIN:
        return {}
    heights = sorted(char["bottom"] - char["top"] for inside in texts.values() for char in inside)
    strips = _strips(list(texts.values()), heights[len(heights) // 2])
    parted: dict[tuple, list[float]] = {}
    over: set[tuple] = set()  # the cells with columns of figures under a line that runs over a strip: parted at the others, half would be left
    start = float("-inf")
    for number, (left, right) in enumerate(strips):
        middle = min((edge for edge in edges if left - 1 <= edge <= right + 1), key=lambda edge: abs(edge - (left + right) / 2),
                     default=(left + right) / 2)
        end = strips[number + 1][0] if number + 1 < len(strips) else float("inf")
        parts = {at: _sides(inside, middle) for at, inside in texts.items()}
        both = {at: sides for at, sides in parts.items() if sides is not None and all(sides)}
        if len(both) < max(_ROWS_MIN, _BOTH * len(texts)) or not stacked and not all(_is_one_line(texts[at]) for at in both):
            continue
        sides = [("".join(char["text"] for char in before if char["x0"] >= start),
                  "".join(char["text"] for char in after if char["x0"] <= end)) for before, after in both.values()]
        if stacked:  # the lines of the names over the figures are none of their rows
            sides = list(dropwhile(lambda side: not _DIGIT.search(side[1]), sides))
        if len(sides) < _ROWS_MIN or not _are_columns(sides):
            continue
        start = middle
        if middle not in edges:
            edges.append(middle)
        first = min(cell[1] for cell, _ in both)
        lines_of: dict[tuple, list] = {}
        for (cell, _), line in parts.items():
            lines_of.setdefault(cell, []).append(line)
        for cell in cells:
            lines = lines_of.get(cell, ())
            if None in lines and any(line and all(line) for line in lines):
                over.add(cell)
            if None not in lines and (not lines or any(map(all, lines)) or cell[1] >= first and all(
                    _is_in_line(line, both.values()) for line in lines)):
                parted.setdefault(cell, [cell[0], cell[2]]).append(middle)
    return {cell: sorted(found) for cell, found in parted.items() if cell not in over}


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
