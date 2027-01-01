"""Marks drawn as shapes beside text: check boxes with their ticks, and circles used as bullets."""

from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass
import math
import re
from typing import NamedTuple

from opendockit._compat import sum
from opendockit.extractors._pdf_box_stacks import may_be_stack, stacks
from opendockit.extractors._pdf_links import _link_boxes
from opendockit.extractors._pdf_model import (
    _BULLET_START,
    _CHECKBOX_GAP_RATIO,
    _CHECKBOX_MARK_OVERFLOW_RATIO,
    _CHECKBOX_SIDE,
    _MARKER_GAP_RATIO,
    _SHADE_MIN_SIDE,
    _bbox,
    _encloses,
    _inside_any,
    _is_white,
    _Line,
    _PointGrid,
)
from opendockit.extractors._pdf_paper_title import _leads_to_a_journal
from opendockit.extractors._pdf_typed_ticks import _WRITTEN_BOXES


def _mark_checkboxes(page: object, lines: list[_Line], tables: list[tuple[float, float, float, float]],
                     in_cells: Callable[[dict], bool] = lambda box: False) -> list[tuple[float, float, float, float]]:
    """When a check box drawn as a rectangle sits right beside text, puts ☑ (a line or filled rectangle inside) or ☐ (empty box)
    on that line.

    When the '□ 동의함 □ 동의하지 않음' (agree / do not agree) of a consent form is drawn with rectangles and an angled stroke,
    there are no characters and which side was chosen was lost (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestCheckboxesDrawnAsShapes). Only boxes meeting all of the following are considered
    (deliberate, conservative): an unfilled outlined rectangle, a square with a side in the `_CHECKBOX_SIDE` range (sides differ by
    at most 1.5pt), not touching another rectangle (a row of character cell boxes), outside ruled tables, the box centre within the
    label line's height, no characters inside the box. The label is, of the line starting to the right of the box (mark before the
    text) and the line ending to its left (mark after the text, '동의함 ☑'), the one closer to the box, and that distance is at
    most `_CHECKBOX_GAP_RATIO` × the larger of the box width and the label's character size. On a tie, the right one (the common
    form with the box in front). Looking only to the right, a box after its label attached to the next label and the chosen side
    was swapped (Pinned by: TestCheckboxesBesideTheirLabels). A line already starting (ending) with a box character (☐☑■□) is left
    alone.
    Known accepted gap: boxes inside ruled table cells and boxes wedged between words and grouped into one line are not
    considered. A square bullet drawn only as an outline becomes ☐.

    Gives the places of the icons that were no boxes (`_sign_over`, `_badges`), whose dots are no bullets either.
    """
    rects = page.rects
    boxes = [rect for rect in rects
             if rect.get("stroke") and not rect.get("fill") and _CHECKBOX_SIDE[0] <= rect["width"] <= _CHECKBOX_SIDE[1]
             and abs(rect["width"] - rect["height"]) <= 1.5 and not _inside_any(rect, tables)]
    boxes += _stacked_boxes(page, tables)
    curve_boxes = _curve_boxes(page.curves, tables)
    typed = getattr(getattr(getattr(page, "root_page", page), "layout", None), _WRITTEN_BOXES, ())
    icons: list[tuple[float, float, float, float]] = []
    if not (boxes or curve_boxes or typed) or not lines:
        return icons

    marks = _MarkIndex([*(curve for curve in page.curves if curve.get("stroke") or not _is_white_ground(curve)), *page.lines,
                         *(rect for rect in rects if rect.get("fill") and not _is_white_ground(rect))])
    # The characters a box may hold are looked up by the grid cell of their top-left corner and the label lines by a binary
    # search over line tops (`_LinesSpanning`): every box scanned all the characters and lines of the page, so 8,000 separate
    # 8pt squares beside 400 lines of text took 32 seconds (Pinned by:
    # test_audit_pdf_head.py::TestManySquaresOnOnePage::test_squares_beside_much_text_take_linear_time). A character whose
    # sides are turned inside out is always tested: only for the others does lying inside a box put the corner inside it
    chars = _PointGrid(page.chars, lambda char: ((char["x0"], char["top"]) if char["x0"] <= char["x1"] and char["top"] <= char["bottom"]
                                                 else (math.nan, math.nan)))
    spanning = _LinesSpanning(lines)
    before: set[int] = set()  # lines with the mark placed before the text
    after: set[int] = set()  # lines with the mark placed after the text
    # Rectangles at most `cell` pt on a side are looked up by the grid cell of their top-left corner: one that touches a box starts
    # at most `cell` + 1pt before the box and no later than 0.5pt after it, so it is in one of the cells searched below. Larger
    # ones (frames, cell backgrounds) and those with huge or non-finite coordinates are always scanned. Every box scanned all the
    # rectangles of the page, so a page of 10,000 separate 8pt squares took 17 seconds here
    # (Pinned by: test_audit_pdf_head.py::TestManySquaresOnOnePage).
    cell = 64.0
    near: dict[tuple[int, int], list[dict]] = {}
    far: list[dict] = []
    for rect in rects:
        small = (all(abs(rect[side]) < 1e9 for side in ("x0", "top", "x1", "bottom"))
                 and rect["x1"] - rect["x0"] <= cell and rect["bottom"] - rect["top"] <= cell)
        (near.setdefault((math.floor(rect["x0"] / cell), math.floor(rect["top"] / cell)), []) if small else far).append(rect)

    written = _MarkIndex([char for char in page.chars if char["text"] in ("\u2610", "\u2611", "\u2612")]) if typed else None
    moved = _place_typed(typed, spanning, written, in_cells, (before, after)) if typed else set()
    for box in boxes:
        if written and _is_written(box, written):
            continue
        around = rects
        if all(abs(box[side]) < 1e9 for side in ("x0", "top", "x1", "bottom")):
            cells = [near.get((column, row), ())
                     for column in range(math.floor((box["x0"] - 1) / cell) - 1, math.floor((box["x1"] + 0.5) / cell) + 1)
                     for row in range(math.floor((box["top"] - 1) / cell) - 1, math.floor((box["bottom"] + 0.5) / cell) + 1)]
            around = (other for group in (far, *cells) for other in group)
        if any(other is not box and other["x0"] <= box["x1"] + 0.5 and box["x0"] <= other["x1"] + 0.5
               and other["top"] <= box["bottom"] + 0.5 and box["top"] <= other["bottom"] + 0.5
               and not _encloses(_bbox(box), _bbox(other)) and not _encloses(_bbox(other), _bbox(box))
               for other in around):
            continue  # box touching another rectangle (a row of character cell boxes). A frame around the box or a filled mark inside is fine
        _put_checkbox_mark(box, any(mark is not box and _ticks(box, mark) for mark in marks.around(box)), chars, spanning, before,
                           after)

    # For curve boxes (rounded-corner boxes, radio buttons) the curves drawn on top of each other on the same spot (white background
    # + outline) are taken as one group. Without a mark, only if the group has a drawn outline and there is another curve box in
    # the same row — circle bullets placed one per line are not boxes.
    rows = _GroupRows(curve_boxes)
    tiles = _tiles(page) if curve_boxes else []
    links = _sign_links(page) if curve_boxes else []
    badges: list[tuple[float, float, float, float]] | None = None
    for group in curve_boxes:
        box = group[0]
        outlined = any(member.get("stroke") for member in group)
        if tiles and not outlined and any(_encloses(tile, _bbox(box)) for tile in tiles):
            continue
        sign = _sign_over(box, links) if links else None
        if sign is not None:
            icons.append(_bbox(box) if sign.author else sign.place)
            if sign.author:
                _mark_after_a_sign(box, spanning)
            continue
        if written and _is_written(box, written):
            continue
        ticked = any(all(mark is not member for member in group) and _ticks(box, mark) for mark in marks.around(box))
        if ticked and not outlined:
            badges = _badges(page, tables) if badges is None else badges
            if any(_encloses(badge, _bbox(box)) for badge in badges):
                icons.append(_bbox(box))
                continue
        if not ticked and not (outlined
                               and rows.has_other(group, (box["top"] + box["bottom"]) / 2)):
            continue
        _put_checkbox_mark(box, ticked, chars, spanning, before, after)
    if moved:
        lines[:] = [line for line in lines if id(line) not in moved]
    return icons


