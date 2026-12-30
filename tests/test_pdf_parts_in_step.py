"""Parts of a table without a grid that go on in the rows of the part above (`_pdf_parts_in_step`)."""

from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_names_above import _goes_on_in_kind


_AT = (60, 190, 270, 330, 390)
_NAMES = ["Plan", "Number", "Single", "Couple", "Family"]
_FIRST = [["Gold Classic", "NY-001", "1,110.23", "2,220.46", "3,164.15"], ["Gold Simple", "NY-002", "1,055.21", "2,110.42", "3,007.35"],
          ["Gold Extra", "NY-003", "1,049.23", "2,098.46", "2,990.30"]]
_SECOND = [["Silver Classic", "NY-004", "865.18", "1,730.36", "2,465.76"], ["Silver Simple", "NY-005", "870.11", "1,740.22", "2,479.81"],
           ["Silver Extra", "NY-006", "850.40", "1,700.80", "2,423.64"]]


def _text(rows: list, *, rules: tuple[int, ...] = ()) -> str:
    """A page of rows 13 points apart; a number between two is more space, a cell may be (x, text) or (x, text, size)."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(500, 600))
    y = 540.0
    for place, row in enumerate(rows):
        if place in rules:
            pdf.line(56, y - 3, 440, y - 3)
        if isinstance(row, int):
            y -= row
            continue
        y -= 13
        for column, cell in enumerate(row):
            x, text, size = (*cell, 9)[:3] if isinstance(cell, tuple) else (_AT[column], cell, 9)
            pdf.setFont("Helvetica", size)
            pdf.drawString(x, y, text)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def _tables(text: str) -> int:
    return text.count("\n| --- |")


def test_a_part_with_texts_among_its_values_goes_on_under_its_title():
    text = _text([_NAMES, *_FIRST, 6, ["Silver"], 3, *_SECOND])
    assert _tables(text) == 1
    assert "| Gold Extra | NY-003 | 1,049.23 | 2,098.46 | 2,990.30 |\n| Silver | | | | |\n| Silver Classic | NY-004 |" in text


def test_a_title_in_capitals_in_the_middle_of_the_first_column():
    text = _text([_NAMES, *_FIRST, 6, [(95, "SILVER")], 3, *_SECOND])
    assert _tables(text) == 1 and "\n| SILVER | | | | |\n" in text


@pytest.mark.parametrize("between", [
    [30],                                                          # more space, and nothing in it
    [60, ["Silver"], 40],                                          # a title far from both
    [12, ["Silver"], 8],                                           # further down than two rows and a title
    [6, [(60, "The plans of the second kind cost less than those above.")], 3],
    [6, [(60, "Silver", 14)], 3],                                 # a heading of the page
    [6, ["Table 2"], 3],
    [6, ["Silver"], 3, ["Plan", "Number", "Single", "Couple", "Family"]],
    [6, ["Silver"], 3, ["Plan", "Office", "Adults", "Pairs", "Homes"]],
    [6, ["Silver"], 3, ["Plan", "Office", "2024", "2025", "2026"]],
])
def test_what_does_not_go_on_stays_a_table_of_its_own(between: list):
    assert _tables(_text([_NAMES, *_FIRST, *between, *_SECOND])) == 2


def test_a_title_like_the_one_over_the_names_is_of_a_table_of_its_own():
    assert _tables(_text([["Gold"], 6, _NAMES, *_FIRST, 6, ["Silver"], 3, *_SECOND])) == 2


_LONG = "The plans of the first kind and what each costs"


@pytest.mark.parametrize("over, title", [
    ([_LONG], ["Silver"]),                                         # longer than the first column
    ([(60, "Gold", 10)], ["Silver"]),                              # a little larger
    ([(200, "GOLD")], [(75, "SILVER PLANS")]),                     # past the first column, in capitals as the other
    ([(100, "GOLD")], [(80, "SILVER PLANS")]),                     # in capitals about the same middle
])
def test_two_tables_without_names_under_titles_of_their_own(over: list, title: list):
    assert _tables(_text([over, 6, *_FIRST, 6, title, 3, *_SECOND])) == 2


def test_the_title_of_a_whole_table_with_names_is_none_of_its_first_part():
    text = _text([[_LONG], 6, _NAMES, *_FIRST, 6, ["Silver"], 3, *_SECOND])
    assert _tables(text) == 1 and "\n| Silver | | | | |\n| Silver Classic |" in text


def test_two_rules_between_the_parts():
    rows = [_NAMES, *_FIRST, 4, 4, ["Silver"], 3, *_SECOND]
    assert _tables(_text(rows, rules=(4, 5))) == 2 and _tables(_text(rows)) == 1


@pytest.mark.parametrize(("row", "goes_on"), [
    (["b", "text", "12"], True), (["b", "", "12"], True), (["b", "text", "-"], True),
    (["", "text", "12"], False), (["b", "text", "more"], False), (["b", "7", "12"], False), (["b", "text", ""], False),
    (["Year", "text", "2025"], False), (["Name", "Unit", "Price"], False),
])
def test_the_kinds_of_the_cells(row: list[str], goes_on: bool):
    assert _goes_on_in_kind([["Name", "Unit", "Price"], ["a", "kg", "10"]], row) is goes_on
