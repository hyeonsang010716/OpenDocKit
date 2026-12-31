"""Check boxes drawn as a stack: one upright rectangle, cut into squares by the lines across it."""

from itertools import pairwise
import math

from opendockit.extractors._pdf_model import _CHECKBOX_GAP_RATIO, _CHECKBOX_SIDE


Box = tuple[float, float, float, float]  # x0, the lower and the higher end on the upright axis, whichever way it runs, x1: (x0, low, x1, high)

_MAX_SQUARES = 12  # of one stack
_UNEVEN = 1.5  # points: how far the sides of a square may differ, and the ends of a line from the sides it goes between
_CELL = 16.0  # points: lines are looked up by where they start
_CROWDED = 200  # lines looked at for one rectangle: a page with more there is a drawing
_MAX_STACKS = 200  # of one page


def stacks(rectangles: list[Box], lines: list[Box], letters: list[Box], grounds: list[Box],
           strokes: list[Box]) -> list[tuple[int, list[Box]]]:
    """The number of each of the `rectangles` that is a stack of check boxes, with its squares. `letters`: the characters of the
    page but the ticks, `grounds`: what is filled with a colour, `strokes`: what is drawn with a line and is no rectangle.

    The form on which committees report to the Federal Election Commission draws the boxes of 'Primary' and 'Other', one over the
    other, as one rectangle with a line through its middle. It is no square, so the crossed one had no mark, while the
    empty box beside it, drawn by itself, came out as '\u2610 General': the form read as if nothing was chosen.

    Every line across has to go from side to side and every part has to be a square of the size of a check box. A row of
    squares side by side is not looked for: those are the cells for the letters of a name or the digits of a date. The squares
    end a little before the lines between them, which would else lie on their edges and pass for ticks.

    Beside every square there has to be text, for all on the same side. The box of a box plot is cut by its median, and has one
    number beside it or none. No square may hold a letter or be filled: those are cells of a word, and a gauge or the bar of a
    scale. A mark on what is no check box is worse than none.
    Pinned by: test_pdf_box_stacks.py
    """
    tall = list({tuple(map(round, box)): (number, box) for number, box in enumerate(rectangles) if may_be_stack(box)}.values())  # (drawn twice)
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
    if not found or len(found) > _MAX_STACKS:
        return []
    written, filled = _by_height(letters), _by_height(grounds)
    drawn = _by_height([stroke for stroke in strokes if stroke[3] - stroke[1] > _UNEVEN])
    ends = [(squares[0][0], squares[0][1], squares[-1][2], squares[-1][3]) for _, squares in found]
    return [(number, squares) for (number, squares), box in zip(found, ends, strict=True)
            if _are_boxes(squares, written, filled) and not _are_struck(squares, drawn) and not any(_is_beside(box, other) for other in ends)]


def _is_beside(box: Box, other: Box) -> bool:
    """Whether two stacks stand side by side with no room for text between them: the cells of a name in rows."""
    return (box is not other and max(box[0], other[0]) - min(box[2], other[2]) < (box[2] - box[0]) / 3
            and min(box[3], other[3]) > max(box[1], other[1]))


def _by_height(items: list[Box]) -> dict[int, list[Box]]:
    """The items by the height of their middle."""
    rows: dict[int, list[Box]] = {}
    for item in items:
        middle = (item[1] + item[3]) / 2
        if abs(middle) < 1e9:
            rows.setdefault(math.floor(middle / _CELL), []).append(item)
    return rows


def _are_struck(squares: list[Box], drawn: dict[int, list[Box]]) -> bool:
    """Whether one stroke goes through two of the squares: it ticks both or crosses out the whole, which nothing says."""
    far = 0.4 * (squares[0][2] - squares[0][0])
    return any(squares[0][0] <= (item[0] + item[2]) / 2 <= squares[0][2] and item[1] < lower[3] - far and item[3] > upper[1] + far
               for items in drawn.values() for item in items for lower, upper in pairwise(squares))


def _are_boxes(squares: list[Box], letters: dict[int, list[Box]], grounds: dict[int, list[Box]]) -> bool:
    before = behind = True
    for square in squares:
        rows = range(math.floor(square[1] / _CELL), math.floor(square[3] / _CELL) + 1)
        beside = [item for row in rows for item in letters.get(row, ()) if square[1] <= (item[1] + item[3]) / 2 <= square[3]]
        if any(square[0] <= (item[0] + item[2]) / 2 <= square[2] for item in beside):
            return False
        width = square[2] - square[0]
        reach = width * _CHECKBOX_GAP_RATIO
        behind = behind and any(square[2] < (item[0] + item[2]) / 2 and item[0] <= square[2] + reach for item in beside)
        before = before and any((item[0] + item[2]) / 2 < square[0] and item[2] >= square[0] - reach for item in beside)
        if any(min(item[2], square[2]) - max(item[0], square[0]) >= 0.8 * width
               and min(item[3], square[3]) - max(item[1], square[1]) >= 0.8 * (square[3] - square[1])
               for items in grounds.values() for item in items):
            return False
    return before or behind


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
