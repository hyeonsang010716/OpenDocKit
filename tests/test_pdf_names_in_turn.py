"""The names of the columns of a PDF table without a grid, set in the middle of columns wider than their amounts."""

from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert


_RIGHT = (300, 370, 440, 510)
_ROWS = [["Products", "12.7", "9.6", "8.8", "7.1"], ["Services", "2.4", "1.0", "0.3", "6.5"], ["Licences", "1.2", "1.1", "4.5", "3.9"]]
_BODY = "| Products | 12.7 | 9.6 | 8.8 | 7.1 |\n"


def _text(names: list[list], off: float = 24, lead: float = 11) -> str:
    """A page with the lines of `names` over the rows: a text for each column, its middle `off` before the right side of the amounts,
    or (middle, text)."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
    pdf.setFont("Helvetica", 9)
    y = 700.0
    for line in names:
        label, *others = line if len(line) == 5 else ["", *line]
        pdf.drawString(80, y, label)
        for place, name in enumerate(others):
            middle, text = name if isinstance(name, tuple) else (_RIGHT[place] - off, name)
            pdf.drawCentredString(middle, y, text)
        y -= lead
    for line, (label, *amounts) in enumerate(_ROWS):
        pdf.drawString(80, y - 3 - 13 * line, label)
        for right, amount in zip(_RIGHT, amounts, strict=True):
            pdf.drawRightString(right, y - 3 - 13 * line, amount)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def test_a_name_for_every_column_beside_its_amounts():
    assert _text([["2025", "Change", "2024", "Total"]]).startswith("| | 2025 | Change | 2024 | Total |\n| --- | --- | --- | --- | --- |\n" + _BODY)


def test_the_upper_lines_of_some_of_the_names():
    text = _text([[(276, "As a share"), (416, "As a share")], ["of sales", "Sales", "of cost", "Cost"]])
    assert text.startswith("| | As a share of sales | Sales | As a share of cost | Cost |\n")


@pytest.mark.parametrize(("title", "names"), [
    ((381, "Payment due by period"), ["Total", "Year 1", "Year 2", "Later"]),
    ((416, "Payment due by one of the periods"), ["Total", "Year 1", "Year 2", "Later"]),  # of all but the first
    ((381, "2025"), ["Americas", "Europe", "Japan", "Total"]),
    ((381, "Sales of the group by region"), ["Americas", "Europe", "Japan", "Total"]),
])
def test_a_title_of_the_columns_is_no_line_of_the_name_under_it(title: tuple, names: list[str]):
    text = _text([[title], names])
    assert text.count(title[1]) == 1
    assert title[1] + " " not in text
    assert all(f"| {name} |" in text or f">{name}</t" in text for name in names)


@pytest.mark.parametrize("names", [
    ["2025", "", "2024", "Total"],  # one missing
    [(250, "2025"), (335, "Change"), (416, "2024"), (575, "Total")],  # one far from its column
    [(276, "2025"), (325, "Change"), (380, "2024"), (486, "Total")],  # one over the column of another
])
def test_names_that_do_not_go_with_the_columns_stay_outside(names: list):
    text = _text([names])
    assert "| 2025 |" not in text
    assert _BODY in text


def test_the_upper_line_that_belongs_to_no_name_keeps_them_all_out():
    text = _text([[(300, "Paid by the state of the")], ["old", "new", "all", "Total"]])
    assert "| old |" not in text
    assert "old" in text


@pytest.mark.parametrize(("upper", "names"), [
    ([(346, "Fair value")], ["Level 1", "Level 2", "Level 3", "Carrying"]),  # over three of the four
    ([(276, "Actual"), (416, "Actual")], ["2025", "Change", "2025", "Change"]),  # each over the first of two
    ([(346, "Fair value"), (486, "Book")], ["Level 1", "Level 2", "Level 3", "value"]),  # beside the upper line of another name
])
def test_a_text_that_may_be_over_a_group_keeps_them_all_out(upper: list, names: list[str]):
    """Nothing is written under a name that may be wrong."""
    text = _text([upper, names])
    assert "| --- |" in text
    assert text.index(_BODY) < text.index("| --- |")
    assert all(name in text.split("| Products")[0] for name in names)


def test_the_upper_line_of_a_name_that_begins_with_a_small_letter():
    text = _text([[(416, "Number of employees at")], ["Sales", "Costs", "year end", "Debt"]])
    assert text.startswith("| | Sales | Costs | Number of employees at year end | Debt |\n")


@pytest.mark.parametrize("title", ["Net", "Group"])
def test_names_over_their_amounts_stay_under_a_title(title: str):
    """Names wider than the amounts need none of these rules, and a title that needs them does not take the names away."""
    text = _text([[(350, title)], ["Personnel costs", "Interest income", "Trading result", "Other results"]], off=20, lead=17)
    assert "| | Personnel costs | Interest income | Trading result | Other results |\n" in text


def test_a_group_over_names_that_all_begin_with_small_letters():
    text = _text([[(346, "Employees")], ["total", "male", "female", "Cost"]])
    assert "Employees male" not in text
    assert text.count("Employees") == 1


def test_names_found_without_these_rules_are_not_lost_with_a_line_over_a_full_row():
    """The upper row is read in turn, and the titles over two of its groups speak against it."""
    names = ["Personnel costs", "Interest income", "Trading result", "Other results"]
    text = _text([[(352, "Assets"), (492, "Income")], ["Net", "Gross", "Net", "Gross"], names], off=18, lead=12)
    assert all(name in text.split("| ---")[0].split("\n")[-2] for name in names)


def test_groups_of_three_columns_are_not_written_into_the_middle_one():
    from opendockit.extractors._pdf_names_above import _may_name_groups

    def piece(middle: float, text: str) -> list:
        return [(middle - 10, middle + 10, text)]

    names = [[], *([piece(100 * column, name)] for column, name in enumerate(["Cash", "Loans", "Other", "Fees", "Interest", "Trading"], start=1))]
    assert _may_name_groups(names, [2, 5], [piece(200, "Assets"), piece(500, "Income")])
    assert not _may_name_groups(names, [2, 4, 6], [piece(200, "As a share of"), piece(400, "As a share of"), piece(600, "As a share of")])
