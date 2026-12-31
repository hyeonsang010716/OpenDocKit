"""The names of the columns that stand without a fill over a table whose rows are shaded in turn, as the statements of a company set them."""

from dataclasses import replace
import io

from PIL import Image
import pytest
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_continued_tables import _starts_with_own_header
from opendockit.extractors._pdf_model import _Table
from opendockit.extractors._pdf_names_over_cells import _may_lack_names


_HEIGHT = 792
_ROW = 13
# the label, then for each year a column for the sign of the currency and one for the amount
_SIDES = (50, 300, 312, 380, 392, 460)
_YEARS = [(50, "In millions"), (340, "2024"), (420, "2023")]
_ROWS = [["Land", "$", "9,060", "$", "9,027"], ["Buildings", "", "19,220", "", "18,530"], ["Furniture", "", "12,410", "", "11,870"],
         ["Leasehold", "", "2,130", "", "2,040"]]
_HEADER = "| In millions | | 2024 | | 2023 |\n| --- | --- | --- | --- | --- |\n"
_FIRST = "| Land | $ | 9,060 | $ | 9,027 |\n"
_PLAIN_SIDES = (50, 200, 280, 360, 440)
_PLAIN = [["Consolidated", "2 %", "11 %", "3 %"], ["Europe", "1 %", "17 %", "1 %"], ["Latin America", "3 %", "21 %", "11 %"], ["Asia", "2 %", "4 %", "2 %"]]


def _line(pdf, y, cells, size=8):
    """A line of texts at the height `y` from the top, each as (x, text)."""
    pdf.setFont("Helvetica", size)
    pdf.setFillGray(0)
    for x, text in cells:
        pdf.drawString(x, _HEIGHT - y - 9, text)


def _table(pdf, y, rows, sides=_SIDES, height=_ROW):
    """Rows whose first and every second one have their cells filled, from the height `y` on."""
    for number, row in enumerate(rows):
        top = y + height * number
        for column, text in enumerate(row):
            if number % 2 == 0:
                pdf.setFillGray(0.85)
                pdf.rect(sides[column], _HEIGHT - top - height, sides[column + 1] - sides[column], height, stroke=0, fill=1)
        _line(pdf, top, [(sides[column] + 2, text) for column, text in enumerate(row) if text])


def _read(*pages, entry=None):
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, _HEIGHT))
    for draw in pages:
        draw(pdf)
        if entry:
            pdf.bookmarkHorizontal("entry", 50, _HEIGHT - entry[1])
            pdf.addOutlineEntry(entry[0], "entry")
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def _under(*lines, rows=_ROWS, sides=_SIDES, rule=None, entry=None):
    """The text of a page with `lines` right over the table, and a rule (x0, x1, y) between them."""
    def draw(pdf):
        for number, cells in enumerate(lines):
            _line(pdf, 100 - 10 * (len(lines) - number), cells)
        if rule:
            pdf.line(rule[0], _HEIGHT - rule[2], rule[1], _HEIGHT - rule[2])
        _table(pdf, 100, rows, sides)
    return _read(draw, entry=entry)


def test_the_years_over_the_amounts_are_the_header():
    assert _under(_YEARS) == _HEADER + _FIRST + "| Buildings | | 19,220 | | 18,530 |\n| Furniture | | 12,410 | | 11,870 |\n| Leasehold | | 2,130 | | 2,040 |"


def test_names_in_two_lines():
    text = _under([(330, "February 2,"), (410, "January 28,")], _YEARS)
    assert text.startswith("| In millions | | February 2, 2024 | | January 28, 2023 |\n| --- | --- | --- | --- | --- |\n" + _FIRST)


def test_a_sentence_over_the_names_stays_over_the_table():
    text = _under([(50, "The following table presents the components of our property and equipment at the end of the year.")], [], _YEARS)
    assert text.startswith("The following table presents the components of our property and equipment at the end of the year.\n\n" + _HEADER)


def test_a_column_of_dashes_is_one_of_values():
    rows = [["October", "8,166", "\u2014", "11,657"], ["November", "7,210", "\u2014", "10,110"], ["December", "6,140", "\u2014", "9,870"]]
    text = _under([(202, "Shares"), (282, "Of them"), (362, "Shares")], [(50, "Period"), (202, "bought"), (282, "announced"), (362, "left")],
                  rows=rows, sides=_PLAIN_SIDES)
    assert text.startswith("| Period | Shares bought | Of them announced | Shares left |\n| --- | --- | --- | --- |\n| October | 8,166 | \u2014 | 11,657 |\n")


