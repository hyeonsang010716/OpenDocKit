"""The connectors of a slide: which box of a flow chart leads to which.

A connector (p:cxnSp) names the shapes it is glued to by their numbers (a:stCxn, a:endCxn). The boxes alone, read from top to bottom,
say less than the slide and may say something else: a guideline with three sizes in one row and three intervals in the next came
out as three sizes followed by three intervals, with nothing to tell which goes with which. On a slide with a
connector glued at both ends, the end of another that is not glued is read by where it is drawn, when it touches one shape
with words: people glue most of the lines of a chart, and a list with the others left out says they are not there. On other slides
nothing is guessed from lines."""

from collections.abc import Callable
import math
from typing import NamedTuple, TypeAlias

from lxml import etree

from opendockit.markdown import clean_characters, escape_block_marks


_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_TRUE = frozenset(("1", "true"))
_SHAPES = tuple(f"{_P}{name}" for name in ("sp", "pic", "graphicFrame", "grpSp"))
_OWN_PROPERTIES = frozenset(f"{_P}{name}" for name in ("nvSpPr", "nvPicPr", "nvGraphicFramePr", "nvGrpSpPr", "nvCxnSpPr"))
# The ends of a line that point somewhere. A dot (oval) or a diamond marks where it is fastened
_ARROWS = frozenset(("triangle", "stealth", "arrow"))
# The words of a box are cut after this many characters: its whole text stands above, and here they only name it
_LABEL_MAX = 80
# How far (EMU) from a shape the end of a connector that is not glued may be: 6 pt
_TOUCHES = 6 * 12700
# Loose ends are looked for on a slide with at most so many shapes and lines (in 201 real decks: 82 lines)
_SHAPES_MAX, _LINES_MAX = 500, 1000
# A place or a size (EMU) past this is none: the largest slide is 56 inches, 51 million
_FARTHEST = 1 << 40
CONNECTIONS_PLACEHOLDER = "[Connections]"


Frame: TypeAlias = tuple[int, int, int, int, int]   # left, top, width, height, turn


class _Box(NamedTuple):
    number: str | None   # None for a shape that is not read as an end
    left: int
    top: int
    right: int
    bottom: int
    group: bool = False

    def touches(self, x: float, y: float) -> bool:
        return self.left - _TOUCHES <= x <= self.right + _TOUCHES and self.top - _TOUCHES <= y <= self.bottom + _TOUCHES

    def holds(self, x: float, y: float) -> bool:
        """Whether the place is well inside, and not at an edge."""
        return self.left + _TOUCHES < x < self.right - _TOUCHES and self.top + _TOUCHES < y < self.bottom - _TOUCHES

    def area(self) -> int:
        return (self.right - self.left) * (self.bottom - self.top)


def render_connections(tree: etree._Element, words: Callable[[etree._Element], str],
                       inherited: Callable[[etree._Element], Frame | None], room: int | None = None) -> str:
    """`[Connections]` and a list item for each connector between two shapes with words of the shape tree of a slide, those from one
    shape together: `A → B` along an arrow, `A ↔ B` for one with two heads, `A — B` for a line without one, from the
    shape it starts at. Empty when there is none. `words` gives those of a shape as the slide writes them,
    `inherited` the frame a placeholder has from its layout. What passes `room`
    characters is left to the limit of the output, which says so."""
    if room is not None and room < 0:
        return ""
    connectors = [node for node in tree.iter(f"{_P}cxnSp") if _is_drawn(node)]
    ends = [(_glued(node, "stCxn"), _glued(node, "endCxn")) for node in connectors]
    if not any(None not in pair for pair in ends):
        return ""
    labels = _Labels(tree, words)
    if any(None in pair for pair in ends) and len(connectors) <= _LINES_MAX:
        boxes = _boxes(tree, labels, inherited)
        ends = [tuple(number or _touched(node, place, boxes) for place, number in enumerate(pair)) if None in pair else pair
                for node, pair in zip(connectors, ends, strict=True)]
    lines: dict[str, dict[str, None]] = {}  # those from one shape together, each once
    length = 0
    for node, (start, end) in zip(connectors, ends, strict=True):
        if start == end or labels.is_hidden(node):
            continue
        first, last = labels.of(start), labels.of(end)
        if not first or not last:
            continue
        head, tail = _has_arrow(node, "headEnd"), _has_arrow(node, "tailEnd")
        if head and not tail:
            first, last = last, first
        # A `>` or `#` in front of an item would be a quote or a heading in it
        line = f"- {escape_block_marks(first)} {'↔' if head and tail else '→' if head or tail else '—'} {last}"
        if line in lines.get(first, ()):
            continue
        lines.setdefault(first, {})[line] = None
        length += len(line)
        if room is not None and length > room:
            break
    return "\n".join((CONNECTIONS_PLACEHOLDER, *(line for group in lines.values() for line in group))) if lines else ""


def _own_properties(node: etree._Element) -> etree._Element | None:
    """The p:cNvPr of a shape. Its container comes first; it is not looked for among all the shapes of a group."""
    for child in node[:3]:
        if child.tag in _OWN_PROPERTIES:
            return child.find(f"{_P}cNvPr")
    return None


