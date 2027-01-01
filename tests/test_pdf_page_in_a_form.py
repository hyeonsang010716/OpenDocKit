"""Pinned for docs/decisions/pdf.md: a page drawn whole as one form, with a stamp beside it, is read as the page it is
(`_pdf_pdfminer._take_the_page_out_of_its_form`)."""

from __future__ import annotations

from io import BytesIO

from opendockit import convert


_WIDTH, _HEIGHT, _SIZE = 470, 400, 10
_LINES = ["The words of a narrow column are spread over the line", "internationalization notwithstanding considerations",
          "and the lines around it are as long as it is set here"]


def _justified(pdf, left: float = 60, right: float = 320, top: float = 300) -> None:
    """Three lines of a paragraph, the one in the middle with gaps so wide that pdfminer makes its words lines."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    pdf.setFont("Times-Roman", _SIZE)
    for row, line in enumerate(_LINES):
        words = line.split()
        widths = [stringWidth(word, "Times-Roman", _SIZE) for word in words]
        gap = (right - left - sum(widths)) / (len(words) - 1)
        x = left
        for word, width in zip(words, widths, strict=True):
            pdf.drawString(x, top - 12 * row, word)
            x += width + gap


def _read(held, beside=None, box: tuple[float, float] = (_WIDTH, _HEIGHT), deep: int = 1,
          under=None) -> str:
    """A page whose form (`deep` of them, one in the other) draws `held`, with `beside` on the page itself and `under` drawn first."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(_WIDTH, _HEIGHT))
    for level in range(deep):
        pdf.beginForm(f"level{level}", 0, 0, *box)
        if level:
            pdf.doForm(f"level{level - 1}")
        else:
            held(pdf)
        pdf.endForm()
    if under:
        under(pdf)
    pdf.doForm(f"level{deep - 1}")
    if beside:
        beside(pdf)
    pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _stamp(pdf) -> None:
    pdf.setFont("Times-Roman", 8)
    pdf.drawString(220, 20, "1234")


class TestAPageInAForm:
    def test_its_lines_are_mended_as_those_of_a_page(self):
        text = _read(_justified, _stamp)

        assert _LINES[1] in text
        assert text.index(_LINES[0]) < text.index(_LINES[1]) < text.index(_LINES[2]) < text.index("1234")

    def test_a_form_around_the_form_is_taken_off_too(self):
        assert _LINES[1] in _read(_justified, _stamp, deep=2)

    def test_a_form_smaller_than_the_page_stays_a_drawing(self):
        assert _LINES[1] not in _read(_justified, _stamp, box=(_WIDTH, _HEIGHT * 0.9))

    def test_a_form_on_a_page_with_text_of_its_own_stays_a_drawing(self):
        def beside(pdf):
            pdf.setFont("Times-Roman", _SIZE)
            for row in range(3):
                pdf.drawString(60, 200 - 12 * row, "text of the page itself")

        assert _LINES[1] not in _read(_justified, beside)

    def test_a_form_drawn_more_than_once_stays_a_drawing(self):
        assert _LINES[1] not in _read(_justified, lambda pdf: pdf.doForm("level0"))

    def test_a_background_without_text_is_passed_over(self):
        def background(pdf):
            pdf.beginForm("background", 0, 0, _WIDTH, _HEIGHT)
            pdf.rect(5, 5, 460, 390)
            pdf.endForm()
            pdf.doForm("background")

        assert _LINES[1] in _read(_justified, _stamp, under=background)

    def test_the_number_under_the_columns_does_not_turn_them_round(self):
        """The left column begins lower, under a figure: with the number the right one made a text that begins over it."""
        def columns(pdf):
            pdf.setFont("Helvetica", 10)
            for name, left, top in (("Left", 50, 260), ("Right", 245, 380)):
                for number, y in enumerate(range(top, 70, -12)):
                    pdf.drawString(left, y, f"{name} line {number} of this column of text")

        def number(pdf):
            pdf.setFont("Times-Roman", 9)
            pdf.drawString(226, 28, "1234")

        text = _read(columns, number)

        assert text.index("Left line 0") < text.index("Right line 0") < text.index("1234")

    def test_a_form_a_little_smaller_than_the_page_is_the_page(self):
        assert _LINES[1] in _read(_justified, _stamp, box=(_WIDTH * 0.99, _HEIGHT * 0.99))

    def test_a_form_half_as_wide_as_the_page_stays_a_drawing(self):
        assert _LINES[1] not in _read(_justified, _stamp, box=(_WIDTH * 0.75, _HEIGHT))
