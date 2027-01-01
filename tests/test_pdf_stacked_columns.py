"""Columns and rows of figures that stand in one cell of a ruled table, read from the figures."""

from io import BytesIO

import pytest
from reportlab.pdfgen.canvas import Canvas

from opendockit import convert


_NAMES = ["Public sector", "Private sector", "Agriculture", "Mining", "Services", "Total"]
_BLOCK = [("6,246.77", "6,450.35", "3.2"), ("63,753.45", "70,559.32", "10.6"), ("2,664.02", "2,884.60", "8.2"),
          ("1,564.11", "2,128.74", "36.1"), ("20,855.96", "23,084.98", "10.6"), ("70,000.22", "77,009.67", "10.0")]


def _page(texts: list[tuple[float, float, str]], lines: list[tuple[float, float, float, float]]) -> bytes:
    """A page with each text at (x, how far under the top of the table) and with the lines (x0, y0, x1, y1), measured so too."""
    file = BytesIO()
    pdf = Canvas(file, pagesize=(595, 842))
    pdf.setFont("Helvetica", 9)
    pdf.drawString(60, 760, "The results of the year for each of the sectors are set out in the table below.")
    for x, down, text in texts:
        pdf.drawString(x, 700 - down, text)
    for x0, y0, x1, y1 in lines:
        pdf.line(x0, 700 - y0, x1, 700 - y1)
    pdf.save()
    return file.getvalue()


def _block(rows: list[tuple[str, ...]], names: list[str] = _NAMES, head: tuple[str, ...] = ("2023", "2024", "Change"),
           at: tuple[float, ...] = (215, 320, 440), pitch: float = 14) -> bytes:
    """A table with a rule under its head and one behind the names: all rows are one row of two cells."""
    texts = [(70, 13, "Sector"), *((x, 13, text) for x, text in zip(at, head, strict=True))]
    for number, (name, row) in enumerate(zip(names, rows, strict=True)):
        texts += [(70, 34 + pitch * number, name), *((x, 34 + pitch * number, text) for x, text in zip(at, row, strict=True) if text)]
    foot = 28 + pitch * len(rows)
    return _page(texts, [(60, 0, 520, 0), (60, 20, 520, 20), (60, foot, 520, foot), *((x, 0, x, foot) for x in (60, 200, 520))])


def _text(data: bytes) -> str:
    return convert(data, "a.pdf").text


class TestABlockOfFigures:
    def test_each_figure_is_a_cell(self):
        text = _text(_block(_BLOCK))

        assert "| Sector | 2023 | 2024 | Change |" in text
        assert "| Private sector | 63,753.45 | 70,559.32 | 10.6 |" in text and "| Total | 70,000.22 | 77,009.67 | 10.0 |" in text

    def test_amounts_with_a_unit(self):
        rows = [("+1.5%", "+1.7%", "-0.1%pts"), ("+1.7%", "+1.7%", "0.0%pts"), ("+4.9%", "+3.6%", "+0.9%pts")] * 2

        assert "| Mining | +1.5% | +1.7% | -0.1%pts |" in _text(_block(rows))

    def test_names_with_marks(self):
        assert "| Mining | 1,564.11 | 2,128.74 | 36.1 |" in _text(_block(_BLOCK)).replace("- ", "")
        text = _text(_block(_BLOCK, [f"- {name}" for name in _NAMES]))

        assert "Mining | 1,564.11 | 2,128.74 | 36.1 |" in text

    def test_a_missing_figure(self):
        rows = [*_BLOCK[:3], ("1,564.11", "", "36.1"), *_BLOCK[4:]]

        assert "| Mining | 1,564.11 | | 36.1 |" in _text(_block(rows))

    def test_the_names_of_the_columns_on_two_lines(self):
        """The rows are ruled apart, and only the cell of the names holds two lines."""
        texts = [(70, 13, "Sector"), (215, 11, "Credit"), (215, 22, "granted"), (380, 11, "Yearly"), (380, 22, "change")]
        lines = [(60, 0, 520, 0), (60, 28, 520, 28), *((x, 0, x, 148) for x in (60, 200, 520))]
        for number, (name, row) in enumerate(zip(_NAMES, _BLOCK, strict=True)):
            down = 42 + 20 * number
            texts += [(70, down, name), (215, down, row[0]), (380, down, row[2])]
            lines.append((60, 48 + 20 * number, 520, 48 + 20 * number))

        text = _text(_page(texts, lines))

        assert "| Sector | Credit<br>granted | Yearly<br>change |" in text and "| Agriculture | 2,664.02 | 8.2 |" in text