# The pages the signs of an author (with the number of the author) and of an article link to
_AUTHOR_ADDRESS = re.compile(r"https?://(?:[\w-]+\.)*orcid\.org/(?:\d{4}-){3}\d{3}[\dX]\b", re.I)
_ARTICLE_ADDRESS = re.compile(r"https?://(?:[\w-]+\.)*crossmark(?:\.crossref)?\.org(?:[/?#]|$)", re.I)
# A link over a logo is this many times as high as a piece of it at least
_LOGO_LINK_MIN = 2.0
# The authors go on after the sign of one of them within this many heights of their line: a line further off is another column
_AFTER_A_SIGN_MAX = 1.0


class _Sign(NamedTuple):
    """A link under which a box is no box: its place, how many times as high as the box it has to be, and whether it leads to an
    author."""

    place: tuple[float, float, float, float]
    times: float
    author: bool


def _sign_links(page: object) -> list[_Sign]:
    """The links of the page under which a box is no box: those to an ORCID or to CrossMark, and those to a journal
    (`_pdf_paper_title._leads_to_a_journal`), which lie over its logo.

    Deliberate: where the link leads is asked, not where it lies. The words of a list, or a whole card with its ticks, may be
    links, and each choice of a survey sent as a mail is one. Known accepted gap: the ticks on a card that links to the page of
    a journal, twice as high as they are, are taken for its logo (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestIconsAreNoBoxes::test_a_box_that_links_anywhere_else_stays_one)."""
    found = []
    for place, address in _link_boxes(page):
        author = _AUTHOR_ADDRESS.match(address) is not None
        if author or _ARTICLE_ADDRESS.match(address):
            found.append(_Sign(place, 0.0, author))
        elif _leads_to_a_journal(address):
            found.append(_Sign(place, _LOGO_LINK_MIN, False))
    return found


