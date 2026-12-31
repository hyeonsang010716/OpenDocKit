"""Tables of web pages printed to PDF whose cells are filled in every other row and that stand in a frame: the rows between the filled
ones get their cells, and the frame is no part of the table.

Pinned by: test_pdf_striped_tables.py"""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable
from itertools import pairwise

from opendockit._compat import sum
from opendockit.extractors._pdf_model import (
    _SHADE_MIN_SIDE,
    _TABLE_SETTINGS,
    _BoxIndex,
    _cropped,
    _fill_colour,
    _page_index,
    _region_on_page,
    _Table,
    _text_by_middle,
)
from opendockit.extractors._pdf_pdfminer import _CUT_OFF
from opendockit.extractors._pdf_shaded_tables import _rule_line
from opendockit.extractors._pdf_table_filters import _dropping_page_indexes


_GAP = 3.0  # points between two filled cells side by side, or two rows, at most: the spacing of the borders
_SPACE = 0.3  # points between them at least
_SAME = 1.0
_WHITE = 0.995
_MARGIN = 72.0  # points of the margin of a page that can hold its running lines
_PAST = 5.0  # points a table is drawn on past the edge of the page at least
_PADDING = 12.0  # points between two lines of a cell, or a line and the border of its cell, at most
_OFF_MIDDLE = 0.2  # of the lowest row, between the middle of a cell and that of its text at most: fonts stand higher or lower in their line
_WORD_SPACE = 0.5  # of the height of the letters, between two words of a text at most
_FRAME = 12.0  # points between the cells and the frame around them at most
# A row that is not filled is as high as this many of the highest filled row at most: higher, it is several rows
_HIGHEST = 2.5
_FILLED_MIN = 2  # filled rows with a cell in every column at least


def _striped_tables(page: object, tables: list[object], left_out: Callable[[object], bool]) -> list[object]:
    """The tables with the rows between filled ones. The frame around a table is found as a table of its own, and both become the same: it
    is kept once. The stripes beside a cell over several rows are a table inside the one found so, whose cells hold their text: they are
    left out."""
    kept, whole = [], []
    for table in tables:
        found = table if left_out(table) else _with_the_rows_between_filled_ones(page, table)
        if found is not table:
            if any(_is_within(found.bbox, box, _SAME) and _is_within(box, found.bbox, _SAME) for box in whole):
                continue
            whole.append(found.bbox)
        kept.append((found, found is not table))
    return [table for table, is_new in kept if is_new or not any(_is_within(table.bbox, box, _GAP) for box in whole)]


def _is_within(box: tuple[float, float, float, float], other: tuple[float, float, float, float], reach: float) -> bool:
    return box[0] >= other[0] - reach and box[1] >= other[1] - reach and box[2] <= other[2] + reach and box[3] <= other[3] + reach


def _with_the_rows_between_filled_ones(page: object, table: object) -> object:
    """The table found again with a cell in every column of the rows that are not filled, and without the frame around it. `table` itself
    where its filled cells are no such grid.

    wkhtmltopdf draws the cells of a table with stripes as filled boxes, and nothing for the cells of the rows between them. With a frame
    around the table these rows were one cell each ('Potassium 3.6 mmol/L 3.5-5.1 mmol/L'), and the space between frame and cells was
    an empty column on either side. The whole table is drawn on every page it stands on and cut at the edge of the page, so that the
    next page began with empty rows, and its columns were others: the names of the columns were not carried to it.
    """
    grid = _filled_grid(page, table.bbox)
    if grid is None:
        return table
    columns, rows, covered = _with_the_side_columns(table.bbox, *grid) if _goes_on(page, table.bbox)[0] else grid
    left, right = columns[0], columns[-1]
    middles, chars = _text_by_middle(page)
    first, last = _frame_ends(page, table.bbox)
    top, bottom = table.bbox[1] if first is None else first, table.bbox[3] if last is None else last
    around = chars[bisect_right(middles, top):bisect_left(middles, bottom)]
    inside = [char for char in around if left < (char["x0"] + char["x1"]) / 2 < right]
    rows, covered = _with_ends(page, table.bbox, columns, rows, covered, inside)
    rows, covered = _written([min(max(row, top), bottom) for row in rows], covered, inside)
    filled = _filled_rows(covered)
    highest = max((bottom - top for (top, bottom), is_filled in zip(pairwise(rows), filled, strict=True) if is_filled), default=0.0) * _HIGHEST
    if not covered or any(bottom - top > highest for (top, bottom), is_filled in zip(pairwise(rows), filled, strict=True) if not is_filled):
        return table
    verticals, horizontals = _borders(columns, rows, covered, inside)
    box = _region_on_page(page, left, rows[0], right, rows[-1])
    if box is None:
        return table
    found = _cropped(page, box).find_tables({**_TABLE_SETTINGS, "explicit_vertical_lines": verticals, "explicit_horizontal_lines": horizontals})
    if len(found) != 1 or len(found[0].columns) != len(columns) - 1:
        return table
    held, holds = (_BoxIndex([cell for cell in one.cells if cell]).holds for one in (table, found[0]))
    # What stands in the margins of the page is a running line
    if any(held(char) and not holds(char) for char in around if rows[0] < (char["top"] + char["bottom"]) / 2 < rows[-1]
           or page.bbox[1] + _MARGIN < char["bottom"] and char["top"] < page.bbox[3] - _MARGIN):
        return table
    return found[0]