def test_a_table_of_one_row():
    text = _under([(202, "Shares"), (282, "Of them"), (362, "Shares")], [(202, "bought"), (282, "announced"), (362, "left")], rows=_PLAIN[:1], sides=_PLAIN_SIDES)
    assert text == "| | Shares bought | Of them announced | Shares left |\n| --- | --- | --- | --- |\n| Consolidated | 2 % | 11 % | 3 % |"


@pytest.mark.parametrize("rows", [
    [["12", "13", "14", "15"], ["16", "17", "18", "19"], ["20", "21", "22", "23"]],  # the days of a month
    [["", "2 %", "11 %", "3 %"], *_PLAIN[1:]],  # nothing says what the first row is of
    [["Consolidated", "yes", "11 %", "3 %"], *_PLAIN[1:]],
])
def test_a_first_row_that_is_not_one_of_values_gets_no_names(rows):
    text = _under([(202, "Shares"), (282, "Of them"), (362, "Shares")], [(50, "Period"), (202, "bought"), (282, "announced"), (362, "left")],
                  rows=rows, sides=_PLAIN_SIDES)
    assert "Of them" in text.split("|")[0]


def test_a_title_over_a_rule_over_all_names_is_no_part_of_the_middle_one():
    names = [(202, "Volume"), (282, "Price"), (362, "Total")]
    text = _under([(282, "2024 or 2023")], names, rows=_PLAIN, sides=_PLAIN_SIDES, rule=(200, 440, 90))
    assert text.startswith("2024 or 2023\n\n| | Volume | Price | Total |\n| --- | --- | --- | --- |\n| Consolidated | 2 % | 11 % | 3 % |\n")


def test_a_title_over_all_names_stays_over_them_when_two_say_the_same():
    names = [(202, "% change"), (282, "Price"), (362, "% change")]
    text = _under([(282, "2024 or 2023")], names, rows=_PLAIN, sides=_PLAIN_SIDES, rule=(200, 440, 90))
    assert text.startswith("2024 or 2023\n\n| | % change | Price | % change |\n")


@pytest.mark.parametrize("rule", [None, (280, 320, 90), (200, 440, 79), (200, 440, 99.5)])
def test_the_upper_line_of_the_middle_name_is_part_of_it(rule):
    names = [(202, "Volume"), (282, "mix"), (362, "Total")]
    text = _under([(282, "Price and")], names, rows=_PLAIN, sides=_PLAIN_SIDES, rule=rule)
    assert text.startswith("| | Volume | Price and mix | Total |\n")


def test_the_first_rows_without_a_fill_go_into_the_table():
    first = [(50, "Cash"), (302, "$"), (314, "227"), (382, "$"), (394, "270")]
    text = _under([(340, "2024"), (420, "2023")], [(50, "Current assets:")], first, rows=[["Land", "", "9,060", "", "9,027"], *_ROWS[1:]])
    assert text.startswith("| | 2024 | 2023 |\n| --- | --- | --- |\n| Current assets: | | |\n| Cash | $ 227 | $ 270 |\n| Land | 9,060 | 9,027 |\n")


def test_numbers_in_equal_steps_under_names_are_values():
    rows = [["Revenue", "14,276", "8,516", "3,100", "2,001"], ["Costs", "10,100", "6,200", "2,000", "1,500"], ["Tax", "900", "400", "200", "100"]]
    places, sides = (205, 265, 325, 385), (60, 200, 260, 320, 380, 440)

    def text(*over):
        def draw(pdf):
            for y, cells in over:
                _line(pdf, y, cells)
            pdf.grid(sides, [_HEIGHT - 114 - 14 * number for number in range(4)])
            for number, row in enumerate(rows):
                _line(pdf, 116 + 14 * number, [(side + 5, cell) for side, cell in zip(sides, row, strict=False)])
        return _read(draw)

    asked = (100, [(60, "Respondents"), *zip(places, ("50", "100", "150", "200"), strict=True)])
    assert text(asked).startswith("| Respondents | 50 | 100 | 150 | 200 |\n| --- |")
    assert "North 50" not in text((86, list(zip(places, ("North", "South", "East", "West"), strict=True))), asked)


def _triangle(names):
    """A triangle of years: what is not known yet is one empty cell in each row, and nothing is known of the last column."""
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(612, _HEIGHT))
    _line(pdf, 88, names)
    sides = [100, 160, 220, 280, 340, 400]
    for number, row in enumerate([["2019", "11", "21", "31"], ["2020", "12", "22"], ["2021", "13"]]):
        top, last = 100 + _ROW * number, len(row)
        for left, right in [*zip(sides[:last], sides[1:last + 1], strict=True), *([(sides[last], sides[4])] if last < 4 else []), (sides[4], sides[5])]:
            pdf.rect(left, _HEIGHT - top - _ROW, right - left, _ROW)
        _line(pdf, top, [(sides[column] + 4, text) for column, text in enumerate(row)])
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def test_empty_cells_drawn_as_one_do_not_keep_the_names_out():
    text = _triangle([(104, "Year"), (164, "First"), (224, "Second"), (284, "Third"), (344, "Fourth")])
    assert text == ("| Year | First | Second | Third | Fourth |\n| --- | --- | --- | --- | --- |\n| 2019 | 11 | 21 | 31 | |\n"
                    "| 2020 | 12 | 22 | | |\n| 2021 | 13 | | | |")


