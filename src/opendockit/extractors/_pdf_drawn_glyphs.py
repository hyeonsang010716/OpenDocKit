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
from pdfminer.layout import LTChar
from pdfminer.pdffont import PDFFont
from pdfminer.pdfinterp import LITERAL_FORM, PDFPageInterpreter, PDFTextState
from pdfminer.pdftypes import PDFStream, list_value, resolve1


_GLYPH = "_opendockit_drawn_glyph"  # on a form: what `_glyph` found, read once
_NAME = re.compile(r"(?:(F\d+)-)?(.+)-([A-Za-z][A-Za-z0-9]*)")  # the font in the resources, the name of the font, that of the glyph
_NUMBERED = re.compile(r"uni0000[0-9a-fA-F]{4}")  # the number of a glyph without a name (`_pdf_pdfminer._characters_of_its_codes`)
_NUMBER = rb"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
_OUTLINE = re.compile(rb"\s*(?:(?:(?:" + _NUMBER + rb"\s+)+[mlcvy]|h|f)\s*)+")  # an outline that is filled, and nothing else
_POINTS = re.compile(rb"((?:" + _NUMBER + rb"\s+)+)[mlcvy]")
_LONGEST = 20_000  # bytes of an outline: those of DejaVu have some hundreds
_MINUS_HEIGHTS = (260, 450)  # where the bar of a minus sign lies, in thousandths of the size: the en dash of Times is at 230
_MINUS_LEAST = 5  # how many times as long as thick it is
_STRING_LONGEST = 200  # characters of a string gone back over
_SCRIPT_REACH = 0.8  # how far from the line a character of the same string may stand, in sizes: 10 to the power of −3
_HOLE = 2.0  # the room between two characters of a string, in sizes: that of the pictures still to come


class _DrawnGlyph(PDFFont):
    """The font of one character, with the lines of the font it is written among."""

    def __init__(self, name: str, character: str, advance: float, descent: float) -> None:
        super().__init__({"FontName": name, "Descent": descent, "FontBBox": [0, descent, 1000, 1000 + descent]}, {0: advance})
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
    beside, font_name, character, advance, bottom = glyph
    font = interpreter.fontmap.get(beside) or next(  # matplotlib before 3.4 does not name the font in the resources
        (one for one in interpreter.fontmap.values() if str(one.fontname).rpartition("+")[2] == font_name), None)
    state = PDFTextState()
    descent = font.get_descent() * 1000 if font is not None else bottom
    state.font = _DrawnGlyph(font.fontname if font is not None else font_name, character, advance, descent)
    state.fontsize = 1000 * scale
    state.matrix = (1 / scale, 0, 0, 1 / scale, 0, 0)
    return state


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
    it, one right after the other."""
    glyph = drawn[-1]
    a, b, _, _, x, y = glyph.matrix
    along = math.hypot(a, b)
    size = glyph.adv * along if not glyph.size else glyph.size
    place = len(drawn) - 1
    behind = None  # where the character passed last starts, from the start of the glyph
    while along and place and len(drawn) - place <= _STRING_LONGEST:
        other = drawn[place - 1]
        if not isinstance(other, LTChar):
            break
        dx, dy = other.matrix[4] - x, other.matrix[5] - y
        start, off = (dx * a + dy * b) / along, (dy * a - dx * b) / along
        end = start + other.adv * math.hypot(other.matrix[0], other.matrix[1])
        if start <= 0 or abs(off) > _SCRIPT_REACH * size or (behind is not None and abs(behind - end) > _HOLE * size):
            break
        behind = start
        place -= 1
    return place


def _glyph(name: str, form: PDFStream) -> tuple[str | None, str, str, float, float] | None:
    """The font a glyph is written among, the name of its own, its character, its advance and the bottom of its font, in
    thousandths of the size; None for a form that is no glyph."""
    named = _NAME.fullmatch(name)
    if named is None or form.get("Subtype") is not LITERAL_FORM or resolve1(form.get("Resources")) or "Matrix" in form:
        return None
    box = [float(value) for value in list_value(form.get("BBox"))]
    if len(box) != 4 or not box[1] < 0 < box[3] or not 500 <= box[3] - box[1] <= 5000:
        return None  # the box is that of the font, in thousandths of its size
    outline = form.get_data()
    if len(outline) > _LONGEST or _OUTLINE.fullmatch(outline) is None:
        return None
    points = [[float(value) for value in found.split()] for found in _POINTS.findall(outline)]
    across = [value for numbers in points for value in numbers[::2]]
    up = [value for numbers in points for value in numbers[1::2]]
    if not across or not up:
        return None
    character = "\u2212" if _NUMBERED.fullmatch(named[3]) and _is_a_minus(points, across, up) else _character(named[3])
    if character is None:
        return None
    # A glyph has as much room before it as behind it, near enough: exactly so for the minus sign
    return named[1], named[2], character, max(min(across) + max(across), max(across) - min(across)), box[1]


def _character(glyph_name: str) -> str | None:
    """The character past U+00FF a glyph is named after: matplotlib writes the others as text."""
    try:
        character = name2unicode(glyph_name)
    except (KeyError, ValueError):
        return None
    visible = len(character) == 1 and character > "\xff" and character != "\ufffd" and unicodedata.category(character)[0] in "LNPS"
    return character if visible else None


def _is_a_minus(points: list[list[float]], across: list[float], up: list[float]) -> bool:
    """Whether an outline is one flat bar at the height of the minus sign."""
    long, thick = max(across) - min(across), max(up) - min(up)
    flat = 4 <= len(points) <= 5 and all(len(point) == 2 for point in points) and len(set(across)) == len(set(up)) == 2
    return flat and long >= _MINUS_LEAST * thick and _MINUS_HEIGHTS[0] <= (min(up) + max(up)) / 2 <= _MINUS_HEIGHTS[1]
