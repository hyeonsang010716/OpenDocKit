"""Check boxes ticked with a letter: an 'X' or a '✓' typed into a box that is drawn as a shape."""

from collections.abc import Iterator
import copy
import math

from pdfminer.layout import LTAnno, LTChar, LTContainer, LTCurve, LTLine, LTRect, LTTextLineHorizontal

from opendockit.extractors._pdf_model import _is_white


# What is typed into a box to tick it, and the ticked box it is written as. The cross stays a cross: beside a list of what is
# allowed (✓) and what is not (✗) both stand in boxes, and as one sign they would say the same. A multiplication sign ticks nothing.
_TYPED_TICKS = {**dict.fromkeys("Xx\u2715\u2716\u2717\u2718", "\u2612"), **dict.fromkeys("\u2713\u2714", "\u2611")}
# The same signs by their codes in ZapfDingbats: where the font is not embedded, pdfminer reads the code as a digit
_DINGBAT_TICKS = {**dict.fromkeys("34", "\u2611"), **dict.fromkeys("5678", "\u2612")}
_LETTERS = "Xx"  # the ticks that are letters too: only where the boxes like theirs say so (`_Kind`)
_EMPTY = "\u2610"
# The side of a box (points) and how far its sides may differ. Wider than for a box known by its shape alone (`_CHECKBOX_SIDE`):
# the letter in it says what it is
_SIDE, _UNEVEN = (5.0, 20.0), 4.0
# Boxes and characters are looked up by cells of this side (points), wider than a box. With more than `_CROWDED` things in one
# cell the page is no form, and nothing is looked up
_CELL, _CROWDED = 32.0, 300
# A character nearer than this (of the size of the mark) beside it is of the same word
_OF_ONE_WORD = 0.1
# Boxes whose edges are this near (points) touch: the cells into which a name is written letter by letter
_TOUCHES = 1.0
# The kinds of ticked boxes looked at: a form has one or two
_KINDS = 8
_WRITTEN_BOXES = "_opendockit_written_boxes"  # on the layout of a page: what `_read_typed_ticks` wrote and `_mark_checkboxes` places


class _Kind:
    """The boxes of a page drawn like one that holds a tick."""

    def __init__(self, first: LTCurve) -> None:
        self.first = first
        self.ticked: list[tuple[LTChar, LTCurve]] = []
        self.others: list[LTCurve] = []
        self.holds_text = False  # one of them holds a letter, or a number right beside a ticked one

    def ticks(self) -> list[tuple[LTChar, LTCurve]]:
        """The ticks that are ones. An 'X' is one only when another box is drawn alike that has none, and none holds a letter: boxes that all
        hold an 'X' are those of an initial, a key ('Press X') or a product, and beside 'F', 'E', 'L', 'I' the 'X' is of the name.
        Numbers stand in such boxes on forms, before each question, and speak against a tick only right beside it ('7', 'X', '4', '2')."""
        letters_tick = bool(self.others) and not self.holds_text
        return [(mark, box) for mark, box in self.ticked if letters_tick or mark.get_text() not in _LETTERS]