def _sign_over(box: dict, links: list[_Sign]) -> _Sign | None:
    x, y = (box["x0"] + box["x1"]) / 2, (box["top"] + box["bottom"]) / 2
    return next((sign for sign in links if sign.place[0] <= x <= sign.place[2] and sign.place[1] <= y <= sign.place[3]
                 and sign.place[3] - sign.place[1] >= box["height"] * sign.times), None)


def _mark_after_a_sign(box: dict, spanning: "_LinesSpanning") -> None:
    """Notes on the line that begins right of the sign of an author (`box`) that it goes on with the authors
    (`_Line.after_a_sign`).

    The sign cuts the line of the authors in pieces (', Mary Smith^2'), which are as large as headings. While the sign was read
    as a box or its dot as a bullet they were items of a list; without the mark they were headings of the paper, and its
    sections went a level down under them (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestIconsAreNoBoxes::test_the_line_after_the_sign_of_an_author_is_no_heading). The title in
    the next column is none of them (test_a_title_in_the_next_column_stays_one)."""
    middle = (box["top"] + box["bottom"]) / 2
    line = min((line for line in spanning.at(middle) if line.top <= middle <= line.bottom
                and box["x1"] - 0.5 <= line.x0 <= box["x1"] + line.height * _AFTER_A_SIGN_MAX), key=lambda line: line.x0, default=None)
    if line is not None:
        line.after_a_sign = True


# The frame of a badge holds this many letters drawn as shapes at least
_BADGE_LETTERS = 12


def _badges(page: object, tables: list[tuple[float, float, float, float]]) -> list[tuple[float, float, float, float]]:
    """The square frames of the page, as large as a tile (`_TILE_SIDE`) and painted or not, with letters in them that are drawn as
    shapes, `_BADGE_LETTERS` small filled shapes at least, and no character: the badge 'Check for updates' of CrossMark beside
    the title of an article, whose mark was a ticked box in the middle of the title. A card with a row of small ornaments holds
    the label of its box too."""
    frames = [_bbox(shape) for shape in (*page.curves, *page.rects)
              if _TILE_SIDE[0] <= shape["width"] <= _TILE_SIDE[1] and abs(shape["width"] - shape["height"]) <= 1.5
              and not _inside_any(shape, tables)]
    frames = list(dict.fromkeys(frames))
    if not frames or len(frames) > _TILES_MAX:
        return []
    frames = _without_characters(frames, page)
    small = [_bbox(shape) for shape in page.curves
             if shape.get("fill") and shape["width"] < _CHECKBOX_SIDE[0] and shape["height"] < _CHECKBOX_SIDE[0]]
    return [frame for frame in frames if sum(_encloses(frame, letter) for letter in small) >= _BADGE_LETTERS]


# The side of a tile a logo is drawn on
_TILE_SIDE = (18.0, 72.0)
# A page with more of them is a mosaic or a heat map, each square of it asked for every shape of the page
_TILES_MAX = 50
# The corners of a tile drawn as a path enclose this share of its box at least: the four of a circle half of it
_TILE_FILLED = 0.4


def _tiles(page: object) -> list[tuple[float, float, float, float]]:
    """The coloured squares of the page with no character on them, larger than a box: the grounds of logos and icons.

    Deliberate: a shape painted on one without an outline is a piece of the picture. The journals of MDPI print such a tile
    before their name: a hexagon of its drawing with a bond inside it was a box with its tick ('\u2611 nutrients'), and a dot of
    it a bullet. The dots of icons before the titles of sections made items of a list of them. A box drawn with an outline
    stays one on any ground, and so does a box on the ground of its row or card, which holds its label (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestPiecesOfLogos)."""
    found = [_bbox(shape) for shape in (*page.rects, *page.curves)
             if shape.get("fill") and _TILE_SIDE[0] <= shape["width"] <= _TILE_SIDE[1] and abs(shape["width"] - shape["height"]) <= 1.5
             and not _is_white_ground(shape) and _fills_its_box(shape)]
    if not found or len(found) > _TILES_MAX:
        return []
    return _without_characters(list(dict.fromkeys(found)), page)


