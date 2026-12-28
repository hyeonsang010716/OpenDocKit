"""The names over groups of columns of a PDF table without a grid ('2010' over 'Number' and 'Percent')."""

from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_group_headers import _rows_above
from opendockit.extractors._pdf_model import _Line, _Table


_X = (60, 180, 235, 300, 355)
_NAMES = ["", "Number", "Percent", "Number", "Percent"]
_BODY = [["North", "135", "61.0", "60", "39.0"], ["South", "146", "52.1", "71", "47.9"], ["East", "119", "48.8", "80", "51.2"],
         ["West", "128", "55.4", "65", "44.6"]]
_GROUPS = [(195, "All items"), (315, "New items")]
_UNDER_GROUPS = ((178, 270), (298, 390))


def _pdf(*pages) -> str:
    """Each page is a list of rows from the top down: cells at `_X`, (x, text) or (x, text, size), white space of so many
    points, or the rules under the row before, as (left, right) pairs in a tuple."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(450, 600))
    for page in pages:
        pdf.setFont("Helvetica", 9)
        y = 520.0
        for row in page:
            if isinstance(row, tuple):
                for left, right in row:
                    pdf.line(left, y - 3, right, y - 3)
                continue
            if isinstance(row, int):
                y -= row
                continue
            y -= 13
            for place, cell in enumerate(row):
                x, text, *size = cell if isinstance(cell, tuple) else (_X[place], cell)
                pdf.setFont("Helvetica", *(size or [9]))
                if text:
                    pdf.drawString(x, y, text)
        pdf.showPage()
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


_WRITTEN = ('<table>\n<tr><th></th><th colspan="2">All items</th><th colspan="2">New items</th></tr>\n'
            "<tr><td></td><td>Number</td><td>Percent</td><td>Number</td><td>Percent</td></tr>\n"
            "<tr><td>North</td><td>135</td><td>61.0</td><td>60</td><td>39.0</td></tr>\n")


def _table_at(top: float) -> _Table:
    rows = [["Region", "Number"], ["North", "135"]]
    lines = [[_Line(top=top + 13 * place, bottom=top + 13 * place + 9, x0=x, x1=x + 40, text=text, size=9.0)
              for x, text in zip((60.0, 350.0), row, strict=True)] for place, row in enumerate(rows)]
    return _Table(top=top, bottom=top + 40, x0=60.0, x1=390.0, text="", rows=rows, lines=lines)


class TestNamesOverGroups:
    def test_names_with_a_short_rule_under_each(self):
        assert _pdf([_GROUPS, _UNDER_GROUPS, _NAMES, *_BODY]).startswith(_WRITTEN)

    def test_names_without_a_rule_over_the_same_names(self):
        assert _pdf([_GROUPS, _NAMES, *_BODY]).startswith(_WRITTEN)

    def test_one_name_without_a_rule_stays_over_the_table(self):
        text = _pdf([[(230, "Items of the test")], ["", "Number", "Percent", "Mean", "Median"], *_BODY])
        assert "colspan" not in text and text.startswith("Items of the test\n\n")

    def test_names_set_in_several_lines_between_the_group_and_the_values(self):
        """Neither the group nor the lines of the names stood in the table, whose first row of values was its header."""
        text = _pdf([[(230, "Three months ended")], ((178, 390),), ["", "2009", "2010", "2011", "2012"],
                     ["", "RMB", "RMB", "RMB", "US$"], ["Revenues:"], *_BODY])
        assert text.startswith('<table>\n<tr><th></th><th colspan="4">Three months ended</th></tr>\n')
        assert "<td>2009 RMB</td>" in text and "<td>2012 US$</td>" in text
        assert "<tr><td>Revenues:</td><td></td><td></td><td></td><td></td></tr>\n<tr><td>North</td><td>135</td>" in text

    def test_two_levels_of_groups(self):
        text = _pdf([[(230, "Expenditures")], ((178, 390),), [(185, "Constant dollars"), (305, "Current dollars")], _UNDER_GROUPS,
                     ["Year", "Total", "Pupil", "Total", "Pupil"], *_BODY])
        assert text.startswith('<table>\n<tr><th rowspan="3">Year</th><th colspan="4">Expenditures</th></tr>\n'
                               '<tr><td colspan="2">Constant dollars</td><td colspan="2">Current dollars</td></tr>\n'
                               "<tr><td>Total</td><td>Pupil</td><td>Total</td><td>Pupil</td></tr>\n<tr><td>North</td>")

    def test_the_numbers_that_count_the_columns_are_names(self):
        text = _pdf([[(260, "Grade")], ((178, 390),), ["Year", "1", "2", "3", "4"], *_BODY])
        assert '<th colspan="4">Grade</th>' in text and "<tr><td>1</td><td>2</td><td>3</td><td>4</td></tr>" in text


    def test_a_name_set_in_two_lines(self):
        """Only its lower line has the rule: 'June 30,' stood in the table and what tells the groups apart over it."""
        lines = [[(185, "Three months"), (308, "Six months")], [(187, "ended June"), (305, "ended June")], _UNDER_GROUPS]
        text = _pdf([*lines, _NAMES, *_BODY])
        assert '<th colspan="2">Three months ended June</th><th colspan="2">Six months ended June</th>' in text

    def test_a_name_whose_upper_line_stands_apart_from_its_group_leaves_all_of_it_over_the_table(self):
        text = _pdf([[(185, "Three"), (245, "months")], [(200, "ended June"), (315, "All of it")], _UNDER_GROUPS, _NAMES, *_BODY])
        assert "colspan" not in text

    def test_one_line_that_says_a_name_for_each_column(self):
        """The dates stand as near to each other as the words of one name do."""
        dates = [(180, "Sept. 30, Sept. 30,"), (300, "Sept. 30, Sept. 30,")]
        text = _pdf([((55, 395),), [(255, "Periods")], ((178, 390),), dates, ["", "2009", "2010", "2011", "2012"], *_BODY, ((55, 395),)])
        assert "<td>Sept. 30, 2009</td><td>Sept. 30, 2010</td><td>Sept. 30, 2011</td>" in text

    def test_a_line_apart_from_a_name_is_not_its_upper_line(self):
        text = _pdf([[(195, "Unaudited")], 8, _GROUPS, _UNDER_GROUPS, _NAMES, *_BODY])
        assert text.startswith("Unaudited") and '<th colspan="2">All items</th>' in text

    def test_the_upper_line_of_the_corner_alone_between_two_rows_of_groups(self):
        text = _pdf([[(262, "Trials")], ((178, 390),), [(60, "Source")], [(60, "of data"), *_GROUPS], _UNDER_GROUPS, _NAMES, *_BODY])
        assert '<th rowspan="3">Source of data</th><th colspan="4">Trials</th>' in text and "<tr></tr>" not in text

    def test_a_name_beside_the_groups_is_one_cell_and_leaves_no_empty_row(self):
        text = _pdf([[(230, "Trials")], ((178, 390),), [(60, "Source")], ["of data", "Mean", "Low", "High", "Last"], *_BODY])
        assert '<th rowspan="2">Source of data</th><th colspan="4">Trials</th>' in text
        assert "<tr><td></td><td></td>" not in text and "<tr></tr>" not in text


class TestWhatIsNoGroup:
    @pytest.mark.parametrize("line", ["Table 3: Items of the test", "Source: the survey of 2010", "Table 3. Items", "Panel A. Items"])
    def test_a_caption(self, line):
        text = _pdf([[(284 - 2 * len(line), line)], ((178, 390),), _NAMES, *_BODY])
        assert "colspan" not in text and line in text.split("| Number")[0]

    def test_a_title_over_all_columns(self):
        text = _pdf([[(150, "Items of the test by region")], ((55, 395),), _NAMES, *_BODY])
        assert "colspan" not in text and text.startswith("Items of the test by region")

    @pytest.mark.parametrize(("x", "line", "rule"), [
        (180, "Results of the regional survey", (180, 302)),   # a line under its words
        (60, "Results of the regional survey", (55, 260)),     # from the first column on
        (182, "Results of 2010", (178, 390)),                  # at one end of its rule
        (260, "(in millions)", (178, 390)), (258, "Date: 3 May 2010", (178, 390)), (252, "(1) Restated for 2010", (178, 390)),
        (184, "One of two groups of items that the test has in all", (178, 390)),  # a sentence
    ])
    def test_a_line_with_a_rule_under_it(self, x, line, rule):
        text = _pdf([[(x, line)], (rule,), ["Region", "Number", "Percent", "Mean", "Median"], *_BODY])
        assert "colspan" not in text and text.startswith(line)

    @pytest.mark.parametrize("size", [9, 13])
    def test_a_line_apart_from_the_names_or_larger(self, size):
        text = _pdf([[(240, "Items of 2010", size)], ((178, 390),), *([12] if size == 9 else []), ["Region", *_NAMES[1:3], "Mean", "Median"], *_BODY])
        assert "colspan" not in text and text.lstrip("# ").startswith("Items of 2010")

    def test_groups_far_over_the_names(self):
        assert "colspan" not in _pdf([_GROUPS, _UNDER_GROUPS, 26, _NAMES, *_BODY])

    def test_a_name_too_long_for_one(self):
        name = "Characteristics of representative administrative municipalities 2010"
        assert "colspan" not in _pdf([[(192, name, 6)], ((178, 390),), ["Region", "Number", "Percent", "Mean", "Median"], *_BODY])

    def test_two_names_over_one_rule_are_each_of_one_column(self):
        text = _pdf([[(182, "Whole"), (237, "Share"), (315, "New items")], _UNDER_GROUPS, _NAMES, *_BODY])
        assert '<th rowspan="2">Whole Number</th><th rowspan="2">Share Percent</th><th colspan="2">New items</th>' in text

    @pytest.mark.parametrize(("change", "taken"), [
        ({}, True), ({"text": "\u05e4\u05e8\u05d9\u05d8\u05d9\u05dd"}, False), ({"code": True}, False), ({"gone": True}, False),
        ({"x0": 20.0}, False), ({"x1": 440.0}, False)])
    def test_which_lines_over_a_table_may_be_of_its_header(self, change, taken):
        table = _table_at(100.0)
        line = replace(_Line(top=88.0, bottom=97.0, x0=180.0, x1=220.0, text="Items", size=9.0), **change)
        assert bool(_rows_above(SimpleNamespace(lines=[line], rules=[], tables=[table]), table)) is taken

    def test_a_line_beside_another_table_is_not_of_the_header(self):
        table, other = _table_at(100.0), _table_at(60.0)
        line = _Line(top=88.0, bottom=97.0, x0=180.0, x1=220.0, text="Items", size=9.0)
        assert other.bottom > line.top
        assert not _rows_above(SimpleNamespace(lines=[line], rules=[], tables=[other, table]), table)

    def test_two_tables_side_by_side(self):
        x = (60, 130, 260, 330)
        rows = [["City", "Mean", "Town", "Rate"], *([name, value, name, other] for name, value, *_, other in _BODY)]
        text = _pdf([[(80, "Europe"), (280, "Asia")], ((58, 160), (258, 360)),
                     *([(place, cell) for place, cell in zip(x, row, strict=True)] for row in rows)])
        assert "colspan" not in text and "Europe" in text and "Asia" in text

    def test_names_that_do_not_stand_at_the_middle_of_the_same_names(self):
        assert "colspan" not in _pdf([[(180, "Items"), (300, "Marks")], _NAMES, *_BODY])

    def test_a_unit_between_the_groups_and_the_names(self):
        assert "(in millions) Percent" not in _pdf([_GROUPS, _UNDER_GROUPS, [(250, "(in millions)")], _NAMES, *_BODY])

    def test_a_name_without_a_rule_between_two_columns_beside_one_with_a_rule(self):
        """Nothing shows which columns the first one names: it went over one of them."""
        text = _pdf([[(202, "Offices"), (320, "Changes")], ((298, 390),), ["Region", "2017", "2016", "Added", "Closed"], *_BODY])
        assert "colspan" not in text and "Offices 201" not in text

    def test_a_name_without_a_rule_that_is_the_name_of_a_group_beside_it(self):
        text = _pdf([[(180, "Offices"), (320, "Offices")], ((298, 390),), ["Region", "2017", "2016", "Added", "Closed"], *_BODY])
        assert "colspan" not in text and "Offices 201" not in text

    @pytest.mark.parametrize(("line", "taken"), [((282, "Offices and all the services"), False), ((60, "All numbers are those of the year 2010 and of the regions"), True)])
    def test_a_line_over_a_group_wider_than_it(self, line, taken):
        """The upper line of a name that reaches past its group keeps all of it over the table; a sentence does not."""
        text = _pdf([[line], [(195, "All items"), (320, "of them")], _UNDER_GROUPS, _NAMES, *_BODY])
        assert ("colspan" in text) is taken and line[1] in text.split("<table>")[0]

    def test_a_group_with_a_column_without_a_name(self):
        text = _pdf([_GROUPS, _UNDER_GROUPS, ["Region", "Number", "Percent", "Number", ""], *_BODY])
        assert "New items</th>" not in text

    def test_a_row_of_values_over_the_table(self):
        text = _pdf([_GROUPS, _UNDER_GROUPS, ["Total", "528", "54.3", "276", "45.7"], 6, _NAMES, *_BODY])
        assert "528 Number" not in text and "All items 528" not in text


class TestWhereTheHeaderEnds:
    """With a rule across the table under its first rows, as well as without."""

    @pytest.mark.parametrize("ruled", [False, True])
    @pytest.mark.parametrize("rows", [
        [["Income", "$49,497", "$51,295", "$52,587", "$52,500"]], [["Colour", "red", "blue", "green", "white"], ["Shape", "round", "flat", "long", "square"]],
        [["Loss", "(61)", "(39)", "(52)", "(48)"]], [["Founded", "1990", "1991", "1992", "1993"]], [["Rank", "1", "2", "3", "4"]],
        [["Mass", "61 kg", "39 kg", "52 kg", "48 kg"]], [["Cash", "5 ,018", "3 ,174", "2 ,118", "1 ,930"]], [["Other", "n/a", "n/a", "n/a", "n/a"]]])
    def test_the_first_rows_are_rows_of_the_table(self, rows, ruled):
        text = _pdf([_GROUPS, _UNDER_GROUPS, _NAMES, *rows, *([((55, 395),)] if ruled else []), *_BODY])
        assert "<td>Number</td><td>Percent</td><td>Number</td><td>Percent</td>" in text
        for row in rows:
            assert "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" in text

    def test_values_are_not_the_names_a_group_lacks(self):
        """A balance sheet with a column for each currency sign: the first row of amounts had 'a name for every column'."""
        text = _pdf([[(230, "As of December 31,")], ((178, 390),), [(235, "2020"), (355, "2019")], ["Cash", "$", "5 ,018", "$", "3 ,174"], *_BODY])
        assert "2020 5 ,018" not in text and "2019 3 ,174" not in text

    def test_further_lines_of_the_names_beside_an_empty_corner(self):
        text = _pdf([_GROUPS, _UNDER_GROUPS, _NAMES, ["", "of all", "of all", "of new", "of new"], *_BODY])
        assert "<td>Number of all</td><td>Percent of all</td><td>Number of new</td>" in text


class TestTheRestOfTheTable:
    def test_a_table_that_goes_on_has_one_row_of_names(self):
        """Written on the next page without its header, it gets the names in one row: '2010 Number' says what both rows do."""
        rows = [[f"Item {number}", str(100 + number), f"{number}.5", str(200 + number), f"{number}.7"] for number in range(1, 34)]
        text = _pdf([_GROUPS, _UNDER_GROUPS, ["Name", *_NAMES[1:]], *rows], [*rows[:6]])
        assert text.count("<table>") == 1
        assert text.count("| Name | All items Number | All items Percent | New items Number | New items Percent |") == 1

    def test_nothing_is_written_twice_or_lost(self):
        text = _pdf([[(60, "Before the table.")], [], [], [], _GROUPS, _UNDER_GROUPS, _NAMES, *_BODY, [], [], [(60, "After the table.")]])
        for word in ("Before", "All items", "New items", "North", "West", "After"):
            assert text.count(word) == 1
        assert text.count("Number") == text.count("Percent") == 2
