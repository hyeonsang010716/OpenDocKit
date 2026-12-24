"""Charts, diagrams and maps whose labels stand in rows and columns as the cells of a table do: told from a table by the
lines drawn through them, or by the document itself, which calls the drawing a figure.
"""

from collections.abc import Iterable, Iterator, Sequence
from itertools import chain as chained
from itertools import islice, pairwise
import math
import re
from typing import NamedTuple

from pdfminer.layout import LTChar, LTContainer, LTFigure, LTTextLineHorizontal

from opendockit._compat import sum
from opendockit.extractors._pdf_model import _BoxIndex, _is_white, _Line
from opendockit.extractors._pdf_pdfminer import shown_box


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

# The name of a figure at the start of its caption ('Figure 3:', 'Fig. 2a.', 'FIGURE IV', 'Figure A.1', '[그림 13.4]'), not
# the start of a sentence about one ('Figure 3 shows', 'Figures 3 and 4', 'Fig. 15.1 illustrates')
_FIGURE_NAME = re.compile(r"^\W{0,3}(?:(?i:fig(?:ure|\.)?)|그림|图|図)\s*"
                          r"(?:(?:[A-Z]\.?)?\s*\d++(?:[.\-]\d++)*+[a-z]?+|[IVX]{1,4}+(?![A-Za-z]))(?!\s+[a-z])")
# An embedded drawing that holds this share of the characters of its page is the page itself, set as one drawing
_FIGURE_TEXT_MAX = 0.6
# Upper bound on the work: a page with more embedded drawings that hold text than this is not asked for its figures
# (22 at most on the pages seen; every drawing is compared with every other for the panels of a figure)
_DRAWINGS_MAX = 200
# The caption of a figure starts no further than this (pt) under the drawing, and no higher than this above its lower edge
_CAPTION_UNDER_MAX, _CAPTION_INSIDE_MAX = 40.0, 12.0
# The panels of one figure stand no further than this (pt) apart, beside each other (level over this share of the lower
# one) or one above the other
_PANEL_GAP_MAX, _PANEL_LEVEL_MIN = 40.0, 0.5
# A table stands in a drawing when its middle does, this far (pt) outside at most
_FIGURE_EDGE = 2.0
# A grid without rules in such a drawing is a table shown as a figure when this share of what is written under its first
# row are values, and this share of all that is written differs (the ticks of panels repeat from one to the next)
_VALUES_MIN, _DIFFERENT_MIN = 0.6, 2 / 3
# A cell holds a phrase with four words or eight letters of a script written without spaces, and a table is text set in
# columns when two in five of its written cells do
_PHRASE_WORDS, _PHRASE_LETTERS, _PHRASES_MIN = 4, 8, 0.4
_UNSPACED = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]")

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


def _is_table_of_values(rows: list[list[str]]) -> bool:
    """Whether a grid without rules is a table shown as a figure: written as a grid is (`_is_written_grid`), names in its
    first row and no value among them, values in most of what stands under it, and most of what is written different.
    The labels of a drawing are words throughout, or the numbers along its axes, the same from panel to panel."""
    written = [[cell.strip() for cell in row if cell and cell.strip()] for row in rows]
    names, under = written[0], list(chained.from_iterable(written[1:]))
    return (_is_written_grid(rows) and any(any(letter.isalpha() for letter in cell) for cell in names)
            and not any(_is_value(cell) for cell in names)
            and sum(_is_value(cell) for cell in under) >= _VALUES_MIN * len(under)
            and len({*names, *under}) >= _DIFFERENT_MIN * (len(names) + len(under)))


def _is_text_in_columns(rows: list[list[str]]) -> bool:
    """Whether a grid without rules is running text set side by side: the examples, the questions or the prompts of a
    figure, each in a box of its own. They are read as they were, as a table, which keeps the boxes apart: as lines the
    words of one box ran on into those of the box beside it."""
    written = [cell for row in rows for cell in row if cell and cell.strip()]
    return bool(written) and sum(map(_is_phrase, written)) >= _PHRASES_MIN * len(written)


def _is_phrase(text: str) -> bool:
    words = [word for word in text.replace("<br>", " ").split()
             if sum(letter.isalpha() for letter in word) >= max(2, len(word) / 2)]
    return len(words) >= _PHRASE_WORDS or len(_UNSPACED.findall(text)) >= _PHRASE_LETTERS


def _is_value(text: str) -> bool:
    """Digits without a letter: '61', '-43.03', '(0.5)', '90.10 $'."""
    return any(letter.isdigit() for letter in text) and not any(letter.isalpha() for letter in text)


