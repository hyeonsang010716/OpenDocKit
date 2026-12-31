"""Striped PDF tables whose stripes are nearly white, and whose rows hold text on several lines."""

from types import SimpleNamespace

import pytest

from opendockit import convert
from opendockit.extractors._pdf_shaded_tables import _end_of_row, _is_one_row, _shade_bands
from tests.test_pdf import _FONT, _korean_pdf
from tests.test_pdf_shaded_tables import _TABLE, _shaded_pdf


_EDGES = [60.0, 120.0, 400.0, 500.0]
_ROWS = [
    ("Date", ["Description"], "Amount"),
    ("08/17", ["MERCHANT DEPOSIT NAME LITTLE HARBOR", "6802425119"], "3,205.19"),
    ("08/18", ["TRANSFER FROM MARCUS DOWD"], "358.51"),
    ("08/19", ["MOBILE DEPOSIT"], "948.48"),
    ("08/20", ["TRANSFER FROM NINA RIVAS"], "80.29"),
    ("08/21", ["MERCHANT DEPOSIT NAME OFFICE MARKET", "1842656965"], "1,068.80"),
    ("08/22", ["TRANSFER FROM JULES ANTON"], "62.30"),
    ("08/23", ["DEPOSIT BRANCH"], "665.73"),
    ("08/24", ["MERCHANT DEPOSIT NAME CORPORATE EATS"], "1,679.89"),
    ("08/25", ["TRANSFER FROM PETER MALLORY", "453168799125"], "80.88"),
]


def _statement(rows=_ROWS, *, shaded=lambda index: index and index % 2 == 0, colour=0.9725, gap=11.0) -> bytes:
    """A table with shaded cells on some rows, a rule under its header and no other: each row as tall as its text."""
    def draw(pdf, index):
        pdf.setFont(_FONT, 9)
        y = 740.0
        for number, (date, lines, amount) in enumerate(rows):
            height = 15.0 + gap * (len(lines) - 1)
            if shaded(number):
                pdf.setFillGray(colour)
                for x0, x1 in zip(_EDGES, _EDGES[1:], strict=False):
                    pdf.rect(x0, y - height, x1 - x0, height, stroke=0, fill=1)
                pdf.setFillGray(0)
            pdf.drawString(_EDGES[0] + 6, y - 10.5, date)
            for place, line in enumerate(lines):
                pdf.drawString(_EDGES[1] + 6, y - 10.5 - place * gap, line)
            pdf.drawRightString(_EDGES[3] - 6, y - 10.5, amount)
            y -= height
            if not number:
                pdf.setLineWidth(0.75)
                pdf.line(_EDGES[0], y, _EDGES[3], y)

    return _korean_pdf(draw)


def _written(rows) -> str:
    lines = [f"| {date} | {' '.join(text)} | {amount} |" for date, text, amount in rows]
    return "\n".join([lines[0], "| --- | --- | --- |", *lines[1:]])


class TestLightStripes:
    @pytest.mark.parametrize("colour", ["#F1F1F1", "#F8F9FA", "#F9F9F9", "#FAFAFA"])
    def test_a_table_with_stripes_nearly_white_is_one_table(self, colour):
        assert _TABLE in convert(_shaded_pdf(fills={2: colour, 4: colour, 6: colour}), "a.pdf").text

    @pytest.mark.parametrize("colour", [0.9725, 1.0])
    def test_a_box_on_a_light_ground_is_empty(self, colour):
        """The marks keep their own limit: the ground of an empty box is no mark in it."""
        def draw(pdf, index):
            for x, label in ((60, "동의함"), (200, "동의하지 않음")):
                pdf.setFillGray(colour)
                pdf.roundRect(x, 699, 9, 9, 1.5, stroke=0, fill=1)
                pdf.setFillGray(0)
                pdf.rect(x, 699, 9, 9)
                pdf.drawString(x + 13, 700, label)

        text = convert(_korean_pdf(draw), "a.pdf").text

        assert "☐ 동의함" in text and "☐ 동의하지 않음" in text


    @pytest.mark.parametrize(("colour", "bands"), [((0.9,), 1), ((0.97, 0.97, 0.98), 0), (None, 0)])
    def test_the_light_ground_of_a_page_is_no_band(self, colour, bands):
        """The bands part the text of a page: the two halves of a sheet over a light ground were read in and out of each other."""
        ground = {"fill": True, "stroke": False, "non_stroking_color": colour, "x0": 0.0, "x1": 842.0, "top": 0.0, "bottom": 595.0}

        assert len(_shade_bands(SimpleNamespace(rects=[ground]))) == bands


