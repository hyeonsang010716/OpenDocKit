"""Characters a figure draws as small pictures: matplotlib before 3.11 writes the text of a figure in fonts of one byte
(its fonts 'of type 3', the default), and each character past U+00FF as a form of its own, with the outline of the glyph.

The minus sign of the numbers on an axis is such a character: '−1.5' was read as '1.5', without a warning. So were Greek
letters, arrows and '≤'. The form is named after its font and its glyph (`/F1-DejaVuSans-minus`), and stands where the
character does. It is handed to the device as a string of that one character, so all that is asked of text (its clip, its
place on the line, its copies) is asked of it (Pinned by: test_pdf_drawn_glyphs.py)."""

import math
import re
import unicodedata

from pdfminer.encodingdb import name2unicode
from pdfminer.layout import LTChar, LTFigure
from pdfminer.pdffont import PDFFont
from pdfminer.pdfinterp import LITERAL_FORM, PDFPageInterpreter, PDFTextState
from pdfminer.pdftypes import PDFStream, list_value, resolve1
from pdfminer.utils import MATRIX_IDENTITY, apply_matrix_pt, mult_matrix


_GLYPH = "_opendockit_drawn_glyph"  # on a form: what `_glyph` found, read once
_NAME = re.compile(r"(?:(F\d+)-)?(.+)-([A-Za-z][A-Za-z0-9]*)")  # the font in the resources, the name of the font, that of the glyph
_NUMBERED = re.compile(r"uni0000[0-9a-fA-F]{4}")  # the number of a glyph without a name (`_pdf_pdfminer._characters_of_its_codes`)
# Names that say one character and are given to another: this one is past U+00FF, or matplotlib had written it as text
_GREEK = {"mu": "\u03bc", "Delta": "\u0394", "Omega": "\u03a9"}
_POINTS = {b"m": 1, b"l": 1, b"c": 3, b"v": 2, b"y": 2}  # the operators of an outline, with the points each takes
_LONGEST = 20_000  # bytes of an outline: those of DejaVu have some hundreds
_FARTHEST = 10_000  # how far from the origin a point may lie, in thousandths of the size
_MINUS_HEIGHTS = (260, 450)  # where the bar of a minus sign lies, in thousandths of the size: the en dash of Times is at 230
_MINUS_LEAST = 4  # how many times as long as thick it is: that of Lato Bold 4.8
_MINUS_LONGEST = 650  # an em dash is longer
_STRING_LONGEST = 200  # characters of a string gone back over
_SCRIPT_REACH = 0.8  # how far from the line a character of the same string may stand, in sizes: 10 to the power of −3
_HOLE = 2.0  # the room between two characters of a string, in sizes: that of the pictures still to come

_Point = tuple[float, float]


class _DrawnGlyph(PDFFont):
    """The font of one character, with the lines of the font it is written among."""

    def __init__(self, beside: PDFFont, character: str, advance: float) -> None:
        descent = beside.get_descent() * 1000
        super().__init__({"FontName": beside.fontname, "Descent": descent, "FontBBox": [0, descent, 1000, 1000 + descent]},
                         {0: advance})
        self.character = character

    def to_unichr(self, cid: int) -> str:
        return self.character


def drawn_glyph(interpreter: PDFPageInterpreter, name: str, form: PDFStream) -> PDFTextState | None:
    """The state of the text the character a form is the picture of is written in, None for any other form."""
    glyph = form.__dict__.get(_GLYPH)
    if glyph is None:
        glyph = form.__dict__[_GLYPH] = _glyph(name, form) or False
    scale = math.hypot(interpreter.ctm[2], interpreter.ctm[3])
    if not glyph or not 0 < scale < math.inf:
        return None
    font = _font_beside(interpreter, name)
    if font is None:
        return None  # a drawing of another program that is named like a glyph ('icon-heart')
    state = PDFTextState()
    state.font = _DrawnGlyph(font, *glyph)
    state.fontsize = 1000 * scale
    state.matrix = (1 / scale, 0, 0, 1 / scale, 0, 0)
    return state


def _font_beside(interpreter: PDFPageInterpreter, name: str) -> PDFFont | None:
    """The font of the text a glyph is written among: matplotlib before 3.4 does not say its name in the resources."""
    named = _NAME.fullmatch(name)
    if named is None:
        return None
    return interpreter.fontmap.get(named[1]) or next(
        (font for font in interpreter.fontmap.values() if str(font.fontname).rpartition("+")[2] == named[2]), None)


