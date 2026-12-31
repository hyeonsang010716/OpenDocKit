"""The first rows of a PDF table without a grid that were left between it and the names of its columns."""

from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_group_headers import _is_amount
from opendockit.extractors._pdf_model import _Line, _Table
from opendockit.extractors._pdf_rows_above import _amounts_of, _cells_of


_RIGHT = (300, 380, 460)
_NAMES = ["", "2025", "2024", "2023"]
_ROWS = [["Products", "112,887", "109,633", "108,803"], ["Services", "82,314", "71,050", "60,345"], ["Licences", "1,204", "1,100", "1,050"]]
_HEADER = "| | 2025 | 2024 | 2023 |\n| --- | --- | --- | --- |\n"


def _text(rows: list, indent: int = 0) -> str:
    """A page with `rows`: a list is one of the table, its amounts set at the right ('$|5' with the sign at the left of the column),
    a text one over its first column, which begins `indent` before the rows, and a number a gap."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
    pdf.setFont("Helvetica", 9)
    y = 700.0
    for row in rows:
        if isinstance(row, int):
            y -= row
            continue
        y -= 13
        if isinstance(row, str):
            pdf.drawString(80 - indent, y, row)
            continue
        pdf.drawString(80, y, row[0])
        for right, cell in zip(_RIGHT, row[1:], strict=True):
            sign, _, amount = cell.rpartition("|")
            pdf.drawRightString(right, y, amount)
            pdf.drawString(right - 55, y, sign)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def test_the_title_the_rows_are_indented_under():
    assert _text([_NAMES, "Gross margin:", *_ROWS], indent=14).startswith(_HEADER + "| Gross margin: | | | |\n| Products | 112,887 |")


def test_a_row_of_values_over_a_title():
    text = _text([_NAMES, ["Opening balance", "34,071 *", "", "158,452"], "INCOME", *_ROWS], indent=14)
    assert text.startswith(_HEADER + "| Opening balance | 34,071 * | | 158,452 |\n| INCOME | | | |\n| Products |")


def test_the_signs_of_a_row_left_over_the_table_are_in_the_cells_of_their_amounts():
    text = _text([_NAMES, ["Net income", "$|9,752", "$|4,332", ""], "Adjustments:", *_ROWS], indent=14)
    assert text.startswith(_HEADER + "| Net income | $ 9,752 | $ 4,332 | |\n| Adjustments: | | | |\n| Products |")


def test_several_rows_and_titles():
    text = _text([_NAMES, "Revenue:", ["Grants", "", "4,332", "2,796"], ["Gifts", "82", "", "60"], "Adjustments:", *_ROWS], indent=14)
    assert text.startswith(_HEADER + "| Revenue: | | | |\n| Grants | | 4,332 | 2,796 |\n| Gifts | 82 | | 60 |\n| Adjustments: | | | |\n")


@pytest.mark.parametrize("over", [
    ["Gross margin:"],  # no names at all
    ["The figures are those of the group and of the companies it held in the year.", "Gross margin:"],
    [_NAMES, 60, "Gross margin:"],  # far away
    [["", "2025", "", "2023"], "Gross margin:"],  # a column without a name
])
def test_without_names_the_rows_stay_where_they_were(over: list):
    text = _text([*over, *_ROWS], indent=14)
    assert "Gross margin:\n" in text
    assert "| Gross margin:" not in text
    assert "| Products | 112,887 | 109,633 | 108,803 |" in text


def test_a_currency_behind_its_amount_is_not_given_to_the_next():
    text = _text([_NAMES, ["Umsatz", "9.752 \u20ac", "", "2.796 \u20ac"], "Kosten:", *_ROWS], indent=14)
    assert "\u20ac 2.796" not in text


def test_a_table_over_another_keeps_its_rows():
    text = _text([_NAMES, *_ROWS, 30, "Costs:", *_ROWS], indent=14)
    assert text.count("| Products | 112,887 | 109,633 | 108,803 |") == 2


@pytest.mark.parametrize(("text", "is_amount"), [
    ("\u2014 %", True), ("-%", True), ("$ (155)", True), ("$(139,265)", True), ("$ \u2014", True), ("\u20ac -", True),
    ("$(000)", False), ("US$ (000)", False), ("(a)", False), ("$ (a)", False), ("% change", False), ("$ million", False), ("2024", False)])
def test_amounts(text: str, is_amount: bool):
    assert _is_amount(text) is is_amount


def test_a_row_with_one_value_is_no_line_of_the_names():
    rows = [["Closing", "4,071", "", ""], ["Opening", "71", "", "52"], ["Change", "n.m.", "", "5"]]
    text = _text([_NAMES, *rows, "Costs:", *_ROWS], indent=14)
    assert text.startswith(_HEADER + "| Closing | 4,071 | | |\n| Opening | 71 | | 52 |\n| Change | n.m. | | 5 |\n| Costs: | | | |\n| Products |")


def test_a_number_beside_a_text_may_be_of_the_names_or_of_the_rows():
    """Nothing is taken then."""
    text = _text([_NAMES, ["Closing", "4,071", "see text", ""], "Costs:", *_ROWS], indent=14)
    assert "2025 4,071" not in text
    assert "| Costs:" not in text
    assert text.count("4,071") == 1


def test_nothing_is_lost_when_the_names_are_refused():
    """Shares that rise in a row without a label may be names themselves."""
    text = _text([["", "First", "Second", "Third"], ["", "part", "part", "part"], ["2019", "5%", "12%", "30%"], "Revised:", *_ROWS], indent=14)
    for part in ("2019", "5%", "12%", "30%", "Revised:", "Products"):
        assert text.count(part) == 1


@pytest.mark.parametrize("title", ["3. Liabilities", "* Restated", "See note 4 below."])
def test_a_heading_or_a_note_among_the_rows_is_no_title_of_rows(title: str):
    text = _text([_NAMES, ["Opening", "71", "", "52"], title, *_ROWS], indent=14)
    assert "| " + title not in text
    assert text.count(title.lstrip("* ")) == 1


def test_a_title_that_ends_before_the_rows_begin():
    text = _text([_NAMES, ["Opening", "71", "", "52"], "Tax", *_ROWS], indent=20)
    assert text.startswith(_HEADER + "| Opening | 71 | | 52 |\n| Tax | | | |\n| Products |")


def test_the_unit_of_thousands_is_a_name():
    """'$(000)' under the years, which the wider forms of amounts are not to take."""
    text = _text([_NAMES, ["", "$(000)", "$(000)", "$(000)"], *_ROWS])
    assert text.startswith("| | 2025 $(000) | 2024 $(000) | 2023 $(000) |\n")


@pytest.mark.parametrize("names", [["Fund", "1 yr", "5 yr", "Since launch"], ["Outcome", "5 mg", "Placebo", "Mean change"],
                                   ["Region", "1Q", "2Q", "First half"], ["Customer", "30 d", "60 d", "More than 60 days"], ["Team", "1st", "2nd", "Final score"]])
@pytest.mark.parametrize("off", [12, 16])
def test_names_with_a_number_beside_a_label_stay_names(names: list[str], off: int):
    """Set in the middle of amounts that end at the right, the last name in two lines: the searches leave them over the table."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, 792))
    pdf.setFont("Helvetica", 9)
    *upper, lower = names[-1].split()
    for y, line in ((711, [*names[:-1], " ".join(upper)]), (700, ["", "", "", lower])):
        pdf.drawString(80, y, line[0])
        for right, name in zip(_RIGHT, line[1:], strict=True):
            pdf.drawCentredString(right - off, y, name)
    for line, row in enumerate(_ROWS):
        pdf.drawString(80, 686 - 13 * line, row[0])
        for right, amount in zip(_RIGHT, row[1:], strict=True):
            pdf.drawRightString(right, 686 - 13 * line, amount)
    pdf.save()
    text = convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text
    assert text.startswith("| " + " | ".join(names) + " |\n")


