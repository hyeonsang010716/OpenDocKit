"""The values of a fillable form where the page shows them: what a text or choice field draws is read as text of the page.

The characters of a filled field are not in the page content but in the appearance of its widget (`/AP /N`), which pdfminer
never draws. Listed at the end of their page (`_pdf_forms._form_values`), 96 numbers of a waste-collection schedule stood
as `MARZEC: 7` under a table of 12 months and 8 kinds whose cells were empty.

A field is read in its place only when what it draws is its value, character for character, inside its box, and the page
prints something on its row before it or just above it that says what it is. Any other keeps its line in the list, with the
name of the field: one the page prints nothing for, one without an appearance, one whose fonts do not say what they draw, one
that shows its value another way (`1234.5` as `1,234.50`), one scrolled or clipped, one written across or upside down, one of
a cell for each character (comb), whose letters stand apart, and one that lies on printed text, on another field or across a
rule of a table, where its letters would mix or part. So no value is lost and none is written twice (Pinned by:
test_pdf_form_drawing.py).
"""

import math
import unicodedata

from pdfminer.layout import LTChar, LTContainer, LTCurve, LTImage
from pdfminer.pdfinterp import PDFPageInterpreter
from pdfminer.pdftypes import PDFStream, dict_value, resolve1
from pdfminer.utils import Matrix, apply_matrix_pt, mult_matrix

from opendockit.extractors._pdf_forms import _drawn_value, _is_unseen, _name_of


# Fields of one page that are drawn, the bytes of their appearances as stored, and the characters of one value: a page of a
# real form has up to a few hundred fields of a few hundred bytes each
_MAX_DRAWN_FIELDS = 2_000
_MAX_APPEARANCE_BYTES = 64 * 1024
_MAX_PAGE_APPEARANCE_BYTES = 2 * 1024 * 1024
_MAX_VALUE_CHARS = 4_000
_SLACK = 2.0  # pt a character may stand outside the box of its field
_MIN_HEIGHT = 2.0  # pt, a letter that can be seen: smaller ones are read as hidden text
_ROW = 3.0  # pt, height of a row of the index of what is printed at the left (`_Printed`)
_LABEL_REACH = 1.5  # heights of a letter a label may stand above its value
_CELL = 12.0  # pt, side of a cell of the index of the printed characters (`_Printed`)
_MAX_OVERLAP_WORK = 2_000_000  # printed characters a page may look at in all while finding what lies under its values


def _process_page(self: PDFPageInterpreter, page: object) -> None:
    """pdfminer's `process_page`, with the values of the page's form fields drawn after its content."""
    x0, y0, x1, y1 = page.mediabox
    if page.rotate == 90:
        ctm = (0, -1, 1, 0, -y0, x1)
    elif page.rotate == 180:
        ctm = (-1, 0, 0, -1, x1, y1)
    elif page.rotate == 270:
        ctm = (0, 1, -1, 0, y1, -x0)
    else:
        ctm = (1, 0, 0, 1, -x0, -y0)
    self.device.begin_page(page, ctm)
    self.render_contents(page.resources, page.contents, ctm=ctm)
    page.fields_in_place = _draw_fields(self, page, ctm)
    self.device.end_page(page)


def _draw_fields(interpreter: PDFPageInterpreter, page: object, ctm: Matrix) -> frozenset[int]:
    """Add the characters of the page's fields to its layout; the places in `/Annots` of the fields added."""
    drawn: set[int] = set()
    try:
        annotations = resolve1(page.annots) or []
        fields, room = 0, _MAX_PAGE_APPEARANCE_BYTES
        printed = None  # built on the first value
        for seen, reference in enumerate(annotations):
            if fields >= _MAX_DRAWN_FIELDS or seen >= 10 * _MAX_DRAWN_FIELDS:
                break
            try:
                widget = resolve1(reference)
                if not isinstance(widget, dict) or _name_of(widget.get("Subtype")) != "Widget" or _is_unseen(widget):
                    continue
                value = _drawn_value(widget)
                appearance = _appearance(widget) if value and len(value) <= _MAX_VALUE_CHARS else None
                if appearance is None:
                    continue
                size = len(appearance.get_data())
                fields, room = fields + 1, room - size
                if size > _MAX_APPEARANCE_BYTES or room < 0:
                    continue
                box = _numbers(widget.get("Rect"), 4)
                characters = _characters(interpreter, appearance, box, ctm)
                if (not characters or _solid("".join(c.get_text() for c in characters)) != _solid(value)
                        or not _inside(characters, box, ctm, page)):
                    continue
                printed = printed or _Printed(interpreter.device.cur_item)
                if printed.under_a_picture:
                    break
                if printed.names(characters) and not printed.cuts(characters) and printed.take_from_under(characters):
                    drawn.add(seen)
            except MemoryError:
                raise
            except Exception:  # noqa: BLE001 — a field that cannot be drawn keeps its line in the list
                continue
    except MemoryError:
        raise
    except Exception:  # noqa: BLE001 — as in `_form_values`
        return frozenset(drawn)
    if printed is not None:
        printed.settle()
    return frozenset(drawn)


