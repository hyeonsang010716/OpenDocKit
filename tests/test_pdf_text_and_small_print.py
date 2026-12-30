"""A PDF whose small print holds more characters than its text: a paper with its prompts and listings in the appendix."""

from io import BytesIO
from types import SimpleNamespace

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from opendockit import convert
from opendockit.extractors._pdf_margins import _body_font_size, _typical_line_gap
from opendockit.extractors._pdf_model import _LineGap


_TEXT = [
    "The slides of a deck are read one after the other, and what each of them",
    "says is set beside what the others say, so that a change of one is seen",
    "wherever it matters and nothing that was agreed before is lost on the way",
    "to the last of them. We ask for this in every step, since a deck that is",
    "right in its parts may be wrong as a whole, which is seen too late when",
    "only the parts were looked at by those who made them in the first place.",
]
_PRINT = "You are given one slide of a deck and a list of its parts, and answer with the name of each part and no more."


def _paper(text_pages: int = 3, print_pages: int = 5, size: float = 11.0, leading: float = 1.24) -> str:
    """Pages of paragraphs at `size`, `leading` times the size apart, under a heading; then pages of small print set close."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    for number in range(text_pages):
        y = 780.0
        pdf.setFont("Times-Bold", 14)
        pdf.drawString(72, y, f"{number + 1} The part of the work")
        y -= 30
        pdf.setFont("Times-Roman", size)
        for _ in range(4):
            for line in _TEXT:
                pdf.drawString(72, y, line)
                y -= size * leading
            y -= size
        pdf.showPage()
    for _ in range(print_pages):
        pdf.setFont("Helvetica", 8)
        for index in range(70):
            pdf.drawString(72, 780 - index * 8.6, _PRINT)
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _headings(text: str) -> list[str]:
    return [line.lstrip("# ") for line in text.splitlines() if line.startswith("#")]


@pytest.mark.parametrize("leading", [1.24, 1.6])
def test_the_text_of_a_paper_is_no_heading_beside_more_small_print(leading):
    """Its lines came apart at the gap of the small print, and each that stood by itself was a heading."""
    text = _paper(leading=leading)

    assert _headings(text) == ["1 The part of the work", "2 The part of the work", "3 The part of the work"]
    assert text.count("\n".join(_TEXT)) == 12


def _line(size: float, top: float, characters: int, *, bold: bool = False) -> SimpleNamespace:
    return SimpleNamespace(size=size, bold=bold, text="a" * characters, top=top, bottom=top + size, height=size)


def _body(large: list[SimpleNamespace], pages: int, print_lines: int = 0, small: int = 40) -> float:
    """The body size of a document with `large` lines on some pages, small print under them, and four pages of small print."""
    under = [_line(8.0, 400 + 9 * row, 100) for row in range(print_lines)]
    return _body_font_size([SimpleNamespace(number=number, tables=[], cell_sizes={}, lines=lines) for number, lines in enumerate(
        [[*large, *under]] * pages + [[_line(8.0, 50 + 9 * row, 100) for row in range(small)]] * 4)])


def _paragraph(lines: int = 4, characters: int = 60, size: float = 11.0, *, bold: bool = False) -> list[SimpleNamespace]:
    """Paragraphs of so many lines until there are 60 lines."""
    return [_line(size, 50 + 13 * row + 30 * (row // lines), characters, bold=bold) for row in range(60)]


def test_the_larger_size_is_the_body_when_it_sets_the_text():
    assert _body(_paragraph(), 3) == 11.0
    assert _body(_paragraph(), 2) == 8.0                     # on two pages: a letter that goes with it
    assert _body(_paragraph(), 3, small=200) == 8.0          # little of the document
    assert _body(_paragraph(), 3, print_lines=50) == 8.0     # over more small print on each page: the introduction of an article
    assert _body(_paragraph(3), 3) == 8.0                    # no paragraph: titles
    assert _body(_paragraph(characters=25), 3) == 8.0        # a list
    assert _body(_paragraph(bold=True), 3) == 8.0
    assert _body(_paragraph(size=9.0), 3) == 8.0             # no size of a heading over the small print


def _gaps(*texts: tuple[float, float, str, int]) -> _LineGap:
    """The line gaps of a document of lines (size, gap in points, text, how many)."""
    return _typical_line_gap([SimpleNamespace(simple=False, lines=[
        SimpleNamespace(size=size, height=size, text=text, top=row * (size + gap), bottom=row * (size + gap) + size)
        for row in range(count)]) for size, gap, text, count in texts])


_GOES_ON = "goes on in the line under it as a text does"


@pytest.mark.parametrize(("size", "gap", "text", "count", "own"), [
    (11.0, 4.4, _GOES_ON, 40, True), (11.0, 4.4, _GOES_ON, 22, True), (11.0, 4.4, _GOES_ON, 20, False),
    (11.0, 4.4, "Figure 2 of the list, and the page it is on", 40, False),   # entries, each of which begins anew
    (11.0, 4.4, "a short entry", 40, False),
    (11.0, 1.1, _GOES_ON, 40, False),                                        # held together by the common gap
    (11.0, 0.0, _GOES_ON, 40, False)])
def test_a_size_has_a_gap_of_its_own_between_lines_that_go_on(size, gap, text, count, own):
    """The entries of a list of figures stand wider apart than its text is set, and are no paragraph."""
    gaps = _gaps((8.0, 0.4, _GOES_ON, 90), (size, gap, text, count))

    assert gaps.common == 0.05 and gaps.of_size == ({size: 0.4} if own else {})


def test_a_gap_seen_among_many_others_is_none_of_the_size():
    others = [(11.0, 4.4 + step * 1.1, _GOES_ON, 22) for step in range(4)]

    assert _gaps((8.0, 0.4, _GOES_ON, 190), *others).of_size == {}


def test_small_print_set_solid_leaves_the_text_as_it_was():
    """No gap is an unknown one, which counts as half a line: a small gap of its own took the lines of the text apart."""
    assert _gaps((8.0, 0.0, _GOES_ON, 90), (11.0, 1.1, _GOES_ON, 40)).of_size == {}
