"""Columns of a ruled table that nothing drawn parts, read from the figures in them."""

from html import unescape
from io import BytesIO

import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert
from opendockit.extractors import _pdf_value_columns


_NAMES = ["Eosinophils", "Neutrophils", "Platelets", "Lymphocytes", "Monocytes", "Basophils"]


def _page(rows: list[list[tuple[float, str]]], rules: tuple[float, ...] = (60, 200, 520),
          short: tuple[tuple[float, int, int], ...] = (), high: int = 20) -> bytes:
    """A table with a line round every row and at `rules`: each row is its texts with the place where they begin. A line of
    `short` stands at its place from one row to another."""
    file = BytesIO()
    pdf = Canvas(file, pagesize=(595, 842))
    pdf.setFont("Helvetica", 9)
    pdf.drawString(60, 760, "The results of the laboratory for the first visit of each patient are set out below.")
    top = 700
    for number, row in enumerate(rows):
        for x, text in row:
            pdf.drawString(x, top - high * number - 13, text)
    for number in range(len(rows) + 1):
        pdf.line(rules[0], top - high * number, rules[-1], top - high * number)
    for x in rules:
        pdf.line(x, top, x, top - high * len(rows))
    for x, first, last in short:
        pdf.line(x, top - high * first, x, top - high * last)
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


    def test_cells_too_near_to_one_strip_are_read_with_the_next(self):
        """A strip is judged by the text between it and its neighbours: figures, words, words."""
        words = ["high", "low", "normal", "raised", "in range", "not seen"]

        assert "| Neutrophils | 210 | low low |" in _text(_rows((220, _FIRST), (320, words), (430, words)))


    def test_a_strip_of_three_letters(self):
        assert "| Neutrophils | 21 | 13.8 |" in _text(_rows((220, ["12", "21", "98", "44", "77", "12"]), (256, _SECOND)))

    def test_a_row_without_figures(self):
        text = _text(_rows((220, [*_FIRST[:4], "", "12"]), (350, [*_SECOND[:4], "", "0.3"])))

        assert "| Monocytes | | |" in text

    def test_percentages_before_figures(self):
        assert "| Neutrophils | 13.8% | 210 |" in _text(_rows((220, [f"{share}%" for share in _SECOND]), (320, _FIRST)))

    @pytest.mark.parametrize("same", ["total", "0", "100"])
    def test_a_column_of_one_text(self, same):
        """Longer than a currency, or a figure."""
        assert f"| Neutrophils | {same} | 210 |" in _text(_rows((220, [same] * 6), (320, _FIRST)))

    def test_figures_before_words(self):
        codes, words = ["10115", "20095", "80331", "50667", "45127", "28195"], ["Berlin", "Hamburg", "Munich", "Cologne", "Essen", "Bremen"]

        assert "| Neutrophils | 20095 | Hamburg |" in _text(_rows((220, codes), (320, words)))

    def test_two_parts_of_a_table_have_one_edge(self):
        """The rows below are ruled otherwise and their figures are longer: with an edge of its own each part had other columns."""
        above = _rows((220, ["1", "2", "3", "4", "5", "6"]), (350, _SECOND))
        below = [[*row[1:]] for row in _rows((205, ["1,234,567,890"] * 6), (350, _SECOND))]

        text = _text([*above, *below], rules=(60, 520), short=((200, 0, 6),))

        assert text.count("<table>") == 1
        assert "<td>Neutrophils</td><td>2</td><td>13.8</td>" in text and '<td colspan="2">1,234,567,890</td><td>13.8</td>' in text


