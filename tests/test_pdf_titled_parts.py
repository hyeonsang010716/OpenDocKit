"""Ruled tables of a PDF whose sections are parted by a title without borders of its own: one table."""

from collections.abc import Callable
from io import BytesIO

import pytest
from reportlab.pdfgen import canvas

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_model import _Line, _Page, _Table
from opendockit.extractors._pdf_titled_parts import _join_ruled_parts_under_titles
from tests.timing import fastest


_EDGES = (50, 170, 240, 310, 380)
_NAMES = ["Item", "Code", "This year", "Last year"]
_ASSETS = [["Cash", "01", "1,350", "1,610"], ["Stock", "02", "1,460", "1,521"]]
_DEBTS = [["Loans", "03", "2,350", "2,610"], ["Taxes", "04", "3,460", "3,521"]]


def _grid(pdf: canvas.Canvas, y: float, rows: list[list[str]], sides=_EDGES, without=()) -> None:
    """A grid drawn cell by cell from `y` down, without the named sides of some cells (row, column, side), which merges them."""
    for row, texts in enumerate(rows):
        top = y - 14 * row
        for column, text in enumerate(texts):
            left, right = sides[column], sides[column + 1]
            if (row, column, "top") not in without:
                pdf.line(left, top, right, top)
            if (row, column, "left") not in without:
                pdf.line(left, top, left, top - 14)
            pdf.drawString(left + 4, top - 10, text)
        pdf.line(sides[-1], top, sides[-1], top - 14)
    pdf.line(sides[0], y - 14 * len(rows), sides[-1], y - 14 * len(rows))


def _pdf(*parts, edges=_EDGES, entry: str = "", after: Callable[[canvas.Canvas], None] | None = None) -> str:
    """Each part is a grid of rows of 14 points, or (gap, lines) between two grids, each line as (x, text)."""
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(450, 600))
    pdf.setFont("Helvetica", 9)
    y = 520.0
    for part in parts:
        if isinstance(part, tuple):
            gap, lines = part
            for row, (x, text) in enumerate(lines):
                pdf.drawString(x, y - gap + 4 + row * 11, text)
                if text == entry:
                    pdf.bookmarkHorizontal("entry", x, y)
                    pdf.addOutlineEntry(entry, "entry")
            y -= gap
            continue
        sides = part[0] if isinstance(part[0], tuple) else edges
        rows = [row for row in part if isinstance(row, list)]
        for x in sides:
            pdf.line(x, y, x, y - 14 * len(rows))
        for count in range(len(rows) + 1):
            pdf.line(sides[0], y - 14 * count, sides[-1], y - 14 * count)
        for row in rows:
            y -= 14
            for x, text in zip(sides, row, strict=False):
                pdf.drawString(x + 4, y + 4, text)
    if after:
        after(pdf)
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


def _line(text: str, top: float, **more) -> _Line:
    return _Line(**{"text": text, "size": 8, "bold": False, "x0": 30, "x1": 60, "top": top, "bottom": top + 8} | more)


def _page(*lines: _Line, upper: dict | None = None, lower: dict | None = None) -> _Page:
    """Two tables of one row, from 0 to 10 and from 20 to 30, as the search for tables hands them on."""
    def part(top: float, row: list[str], more: dict) -> _Table:
        return _Table(top=top, text="", bottom=top + 10, x0=0, x1=90, rows=[row], bands=((top, top + 10),), spans=((0, 30), (30, 60), (60, 90)),
                      cells=tuple((x, top, x + 30, top + 10) for x in (0, 30, 60)), **more)
    return _Page(number=1, width=100, height=100, has_images=False, view=(0, 0, 100, 100), lines=list(lines),
                 tables=[part(0, ["Item", "Code", "Sum"], upper or {}), part(20, ["Loans", "5", "1,350"], lower or {})])


def _tables(text: str) -> int:
    return text.count("| --- |\n") + text.count("<table>")