def _without_characters(places: list[tuple[float, float, float, float]], page: object) -> list[tuple[float, float, float, float]]:
    """Those of the places no character stands in."""
    centres = [((char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2) for char in page.chars if char["text"].strip()]
    return [place for place in places if not any(place[0] <= x <= place[2] and place[1] <= y <= place[3] for x, y in centres)]


def _fills_its_box(shape: dict) -> bool:
    """Whether a shape is a tile and no ornament in the corner of a list, an L whose box holds the bullets on the paper."""
    points = shape.get("pts") or ()
    if shape.get("object_type") == "rect" or len(points) < 3:
        return shape.get("object_type") == "rect"
    area = abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, [*points[1:], points[0]], strict=True))) / 2
    return area >= shape["width"] * shape["height"] * _TILE_FILLED


def _stacked_boxes(page: object, tables: list[tuple[float, float, float, float]]) -> list[dict]:
    """The boxes of the stacks outside the tables, each as a rectangle of its own (`_pdf_box_stacks`)."""
    outlines = [rect for rect in page.rects if rect.get("stroke") and not rect.get("fill") and may_be_stack(_bbox(rect))
                and not _inside_any(rect, tables)]
    if not outlines:
        return []
    lines = [_bbox(line) for line in (*page.lines, *page.rects)]
    letters = [_bbox(char) for char in page.chars if char["text"].strip("\u2610\u2611\u2612 ")]
    strokes = [_bbox(shape) for shape in (*page.lines, *page.curves) if shape.get("stroke")]
    grounds = [_bbox(shape) for shape in (*page.rects, *page.curves)
               if shape.get("fill") and not _is_white(shape.get("non_stroking_color"))]
    return [{"x0": x0, "top": top, "x1": x1, "bottom": bottom, "width": x1 - x0, "height": bottom - top}
            for _, squares in stacks([_bbox(rect) for rect in outlines], lines, letters, grounds, strokes) for x0, top, x1, bottom in squares]


def _mark_circle_bullets(page: object, lines: list[_Line], drawings: list[tuple[float, float, float, float]] | None = None) -> None:
    """Puts a small circle bullet drawn as a curve (filled circle → •, outlined circle → ◦) in front of the line that starts to its
    right at the same height.

    Chrome draws `<ul>` bullets not as characters but as 3pt curves (level 1 a filled circle, level 2 an outlined circle), so the
    bullets vanished and the list hierarchy went flat (Pinned by: test_pdf_toc_and_checkboxes.py::TestBulletsDrawnAsCircles). The
    position rule is the same as in `_marker_rows`: a line that starts close to the right of the circle (within
    `_MARKER_GAP_RATIO` × the line height) and whose height contains the circle's vertical centre. The circle has a nearly square
    box, a diameter of at least `_SHADE_MIN_SIDE`, smaller than a check box (`_CHECKBOX_SIDE`) and at most 0.6 × the line height —
    a circle as large as the line height (a radio button) is not a bullet. A line already starting with a bullet or box character
    is left alone, and so is a shape in one of the `drawings` (the grids of the named figures of the page, read as text) or on
    the ground of a logo (`_tiles`).

    Chrome draws level 3 bullets as filled rectangles of the same size (not curves); by the same position rule ▪ is placed (▫ if
    outline only) (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestBulletsDrawnAsCircles::test_third_level_square_bullets_are_kept).
    The lines whose height holds the circle's centre are looked up by binary search (`_LinesSpanning`) instead of scanning every
    line for every small shape (Pinned by: test_audit_pdf_text.py::TestManyCurveBoxes).
    """
    spanning = _LinesSpanning(lines)
    tiles: list[tuple[float, float, float, float]] | None = None
    for curve in [*page.curves, *page.rects]:
        width, height = curve["x1"] - curve["x0"], curve["bottom"] - curve["top"]
        if not (_SHADE_MIN_SIDE <= width < _CHECKBOX_SIDE[0] and abs(width - height) <= 0.5) or not (curve.get("fill") or curve.get("stroke")):
            continue
        if drawings and _inside_any(curve, drawings):
            continue
        if tiles is None:
            tiles = _tiles(page)
        if any(_encloses(tile, _bbox(curve)) for tile in tiles):
            continue
        middle = (curve["top"] + curve["bottom"]) / 2
        line = min((line for line in spanning.at(middle) if line.top <= middle <= line.bottom and width <= line.height * 0.6
                    and curve["x1"] - 0.5 <= line.x0 <= curve["x1"] + line.height * _MARKER_GAP_RATIO),
                   key=lambda line: line.x0, default=None)
        if line is None or _BULLET_START.match(line.text) or line.text[:1] in "☐☑☒■□":
            continue
        filled = curve.get("fill") and not _is_white(curve.get("non_stroking_color"))
        square = curve.get("object_type") == "rect"
        line.text = f"{('▪' if filled else '▫') if square else ('•' if filled else '◦')} {line.text}"
        line.x0 = curve["x0"]