def _read_typed_ticks(page: object) -> None:
    """Gives the letter typed into a check box of the pdfplumber `page` the text of a ticked box (☑, ☒).

    The boxes of a form are drawn, and what is typed into them, or was filled in and made part of the page, is a letter: 'Yes ✓ No' did
    not say which of the two was ticked, and beside a letter a little taller than its box an empty box was written. The box is a
    square or nearly one (`_SIDE`, `_UNEVEN`), drawn as a rectangle or a closed curve (a circle too). The letter stands alone in
    it, its middle inside, and is of no word. A box that touches another of its size is a cell for one letter of a name.
    On a page with such a box the empty ones drawn alike are written too (☐): 'Yes ☑ No' says as little as before.

    Only characters are changed and added here, before pdfplumber builds anything from them, so that the cells of a table hold them. A box
    between two words of a line is put into that line. One before or after its label is left to `_mark_checkboxes`, which has the
    lines as they are written: put into pdfminer's line, the mark was gone where the line is read again from its characters (Hebrew,
    letters set apart, fake bold), and a line made wider by it fell into the table beside it.
    Pinned by: test_pdf_typed_ticks.py
    """
    if "_objects" in vars(page):
        return
    letters, shapes = [], []
    for item in _layout_items(page.layout):
        if not isinstance(item, LTTextLineHorizontal):
            (letters if isinstance(item, LTChar) else shapes).append(item)
    marks = [letter for letter in letters if _ticked(letter) and _is_placed(letter) and _is_level(letter)]
    if not marks:
        return
    placed = [shape for shape in shapes if _is_placed(shape)]
    boxes = _by_middle([shape for shape in placed if _is_box(shape)])
    written = _by_middle([letter for letter in letters if letter.get_text().strip() and _is_placed(letter)])
    drawn = _by_middle(placed)
    if any(len(cell) > _CROWDED for cells in (boxes, written, drawn) for cell in cells.values()):
        return
    ticked = [(mark, box) for mark in marks for box in [_box_of(mark, boxes)] if box is not None and not _is_letter_cell(box, boxes)
              and not any(_shares(mark, box, other) for other in _around(mark, written) if other is not mark)]
    kinds = _kinds(ticked, boxes, written)
    kinds = [kind for kind in kinds if kind.ticks()]
    ticks = [tick for kind in kinds for tick in kind.ticks()]
    if not ticks:
        return
    for mark, _ in ticks:
        mark._text = _ticked(mark)
    template = ticks[0][0]
    empty = []
    for kind in kinds:
        empty += [box for box in kind.others if not any(_holds(box, letter) for letter in _around(box, written))
                  and not _is_letter_cell(box, boxes) and not any(_is_drawn_in(box, shape) for shape in _around(box, drawn))]
    added = [(_empty_mark(template, box), box) for box in empty]
    inside_lines = _put_between_words(added, written, page.layout)
    for mark, _ in added:
        if id(mark) not in inside_lines:
            page.layout.add(mark)
    left, top = page.mediabox[:2]
    page.layout.__dict__[_WRITTEN_BOXES] = [
        {"text": mark.get_text(), **_letters_beside(mark, box, written, left),
         "mark": (_middle(mark)[0] + left, float(page.height) - _middle(mark)[1] + top), "x0": box.x0 + left, "x1": box.x1 + left, "width": box.width,
         "top": float(page.height) - box.y1 + top, "bottom": float(page.height) - box.y0 + top}
        for mark, box in [*ticks, *added] if id(mark) not in inside_lines]


def _kinds(ticked: list[tuple[LTChar, LTCurve]], boxes: dict[tuple[int, int], list], written: dict[tuple[int, int], list]) -> list[_Kind]:
    """The kinds of the ticked boxes, with the other boxes drawn alike (a box drawn twice is one)."""
    kinds: list[_Kind] = []
    for mark, box in ticked:
        kind = next((kind for kind in kinds if _is_alike(box, kind.first)), None)
        if kind is None:
            if len(kinds) == _KINDS:
                continue
            kinds.append(kind := _Kind(box))
        kind.ticked.append((mark, box))
    first, seen = (_by_middle([box for kind in kinds for _, box in kind.ticked]) for _ in range(2))
    for box in [box for cell in boxes.values() for box in cell]:
        kind = next((kind for kind in kinds if _is_alike(box, kind.first)), None)
        if kind is None or any(_is_same_spot(box, other) for other in _around(box, seen)):
            continue
        seen.setdefault(_cell_of(box), []).append(box)
        kind.others.append(box)
        held = [letter.get_text() for letter in _around(box, written) if _holds(box, letter) and not _ticked(letter)]
        kind.holds_text = (kind.holds_text or any(text.isalpha() for text in held)
                           or any(text.isalnum() for text in held) and any(_is_next_to(box, other) for other in _around(box, first)))
    return kinds


def _letters_beside(mark: LTChar, box: LTCurve, written: dict[tuple[int, int], list], left: float) -> dict[str, float]:
    """Where the nearest letter before the box ends and the nearest after it starts."""
    x, y = _middle(box)
    beside = [letter for letter in _around(box, written) if letter is not mark and letter.y0 <= y <= letter.y1]
    return {"before": max((letter.x1 for letter in beside if _middle(letter)[0] < x), default=-math.inf) + left,
            "after": min((letter.x0 for letter in beside if _middle(letter)[0] > x), default=math.inf) + left}


