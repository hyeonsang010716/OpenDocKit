"""The connectors of a slide: which box of a flow chart leads to which.

A connector (p:cxnSp) names the shapes it is glued to by their numbers (a:stCxn, a:endCxn). The boxes alone, read from top to bottom,
say less than the slide and may say something else: a guideline with three sizes in one row and three intervals in the next came
out as three sizes followed by three intervals, with nothing to tell which goes with which. On a slide with a
connector glued at both ends, the end of another that is not glued is read by where it is drawn, when it touches one shape
with words: people glue most of the lines of a chart, and a list with the others left out says they are not there. On other slides
nothing is guessed from lines."""

import math

from lxml import etree

from opendockit.markdown import escape_block_marks


_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
_TRUE = frozenset(("1", "true"))
# The words of a box are cut after this many characters: its whole text stands above, and here they only name it
_LABEL_MAX = 80
# Connections of one slide written at most (the most in 201 real decks: 126)
_CONNECTIONS_MAX = 500
# How far (EMU) from a shape the end of a connector that is not glued may be: 6 pt
_TOUCHES = 6 * 12700
# Shapes of a slide the loose ends are looked for among at most
_SHAPES_MAX = 500
CONNECTIONS_PLACEHOLDER = "[Connections]"


def render_connections(tree: etree._Element, room: int | None = None) -> str:
    """`[Connections]` and a list item for each connector between two shapes with words of the shape tree of a slide, those from one
    shape together: `A → B` along an arrow, `A ↔ B` for one with two heads, `A — B` for a line without one, from the
    shape it starts at. Empty when there is none. At most about `room` characters, when it is given."""
    connectors = [node for node in tree.iter(f"{_P}cxnSp") if not _is_hidden(node, tree)]
    ends = [(_glued(node, "stCxn"), _glued(node, "endCxn")) for node in connectors]
    if not any(None not in pair for pair in ends):
        return ""
    labels = _labels(tree)
    if any(None in pair for pair in ends):
        boxes = _boxes(tree, labels)
        ends = [tuple(number or _touched(node, place, boxes) for place, number in enumerate(pair)) if None in pair else pair
                for node, pair in zip(connectors, ends, strict=True)]
    lines: dict[str, dict[str, None]] = {}  # those from one shape together, each once
    count = length = 0
    for node, (start, end) in zip(connectors, ends, strict=True):
        first, last = labels.get(start), labels.get(end)
        if not first or not last or start == end:
            continue
        head, tail = _has_arrow(node, "headEnd"), _has_arrow(node, "tailEnd")
        if head and not tail:
            first, last = last, first
        # A `>` or `#` in front of an item would be a quote or a heading in it
        line = f"- {escape_block_marks(first)} {'↔' if head and tail else '→' if head or tail else '—'} {last}"
        if line in lines.get(first, ()):
            continue
        count, length = count + 1, length + len(line)
        if count > _CONNECTIONS_MAX or (room is not None and length > room):
            break
        lines.setdefault(first, {})[line] = None
    return "\n".join((CONNECTIONS_PLACEHOLDER, "", *(line for group in lines.values() for line in group))) if lines else ""


def _properties(node: etree._Element) -> etree._Element | None:
    return node.find(f"*/{_P}cNvPr")


def _is_hidden(node: etree._Element, tree: etree._Element) -> bool:
    """Whether the shape, or a group it is in, is hidden in the selection pane."""
    current = node
    while current is not None and current is not tree:
        properties = _properties(current)
        if properties is not None and properties.get("hidden") in _TRUE:
            return True
        current = current.getparent()
    return False


def _glued(connector: etree._Element, end: str) -> str | None:
    """The number of the shape the connector is glued to at this end."""
    connection = connector.find(f"{_P}nvCxnSpPr/{_P}cNvCxnSpPr/{_A}{end}")
    return connection.get("id") if connection is not None else None


