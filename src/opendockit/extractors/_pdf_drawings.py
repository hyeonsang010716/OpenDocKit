"""Charts, diagrams and maps whose labels stand in rows and columns as the cells of a table do: told from a table by the
lines drawn through them.
"""

from collections.abc import Iterable, Iterator, Sequence
from itertools import chain as chained
from itertools import islice, pairwise
import math
from typing import NamedTuple

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _BoxIndex, _is_white, _Line


# A stroke is a curve or a line with bends in it at least this long (pt), across or down, inside the table. Shorter ones are the
# outlines of letters, check marks and the symbols of data sheets, which real tables hold.
_STROKE_MIN = 20.0
# ... its ends lie apart by this share of its length: a ring round a value, a rounded frame and a badge come back to their start
_OPEN_MIN = 0.5
# ... and this many of them make a drawing, each through this many cells: one is an ornament of the page behind a table
_STROKES_MIN, _CELLS_CROSSED_MIN = 2, 2
# A path that ends this near (pt) its start is a closed shape; a point further off than `_FAR` is on no page
_CLOSED_MAX, _FAR = 0.5, 1e6
# An upright or level piece of a path longer than this (pt) is an axis, a side of a box or the leg of a connector, and the curve
# ends there; a slope is a rise and a width of this much at least
_LEVEL_MAX = 3.0
# A stroke passes through a cell when it comes this far (pt) inside it, looked at every so many points of its way
_INSIDE, _STEP = 0.5, 3.0
# A grid of this many cells with text in this share of them is a table, whatever is drawn over it (a signature, ink, a trend)
_WRITTEN_CELLS_MIN, _WRITTEN_MIN = 8, 0.6
# Upper bounds on the work: points kept of a stroke, strokes kept of a page, places looked at for one table
_POINTS_MAX, _STROKES_MAX, _PLACES_MAX = 120, 2000, 50_000

_Box = tuple[float, float, float, float]


class _Stroke(NamedTuple):
    points: tuple[tuple[float, float], ...]
    box: _Box


def _stroke(points: Iterable[tuple[float, float]]) -> _Stroke:
    points = tuple(points)
    return _Stroke(points, (min(x for x, _ in points), min(y for _, y in points), max(x for x, _ in points), max(y for _, y in points)))