def _with_the_side_columns(bbox: tuple[float, float, float, float], columns: list[float], rows: list[float], covered: list[list[int]]
                           ) -> tuple[list[float], list[float], list[list[int]]]:
    """The grid with the first or the last column where it has no filled cell: all rows of the page can lie beside one cell over several
    rows, which began on the page before. The frame stands further from the filled cells than on the other side then."""
    left, right = columns[0] - bbox[0], bbox[2] - columns[-1]
    if left > _FRAME >= right:
        return [bbox[0] + max(right, 0.0), *columns], rows, [[0, *row] for row in covered]
    if right > _FRAME >= left:
        return [*columns, bbox[2] - max(left, 0.0)], rows, [[*row, 0] for row in covered]
    return columns, rows, covered


def _fills(page: object) -> list[tuple[float, float, float, float]]:
    """(top, bottom, left, right) of the filled boxes of the page that are not quite white, from the top down. The stripes of a web page
    can be as light as #f9f9f9, which is white to `_is_shade`."""
    return sorted((rect["top"], rect["bottom"], rect["x0"], rect["x1"]) for rect in page.rects
                  if rect.get("fill") and not rect.get("stroke") and min(_fill_colour(rect.get("non_stroking_color")) or (1.0,)) < _WHITE
                  and min(rect["x1"] - rect["x0"], rect["bottom"] - rect["top"]) > _SHADE_MIN_SIDE)


def _filled_grid(page: object, bbox: tuple[float, float, float, float]) -> tuple[list[float], list[float], list[list[int]]] | None:
    """The borders of the columns and of the rows of a table by its filled cells, and for each row and column the number of the filled cell
    that covers it (from 1; 0 where none does). None where its filled boxes are no cells of one grid."""
    x0, top, x1, bottom = bbox
    shades = _page_index(page, "fills_by_top", lambda: _fills(page))
    boxes = [shade for shade in shades[bisect_left(shades, (top - _SAME,)):bisect_left(shades, (bottom,))]
             if shade[2] >= x0 - _SAME and shade[3] <= x1 + _SAME]
    if len(boxes) < _FILLED_MIN * 2:
        return None
    columns = _borders_of([side for box in boxes for side in box[2:]])
    rows = _borders_of([side for box in boxes for side in box[:2]])
    if len(columns) < 3 or len(rows) < 3:
        return None
    covered = [[0] * (len(columns) - 1) for _ in rows[1:]]
    for number, box in enumerate(boxes, 1):
        first, last, start, end = (bisect_left(borders, side - _GAP) for borders, side in
                                   ((rows, box[0]), (rows, box[1]), (columns, box[2]), (columns, box[3])))
        for row in covered[first:last]:
            row[start:end] = [number] * (end - start)
    filled = _filled_rows(covered)
    between = any(before and not row and after for before, row, after in zip(filled, filled[1:], filled[2:], strict=False))
    # The filled fields of a form have their names beside them: none of its rows is filled from one side to the other
    whole = any(is_filled and all(row) for is_filled, row in zip(filled, covered, strict=True))
    return (columns, rows, covered) if sum(filled) >= _FILLED_MIN and whole and between and _are_spaced(boxes) else None


