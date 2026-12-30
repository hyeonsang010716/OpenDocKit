"""Columns of a ruled table that nothing drawn parts, read from the figures in them."""

from io import BytesIO

import pytest
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert


_NAMES = ["Eosinophils", "Neutrophils", "Platelets", "Lymphocytes", "Monocytes", "Basophils"]


def _page(rows: list[list[tuple[float, str]]], rules: tuple[float, ...] = (60, 200, 520), titles: tuple[int, ...] = ()) -> bytes:
    """A table with a line round every row and at `rules`: each row is its texts with the place where they begin. A row whose
    number is in `titles` is ruled as the others."""
    file = BytesIO()
    pdf = Canvas(file, pagesize=(595, 842))
    pdf.setFont("Helvetica", 9)
    pdf.drawString(60, 760, "The results of the laboratory for the first visit of each patient are set out below.")
    top = 700
    for number, row in enumerate(rows):
        for x, text in row:
            pdf.drawString(x, top - 20 * number - 13, text)
    for number in range(len(rows) + 1):
        pdf.line(rules[0], top - 20 * number, rules[-1], top - 20 * number)
    for x in rules:
        pdf.line(x, top, x, top - 20 * len(rows))
    pdf.save()
    return file.getvalue()


def _text(rows, **how) -> str:
    return convert(_page(rows, **how), "a.pdf").text


def _rows(*columns: tuple[float, list[str]]) -> list[list[tuple[float, str]]]:
    """A row for each name, with a text of each column at its place."""
    return [[(70, name), *((x, texts[number]) for x, texts in columns if texts[number])] for number, name in enumerate(_NAMES)]


_FIRST = ["1,234", "210", "98", "4,410", "77", "12"]
_SECOND = ["6.9", "13.8", "4.1", "22.0", "1.7", "0.3"]


class TestColumnsOfValues:
    def test_two_columns_of_figures(self):
        text = _text(_rows((220, _FIRST), (350, _SECOND)))

        assert "| Neutrophils | 210 | 13.8 |" in text and "| Basophils | 12 | 0.3 |" in text

    def test_three_columns_of_figures(self):
        text = _text(_rows((220, _FIRST), (320, _SECOND), (430, _FIRST)))

        assert "| Neutrophils | 210 | 13.8 | 210 |" in text

    def test_figures_behind_names(self):
        words = ["high", "low", "normal", "raised", "in range", "not seen"]

        assert "| Platelets | normal | 4.1 |" in _text(_rows((220, words), (350, _SECOND)))

    def test_the_names_over_the_columns(self):
        rows = [[(70, "Cell"), (220, "Count"), (350, "Share")], *_rows((220, _FIRST), (350, _SECOND))]

        assert "| Cell | Count | Share |" in _text(rows)

    def test_a_cell_without_a_figure_on_one_side(self):
        text = _text(_rows((220, _FIRST), (350, [*_SECOND[:5], ""])))

        assert "| Monocytes | 77 | 1.7 |" in text and "| Basophils | 12 | |" in text

    def test_a_title_over_both_columns_is_one_cell(self):
        rows = [[(70, "Visit"), (220, "Measured at the first visit of the patient")], *_rows((220, _FIRST), (350, _SECOND))]

        text = _text(rows)

        assert '<th colspan="2">Measured at the first visit of the patient</th>' in text
        assert "<td>Neutrophils</td><td>210</td><td>13.8</td>" in text


class TestWhatIsLeftAlone:
    @pytest.mark.parametrize("sign", ["£", "$", "kr", "EUR"])
    def test_a_currency_before_its_amount(self, sign):
        assert f"| Neutrophils | {sign} 210 |" in _text(_rows((220, [sign] * 6), (300, _FIRST)))

    def test_a_number_before_what_it_counts(self):
        numbers, words = [f"{number}." for number in range(1, 7)], ["Berlin", "Hamburg", "Munich", "Cologne", "Essen", "Bremen"]

        assert "| Neutrophils | 2. Hamburg |" in _text(_rows((220, numbers), (260, words)))

    def test_a_mark_before_a_text(self):
        assert "| Neutrophils | - Hamburg |" in _text(_rows((220, ["-"] * 6), (260, ["Berlin", "Hamburg", "Munich", "Cologne", "Essen", "Bremen"])))

    def test_words_on_both_sides(self):
        words = ["high", "low", "normal", "raised", "in range", "not seen"]

        assert "| Neutrophils | low low |" in _text(_rows((220, words), (350, words)))

    def test_a_strip_that_is_narrow(self):
        """A space between the thousands, or between a figure and what belongs to it."""
        assert "| Neutrophils | 210 13.8 |" in _text(_rows((220, ["123", "210", "980", "441", "770", "120"]), (243, _SECOND)))

    def test_a_strip_in_few_rows(self):
        assert "| Neutrophils | 210 13.8 |" in _text(_rows((220, _FIRST), (350, [*_SECOND[:3], "", "", ""])))

    def test_three_rows(self):
        assert "| Neutrophils | 210 13.8 |" in _text(_rows((220, _FIRST), (350, _SECOND))[:3])

    def test_cells_of_two_lines(self):
        file = BytesIO()
        pdf = Canvas(file, pagesize=(595, 842))
        pdf.setFont("Helvetica", 9)
        for number, name in enumerate(_NAMES):
            y = 700 - 40 * number
            pdf.drawString(70, y - 13, name)
            for line in range(2):
                pdf.drawString(220, y - 13 - 12 * line, _FIRST[number])
                pdf.drawString(350, y - 13 - 12 * line, _SECOND[number])
        for number in range(7):
            pdf.line(60, 700 - 40 * number, 520, 700 - 40 * number)
        for x in (60, 200, 520):
            pdf.line(x, 700, x, 460)
        pdf.save()

        text = convert(file.getvalue(), "a.pdf").text

        assert "| Neutrophils | 210 | 13.8" not in text

    def test_a_frame_of_one_column(self):
        """The searches for a table without a grid read the list in it."""
        rows = [[(70, "Cell"), (220, "Count"), (350, "Share")], *_rows((220, _FIRST), (350, _SECOND))]

        assert "| Neutrophils | 210 | 13.8 |" in _text(rows, rules=(60, 520))