class _LinesSpanning:
    """A page's lines sorted by top edge. `at(y)` gives, in page order, every line whose top-to-bottom range can hold `y`: lines up
    to `_TALL` pt tall found by binary search, plus taller lines and lines with coordinates that are not ordinary (`_ordinary`),
    which are always given."""

    _TALL = 64.0

    def __init__(self, lines: list[_Line]) -> None:
        self._lines = lines
        short = sorted((line.top, index) for index, line in enumerate(lines)
                       if _ordinary(line.top, line.bottom) and line.bottom - line.top <= self._TALL)
        kept = {index for _, index in short}
        self._tall = [index for index in range(len(lines)) if index not in kept]
        self._tops = [top for top, _ in short]
        self._order = [index for _, index in short]
        self._last: tuple[float, list[_Line]] | None = None  # boxes of one row ask for the same height

    def at(self, y: float) -> list[_Line]:
        if not _ordinary(y):
            return self._lines
        if self._last is None or self._last[0] != y:
            start, end = bisect_left(self._tops, y - self._TALL - 1.0), bisect_right(self._tops, y)
            self._last = y, [self._lines[index] for index in sorted([*self._order[start:end], *self._tall])]
        return self._last[1]


def _curve_boxes(curves: list[dict], tables: list[tuple[float, float, float, float]]) -> list[list[dict]]:
    """Candidate check boxes and radio buttons drawn as curves: closed (start and end point within 1pt) square-shaped curves (side
    `_CHECKBOX_SIDE`) grouped by same spot (each edge within 1.5pt), largest first. A group lying inside another group (the filled
    dot of a radio button) is a mark and is left out.

    The groups are looked up through a grid of the top-left corners of their first shapes (`_CornerGrid`) — a group that a shape
    joins or lies inside has its corner within one shape side of the shape's corner, and the first such group in creation order
    is taken, as a scan of all groups gives. Scanning all groups for every shape, with the row and tick scans below, took 35
    seconds on a page of 5,000 small circles (Pinned by: test_audit_pdf_text.py::TestManyCurveBoxes)."""
    shapes = [curve for curve in curves
              if (curve.get("stroke") or curve.get("fill")) and _CHECKBOX_SIDE[0] <= curve["width"] <= _CHECKBOX_SIDE[1]
              and abs(curve["width"] - curve["height"]) <= 1.5 and len(curve.get("pts") or ()) >= 4
              and math.dist(curve["pts"][0], curve["pts"][-1]) <= 1.0 and not _inside_any(curve, tables)]
    groups: list[list[dict]] = []
    reach = max((max(shape["x1"] - shape["x0"], shape["bottom"] - shape["top"]) for shape in shapes), default=0.0) + 2.0
    grid = _CornerGrid(reach)

    for shape in sorted(shapes, key=lambda curve: -curve["width"]):
        candidates = [groups[index] for index in grid.near(shape)]
        group = next((group for group in candidates
                      if all(abs(a - b) <= 1.5 for a, b in zip(_bbox(group[0]), _bbox(shape), strict=True))), None)
        if group is not None:
            group.append(shape)
        elif not any(_encloses(_bbox(group[0]), _bbox(shape)) for group in candidates):
            grid.add(shape, len(groups))
            groups.append([shape])

    return groups


def _ordinary(*values: float) -> bool:
    """Whether every value is a finite coordinate small enough (below 1e9 pt) for the grids and searches here to be exact."""
    return all(abs(value) < 1e9 for value in values)