def _has_arrow(connector: etree._Element, end: str) -> bool:
    arrow = connector.find(f"{_P}spPr/{_A}ln/{_A}{end}")
    return arrow is not None and arrow.get("type", "none") != "none"


def _labels(tree: etree._Element) -> dict[str, str]:
    """The words of each shape by its number. A number two shapes have names neither: programs that copy shapes leave such
    slides, and the connector would be read into the wrong one."""
    labels: dict[str, str] = {}
    for shape in tree.iter(f"{_P}sp", f"{_P}pic", f"{_P}graphicFrame"):
        properties = _properties(shape)
        number = properties.get("id") if properties is not None else None
        if number is not None:
            labels[number] = "" if number in labels or shape.tag != f"{_P}sp" or _is_hidden(shape, tree) else _label(shape)
    return labels


def _boxes(tree: etree._Element, labels: dict[str, str]) -> list[tuple[str, tuple[int, int, int, int]]]:
    """(number, left, top, right, bottom) of the shapes with words that stand on the slide itself, upright and with a place of
    their own. Those of a group are placed in its own measure."""
    boxes = []
    for shape in tree.iterchildren(f"{_P}sp"):
        properties, frame = _properties(shape), _frame(shape)
        if frame is not None and not frame[4] and properties is not None and labels.get(properties.get("id")):
            left, top, width, height, _ = frame
            boxes.append((properties.get("id"), (left, top, left + width, top + height)))
    return boxes if len(boxes) <= _SHAPES_MAX else []


def _frame(shape: etree._Element) -> tuple[int, int, int, int, int] | None:
    """Left, top, width, height and turn (1/60,000 of a degree) of a shape, None when it does not say."""
    place = shape.find(f"{_P}spPr/{_A}xfrm")
    corner, size = (place.find(f"{_A}off"), place.find(f"{_A}ext")) if place is not None else (None, None)
    if corner is None or size is None:
        return None
    try:
        return int(corner.get("x")), int(corner.get("y")), int(size.get("cx")), int(size.get("cy")), int(place.get("rot", 0))
    except (TypeError, ValueError):
        return None


def _touched(connector: etree._Element, end: int, boxes: list[tuple[str, tuple[int, int, int, int]]]) -> str | None:
    """The number of the one shape the start (`end` 0) or the end (1) of a connector drawn on the slide itself touches."""
    frame = _frame(connector)
    if frame is None or connector.getparent().tag != f"{_P}spTree":
        return None
    left, top, width, height, turn = frame
    place = connector.find(f"{_P}spPr/{_A}xfrm")
    # A connector runs from the upper left corner of its frame to the lower right one, mirrored and then turned about the middle
    across = width / 2 * (1 if end else -1) * (-1 if place.get("flipH") in _TRUE else 1)
    down = height / 2 * (1 if end else -1) * (-1 if place.get("flipV") in _TRUE else 1)
    angle = math.radians(turn % 21_600_000 / 60_000)
    x = left + width / 2 + across * math.cos(angle) - down * math.sin(angle)
    y = top + height / 2 + across * math.sin(angle) + down * math.cos(angle)
    touched = [number for number, (x0, y0, x1, y1) in boxes
               if x0 - _TOUCHES <= x <= x1 + _TOUCHES and y0 - _TOUCHES <= y <= y1 + _TOUCHES]
    return touched[0] if len(touched) == 1 else None


def _label(shape: etree._Element) -> str:
    body = shape.find(f"{_P}txBody")
    if body is None:
        return ""
    words = " ".join("".join(node.text or "" if node.tag == f"{_A}t" else " " for node in paragraph.iter(f"{_A}t", f"{_A}br"))
                     for paragraph in body.iter(f"{_A}p"))
    words = " ".join(words.split())
    if len(words) > _LABEL_MAX:
        words = words[:_LABEL_MAX + 1].rsplit(" ", 1)[0][:_LABEL_MAX].rstrip(" ,;:.") + "…"
    return words
