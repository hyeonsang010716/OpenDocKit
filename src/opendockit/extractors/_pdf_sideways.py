"""Pages whose text is set on its side (a wide table laid across an upright page): the text is turned upright, between the lines
that stand upright over and under it, and the page is read as any other. So is a page whose text stands on its head.
"""

from math import inf

from pdfminer.layout import LTChar, LTContainer, LTPage
from pdfplumber.page import DerivedPage, Page

from opendockit._compat import sum
from opendockit.extractors._pdf_artifacts import _is_sideways
from opendockit.extractors._pdf_pdfminer import _DRAWN_AS
from opendockit.extractors._pdf_pieces import _page_text_lines
from opendockit.extractors._pdf_vertical import _box, _placed


# A page is turned when this share of its visible characters, and this many, lie on one side
_SIDEWAYS_SHARE, _SIDEWAYS_LEAST = 0.5, 40
# Characters set otherwise between the first and the last of those (the names of columns that stand on end in the table) are
# turned with them where they are no more than this share of them. More of them are a page of upright text with a text up its margin
_OTHERS_SHARE = 0.1
# ... and when that text reaches this far down the page (share of its height) and is this many lines: the names of columns that
# stand on end over an upright table reach less far, and a stamp up the margin or the caption of a picture is a line or two
_REACH_LEAST, _LINES_LEAST = 0.2, 3
# A shape is of the table when its middle is no further than this (pt) past the text and the rules that run along it
_SHAPE_REACH = 3.0

# A page stands on its head when this many of its visible characters do, and all but this share of them
_ON_THE_HEAD_LEAST, _ON_THE_HEAD_BY_PICTURES, _ON_THE_FEET_SHARE = 10, 40, 0.1
# ... each turned by half a circle but for this slope
_UPRIGHT_TILT = 0.02

_Box = tuple[float, float, float, float]


def _side_of_the_text(chars: list[dict]) -> int:
    """1 when the text of a page is read from the foot of the page up, -1 when it is read down, 0 when the page is upright."""
    sideways = [char for char in chars if _is_sideways(char)]
    # (nearly every page ends here)
    if len(sideways) < _SIDEWAYS_LEAST:
        return 0
    seen = sum(1 for char in chars if char["text"].strip())
    up = sum(1 for char in sideways if char["text"].strip() and char["matrix"][1] > 0)
    down = sum(1 for char in sideways if char["text"].strip()) - up
    if max(up, down) < max(_SIDEWAYS_LEAST, _SIDEWAYS_SHARE * seen):
        return 0
    return 1 if up > down else -1