class _CornerGrid:
    """Group numbers by the top-left corner of the group's first shape, in cells of `reach` pt. `near(shape)` gives, in creation
    order, every group whose corner lies within `reach` before to 1.5pt after the shape's corner — all a shape of side below
    `reach` - 2 can join (edges within 1.5pt) or lie inside (`_encloses`). Corners that are not ordinary numbers (`_ordinary`)
    are always given, and such a shape gets every group."""

    def __init__(self, reach: float) -> None:
        self._reach = max(reach, 1.0)
        self._cells: dict[tuple[int, int], list[int]] = {}
        self._odd: list[int] = []

    def add(self, shape: dict, number: int) -> None:
        if _ordinary(shape["x0"], shape["top"]):
            self._cells.setdefault((math.floor(shape["x0"] / self._reach), math.floor(shape["top"] / self._reach)), []).append(number)
        else:
            self._odd.append(number)

    def near(self, shape: dict) -> list[int]:
        if not _ordinary(shape["x0"], shape["top"]):
            return sorted([*self._odd, *(number for numbers in self._cells.values() for number in numbers)])
        found = list(self._odd)
        for column in range(math.floor((shape["x0"] - self._reach) / self._reach), math.floor((shape["x0"] + 1.5) / self._reach) + 1):
            for row in range(math.floor((shape["top"] - self._reach) / self._reach), math.floor((shape["top"] + 1.5) / self._reach) + 1):
                found.extend(self._cells.get((column, row), ()))
        return sorted(found)


class _GroupRows:
    """The curve-box groups sorted by the top of their first shape, answering 'is there another group whose first shape spans
    this height' with a binary search (the shapes are at most `_CHECKBOX_SIDE` + 1.5pt tall). Groups whose first shape has a
    coordinate that is not ordinary (`_ordinary`) are always looked at, and so is everything for a height that is not."""

    def __init__(self, groups: list[list[dict]]) -> None:
        finite = [group for group in groups if _ordinary(group[0]["top"], group[0]["bottom"])]
        self._odd = [group for group in groups if not _ordinary(group[0]["top"], group[0]["bottom"])]
        finite.sort(key=lambda group: group[0]["top"])
        self._groups = finite
        self._tops = [group[0]["top"] for group in finite]
        self._tallest = max((group[0]["bottom"] - group[0]["top"] for group in finite), default=0.0)

    def has_other(self, group: list[dict], middle: float) -> bool:
        if not _ordinary(middle):
            return any(other is not group and other[0]["top"] <= middle <= other[0]["bottom"] for other in [*self._groups, *self._odd])
        start, end = bisect_left(self._tops, middle - self._tallest - 1.0), bisect_right(self._tops, middle)
        return any(other is not group and other[0]["top"] <= middle <= other[0]["bottom"]
                   for other in [*self._groups[start:end], *self._odd])


class _MarkIndex:
    """Possible check marks (curves, lines, filled rectangles) by the 64pt grid cell of their centre. `around(box)` gives every
    mark whose centre can be inside the box — `_ticks` needs exactly that. A mark whose centre is not a finite number is inside no
    box and is left out; a box with a coordinate that is not finite gets every mark. Scanning every mark for every box was
    quadratic (`_curve_boxes`)."""

    _CELL = 64.0

    def __init__(self, marks: list[dict]) -> None:
        self._marks = marks
        self._cells: dict[tuple[int, int], list[dict]] = {}
        for mark in marks:
            x0, top, x1, bottom = _bbox(mark)
            middle_x, middle_y = (x0 + x1) / 2, (top + bottom) / 2
            if math.isfinite(middle_x) and math.isfinite(middle_y):
                self._cells.setdefault((math.floor(middle_x / self._CELL), math.floor(middle_y / self._CELL)), []).append(mark)

    def around(self, box: dict) -> list[dict]:
        if not all(math.isfinite(box[side]) for side in ("x0", "top", "x1", "bottom")) or box["x1"] < box["x0"] or box["bottom"] < box["top"]:
            return self._marks
        return [mark for column in range(math.floor(box["x0"] / self._CELL), math.floor(box["x1"] / self._CELL) + 1)
                for row in range(math.floor(box["top"] / self._CELL), math.floor(box["bottom"] / self._CELL) + 1)
                for mark in self._cells.get((column, row), ())]


def _is_written(box: dict, marks: "_MarkIndex") -> bool:
    return any(box["x0"] <= (mark["x0"] + mark["x1"]) / 2 <= box["x1"] and box["top"] <= (mark["top"] + mark["bottom"]) / 2 <= box["bottom"]
               for mark in marks.around(box))


def _put_checkbox_mark(box: dict, ticked: bool, chars: _PointGrid, lines: "_LinesSpanning", before: set[int], after: set[int]) -> None:
    """Puts ☑ (`ticked`) or ☐ on the label line of the box `box`. A box with characters inside or without a label is left alone.
    A character inside the box has its top-left corner inside it, so only those `chars` gives for the box are tested."""
    if any(box["x0"] < char["x0"] and char["x1"] < box["x1"] and box["top"] < char["top"] and char["bottom"] < box["bottom"]
           for char in chars.within(box["x0"], box["top"], box["x1"], box["bottom"])):
        return
    _put_beside_label(box, "☑" if ticked else "☐", lines, before, after)