def _filled_rows(covered: list[list[int]]) -> list[bool]:
    """Whether each row has filled cells of its own, two or more; a cell over several rows is no sign of it."""
    over = Counter(number for row in covered for number in set(row))
    return [len({number for number in row if number and over[number] == 1}) >= 2 for row in covered]


def _are_spaced(boxes: list[tuple[float, float, float, float]]) -> bool:
    """Whether the filled cells of a row leave the spacing of the borders between them. Those of other programs touch each other."""
    ordered = sorted(boxes, key=lambda box: (round(box[0]), box[2]))
    gaps = [after[2] - before[3] for before, after in pairwise(ordered) if round(before[0]) == round(after[0])]
    return bool(gaps) and min(gaps) >= _SPACE


def _borders_of(sides: list[float]) -> list[float]:
    """One border for the sides of boxes that lie within the spacing of two cells of each other."""
    groups: list[list[float]] = []
    for side in sorted(sides):
        if groups and side - groups[-1][0] <= _GAP:
            groups[-1].append(side)
        else:
            groups.append([side])
    return [(group[0] + group[-1]) / 2 for group in groups]


def _with_ends(page: object, bbox: tuple[float, float, float, float], columns: list[float], rows: list[float], covered: list[list[int]],
               chars: list[dict]) -> tuple[list[float], list[list[int]]]:
    """The rows with the one over the first filled row and the one under the last: up to a rule as wide as the table, or up to the end of
    its text where the table goes on past the page."""
    highest = max(bottom - top for (top, bottom), is_filled in zip(pairwise(rows), _filled_rows(covered), strict=True) if is_filled) * _HIGHEST
    rules = sorted(edge["top"] for edge in page.horizontal_edges if edge["x0"] <= columns[0] + _GAP and edge["x1"] >= columns[-1] - _GAP)
    over = [rule for rule in rules if rows[0] - highest <= rule < rows[0] - _GAP][-1:]
    under = [rule for rule in rules if rows[-1] + _GAP < rule <= rows[-1] + highest][:1]
    goes_on = _goes_on(page, bbox)
    if not over and goes_on[0]:
        edge = rows[0]
        for char in sorted(chars, key=lambda char: -char["bottom"]):
            if edge - _PADDING <= char["bottom"] <= rows[0] and rows[0] - char["top"] <= highest:
                edge = min(edge, char["top"])
        over = [edge - _SAME] if edge < rows[0] else []
    if not under and goes_on[1]:
        edge = rows[-1]
        for char in sorted(chars, key=lambda char: char["top"]):
            if rows[-1] <= char["top"] <= edge + _PADDING and char["bottom"] - rows[-1] <= highest:
                edge = max(edge, char["bottom"])
        under = [edge + _SAME] if edge > rows[-1] else []
    empty = [0] * (len(columns) - 1)
    return [*over, *rows, *under], [*([empty] if over else []), *covered, *([empty] if under else [])]


def _written(rows: list[float], covered: list[list[int]], chars: list[dict]) -> tuple[list[float], list[list[int]]]:
    """The rows from the first with text on this page to the last one."""
    middles = sorted((char["top"] + char["bottom"]) / 2 for char in chars)
    written = [number for number, (top, bottom) in enumerate(pairwise(rows)) if bisect_right(middles, top) < bisect_left(middles, bottom)]
    return (rows[written[0]:written[-1] + 2], covered[written[0]:written[-1] + 1]) if written else ([], [])


def _borders(columns: list[float], rows: list[float], covered: list[list[int]], chars: list[dict]) -> tuple[list[object], list[object]]:
    """The borders of the cells. A place no filled cell covers is a cell of its own in a row that is not filled, or the first of a cell over
    several rows (`_within_cells`); in a filled row it is part of the cell above it. Text across the border of two such places is that of one
    cell."""
    verticals, horizontals = [], []
    filled = _filled_rows(covered)
    chars = sorted(chars, key=lambda char: char["top"] + char["bottom"])
    middles = [(char["top"] + char["bottom"]) / 2 for char in chars]
    by_row = [chars[bisect_right(middles, top):bisect_left(middles, bottom)] for top, bottom in pairwise(rows)]
    for number, (top, bottom) in enumerate(pairwise(rows)):
        cells = [None, *covered[number], None]
        for x, before, after in zip(columns, cells, cells[1:], strict=False):
            rule = _rule_line(x, top, x, bottom)
            if before != after or not before and not _cut_a_word([rule], by_row[number]):
                verticals.append(rule)
    within = [_within_cells(rows, filled, [row[column] for row in covered], [char for char in chars if left < (char["x0"] + char["x1"]) / 2 < right])
              for column, (left, right) in enumerate(pairwise(columns))]
    for number, y in enumerate(rows):
        for column, (left, right) in enumerate(pairwise(columns)):
            if 0 < number < len(rows) - 1:
                above, below = covered[number - 1][column], covered[number][column]
                if number in within[column] or above == below and (above or filled[number]):
                    continue
            horizontals.append(_rule_line(left, y, right, y))
    return verticals, horizontals