def test_an_empty_column_without_a_name_does_not_keep_the_others_out():
    assert _triangle([(104, "Year"), (164, "First"), (224, "Second"), (284, "Third")]).startswith("| Year | First | Second | Third |\n")


def test_only_a_table_with_drawn_cells_none_of_them_merged_is_looked_at():
    """The search for aligned rows looks at the others; where a table has its merged cells is kept by the number of the row."""
    table = _Table(top=100, bottom=126, x0=50, x1=360, text="", rows=[["Consolidated", "2 %", "11 %"], ["Europe", "1 %", "17 %"]],
                   spans=((50, 200), (200, 280), (280, 360)))
    drawn = replace(table, cells=((50, 100, 200, 113),))
    assert _may_lack_names(drawn) and not _may_lack_names(table) and not _may_lack_names(replace(drawn, merges=((1, 1, 1, 2),)))
    assert _may_lack_names(replace(drawn, rows=[table.rows[0], ["Europe", "", ""]], merges=((1, 1, 1, 2),)))


def test_a_text_beside_the_table_comes_after_it_when_it_begins_under_the_names():
    def draw(pdf):
        _line(pdf, 80, [(330, "February 2,"), (410, "January 28,")])
        _line(pdf, 90, _YEARS)
        _line(pdf, 95, [(500, "See note 3.")])
        _table(pdf, 100, _ROWS)
    text = _read(draw)
    assert text.startswith("| In millions |") and text.endswith("See note 3.")


def test_a_title_of_rows_between_the_names_and_the_table():
    text = _under(_YEARS[1:], [(50, "Property:")])
    assert text.startswith("| | | 2024 | | 2023 |\n| --- | --- | --- | --- | --- |\n| Property: | | | | |\n" + _FIRST) and text.count("Property") == 1


@pytest.mark.parametrize("over", [
    [(420, "2023")],  # one column of two
    [(50, "The components of our property and equipment at the end of the year were as follows, in millions of dollars.")],
])
def test_what_does_not_name_every_column_of_values_stays_over_the_table(over):
    text = _under(over)
    assert text.startswith(over[0][1] + "\n\n" + _FIRST)


def test_a_table_that_has_names_gets_no_others():
    text = _under([(340, "Audited"), (420, "Audited")], rows=[["In millions", "", "At cost", "", "Net"], *_ROWS])
    assert "| In millions | | At cost | | Net |\n| --- |" in text and "Audited" in text.split("|")[0]


def test_a_title_over_a_rule_over_some_names_is_no_part_of_one_of_them():
    names = [(202, "Volume"), (282, "Price"), (362, "Total")]
    text = _under([(282, "2024 or 2023")], names, rows=_PLAIN, sides=_PLAIN_SIDES, rule=(200, 350, 90))
    assert text.startswith("2024 or 2023\n\n| | Volume | Price | Total |\n")


def test_without_the_title_over_some_of_them_the_names_must_differ():
    names = [(202, "Sales"), (282, "Costs"), (362, "Sales")]
    text = _under([(282, "2024 or 2023")], names, rows=_PLAIN, sides=_PLAIN_SIDES, rule=(200, 350, 90))
    assert all(name in text.split("|")[0] for name in ("2024 or 2023", "Sales", "Costs"))


def test_the_name_of_an_empty_column_is_not_joined_to_the_next():
    rows = [["Land", "", "9,060", "9,027"], ["Buildings", "", "220", "530"], ["Other", "", "410", "870"]]
    text = _under([(262, "Note"), (340, "2024"), (420, "2023")], rows=rows, sides=(50, 250, 300, 380, 460))
    assert "Note 2024" not in text and all(name in text.split("|")[0] for name in ("Note", "2024", "2023"))


def test_a_larger_heading_between_the_names_and_the_table_stays_a_heading():
    def draw(pdf):
        _line(pdf, 72, _YEARS[1:])
        _line(pdf, 85, [(50, "Property")], 11)
        _table(pdf, 102, _ROWS)
        for number in range(6):
            _line(pdf, 200 + 10 * number, [(50, "The buildings were valued by the same firm as in the year before, at the end of the year.")])
    text = _read(draw)
    assert "# Property\n" in text and "| Property |" not in text


