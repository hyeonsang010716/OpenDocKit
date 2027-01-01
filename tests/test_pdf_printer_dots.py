"""Papers made by dvips and Distiller: Type 3 fonts whose glyphs are pictures counted in the dots of a printer."""

import io

import pdfplumber
import pytest

from opendockit import ConvertOptions, convert
from tests.test_pdf_fonts import _page_pdf


_DOTS = 0.12  # a dot of 600 an inch, in points
_SIZE = 83  # of a font of ten points, in dots
# The width and the height of letters of Computer Modern, in sizes
_LETTERS = {**dict.fromkeys("abcdefghijklmnopqrstuvwxyz", (0.5, 0.436)), **dict.fromkeys("bdhkl", (0.5, 0.694)), **dict.fromkeys("ilj", (0.278, 0.694)),
            **dict.fromkeys("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (0.7, 0.683)), **dict.fromkeys("0123456789", (0.5, 0.66)), ".": (0.278, 0.11), "-": (0.333, 0.25), " ": (0.333, 0.0)}


def _font(first: int, size: int = _SIZE, *, letters: str = "".join(_LETTERS), matrix: str = "1 0 0 -1 0 0", states_boxes: bool = True,
          box: str = "") -> tuple[bytes, dict]:
    """A font as Distiller writes one, its glyphs named by their codes in a way of its own; its glyphs are the objects from `first`."""
    codes = sorted(map(ord, letters))
    glyphs = {}
    for number, code in enumerate(codes, first):
        width, top = (round(share * size) for share in _LETTERS[chr(code)])
        states = f"{width} 0 1 0 {width - 1} {top} d1" if states_boxes else f"{width} 0 d0"
        glyphs[number] = f"<< /Length {len(states)} >>\nstream\n{states}\nendstream".encode()
    widths = " ".join(str(round(_LETTERS.get(chr(code), (0,))[0] * size)) for code in range(128))
    differences = " ".join(f"{code} /B{code}" for code in codes)
    procedures = " ".join(f"/B{code} {number} 0 R" for number, code in enumerate(codes, first))
    return (f"<< /Type /Font /Subtype /Type3 /Name /F /FontBBox [{box or f'0 {-size // 4} {size} {size * 3 // 4}'}] /FontMatrix [{matrix}]"
            f" /FirstChar 0 /LastChar 127 /Widths [{widths}]"
            f" /Encoding << /Type /Encoding /Differences [{differences}] >> /CharProcs << {procedures} >> >>").encode(), glyphs


def _line(text: str, x: float, y: float, name: str = "F1", up: int = -1) -> bytes:
    return f"BT /{name} 1 Tf {_DOTS} 0 0 {up * _DOTS} {x} {y} Tm ({text}) Tj ET\n".encode()


def _chars(pdf: bytes) -> list[dict]:
    with pdfplumber.open(io.BytesIO(pdf)) as document:
        return document.pages[0].chars


def test_a_paper_is_read_in_its_paragraphs():
    """Each line was a paragraph, and no heading was found: letters of ten points were 0.12 high."""
    body, glyphs = _font(20)
    head, others = _font(200, 120)
    lines = ["The last decade has witnessed great advances and interest", "in the area of Information Extraction from texts of the real",
             "world. Systems that took part in the competitions have been", "successful at taking information from messages of a newswire."]
    content = _line("Background of the work", 72, 700, "F2") + b"".join(_line(line, 72, 670 - 12 * n) for n, line in enumerate(lines))

    text = convert(_page_pdf(content, {b"F1": body, b"F2": head}, glyphs | others), "a.pdf", ConvertOptions(page_markers=False)).text

    assert text == "# Background of the work\n\n" + "\n".join(lines)


@pytest.mark.parametrize(("letters", "states_boxes"), [
    ("".join(_LETTERS), True), ("mnruvwxyz.", True), ("aceos.", True), ("089.", True), ("abcdef. ", False), ("-", True)])
def test_the_size_is_that_of_the_letters(letters, states_boxes):
    """By the tops of capitals, of small letters or of round digits alone, or by the width of a
    full stop or a hyphen, where no glyph states its box or no letter is there."""
    font, glyphs = _font(20, letters=letters, states_boxes=states_boxes)
    shown = (letters.replace(" ", "")[:5] + "." * ("." in letters)) * (1 + (len(letters) == 1))

    chars = _chars(_page_pdf(_line(shown, 72, 700), {b"F1": font}, glyphs))

    assert "".join(char["text"] for char in chars) == shown
    assert all(char["upright"] and char["size"] == pytest.approx(10, abs=0.5) for char in chars)
    assert chars[0]["x0"] == pytest.approx(72)
    assert chars[1]["x0"] - chars[0]["x0"] == pytest.approx(round(_LETTERS[shown[0]][0] * _SIZE) * _DOTS)
    assert all(842 - char["bottom"] < 700 < 842 - char["top"] or 792 - char["bottom"] < 700 < 792 - char["top"] for char in chars)


def test_a_font_that_stands_on_its_feet_is_not_turned():
    """The matrix of the font turns nothing over, and the page shows it as it is."""
    font, glyphs = _font(20, matrix="1 0 0 1 0 0")

    chars = _chars(_page_pdf(_line("Systems", 72, 700, up=1), {b"F1": font}, glyphs))

    assert all(char["upright"] and char["size"] == pytest.approx(10, abs=0.5) for char in chars)


def test_a_font_measured_in_sizes_is_left():
    """The box of a font of pdfTeX or matplotlib is about one size high."""
    font, glyphs = _font(20, 1000, matrix="0.001 0 0 0.001 0 0")

    chars = _chars(_page_pdf(b"BT /F1 9 Tf 72 700 Td (Systems) Tj ET", {b"F1": font}, glyphs))

    assert {round(char["size"], 3) for char in chars} == {9}


@pytest.mark.parametrize("letters", ["089", "aceos", "."])
def test_a_typeface_with_a_tall_box_is_left(letters):
    """The box of Cambria is 5.6 of its sizes high, for the brackets of its formulas: nothing is counted in dots there."""
    font, glyphs = _font(20, 1000, letters=letters, matrix="0.001 0 0 0.001 0 0", box="-1475 -2463 2867 3117")

    chars = _chars(_page_pdf(f"BT /F1 9 Tf 72 700 Td ({letters}) Tj ET".encode(), {b"F1": font}, glyphs))

    assert {round(char["size"], 3) for char in chars} == {9}


@pytest.mark.parametrize("box", ["0 0 100000 80000", f"0 0 1 {'9' * 400}", "0 0 90 1000"])
def test_a_box_that_does_not_fit_the_letters_says_nothing(box):
    """The text was gone from the page, set at a size of thousands."""
    font, glyphs = _font(20, letters="Hab.", states_boxes=False, box=box)
    page = _page_pdf(_line("Hab.", 72, 700), {b"F1": font}, glyphs)

    assert "Hab." in convert(page, "a.pdf", ConvertOptions(page_markers=False)).text


def test_long_glyph_streams_are_not_opened():
    """Glyphs of megabytes would be unpacked and kept for their first line."""
    font, glyphs = _font(20, letters="Hab")
    long = b" " * 5000
    glyphs = {number: glyph.replace(b"endstream", long + b"endstream").replace(b"/Length ", b"/Length 50").replace(b">>", b">>", 1) for number, glyph in glyphs.items()}

    chars = _chars(_page_pdf(_line("Hab", 72, 700), {b"F1": font}, glyphs))

    assert {round(char["size"], 2) for char in chars} == {round((83 * 3 // 4 + 83 // 4 + 1) * _DOTS, 2)}


_SIGNS = {"\x0b": (0.583, 0, 0.7), "\x0c": (0.556, 0, 0.7), "\r": (0.556, 0, 0.7), "\x0e": (0.833, 0, 0.7), "\x0f": (0.833, 0, 0.7),
          '"': (0.5, 0.39, 0.69), "\\": (0.5, 0.39, 0.69), "{": (0.5, 0.25, 0.28), "|": (1.0, 0.25, 0.28)}


def _tex_font(first: int, *, name: str = "#{:02X}", signs: dict = _SIGNS, extra: str = "") -> tuple[bytes, dict]:
    """A font with letters and the signs TeX has at codes of its own, each glyph named after its number."""
    shapes = {**{letter: (width, 0, top) for letter, (width, top) in _LETTERS.items()}, **signs}
    glyphs, names = {}, {}
    for number, (character, (width, low, top)) in enumerate(sorted(shapes.items()), first):
        states = f"{round(width * _SIZE)} 0 1 {round(low * _SIZE)} 30 {round(top * _SIZE)} d1"
        glyphs[number] = f"<< /Length {len(states)} >>\nstream\n{states}\nendstream".encode()
        code = ord(character)
        names[code] = (name.format(code, chr(65 + code // 36) + "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"[code % 36]), number)
    widths = " ".join(str(round(shapes.get(chr(code), (0,))[0] * _SIZE)) for code in range(128))
    return (f"<< /Type /Font /Subtype /Type3 /Name /F /FontBBox [0 -21 83 62] /FontMatrix [1 0 0 -1 0 0] /FirstChar 0 /LastChar 127"
            f" /Widths [{widths}] {extra} /Encoding << /Type /Encoding /Differences [{' '.join(f'{code} /{said}' for code, (said, _) in names.items())}] >>"
            f" /CharProcs << {' '.join(f'/{said} {number} 0 R' for said, number in names.values())} >> >>").encode(), glyphs


def _shown(text: str, **options: object) -> str:
    font, glyphs = _tex_font(20, **options)
    content = f"BT /F1 1 Tf {_DOTS} 0 0 {-_DOTS} 72 700 Tm <{text.encode('latin-1').hex()}> Tj ET".encode()
    return "".join(char["text"] for char in _chars(_page_pdf(content, {b"F1": font}, glyphs)))


class TestSignsOfTex:
    """TeX has its ligatures, opening quotes and dashes at codes where ASCII has others or none."""

    @pytest.mark.parametrize("name", ["#{0:02X}", "{1}"])
    def test_they_are_read(self, name):
        """'first' was 'rst', 'efficient' 'eÆcient', and a range of pages '184{191'."""
        assert _shown('\\\x0crst" e\x0ecient o\x0b \rat ba\x0fe 184{191|so', name=name) == "“first” efficient off flat baffle 184–191—so"

    def test_those_of_italics_hang_under_the_line(self):
        assert _shown("a\x0cx, f", signs={"\x0c": (0.562, -0.2, 0.7), "f": (0.307, -0.2, 0.7), ",": (0.307, -0.19, 0.1)}) == "afix, f"

    def test_not_in_the_italics_of_a_formula(self):
        """They have Greek letters there, a beta as large as the ligature of the italics of text, and a hook at
        the code of the comma."""
        signs = {"\x0c": (0.566, -0.2, 0.7), "f": (0.49, -0.2, 0.7), ",": (0.278, 0.23, 0.46), ".": (0.5, 0.0, 0.5)}

        assert "fi" not in _shown("a\x0cx", signs=signs)

    def test_not_in_a_typewriter_font(self):
        """A straight quote stands as high there as a closing one, and the program would not run."""
        typed = dict.fromkeys("il.,", (0.525, 0, 0.6)) | {'"': (0.525, 0.33, 0.62), "\\": (0.525, -0.08, 0.69), "{": (0.525, -0.08, 0.69)}

        assert _shown('print("a\\n{il.,")'.replace("(", "x").replace(")", "x"), signs=typed) == 'printx"a\\n{il.,"x'

    def test_not_an_arrow(self):
        """Small capitals have arrows at the codes of the ligatures, which hang under the line as no letter of theirs does."""
        assert "f" not in _shown("a\x0b\x0c,o", signs=dict.fromkeys("\x0b\x0c", (0.552, -0.194, 0.694)) | {",": (0.319, -0.19, 0.1)})

    def test_a_straight_quote_alone_is_left(self):
        """An encoding of eight bits has one at this code, and its ligatures elsewhere."""
        assert _shown('a "b" o', signs={'"': (0.5, 0.39, 0.69)}) == 'a "b" o'

    @pytest.mark.parametrize("options", [{"name": "x{0}"}, {"extra": "/ToUnicode 99 0 R"}])
    def test_not_where_the_font_says_otherwise(self, options):
        """Names that are no numbers of their codes, or a table of characters."""
        assert "fi" not in _shown("a\x0co", **options)
