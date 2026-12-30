"""A PDF table ruled across, with lines down only between the groups of its columns: what stands between them is no table."""

from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import convert


_COLUMNS = [75, 190, 240, 300, 350, 470]
_ROWS = [["Method", "SA", "CC", "DS", "CSR", "All"], ["Base", "50.0", "51.1", "52.2", "53.3", "54.4"],
         ["Large one", "60.0", "61.1", "62.2", "63.3", "64.4"], ["Without it", "70.0", "71.1", "72.2", "73.3", "74.4"]]


def _text(down: list[float], *, right: float = 520, rows: list[list[str]] = _ROWS, boxes: bool = False) -> str:
    """The table with a rule over its header (12 points above the lines down), one under it and one at its end."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    pdf.setFont("Times-Roman", 9)
    pdf.drawString(70, 760, "The results of the study are given in the table below, and the text goes on after it.")
    for index, row in enumerate(rows):
        for x, cell in zip(_COLUMNS, row, strict=False):
            pdf.drawString(x, 697 - 14 * index, cell)
    end = 692 - 14 * (len(rows) - 1)
    for y in (718, 692, end):
        pdf.line(70, y, right, y)
    for x in down:
        pdf.line(x, 706, x, end)
    if boxes:
        for index in range(1, len(rows)):
            pdf.line(down[0], 692 - 14 * index, down[-1], 692 - 14 * index)
    pdf.drawString(70, end - 30, "The text goes on here with what the table says and what is left out of it.")
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf").text


def _table(text: str) -> list[list[str]]:
    rows = [line for line in text.splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows if "---" not in row]


@pytest.mark.parametrize("down", [[180, 290, 400], [180, 400], [180, 290]])
def test_the_values_of_a_group_stand_under_their_names(down):
    """The two groups were a table of their own, with '50.0 51.1' in a cell, and the rows had empty cells there."""
    assert _table(_text(down)) == _ROWS


def test_a_table_closed_at_one_side_is_read_whole_too():
    rows = [row[:5] for row in _ROWS]

    assert _table(_text([180, 290, 400], right=400, rows=rows)) == rows


def test_a_grid_with_rules_of_its_own_stays_a_table():
    """The cells of a chart that shades a grid stand between the rules of the figure too."""
    text = _text([180, 290, 400], boxes=True)

    assert ["50.0 51.1", "52.2 53.3"] in _table(text)


def test_lines_without_text_beside_them_are_the_table():
    """Rules that run on into the margin are no sign of more columns."""
    rows = [["", *row[1:5]] for row in _ROWS]

    assert _table(_text([180, 230, 290, 340, 400], rows=rows)) == [row[1:] for row in rows[1:]]


def test_cells_of_several_lines_beside_a_label_stay_cells():
    """The items of a form stand in cells of a few lines, with the label of each at the middle of its height."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    pdf.setFont("Times-Roman", 9)
    for y in (700, 600):
        pdf.line(70, y, 520, y)
    for x in (180, 350, 520):
        pdf.line(x, 700, x, 600)
    pdf.drawString(75, 646, "How it is taught")
    for index in range(6):
        pdf.drawString(190, 686 - 15 * index, f"Part {index} of the course")
        pdf.drawString(360, 686 - 15 * index, f"Hours of part {index}")
    pdf.save()
    text = convert(buffer.getvalue(), "a.pdf").text

    cell, hours = _table(text)[0]
    assert cell.count("<br>") == hours.count("<br>") == 5