def draw_glyph(interpreter: PDFPageInterpreter, state: PDFTextState) -> None:
    """Writes the character, and puts it where it stands among those of its string: matplotlib draws the pictures of a
    string after all its text, and '−1.5' was read '1.5−'."""
    graphics = interpreter.graphicstate
    drawn = getattr(getattr(interpreter.device, "cur_item", None), "_objs", None)
    before = len(drawn) if isinstance(drawn, list) else 0
    interpreter.device.render_string(state, [b"\0"], graphics.ncs, graphics.copy())
    if isinstance(drawn, list) and len(drawn) == before + 1 and isinstance(drawn[-1], LTChar):
        place = _place_in_its_string(drawn)
        drawn.insert(place, drawn.pop())


def _place_in_its_string(drawn: list) -> int:
    """The index the last of the drawn characters belongs at: before those of its line drawn before it that start behind
    it, one right after the other. The picture of a glyph that was not read is passed over."""
    glyph = drawn[-1]
    a, b, _, _, x, y = glyph.matrix
    along = math.hypot(a, b)
    place = len(drawn) - 1
    behind = None  # where the character passed last starts, from the start of the glyph
    for index in range(len(drawn) - 2, max(-1, len(drawn) - 2 - _STRING_LONGEST), -1):
        other = drawn[index]
        if isinstance(other, LTFigure) and _NAME.fullmatch(str(other.name)):
            continue
        if not isinstance(other, LTChar) or not along:
            break
        dx, dy = other.matrix[4] - x, other.matrix[5] - y
        start, off = (dx * a + dy * b) / along, (dy * a - dx * b) / along
        end = start + other.adv * math.hypot(other.matrix[0], other.matrix[1])
        if start <= 0 or abs(off) > _SCRIPT_REACH * glyph.size or (behind is not None and abs(behind - end) > _HOLE * glyph.size):
            break
        behind = start
        place = index
    return place


def _glyph(name: str, form: PDFStream) -> tuple[str, float] | None:
    """The character a form is the picture of and its advance in thousandths of the size; None for a form that is no glyph."""
    named = _NAME.fullmatch(name)
    if named is None or form.get("Subtype") is not LITERAL_FORM or resolve1(form.get("Resources")) or "Matrix" in form:
        return None
    box = [float(value) for value in list_value(form.get("BBox"))]
    if len(box) != 4 or not box[1] < 0 < box[3] or not 500 <= box[3] - box[1] <= 5000:
        return None  # the box is that of the font, in thousandths of its size
    data = form.get_data()
    points = _outline(data) if len(data) <= _LONGEST else None
    if not points:
        return None
    character = "\u2212" if _NUMBERED.fullmatch(named[3]) and _is_a_minus(points) else _character(named[3])
    if character is None:
        return None
    # A glyph has as much room before it as behind it, near enough: exactly so for the minus sign
    left, right = min(x for x, _ in points), max(x for x, _ in points)
    return character, max(left + right, right - left)


def _outline(data: bytes) -> list[_Point] | None:
    """The points of an outline that is filled, None for a drawing that holds anything else. matplotlib before 3.4 moves the
    parts of a letter with an accent to their place (`q 1 0 0 1 0 0 cm`)."""
    points: list[_Point] = []
    numbers: list[float] = []
    at, held = MATRIX_IDENTITY, []
    for token in data.split():
        taken = _POINTS.get(token)
        if taken is not None and len(numbers) == 2 * taken:
            points += [apply_matrix_pt(at, (numbers[i], numbers[i + 1])) for i in range(0, 2 * taken, 2)]
        elif token == b"cm" and len(numbers) == 6:
            at = mult_matrix(tuple(numbers), at)
        elif token == b"q" and not numbers:
            held.append(at)
        elif token == b"Q" and held and not numbers:
            at = held.pop()
        elif token not in (b"h", b"f") or numbers:
            try:
                numbers.append(float(token))
            except ValueError:
                return None
            continue
        numbers = []
    return points if not numbers and all(max(abs(x), abs(y)) <= _FARTHEST for x, y in points) else None


def _character(glyph_name: str) -> str | None:
    """The character past U+00FF a glyph is named after: matplotlib writes the others as text."""
    if glyph_name in _GREEK:
        return _GREEK[glyph_name]
    try:
        character = name2unicode(glyph_name)
    except (KeyError, ValueError):
        return None
    visible = len(character) == 1 and character > "\xff" and character != "\ufffd" and unicodedata.category(character)[0] in "LNPS"
    return character if visible else None


def _is_a_minus(points: list[_Point]) -> bool:
    """Whether an outline is one flat bar as long and as high as a minus sign."""
    across, up = {x for x, _ in points}, {y for _, y in points}
    long, thick = max(across) - min(across), max(up) - min(up)
    flat = len(points) <= 5 and len(across) == len(up) == 2
    return flat and _MINUS_LEAST * thick <= long <= _MINUS_LONGEST and _MINUS_HEIGHTS[0] <= (min(up) + max(up)) / 2 <= _MINUS_HEIGHTS[1]