class _Labels:
    """The words that name the shapes of a slide, each read when it is asked for. A number two shapes have names neither: programs
    that copy shapes leave such slides, and the connector would be read into the wrong one."""

    def __init__(self, tree: etree._Element, words: Callable[[etree._Element], str]) -> None:
        self._tree, self._words = tree, words
        self._shapes: dict[str, etree._Element | None] = {}
        self._labels: dict[str, str] = {}
        self._hidden: dict[etree._Element, bool] = {}   # of the groups
        for shape in tree.iter(*_SHAPES):
            number = self.number(shape)
            if number is not None:
                self._shapes[number] = None if number in self._shapes else shape

    @staticmethod
    def number(shape: etree._Element) -> str | None:
        properties = _own_properties(shape)
        return properties.get("id") if properties is not None else None

    def is_hidden(self, node: etree._Element) -> bool:
        """Whether the shape, or a group it is in, is hidden in the selection pane."""
        above, found = [], False
        current = node
        while current is not None and current is not self._tree and current not in self._hidden:
            above.append(current)
            current = current.getparent()
        found = self._hidden.get(current, False)
        for current in reversed(above):
            properties = _own_properties(current)
            found = found or (properties is not None and properties.get("hidden") in _TRUE)
            self._hidden[current] = found
        return found

    def of(self, number: str | None) -> str:
        shape = self._shapes.get(number) if number is not None else None
        if shape is None or shape.tag != f"{_P}sp":
            return ""
        if number not in self._labels:
            self._labels[number] = "" if self.is_hidden(shape) else _shortened(self._words(shape))
        return self._labels[number]


def _shortened(words: str) -> str:
    words = " ".join(clean_characters(words).split())
    if len(words) <= _LABEL_MAX:
        return words
    cut = words[:_LABEL_MAX + 1].rsplit(" ", 1)[0][:_LABEL_MAX]
    for mark in ("~~", "$"):   # not half of a struck text or of an equation. A sign without its other half is a price
        if cut.count(mark) % 2 and words.count(mark) % 2 == 0:
            cut = cut[:cut.rindex(mark)] or cut
    return cut.rstrip(" ,;:.") + "…"


def _is_drawn(connector: etree._Element) -> bool:
    return connector.find(f"{_P}spPr/{_A}ln/{_A}noFill") is None


def _glued(connector: etree._Element, end: str) -> str | None:
    """The number of the shape the connector is glued to at this end."""
    connection = connector.find(f"{_P}nvCxnSpPr/{_P}cNvCxnSpPr/{_A}{end}")
    return connection.get("id") if connection is not None else None


def _has_arrow(connector: etree._Element, end: str) -> bool:
    arrow = connector.find(f"{_P}spPr/{_A}ln/{_A}{end}")
    return arrow is not None and arrow.get("type") in _ARROWS


def _boxes(tree: etree._Element, labels: _Labels, inherited: Callable[[etree._Element], Frame | None]) -> list[_Box]:
    """The shapes that stand on the slide itself with a place of their own. An end is read as one that is upright and has words; a
    group (its shapes are placed in its own measure), a picture, a table and a turned shape are kept to say that it may be theirs."""
    shapes = list(tree.iterchildren(*_SHAPES))
    if len(shapes) > _SHAPES_MAX:
        return []
    boxes = []
    for shape in shapes:
        if labels.is_hidden(shape):
            continue
        frame = _frame(shape) or inherited(shape)
        if frame is None:
            if labels.of(labels.number(shape)):   # it may stand anywhere, on any other
                boxes.append(_Box(None, -_FARTHEST, -_FARTHEST, _FARTHEST, _FARTHEST, group=True))
            continue
        left, top, width, height, turn = frame
        number = labels.number(shape) if not turn else None
        boxes.append(_Box(number if labels.of(number) else None, left, top, left + width, top + height, group=shape.tag == f"{_P}grpSp"))
    return boxes


def _place(shape: etree._Element) -> etree._Element | None:
    if shape.tag == f"{_P}graphicFrame":
        return shape.find(f"{_P}xfrm")
    return shape.find(f"{_P}{'grpSpPr' if shape.tag == f'{_P}grpSp' else 'spPr'}/{_A}xfrm")


def _frame(shape: etree._Element) -> Frame | None:
    """Left, top, width, height and turn (1/60,000 of a degree) of a shape, None when it does not say."""
    place = _place(shape)
    corner, size = (place.find(f"{_A}off"), place.find(f"{_A}ext")) if place is not None else (None, None)
    if corner is None or size is None:
        return None
    try:
        frame = (int(corner.get("x")), int(corner.get("y")), int(size.get("cx")), int(size.get("cy")), int(place.get("rot", 0)))
    except (TypeError, ValueError):
        return None
    return frame if max(map(abs, frame)) < _FARTHEST else None


def _touched(connector: etree._Element, end: int, boxes: list[_Box]) -> str | None:
    """The number of the one shape the start (`end` 0) or the end (1) of a connector drawn on the slide itself touches. None as well
    when it touches a smaller one that is not read as an end, or ends well inside the shape where a group reaches or a text without
    a place of its own may stand: a line to a group on a panel goes to the group, not to the panel."""
    frame = _frame(connector)
    if frame is None or connector.getparent().tag != f"{_P}spTree":
        return None
    left, top, width, height, turn = frame
    place = _place(connector)
    # A connector runs from the upper left corner of its frame to the lower right one, mirrored and then turned about the middle
    across = width / 2 * (1 if end else -1) * (-1 if place.get("flipH") in _TRUE else 1)
    down = height / 2 * (1 if end else -1) * (-1 if place.get("flipV") in _TRUE else 1)
    angle = math.radians(turn % 21_600_000 / 60_000)
    x = left + width / 2 + across * math.cos(angle) - down * math.sin(angle)
    y = top + height / 2 + across * math.sin(angle) + down * math.cos(angle)
    touched = [box for box in boxes if box.touches(x, y)]
    named = [box for box in touched if box.number is not None]
    if len(named) != 1 or any(box.area() < named[0].area() or box.group and named[0].holds(x, y)
                              for box in touched if box.number is None):
        return None
    return named[0].number
