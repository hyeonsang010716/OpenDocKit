"""Ruled tables that lie across each other: one table found in two parts that share rows or columns, each of which would be written
with the text they share.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator
from itertools import pairwise
import math
import re

from opendockit.extractors._pdf_model import _TABLE_SETTINGS, _cropped, _encloses, _region_on_page
from opendockit.extractors._pdf_shaded_tables import _rule_line


# Edges of cells this near each other (points) are one.
_SAME_EDGE = 2.0
# Two characters of a line nearer than this (of their size) are of one text, which no side of a cell parts.
_OF_ONE_TEXT = 0.5
# An edge that passes this far (of the height) inside a character from above and from below cuts its line.
_CUTS_A_LINE = 0.25
# The share of the rows a cell over several columns may take: an edge that parts text in more is none of the table.
_MERGED_ROWS_MAX = 1 / 3
_BEFORE_AN_AMOUNT = frozenset("$\u20ac\u00a3\u00a5\u20a9(")
_AFTER_AN_AMOUNT = frozenset("%)")
_IN_AN_AMOUNT = re.compile(r"[\d()\u2012-\u2015\u2212-]")
# The characters this near (points) a side of the table tell whether it goes through a text.
_ABOUT_A_SIDE = 40.0


def _one_table_for_each_text(page: object, tables: list[object], is_table: Callable[[object], bool]) -> list[object]:
    """The tables, with those that lie across each other and hold the same text made one.

    Rows shaded to different widths ('%' beside the first and the last value alone), and rules open at one side, make two tables of
    one: neither encloses the other, so both were kept, and the rows or columns they share were written twice. They are found
    again as one table from the edges of both. Where these do not make one, they stay as they were: rows or cells taken out of one
    of them were its header, or values that were left without the name of their row. A table within another is left to
    `_real_tables`.
    Pinned by: test_pdf_overlapping_tables.py
    """
    boxes = [table.bbox for table in tables]
    order = sorted((index for index, box in enumerate(boxes) if all(map(math.isfinite, box))), key=lambda index: boxes[index][1])
    across = [(first, second) for at, first in enumerate(order) for second in _below(order, at, boxes) if _lie_across(boxes[first], boxes[second])]
    if not across:
        return tables
    inside = {index: _characters_in(page, tables[index]) for index in {index for pair in across for index in pair}}
    across = [(first, second) for first, second in across if inside[first].keys() & inside[second].keys()]
    held = {index for index in sorted({index for pair in across for index in pair}) if is_table(tables[index])}
    group_of = {index: {index} for index in held}
    for first, second in across:
        if first in held and second in held and group_of[first] is not group_of[second]:
            group = group_of[first] | group_of[second]
            group_of.update(dict.fromkeys(group, group))
    kept: dict[int, object] = dict(enumerate(tables))
    for group in {id(group): group for group in group_of.values() if len(group) > 1}.values():
        whole = _as_one(page, [tables[index] for index in sorted(group)])
        if whole is None:
            continue
        box = whole.bbox
        # a row of it found alone goes with the parts: a table within a table is one of its own
        others = [index for index in range(len(tables)) if index not in group and (_encloses(box, boxes[index]) or _encloses(boxes[index], box))]
        alone = {index for index in others if len(tables[index].rows) == 1 and _encloses(box, boxes[index])}
        if any(is_table(tables[index]) for index in others if index not in alone):
            continue
        for index in group | alone:
            kept.pop(index, None)
        kept[min(group)] = whole
    return [kept[index] for index in sorted(kept)]


def _below(order: list[int], at: int, boxes: list[tuple[float, float, float, float]]) -> list[int]:
    """The tables that begin above the bottom of the one at `at`, among those that begin no higher than it."""
    found = []
    for index in order[at + 1:]:
        if boxes[index][1] >= boxes[order[at]][3]:
            break
        found.append(index)
    return found


def _lie_across(first: tuple[float, ...], second: tuple[float, ...]) -> bool:
    width, height = min(first[2], second[2]) - max(first[0], second[0]), min(first[3], second[3]) - max(first[1], second[1])
    return width > _SAME_EDGE and height > _SAME_EDGE and not _encloses(first, second) and not _encloses(second, first)


def _characters_in(page: object, table: object) -> dict[int, dict]:
    """The characters of the page whose middle lies in a cell of the table, by identity."""
    chars = sorted(_characters_within(page, table.bbox).items(), key=lambda item: item[1]["top"] + item[1]["bottom"])
    middles = [(char["top"] + char["bottom"]) / 2 for _, char in chars]
    return {key: char for cell in table.cells if cell for key, char in chars[bisect_left(middles, cell[1]):bisect_right(middles, cell[3])]
            if cell[0] <= (char["x0"] + char["x1"]) / 2 <= cell[2]}


def _characters_within(page: object, box: tuple[float, float, float, float]) -> dict[int, dict]:
    left, top, right, bottom = box
    return {id(char): char for char in page.chars if char["text"].strip() and left <= (char["x0"] + char["x1"]) / 2 <= right
            and top <= (char["top"] + char["bottom"]) / 2 <= bottom}


def _as_one(page: object, tables: list[object]) -> object | None:
    """The table of the edges of all of them; None when an edge of one cuts a text of another or one between them, when a side cuts
    a text that no table cut, or when fewer columns are left than any of them has."""
    cells = [cell for table in tables for cell in table.cells if cell]
    left, top, right, bottom = (pick(cell[side] for cell in cells) for side, pick in enumerate((min, min, max, max)))
    edges = _edges(cells, 0)
    left, right = _past_the_signs(page, (left, top, right, bottom))
    edges[0], edges[-1] = left, right
    chars = _characters_within(page, (left, top, right, bottom))
    # the height of each line of text that no edge may run through, those of one line once
    bands = {(round(char["top"] + size * _CUTS_A_LINE, 1), round(char["bottom"] - size * _CUTS_A_LINE, 1))
             for char in chars.values() for size in (char["bottom"] - char["top"],)}
    rows = []
    for y in _edges(cells, 1):
        if any(top < y < bottom for top, bottom in bands):
            if not _is_a_side(y, tables, 1):
                return None
            continue
        rows.append(y)
    lines = [[] for _ in rows[1:]]  # the characters of each row, from the left
    for char in sorted(chars.values(), key=lambda char: char["x0"]):
        at = bisect_right(rows, (char["top"] + char["bottom"]) / 2) - 1
        if 0 <= at < len(lines):
            lines[at].append(char)
    if any(_parts_a_text(side, row) for side, row in _beside_no_part(page, cells, rows, (left, right))):
        return None
    columns = []  # each edge with the rows it runs through
    for x in edges:
        clear = [at for at, line in enumerate(lines) if not _parts_a_text(x, line)]
        if len(lines) - len(clear) > len(lines) * _MERGED_ROWS_MAX:
            if x in (left, right) or not _is_a_side(x, tables, 0):
                return None
            continue  # the side of a table that ended where its shading does, within a text
        columns.append((x, clear))
    if len(columns) < min(len(_edges([cell for cell in table.cells if cell], 0)) for table in tables):
        return None
    columns = _without_columns_of_signs(columns, lines)
    box = _region_on_page(page, left, top, right, bottom)
    if box is None or len(columns) < 2 or len(rows) < 2:
        return None
    found = _cropped(page, box).find_tables({
        **_TABLE_SETTINGS, "vertical_strategy": "explicit", "horizontal_strategy": "explicit", "explicit_horizontal_lines": rows,
        "explicit_vertical_lines": [_rule_line(x, rows[at], x, rows[at + 1]) for x, clear in columns for at in clear]})
    return found[0] if len(found) == 1 and chars.keys() <= _characters_in(page, found[0]).keys() else None


def _past_the_signs(page: object, box: tuple[float, float, float, float]) -> tuple[float, float]:
    """The left and the right side of the whole, moved out past the sign of an amount that it parts from it ('58' and '%')."""
    left, top, right, bottom = box
    about = _characters_within(page, (left - _ABOUT_A_SIDE, top, right + _ABOUT_A_SIDE, bottom)).values()
    amounts = [char for char in about if _IN_AN_AMOUNT.match(char["text"]) and left <= (char["x0"] + char["x1"]) / 2 <= right]

    def signs(texts: frozenset[str], side: float) -> list[dict]:
        return [sign for sign in about if sign["text"] in texts and abs((sign["x0"] + sign["x1"]) / 2 - side) <= sign["bottom"] - sign["top"]]

    def beside(sign: dict, amount: dict, gap: float) -> bool:
        return abs(sign["bottom"] - amount["bottom"]) <= _SAME_EDGE and -_SAME_EDGE < gap < (sign["bottom"] - sign["top"]) * _OF_ONE_TEXT

    before = [sign["x0"] for sign in signs(_BEFORE_AN_AMOUNT, left) if sign["x0"] < left
              and any(beside(sign, amount, amount["x0"] - sign["x1"]) for amount in amounts)]
    after = [sign["x1"] for sign in signs(_AFTER_AN_AMOUNT, right) if sign["x1"] > right
             and any(beside(sign, amount, sign["x0"] - amount["x1"]) for amount in amounts)]
    return min(before, default=left), max(after, default=right)


def _is_a_side(edge: float, tables: list[object], side: int) -> bool:
    return any(abs(edge - table.bbox[at]) <= _SAME_EDGE for table in tables for at in (side, side + 2))


def _beside_no_part(page: object, cells: list[tuple[float, float, float, float]], rows: list[float],
                    sides: tuple[float, float]) -> Iterator[tuple[float, list[dict]]]:
    """Each side of the whole with the characters of each row about it, from the left, in the rows where no cell has that side: a
    text that reaches out of the table there was cut by none of the tables."""
    for at, side in enumerate(sides):
        for top, bottom in pairwise(rows):
            middle = (top + bottom) / 2
            if not any(abs(cell[at * 2] - side) <= _SAME_EDGE and cell[1] <= middle <= cell[3] for cell in cells):
                about = _characters_within(page, (side - _ABOUT_A_SIDE, top, side + _ABOUT_A_SIDE, bottom))
                yield side, sorted(about.values(), key=lambda char: char["x0"])


def _without_columns_of_signs(columns: list[tuple[float, list[int]]], lines: list[list[dict]]) -> list[tuple[float, list[int]]]:
    """The edges without those that part the sign of a currency or of a percentage from its amounts."""
    dropped: set[float] = set()
    for left, right in pairwise(columns):
        beside = [_beside(line, at) for line in lines for at, char in enumerate(line) if left[0] < (char["x0"] + char["x1"]) / 2 < right[0]]
        signs = {sign for sign, _, _ in beside}
        # '% 12.5' where the page is read from the right
        close = [after < before and after < _OF_ONE_TEXT for _, before, after in beside]
        if signs and signs <= _BEFORE_AN_AMOUNT or signs and signs <= _AFTER_AN_AMOUNT and close.count(True) * 2 > len(close):
            if right is not columns[-1] and any(after < math.inf for _, _, after in beside):
                dropped.add(right[0])
        elif signs and signs <= _AFTER_AN_AMOUNT and left is not columns[0] and any(before < math.inf for _, before, _ in beside):
            dropped.add(left[0])
    return [column for column in columns if column[0] not in dropped]


def _beside(line: list[dict], at: int) -> tuple[str, float, float]:
    """A character of a row and how far (of its size) it is from the end of an amount before it and from the start of one after it."""
    char = line[at]
    size = char["bottom"] - char["top"]
    level = [other for other in line if abs(other["bottom"] - char["bottom"]) <= _SAME_EDGE and other["text"] != char["text"]]
    before = max((other for other in level if other["x0"] < char["x0"]), key=lambda other: other["x1"], default=None)
    after = min((other for other in level if other["x0"] > char["x0"]), key=lambda other: other["x0"], default=None)
    return (char["text"], (char["x0"] - before["x1"]) / size if before is not None and _IN_AN_AMOUNT.match(before["text"]) else math.inf,
            (after["x0"] - char["x1"]) / size if after is not None and _IN_AN_AMOUNT.match(after["text"]) else math.inf)


def _edges(cells: list[tuple[float, float, float, float]], side: int) -> list[float]:
    """The left and right (`side` 0) or top and bottom (1) edges of the cells, those next to each other as one."""
    edges: list[float] = []
    for edge in sorted(cell[at] for cell in cells for at in (side, side + 2)):
        if not edges or edge - edges[-1] > _SAME_EDGE:
            edges.append(edge)
    return edges


def _parts_a_text(x: float, row: list[dict]) -> bool:
    """Whether an edge at `x` goes through a text of a row, whose characters are given from the left: whether on one of its lines the
    characters next to it on both sides stand close."""
    before: dict[int, dict] = {}
    after: dict[int, dict] = {}
    for char in row:
        if (char["x0"] + char["x1"]) / 2 < x:
            before[round(char["bottom"])] = char
        else:
            after.setdefault(round(char["bottom"]), char)
    return any(second["x0"] - first["x1"] < (second["bottom"] - second["top"]) * _OF_ONE_TEXT
               for line, first in before.items() for near in (line - 1, line, line + 1) if (second := after.get(near)) is not None)