def _cut_a_word(verticals: list[dict], chars: list[dict]) -> bool:
    """Whether a border runs through a letter or between two letters or words of one text: cells of a web page keep their text away from
    their borders."""
    lines: dict[int, list[dict]] = {}
    for char in sorted(chars, key=lambda char: char["x0"]):
        lines.setdefault(round(char["top"]), []).append(char)
    for line in verticals:
        for text in lines.values():
            if line["top"] < (text[0]["top"] + text[0]["bottom"]) / 2 < line["bottom"]:
                space = _WORD_SPACE * (text[0]["bottom"] - text[0]["top"])
                if any(char["x0"] + _SAME / 2 < line["x0"] < char["x1"] - _SAME / 2 for char in text) or any(
                        before["x1"] - _SAME <= line["x0"] <= after["x0"] + _SAME and after["x0"] - before["x1"] <= space
                        for before, after in pairwise(text)):
                    return True
    return False


def _within_cells(rows: list[float], filled: list[bool], covered: list[int], chars: list[dict]) -> set[int]:
    """The borders of rows that lie within a cell of a column where no filled cell covers it, by the text of the column.

    A web page writes the text of a cell over several rows at the middle of its height: from where the cell begins, the text tells where it
    ends, and from where it ends, where it begins. Between the cells found from above and from below only what is certain is one cell: a
    filled row and the empty place over it, and two rows whose border runs through a text."""
    lines = _lines(chars)
    within: set[int] = set()
    number = 0
    while number < len(filled):
        last = number + 1
        while last < len(filled) and not covered[number] and not covered[last]:
            last += 1
        if not covered[number] and last > number + 1:
            begins = [row for row in range(number, last) if row == number or not filled[row]]
            down, first = _by_the_middle(rows, begins, last, lines)
            up, end = _by_the_middle([-y for y in reversed(rows)], [len(filled) - row for row in reversed([*begins[1:], last])],
                                     len(filled) - first, [(-bottom, -top) for top, bottom in reversed(lines)])
            end = len(filled) - end
            within |= down | {len(filled) - border for border in up} | {
                border for border in range(first + 1, end)
                if filled[border] or any(top + _SAME < rows[border] < bottom - _SAME for top, bottom in lines)}
        number = last
    return within


def _by_the_middle(rows: list[float], begins: list[int], last: int, lines: list[tuple[float, float]]) -> tuple[set[int], int]:
    """The borders within the cells that follow each other from the first of `begins`, the rows where a cell can begin, up to `last`, each
    with one text at its middle; and the row where the first cell begins that is none."""
    within: set[int] = set()
    ends = [*begins[1:], last]
    heights = [rows[end] for end in ends]
    first = begins[0]
    tops = [top + bottom for top, bottom in lines]
    while first < last:
        found = None
        at = start = bisect_right(tops, 2 * rows[first])
        while at < len(lines) and (at == start or lines[at][0] - lines[at - 1][1] <= 2 * (lines[at - 1][1] - lines[at - 1][0])):
            bottom = lines[start][0] + lines[at][1] - rows[first]
            place = bisect_left(heights, bottom)
            for end in ends[max(place - 1, 0):place + 1]:
                off = abs(rows[end] - bottom) / 2
                lowest = min(low - high for high, low in pairwise(rows[first:end + 1])) if end > first else 0.0
                alone = tops[at] < 2 * rows[end] and (at + 1 == len(lines) or tops[at + 1] > 2 * rows[end])
                if off <= _OFF_MIDDLE * lowest and alone and (found is None or off < found[0]):
                    found = off, end
            at += 1
        if found is None:
            break
        within.update(range(first + 1, found[1]))
        first = found[1]
    return within, first


