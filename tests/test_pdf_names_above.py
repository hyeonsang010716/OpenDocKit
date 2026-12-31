"""The names of the columns that stand over a PDF table without a grid whose first row is one of values, and the parts of such a
table under titles of their own."""

from io import BytesIO

import pytest
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_names_above import _count_the_columns, _may_name_groups, _says_of_rows
from tests.test_pdf_group_headers import _BODY, _UNDER_GROUPS, _pdf


_LINES = [["North", "135", "61.0", "60", "39.0"], ["South", "146", "52.1", "71", "47.9"], ["East", "119", "48.8", "80", "51.2"]]
_MORE = [["Rent", "235", "11.0", "50", "29.0"], ["Wages", "246", "12.1", "61", "27.9"], ["Power", "219", "18.8", "70", "21.2"]]
_YEARS = [["", (174, "SFY 2019"), (229, "SFY 2020"), (290, "SFY 2021"), (349, "SFY 2022")],
          ["", (178, "Actual"), (233, "Actual"), (290, "Estimate"), (349, "Estimate")]]
_HEADER = "| | SFY 2019 Actual | SFY 2020 Actual | SFY 2021 Estimate | SFY 2022 Estimate |\n| --- | --- | --- | --- | --- |\n"


def _drawn(rows: list, entry: str = "", upright: int = 0, at: str = "") -> str:
    """`_pdf` with an outline entry `entry` at the row that says `at`, or else the same, and a vertical line at `upright` beside all the rows."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(450, 600))
    y = 520.0
    for row in rows:
        if isinstance(row, int):
            y -= row
            continue
        y -= 13
        for place, cell in enumerate(row):
            x, text, *font = cell if isinstance(cell, tuple) else ((60, 180, 235, 300, 355)[place], cell)
            pdf.setFont(*(font or ["Helvetica"]), 9)
            pdf.drawString(x, y, text)
        if entry and row == [at or entry]:
            pdf.bookmarkHorizontal("entry", 60, y + 10)
            pdf.addOutlineEntry(entry, "entry")
    if upright:
        pdf.line(upright, 520, upright, y - 5)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


class TestNamesAbove:
    def test_names_in_two_lines_are_the_header_of_the_values_under_them(self):
        text = _pdf([*_YEARS, *_BODY])
        assert text.startswith(_HEADER + "| North | 135 | 61.0 | 60 | 39.0 |\n")

    def test_the_name_of_the_first_column_set_beside_the_two_lines(self):
        first, second = _YEARS
        text = _pdf([first, -7, [(60, "Resources")], -7, second, *_BODY])
        assert text.startswith("| Resources | SFY 2019 Actual |")

    def test_titles_between_the_names_and_the_values_are_rows(self):
        text = _pdf([*_YEARS, ["ASSETS"], ["Current:"], *_BODY])
        assert text.startswith(_HEADER + "| ASSETS | | | | |\n| Current: | | | | |\n| North | 135 |")

    def test_one_name_said_twice_in_a_line_is_two_names(self):
        text = _pdf([["", (171, "March 31,"), (222, "March 31,"), (285, "June 30,"), (343, "June 30,")], *_YEARS[1:], *_BODY])
        assert "March 31, Actual | March 31, Actual | June 30, Estimate | June 30, Estimate |" in text

    def test_a_caption_and_a_sentence_over_the_names_stay_over_the_table(self):
        text = _pdf([[(60, "The state paid for the programme in each of these four years.")], 6, *_YEARS, *_BODY])
        assert text.startswith("The state paid for the programme in each of these four years.\n\n" + _HEADER)

    @pytest.mark.parametrize("rows", [
        [["", "", (229, "SFY 2020"), (290, "SFY 2021"), (349, "SFY 2022")], ["", "", (233, "Actual"), (290, "Estimate"), (349, "Estimate")]],
        [[(60, "The state paid for the programme in each of these four years, as the table shows.")]],
        [[(60, "Resources")]],
        [["", (175, "(inches)"), (229, "(degrees)"), (292, "(inches)"), (349, "(degrees)")]],
    ])
    def test_what_does_not_name_every_column_of_values_stays_where_it_is(self, rows):
        text = _pdf([*rows, *_BODY])
        assert "| North | 135 | 61.0 | 60 | 39.0 |\n| --- |" in text

    def test_the_upper_line_of_a_name_over_two_columns_is_not_cut_from_it(self):
        """Half of a name says less than the name over the table."""
        text = _pdf([[(200, "Paid by the state of the old")], *_YEARS, *_BODY])
        assert "| North | 135 | 61.0 | 60 | 39.0 |\n| --- |" in text and "Paid by the state of the old" in text.split("|")[0]

    def test_the_lines_over_a_grid_of_texts_are_no_part_of_a_header(self):
        people = [["Row one", "Hall", "Ford", "Wood", "Hill"], ["Row two", "Lane", "Dale", "Cole", "Park"], ["Row six", "Shaw", "Bell", "Reed", "Rose"]]
        text = _pdf([["", (174, "Mr G Bull"), (229, "Ms March"), (290, "Dr E Tho"), (349, "Mx A Bur")], *people])
        assert "Mr G Bull" in text.split("|")[0] and "| Row one | Hall | Ford | Wood | Hill |" in text

    def test_a_first_row_of_texts_is_not_run_together_with_the_names_over_it(self):
        """The names stand near over it, and a row that says 'Audited | Yes' is no second line of theirs."""
        text = _pdf([[*_YEARS[0]], ["Audited", "Yes", "Yes", "No", "No"], *_BODY])
        assert text.startswith("| | SFY 2019 | SFY 2020 | SFY 2021 | SFY 2022 |\n| --- | --- | --- | --- | --- |\n| Audited | Yes | Yes | No | No |\n")

    @pytest.mark.parametrize(("x", "note"), [(338, "(in millions)"), (341, "Unaudited"), (335, "29 May 2024"), (345, "Unit: EUR"), (352, "Page 7"),
                                             (347, "3 May 23"), (346, "EUR 000s"), (344, "2024-05-29"), (346, "$ million")])
    def test_a_note_at_the_right_side_is_not_of_the_last_name(self, x: int, note: str):
        text = _pdf([[(x, note)], 3, *_YEARS, *_BODY])
        assert text.startswith(f"{note}\n\n{_HEADER}")

    @pytest.mark.parametrize("drop", [-9, -14, -19, -22])
    @pytest.mark.parametrize("unit", ["(in thousands)", "in millions"])
    def test_a_unit_beside_the_names_does_not_come_after_the_table(self, unit: str, drop: int):
        """The table began at the names once it had them, and the unit of all its values stood under it."""
        text = _pdf([*_YEARS, drop, [(60, unit)], -drop - 13, *_BODY])
        assert text.index(unit) < text.index("| North |") and text.count("SFY 2019") == 1

    @pytest.mark.parametrize("drop", [-19, -22])
    def test_a_numbered_heading_lower_than_the_names_begin_leaves_them_where_they_are(self, drop: int):
        text = _pdf([*_YEARS, drop, [(60, "1. Assets")], -drop - 13, *_BODY])
        assert text.index("1. Assets") < text.index("| North |") and "| North | 135 | 61.0 | 60 | 39.0 |\n| --- |" in text

    def test_names_that_end_at_one_side_are_read_in_all_their_lines(self):
        ends = (215, 275, 335, 395)
        def right(*names: str, first: str = "") -> list:
            return [first, *((end - stringWidth(name, "Helvetica", 9), name) for end, name in zip(ends, names, strict=True) if name)]
        body = [right(*row[1:], first=row[0]) for row in _BODY]
        text = _pdf([right("Year ended", "Year ended", "Year ended", ""), right("31 March", "31 March", "31 March", "Change"),
                     right("2019", "2020", "2021", "in %"), *body])
        assert text.startswith("| | Year ended 31 March 2019 | Year ended 31 March 2020 | Year ended 31 March 2021 | Change in % |\n")
        text = _pdf([right("", "Restated", "", ""), right("SFY 2019", "SFY 2020", "SFY 2021", "SFY 2022"),
                     right("actual", "actual", "actual", "plan"), *body])
        # one name alone may be a note, and is not cut from the others
        assert "Restated\nSFY 2020" in text and "| | actual | actual | actual | plan |\n| --- |" in text

    @pytest.mark.parametrize("title", ["1. Assets", "(in thousands)", "of which", "[Assets]"])
    def test_a_number_a_unit_or_a_bracket_under_the_names_is_a_row(self, title: str):
        assert _pdf([*_YEARS, [title], *_BODY]).startswith(_HEADER + f"| {title} | | | | |\n| North |")

    def test_a_title_of_the_outline_under_the_names_leaves_them_where_they_are(self):
        assert "\n# Assets\n" in "\n" + _drawn([*_YEARS, ["Assets"], *_BODY], entry="Assets")

    @pytest.mark.parametrize(("x", "name"), [(347, "Share of"), (362, "Net")])
    def test_the_first_of_three_lines_of_one_name_is_of_it(self, x: int, name: str):
        assert _pdf([[(x, name)], *_YEARS, *_BODY]).startswith(_HEADER.replace("SFY 2022", f"{name} SFY 2022"))
        assert f"{name} SFY 2022" not in _pdf([[(x, name)], 8, *_YEARS, *_BODY])

    @pytest.mark.parametrize("over", [("3 May 2024", "3 May 2025"), ("2024-12-31", "2025-12-31"), ("Audited", "Unaudited"), ("in EUR", "in USD")])
    def test_what_would_be_a_note_is_of_the_names_when_it_stands_over_several_of_them(self, over: tuple[str, str]):
        """Without its date a column has the name of the one beside it, in a header that looks whole."""
        first, second = over
        text = _pdf([["", (174, first), (229, second)], *_YEARS, *_BODY])
        assert text.startswith(_HEADER.replace("SFY 2019", f"{first} SFY 2019").replace("SFY 2020", f"{second} SFY 2020"))

    def test_a_note_that_sets_the_last_column_apart_or_stands_over_one_within_the_table_is_not_left_out(self):
        years = ["", (174, "SFY 2019"), (229, "SFY 2020"), (290, "SFY 2021"), (349, "SFY 2021")]
        for note, first in (((349, "EUR"), years), ((174, "EUR"), _YEARS[0])):
            assert "| North | 135 | 61.0 | 60 | 39.0 |\n| --- |" in _pdf([[note], first, _YEARS[1], *_BODY])
        assert _pdf([[(349, "EUR")], *_YEARS, *_BODY]).startswith("EUR\n\n" + _HEADER)

    @pytest.mark.parametrize("first", [["Rent", "10", "20", "30", "40"], ["Margin", "10%", "12%", "15%", "21%"]])
    def test_a_row_of_values_that_rise_after_a_text_has_its_names(self, first: list[str]):
        assert _pdf([*_YEARS, first, *_BODY]).startswith(_HEADER + f"| {' | '.join(first)} |\n")

    def test_a_piece_over_two_columns_leaves_the_names_where_they_are(self):
        text = _pdf([_YEARS[0], ["", (186, "Paid by the state"), (290, "Estimate"), (349, "Estimate")], *_BODY])
        assert "| North | 135 | 61.0 | 60 | 39.0 |\n| --- |" in text

    def test_a_row_of_numbers_that_step_up_takes_names_of_one_line_alone(self):
        """The week of a calendar: what stands over it is of the week before."""
        text = _pdf([*_YEARS, ["19", "20", "21", "22", "23"], *_BODY])
        assert "| 19 | 20 | 21 | 22 | 23 |\n| --- |" in text
        text = _pdf([["", (171, "Monday"), (226, "Tuesday"), (286, "Thursday"), (347, "Saturday")], 3, ["19", "20", "21", "22", "23"], *_BODY])
        assert text.startswith("| | Monday | Tuesday | Thursday | Saturday |\n")

    def test_a_sentence_under_the_names_is_no_row(self):
        assert "| See the notes. |" not in _pdf([*_YEARS, ["See the notes."], *_BODY])

    def test_a_heading_beside_the_names_is_not_that_of_the_first_column(self):
        text = _pdf([[(60, "2.1 Results")], -6, *_YEARS, *_BODY])
        assert text.removeprefix("## ").startswith("2.1 Results\n\n" + _HEADER)

    @pytest.mark.parametrize("over", [
        [["", (170, "15,920"), (225, "11,500"), (290, "19,740"), (345, "18,100")]],
        [*[["", (346, "of the households")]] * 5, ["", (170, "Number of"), (229, "Share of"), (290, "New ones"), (346, "of the households")]],
    ])
    def test_amounts_and_a_sentence_are_no_names(self, over: list):
        assert "| North | 135 | 61.0 | 60 | 39.0 |\n| --- |" in _pdf([*over, 6, *_BODY])

    def test_a_group_is_not_the_name_of_the_column_without_one(self):
        text = _pdf([[(200, "Past years")], ["", "Number", "", "New", "Old"], 6, *_BODY])
        assert "| North | 135 | 61.0 | 60 | 39.0 |\n| --- |" in text

    def test_the_name_of_the_first_column_a_little_under_the_last_line_of_the_others(self):
        text = _pdf([*_YEARS, -8, [(60, "Region")], 3, *_BODY])
        assert text.startswith("| Region | SFY 2019 Actual |")

    @pytest.mark.parametrize("between", [9, ((172, 392),)])
    def test_a_line_set_apart_from_the_names_is_not_the_upper_one_of_them(self, between):
        text = _pdf([_YEARS[0], between, ["", "Number", "Percent", "Mean", "Median"], *_BODY])
        assert "| SFY 2019 Number |" not in text

    def test_the_names_over_groups_of_the_columns_named_so_are_in_the_table_too(self):
        text = _pdf([[(200, "Past years"), (312, "Coming years")], _UNDER_GROUPS, *_YEARS, *_BODY])
        assert '<th colspan="2">Past years</th><th colspan="2">Coming years</th>' in text and "<td>SFY 2019 Actual</td>" in text

    def test_the_name_of_a_group_is_not_put_to_the_one_column_it_is_nearest_to(self):
        text = _pdf([[(200, "Past years"), (312, "Coming years")], *_YEARS, *_BODY])
        assert text.startswith("Past years\n\nComing years\n\n" + _HEADER)

    def test_numbers_in_equal_steps_are_names(self):
        """The months of development of a triangle: '12 | 24 | 36 | 48'. In other steps, or three alone, they are values."""
        months = ["Year", (184, "12"), (239, "24"), (304, "36"), (359, "48")]
        assert _pdf([months, *_BODY]).startswith("| Year | 12 | 24 | 36 | 48 |\n| --- | --- | --- | --- | --- |\n| North | 135 |")
        assert not _count_the_columns([[], [], [], [], []], [1, 2, 3, 4], [[(0, 1, text)] for text in ("12", "24", "36", "60")])
        assert not _count_the_columns([[], [], [], []], [1, 2, 3], [[(0, 1, text)] for text in ("12", "24", "36")])
        assert not _count_the_columns([[], [], [], [], [], []], [1, 2, 3, 4], [[(0, 1, text)] for text in ("12", "24", "36", "48")])

    def test_two_upper_lines_with_one_name_between_them_are_no_groups(self):
        """'Greater' over 'China' and 'Rest of' over 'Asia': as titles of groups both would have the name between them."""
        names = [[], [(0, 20, "Europe")], [(50, 70, "China")], [(100, 120, "Japan")], [(150, 170, "Asia")], [(200, 220, "Total")]]
        stacks = [[name] if name else [] for name in names]
        assert not _may_name_groups(stacks, [2, 4], [[(45, 75, "Greater")], [(146, 174, "Rest of")]])
        # one alone may be the title of the three names around it, and so may two that begin where a name begins
        assert _may_name_groups(stacks, [2], [[(45, 75, "Greater")]])
        assert _may_name_groups(stacks, [2, 4], [[(50, 80, "Actual")], [(150, 180, "Budget")]])

    def test_the_unit_under_the_names_is_said_of_the_table(self):
        text = _pdf([*_YEARS, 1, [(255, "(in millions)")], 3, *_BODY])
        assert text.startswith(_HEADER.replace("| |", "| (in millions) |", 1) + "| North | 135 | 61.0 | 60 | 39.0 |\n")

    def test_a_table_with_names_keeps_them(self):
        text = _pdf([[(60, "Report of the year")], ["Region", "Number", "Percent", "Mean", "Median"], *_BODY])
        assert "| Region | Number | Percent | Mean | Median |\n| --- |" in text and "Report of the year" in text.split("|")[0]


class TestPartsUnderTitles:
    def test_the_part_under_a_title_goes_on_in_the_table(self):
        text = _pdf([*_YEARS, *_LINES, 12, ["LIABILITIES"], 10, ["Current:"], *_MORE])
        assert text.count("\n| --- |") == 1
        assert "| East | 119 | 48.8 | 80 | 51.2 |\n| LIABILITIES | | | | |\n| Current: | | | | |\n| Rent | 235 | 11.0 | 50 | 29.0 |" in text

    def test_a_part_after_a_line_under_each_amount_goes_on_without_a_title(self):
        """A statement sets its subtotals so."""
        under = tuple((x, x + 22) for x in (178, 233, 295, 353))
        assert _pdf([*_YEARS, *_LINES, under, 22, *_MORE]).count("\n| --- |") == 1
        assert _pdf([*_YEARS, *_LINES, 22, *_MORE]).count("\n| --- |") == 2

    def test_two_rules_between_them_are_the_end_of_one_and_the_begin_of_the_next(self):
        whole = ((58, 392),)
        assert _pdf([*_YEARS, *_LINES, whole, 8, whole, ["Costs"], *_MORE]).count("\n| --- |") == 2
        assert _pdf([*_YEARS, *_LINES, whole, 16, ["Costs"], whole, *_MORE]).count("\n| --- |") == 2

    def test_a_part_with_names_of_its_own_is_a_table_of_its_own(self):
        text = _pdf([*_YEARS, *_LINES, 12, ["LIABILITIES"], ["", "Number", "Percent", "Mean", "Median"], *_MORE])
        assert text.count("\n| --- |") == 2

    @pytest.mark.parametrize("between", [["Table 2: Costs"], [(60, "The costs of the regions are in the table that follows here.")]])
    def test_a_caption_or_a_sentence_between_them_keeps_them_apart(self, between):
        assert _pdf([*_YEARS, *_LINES, 12, between, 10, *_MORE]).count("\n| --- |") == 2

    def test_a_part_far_below_is_a_table_of_its_own(self):
        assert _pdf([*_YEARS, *_LINES, 90, *_MORE]).count("\n| --- |") == 2

    def test_a_part_with_other_columns_is_a_table_of_its_own(self):
        moved = [[cell if not place else (_x, cell) for place, (cell, _x) in enumerate(zip(row, (60, 205, 262, 325, 390), strict=True))]
                 for row in _MORE]
        assert _pdf([*_YEARS, *_LINES, 12, ["LIABILITIES"], *moved]).count("\n| --- |") == 2

    @pytest.mark.parametrize("widths", [(4, 3), (3, 4), (2, 3)])
    def test_a_part_with_more_or_fewer_columns_is_a_table_of_its_own(self, widths: tuple[int, int]):
        """The document could not be read at all."""
        upper, lower = widths
        rows = [row[:upper + 1] for row in (["", "2021", "2022", "2023", "2024"], *_LINES)]
        text = _pdf([*rows, 16, ["Employees"], 6, *(row[:lower + 1] for row in _MORE)])
        assert "| Rent | 235 |" in text and "Employees" in text and "| Employees |" not in text

    @pytest.mark.parametrize("line", ["2. Costs", "1 May 2024", "* p < 0.05", "n = 120", "Page 3", "See the notes.", "12,400", "- Costs", "Schedule B",
                                      "Date: 3 May", "and others", "www.example.com", "1 Estimated", "Unaudited", "USD million"])
    def test_a_line_that_is_no_title_of_rows_keeps_them_apart(self, line: str):
        assert _pdf([*_YEARS, *_LINES, 12, [line], 10, *_MORE]).count("\n| --- |") == 2

    def test_a_heading_numbered_by_a_letter_of_the_korean_alphabet_is_no_title_of_rows(self):
        assert _says_of_rows("비용") and not _says_of_rows("가. 비용")

    @pytest.mark.parametrize("names", [["", "(1)", "(2)", "(3)", "(4)"], ["Size", "36", "37", "38", "39"], ["Place", "1st", "2nd", "3rd", "4th"],
                                       ["Stop", "10 am", "11 am", "12 pm", "1 pm"],
                                       ["USD", "30 Jun", "31 Dec", "30 Jun", "31 Dec"], ["Size", "0.5 mm", "1.0 mm", "2.5 mm", "4.0 mm"],
                                       ["EUR", (170, "31.12.2020"), (225, "31.12.2021"), (290, "31.12.2022"), (345, "31.12.2023")], ["", "10", "15", "17", "12"]])
    def test_a_part_whose_names_are_numbers_has_a_header_of_its_own(self, names: list[str]):
        assert _pdf([*_YEARS, *_LINES, 12, ["Costs"], 10, names, *_MORE]).count("\n| --- |") == 2

    def test_a_title_like_that_over_the_table_is_of_a_table_of_its_own(self):
        """'Men' over the one and 'Women' over the other: with 'Women' a row of the first, 'Men' would stand over both."""
        assert _pdf([["Men"], 6, *_YEARS, *_LINES, 12, ["Women"], 10, *_MORE]).count("\n| --- |") == 2

    @pytest.mark.parametrize(("over", "gap"), [((60, "Men", 11), 6), ((75, "Men"), 6), ("Men", 45),
                                               ((60, "The men of all the regions together"), 6)])
    def test_a_line_over_the_table_set_in_another_way_is_no_title_like_it(self, over, gap: int):
        assert _pdf([[over], gap, *_YEARS, *_LINES, 12, ["Women"], 10, *_MORE]).count("\n| --- |") == 1

    def test_a_bold_title_over_the_part_alone_is_not_like_a_plain_line_over_the_table(self):
        rows = [["Men"], 6, *_YEARS, *_LINES, 12, [(60, "Women", "Helvetica-Bold")], 10, *_MORE]
        assert _drawn(rows).count("\n| --- |") == 1

    def test_numbers_that_do_not_step_up_are_values(self):
        for first in (["Rent", "3", "2", "1", "4"], ["Rent", "3%", "2%", "4%", "9%"], ["Rent", "1", "2", "7", "9"]):
            assert _pdf([*_YEARS, *_LINES, 12, ["Costs"], 10, first, *_MORE]).count("\n| --- |") == 1

    def test_two_numbers_that_step_up_are_values(self):
        rows = [row[:3] for row in ([*_YEARS, *_LINES])]
        assert _pdf([*rows, 12, ["Costs"], 10, ["Rent", "11", "12"], *(row[:3] for row in _MORE)]).count("\n| --- |") == 1

    def test_a_table_of_texts_has_no_part_of_numbers(self):
        desks = [["Name", "Desk", "Room", "Floor", "House"], ["Hall", "A", "B", "C", "D"], ["Ford", "E", "F", "G", "H"], ["Wood", "I", "J", "K", "L"]]
        assert _pdf([*desks, 24, ["Costs"], 8, *_MORE]).count("\n| --- |") == 2

    def test_a_table_without_names_takes_no_part(self):
        assert _pdf([*_LINES, 16, ["Costs"], 10, *_MORE]).count("\n| --- |") == 2

    def test_four_titles_or_one_far_from_the_rows_keep_them_apart(self):
        assert _pdf([*_YEARS, *_LINES, 12, ["Costs"], ["Fixed"], ["Yearly"], *_MORE]).count("\n| --- |") == 1
        assert _pdf([*_YEARS, *_LINES, 12, ["Costs"], ["Fixed"], ["Yearly"], ["Net"], *_MORE]).count("\n| --- |") == 2
        assert _pdf([*_YEARS, *_LINES, 12, ["Costs"], 40, *_MORE]).count("\n| --- |") == 2

    def test_a_text_beside_the_parts_keeps_them_apart(self):
        text = _pdf([*_YEARS, *_LINES, 6, [(400, "Mon")], -7, ["Costs"], 10, *_MORE])
        assert text.count("\n| --- |") == 2

    def test_rules_drawn_cell_by_cell_end_a_table_like_whole_ones(self):
        cells = ((58, 170), (170, 225), (225, 290), (290, 345), (345, 392))
        assert _pdf([*_YEARS, *_LINES, cells, 16, ["Costs"], cells, *_MORE]).count("\n| --- |") == 2

    def test_a_title_of_the_outline_stays_a_heading(self):
        assert "\n# Costs\n" in _drawn([*_YEARS, *_LINES, 12, ["Costs"], 10, *_MORE], entry="Costs")

    @pytest.mark.parametrize("line", ["B. Costs", "II. Costs", "A.2 Costs"])
    def test_a_title_the_outline_gives_without_its_number_stays_a_heading(self, line: str):
        assert f"\n# {line}\n" in _drawn([*_YEARS, *_LINES, 12, [line], 10, *_MORE], entry="Costs", at=line)

    def test_a_title_of_the_outline_over_two_lines_stays_a_heading(self):
        rows = [*_YEARS, *_LINES, 12, ["Costs of the"], ["Northern Regions"], 10, *_MORE]
        assert "\n# Costs of the Northern Regions\n" in _drawn(rows, entry="Costs of the Northern Regions", at="Costs of the")

    def test_a_line_down_the_page_beside_the_parts_keeps_them_apart(self):
        rows = [*_YEARS, *_LINES, 12, ["Costs"], 10, *_MORE]
        assert _drawn(rows).count("\n| --- |") == 1 and _drawn(rows, upright=58).count("\n| --- |") == 2

    @pytest.mark.parametrize("title", ["Panel B", (60, "Costs", 12)])
    def test_a_caption_or_a_larger_title_keeps_them_apart(self, title):
        assert _pdf([*_YEARS, *_LINES, 12, [title], 8, *_MORE]).count("\n| --- |") == 2