def _stand_in(cells: _BoxIndex, lines: Iterable[_Line]) -> bool:
    """Whether each of the lines stands in one of the cells, by its middle."""
    return all(cells.holds({"x0": line.x0, "x1": line.x1, "top": line.top, "bottom": line.bottom}) for line in lines)


def _row_boxes(spans: Iterable[tuple[float, float]], top: float, bottom: float, rows: int) -> list[_Box]:
    """The cells of a table without rules: its columns, cut into as many bands of one height as it has rows."""
    height = (bottom - top) / max(rows, 1)
    return [(x0, top + height * row, x1, top + height * (row + 1)) for x0, x1 in spans for row in range(rows)]


def _named_figures(page: object) -> list[_Box]:
    """The embedded drawings of a pdfplumber page that the document itself calls a figure: each a Form XObject that holds
    text, with the caption of a figure ('Figure 3: ...', `_FIGURE_NAME`) right under it, or a panel of such a figure.

    Deliberate: a chart or a diagram that a paper includes as a drawing of its own brings its labels with it, and they
    stand in rows and columns: the ticks of three panels were a table of three columns, the boxes of a flow chart a grid
    with a word in every tenth cell. `_is_drawing` knows a drawing by the strokes through its cells, which a bar chart, a
    heat map or a diagram of boxes does not have. The document says it plainly: what stands in the drawing over 'Figure 3'
    is that figure. Only an embedded drawing is taken, the outermost one, and only when most characters of the page are
    not in it (`_FIGURE_TEXT_MAX`: a page set as one drawing, or two pages on a sheet, is text); the caption is a line of
    the page, not of a drawing. A table shown as a figure is a table: a ruled grid that is written all over
    (`_is_written_grid`), and rows without rules that are values under a row of names (`_is_table_of_values`) or text
    set in columns (`_is_text_in_columns`). A page of more than `_DRAWINGS_MAX` such drawings is not asked: 6,000 of
    them on one page took 17 seconds, 5 without the question (Pinned by:
    test_pdf_named_figures.py::TestManyDrawingsOnOnePage).
    Pinned by: test_pdf_named_figures.py (docs/decisions/pdf-tables.md).
    """
    objects = page.objects  # type: ignore[attr-defined]
    if not objects.get("figure") or not any(_names_a_figure(line) for line in objects.get("textlinehorizontal") or ()):
        return []  # most pages: nothing embedded, or no caption of a figure
    drawings, captions = _drawings_and_captions(page)
    if not drawings or not captions or len(drawings) > _DRAWINGS_MAX:
        return []
    named = [drawn for drawn, stated in drawings
             if any(_is_right_under(caption, box) for caption in captions for box in (drawn, stated))]
    others = [drawn for drawn, _ in drawings if drawn not in named]
    for figure in named:  # a panel of a named figure is named too, and so is the panel beside that one
        panels = [box for box in others if _are_panels(box, figure)]
        if panels:
            named.extend(panels)
            others = [box for box in others if box not in panels]
    return named


def _drawings_and_captions(page: object) -> tuple[list[tuple[_Box, _Box]], list[_Box]]:
    """The outermost embedded drawings of a page that hold some of its text, not most of it, each as the part of the page
    it draws on and the box its file states for it (`_where_shown`), and the lines of the page itself that start as the
    caption of a figure does.

    The layout is walked as pdfplumber walks it (a container, then what it holds), so that each drawing and each line
    meets its place among the objects of the page."""
    objects = page.objects  # type: ignore[attr-defined]
    places, lines = iter(objects.get("figure") or ()), iter(objects.get("textlinehorizontal") or ())
    drawings: list[tuple[LTFigure, dict | None, list[float]]] = []
    captions: list[_Box] = []
    characters = 0

    def walk(held: Iterable[object], inside: list[float] | None) -> None:
        nonlocal characters
        for obj in held:
            if isinstance(obj, LTContainer):
                within = inside
                if isinstance(obj, LTFigure):
                    place = next(places, None)
                    if inside is None:
                        within = [0, math.inf, math.inf, -math.inf, -math.inf]  # its characters, and the box of what it draws
                        drawings.append((obj, place, within))
                elif isinstance(obj, LTTextLineHorizontal):
                    line = next(lines, None)
                    if inside is None and line is not None and _names_a_figure(line):
                        captions.append((line["x0"], line["top"], line["x1"], line["bottom"]))
                walk(obj._objs, within)
                continue
            written = isinstance(obj, LTChar) and bool(obj.get_text().strip())
            characters += written
            if inside is not None and (written or not isinstance(obj, LTChar)) and hasattr(obj, "bbox"):
                x0, y0, x1, y1 = obj.bbox
                inside[:] = (inside[0] + written, min(inside[1], x0), min(inside[2], y0), max(inside[3], x1), max(inside[4], y1))

    walk(page.layout._objs, None)  # type: ignore[attr-defined]
    shown = [(_where_shown(figure, place, (x0, y0, x1, y1)), _where_shown(figure, place, None))
             for figure, place, (held, x0, y0, x1, y1) in drawings if 0 < held < _FIGURE_TEXT_MAX * characters]
    return [(drawn, stated) for drawn, stated in shown if drawn is not None and stated is not None], captions