class TestJoined:
    def test_the_title_is_a_row_over_all_columns(self):
        text = _pdf([_NAMES, *_ASSETS], (14, [(150, "Debts of the firm")]), _DEBTS)

        assert text == ("<table>\n<tr><th>Item</th><th>Code</th><th>This year</th><th>Last year</th></tr>\n"
                        "<tr><td>Cash</td><td>01</td><td>1,350</td><td>1,610</td></tr>\n<tr><td>Stock</td><td>02</td><td>1,460</td><td>1,521</td></tr>\n"
                        "<tr><td colspan=\"4\">Debts of the firm</td></tr>\n"
                        "<tr><td>Loans</td><td>03</td><td>2,350</td><td>2,610</td></tr>\n<tr><td>Taxes</td><td>04</td><td>3,460</td><td>3,521</td></tr>\n</table>")

    def test_a_header_alone_and_three_parts(self):
        text = _pdf([_NAMES], (14, [(150, "Assets")]), _ASSETS, (14, [(150, "Debts")]), _DEBTS)

        assert _tables(text) == 1 and text.count("colspan=\"4\"") == 2
        assert text.index("Assets") < text.index("Cash") < text.index("Debts") < text.index("Loans")


    def test_a_title_that_is_set_otherwise_than_the_one_over_the_table(self):
        """The caption of the whole table, at its side, and the title of a section in the middle."""
        assert _tables(_pdf((14, [(50, "Balance of the firm")]), [_NAMES, *_ASSETS], (14, [(190, "Debts")]), _DEBTS)) == 1

    @pytest.mark.parametrize("line", [
        "The table shows the position of the firm at the end of the year.", "(in thousands of euros)", "Table 1: Position of the firm"])
    def test_a_line_over_the_table_that_names_no_section(self, line: str):
        assert _tables(_pdf((14, [(50, line)]), [_NAMES, *_ASSETS], (14, [(54, "Debts")]), _DEBTS)) == 1

    def test_a_title_over_a_table_beside_it(self):
        page = _page(_line("Assets", -10, x0=95, x1=125), _line("Debts", 11, x0=89, x1=90))
        _join_ruled_parts_under_titles(page)
        assert len(page.tables) == 1

    def test_a_line_far_over_the_table_is_not_its_title(self):
        assert _tables(_pdf((14, [(150, "Assets")]), (50, []), [_NAMES, *_ASSETS], (14, [(150, "Debts")]), _DEBTS)) == 1

    def test_merged_cells_of_the_lower_part(self):
        """Over rows, which a part alone does not state, and over columns."""
        def lower(pdf: canvas.Canvas) -> None:
            _grid(pdf, 464, [["Loans", "03", "2,350", "2,610"], ["", "04", "3,460", "3,521"], ["Sum", "", "5,810", "6,131"]],
                  without=((1, 0, "top"), (2, 1, "left")))

        text = _pdf([_NAMES, *_ASSETS], (14, [(150, "Debts")]), after=lower)
        assert "<td rowspan=\"2\">Loans</td><td>03</td>" in text and "<td colspan=\"2\">Sum</td><td>5,810</td>" in text

    def test_cells_over_rows_alone(self):
        def lower(pdf: canvas.Canvas) -> None:
            _grid(pdf, 464, [["Loans", "03", "2,350", "2,610"], ["", "04", "3,460", "3,521"]], without=((1, 0, "top"),))

        text = _pdf([_NAMES, *_ASSETS], (14, [(150, "Debts")]), after=lower)
        assert "<td rowspan=\"2\">Loans</td><td>03</td>" in text and text.count("Loans") == 1

    def test_the_state_of_the_joined_table(self):
        """What the later steps place pictures by and carry over the page is that of both parts, in the rows and cells of the one."""
        page = _page(_line("Debts", 11), upper={"cell_lines": {0: (1.0,)}}, lower={"cell_lines": {1: (21.0,)}, "open_below": (2,)})
        _join_ruled_parts_under_titles(page)

        table, = page.tables
        assert not page.lines and table.bottom == 30 and table.bands == ((0, 10), (10, 20), (20, 30))
        assert table.cells[3] == (0, 10, 90, 20) and table.cells[4] == (0, 20, 30, 30) and len(table.cells) == 7
        assert table.cell_lines == {0: (1.0,), 5: (21.0,)} and table.open_below == (2,) and table.merges == ((1, 0, 1, 3),)
        assert table.text.count("\n") == 3 and "Loans" in table.text

    @pytest.mark.parametrize("over", [
        _line("Assets", -10, bold=True), _line("Assets", -10, size=10), _line("Assets", -45), _line("Debts", -10, x0=0, x1=20)])
    def test_a_line_over_the_table_that_is_no_title_like_it(self, over: _Line):
        """In bold, in another size, far above, or the same word at another place."""
        page = _page(over, _line("Debts", 11))
        _join_ruled_parts_under_titles(page)
        assert len(page.tables) == 1

    def test_one_value_among_words(self):
        assert _tables(_pdf([_NAMES, *_ASSETS], (14, [(150, "Debts")]), [["Loans", "won", "5", "-"], *_DEBTS])) == 1

    def test_tables_side_by_side(self):
        """The title of the one on the right is not between the parts of the left one."""
        def right(pdf: canvas.Canvas) -> None:
            _grid(pdf, 520, [["A", "B"], ["x", "y"], ["z", "w"]], sides=(400, 420, 440))
            pdf.drawString(402, 468, "Other")

        text = _pdf([_NAMES, *_ASSETS], (14, [(150, "Debts")]), _DEBTS, after=right)
        assert "<td colspan=\"4\">Debts</td>" in text and "Other" in text