class TestRowsOnSeveralLines:
    """The unshaded row between two stripes is taller than the others when its text is on two lines."""

    def test_every_row_is_in_the_table(self):
        """On two lines: the first row under the header, one between two stripes and the last one."""
        assert _written(_ROWS) in convert(_statement(), "a.pdf").text.replace("<br>", " ")

    @pytest.mark.parametrize(("tops", "bottom"), [([[4], [4, 15], [4]], 28), ([[4, 15], [4], [4]], 15), ([[4], [4], [4]], 15)])
    def test_the_last_row_is_as_tall_as_its_lines(self, tops, bottom):
        """But a line that begins in the first column may be a note close under the table, and is left out."""
        assert _end_of_row(_letters(tops), 0.0, 15.0, _edges(tops)) == bottom

    def test_rows_without_shading_between_the_stripes_stay_rows(self):
        """Two rows between two stripes are as tall as one of two lines: they are not made one."""
        text = convert(_statement(shaded=lambda index: index in (3, 6, 9)), "a.pdf").text

        assert "MOBILE DEPOSIT<br>" not in text and "NINA RIVAS<br>" not in text and "80.29<br>" not in text

    def test_a_title_under_the_last_row_is_no_line_of_it(self):
        """Lines as far apart as the rows of the table: what stands under a row is a row or a title of its own."""
        rows = [*_ROWS[:3], ("08/19", ["MOBILE DEPOSIT", "Second quarter"], "948.48"), *_ROWS[4:]]

        rows = [(date.replace("08/", "No. "), lines, amount) for date, lines, amount in rows]  # no list of transactions

        text = convert(_statement(rows, gap=15.0), "a.pdf").text

        assert "| Second quarter |" in text and "DEPOSIT Second" not in text and "DEPOSIT<br>Second" not in text

    @pytest.mark.parametrize(("tops", "bottom", "row_height", "one"), [
        pytest.param([[4], [4, 15]], 28, 15, True, id="one row"),
        pytest.param([[9.5], [4, 15]], 28, 15, True, id="a value centred beside two lines"),
        pytest.param([[4, 15], [4, 15]], 28, 15, False, id="every column has two"),
        pytest.param([[0.7], [0.7, 13]], 23, 15, False, id="as far apart as the text of two rows"),
        pytest.param([[4], [4, 18]], 31, 20, False, id="further apart than the lines of a text"),
        pytest.param([[4], [4, 15]], 28, 12, False, id="in the step of the rows"),
        pytest.param([[4], [4, 15], [], [], []], 28, 15, False, id="most columns are empty"),
    ])
    def test_a_band_is_one_row(self, tops, bottom, row_height, one):
        """Letters 9pt high, the tops of the lines of each column, in a band from 0 to `bottom`."""
        assert _is_one_row(_letters(tops), (0.0, float(bottom)), _edges(tops), row_height) is one


def _letters(tops: list[list[int]]) -> SimpleNamespace:
    """A page with a letter 9pt high at each of the tops given for each column of 50pt."""
    chars = [{"text": "a", "x0": 50.0 * column + 10, "x1": 50.0 * column + 15, "top": float(top), "bottom": top + 9.0}
             for column, lines in enumerate(tops) for top in lines]
    return SimpleNamespace(chars=chars, objects={"char": chars})


def _edges(tops: list[list[int]]) -> list[float]:
    return [50.0 * column for column in range(len(tops) + 1)]
