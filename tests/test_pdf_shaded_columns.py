"""Pinned for docs/decisions/pdf-cells.md: a shaded group of the columns of a table without a grid is no table of its own
(`_pdf_shaded_columns._goes_on_beside`)."""

from __future__ import annotations

from io import BytesIO
from itertools import pairwise

import pytest

from opendockit import convert


_ROWS = [("", "9M 2025", "% Change", "", "Q3 2025", "% Change", ""), ("", "$m", "Actual", "CER", "$m", "Actual", "CER"),
         ("Product sales", "41,035", "9", "9", "14,365", "11", "9"), ("Alliance revenue", "2,108", "41", "40", "815", "46", "44"),
         ("Collaboration", "93", "(14)", "(15)", "11", "(81)", "(82)"), ("Total revenue", "43,236", "10", "11", "15,191", "12", "10"),
         ("Earnings a share", "5.10", "43", "42", "1.64", "n/m", "n/m")]
_EDGES = [50, 190, 250, 300, 350, 420, 470, 520]
_TOP, _STEP = 700, 16


def _convert(rows, shaded: range, *, cell_rules: bool = False, edges=_EDGES, more=None) -> str:
    """The rows as text in columns (figures to the right of theirs), the cells of the columns `shaded` on a ground,
    with `cell_rules` a rule under each cell."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    pdf.setFont("Helvetica", 10)
    pdf.drawString(50, 760, "Results of the company for the first nine months of the year and for the third quarter of it")
    for number, row in enumerate(rows):
        y = _TOP - number * _STEP
        pdf.setFillGray(0.93)
        for column in shaded:
            pdf.rect(edges[column], y - 4, edges[column + 1] - edges[column], _STEP, stroke=0, fill=1)
        pdf.setFillGray(0)
        if cell_rules:
            for left, right in pairwise(edges):
                pdf.rect(left, y - 4.25, right - left, 0.5, stroke=0, fill=1)
        for column, cell in enumerate(row):
            if column and cell:
                pdf.drawRightString(edges[column + 1] - 6, y, cell)
            elif cell:
                pdf.drawString(edges[column] + 2, y, cell)
    if more:
        more(pdf)
    pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _has_row(text: str, *cells: str) -> bool:
    return f"| {' | '.join(cells)} |" in text


class TestAShadedGroupOfColumns:
    @pytest.mark.parametrize("shaded", [range(4, 7), range(2, 4), range(5, 7)])
    def test_the_figures_on_a_ground_keep_the_names_of_their_rows(self, shaded):
        text = _convert(_ROWS, shaded)

        assert all(_has_row(text, *row) for row in _ROWS[2:])

    def test_a_ground_under_the_names_keeps_the_values_behind_it(self):
        text = _convert(_ROWS, range(4))

        assert all(_has_row(text, *row) for row in _ROWS[2:])

    def test_names_alone_before_the_ground_are_its_names_where_the_rules_run_on(self):
        text = _convert(_ROWS, range(1, 4), cell_rules=True)

        assert all(_has_row(text, *row) for row in _ROWS[2:])

    def test_signs_for_no_value_are_values(self):
        rows = [*_ROWS[:2], *((*row[:4], "-", "n/m", "n/a") if number % 2 else row for number, row in enumerate(_ROWS[2:]))]

        text = _convert(rows, range(4, 7))

        assert all(_has_row(text, *row) for row in rows[2:])


class TestTablesOfTheirOwn:
    def test_two_tables_side_by_side_stay_two(self):
        rows = [("", "2024", "2025", "", "2024", "2025"), ("Sales", "11", "12", "Bonds", "31", "32"),
                ("Costs", "13", "14", "Shares", "33", "34"), ("Taxes", "15", "16", "Cash", "35", "36"),
                ("Result", "17", "18", "Total", "37", "38")]

        text = _convert(rows, range(3, 6), edges=[50, 130, 190, 250, 340, 400, 460])

        assert _has_row(text, "Bonds", "31", "32") and not _has_row(text, *rows[1])

    @pytest.mark.parametrize("names", [("2021", "2022", "2023", "2024", "2025"), ("5", "4", "3", "2", "1"),
                                       ("01/03/2025", "01/04/2025", "01/05/2025", "01/06/2025", "01/07/2025")])
    @pytest.mark.parametrize("shaded", [range(3, 6), range(3)])
    def test_names_that_are_numbers_are_names(self, names, shaded):
        items = [("Sales", "110", "103"), ("Costs", "139", "114"), ("Taxes", "115", "116"), ("Other", "127", "91"), ("Result", "137", "128")]
        numbered = [(name, *values) for name, values in zip(names, (("31", "52"), ("43", "34"), ("25", "46"), ("37", "28"), ("39", "40")), strict=True)]
        rows = [("Item", "Q1", "Q2", "Date", "Units", "Price"), *((*left, *right) for left, right in zip(items, numbered, strict=True))]

        text = _convert(rows, shaded, edges=[50, 130, 190, 250, 340, 400, 460])

        assert not any(_has_row(text, *row) for row in rows) and _has_row(text, *numbered[1]) and _has_row(text, *items[1])

    def test_text_in_step_with_the_rows_is_not_their_names(self):
        rows = [(None, *row[4:6]) for row in _ROWS[1:]]
        lines = ["The company sold more in the", "quarter than in any other of", "the years before it, and its", "earnings rose by as much as",
                 "the board had said in spring.", "The next report is in March."]

        def beside(pdf):
            for number, line in enumerate(lines):
                pdf.drawString(50, _TOP - number * _STEP, line)

        text = _convert(rows, range(1, 3), edges=[50, 210, 280, 350], more=beside)

        assert _has_row(text, "14,365", "11") and not any(line in row for line in lines for row in text.split("\n") if row.startswith("|"))