def _open_strokes(page: object) -> list[_Stroke]:
    """The strokes of a pdfplumber page that may be the line of a chart or the connector of a diagram: stroked, not in white,
    bent, open and `_STROKE_MIN` long. One drawn twice in the same place (a line over its own halo) is one."""
    found: dict[tuple[tuple[float, float], ...], None] = {}
    for curve in page.curves:  # type: ignore[attr-defined]
        if not curve.get("stroke") or _is_white(curve.get("stroking_color")):
            continue
        if max(curve["x1"] - curve["x0"], curve["bottom"] - curve["top"]) < _STROKE_MIN:
            continue
        points = curve.get("pts") or ()
        if len(points) < 3 or not all(-_FAR < value < _FAR for value in chained.from_iterable(points)):
            continue  # a shape drawn to infinity, or nearly, has no place on the page (`_without_unbounded_shapes`)
        if math.dist(points[0], points[-1]) <= _CLOSED_MAX:
            continue  # closed as a whole: cut at its level pieces, an outlined letter, a bubble or a frame is open pieces
        for chain in _sloping_parts(points):
            if _is_open_stroke(chain):
                kept = chain[::max(1, len(chain) // _POINTS_MAX)]
                found[tuple((round(x, 1), round(y, 1)) for x, y in (*kept, chain[-1]))] = None
        if len(found) >= _STROKES_MAX:
            break
    return [_stroke(points) for points in found]


def _sloping_parts(points: Iterable[tuple[float, float]]) -> Iterator[list[tuple[float, float]]]:
    """The points of a path, cut at its upright and level pieces."""
    chain: list[tuple[float, float]] = []
    for x, y in points:
        if chain:
            across, down = abs(x - chain[-1][0]), abs(y - chain[-1][1])
            if min(across, down) < 0.05 and max(across, down) > _LEVEL_MAX:
                yield chain
                chain = []
        chain.append((x, y))
    if chain:
        yield chain


def _is_open_stroke(chain: list[tuple[float, float]]) -> bool:
    if len(chain) < 3:  # a straight line: a cell struck out, a callout, the diagonal of a corner cell (or one arc: its ends)
        return False
    across, down = (max(values) - min(values) for values in zip(*chain, strict=True))
    return (min(across, down) >= _LEVEL_MAX and max(across, down) >= _STROKE_MIN
            and math.dist(chain[0], chain[-1]) >= _OPEN_MIN * max(across, down))


def _is_drawing(cells: list[_Box], strokes: Sequence[_Stroke]) -> bool:
    """Whether a found table is a chart, a diagram or a map: strokes run through its cells, from one into another. The rules
    of a table stand between its cells, and what is drawn in a cell stays in it."""
    if len(strokes) < _STROKES_MIN or len(cells) < _CELLS_CROSSED_MIN:
        return False
    area = (min(cell[0] for cell in cells), min(cell[1] for cell in cells),
            max(cell[2] for cell in cells), max(cell[3] for cell in cells))
    crossing, left = 0, _PLACES_MAX
    within = [stroke for stroke in strokes if stroke.box[0] <= area[2] and stroke.box[2] >= area[0]
              and stroke.box[1] <= area[3] and stroke.box[3] >= area[1]]
    if len(within) < _STROKES_MIN:
        return False
    index = _BoxIndex([(x0 + _INSIDE, top + _INSIDE, x1 - _INSIDE, bottom - _INSIDE) for x0, top, x1, bottom in cells
                       if x1 - x0 > 2 * _INSIDE and bottom - top > 2 * _INSIDE])
    for stroke in within:
        places = list(islice(_places(stroke, area), left))
        left -= len(places)
        crossing += _runs_through(places, area, index)
        if crossing >= _STROKES_MIN:
            return True
        if left <= 0:
            break
    return False


def _places(stroke: _Stroke, area: _Box) -> Iterator[tuple[float, float]]:
    """Places along the part of a stroke that lies in the area, `_STEP` apart at most."""
    for (x, y), (next_x, next_y) in pairwise(stroke.points):
        start, end = 0.0, 1.0  # the part of the piece within the area
        for at, way, low, high in ((x, next_x - x, area[0], area[2]), (y, next_y - y, area[1], area[3])):
            if way:
                first, last = sorted(((low - at) / way, (high - at) / way))
                start, end = max(start, first), min(end, last)
            elif not low < at < high:
                end = -1.0
        if start > end:
            continue
        steps = int(max(abs(next_x - x), abs(next_y - y)) * (end - start) / _STEP) + 1
        for step in range(steps + 1):
            along = start + (end - start) * step / steps
            yield x + (next_x - x) * along, y + (next_y - y) * along


def _runs_through(places: list[tuple[float, float]], area: _Box, index: _BoxIndex) -> bool:
    inside = [(x, y) for x, y in places if area[0] < x < area[2] and area[1] < y < area[3]]
    if not inside or max(max(values) - min(values) for values in zip(*inside, strict=True)) < _STROKE_MIN:
        return False
    crossed: set[_Box] = set()
    for x, y in inside:
        cell = next((box for box in index.near((x, y, x, y)) if box[0] < x < box[2] and box[1] < y < box[3]), None)
        if cell is not None:
            crossed.add(cell)
            if len(crossed) >= _CELLS_CROSSED_MIN:
                return True
    return False


def _is_written_grid(rows: list[list[str | None]]) -> bool:
    """Whether most cells of a ruled grid hold text: the field of a chart is mostly empty, and a filled form that was signed or
    marked by hand is still a form."""
    cells = [cell for row in rows for cell in row]
    return len(cells) >= _WRITTEN_CELLS_MIN and sum(bool(cell and cell.strip()) for cell in cells) >= _WRITTEN_MIN * len(cells)


def _stand_in(cells: _BoxIndex, lines: Iterable[_Line]) -> bool:
    """Whether each of the lines stands in one of the cells, by its middle."""
    return all(cells.holds({"x0": line.x0, "x1": line.x1, "top": line.top, "bottom": line.bottom}) for line in lines)


def _row_boxes(spans: Iterable[tuple[float, float]], top: float, bottom: float, rows: int) -> list[_Box]:
    """The cells of a table without rules: its columns, cut into as many bands of one height as it has rows."""
    height = (bottom - top) / max(rows, 1)
    return [(x0, top + height * row, x1, top + height * (row + 1)) for x0, x1 in spans for row in range(rows)]