class TestWhatIsLeftAlone:
    def test_two_rows(self):
        """With the names over them three lines: two amounts over their shares look the same."""
        assert "| 20,855.96 |" not in _text(_block(_BLOCK[4:], _NAMES[4:]))

    def test_names_out_of_step(self):
        """The rows are not found, and the names of the columns stay together as the figures do."""
        texts = [(70, 13, "Sector"), *((x, 13, text) for x, text in ((215, "2023"), (320, "2024"), (440, "Change")))]
        for number, (name, row) in enumerate(zip(_NAMES, _BLOCK, strict=True)):
            texts += [(70, 41 + 14 * number, name), *((x, 34 + 14 * number, text) for x, text in zip((215, 320, 440), row, strict=True))]
        text = _text(_page(texts, [(60, 0, 520, 0), (60, 20, 520, 20), (60, 120, 520, 120), *((x, 0, x, 120) for x in (60, 200, 520))]))

        assert "| Sector | 2023 2024 Change |" in text

    def test_columns_of_words(self):
        texts = [(70, 13, "Sector"), (215, 11, "Kind of"), (215, 22, "credit"), (380, 11, "Form of"), (380, 22, "payment")]
        lines = [(60, 0, 520, 0), (60, 28, 520, 28), *((x, 0, x, 148) for x in (60, 200, 520))]
        for number, name in enumerate(_NAMES):
            texts += [(70, 42 + 20 * number, name), (215, 42 + 20 * number, "granted"), (380, 42 + 20 * number, "monthly")]
            lines.append((60, 48 + 20 * number, 520, 48 + 20 * number))

        assert "| Mining | granted monthly |" in _text(_page(texts, lines))

        texts = [(x, down, "12" if text == "monthly" and down > 130 else text) for x, down, text in texts]
        assert "| Mining | granted monthly |" in _text(_page(texts, lines))

    def test_a_title_over_some_of_the_columns(self):
        """Parted at the strip it does not run over alone, the block would be left with half of its figures."""
        texts = [(70, 13, "Item"), (330, 13, "Amounts in thousands of euros"), *((x, 27, text) for x, text in ((215, "2023"), (330, "2024"), (440, "Diff")))]
        for number, (name, row) in enumerate(zip(_NAMES, _BLOCK, strict=True)):
            texts += [(70, 41 + 14 * number, name), *((x, 41 + 14 * number, text) for x, text in zip((215, 330, 440), row, strict=True))]
        text = _text(_page(texts, [(60, 0, 520, 0), (60, 118, 520, 118), *((x, 0, x, 118) for x in (60, 200, 520))]))

        assert "6,246.77 6,450.35 3.2" in text or "| Public sector | 6,246.77 | 6,450.35 | 3.2 |" in text

    def test_lines_that_are_no_rows(self):
        """A cell of a form with four labels and their figures: no other cell says that they are rows."""
        labels = [("Employees", "90"), ("At this place", "12"), ("Women", "31"), ("Part time", "14")]
        texts = [(70, 14, "Company"), (215, 14, "Example Limited"), (70, 34, "Staff"), (70, 98, "Head"), (215, 98, "A. Smith")]
        texts += [(x, 34 + 13 * line, text) for line, row in enumerate(labels) for x, text in zip((215, 400), row, strict=True)]
        text = _text(_page(texts, [(60, y, 520, y) for y in (0, 20, 84, 104)] + [(x, 0, x, 104) for x in (60, 200, 520)]))

        assert "| Staff | Employees 90<br>At this place 12<br>Women 31<br>Part time 14 |" in text


def _groups(blocks: list[tuple[str, list[tuple[str, ...]]]]) -> str:
    """A table with a rule under each group: its name, and its items with their figures in one cell."""
    texts, lines, down = [(70, 13, "Group"), (215, 13, "Item"), (330, 13, "Plan"), (440, 13, "Spent")], [(60, 0, 520, 0), (60, 20, 520, 20)], 20
    for name, rows in blocks:
        texts += [(70, down + 14 + 14 * line, part) for line, part in enumerate(name.split("/"))]
        texts += [(x, down + 14 + 14 * line, text) for line, row in enumerate(rows) for x, text in zip((215, 330, 440), row, strict=True) if text]
        down += 14 * len(rows) + 8
        lines.append((60, down, 520, down))
    return _text(_page(texts, [*lines, *((x, 0, x, down) for x in (60, 200, 520))]))