def test_a_raised_mark_behind_a_name_is_written_as_one():
    def draw(pdf):
        _line(pdf, 80, [(202, "Shares"), (282, "Of them"), (362, "Shares")])
        _line(pdf, 90, [(202, "bought"), (282, "announced"), (362, "left")])
        _line(pdf, 86.5, [(227.5, "1")], 5)
        _table(pdf, 100, _PLAIN, _PLAIN_SIDES)
    assert _read(draw).startswith("| | Shares bought^1 | Of them announced | Shares left |\n")


def test_a_mark_in_brackets_near_a_name_is_part_of_it():
    def draw(pdf):
        _line(pdf, 80, [(202, "Shares"), (282, "Of them"), (362, "Shares")])
        _line(pdf, 90, [(202, "bought"), (282, "announced"), (362, "left")])
        _line(pdf, 86, [(232, "(1)")], 5)
        _table(pdf, 100, _PLAIN, _PLAIN_SIDES)
    assert "announced" in _read(draw).split("\n")[0]


def test_the_names_said_again_on_the_next_page_are_no_header_of_another_table():
    """The text of a merged cell that goes on over the page is then carried on too (`_carry_open_cells`)."""
    table = _Table(top=100, bottom=126, x0=50, x1=360, text="", rows=[["", "2024", "2023"], ["Europe", "1 %", "17 %"]], names_from_over_it=True)
    assert not _starts_with_own_header(table, table) and _starts_with_own_header(replace(table, rows=[["", "2022", "2021"]]), table)


@pytest.mark.parametrize(("over", "rows"), [
    ([[(50, "Current assets:")]], [["Cash", "$", "60", "$", "27"], ["Stock", "", "20", "", "30"], ["Other", "", "10", "", "70"]]),
    ([], [["Cash", "", "$ 60", "", "$ 27"], ["Stock", "", "$ 20", "", "$ 30"], ["Other", "", "$ 10", "", "$ 70"]]),
])
def test_a_table_under_names_of_its_own_on_the_next_page_gets_no_others(over, rows):
    def first(pdf):
        _line(pdf, 690, _YEARS[1:])
        _table(pdf, 702, _ROWS)

    def second(pdf):
        for number, cells in enumerate([[(340, "2022"), (420, "2021")], *over]):
            _line(pdf, 102 - 10 * (len(over) + 1 - number), cells)
        _table(pdf, 102, rows)
        _line(pdf, 400, [(50, "The amounts of the two years before are those of the last report.")])
    text = _read(first, second)
    assert text.count("2024") == 1 and text.count("2022") == 1 and "2021" in next(line for line in text.split("\n") if "2022" in line)


@pytest.mark.parametrize("first", [[], [[(50, "Cash"), (314, "227"), (394, "270")]]])
def test_a_title_of_the_outline_stays_a_heading(first):
    text = _under(_YEARS[1:], [(50, "Property")], *first, entry=("Property", 88 - 10 * len(first)))
    assert "# Property" in text and "| Property |" not in text


def test_a_title_over_two_of_four_columns_keeps_the_names_over_the_table():
    """Half a header, without what sets the first '2024' apart from the second, says less than the lines over the table."""
    rows = [[*row, *row[1:3]] for row in _PLAIN]
    sides = (50, 200, 280, 360, 440, 480, 520)
    names = [(202, "2024"), (282, "2023"), (362, "2022"), (442, "2024"), (482, "2023")]
    text = _under([(220, "Sales of the year"), (450, "Costs")], names, rows=rows, sides=sides, rule=(200, 440, 90))
    assert "Costs" in text.split("|")[0]


def test_the_names_are_repeated_where_the_table_goes_on_on_the_next_page():
    def first(pdf):
        _line(pdf, 600, _YEARS)
        _table(pdf, 610, [[f"{row[0]} {number}", *row[1:]] for number in range(3) for row in _ROWS])

    def second(pdf):
        _table(pdf, 40, [["Vehicles", "$", "310", "$", "290"], *_ROWS[1:]])
    text = _read(first, second)
    assert text.count("| In millions | | 2024 | | 2023 |") == 2 and "| Vehicles | $ | 310 | $ | 290 |\n| --- |" not in text


def test_a_picture_in_a_cell_stays_in_its_row():
    buffer = io.BytesIO()
    Image.effect_noise((300, 300), 90).save(buffer, "PNG")

    def draw(pdf):
        _line(pdf, 90, _YEARS)
        _table(pdf, 100, _ROWS, height=70)
        pdf.drawImage(ImageReader(buffer), 150, _HEIGHT - 100 - 3 * 70 + 4, 60, 60)
    lines = _read(draw).split("\n")
    assert lines[0] == "| In millions | | 2024 | | 2023 |" and [line for line in lines if "[Image" in line] == [
        "| Furniture<br>[Image] | | 12,410 | | 11,870 |"]
