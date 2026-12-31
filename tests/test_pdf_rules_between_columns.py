"""A PDF table ruled across, with lines down only between the groups of its columns: what stands between them is no table."""

from io import BytesIO
from types import SimpleNamespace

import pytest
from reportlab.pdfgen import canvas

from opendockit import convert
from opendockit.extractors._pdf_open_tables import _without_parts_between_rules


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

    assert [_ROWS[1][0], "50.0 51.1", "52.2 53.3"] == _table(text)[0][:3]


def test_lines_without_text_beside_them_are_the_table():
    """Rules that run on into the margin are no sign of more columns."""
    rows = [["", *row[1:5]] for row in _ROWS]

    assert _table(_text([180, 230, 290, 340, 400], rows=rows)) == [row[1:] for row in rows]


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


def _grid(lines: list[tuple[float, float, float]], down: list[float], words: list[tuple[float, float, str]], top: float = 700,
          end: float = 600) -> list[list[str]]:
    """The first table of a page of rules across (left, right, y), lines down from `top` to `end` and words (x, y, text)."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    pdf.setFont("Times-Roman", 9)
    for left, right, y in lines:
        pdf.line(left, y, right, y)
    for x in down:
        pdf.line(x, top, x, end)
    for x, y, text in words:
        pdf.drawString(x, y, text)
    pdf.save()
    return _table(convert(buffer.getvalue(), "a.pdf").text)


def _values(columns: list[float], rows: int = 6, step: float = 16) -> list[tuple[float, float, str]]:
    return [(x, 689 - step * row, f"{row}{column}.5") for row in range(rows) for column, x in enumerate(columns)]


@pytest.mark.parametrize(("rules", "left_out"), [
    ([700, 684, 668, 652, 636, 620, 604], False),   # one at each line
    ([700, 684, 604], True), ([700, 684, 636, 604], True)])
def test_a_grid_with_a_rule_at_each_line_is_kept(rules, left_out):
    """A sheet printed with its grid: the rules between its rows run on past the columns that were found, so none is its own."""
    table = SimpleNamespace(bbox=(180, 100, 350, 196))
    page = SimpleNamespace(
        edges=[{"orientation": "h", "x0": 70, "x1": 520, "top": 800 - y} for y in rules],
        chars=[{"text": "5", "x0": x, "top": 104 + 16 * row, "bottom": 112 + 16 * row} for x in (80, 190, 270, 400) for row in range(6)])

    assert _without_parts_between_rules(page, [table]) == ([] if left_out else [table])


def test_a_form_of_two_rows_stays_a_table():
    words = [(x, y, text) for y, row in ((688, ("Order no", "Date", "Buyer", "Remarks")), (672, ("A-1001", "5 May", "Kim Ltd", "none")))
             for x, text in zip((80, 180, 280, 420), row, strict=True)]

    assert _grid([(70, 520, 700), (70, 520, 664)], [70, 170, 270, 370], words, end=664)[0][0] == "Order no<br>A-1001"


@pytest.mark.parametrize(("lines", "beside"), [
    ([(70, 520, 700), (70, 520, 760), (100, 420, 600)], [80, 400]),   # the second rule of the width is not at its end
    ([(70, 520, 600), (70, 520, 560), (100, 420, 700)], [80, 400]),   # nor at its top
    ([(70, 520, 700), (70, 520, 600), (180, 350, 684)], [80, 400]),   # a rule of its own
    ([(70, 520, 700), (70, 520, 600)], [80]),           # nothing at the right
    ([(70, 520, 700), (70, 520, 600)], [400]),          # nothing at the left
    ([(174, 356, 700), (174, 356, 600)], [80, 400])])   # the rules end at the table
def test_what_is_no_middle_stays_a_table(lines, beside):
    with_sides = [*_values([190, 270]), *_values(beside)]

    assert _grid(lines, [180, 260, 350], with_sides)[0] == ["00.5", "01.5"]


@pytest.mark.parametrize("off", [0, 1])
def test_the_rules_of_a_table_may_end_a_point_apart(off):
    rows = _grid([(70, 520, 700), (70, 520 + off, 600)], [180, 260, 350], [*_values([190, 270]), *_values([80, 400])])

    assert rows[0] == ["00.5", "00.5", "01.5", "01.5"] and len(rows) == 6


@pytest.mark.parametrize(("beside", "rows"), [(12, 6), (3, 12)])
def test_lines_out_of_step_are_none_of_the_rows(beside, rows):
    """More lines beside it than it has, or fewer: other text that stands there."""
    other = [(80, 689 - 96 / beside * line, "a line of its own") for line in range(beside)]
    rows_found = _grid([(70, 350, 700), (70, 350, 600)], [180, 260, 350], [*_values([190, 270], rows, 96 / rows), *other])

    assert rows_found[0] == ["00.5", "01.5"]
