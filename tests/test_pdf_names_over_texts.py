"""The names of the columns that stand over a PDF table without a grid whose rows have texts among their values."""

from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.extractors._pdf_names_above import _join_names_above


_AT = (60, 170, 300, 360)
_ROWS = [["Operating leases", "Other assets", "11,205", "10,234"], ["Finance leases", "Property and plant", "1,033", "1,069"],
         ["Short leases", "Other equipment", "2,238", "1,303"]]


def _text(names: list[list], rows: list[list[str]] = _ROWS) -> str:
    """A page with the lines of `names`, 11 points apart, over the rows; a cell of a line may be (x, text)."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(450, 600))
    pdf.setFont("Helvetica", 9)
    y = 540.0
    for lines, step in ((names, 11), (rows, 13)):
        for row in lines:
            for place, cell in enumerate(row):
                x, text = cell if isinstance(cell, tuple) else (_AT[place], cell)
                pdf.drawString(x, y, text)
            y -= step
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


_IN_TWO_LINES = [["", "Line of the", "Fiscal", "Fiscal"], ["", "statement", "2025", "2024"]]


def test_names_in_two_lines_over_a_column_of_texts():
    text = _text(_IN_TWO_LINES)
    assert text.startswith("| | Line of the statement | Fiscal 2025 | Fiscal 2024 |\n| --- | --- | --- | --- |\n| Operating leases | Other assets | 11,205 |")


def test_a_title_between_the_names_and_the_rows_is_a_row():
    text = _text([*_IN_TWO_LINES, ["Right-of-use assets:"]])
    assert "| --- | --- | --- | --- |\n| Right-of-use assets: | | | |\n| Operating leases |" in text


def test_a_column_of_texts_without_a_name_keeps_them_all_out():
    text = _text([["", "", (306, "Fiscal"), (366, "Fiscal")], ["", "", (294, "year 2025"), (354, "year 2024")]])
    assert "| Operating leases | Other assets | 11,205 | 10,234 |\n| --- |" in text


def test_a_name_set_with_its_words_apart_keeps_their_order():
    text = _text([["", (170, "Line"), (230, "Fiscal"), (300, "Fiscal")][:2] + [(215, "item"), (300, "Fiscal"), (360, "Fiscal")],
                  ["", "of the statement", "2025", "2024"]], [[row[0], row[1] + " of the group", *row[2:]] for row in _ROWS])
    assert "item Line" not in text


@pytest.mark.parametrize(("over", "named"), [
    ([["Santa Cruz - Santa Cruz", "02962", "Los Sauces - Neuquen", "0299"]], False),   # rows of the table that line up with no other
    ([["San Antonio - Rio Negro", "02934", "Ambrosio - Corrientes", "03782"], ["Santa Cruz - Santa Cruz", "02962", "Los Sauces - Neuquen", "0299"]],
     False),
    ([["Place", "Code", "Other place", "Its code"]], True),
])
def test_rows_of_the_table_over_it_are_not_its_names(over: list[list[str]], named: bool):
    spans = ((18, 150), (235, 262), (332, 470), (549, 575))

    def line(row: list[str], top: float) -> list[_Line]:
        return [_Line(top, top + 10, start, end, text, 10) for (start, end), text in zip(spans, row, strict=True)]

    rows = [["Tirol - Chaco", "03722", "Nogoya - Entre Rios", "03436"], ["Vilelas - Chaco", "0362", "Roca - Cordoba", "03385"]]
    lines = [line(row, 100 + 12 * place) for place, row in enumerate(rows)]
    table = _Table(top=100, text="", bottom=122, x0=18, x1=575, rows=[list(row) for row in rows], spans=spans, lines=lines)
    page = _Page(number=1, width=600, height=800, lines=[piece for place, row in enumerate(over) for piece in line(row, 100 - 12 * (len(over) - place))],
                 tables=[table], has_images=False, view=(0, 0, 600, 800))
    assert _join_names_above(page) is named
    assert table.rows == ([over[0], *rows] if named else rows)


@pytest.mark.parametrize("first", [["Kind of lease", "Line", "Amount", "Before"], ["Kind of lease", "Line", "2025", "2024"]])
def test_a_table_that_has_names_gets_no_others(first: list[str]):
    text = _text([["", "Office", "Rent", "Value"], ["", "of the city", "paid", "stated"]], [first, *_ROWS])
    assert " | ".join(first) + " |\n| Operating leases |" in text or "| " + " | ".join(first) + " |\n| --- |" in text