def _is_next_to(box: LTCurve, other: LTCurve) -> bool:
    """Whether two boxes stand in one row, less than a box apart."""
    return (abs(_middle(box)[1] - _middle(other)[1]) <= box.height / 4
            and max(box.x0, other.x0) - min(box.x1, other.x1) < min(box.width, other.width))


def _empty_mark(template: LTChar, box: LTCurve) -> LTChar:
    """An empty box as a character in the place of the drawn one."""
    mark = copy.copy(template)
    mark._text = _EMPTY
    mark.mcid = None  # of no marked content: with that of the ticked letter, the empty boxes went into its cell of a tagged table
    middle = _middle(box)[1]
    mark.set_bbox((box.x0, middle - template.height / 2, box.x1, middle + template.height / 2))
    return mark


def _put_between_words(added: list[tuple[LTChar, LTCurve]], written: dict[tuple[int, int], list], layout: LTContainer) -> set[int]:
    """Puts the marks whose box stands between two characters of one line into that line; the `id` of each that was."""
    line_of = {id(letter): line for line in _layout_items(layout) if isinstance(line, LTTextLineHorizontal) for letter in line}
    lines: dict[int, tuple[LTTextLineHorizontal, list[LTChar]]] = {}
    # Of the letters of a line: a box in the blanks at its end is not between two words. Put into one of the two copies of a label in
    # fake bold, it made them differ, and the label was written twice
    ends: dict[int, tuple[float, float]] = {}
    for mark, box in added:
        x, y = _middle(box)
        beside = [letter for letter in _around(box, written) if letter.y0 <= y <= letter.y1 and id(letter) in line_of]
        before = max((letter for letter in beside if _middle(letter)[0] < x), key=lambda letter: letter.x1, default=None)
        after = min((letter for letter in beside if _middle(letter)[0] > x), key=lambda letter: letter.x0, default=None)
        line = line_of[id(before or after)] if before or after else None
        if line is not None and id(line) not in ends:
            inked = [letter for letter in line if isinstance(letter, LTChar) and letter.get_text().strip()]
            ends[id(line)] = min(letter.x0 for letter in inked), max(letter.x1 for letter in inked)
        if line is not None and ends[id(line)][0] < x < ends[id(line)][1] and (before is None or after is None or line_of[id(after)] is line):
            lines.setdefault(id(line), (line, []))[1].append(mark)
    for line, marks in lines.values():
        marks.sort(key=lambda mark: -_middle(mark)[0])
        items: list[LTChar | LTAnno] = []
        for item in line:
            while marks and isinstance(item, LTChar) and _middle(item)[0] > _middle(marks[-1])[0]:
                if items and items[-1].get_text().strip():
                    items.append(LTAnno(" "))
                items += [marks.pop(), LTAnno(" ")]
            if not (items and items[-1].get_text() == item.get_text() == " " and isinstance(item, LTAnno)):
                items.append(item)
        line._objs = items
    return {id(item) for line, _ in lines.values() for item in line}


def _layout_items(layout: LTContainer) -> Iterator[LTChar | LTCurve | LTTextLineHorizontal]:
    """The characters, the shapes and the lines of text of a pdfminer layout."""
    stack = [layout]
    while stack:
        for item in stack.pop():
            if isinstance(item, (LTChar, LTCurve)):
                yield item
            elif isinstance(item, LTContainer):
                if isinstance(item, LTTextLineHorizontal):
                    yield item
                stack.append(item)


def _ticked(letter: LTChar) -> str | None:
    """The ticked box a letter is written as; None for one that ticks nothing."""
    text = letter.get_text()
    if text in _DINGBAT_TICKS:
        # (the name of a font can be bytes or a number: test_pdf_fonts.py::TestFontNameWrittenAsAString)
        return _DINGBAT_TICKS[text] if "dingbats" in str(letter.fontname).lower() else None
    return _TYPED_TICKS.get(text)


def _is_level(letter: LTChar) -> bool:
    return abs(letter.matrix[1]) + abs(letter.matrix[2]) < 0.1 * (abs(letter.matrix[0]) + abs(letter.matrix[3]))


def _is_placed(item: LTChar | LTCurve) -> bool:
    return all(abs(value) < 1e9 for value in item.bbox)


