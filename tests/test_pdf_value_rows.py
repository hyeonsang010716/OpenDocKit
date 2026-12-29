"""Rows of a ruled table that nothing drawn parts, read from its values (`_pdf_value_rows`)."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert


_ROW = 14.0
_HEAD = ["Territory", "Accident", "Illness"]
_RATES = [["North", "30.31", "100.22"], ["South", "29.02", "91.07"], ["East", "25.69", "86.01"], ["West", "22.26", "77.81"]]


def _table(texts: list[tuple[float, float, str]], *, lines: int, widths: tuple[float, ...] = (110, 90, 90),
           head: list[str] | None = None, size: float = 10) -> bytes:
    """A PDF with a table of two ruled rows, its header and one row `lines` lines high, and unbroken rules between the
    columns. `texts` are the lines in that row as (column, line from the top, text)."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(500, 500))
    left, top = 40.0, 440.0
    edges = [left + sum(widths[:index]) for index in range(len(widths) + 1)]
    bottom = top - _ROW * (lines + 1) - 4
    pdf.setLineWidth(0.5)
    for y in (top, top - _ROW, bottom):
        pdf.line(edges[0], y, edges[-1], y)
    for x in edges:
        pdf.line(x, top, x, bottom)
    pdf.setFont("Helvetica", size)
    for x, text in zip(edges, _HEAD if head is None else head, strict=False):
        pdf.drawString(x + 5, top - _ROW + 4, text)
    for column, line, text in texts:
        pdf.drawString(edges[int(column)] + 5 + (column % 1) * 100, top - _ROW * (line + 2) + 2, text)
    pdf.drawString(left, bottom - 40, "The rates of the four territories are those filed for the coming year.")
    pdf.save()
    return buffer.getvalue()


def _cells(rows: list[list[str]]) -> list[tuple[float, float, str]]:
    return [(column, line, text) for line, row in enumerate(rows) for column, text in enumerate(row) if text]


def _text(data: bytes) -> str:
    return convert(data, "table.pdf", options=ConvertOptions(page_markers=False)).text


def _rows(data: bytes) -> list[str]:
    return [line for line in _text(data).splitlines() if line.startswith("|") and "---" not in line]


class TestRowsOfValues:
    def test_each_line_of_values_is_a_row(self):
        assert _rows(_table(_cells(_RATES), lines=4)) == [
            "| Territory | Accident | Illness |", "| North | 30.31 | 100.22 |", "| South | 29.02 | 91.07 |",
            "| East | 25.69 | 86.01 |", "| West | 22.26 | 77.81 |"]

    def test_a_value_that_is_missing_leaves_its_cell_empty(self):
        rows = [list(row) for row in _RATES]
        rows[1][2] = ""
        assert "| South | 29.02 | |" in _rows(_table(_cells(rows), lines=4))

    @pytest.mark.parametrize("none", ["N/A", "NA", "—"])
    def test_what_is_written_for_no_value_counts_as_one(self, none: str):
        rows = [[name, none, value] for name, _, value in _RATES]
        assert f"| East | {none} | 86.01 |" in _rows(_table(_cells(rows), lines=4))


class TestOneColumnOfValues:
    def test_names_at_the_left_of_values(self):
        rows = [[name, value] for name, value, _ in _RATES]
        assert _rows(_table(_cells(rows), lines=4, widths=(110, 90), head=["Territory", "Rate"])) == [
            "| Territory | Rate |", "| North | 30.31 |", "| South | 29.02 |", "| East | 25.69 |", "| West | 22.26 |"]

    def test_numbers_at_the_left_of_words(self):
        rows = [["1", "Name of the applicant"], ["2", "Place of birth"], ["3", "Nationality"]]
        assert len(_rows(_table(_cells(rows), lines=3, widths=(60, 200), head=["No.", "Field"]))) == 2

    def test_fewer_names_than_values(self):
        texts = [(0, 0, "North"), *((1, line, value) for line, value in enumerate(["30.31", "29.02", "25.69"]))]
        assert len(_rows(_table(texts, lines=3, widths=(110, 90), head=["Territory", "Rate"]))) == 2


class TestNamesOfTheRows:
    def test_a_title_without_values_is_a_row_of_its_own(self):
        rows = [["Coast:", "", ""], *_RATES[:2], ["Inland:", "", ""], *_RATES[2:]]
        assert _rows(_table(_cells(rows), lines=6))[1:] == [
            "| Coast: | | |", "| North | 30.31 | 100.22 |", "| South | 29.02 | 91.07 |", "| Inland: | | |",
            "| East | 25.69 | 86.01 |", "| West | 22.26 | 77.81 |"]

    @pytest.mark.parametrize("line", [1, 1.5, 2])
    def test_a_name_that_wrapped_stays_with_its_values(self, line: float):
        """The values stand beside the first line of the name, beside its last or between the two."""
        texts = [(0, 0, "North"), (1, 0, "30.31"), (2, 0, "100.22"), (0, 1, "South and the islands"), (0, 2, "before the coast"),
                 (1, line, "29.02"), (2, line, "91.07"), (0, 3, "East"), (1, 3, "25.69"), (2, 3, "86.01")]
        assert "South and the islands before the coast | 29.02 | 91.07" in _text(_table(texts, lines=4)).replace("<br>", " ")


class TestCellsThatStayWhole:
    def test_two_lines_are_an_estimate_over_its_error(self):
        rows = [["North", "0.84", "0.91"], ["", "(0.02)", "(0.03)"]]
        assert len(_rows(_table(_cells(rows), lines=2))) == 2

    def test_lists_of_words_side_by_side(self):
        rows = [["Denmark", "Iceland", "Poland"], ["Estonia", "Latvia", "Malta"], ["Finland", "Norway", "Spain"]]
        assert len(_rows(_table(_cells(rows), lines=3))) == 2

    def test_one_column_of_numbers_beside_words(self):
        rows = [["1.", "Name of the applicant", "to fill in"], ["2.", "Place of birth", "to fill in"], ["3.", "Nationality", "if any"]]
        assert len(_rows(_table(_cells(rows), lines=3))) == 2

    def test_a_text_out_of_step_with_the_values(self):
        texts = [*[(column, line, text) for column, line, text in _cells(_RATES) if column],
                 *[(0, line * 0.7, text) for line, text in enumerate(["Rates as", "filed for", "all of the", "four areas"])]]
        texts += [(3, line * 0.7, text) for line, text in enumerate(["See the", "note under", "the table", "below"])]
        assert len(_rows(_table(texts, lines=4, widths=(110, 90, 90, 90), head=[*_HEAD, "Remarks"]))) == 2

    def test_names_at_a_pitch_of_their_own(self):
        """The two sides of a balance sheet: the first names stand level with values, the later ones do not."""
        texts = [(column, line, text) for column, line, text in _cells(_RATES) if column]
        texts += [(0, line * 0.8, name) for line, name in enumerate(["Cash", "Stock", "Land", "Sum"])]
        assert len(_rows(_table(texts, lines=4))) == 2

    def test_two_columns_of_values_in_a_grid_of_empty_ones(self):
        """The cells would be many times as many as the lines of text."""
        rows = [["", *row[1:]] for row in _RATES]
        assert len(_rows(_table(_cells(rows), lines=4, widths=(90, 90, 90, *[4] * 40), head=["", "Accident", "Illness"]))) == 2
