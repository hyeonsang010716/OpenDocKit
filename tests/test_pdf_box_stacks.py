"""Check boxes drawn one over the other as a rectangle with lines across it."""

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_box_stacks import stacks
from tests.test_pdf import _korean_pdf


def _stack(pdf, x, y, count, *, side=12, ticked=(), cuts=1):
    """`count` boxes from (x, y) down as one rectangle; the crossed ones by number from the top."""
    pdf.rect(x, y - count * side, side, count * side)
    for line in range(1, count):
        for _ in range(cuts):
            pdf.line(x, y - line * side, x + side, y - line * side)
    for number in ticked:
        top = y - number * side
        pdf.line(x + 2, top - 2, x + side - 2, top - side + 2)
        pdf.line(x + side - 2, top - 2, x + 2, top - side + 2)


def _text(draw):
    return convert(_korean_pdf(draw), "form.pdf", ConvertOptions(page_markers=False)).text


class TestStacksBesideTheirLabels:
    def test_the_boxes_of_a_report_on_contributions(self):
        """'Primary' over 'Other' are one rectangle, 'General' beside them has a box of its own: only its empty box was written."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 9)
            pdf.drawString(60, 730, "Receipt For:")
            _stack(pdf, 60, 720, 2, ticked=[0])
            pdf.drawString(78, 711, "Primary")
            pdf.drawString(78, 699, "Other (specify)")
            pdf.rect(160, 708, 12, 12)
            pdf.drawString(178, 711, "General")

        text = _text(draw)

        assert "☑ Primary" in text and "☐ General" in text and "☐ Other (specify)" in text

    def test_stacks_in_a_cell_of_a_table(self):
        """The line numbers of the same report, between the words of a cell: `_mark_checkboxes` puts no box there."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 9)
            pdf.grid([50, 170, 330], [680, 745, 765])
            for x, y, words in ((54, 751, "Schedule"), (174, 751, "Page"), (54, 730, "Receipts"), (174, 730, "FOR LINE NUMBER")):
                pdf.drawString(x, y, words)
            for place, labels in enumerate((("11a", "12"), ("11b", "13a"), ("11c", "13b"))):
                x = 180 + place * 38
                _stack(pdf, x, 720, 2, ticked=[1] if place == 1 else [])
                for row, label in enumerate(labels):
                    pdf.drawString(x + 15, 711 - row * 12, label)

        text = _text(draw)

        assert "| Receipts | FOR LINE NUMBER<br>☐ 11a ☐ 11b ☐ 11c<br>☐ 12 ☑ 13a ☐ 13b |" in text

    def test_a_stack_on_a_page_whose_other_boxes_are_ticked_with_a_letter(self):
        """There only the boxes drawn like the one with the letter are written as characters, and the stack is left to
        `_mark_checkboxes`."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 9)
            for place, (label, mark) in enumerate((("Yes", "X"), ("No", ""))):
                pdf.rect(60 + place * 60, 760, 8, 8)
                pdf.drawString(61 + place * 60, 761, mark)
                pdf.drawString(72 + place * 60, 761, label)
            _stack(pdf, 60, 720, 2, ticked=[0])
            pdf.drawString(78, 711, "Primary")
            pdf.drawString(78, 699, "Other (specify)")

        text = _text(draw)

        assert "☒ Yes" in text and "☐ No" in text and "☑ Primary" in text and "☐ Other (specify)" in text

    @pytest.mark.parametrize("count", [3, 5])
    def test_a_longer_stack_with_its_lines_drawn_twice(self, count):
        def draw(pdf, index):
            pdf.setFont("Helvetica", 9)
            _stack(pdf, 60, 720, count, ticked=[count - 1], cuts=2)
            for row in range(count):
                pdf.drawString(78, 711 - row * 12, f"Choice {row}")

        text = _text(draw)

        assert [f"{'☑' if row == count - 1 else '☐'} Choice {row}" in text for row in range(count)] == [True] * count

    def test_the_cells_of_a_date_are_no_boxes(self):
        """Two digits side by side, in a rectangle cut by an upright line."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 9)
            pdf.drawString(60, 711, "Date")
            pdf.rect(84, 708, 24, 12)
            pdf.line(96, 708, 96, 720)
            pdf.drawString(114, 711, "of receipt")

        assert "☐" not in _text(draw)