class TestApart:
    @pytest.mark.parametrize("names", [_NAMES, ["Item", "Code", "2025", "2026"], ["", "1", "2", "3"], ["Size", "36", "37", "38"], ["Kind", "Sum", "Rate", "Part"],
                                       ["Voltage", "110", "220", "380"], ["Item", "1", "2", "Total"], ["Rank", "3", "2", "1"], ["Item", "31.12.2025", "30.6.2025", "31.12.2024"],
                                       ["Class", "1A", "1B", "2A"], ["Item", "Unit", "$", "%"], ["", "03", "2,350", "2,610"]])
    def test_a_part_with_names_of_its_own(self, names: list[str]):
        assert _tables(_pdf([_NAMES, *_ASSETS], (14, [(150, "Debts")]), [names, *_DEBTS])) == 2

    @pytest.mark.parametrize("between", [
        (14, []), (30, [(150, "Debts")]), (22, [(150, "Debts"), (150, "And others")]), (14, [(150, "See the notes.")]), (14, [(150, "Table 2: Debts")]),
        (14, [(150, "2. Debts")]), (14, [(330, "Debts of the firm and more")]), (14, [(54, "Bonds 05 1,350")]), (14, [(54, "Bonds" + " " * 40 + "none")])])
    def test_no_line_or_one_that_is_no_title_of_rows(self, between: tuple):
        assert _tables(_pdf([_NAMES, *_ASSETS], between, _DEBTS)) == 2

    def test_other_columns(self):
        moved = [(50, 160, 240, 310, 380), *_DEBTS]
        assert _tables(_pdf([_NAMES, *_ASSETS], (14, [(150, "Debts")]), moved)) == 2
        fewer = [(50, 170, 240, 380), *(row[:3] for row in _DEBTS)]
        assert _tables(_pdf([_NAMES, *_ASSETS], (14, [(150, "Debts")]), fewer)) == 2

    def test_an_upper_part_without_names(self):
        assert _tables(_pdf(_ASSETS, (14, [(150, "Debts")]), _DEBTS)) == 2

    def test_a_title_of_the_outline_stays_a_heading(self):
        assert "# Debts\n" in _pdf([_NAMES, *_ASSETS], (14, [(150, "Debts")]), _DEBTS, entry="Debts")

    @pytest.mark.parametrize(("first", "second"), [((50, "Assets"), (50, "Debts")), ((90, "Heat 1"), (150, "Heat 2")), ((90, "Group A"), (150, "Group B")),
                                                   ((90, "Part III"), (150, "Part IV")), ((150, "First heat"), (150, "Second heat")),
                                                   ((50, "Balance sheet of the parent company"), (50, "Balance sheet of the group")),
                                                   ((201, "Men"), (195, "Women"))])
    def test_a_title_like_it_over_the_upper_one(self, first: tuple[int, str], second: tuple[int, str]):
        """They are the titles of two tables, wherever they stand and however long they are."""
        assert _tables(_pdf((14, [first]), [_NAMES, *_ASSETS], (14, [second]), _DEBTS)) == 2

    @pytest.mark.parametrize(("size", "count"), [(9, 1), (10, 1), (11, 2), (13, 2)])
    def test_a_title_larger_than_the_cells_is_a_heading(self, size: int, count: int):
        def title(pdf: canvas.Canvas) -> None:
            pdf.setFont("Helvetica-Bold", size)
            pdf.drawString(150, 460, "Sales in the south")

        text = _pdf([_NAMES, *_ASSETS], (26 if size > 10 else 22, []), _DEBTS, after=title)
        assert _tables(text) == count and ("# Sales in the south\n" in text) is (count == 2)

    @pytest.mark.parametrize("over", [_line("Assets", -10), _line("Assets", -30), _line("Part \u2160", -10, x0=0, x1=20)])
    def test_a_line_over_the_table_that_is_a_title_like_it(self, over: _Line):
        page = _page(over, _line("Part \u2161" if "Part" in over.text else "Debts", 11))
        _join_ruled_parts_under_titles(page)
        assert len(page.tables) == 2

    @pytest.mark.parametrize("part", ["upper", "lower"])
    def test_a_header_in_two_levels(self, part: str):
        """Its merged cells are in other rows than the ones of the table (`_Table.unmerged_header`)."""
        page = _page(_line("Debts", 11), **{part: {"unmerged_header": (("a",), ("b",), ("c",))}})
        _join_ruled_parts_under_titles(page)
        assert len(page.tables) == 2

    def test_a_gap_wider_than_a_row_on_a_page_with_a_large_title(self):
        page = _page(_line("Report", 60, size=20, bottom=80), _line("Debts", 11, size=3, bottom=14))
        _join_ruled_parts_under_titles(page)
        assert len(page.tables) == 2

    def test_two_columns(self):
        """A list of names and values has no columns to tell one table by."""
        rows = [["Item", "Sum"], ["Cash", "1,350"]]
        assert _tables(_pdf([(50, 170, 380), *rows], (14, [(150, "Debts")]), [(50, 170, 380), ["Loans", "2,350"], ["Taxes", "3,460"]])) == 2


@pytest.mark.timing
def test_many_tables_on_a_page():
    def page(count: int) -> _Page:
        def table(top: float) -> _Table:
            return _Table(top=top, text="", bottom=top + 10, x0=0, x1=90, rows=[["Item", "a", "b"]], bands=((top, top + 10),),
                          spans=((0, 30), (30, 60), (60, 90)), cells=((0, top, 90, top + 10),))
        lines = [_Line(text="Debts", size=8, bold=False, x0=0, x1=30, top=20 * at + 11, bottom=20 * at + 19) for at in range(count)]
        return _Page(number=1, width=100, height=20 * count, lines=lines, tables=[table(20 * at) for at in range(count)],
                     has_images=False, view=(0, 0, 100, 20 * count))

    small, large = page(200), page(800)
    assert fastest(lambda: _join_ruled_parts_under_titles(large)) < 16 * 3 * fastest(lambda: _join_ruled_parts_under_titles(small)) + 0.1