class TestPartsOfATable:
    """The columns of a row of the table are kept only where its own lines are found to be rows."""

    _STAFF = ("Staff/full time/4 people", [("Salary", "1,200", "1,100"), ("Bonus", "300", "280"), ("Insurance", "150", "150")])

    def test_a_group_that_stays_whole(self):
        """One name beside three items, one of them without a figure: which one is seen in the lines alone."""
        text = _groups([self._STAFF, ("Rooms", [("Rent", "500", "500"), ("Paper", "", "75"), ("Phone", "20", "18")])])

        assert "<td>Bonus</td><td>300</td><td>280</td>" in text
        assert '<td colspan="3">Rent 500 500<br>Paper 75<br>Phone 20 18</td>' in text

    def test_a_group_beside_single_rows(self):
        single = [(name, [(item, "1,200", "1,100")]) for name, item in zip("ABCDEFGHI", _NAMES + _NAMES, strict=False)]
        text = _groups([*single, ("Rooms", [("Rent", "500", "500"), ("Paper", "80", "75"), ("Phone", "20", "18")])])

        assert "<td>Mining</td><td>1,200</td><td>1,100</td>" in text and "Rent 500 500<br>Paper 80 75<br>Phone 20 18" in text


class TestATextBesideFigures:
    """Set at the pitch of the rows, a text is still none of their columns."""

    _RESULTS = ["Anna 12 3", "Bert 9 4", "Carl 7 1", "Dora 3 0", "Emil 2 2", "Fritz 2 1", "Gert 1 0", "Hans 1 1"]

    def _beside(self, lines: list[str], left: bool = False) -> str:
        block, other = ((330, 420, 480), 70) if left else ((70, 150, 190), 230)
        texts = [(70, 13, "First"), (330 if left else 230, 13, "Second")]
        for number, (result, line) in enumerate(zip(self._RESULTS, lines, strict=False)):
            texts += [(x, 34 + 14 * number, text) for x, text in zip(block, result.split(), strict=True)] + [(other, 34 + 14 * number, line)]
        foot = 28 + 14 * len(lines)
        return _text(_page(texts, [(60, 0, 520, 0), (60, 20, 520, 20), (60, foot, 520, foot),
                                   *((x, 0, x, foot) for x in (60, 320 if left else 220, 520))]))

    def test_a_column_of_words(self):
        assert "<td>Bert</td><td>9</td><td>4</td><td>Second team</td>" in self._beside(["First team", "Second team"] * 3)

    @pytest.mark.parametrize("lines", [
        ["Shake the bottle", "before use.", "Take with water,", "not with milk.", "Keep it cool", "and dry."],
        ["- Anna was hurt", "- Bert left early", "- rain in the", "second half", "- no cards", "- no goals"],
        ["Paid by the club,", "The first of May,", "A new team,", "In Bern,", "At noon,", "By train"],
    ])
    def test_a_text_or_a_list(self, lines):
        text = self._beside(lines)

        assert "Anna 12 3" in text and "Bert 9 4" in text

    def test_sentences_at_the_left(self):
        text = self._beside(["The team that scored two goals held on", "until the end. In the second half rain", "grew stronger and neither of the teams",
                             "had many chances. A goal just before", "the end kept the match open. The next", "match is on the third of the month."], left=True)

        assert "Bert 9 4" in text

    def test_the_sentences_of_a_script_without_spaces(self):
        from opendockit.extractors._pdf_value_rows import _is_a_text

        def marks(*lines: str) -> bool:
            return _is_a_text([[{"text": letter} for letter in line] for line in lines])

        assert marks("\u9003\u3052\u5207\u3063\u305f\u3002\u5f8c\u534a\u306f", "\u96e8")
        assert marks("\uc774\uacbc\ub2e4.\ud6c4\ubc18", "\ube44")
        assert not marks("\u8cc7\u7523\u306e\u90e8", "\uff08\u3046\u3061\u57fa\u672c\u8ca1\u7523\uff09", "1.\ub300\ucd9c", "Misc.Income")


def _statement(names: list[tuple[float, str]], figures: list[tuple[float, str, str]]) -> str:
    """A balance sheet: the rules of its rows begin behind the names, which stand in one cell down to the foot."""
    texts = [(70, 13, "Item"), (215, 13, "2024"), (375, 13, "2023"), *((70, down, name) for down, name in names)]
    texts += [(x, down, text) for down, *row in figures for x, text in zip((215, 375), row, strict=True)]
    return _text(_page(texts, [(60, 0, 520, 0), (60, 20, 520, 20), (200, 76, 520, 76), (200, 96, 520, 96), (60, 152, 520, 152),
                               *((x, 0, x, 152) for x in (60, 200, 360, 520))]))