class TestOtherDrawings:
    """A mark on what is no check box is worse than none."""

    @staticmethod
    def _draw(pdf, labels, held=(), filled=(), *, side=12):
        pdf.setFont("Helvetica", 9)
        for number in filled:
            pdf.rect(60, 720 - (number + 1) * side, side, side, fill=1)
        _stack(pdf, 60, 720, len(labels), side=side)
        for row, label in enumerate(labels):
            pdf.drawString(78, 711 - row * side, label)
        for row, letter in enumerate(held):
            pdf.drawString(63, 711 - row * side, letter)

    @pytest.mark.parametrize("labels", [("23.5", ""), ("", "19.0"), ("", "")])
    def test_the_box_of_a_box_plot(self, labels):
        """Its median cuts it in halves; a value stands beside it."""
        text = _text(lambda pdf, index: (pdf.drawString(20, 760, "Weight by group"), self._draw(pdf, labels, side=14)))

        assert not set("☐☑") & set(text)

    @pytest.mark.parametrize("held", ["CAT", "124", "V", "1"])
    def test_cells_that_hold_letters(self, held):
        text = _text(lambda pdf, index: self._draw(pdf, ["speed", "grip", "noise", "price", "weight"], held))

        assert not set("☐☑") & set(text)

    def test_a_scale_filled_in_part(self):
        text = _text(lambda pdf, index: self._draw(pdf, ["1 m", "2 m", "3 m", "4 m"], filled=(0, 2)))

        assert not set("☐☑") & set(text)

    def test_one_stroke_through_all(self):
        def draw(pdf, index):
            self._draw(pdf, ["Primary", "Other", "Third"])
            pdf.line(62, 718, 70, 686)

        assert not set("☐☑") & set(_text(draw))

    def test_an_outline_drawn_twice_is_one_stack(self):
        def draw(pdf, index):
            self._draw(pdf, ["Primary", "Other"])
            pdf.rect(60, 696, 12, 24)
            pdf.drawString(30, 711, "Alpha")
            pdf.drawString(30, 699, "Beta")

        assert _text(draw).count("☐") == 2

    def test_the_cells_of_two_words_one_over_the_other(self):
        def draw(pdf, index):
            for number in range(4):
                _stack(pdf, 60 + number * 14, 720, 2)
            for row, (before, after) in enumerate((("From", "Year"), ("To", "Month"))):
                pdf.drawString(30, 711 - row * 12, before)
                pdf.drawString(120, 711 - row * 12, after)

        assert not set("☐☑") & set(_text(draw))

    def test_many_stacks_are_a_drawing(self):
        def draw(pdf, index):
            pdf.setFont("Helvetica", 4)
            for number in range(250):
                x, y = 30 + number % 25 * 21, 800 - number // 25 * 30
                _stack(pdf, x, y, 2, side=6)
                pdf.drawString(x + 7, y - 5, "a")
                pdf.drawString(x + 7, y - 11, "b")

        assert not set("☐☑") & set(_text(draw))


class TestWhatIsAStack:
    BOX = (100.0, 200.0, 112.0, 224.0)
    LETTERS = [(115.0, 202.0 + 12 * row, 120.0, 210.0 + 12 * row) for row in range(40)]

    @staticmethod
    def _line(height, x0=100.0, x1=112.0):
        return (x0, height, x1, height)

    def test_the_squares_end_before_the_line_between_them(self):
        assert stacks([self.BOX], [self._line(212.0)], self.LETTERS, [], []) == [(0, [(100.0, 200.0, 112.0, 211.5), (100.0, 212.5, 112.0, 224.0)])]

    @pytest.mark.parametrize("lines", [
        [],
        [(100.0, 206.0, 112.0, 206.0)],                                    # no squares
        [(100.0, 212.0, 107.0, 212.0)],                                    # ends inside
        [(80.0, 212.0, 140.0, 212.0)],                                     # goes on past the sides: a rule of the page
        [(100.0, 212.0, 112.0, 218.0)],                                    # a slanted stroke
        [(100.0, 206.0, 112.0, 206.0), (100.0, 212.0, 112.0, 212.0)],      # one part too many
        [(100.0, float("nan"), 112.0, float("nan"))],
        [(100.0, 212.0, 112.0, 212.0)] * 500,
    ])
    def test_other_rectangles_are_left_alone(self, lines):
        assert stacks([self.BOX], lines, self.LETTERS, [], []) == []

    @pytest.mark.parametrize("box", [(100.0, 200.0, 112.0, 212.0), (100.0, 200.0, 130.0, 260.0), (100.0, 200.0, 112.0, float("inf")),
                                     (100.0, 200.0, 112.0, 200.0 + 12 * 40)])
    def test_the_size_of_a_stack(self, box):
        assert stacks([box], [self._line(200.0 + 12 * number) for number in range(1, 40)], self.LETTERS, [], []) == []