class TestNamesAndTitles:
    """What stands on one side of a strip is a value of that side, or the title of both."""

    _BODY = _rows((220, _FIRST), (350, _SECOND))

    def test_the_title_of_two_columns(self):
        """Written over one of them it would be missing over the other."""
        text = _text([[(265, "Women")], [(220, "n"), (350, "%")], *self._BODY])

        assert '<th colspan="2">Women</th>' in text and "<td>n</td><td>%</td>" in text

    def test_the_title_that_begins_with_the_first_column(self):
        text = _text([[(70, "Cell"), (220, "Women")], [(220, "n"), (350, "%")], *self._BODY])

        assert '<th colspan="2">Women</th>' in text

    @pytest.mark.parametrize("start", range(205, 330, 7))
    def test_a_title_whose_words_part_at_the_strip(self, start):
        text = _text([[(start, "Measured at the first visit")], *self._BODY])

        assert '<th colspan="2">Measured at the first visit</th>' in text

    def test_a_figure_that_ends_with_its_column(self):
        """Figures set to the right: a short one begins elsewhere, and ends with the others."""
        first = [(300 - stringWidth(text, "Helvetica", 9), text) for text in ["1,234", "2,210", "3,098", "4,410", "5", "6,012"]]
        rows = [[(70, name), first[number], *([(350, _SECOND[number])] if number != 4 else [])] for number, name in enumerate(_NAMES)]

        assert "| Monocytes | 5 | |" in _text(rows)

    def test_a_remark_between_the_rows(self):
        text = _text([*self._BODY[:3], [(70, "Second visit"), (380, "in part")], *self._BODY[3:]])

        assert '<td colspan="2">in part</td>' in text

    @pytest.mark.parametrize("rows", [(0, 1), (0, 3), (6, 7)])
    def test_a_line_that_other_rows_have(self, rows):
        """The edge between the columns is that line: with a second one beside it the figures stood under both names."""
        names = [(70, "Cell"), (220, "Count"), (350, "Share")]

        text = _text([names, *self._BODY], short=((338, *rows),))

        assert text.count("| --- | --- | --- |\n") == 1
        assert "| Cell | Count | Share |" in text and "| Neutrophils | 210 | 13.8 |" in text and "| Basophils | 12 | 0.3 |" in text


