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


_IN_TWO_LINES = [["", (176, "Line of the"), (314, "Fiscal"), (374, "Fiscal")], ["", (180, "statement"), (316, "2025"), (376, "2024")]]


def test_names_in_two_lines_over_a_column_of_texts():
    text = _text(_IN_TWO_LINES)
    assert text.startswith("| | Line of the statement | Fiscal 2025 | Fiscal 2024 |\n| --- | --- | --- | --- |\n| Operating leases | Other assets | 11,205 |")


def test_a_title_between_the_names_and_the_rows_is_a_row():
    text = _text([*_IN_TWO_LINES, ["Right-of-use assets:"]])
    assert "| --- | --- | --- | --- |\n| Right-of-use assets: | | | |\n| Operating leases |" in text


def test_a_column_of_texts_without_a_name_keeps_them_all_out():
    text = _text([["", "", (306, "Fiscal"), (366, "Fiscal")], ["", "", (294, "year 2025"), (354, "year 2024")]])
    assert "| Operating leases | Other assets | 11,205 | 10,234 |\n| --- |" in text


_SPANS = ((18, 150), (235, 262), (332, 470), (549, 575))
_CODES = [["Tirol - Chaco", "03722", "Nogoya - Entre Rios", "03436"], ["Vilelas - Chaco", "0362", "Roca - Cordoba", "03385"]]


def _line(row: list[str], top: float) -> list[_Line]:
    return [_Line(top, top + 10, start, end, text, 10) for (start, end), text in zip(_SPANS, row, strict=True)]


def _page(over: list[list[_Line]]) -> tuple[_Page, _Table]:
    """A page with these rows of lines over a table of two rows."""
    table = _Table(top=100, text="", bottom=122, x0=18, x1=575, rows=[list(row) for row in _CODES], spans=_SPANS,
                   lines=[_line(row, 100 + 12 * place) for place, row in enumerate(_CODES)])
    return _Page(number=1, width=600, height=800, lines=[line for row in over for line in row], tables=[table], has_images=False,
                 view=(0, 0, 600, 800)), table


@pytest.mark.parametrize(("over", "named"), [
    ([["Santa Cruz - Santa Cruz", "02962", "Los Sauces - Neuquen", "0299"]], False),   # rows of the table that line up with no other
    ([["San Antonio - Rio Negro", "02934", "Ambrosio - Corrientes", "03782"], ["Santa Cruz - Santa Cruz", "02962", "Los Sauces - Neuquen", "0299"]],
     False),
    ([["Place", "Code", "Other place", "Its code"]], True),
])
def test_rows_of_the_table_over_it_are_not_its_names(over: list[list[str]], named: bool):
    page, table = _page([_line(row, 100 - 12 * (len(over) - place)) for place, row in enumerate(over)])
    assert _join_names_above(page) is named
    assert table.rows == ([over[0], *_CODES] if named else _CODES)


def test_a_name_set_with_its_words_apart_keeps_their_order():
    """Each word is a line of its own, as the letters of a name spread over a wide column are."""
    names = _line(["", "Code", "Other place", "Its code"], 88)[1:]
    page, table = _page([[*names, *(_Line(88, 98, start, start + 20, text, 10) for start, text in ((20, "Name"), (60, "of"), (100, "place")))]])
    assert _join_names_above(page) and table.rows[0] == ["Name of place", "Code", "Other place", "Its code"]


def test_the_text_of_the_column_of_the_page_beside_the_names_is_none():
    names = _line(["", "Code", "Other place", "Its code"], 88)[1:]
    page, table = _page([[*names, _Line(88.6, 98.6, 18, 100, "[27] All you need is a good start,", 10), _Line(88, 98, 120, 145, "Place", 10)]])
    assert not _join_names_above(page) and table.rows == _CODES


@pytest.mark.parametrize("over", [["Trade", "Unit", "Pieces"], ["Berg", "Office", "Paris"]])
@pytest.mark.parametrize("beside", [3, 6, 10])
def test_a_table_that_has_names_keeps_them_as_its_header(over: list[str], beside: int):
    text = _text([["", *((x + beside, name) for x, name in zip(_AT[1:], over, strict=True))], ["Part", "name", "price", "stock"]])
    assert "| Part | name | price | stock |\n| --- |" in text
