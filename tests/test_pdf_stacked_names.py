"""The names of columns that stand in the middle of a row as high as the longest of them, each in its own number of lines."""

import io

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.extractors._pdf_stacked_names import _stacked_names_over


_HEIGHT = 792
_SIDES = (200, 280, 360, 440, 520)
_ROWS = [["Alpha", "12.5", "21.6", "30.6", "1.1"], ["Beta", "20.6", "30.7", "26.0", "1.2"], ["Gamma", "12.2", "34.7", "16.8", "1.3"], ["Delta", "19.3", "32.0", "21.3", "1.4"]]
_STACKS = [["Calendar", "Quarter"], ["Earned Exposures"], ["Paid Losses", "& DCCE"], ["Total Paid", "including", "Prior Years"], ["Severity"]]
_HEADER = "| Calendar Quarter | Earned Exposures | Paid Losses & DCCE | Total Paid including Prior Years | Severity |\n| --- | --- | --- | --- | --- |\n| Alpha | 12.5 |"


def _read(stacks, *texts, off=(0, 0, 0, 0, 0), middle=75):
    """A page with a grid of values from 100 down, names beside it, and over each column its lines around one height."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, _HEIGHT))
    pdf.setFont("Helvetica", 7)
    pdf.grid(_SIDES, [_HEIGHT - 100 - 14 * number for number in range(len(_ROWS) + 1)])
    for number, (name, *values) in enumerate(_ROWS):
        y = _HEIGHT - 110 - 14 * number
        pdf.drawString(120, y, name)
        for side, value in zip(_SIDES, values, strict=False):
            pdf.drawRightString(side + 76, y, value)
    for x, lines, down in zip((132, 240, 320, 400, 480), stacks, off, strict=True):
        for number, line in enumerate(lines):
            pdf.drawCentredString(x, _HEIGHT - (middle + down + 2.5 + 8 * (number - (len(lines) - 1) / 2)), line)
    for x, y, text in texts:
        pdf.drawCentredString(x, _HEIGHT - y, text)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def test_each_name_is_read_in_its_own_lines():
    assert _read(_STACKS).startswith(_HEADER)


def test_a_title_over_some_of_them_stays_over_the_table():
    text = _read(_STACKS, (400, 50, "Rolling four quarters"))
    assert "Rolling four quarters" in text.split("|")[0] and _HEADER in text


@pytest.mark.parametrize("change", [
    {"stacks": [*_STACKS[:2], [], *_STACKS[3:]]},  # a column without a name
    {"middle": 45},  # too far over the table
])
def test_names_of_some_columns_or_far_away_stay_where_they_were(change):
    text = _read(**{"stacks": _STACKS, **change})
    assert "| Calendar Quarter |" not in text and "Severity" in text and "Prior Years" in text


def _over(*stacks, parts=None):
    """What is found over a table at 100 with a column for each stack, a stack being the (top, text) of its lines."""
    spans = tuple((100.0 * column, 100.0 * column + 60) for column in range(len(stacks)))
    lines = [_Line(top=top, bottom=top + 8, x0=100.0 * column + 5, x1=100.0 * column + 50, text=text, size=8, parts=(parts or {}).get(text, ()))
             for column, stack in enumerate(stacks) for top, text in stack]
    row = [_Line(top=100, bottom=108, x0=0, x1=60, text="Alpha", size=8)]
    page = _Page(number=1, width=600, height=800, lines=lines, tables=[], has_images=False, view=(0, 0, 600, 800))
    return _stacked_names_over(page, _Table(top=100, bottom=120, x0=0, x1=spans[-1][1], text="", spans=spans, lines=[row]))


def test_all_names_have_their_middle_at_one_height():
    names = [[(80, "Year")], [(80, "Exposures")], [(76, "Paid"), (84, "Losses")], [(72, "Total"), (80, "of the"), (88, "Year")]]
    found = _over(*names)
    assert found is not None and found[0] == ["Year", "Exposures", "Paid Losses", "Total of the Year"] and len(found[1]) == 7
    assert _over(*names[:3], [(75, "Total"), (83, "of the"), (91, "Year")]) is None
    # as many lines in each is the header the search row by row reads
    assert _over([(80, "Year")], [(80, "Exposures")], [(80, "Losses")], [(80, "Total")]) is None


def test_most_names_have_the_middle_that_counts():
    assert _over([(80, "Year")], [(70, "Exposures")], [(76, "Paid"), (84, "Losses")], [(66, "Total"), (74, "of the"), (82, "Year")]) is None


def test_a_line_that_is_a_name_in_part_alone_is_left_whole():
    names = [[(80, "Year")], [(80, "Exposures")], [(76, "Paid"), (84, "Losses")], [(72, "Total"), (80, "of the"), (88, "Year")]]
    assert _over(*names) is not None
    assert _over(*names, parts={"Exposures": ((105, 150, "Exposures"), (166, 184, "note"))}) is None


def test_a_title_right_over_a_name_is_left_out_of_it():
    found = _over([(80, "Year")], [(68, "Quarterly"), (80, "Exposures")], [(76, "Paid"), (84, "Losses")], [(72, "Total"), (80, "of the"), (88, "Year")])
    assert found is not None and found[0][1] == "Exposures"