class TestWhatIsLeftAlone:
    @pytest.mark.parametrize("sign", ["\u00a3", "$", "\u20ac", "US$", "-\u20ac", "kr", "kr.", "Rs.", "S/.", "EUR", "-", "<", "("])
    def test_a_currency_before_its_amount(self, sign):
        assert f"| Neutrophils | {sign} 210 |" in unescape(_text(_rows((220, [sign] * 6), (300, _FIRST))))

    def test_two_currencies_in_one_column(self):
        text = _text(_rows((220, ["EUR", "USD", "EUR", "EUR", "USD", "USD"]), (300, _FIRST)))

        assert "| Neutrophils | USD 210 |" in text and "| Platelets | EUR 98 |" in text

    @pytest.mark.parametrize("sign", ["$", "kr"])
    def test_the_currency_of_the_second_column(self, sign):
        text = _text(_rows((220, [sign] * 6), (250, _FIRST), (350, [sign] * 6), (380, _SECOND)))

        assert f"| Neutrophils | {sign} 210 | {sign} 13.8 |" in text

    @pytest.mark.parametrize("unit", ["%", "mg", "EUR", "\u20ac"])
    def test_a_unit_behind_its_figure(self, unit):
        assert f"| Neutrophils | 13.8 {unit} |" in _text(_rows((220, _SECOND), (300, [unit] * 6)))

    @pytest.mark.parametrize("sign", ["\u00b1", "-", "<"])
    def test_a_sign_between_two_figures(self, sign):
        assert f"| Neutrophils | 210 {sign} 13.8 |" in unescape(_text(_rows((220, _FIRST), (270, [sign] * 6), (320, _SECOND))))

    def test_a_day_and_its_hour(self):
        days, hours = [f"0{number}.02.2024" for number in range(1, 7)], [f"1{number}:05" for number in range(6)]

        assert "| Neutrophils | 02.02.2024 11:05 |" in _text(_rows((220, days), (320, hours)))

    @pytest.mark.parametrize("numbers", [["1.1", "1.2", "1.3", "2.1", "2.2", "2.3"], ["(1)", "(2)", "(3)", "(4)", "(5)", "(6)"]])
    def test_the_number_of_a_clause(self, numbers):
        words = ["Berlin", "Hamburg", "Munich", "Cologne", "Essen", "Bremen"]

        assert f"| Neutrophils | {numbers[1]} Hamburg |" in _text(_rows((220, numbers), (260, words)))

    def test_a_table_of_very_many_cells(self, monkeypatch):
        monkeypatch.setattr(_pdf_value_columns, "_MAX_CELLS", 11)

        assert "| Neutrophils | 210 13.8 |" in _text(_rows((220, _FIRST), (350, _SECOND)))

    def test_a_number_before_what_it_counts(self):
        numbers, words = [f"{number}." for number in range(1, 7)], ["Berlin", "Hamburg", "Munich", "Cologne", "Essen", "Bremen"]

        assert "| Neutrophils | 2. Hamburg |" in _text(_rows((220, numbers), (260, words)))

    @pytest.mark.parametrize("mark", ["-", "\u2022", "\u00a7"])
    def test_a_mark_before_a_text(self, mark):
        assert f"| Neutrophils | {mark} Hamburg |" in _text(_rows((220, [mark] * 6), (260, ["Berlin", "Hamburg", "Munich", "Cologne", "Essen", "Bremen"])))

    def test_words_on_both_sides(self):
        words = ["high", "low", "normal", "raised", "in range", "not seen"]

        assert "| Neutrophils | low low |" in _text(_rows((220, words), (350, words)))

    def test_a_strip_that_is_narrow(self):
        """A space between the thousands, or between a figure and what belongs to it."""
        assert "| Neutrophils | 210 13.8 |" in _text(_rows((220, ["123", "210", "980", "441", "770", "120"]), (243, _SECOND)))

    def test_a_strip_in_few_rows(self):
        assert "| Neutrophils | 210 13.8 |" in _text(_rows((220, _FIRST), (350, [*_SECOND[:3], "", "", ""])))
        assert "| Neutrophils | 210 13.8 |" in _text(_rows((220, _FIRST), (350, [*_SECOND[:4], "", ""])))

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
                pdf.drawString(220, y - 13 - 12 * line, str(210 + number))
                pdf.drawString(350, y - 13 - 12 * line, str(13 + number))
        for number in range(7):
            pdf.line(60, 700 - 40 * number, 520, 700 - 40 * number)
        for x in (60, 200, 520):
            pdf.line(x, 700, x, 460)
        pdf.save()

        text = convert(file.getvalue(), "a.pdf").text

        assert "| Neutrophils | 211 14<br>211 14 |" in text

    def test_a_frame_of_one_column(self):
        """The searches for a table without a grid read the list in it whole, with the column of words too."""
        words = ["high", "low", "normal", "raised", "seldom", "none"]
        rows = [[(70, "Cell"), (200, "Level"), (320, "Count"), (430, "Share")], *_rows((200, words), (320, _FIRST), (430, _SECOND))]

        assert "| Neutrophils | low | 210 | 13.8 |" in _text(rows, rules=(60, 520))

    @pytest.mark.parametrize(("name", "parts"), [("Berlin", 6), ("\u05d1\u05e8\u05dc\u05d9\u05df", 0)])
    def test_a_language_read_from_the_right(self, monkeypatch, name, parts):
        """There the number of a list stands behind its text."""
        chars = [{"text": letter, "x0": x + 5 * place, "x1": x + 5 * place + 5, "top": 20 * row + 5, "bottom": 20 * row + 14}
                 for row in range(6) for x, text in ((210, name), (300, f"{row}21")) for place, letter in enumerate(text)]
        monkeypatch.setattr(_pdf_value_columns, "_text_by_middle", lambda page: ([(c["top"] + c["bottom"]) / 2 for c in chars], chars))

        assert len(_pdf_value_columns._parted(_pdf_value_columns._Texts(None), [(200, 20 * row, 500, 20 * row + 20) for row in range(6)], [200, 500])) == parts
