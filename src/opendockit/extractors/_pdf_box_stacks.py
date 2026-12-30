"""Check boxes drawn as a stack: one upright rectangle, cut into squares by the lines across it."""

import math

from opendockit.extractors._pdf_model import _CHECKBOX_SIDE


Box = tuple[float, float, float, float]  # x0, the lower and the higher end on the upright axis, whichever way it runs, x1: (x0, low, x1, high)

_MAX_SQUARES = 12  # of one stack
_UNEVEN = 1.5  # points: how far the sides of a square may differ, and the ends of a line from the sides it goes between
_CELL = 16.0  # points: lines are looked up by where they start
_CROWDED = 200  # lines looked at for one rectangle: a page with more there is a drawing


def stacks(rectangles: list[Box], lines: list[Box]) -> list[tuple[int, list[Box]]]:
    """The number of each of the `rectangles` that is a stack of check boxes, with its squares.

    The form on which committees report to the Federal Election Commission draws the boxes of 'Primary' and 'Other', one over the
    other, as one rectangle with a line through its middle. It is no square, so the crossed one had no mark, while the
    empty box beside it, drawn by itself, came out as '\u2610 General': the form read as if nothing was chosen.

    Every line across has to go from side to side and every part has to be a square of the size of a check box. A row of
    squares side by side is not looked for: those are the cells for the letters of a name or the digits of a date. The squares
    end a little before the lines between them, which would else lie on their edges and pass for ticks.
    Pinned by: test_pdf_box_stacks.py
    """
    tall = [(number, box) for number, box in enumerate(rectangles) if may_be_stack(box)]
    if not tall:
        return []
    starts: dict[tuple[int, int], list[Box]] = {}
    for line in lines:
        if all(abs(side) < 1e9 for side in line) and line[3] - line[1] <= _UNEVEN:
            starts.setdefault((math.floor(line[0] / _CELL), math.floor(line[1] / _CELL)), []).append(line)
    found = []
    for number, box in tall:
        squares = _squares(box, _lines_across(box, starts))
        if squares:
            found.append((number, squares))
    return found


def may_be_stack(box: Box) -> bool:
    """Whether a rectangle has the width of a check box and the height of several."""
    if not all(abs(side) < 1e9 for side in box):
        return False
    width, height = box[2] - box[0], box[3] - box[1]
    return _CHECKBOX_SIDE[0] <= width <= _CHECKBOX_SIDE[1] and 2 * (width - _UNEVEN) <= height <= _MAX_SQUARES * (width + _UNEVEN)


def _lines_across(box: Box, starts: dict[tuple[int, int], list[Box]]) -> list[Box]:
    """The lines from one side of the box to the other, from its low end to its high end; none where too many are near."""
    found, seen = [], 0
    for column in range(math.floor((box[0] - _UNEVEN) / _CELL), math.floor((box[0] + _UNEVEN) / _CELL) + 1):
        for row in range(math.floor((box[1] - _UNEVEN) / _CELL), math.floor(box[3] / _CELL) + 1):
            near = starts.get((column, row), ())
            seen += len(near)
            if seen > _CROWDED:
                return []
            found += [line for line in near if abs(line[0] - box[0]) <= _UNEVEN and abs(line[2] - box[2]) <= _UNEVEN
                      and box[1] + _UNEVEN < line[1] and line[3] < box[3] - _UNEVEN]
    return sorted(found, key=lambda line: line[1])


def _squares(box: Box, lines: list[Box]) -> list[Box]:
    if not lines:
        return []
    width = box[2] - box[0]
    ends = [box[1]]
    last = lines[0][1]
    for line in lines:
        if line[1] - last > _UNEVEN or len(ends) == 1:  # (a line drawn twice is one)
            ends += [line[1], line[3]]
        ends[-1] = last = max(line[3], ends[-1])
    ends.append(box[3])
    parts = list(zip(ends[::2], ends[1::2], strict=True))
    if any(abs(high - low - width) > _UNEVEN for low, high in parts):
        return []
    return [(box[0], low if number == 0 else low + 0.5, box[2], high if number == len(parts) - 1 else high - 0.5)
            for number, (low, high) in enumerate(parts)]