class TestNamesInOneCell:
    """Of rows of figures that are ruled apart, with a total between them."""

    _FIGURES = [(34, "4,470", "13,126"), (50, "190", "191"), (66, "3,279", "807"), (90, "7,939", "14,124"),
                (110, "1,613", "1,597"), (126, "479", "449"), (142, "301", "302")]
    _NAMED = ["Cash", "Petty cash", "Receivables", "Current assets", "Vehicles", "Equipment", "Securities"]

    def test_each_name_stands_beside_its_figures(self):
        text = _statement([(row[0], name) for row, name in zip(self._FIGURES, self._NAMED, strict=True)], self._FIGURES)

        for name, (_, first, second) in zip(self._NAMED, self._FIGURES, strict=True):
            assert f"| {name} | {first} | {second} |" in text

    def test_a_name_across_the_end_of_a_row(self):
        """The names are not set by the rows of the figures."""
        names = [(row[0], name) for row, name in zip(self._FIGURES, self._NAMED, strict=True)]
        text = _statement([*names[:3], (79, "Current assets"), *names[4:]], self._FIGURES)

        assert "| Cash | 4,470 | 13,126 |" not in text

    def test_cells_that_end_at_different_heights(self):
        """A rate table whose first columns of figures end below the others: parted, the rest of them would stand in one cell."""
        texts = [(70, 13, "Age"), *((x, 13, text) for x, text in ((150, "2 years"), (260, "4 years"), (400, "Life")))]
        for line in range(12):
            texts += [(x, 34 + 14 * line, str(start + line)) for x, start in ((70, 41), (150, 110), (260, 230), (400, 350))]
        ends = [(60, 154, 250, 154), (250, 112, 520, 112)]
        text = _text(_page(texts, [(60, 0, 520, 0), (60, 20, 520, 20), (60, 196, 520, 196), *ends,
                                   *((x, 0, x, 196) for x in (60, 140, 250, 390, 520))]))

        assert "| 41 |" not in text and "350<br>351" in text

    def test_names_with_marks(self):
        text = _statement([(row[0], f"- {name}") for row, name in zip(self._FIGURES, self._NAMED, strict=True)], self._FIGURES)

        assert "Petty cash | 190 | 191 |" in text

    def test_a_text(self):
        names = ["Paid by the club,", "The first of May,", "A new team,", "In Bern,", "At noon,", "By train,", "All in"]
        text = _statement([(row[0], name) for row, name in zip(self._FIGURES, names, strict=True)], self._FIGURES)

        assert "| Paid by the club, | 4,470 |" not in text

    def test_two_columns_of_names(self):
        texts = [(70, 13, "Item"), (150, 13, "Unit"), (215, 13, "2024"), (375, 13, "2023")]
        for (down, first, second), name in zip(self._FIGURES, self._NAMED, strict=True):
            texts += [(70, down, name), (150, down, "EUR"), (215, down, first), (375, down, second)]
        text = _text(_page(texts, [(60, 0, 520, 0), (60, 20, 520, 20), (200, 76, 520, 76), (200, 96, 520, 96), (60, 152, 520, 152),
                                   *((x, 0, x, 152) for x in (60, 145, 200, 360, 520))]))

        assert "| Petty cash | EUR | 190 | 191 |" in text and "| Current assets | EUR | 7,939 | 14,124 |" in text

    def test_the_title_of_a_group_beside_the_names(self):
        """However many lines it has: the names of the rows are there."""
        texts = [(65, 13, "Region"), (120, 13, "Item"), (215, 13, "2024"), (375, 13, "2023")]
        for (down, first, second), title, name in zip(self._FIGURES, ["North", "Coast", "Islands", "Centre", "South", "Hills", "Lakes"],
                                                      ["Wine", "Oil", "Wheat", "Total", "Fruit", "Wool", "Fish"], strict=True):
            texts += [(65, down, title), (120, down, name), (215, down, first), (375, down, second)]
        text = _text(_page(texts, [(60, 0, 520, 0), (60, 20, 520, 20), (110, 76, 520, 76), (110, 96, 520, 96), (60, 152, 520, 152),
                                   *((x, 0, x, 152) for x in (60, 110, 200, 360, 520))]))

        assert "| North | Wine |" not in text and "| North Coast Islands Centre" in text

    def test_a_text_beside_some_of_the_rows(self):
        """Its last lines go on from one to the next: so do the first ones."""
        names = ["Taken from the books", "Checked by A. Smith", "All in thousands", "Given to the board", "The figures of the last year come from", "the accounts of the company,", "which were checked."]
        text = _statement([(row[0], name) for row, name in zip(self._FIGURES, names, strict=True)], self._FIGURES)

        assert "| Taken from the books | 4,470 | 13,126 |" not in text

    @pytest.mark.parametrize("name", ["Assets", "Assets of the year"])
    def test_one_name_for_all_rows(self, name):
        text = _statement([(60, name)], self._FIGURES)

        assert text.count(f"| {name} |") == 7 and f"| {name} | 190 | 191 |" in text