def test_amounts_with_signs_between_them_are_as_many():
    """'$ 9,752 $ 4,332 $' is one text where the sign of each column stands right behind the amount before it."""
    table = _Table(top=100, bottom=120, x0=50, x1=460, text="", spans=((50, 200), (260, 300), (340, 380), (420, 460)))
    assert _amounts_of(table, (250, 408, "$ 9,752 $ 4,332 $")) == [(260, 300, "$ 9,752"), (340, 380, "$ 4,332"), (408, 408, "$")]
    assert _amounts_of(table, (260, 460, "(8,123 ) $ (978) $ \u2014")) == [(260, 300, "(8,123 )"), (340, 380, "$ (978)"), (420, 460, "$ \u2014")]
    for text in ("$ 9,752 $", "9,752 4,332", "$ 9,752 of $ 4,332", "$ 9,752 $ 4,332 $ 2,796", "$ $ 9,752 $ 4,332", "$ 9,752 4,332 $ $"):
        assert _amounts_of(table, (250, 408, text)) == [(250, 408, text)]


@pytest.mark.parametrize("amounts", [["-300 \u20ac", "5,000 \u20ac", "40"], ["\u2014", "5,000 \u20ac", "6,000"], ["\u2014", "5,000 \u20ac", "6,000 \u20ac"]])
def test_a_sign_behind_an_amount_stays_there_after_a_minus_or_a_dash(amounts):
    table = _Table(top=100, bottom=120, x0=50, x1=460, text="", spans=((50, 200), (260, 300), (340, 380), (420, 460)))
    sides = [(50, 100), *table.spans[1:]]
    row = [_Line(top=90, bottom=99, x0=x0, x1=x1, text=text, size=9) for (x0, x1), text in zip(sides, ["Change", *amounts], strict=True)]
    cells = _cells_of(table, row)
    assert cells is not None and [cell.text for cell in cells[1:]] == amounts


def test_a_dash_before_the_first_sign_is_an_amount():
    row = [_Line(top=90, bottom=99, x0=x0, x1=x1, text=text, size=9) for x0, x1, text in ((50, 100, "Net sales"), (290, 380, "\u2014 $ 4,332"), (440, 460, "$ 7"))]
    table = _Table(top=100, bottom=120, x0=50, x1=460, text="", spans=((50, 200), (260, 300), (340, 380), (420, 460)))
    row[1].x0 = 270
    cells = _cells_of(table, row)
    assert cells is not None and [cell.text for cell in cells] == ["Net sales", "\u2014", "$ 4,332", "$ 7"]