class _SidewaysPage(DerivedPage):
    """A page with its sideways text turned upright. What stands over that text and under it is upright already and keeps its
    place: a running title stays where it is on every page, and is known by that. The text between begins where it began,
    and what is under it moves down only where the turned text is longer than the space it had
    (Pinned by: test_pdf_sideways_pages.py)."""

    def __init__(self, page: Page, side: int, top: float, bottom: float) -> None:
        super().__init__(page)
        self.side, self.as_drawn = side, page
        shapes = {kind: page.objects.get(kind, []) for kind in ("rect", "line", "curve", "image")}
        self.first, self.last = top - _SHAPE_REACH, bottom + _SHAPE_REACH
        # What lies on the other side (a stamp down the margin) would be turned upside down: it is left out of the page, as it was
        self.other_side = [char for char in page.chars if _is_sideways(char) and char["matrix"][1] * side < 0]
        apart = set(map(id, self.other_side))
        chars = [char for char in page.chars if id(char) not in apart]
        inside = [_box(char) for char in chars if self._is_inside(_box(char))]
        inside += [_box(shape) for kind in ("rect", "line") for shape in shapes[kind] if self._is_inside(_box(shape))]
        self.height_before = float(page.height)
        self._measure(inside, top, bottom)
        # Says to `_text_view` and `_clip_tables` that the boxes the document states are not those of this page
        self.rotation = 90
        self.root_page = self
        self.initial_doctop = 0.0
        self._objects = {kind: [self._turned_shape(shape) for shape in found] for kind, found in shapes.items()}
        turned = [self._turned_char(char) for char in _as_drawn(page, [char for char in chars if self._is_inside(_box(char))])]
        beside = [self._moved_char(char) for char in chars if not self._is_inside(_box(char))]
        self._objects["char"] = [*turned, *beside]
        self._layout = LTPage(page.page_number, self.bbox)
        self._layout.extend(_layout_char(char) for char in self._objects["char"])
        self._layout.analyze(page.pdf.laparams)
        self._objects["textlinehorizontal"] = [self.process_object(line) for line in _page_text_lines(self._layout)]

    def _measure(self, inside: list[_Box], top: float, bottom: float) -> None:
        """Where the turned text stands on this page, and how large the page is."""
        width = float(self.as_drawn.width)
        # From the text and its rules, not from every shape: a panel behind the whole page reaches past the upright lines too
        self.left, self.right = max(0.0, min(box[0] for box in inside)), min(width, max(box[2] for box in inside))
        self.head = max(0.0, top)
        self.down = max(0.0, self.head + (self.right - self.left) - bottom)  # how far what is under the text moves
        self.bbox = self.mediabox = self.cropbox = (0.0, 0.0, max(width, self.height_before), self.height_before + self.down)

    @property
    def layout(self) -> LTPage:
        """The layout of the page as it is read, made of its characters as pdfminer makes one of a page."""
        return self._layout

    def _is_inside(self, box: _Box) -> bool:
        return self.first < (box[1] + box[3]) / 2 < self.last

    def _point(self, x: float, y: float) -> tuple[float, float]:
        """Where a point of the sideways text is on this page (from the left, from the top)."""
        if self.side > 0:
            return self.height_before - y, self.head + x - self.left
        return y, self.head + self.right - x

    def turned(self, box: _Box) -> _Box:
        """(x0, top, x1, bottom) on this page of such a box of the page as it was."""
        x0, top, x1, bottom = box
        if not self._is_inside(box):
            down = self.down if (top + bottom) / 2 > self.head else 0.0
            return x0, top + down, x1, bottom + down
        (a, b), (c, d) = self._point(x0, top), self._point(x1, bottom)
        return min(a, c), min(b, d), max(a, c), max(b, d)

    def _at(self, shape: dict, box: _Box) -> dict:
        placed = _placed(shape, box)
        return {**placed, "y0": self.height - placed["bottom"], "y1": self.height - placed["top"]}

    def _turned_shape(self, shape: dict) -> dict:
        turned = self._at(shape, self.turned(_box(shape)))
        if "pts" in shape:
            if self._is_inside(_box(shape)):
                turned["pts"] = [self._point(x, y) for x, y in shape["pts"]]
            else:
                turned["pts"] = [(x, y + turned["top"] - shape["top"]) for x, y in shape["pts"]]
        return turned

    def _turned_char(self, char: dict) -> dict:
        turned = self._at(char, self.turned(_box(char)))
        matrix = self._turned_matrix(char)
        upright = matrix[0] * matrix[3] > 0 and matrix[1] * matrix[2] <= 0
        return {**turned, "matrix": matrix, "upright": upright, "size": turned["height"]}

    def _turned_matrix(self, char: dict) -> tuple[float, ...]:
        a, b, c, d, e, f = char["matrix"]
        x, y = self._point(e, self.height_before - f)
        return (b, -a, d, -c, x, self.height - y) if self.side > 0 else (-b, a, -d, c, x, self.height - y)

    def _moved_char(self, char: dict) -> dict:
        moved = self._at(char, self.turned(_box(char)))
        return {**moved, "matrix": (*char["matrix"][:5], char["matrix"][5] + moved["y0"] - char["y0"])}


class _PageOnItsHead(_SidewaysPage):
    """A page turned by half a circle, with all that is drawn on it: its first line is the last one of the page as it was, and
    begins at its right end (Pinned by: test_pdf_sideways_pages.py::TestPageOnItsHead)."""

    on_its_head = True

    def __init__(self, page: Page) -> None:
        super().__init__(page, 0, -inf, inf)

    def _measure(self, inside: list[_Box], top: float, bottom: float) -> None:
        self.head, self.down = -inf, 0.0
        self.bbox = self.mediabox = self.cropbox = (0.0, 0.0, float(self.as_drawn.width), self.height_before)

    def _is_inside(self, box: _Box) -> bool:
        return True

    def _point(self, x: float, y: float) -> tuple[float, float]:
        return float(self.as_drawn.width) - x, self.height_before - y

    def _turned_matrix(self, char: dict) -> tuple[float, ...]:
        a, b, c, d, e, f = char["matrix"]
        x, y = self._point(e, self.height_before - f)
        return -a, -b, -c, -d, x, self.height - y


