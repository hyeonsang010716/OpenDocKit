"""A shaded group of columns of a table without a grid: the current year or quarter of a report on a ground of its own."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable
from itertools import pairwise
import re

from opendockit._compat import sum


_Box = tuple[float, float, float, float]

_ROWS_LEAST = 3        # rows of values on both sides of the edge of the shade
_ROWS_SHARE = 0.8      # of the rows of values in the shade: those that go on beside it
_SAME_BASE = 0.2       # of the height of a letter: how far the bottoms of one line lie apart
_CELLS_APART = 1.0     # of the height of a letter: the gap between two cells of a row
_ALONE_SHARE = 0.5     # of the rows that go on: lines beside the shade with nothing on it (a title, the rest of a name)
_UNIT_LETTERS = 2      # letters a value may have
_RULE_BEYOND = 20.0    # points a rule between the rows goes on beside the shade
_COUNTED = re.compile(r"([0-9]{1,15})")
_NO_VALUE = frozenset(("-", "\u2013", "\u2014", "\u2212", "n/m", "n/a", "N/M", "N/A", "n.m.", "n.a.", "*"))


def _goes_on_beside(table: object, letters: tuple[list[float], list[dict], float], others: Iterable[_Box],
                    rules: Callable[[], list[tuple[float, float, float]]]) -> bool:
    """Whether a table found from its shading is a group of the columns of a wider table: its rows go on at one of its sides,
    and one of the two parts holds values alone, whose names stand in the other.

    Results of a company put the quarter reported on a ground of its own. The sides of that ground made a table of the
    quarter, its figures without the names of their rows, and the rest of the table, names and the other columns, was found
    after it as another. Such a table is left to the searches without a grid, which read the whole.

    Deliberate: a table beside a table of its own is none of this. Both parts of it have names, or the part beside it is
    another ruled table. Names may be numbers: a part whose first column counts on from row to row (years, ranks, the
    numbers of lines; `_count_on`) has names of its own. Text beside the shade has to be more than names in step with the
    rows: a second column of cells in half of them, or the rules between the rows going on over it (`rules`), as a
    paragraph can have the pitch of a table by chance
    (Pinned by: test_pdf_shaded_columns.py).
    """
    x0, top, x1, bottom = table.bbox  # type: ignore[attr-defined]
    if len(table.rows) < _ROWS_LEAST:  # type: ignore[attr-defined]
        return False
    level = [box for box in others if box[1] < bottom and box[3] > top]
    rows = [_Row(line, x0, x1) for line in _lines(letters, top, bottom)]
    if not any(box[0] < x0 for box in level) and _has_its_names_before(rows, lambda: _is_ruled_on(rules(), (x0, top, x1, bottom))):
        return True
    return not any(box[2] > x1 for box in level) and _has_its_values_behind(rows)


class _Row:
    """The cells of a line of text before the shade, on it and behind it."""

    def __init__(self, line: list[dict], x0: float, x1: float) -> None:
        middles = [((char["x0"] + char["x1"]) / 2, char) for char in line]
        self.before = _cells([char for middle, char in middles if middle < x0])
        self.inside = _cells([char for middle, char in middles if x0 <= middle <= x1])
        self.behind = _cells([char for middle, char in middles if middle > x1])


def _has_its_names_before(rows: list[_Row], ruled: Callable[[], bool]) -> bool:
    """Whether the shade holds values alone and the names of their rows stand before it, with a column between them or the
    rules between the rows over both."""
    values = [row for row in rows if _are_values(row.inside)]
    named = sum(len(row.inside) > 1 and not _is_value(row.inside[0]) and _are_values(row.inside[1:]) for row in rows)
    held = [row for row in values if row.before and not _is_value(row.before[0])]
    alone = sum(bool(row.before) and not row.inside for row in rows)
    return (not _count_on([row.inside[0] for row in values])
            and len(held) >= max(_ROWS_LEAST, len(values) * _ROWS_SHARE) and named <= len(values) * (1 - _ROWS_SHARE)
            and alone <= len(held) * _ALONE_SHARE
            and (2 * sum(len(row.before) > 1 and _are_values(row.before[1:]) for row in held) >= len(held) or ruled()))


def _has_its_values_behind(rows: list[_Row]) -> bool:
    """Whether the shade holds the names of the rows, and values alone stand behind it."""
    named = [row for row in rows if len(row.inside) > 1 and not _is_value(row.inside[0]) and _are_values(row.inside[1:])]
    held = sum(_are_values(row.behind) for row in named)
    return (held >= max(_ROWS_LEAST, len(named) * _ROWS_SHARE)
            and not _count_on([row.behind[0] for row in named if row.behind]))


def _count_on(cells: list[str]) -> bool:
    """Whether the cells go up or down by one step from row to row (years, dates, ranks, the numbers of lines, the scale of a
    chart) in `_ROWS_SHARE` of the rows: the names of rows and no figures."""
    parts = [_COUNTED.split(cell) for cell in cells]
    steps: Counter[tuple[int, int]] = Counter()
    for upper, lower in pairwise(parts):
        if len(upper) == len(lower) and upper[::2] == lower[::2]:
            moved = [(place, int(after) - int(before)) for place, (before, after)
                     in enumerate(zip(upper[1::2], lower[1::2], strict=True)) if before != after]
            if len(moved) == 1:
                steps[moved[0]] += 1
    return bool(steps) and max(steps.values()) >= _ROWS_SHARE * (len(cells) - 1)


def _lines(letters: tuple[list[float], list[dict], float], top: float, bottom: float) -> list[list[dict]]:
    """The letters whose middle lies between `top` and `bottom`, line by line."""
    tops, ordered, tallest = letters
    level = sorted((char for char in ordered[bisect_left(tops, top - tallest):bisect_left(tops, bottom)]
                    if top <= (char["top"] + char["bottom"]) / 2 <= bottom), key=lambda char: char["bottom"])
    lines: list[list[dict]] = []
    for char in level:
        if lines and char["bottom"] - lines[-1][0]["bottom"] <= _SAME_BASE * (char["bottom"] - char["top"]):
            lines[-1].append(char)
        else:
            lines.append([char])
    return lines


def _cells(line: list[dict]) -> list[str]:
    """The texts of a line that stand apart from each other."""
    cells: list[str] = []
    end = 0.0
    for char in sorted(line, key=lambda char: char["x0"]):
        if cells and char["x0"] - end <= _CELLS_APART * (char["bottom"] - char["top"]):
            cells[-1] += char["text"]
        else:
            cells.append(char["text"])
        end = max(end, char["x1"])
    return cells


def _is_value(text: str) -> bool:
    """Digits with a letter or two at most ('11%', '>3x', '+4pp', '$1.2m'), or the sign for no value."""
    return text in _NO_VALUE or any(map(str.isdigit, text)) and sum(map(str.isalpha, text)) <= _UNIT_LETTERS


def _are_values(cells: list[str]) -> bool:
    return bool(cells) and all(map(_is_value, cells))


def _is_ruled_on(rules: list[tuple[float, float, float]], box: _Box) -> bool:
    """Whether the rules between the rows of a table go on before it, past the names of its rows."""
    x0, top, x1, bottom = box
    between = [rule for rule in rules if top + 1 < rule[0] < bottom - 1 and rule[1] < x1 and rule[2] > x0]
    return len(between) >= _ROWS_LEAST - 1 and 2 * sum(x0 - rule[1] > _RULE_BEYOND for rule in between) >= len(between)