class _Printed:
    """The characters printed on a page, found by where they stand, and the values that are put among them.

    A form is printed with blanks, and often with a line of `_` or `.`, where a value goes. Left among its letters they cut
    the word (`M arkt Triftern`), so those under a letter of the value are taken away. Printed text under a letter, or another
    value, would be read mixed with it: such a value stays in the list. So does every value on a page that pictures cover
    (`under_a_picture`): a scanned page is told by how little text it has, and its values would make it a page of text whose
    picture is its background."""

    _TO_WRITE_ON = frozenset("_.\u2026\u00b7")

    def __init__(self, page: LTContainer) -> None:
        self._page = page
        self._cells: dict[tuple[int, int], list[LTChar]] = {}
        self._work = _MAX_OVERLAP_WORK
        self._covered: set[int] = set()   # ids of characters the page holds until `settle`
        self._values: list[LTChar] = []
        self._mine: set[int] = set()
        self._rules: dict[int, list[tuple[float, float, float]]] = {}   # column → the upright edges drawn in it: x, low, high
        self._left: dict[int, float] = {}   # row → the left edge of the first letter printed on it
        pictures = 0.0
        containers = [page]
        while containers:
            for item in containers.pop():
                if isinstance(item, LTChar):
                    self._put(item)
                    if not self._is_blank(item) and math.isfinite(item.y0 + item.y1):
                        row = int((item.y0 + item.y1) / 2 // _ROW)
                        self._left[row] = min(item.x0, self._left.get(row, item.x0))
                elif isinstance(item, LTCurve):
                    for x in {item.x0, item.x1}:
                        if math.isfinite(x) and item.height > _MIN_HEIGHT:
                            self._rules.setdefault(int(x // _CELL), []).append((x, item.y0, item.y1))
                elif isinstance(item, LTImage):
                    pictures += item.width * item.height   # (a scan may come in strips)
                elif isinstance(item, LTContainer):
                    containers.append(item)
        self.under_a_picture = pictures >= page.width * page.height / 2

    def _put(self, character: LTChar) -> None:
        x, y = (character.x0 + character.x1) / 2, (character.y0 + character.y1) / 2
        if math.isfinite(x) and math.isfinite(y):
            self._cells.setdefault((int(x // _CELL), int(y // _CELL)), []).append(character)

    def _is_blank(self, character: LTChar) -> bool:
        text = character.get_text()
        return text.isspace() or self._TO_WRITE_ON.issuperset(text)

    def names(self, value: list[LTChar]) -> bool:
        """Whether the page prints text on a row of the value before it, or just above it."""
        letters = [letter for letter in value if not letter.get_text().isspace()]
        left, right = min(letter.x0 for letter in letters), max(letter.x1 for letter in letters)
        low, high = min(letter.y0 for letter in letters), max(letter.y1 for letter in letters)
        if any(self._left.get(row, left) < left for row in range(int(low // _ROW), int(high // _ROW) + 1)):
            return True
        reach = high + _LABEL_REACH * max(letter.height for letter in letters)
        columns = range(int(left // _CELL), int(right // _CELL) + 1)
        rows = range(int(high // _CELL), int(reach // _CELL) + 1)
        for cell in ((column, row) for column in columns for row in rows):
            above = self._cells.get(cell, ())
            self._work -= len(above) + 1
            if self._work <= 0:
                return False
            if any(other.x1 > left and other.x0 < right and high < (other.y0 + other.y1) / 2 <= reach and not self._is_blank(other)
                   and id(other) not in self._mine for other in above):
                return True
        return False

    def cuts(self, value: list[LTChar]) -> bool:
        """Whether an upright rule of the page runs through the value: a table would part its letters among two cells."""
        left, right = min(letter.x0 for letter in value), max(letter.x1 for letter in value)
        for column in range(int(left // _CELL), int(right // _CELL) + 1):
            rules = self._rules.get(column, ())
            self._work -= len(rules) + 1
            if self._work <= 0:
                return True
            for x, low, high in rules:
                if left + 1 < x < right - 1 and any(low < (letter.y0 + letter.y1) / 2 < high for letter in value):
                    return True
        return False

    def take_from_under(self, value: list[LTChar]) -> bool:
        """Put the value on the page and take away the blanks under it; False, and nothing is done, where it would mix."""
        covered = set()
        for letter in value:
            if letter.get_text().isspace():
                continue
            columns = range(int(letter.x0 // _CELL), int(letter.x1 // _CELL) + 1)
            rows = range(int(letter.y0 // _CELL), int(letter.y1 // _CELL) + 1)
            self._work -= len(columns) * len(rows)
            for cell in ((column, row) for column in columns for row in rows) if self._work > 0 else ():
                under = self._cells.get(cell, ())
                self._work -= len(under)
                if self._work <= 0:
                    break
                for other in under:
                    if (letter.x0 < (other.x0 + other.x1) / 2 < letter.x1 and letter.y0 < (other.y0 + other.y1) / 2 < letter.y1
                            and id(other) not in self._covered):
                        if not self._is_blank(other):
                            return False
                        covered.add(id(other))
            if self._work <= 0:  # (the values left stay in the list)
                return False
        self._covered |= covered
        self._values += value
        self._mine |= {id(letter) for letter in value}
        for letter in value:
            self._put(letter)
        return True

    def settle(self) -> None:
        """Write the values into the layout of the page, without the characters they cover."""
        containers = [self._page] if self._covered else []
        while containers:
            container = containers.pop()
            container._objs = [item for item in container._objs if id(item) not in self._covered]
            containers += [item for item in container._objs if isinstance(item, LTContainer)]
        for letter in self._values:
            self._page.add(letter)


def _appearance(widget: dict) -> PDFStream | None:
    states = resolve1(widget.get("AP"))
    normal = resolve1(states.get("N")) if isinstance(states, dict) else None
    return normal if isinstance(normal, PDFStream) else None


def _numbers(value: object, count: int) -> tuple[float, ...]:
    """`count` finite numbers of an array. ValueError when it is none."""
    numbers = tuple(float(resolve1(item)) for item in resolve1(value))
    if len(numbers) != count or not all(map(math.isfinite, numbers)):
        raise ValueError("not an array of numbers")
    return numbers


def _characters(interpreter: PDFPageInterpreter, appearance: PDFStream, box: tuple[float, ...], ctm: Matrix) -> list[LTChar]:
    """The characters the appearance draws, placed as a viewer places it: its `/BBox`, turned by its `/Matrix`, is stretched
    onto the box of the annotation (ISO 32000-1, 12.5.5). Its borders and shades are left out: they are the look of a field,
    and a rule of the page is what a table is found by."""
    bounds = _numbers(appearance.get("BBox"), 4)
    matrix = _numbers(appearance.get("Matrix") or (1, 0, 0, 1, 0, 0), 6)
    corners = [apply_matrix_pt(matrix, (x, y)) for x in bounds[::2] for y in bounds[1::2]]
    left, low = min(x for x, _ in corners), min(y for _, y in corners)
    width, height = max(x for x, _ in corners) - left, max(y for _, y in corners) - low
    if not width or not height:
        return []
    across, up = abs(box[2] - box[0]) / width, abs(box[3] - box[1]) / height
    placed = mult_matrix(matrix, (across, 0, 0, up, min(box[::2]) - left * across, min(box[1::2]) - low * up))

    resources = dict(dict_value(appearance.get("Resources") or {}))
    resources.pop("XObject", None)  # a value is text; what is nested could be drawn any number of times
    device = interpreter.device
    page, depth = device.cur_item, len(device._stack)
    device.begin_figure("Field", bounds, placed)
    figure = device.cur_item
    try:
        interpreter.subinterp().render_contents(resources, [appearance], ctm=mult_matrix(placed, ctm))
    finally:
        device.cur_item = page
        del device._stack[depth:]
    return _drawn(figure)


def _drawn(container: LTContainer) -> list[LTChar]:
    return [item for item in container if isinstance(item, LTChar)]


def _solid(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def _inside(characters: list[LTChar], box: tuple[float, ...], ctm: Matrix, page: object) -> bool:
    """Whether every character that shows runs from left to right on the page as it is shown, is large enough to be read, and
    has its middle in the box of the field and in the part of the page that is shown."""
    crop = page.cropbox or page.mediabox
    area = (max(min(box[::2]), min(crop[::2])), max(min(box[1::2]), min(crop[1::2])),
            min(max(box[::2]), max(crop[::2])), min(max(box[1::2]), max(crop[1::2])))
    corners = [apply_matrix_pt(ctm, area[:2]), apply_matrix_pt(ctm, area[2:])]
    x0, x1 = sorted(x for x, _ in corners)
    y0, y1 = sorted(y for _, y in corners)
    return all(c.matrix[0] > abs(c.matrix[1]) and c.matrix[3] > 0 and c.height >= _MIN_HEIGHT
               and x0 - _SLACK <= (c.x0 + c.x1) / 2 <= x1 + _SLACK and y0 - _SLACK <= (c.y0 + c.y1) / 2 <= y1 + _SLACK
               for c in characters if not c.get_text().isspace())


PDFPageInterpreter.process_page = _process_page