def _is_box(shape: LTCurve) -> bool:
    """Whether a shape is a square of the size of a check box, outlined or white: the shade of a cell is none ('25 m', 'x', '22 cm')."""
    if not (shape.stroke or shape.fill and _is_white(shape.non_stroking_color)) or not _is_placed(shape) or len(shape.pts) < 3:
        return False
    if not (_SIDE[0] <= min(shape.width, shape.height) and max(shape.width, shape.height) <= _SIDE[1] and abs(shape.width - shape.height) <= _UNEVEN):
        return False
    if isinstance(shape, LTRect):
        return True
    steps = "".join(str(step[0]) for step in shape.original_path or ())
    if not (shape.fill or "h" in steps or math.dist(shape.pts[0], shape.pts[-1]) <= 1.0):
        return False  # open at a side
    # Of four sides where all are straight: a triangle is no box
    return any(step in "cvy" for step in steps) or len({(round(x), round(y)) for x, y in shape.pts}) >= 4


def _middle(item: LTChar | LTCurve) -> tuple[float, float]:
    return (item.x0 + item.x1) / 2, (item.y0 + item.y1) / 2


def _by_middle(items: list) -> dict[tuple[int, int], list]:
    cells: dict[tuple[int, int], list] = {}
    for item in items:
        cells.setdefault(_cell_of(item), []).append(item)
    return cells


def _cell_of(item: LTChar | LTCurve) -> tuple[int, int]:
    x, y = _middle(item)
    return math.floor(x / _CELL), math.floor(y / _CELL)


def _around(item: LTChar | LTCurve, cells: dict[tuple[int, int], list]) -> Iterator:
    column, row = _cell_of(item)
    for across in (column - 1, column, column + 1):
        for down in (row - 1, row, row + 1):
            yield from cells.get((across, down), ())


def _box_of(mark: LTChar, boxes: dict[tuple[int, int], list]) -> LTCurve | None:
    """The smallest box the middle of the mark lies in, no narrower than the mark by more than a little."""
    found = [box for box in _around(mark, boxes) if _holds(box, mark) and mark.width <= box.width + 2.0]
    return min(found, key=lambda box: box.width, default=None)


def _is_letter_cell(box: LTCurve, boxes: dict[tuple[int, int], list]) -> bool:
    """Whether another box of its size touches it at a side."""
    for other in _around(box, boxes):
        if abs(other.width - box.width) > 1.5 or _is_same_spot(box, other):
            continue
        across, down = max(box.x0, other.x0) - min(box.x1, other.x1), max(box.y0, other.y0) - min(box.y1, other.y1)
        if across <= _TOUCHES and down <= _TOUCHES:
            return True
    return False


def _shares(mark: LTChar, box: LTCurve, other: LTChar) -> bool:
    """Whether another character stands in the box too, or is of one word with the mark."""
    if _holds(box, other):
        return True
    gap = max(mark.x0, other.x0) - min(mark.x1, other.x1)
    return gap < mark.size * _OF_ONE_WORD and mark.y0 <= _middle(other)[1] <= mark.y1


def _holds(box: LTCurve, item: LTChar | LTCurve) -> bool:
    x, y = _middle(item)
    return box.x0 <= x <= box.x1 and box.y0 <= y <= box.y1


def _is_alike(box: LTCurve, other: LTCurve) -> bool:
    """Whether two boxes are drawn alike: a grey square behind a number of a form is no box to tick."""
    return (abs(box.width - other.width) <= 1.0 and abs(box.height - other.height) <= 1.0 and bool(box.stroke) == bool(other.stroke)
            and bool(box.fill) == bool(other.fill) and (not box.fill or box.non_stroking_color == other.non_stroking_color))


def _is_same_spot(box: LTCurve, other: LTCurve) -> bool:
    return all(abs(a - b) <= 1.5 for a, b in zip(box.bbox, other.bbox, strict=True))


def _is_drawn_in(box: LTCurve, shape: LTCurve) -> bool:
    """Whether a shape is a tick or the dot of a radio button in the box: `_mark_checkboxes` reads those."""
    return (_holds(box, shape) and not _is_same_spot(box, shape) and max(shape.width, shape.height) >= box.width * 0.4
            and max(shape.width, shape.height) <= box.width * 1.6 and (isinstance(shape, LTLine) or shape.fill or not _is_box(shape)))
