"""Ruled tables that lie across each other are written once (`_pdf_overlapping_tables`)."""

from io import BytesIO
from itertools import pairwise

import pdfplumber
from pdfplumber.table import Table
import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_overlapping_tables import _one_table_for_each_text


_ROWS = [["Europe", "15.8", "16.2"], ["Latin America", "13.7", "12.7"], ["North America", "39.6", "36.6"], ["Asia Pacific", "10.8", "10.3"],
         ["Global Ventures", "6.7", "6.9"], ["Bottling", "13.2", "17.2"], ["Corporate", "0.2", "0.3"], ["Total", "100.0", "100.1"]]


def _convert(draw, *notes: tuple[float, float, str]) -> str:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(500, 500))
    pdf.setFont("Helvetica", 9)
    draw(pdf)
    for x, y, note in notes:
        pdf.drawString(x, y, note)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def _shaded(pdf) -> None:
    """Every other row shaded cell by cell; '%' beside the values of the first and the last row, unshaded in the first."""
    for at, row in enumerate(_ROWS):
        y = 440 - at * 14
        if at % 2 == 0:
            pdf.setFillGray(0.85)
            for left, right in ((40, 250), (250, 330), *(((330, 339), (339, 410), (410, 420)) if at else ((339, 410),))):
                pdf.rect(left, y - 4, right - left, 14, stroke=0, fill=1)
            pdf.setFillGray(0)
        pdf.drawString(44, y, row[0])
        for right, value in zip((328, 408), row[1:], strict=True):
            pdf.drawRightString(right, y, value)
            if at in (0, len(_ROWS) - 1):
                pdf.drawString(right + 2, y, "%")


def test_rows_shaded_to_different_widths_are_one_table():
    text = _convert(_shaded)
    assert text.count("\n| --- |") == 1
    assert "| Europe | 15.8 % | 16.2 % |" in text and "| North America | 39.6 | 36.6 |" in text and "| Total | 100.0 % | 100.1 % |" in text


def test_every_value_is_written_once():
    words = _convert(_shaded).replace("|", " ").split()
    assert [value for row in _ROWS for value in row[1:] if words.count(value) != 1] == []


def _tables(texts: list[tuple[float, float, str]], *grids: list[tuple]) -> list:
    """The step alone on tables given by their cells, on a page with `texts` at (x, top)."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(500, 500))
    pdf.setFont("Helvetica", 9)
    for x, top, text in texts:
        pdf.drawString(x, 500 - top - 8, text)
    pdf.save()
    page = pdfplumber.open(buffer).pages[0]
    return _one_table_for_each_text(page, [Table(page, cells) for cells in grids], lambda table: True)


def _cells(columns: list[float], rows: list[float]) -> list[tuple]:
    return [(left, top, right, bottom) for top, bottom in pairwise(rows) for left, right in pairwise(columns)]


def _texts(tables: list) -> list[list[list[str]]]:
    return [table.extract() for table in tables]


_NAMES = [(44, 102, "Name"), (104, 102, "First"), (164, 102, "Second"), (44, 122, "Rent"), (104, 122, "10"), (164, 122, "20")]


def test_tables_that_share_a_column_are_one():
    tables = _tables(_NAMES, _cells([40, 100, 160], [100, 120, 140]), _cells([100, 160, 220], [100, 120, 140]))
    assert _texts(tables) == [[["Name", "First", "Second"], ["Rent", "10", "20"]]]


def test_a_cell_over_two_columns_stays_one():
    texts = [(44, 102, "Name"), (120, 102, "Amounts in total"), *_NAMES[3:], (44, 142, "Tax"), (104, 142, "11"), (164, 142, "21"),
             (44, 162, "Fees"), (104, 162, "12"), (164, 162, "22")]
    rows = [120, 140, 160, 180]
    tables = _tables(texts, _cells([40, 100, 160], rows), [(100, 100, 220, 120), *_cells([100, 160, 220], rows)])
    assert _texts(tables) == [[["Name", "Amounts in total", None], ["Rent", "10", "20"], ["Tax", "11", "21"], ["Fees", "12", "22"]]]


def test_tables_that_cannot_be_joined_stay_as_they_were():
    """The rows of the second go through the text of the first: without what they share, one would lose its header."""
    texts = [*_NAMES, (224, 106, "Third"), (224, 128, "30")]
    grids = _cells([40, 100, 160, 220], [100, 120, 140]), _cells([160, 220, 280], [100, 106, 118, 126, 140])
    assert [table.cells for table in _tables(texts, *grids)] == list(grids)


def test_a_table_within_another_and_tables_side_by_side_are_left_alone():
    within = _cells([40, 220], [100, 140]), _cells([100, 160, 220], [100, 120, 140])
    beside = _cells([40, 100, 160], [100, 120, 140]), _cells([160, 190, 220], [100, 120, 140])
    for grids in (within, beside):
        tables = _tables(_NAMES, *grids)
        assert len(tables) == 2


def test_the_lines_of_a_drawing_across_its_labels_are_left_alone():
    texts = [(80, 102, "Population"), (80, 122, "Households"), (150, 102, "Projection"), (150, 122, "Statistics")]
    grids = _cells([40, 100, 170], [100, 120, 140]), _cells([100, 170, 240], [100, 120, 140])
    tables = _tables(texts, *grids)
    assert [table.bbox for table in tables] == [(40, 100, 170, 140), (100, 100, 240, 140)]


def test_a_text_across_the_side_of_the_whole_is_not_cut():
    """'see' begins within the table and ends past it, in a row whose shading ends before it."""
    text = _convert(_shaded, (415, 426, "see"))
    assert "see" in text.replace("|", " ").split()


def test_the_side_is_moved_past_the_sign_of_an_amount():
    texts = [*_NAMES[:5], (164, 122, "20"), (44, 142, "Tax"), (104, 142, "11"), (207, 142, "58%")]
    tables = _tables(texts, _cells([40, 100, 160], [100, 120, 140, 160]), _cells([100, 160, 218], [100, 120, 140, 160]))
    assert _texts(tables)[0][-1] == ["Tax", "11", "58%"] and len(tables) == 1


@pytest.mark.parametrize(("sign", "at", "row"), [
    ("%", 128, ["Rent", "10%", "20"]), ("%", 155, ["Rent", "10", "%20"]), ("$", 140, ["Rent", "10", "$20"])])
def test_a_sign_goes_to_its_amount(sign, at, row):
    """'% 20' is how a page read from the right has it."""
    texts = [(44, 102, "Name"), (104, 102, "First"), (164, 102, "Second"), (44, 122, "Rent"), (114, 122, "10"), (164, 122, "20"), (at, 122, sign)]
    tables = _tables(texts, _cells([40, 100, 126, 163], [100, 120, 140]), _cells([126, 163, 220], [100, 120, 140]))
    assert [cell.replace(" ", "") for cell in tables[0].extract()[-1]] == row


def test_a_column_of_units_beside_names_stays():
    texts = [(44, 102, "Rate"), (120, 102, "%"), (164, 102, "20"), (44, 122, "Yield"), (120, 122, "%"), (164, 122, "30")]
    tables = _tables(texts, _cells([40, 100, 150], [100, 120, 140]), _cells([100, 150, 220], [100, 120, 140]))
    assert _texts(tables) == [[["Rate", "%", "20"], ["Yield", "%", "30"]]]


def test_tables_about_a_third_are_left_alone():
    grids = _cells([40, 100, 160], [100, 120, 140]), _cells([100, 160, 220], [100, 120, 140]), _cells([102, 130, 158], [102, 119, 138])
    assert len(_tables(_NAMES, *grids)) == 3
