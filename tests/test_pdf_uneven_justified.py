"""Pinned for docs/decisions/pdf-rows.md: a row of a justified paragraph whose word gaps are uneven, split by pdfminer
where they are widest, is read as one line when the gaps between its pieces are no wider and no narrower than the word gaps
inside them (`_pdf_pieces._gaps_among_its_words`)."""

from __future__ import annotations

from io import BytesIO

from opendockit import convert


_FONT, _SIZE, _LEFT, _RIGHT = "Times-Roman", 10.5, 56.0, 413.0
_ROW = "that corporations, thanks to their legal nature, should have an inherent bias".split()
# uneven word gaps, as a typesetter that spreads a line by its own measure leaves them: scaled to fill the line
_SHARES = [3.6, 3.1, 3.4, 3.8, 3.6, 3.2, 3.5, 3.3, 3.5, 3.4]


def _width(text: str) -> float:
    from reportlab.pdfbase.pdfmetrics import stringWidth

    return stringWidth(text, _FONT, _SIZE)


def _draw_words(pdf, y: float, words: list[str], gaps: list[float], x: float, backwards: int = 0) -> None:
    """The words at their places; after each of the first `backwards` a space drawn a letter back, over its last letter
    (as the text of a scan may place it)."""
    for index, word in enumerate(words):
        pdf.drawString(x, y, word)
        if index < backwards:
            pdf.drawString(x + _width(word[:-1]), y, " ")
        x += _width(word) + (gaps[index] if index < len(gaps) else 0)


def _spread(pdf, y: float, words: list[str], shares: list[float], left: float, right: float, backwards: int = 0) -> None:
    """The words from `left` to `right`, their gaps in the proportions of `shares`."""
    room = right - left - sum(_width(word) for word in words)
    total = sum(shares[: len(words) - 1])
    _draw_words(pdf, y, words, [room * share / total for share in shares[: len(words) - 1]], left, backwards)


def _page(draw) -> str:
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(470, 400))
    pdf.setFont(_FONT, _SIZE)
    draw(pdf)
    pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _paragraph(pdf, backwards: int = 0) -> None:
    above = "ways that the literature has not yet incorporated into its analysis of the choice made".split()
    below = "preference for trade secret over patent in close cases that the courts have not yet seen".split()
    _spread(pdf, 300, above, [1.0] * len(above), _LEFT, _RIGHT)
    _spread(pdf, 287.3, _ROW, _SHARES, _LEFT, _RIGHT, backwards)
    _spread(pdf, 274.6, below, [1.0] * len(below), _LEFT, _RIGHT)
    pdf.drawString(_LEFT, 261.9, "and this is the short last line.")


class TestUnevenlyJustifiedRows:
    def test_a_row_split_where_its_gaps_are_widest_is_one_line(self):
        lines = _page(_paragraph).split("\n")

        assert any(line.startswith("that corporations, thanks to their legal nature, should have") for line in lines)

    def test_side_by_side_columns_stay_apart(self):
        # the same uneven row cut in two columns: no line of either column crosses the gutter
        def draw(pdf):
            middle = (_LEFT + _RIGHT) / 2
            for y in (300, 287.3, 274.6):
                _spread(pdf, y, "the words of the left column set".split(), _SHARES, _LEFT, middle - 9)
                _spread(pdf, y, "and those of the right column".split(), _SHARES, middle + 9, _RIGHT)

        text = _page(draw)

        assert "set and those" not in text

    def test_a_row_of_a_table_stays_apart(self):
        # cells of several words: the gaps between them are far wider than the word gaps inside them
        def draw(pdf):
            _spread(pdf, 300, "a heading line of the table set as wide as the table itself".split(), [1.0] * 11, _LEFT,
                    _RIGHT)
            for y, cells in ((287.3, ("Survey of the site", "Drawings and permits", "In full")),
                             (274.6, ("Foundations and walls", "Roof and gutters", "In part"))):
                for x, cell in zip((_LEFT, 200.0, _RIGHT - _width(cells[2])), cells, strict=True):
                    pdf.drawString(x, y, cell)

        text = _page(draw)

        assert "Survey of the site Drawings" not in text

    def test_a_piece_drawn_out_of_order_is_not_joined(self):
        # the spaces of the first words are drawn a letter back: joined, the line was laid out in x order and the space
        # came before the comma ('corporations ,'); the row stays as pdfminer drew it
        text = _page(lambda pdf: _paragraph(pdf, backwards=3))

        assert "corporations ," not in text and "that corporations," in text