def _lines(chars: list[dict]) -> list[tuple[float, float]]:
    """The top and the bottom of each line of a text, from the top down."""
    lines: list[tuple[float, float]] = []
    for char in sorted(chars, key=lambda char: char["top"]):
        if lines and char["top"] < lines[-1][1]:
            lines[-1] = (lines[-1][0], max(lines[-1][1], char["bottom"]))
        else:
            lines.append((char["top"], char["bottom"]))
    return lines


def _drawn_past(page: object) -> list[tuple[float, float, float, float, float, float]]:
    """(left, right, top, bottom, top seen, bottom seen) of the lines and boxes of the page that are drawn on past its top or its bottom:
    the page shows them no further than its clip (`_CUT_OFF`). None for a page that was turned."""
    root = getattr(page, "root_page", page)
    if getattr(root, "rotation", 0):
        return []
    height, left = float(root.height) + float(root.mediabox[1]), float(root.mediabox[0])
    first, last = page.bbox[1], page.bbox[3]
    drawn = [(edge["x0"], edge["x0"], edge["top"], edge["bottom"], first, last) for edge in page.vertical_edges]
    drawn += [(x0 + left, x1 + left, height - y1, height - y0, height - seen[3], height - seen[1])
              for (x0, y0, x1, y1), seen in getattr(root.layout, _CUT_OFF, ())]
    return [box for box in drawn if box[2] < first - _PAST or box[3] > last + _PAST]


def _frame_ends(page: object, bbox: tuple[float, float, float, float]) -> tuple[float | None, float | None]:
    """Where the page stops to show a table whose frame is drawn on past its top, and past its bottom, on both sides; None where it is not."""
    beside = [box for box in _page_index(page, "drawn_past", lambda: _drawn_past(page)) if box[2] < bbox[3] and box[3] > bbox[1]]
    sides = [[box for box in beside if min(abs(box[0] - side), abs(box[1] - side)) <= _FRAME] for side in (bbox[0], bbox[2])]
    up = [[box[4] for box in side if box[2] < page.bbox[1] - _PAST] for side in sides]
    down = [[box[5] for box in side if box[3] > page.bbox[3] + _PAST] for side in sides]
    return max(map(max, up)) if all(up) else None, min(map(min, down)) if all(down) else None


def _goes_on(page: object, bbox: tuple[float, float, float, float]) -> tuple[bool, bool]:
    """Whether both sides of the frame of a table are drawn on past the top of the page, and past its bottom."""
    up, down = _frame_ends(page, bbox)
    return up is not None, down is not None


@_dropping_page_indexes
def _drawn_past_the_page(page: object, tables: list[_Table]) -> list[_Table]:
    """The ruled tables of the page, marked where they go on past the page (`_Table.drawn_on`): their frame does, and no text stands between
    them and the place where it is cut. A box around the whole text of the page goes on too, under a table that ends."""
    middles, _ = _text_by_middle(page)
    for table in tables:
        first, last = _frame_ends(page, (table.x0, table.top, table.x1, table.bottom))
        table.drawn_on = (first is not None and bisect_left(middles, table.top) <= bisect_right(middles, first),
                          last is not None and bisect_left(middles, last) <= bisect_right(middles, table.bottom))
        table.names_in_their_font = table.drawn_on[1] and _has_names_in_their_font(page, table)
    return tables


def _has_names_in_their_font(page: object, table: _Table) -> bool:
    """Whether most letters of each cell at the top of the table are in other fonts than the one most of its other text is in: a mark or a unit
    behind a name can be in that one. Of names in two levels only the upper ones are looked at: the lower ones can be set as the values are."""
    middles, chars = _text_by_middle(page)
    top = [cell for cell in table.cells if cell[1] <= table.top + _SAME]
    names, others = [Counter() for _ in top], Counter()
    for char in chars[bisect_right(middles, table.top):bisect_left(middles, table.bottom)]:
        x, y = (char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2
        if table.x0 < x < table.x1:
            fonts = next((fonts for (x0, _, x1, bottom), fonts in zip(top, names, strict=True) if x0 <= x <= x1 and y <= bottom), others)
            fonts[char["fontname"]] += 1
    if not others or not any(names):
        return False
    usual = others.most_common(1)[0][0]
    return all(fonts[usual] * 2 < fonts.total() for fonts in names if fonts)