def _as_drawn(page: Page, chars: list[dict]) -> list[dict]:
    """The characters in the order they were drawn, as those of an upright page are: they come in the order of a layout made of
    the page as it was, where each was a line of its own, from the top of the page down, so a line that is read upwards came last
    letter first. Put in lines by their place instead, two cells near each other were one piece of text: a writer draws cell by
    cell, and a letter that was not drawn after another is no neighbour of it (Pinned by: test_pdf_sideways_pages.py::
    TestSidewaysPages::test_cells_near_each_other_stay_apart)."""
    order: dict[tuple, int] = {}
    containers = [page.root_page.layout]
    while containers:
        for item in containers.pop():
            if isinstance(item, LTChar):
                if (drawn := item.__dict__.get(_DRAWN_AS)) is not None:
                    order.setdefault(item.matrix, drawn)
            elif isinstance(item, LTContainer):
                containers.append(item)
    return sorted(chars, key=lambda char: order.get(char["matrix"], inf))


def _layout_char(char: dict) -> LTChar:
    """The character for pdfminer, which makes one from a font alone."""
    made = LTChar.__new__(LTChar)
    made._text = char["text"]
    made.matrix, made.fontname, made.adv = char["matrix"], char["fontname"], char["adv"]
    made.upright, made.size = char["upright"], char["size"]
    made.ncs = made.graphicstate = None
    made.set_bbox((char["x0"], char["y0"], char["x1"], char["y1"]))
    return made


def _with_its_text_upright(page: Page) -> Page:
    """The page with its text turned upright when most of it lies on its side, otherwise the page itself. Deliberate: only where
    no more than a few characters stand upright beside that text: an identifier up the margin of a page is no page on its
    side, however little else the page holds."""
    chars = page.chars
    side = _side_of_the_text(chars)
    if not side:
        return _PageOnItsHead(page) if _stands_on_its_head(page) else page
    own = [char for char in chars if char["text"].strip() and _is_sideways(char) and char["matrix"][1] * side > 0]
    top, bottom = min(char["top"] for char in own), max(char["bottom"] for char in own)
    if bottom - top < _REACH_LEAST * float(page.height) or _count_of_lines(own) < _LINES_LEAST:
        return page
    others = [char for char in chars if char["text"].strip() and not _is_sideways(char)]
    if sum(top < (char["top"] + char["bottom"]) / 2 < bottom for char in others) > _OTHERS_SHARE * len(own):
        return page
    return _SidewaysPage(page, side, *_with_its_rules(page, others, top, bottom))


def _stands_on_its_head(page: Page) -> bool:
    """Whether a reader has to turn the page by half a circle to read it. A few characters may stand on their feet (the number
    of the page, put on it later), and any number on their side: those lie on a side either way. A leaf to be folded, one half
    of it on its head, is left as it is: turned over, the other half would be. So is a page of pictures with a few words on their
    head: the pictures would come in the order from its foot up."""
    chars = page.chars
    if not any(char["matrix"][0] < 0 for char in chars):
        return False  # (nearly every page ends here)
    seen = [char for char in chars if char["text"].strip() and not _is_sideways(char)]
    over = sum(map(_is_on_its_head, seen))
    return over >= (_ON_THE_HEAD_BY_PICTURES if page.images else _ON_THE_HEAD_LEAST) and len(seen) - over <= _ON_THE_FEET_SHARE * len(seen)


def _is_on_its_head(char: dict) -> bool:
    """A character drawn at a negative size through a matrix that turns it over stands on its feet: it advances to the left of
    its own line, which is the right of the page (`adv`)."""
    a, b, _, d = char["matrix"][:4]
    return a < 0 and d < 0 and abs(b) < -a * _UPRIGHT_TILT and char["adv"] > 0


def _count_of_lines(chars: list[dict]) -> int:
    """How many lines characters on their side are: how many bases lie further apart than most of the size of the letters."""
    count, last = 0, 0.0
    for char in sorted(chars, key=lambda char: char["matrix"][4]):
        if not count or char["matrix"][4] - last > 0.7 * (char["x1"] - char["x0"]):
            count, last = count + 1, char["matrix"][4]
    return count


def _with_its_rules(page: Page, others: list[dict], top: float, bottom: float) -> tuple[float, float]:
    """From where to where down the page the sideways text and the rules that run along it reach: the last column of a table
    is wider than its text. A shape that reaches as far as upright text over it or under it is the frame of the page."""
    over = max((char["bottom"] for char in others if (char["top"] + char["bottom"]) / 2 <= top), default=0.0)
    under = min((char["top"] for char in others if (char["top"] + char["bottom"]) / 2 >= bottom), default=float(page.height))
    along = [shape for kind in ("rect", "line") for shape in page.objects.get(kind, ())
             if shape["top"] < bottom and shape["bottom"] > top and over <= shape["top"] and shape["bottom"] <= under]
    return min([top, *(shape["top"] for shape in along)]), max([bottom, *(shape["bottom"] for shape in along)])
