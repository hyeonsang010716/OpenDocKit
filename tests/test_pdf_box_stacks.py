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

    def test_stacks_between_the_labels_of_one_line(self):
        """'11a', '11b' and '11c' are read as one line, and their boxes stand between its words."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 9)
            pdf.drawString(60, 730, "FOR LINE NUMBER (check only one)")
            for place, labels in enumerate((("11a", "12"), ("11b", "13a"), ("11c", "13b"))):
                x = 60 + place * 30
                _stack(pdf, x, 720, 2, ticked=[1] if place == 1 else [])
                for row, label in enumerate(labels):
                    pdf.drawString(x + 15, 711 - row * 12, label)

        text = _text(draw)

        assert "☐ 11a ☐ 11b ☐ 11c" in text and "☐ 12 ☑ 13a ☐ 13b" in text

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


class TestWhatIsAStack:
    BOX = (100.0, 200.0, 112.0, 224.0)

    @staticmethod
    def _line(height, x0=100.0, x1=112.0):
        return (x0, height, x1, height)

    def test_the_squares_end_before_the_line_between_them(self):
        assert stacks([self.BOX], [self._line(212.0)]) == [(0, [(100.0, 200.0, 112.0, 211.5), (100.0, 212.5, 112.0, 224.0)])]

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
        assert stacks([self.BOX], lines) == []

    @pytest.mark.parametrize("box", [(100.0, 200.0, 112.0, 212.0), (100.0, 200.0, 130.0, 260.0), (100.0, 200.0, 112.0, float("inf")),
                                     (100.0, 200.0, 112.0, 200.0 + 12 * 40)])
    def test_the_size_of_a_stack(self, box):
        assert stacks([box], [self._line(200.0 + 12 * number) for number in range(1, 40)]) == []