def _where_shown(figure: LTFigure, place: dict | None, drawn: _Box | None) -> _Box | None:
    """The part of the page an embedded drawing is shown in (x0, top, x1, bottom): its box, cut to the clip it was drawn
    under (`_pdf_pdfminer.shown_box`) and, when `drawn` is given, to what it draws (as that clip in the coordinates of
    pdfminer: upwards from the foot of the page). None for one that is shown nowhere.

    Deliberate: the box of an embedded drawing is the one its file states, and that is often not where the drawing is.
    A paper that shows a part of a page of drawings includes the whole page and clips it; a mark in the margin of every
    page is a drawing with the box of the page; a chart from a plotting program states a box many times the size of
    the paper. Such a box lay over the text of the page: the headings in it were labels of a figure, and its tables no
    tables. What stands in a figure is therefore asked of the part it draws on. The stated box is still where the page
    was laid out around it, and a caption right under either names the figure
    (Pinned by: test_pdf_named_figures.py::TestADrawingSmallerThanItsBox, TestWhereAFigureStands)."""
    if place is None:
        return None
    left, upper = place["x0"] - figure.x0, place["top"] + figure.y1  # (x on the page = left + x, top = upper - y)
    x0, top, x1, bottom = place["x0"], place["top"], place["x1"], place["bottom"]
    for part in (shown_box(figure), drawn):
        if part is not None:
            x0, top, x1, bottom = max(x0, left + part[0]), max(top, upper - part[3]), min(x1, left + part[2]), min(bottom, upper - part[1])
    if not (-_FAR < x0 < x1 < _FAR and -_FAR < top < bottom < _FAR):
        return None
    return x0, top, x1, bottom


def _names_a_figure(line: dict) -> bool:
    return bool(_FIGURE_NAME.match(" ".join(line.get("text", "").split())))


def _is_right_under(caption: _Box, drawing: _Box) -> bool:
    return (min(caption[2], drawing[2]) > max(caption[0], drawing[0])
            and -_CAPTION_INSIDE_MAX <= caption[1] - drawing[3] <= _CAPTION_UNDER_MAX)


def _are_panels(box: _Box, named: _Box) -> bool:
    """Whether a drawing stands beside a named one, or right above it."""
    level = min(box[3], named[3]) - max(box[1], named[1])
    beside = (level > _PANEL_LEVEL_MIN * min(box[3] - box[1], named[3] - named[1])
              and max(box[0], named[0]) - min(box[2], named[2]) < _PANEL_GAP_MAX)
    above = min(box[2], named[2]) > max(box[0], named[0]) and 0 <= named[1] - box[3] < _PANEL_GAP_MAX
    return beside or above


def _are_labels_of_a_figure(figures: Sequence[_Box], lines: Iterable[_Line], rows: list[list[str]]) -> bool:
    """Whether the lines of a table found without rules (its cell text `rows`) are the labels of a drawing the document
    calls a figure (`_named_figures`): more than half of them stand in one, and the rows are no table of values
    (`_is_table_of_values`) and no text set in columns (`_is_text_in_columns`).

    More than half and not each: the numbers along the axes of the panels of a figure stand in rows with the names
    under the panels ('(a) The effect of the rate'), which the page writes itself."""
    if not figures:
        return False
    boxes = [(line.x0, line.top, line.x1, line.bottom) for line in lines]
    return (sum(_stands_in(box, figures) for box in boxes) * 2 > len(boxes) and not _is_table_of_values(rows)
            and not _is_text_in_columns(rows))


def _stands_in(box: _Box, figures: Sequence[_Box]) -> bool:
    """Whether the middle of a box lies in one of the figures."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return any(x0 - _FIGURE_EDGE <= x <= x1 + _FIGURE_EDGE and top - _FIGURE_EDGE <= y <= bottom + _FIGURE_EDGE
               for x0, top, x1, bottom in figures)