@dataclass
class _Typed:
    """A box `_read_typed_ticks` wrote, while it is placed: the lines that hold its tick alone, the line it was put into and at which end."""

    box: dict
    own: list[_Line]
    line: _Line | None = None
    at_start: bool = False


def _place_typed(typed: list[dict], spanning: "_LinesSpanning", written: "_MarkIndex", in_cells: Callable[[dict], bool],
                 placed: tuple[set[int], set[int]]) -> set[int]:
    """Puts the boxes `_read_typed_ticks` wrote beside their labels, those the cells of tables hold apart, and those left without one
    beside the marks next to them (`_join_marks`). Gives the `id` of the lines that were ticks alone and are to be left out, as these
    stand elsewhere now."""
    moved: set[int] = set()
    boxes: list[_Typed] = []
    texts: dict[int, str] = {}  # of the lines that were given a mark, without it: another box may stand in the blanks at their ends
    between = [(box["text"], *box["mark"]) for box in typed if box["between"]]
    for box in typed:
        if box["between"] or in_cells(box) or not _is_written(box, written):  # (not on the page as it is read: turned, or outside what is seen)
            continue
        # By the letter and not by its box: a small one near the edge of the box is on a line that misses the middle of it
        x, y = box["mark"]
        # (more of them than were put between its words: 'Monthly \u2610 Annually' does not hold the box in the blanks after it)
        on = [line for line in spanning.at(y) if line.top <= y <= line.bottom and line.x0 <= x <= line.x1
              and texts.get(id(line), line.text).count(box["text"]) > sum(
                  text == box["text"] and line.x0 <= at <= line.x1 and line.top <= height <= line.bottom for text, at, height in between)]
        own = [line for line in on if not line.text.strip("\u2610\u2611\u2612 ")]
        if on and not own:
            # Grouped with its label by the layout already, or read with it from the characters
            text = on[0].text.strip()
            if text.startswith(box["text"]) or text.endswith(box["text"]):
                boxes.append(_Typed(box, [], on[0], text.startswith(box["text"])))
            continue
        entry = _Typed(box, own)
        boxes.append(entry)
        if all(line.text.strip() == box["text"] for line in own):  # (ticks side by side can be one line)
            label = _put_beside_label(box, box["text"], spanning, *placed)
            if label is not None:
                entry.line, entry.at_start = label
                texts[id(entry.line)] = entry.line.text[2:] if entry.at_start else entry.line.text[:-2]
                moved.update(id(line) for line in own)
    _join_marks(boxes, moved)
    return moved


def _join_marks(boxes: list[_Typed], moved: set[int]) -> None:
    """Puts each box without a label beside its neighbour in the row, at most twice its width away: at the end of the label that has the
    one before it, at the start of the label that has the one after it, or else into one line with the ticks next to it. In the
    columns 'Yes' and 'No' of a list of questions the two boxes stand far from any words, and '\u2612' alone did not say which
    one was ticked ('\u2612 \u2610')."""
    for row in _rows_of(boxes):
        for entries, at_start in ((row, False), (row[::-1], True)):
            for last, entry in zip(entries, entries[1:], strict=False):
                if entry.line is None and last.line is not None and last.at_start is at_start and len({id(line) for line in entry.own}) <= 1 and all(
                        line.text.strip() == entry.box["text"] for line in entry.own):
                    entry.line, entry.at_start = last.line, at_start
                    text = entry.box["text"]
                    entry.line.text = f"{text} {entry.line.text}" if at_start else f"{entry.line.text} {text}"
                    moved.update(id(line) for line in entry.own)
        run: list[_Typed] = []
        for entry in [*row, None]:
            if entry is not None and entry.line is None:
                run.append(entry)
                continue
            own = list({id(line): line for member in run for line in member.own}.values())
            if own and len(run) > 1:
                own[0].text = " ".join(member.box["text"] for member in run)
                own[0].parts = own[0].fine_parts = ()
                moved.update(id(line) for line in own[1:])
            run = []


