"""A PDF whose small print holds more characters than its text: a paper with its prompts and listings in the appendix."""

from io import BytesIO

import pytest
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from opendockit import convert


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


def test_a_larger_text_on_a_page_or_two_is_not_the_body():
    """A cover letter or a pull quote says nothing of the size of the document."""
    from opendockit.extractors._pdf_margins import _body_font_size

    assert _body_font_size(_pages(2)) == 8.0
    assert _body_font_size(_pages(3)) == 11.0


def _pages(large: int, share: int = 1):
    from types import SimpleNamespace

    def line(size: float, top: float, characters: int) -> SimpleNamespace:
        return SimpleNamespace(size=size, bold=False, text="a" * characters, top=top, bottom=top + size, height=size)

    return [SimpleNamespace(number=number, tables=[], cell_sizes={}, lines=[
        *(line(11.0, 50 + 13 * row, 60) for row in range(10 if number < large else 0)),
        *(line(8.0, 300 + 9 * row, 100) for row in range(9 * share))]) for number in range(5)]


def test_a_larger_text_that_holds_little_is_not_the_body():
    from opendockit.extractors._pdf_margins import _body_font_size

    assert _body_font_size(_pages(4, share=4)) == 8.0


def test_the_gap_of_a_size_is_its_own_only_between_lines_that_go_on():
    """The entries of a list of figures stand wider apart than its text is set, and are no paragraph."""
    from types import SimpleNamespace

    from opendockit.extractors._pdf_margins import _typical_line_gap

    def lines(size: float, gap: float, text: str, count: int) -> list[SimpleNamespace]:
        return [SimpleNamespace(size=size, height=size, text=text, top=row * (size + gap), bottom=row * (size + gap) + size)
                for row in range(count)]

    going_on, entry = "goes on in the line under it as a text does", "Figure 2 of the list, and the page it is on"
    small = SimpleNamespace(simple=False, lines=lines(8.0, 0.4, going_on, 90))
    for text, count, expected in ((going_on, 40, 0.4), (entry, 40, 0.05), (going_on, 15, 0.05)):
        gaps = _typical_line_gap([small, SimpleNamespace(simple=False, lines=lines(11.0, 4.4, text, count))])

        assert gaps.after(SimpleNamespace(size=11.0)) == expected and gaps.after(SimpleNamespace(size=8.0)) == 0.05
    # narrower than the common one
    gaps = _typical_line_gap([small, SimpleNamespace(simple=False, lines=lines(11.0, 0.0, going_on, 40))])
    assert gaps.after(SimpleNamespace(size=11.0)) == 0.05
