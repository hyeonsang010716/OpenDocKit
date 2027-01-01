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


def _columns_under_a_line(pdf) -> None:
    _spread(pdf, 320, "A heading line set across the full width of the page above both of the columns".split(),
            [1.0] * 15, 40, 360)
    lefts = ["the MAXIMUM award is due in".split(), "the AMOUNT is set by the panel".split(),
             "the WINNER is named in May".split()]
    rights = ["and paid by the firm that won the bid in".split(), "and the date of payment is set by".split(),
              "and the firm is told within a week of".split()]
    end = 40 + _width("the MAXIMUM award is due in") + 33 - 5 * _width(" ")
    for row, (left, right) in enumerate(zip(lefts, rights, strict=True)):
        y = 307 - row * 13
        _draw_words(pdf, y, left, [4, 15, 5, 4, 5, 4][: len(left) - 1], 40)
        _spread(pdf, y, right, [1.0] * len(right), end + 14, 360)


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

    def test_columns_under_a_line_across_both_stay_apart(self):
        # a gutter of 1.4 em, narrower than a word gap pdfminer keeps after a wide capital ('MAXIMUM'): the line across
        # both columns above spans the row, but the rows of the columns below leave the gutter empty
        assert "due in and" not in _page(_columns_under_a_line)


_REFERENCE = ["Goyal, Mike Lewis, and Douwe Kiela. 2020. The gen-", "intensive nlp tasks. In Proceedings of the 34th In-",
              "ternational Conference on Neural Systems, NeurIPS"]


def _reference(pdf, left: float, right: float, top: float = 300, ends: float = 1.94, rows: list[str] = _REFERENCE) -> None:
    """A reference as BibTeX sets it: the gap after a full stop is `ends` times the other gaps of its line."""
    for row, line in enumerate(rows):
        words = line.split()
        _spread(pdf, top - 12 * row, words, [ends if word.endswith(".") else 1.0 for word in words], left, right)


class TestTheGapAfterASentence:
    def test_a_line_split_after_a_full_stop_is_one_line(self):
        assert "intensive nlp tasks. In Proceedings of the 34th In" in _page(lambda pdf: _reference(pdf, 60, 296))

    def test_a_line_beside_another_column_is_one_line(self):
        def draw(pdf):
            _reference(pdf, 10, 232)
            _reference(pdf, 246, 468, ends=1.0, rows=[
                "the words of the other column are set as wide", "and they are no part of the reference on the left",
                "of them however near the two columns may be"])

        text = _page(draw)

        assert "intensive nlp tasks. In Proceedings of the 34th In" in text
        assert "34th In- and they" not in text and "34th Inand" not in text and "and they are no part of the reference" in text

    def test_a_gap_far_wider_than_the_others_stays_a_gap(self):
        assert "tasks. In Proceedings" not in _page(lambda pdf: _reference(pdf, 60, 296, ends=4.5))

    def test_a_gap_as_wide_after_a_word_stays_a_gap(self):
        rows = [line.replace("tasks.", "tasks") for line in _REFERENCE]

        def draw(pdf):
            for row, line in enumerate(rows):
                words = line.split()
                _spread(pdf, 300 - 12 * row, words, [1.94 if word == "tasks" else 1.0 for word in words], 60, 296)

        assert "tasks In Proceedings" not in _page(draw)

    def test_columns_out_of_step_stay_apart(self):
        # a line across both columns, and a paragraph skip after the first line of the left one: no row below it has text
        # on both sides of the gutter, but the lines of the right column start where its first line does
        def draw(pdf):
            _spread(pdf, 312, "a line that is set across both of the columns of the page and ends where they end".split(),
                    [1.0] * 20, 20, 333)
            left = ["Firms are told of it in May.", "and the next paragraph of it", "begins a little lower there"]
            right = ["and the date of payment is set by", "the panel that has read all of it", "before the end of the month"]
            for row in range(3):
                _spread(pdf, 300 - 12 * row - (6 if row else 0), left[row].split(), [1.0] * 9, 20, 170)
                _spread(pdf, 300 - 12 * row, right[row].split(), [1.0] * 9, 183, 333)

        text = _page(draw)

        assert "in May. and the date" not in text and "in May." in text

    def test_a_gap_of_more_than_a_size_and_a_half_stays_a_gap(self):
        # within 2.5 of the word gaps, as they are wide themselves, but as wide as the space between two columns
        text = _page(lambda pdf: _reference(pdf, 60, 316, ends=2.45))

        assert "tasks. In Proceedings" not in text and "nlp tasks." in text

    def test_a_part_that_ends_short_of_the_line_beside_it_stays_as_it_is(self):
        def draw(pdf):
            _reference(pdf, 10, 241, rows=_REFERENCE[:1])
            _reference(pdf, 10, 236, top=288, rows=_REFERENCE[1:2])
            _reference(pdf, 10, 241, top=276, rows=_REFERENCE[2:])
            _reference(pdf, 252, 460, ends=1.0, rows=["the words of the other column are wide"] * 3)

        assert "tasks. In Proceedings" not in _page(draw)