def _rows_of(boxes: list[_Typed]) -> list[list[_Typed]]:
    """The boxes in runs from left to right, each at the height of the one before it and at most twice its width away."""
    heights: list[list[_Typed]] = []
    for entry in sorted(boxes, key=lambda entry: entry.box["top"]):
        if not heights or entry.box["top"] - heights[-1][0].box["top"] > entry.box["width"] / 4:
            heights.append([])
        heights[-1].append(entry)
    rows: list[list[_Typed]] = []
    for height in heights:
        height.sort(key=lambda entry: entry.box["x0"])
        for number, entry in enumerate(height):
            if number == 0 or entry.box["x0"] - height[number - 1].box["x1"] > entry.box["width"] * _CHECKBOX_GAP_RATIO:
                rows.append([])
            rows[-1].append(entry)
    return rows


def _put_beside_label(box: dict, mark: str, lines: "_LinesSpanning", before: set[int],
                      after: set[int]) -> tuple[_Line, bool] | None:
    """Puts `mark` on the label line of the box; that line and whether at its start, None without a label."""
    label = _checkbox_label(box, lines, before, after)
    if label is None:
        return None
    line, on_right = label
    line.text = f"{mark} {line.text}" if on_right else f"{line.text} {mark}"
    line.parts = line.fine_parts = ()  # the split pieces do not carry the mark
    (before if on_right else after).add(id(line))
    return line, on_right


def _checkbox_label(box: dict, lines: "_LinesSpanning", before: set[int], after: set[int]) -> tuple[_Line, bool] | None:
    """The label line of the check box `box` and whether that line is to the right of the box. The closer of the line starting to
    the right and the line ending to the left. Only the lines whose height can hold the box's middle are looked at, in page
    order, so a tie goes to the line a scan of all lines would pick."""
    middle = (box["top"] + box["bottom"]) / 2
    found: list[tuple[float, bool, float, _Line]] = []

    for line in lines.at(middle):
        if not line.top <= middle <= line.bottom:
            continue
        reach = max(box["width"], line.size) * _CHECKBOX_GAP_RATIO
        start, end = line.x0, line.x1
        if "after" in box and start <= box["x1"] + reach and box["x0"] - reach <= end:
            start, end = _written_part(line, box)
        right_gap, left_gap = start - box["x1"], box["x0"] - end
        if 0 <= right_gap <= reach and id(line) not in before and not line.text.startswith(("☐", "☑", "☒", "■", "□")):
            found.append((right_gap, False, line.x0, line))
        elif 0 <= left_gap <= reach and id(line) not in after and not line.text.endswith(("☐", "☑", "☒", "■", "□")):
            found.append((left_gap, True, -line.x1, line))

    if not found:
        return None
    _, on_left, _, line = min(found, key=lambda item: item[:3])
    return line, not on_left


def _written_part(line: _Line, box: dict) -> tuple[float, float]:
    """Where a line beside a box of `_read_typed_ticks` starts and ends without the blanks at its ends, by the nearest letters of the page
    before and after the box. A label begun with blanks starts in its box: passed over for that, its tick went to the label on the
    other side ('Par mail ? ☒', 'Oui')."""
    before, after = (edge if line.x0 - 1 <= edge <= line.x1 + 1 else None for edge in (box["before"], box["after"]))
    if before is None and after is not None:
        return max(line.x0, after), line.x1
    if after is None and before is not None:
        return line.x0, min(line.x1, before)
    return line.x0, line.x1


def _is_white_ground(shape: dict) -> bool:
    """Whether a shape is filled with white: the ground of a box whose outline is drawn apart, which ticks nothing. Taken for a mark, it
    ticked every box of a form nobody had filled in, 52 on the first page of a tax return (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestCheckboxesDrawnAsShapes::test_the_white_ground_of_a_box_is_no_tick)."""
    return bool(shape.get("fill")) and _is_white(shape.get("non_stroking_color"))


def _ticks(box: dict, mark: dict) -> bool:
    """Whether `mark` (a line, curve or filled rectangle) is a check mark inside the box: its centre is inside the box, it is at
    least 0.4 × the box width, and it spills outside the box by at most `_CHECKBOX_MARK_OVERFLOW_RATIO` × the box width. A
    hand-drawn X going 1.5pt past the corners used to give an empty box (Pinned by:
    test_pdf_toc_and_checkboxes.py::TestCheckboxesBesideTheirLabels::test_mark_that_overflows_the_box_a_little_is_still_a_tick).
    """
    x0, top, x1, bottom = _bbox(mark)
    slack = box["width"] * _CHECKBOX_MARK_OVERFLOW_RATIO
    return (box["x0"] <= (x0 + x1) / 2 <= box["x1"] and box["top"] <= (top + bottom) / 2 <= box["bottom"]
            and _encloses((box["x0"] - slack, box["top"] - slack, box["x1"] + slack, box["bottom"] + slack), (x0, top, x1, bottom))
            and max(x1 - x0, bottom - top) >= box["width"] * 0.4)
