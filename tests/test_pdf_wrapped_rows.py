"""The lines of a long cell are one row of a table that is set with more space between its rows than between its lines."""

import pytest

from opendockit import convert
from opendockit.extractors import _pdf_named_tables
from opendockit.extractors._pdf_named_tables import _part_a_phrase
from opendockit.extractors._pdf_wrapped_rows import _lines_that_go_on
from tests.test_pdf_named_tables import _pdf


_STUDIES = (("Delcher (2023)", ("Fatal overdoses and the places", "where they occurred in a county", "of the state"),
             ("Overdoses were found in more", "places than in the years before")),
            ("Sibbesen (2023)", ("Characteristics of the deaths", "in a state over three years"),
             ("Use has increased in the state,", "with other drugs in most of the", "deaths that were studied")),
            ("Karissa and others", ("Illicit drugs in the deaths of", "twenty states of the country"),
             ("No group of people is affected", "more often than another one")))


def _text(row_space: float, studies: tuple = _STUDIES) -> str:
    """A table of studies whose lines are 12 points apart, and its rows `row_space` more."""
    def draw(canvas):
        canvas.setFont("Helvetica", 10)
        canvas.drawString(72, 700, "Table 1: The studies.")
        y = 680
        for x, name in ((72, "Study"), (180, "Subject"), (360, "Result")):
            canvas.drawString(x, y, name)
        canvas.line(72, y + 12, 530, y + 12)
        canvas.line(72, y - 5, 530, y - 5)
        y -= 17
        for name, *columns in studies:
            for x, lines in zip((72, 180, 360), (name.split("\n"), *columns), strict=True):
                for number, line in enumerate(lines):
                    canvas.drawString(x, y - 12 * number, line)
            y -= 12 * max(map(len, columns)) + row_space
        canvas.line(72, y + 6, 530, y + 6)

    return convert(_pdf(draw), "a.pdf").text


class TestRowsToldByTheirSpace:
    def test_the_lines_of_a_cell_are_one_row(self):
        text = _text(4)

        for name, *columns in _STUDIES:
            assert f"| {name} | {' | '.join('<br>'.join(lines) for lines in columns)} |" in text

    def test_a_name_on_two_lines(self):
        text = _text(4, (*_STUDIES[:2], ("Karissa\nand others", *_STUDIES[2][1:])))

        assert f"| Karissa<br>and others | {'<br>'.join(_STUDIES[2][1])} | {'<br>'.join(_STUDIES[2][2])} |" in text

    def test_rows_without_a_first_cell_are_rows_where_the_space_says_so(self):
        text = _text(4, (_STUDIES[0], ("", *_STUDIES[1][1:]), _STUDIES[2]))

        assert f"| | {'<br>'.join(_STUDIES[1][1])} | {'<br>'.join(_STUDIES[1][2])} |" in text

    def test_a_row_with_one_cell_is_a_row_where_the_space_says_so(self):
        text = _text(3, (*_STUDIES, ("", ("Deaths after the end of it",), ())))

        assert "| | Deaths after the end of it | |" in text

    def test_lines_as_far_apart_as_the_rows_stay_as_they_were(self):
        assert "Fatal overdoses and the places<br>where" not in _text(0)


def _groups(rows: list[tuple[str, ...]], after: tuple[int, ...], xs: tuple[int, ...] = (72, 180, 300)) -> str:
    """A table of rows of one line, 12 points apart, with 4 more after some of them."""
    def draw(canvas):
        canvas.setFont("Helvetica", 10)
        canvas.drawString(72, 700, "Table 1: The variables.")
        for x, name in zip(xs, ("Variable", "Kind", "Meaning"), strict=True):
            canvas.drawString(x, 680, name)
        canvas.line(72, 692, 530, 692)
        canvas.line(72, 675, 530, 675)
        y = 663
        for number, row in enumerate(rows):
            for x, text in zip(xs, row, strict=True):
                canvas.drawString(x, y, text)
            y -= 16 if number in after else 12
        canvas.line(72, y + 6, 530, y + 6)

    return convert(_pdf(draw), "a.pdf").text


class TestRowsOfOneLine:
    """Rows that stand in groups with some space after each are not the lines of long cells."""

    _ROWS = [("age", "numeric", "age of the patient at the visit"), ("sex", "factor", "sex in the passport"),
             ("bmi", "numeric", "weight by the square of the height"), ("smoke", "factor", "smoker now or before"),
             ("sbp", "numeric", "pressure at the first visit"), ("dbp", "numeric", "pressure between two beats"),
             ("chol", "numeric", "cholesterol in the blood"), ("hba", "numeric", "sugar over three months"),
             ("arm", "factor", "treatment that was drawn"), ("site", "factor", "clinic of the visit")]

    def test_a_little_space_after_every_fifth_row(self):
        text = _groups(self._ROWS, (4,))

        assert all(f"| {' | '.join(row)} |" in text for row in self._ROWS)

    def test_a_title_over_each_group(self):
        rows = [("Patient", "", ""), *self._ROWS[:4], ("Laboratory", "", ""), *self._ROWS[4:8]]

        text = _groups(rows, (4,))

        assert all(f"| {' | '.join(row)} |" in text for row in self._ROWS[:8])


class TestAPhraseInTwoColumns:
    """A cell that reaches to the next column says that the columns stand in the wrong place."""

    _COLUMNS = [(0, 95), (100, 200)]

    @pytest.mark.parametrize(("row", "parted"), [
        ([(0, 40, "Yes"), (110, 140, "No")], False),
        ([(0, 40, "Yes"), (42.5, 60, "and"), (110, 140, "No")], False),
        ([(0, 60, "Yes"), (80, 97, "and"), (99.5, 150, "manoeuvres"), (170, 190, "No")], True),
        ([(0, 60, "Yes"), (80, 97, "and"), (102, 150, "manoeuvres"), (170, 190, "No")], False),
        ([(0, 60, "Title"), (62.5, 97, "of"), (99.5, 150, "a"), (152, 190, "group")], False)])  # over both columns
    def test_words_as_near_as_in_a_sentence(self, row, parted):
        assert _part_a_phrase([row], self._COLUMNS, 10) is parted


    def test_such_a_reading_does_not_replace_the_table_that_was_found(self, monkeypatch):
        assert "<br>where they occurred" in _text(4)

        monkeypatch.setattr(_pdf_named_tables, "_part_a_phrase", lambda *_: True)

        assert "<br>where they occurred" not in _text(4)


class TestLinesThatGoOn:
    """`cells` of a table of two rows, their lines 12 points apart, and 16 between the rows."""

    _CELLS = [["A", "One", "Two"], ["", "of the", "and it"], ["", "in the", "goes"], ["B", "Three", "Four"], ["", "on a", "with"],
              ["", "by the", "it"], ["", "way", ""]]
    _MIDDLES = [0, 12, 24, 40, 52, 64, 76]

    def _found(self, cells=None, middles=None, bands=None):
        return _lines_that_go_on(cells or self._CELLS, middles or self._MIDDLES, bands or [1] * 7, 10)

    def test_they_are_found_by_the_space(self):
        assert self._found() == {1, 2, 4, 5, 6}

    def test_a_line_after_a_rule_is_a_row(self):
        assert self._found(bands=[1, 1, 1, 1, 2, 2, 2]) == {1, 2, 5, 6}

    @pytest.mark.parametrize("middles", [
        [0, 12, 24, 36, 48, 60, 72], [0, 12, 24, 37, 49, 61, 73], [0, 6, 12, 28, 34, 40, 46], [0, 16, 32, 52, 68, 84, 100]])
    def test_where_the_space_tells_no_rows(self, middles):
        assert not self._found(middles=middles)

    def test_the_first_space_that_is_larger_tells_the_rows(self):
        assert self._found(middles=[0, 12, 24, 40, 52, 90, 102]) == {1, 2, 4, 6}

    def test_numbers_under_numbers_are_rows(self):
        cells = [list(row) for row in self._CELLS]
        for above, below in (("12", "15"), ("71.2 (8.1)", "68.0 (7.4)"), ("0.4\u20131.9", "< 0.001")):
            cells[1][2], cells[2][2] = above, below
            assert not self._found(cells)
        cells[1][2], cells[2][2] = "12", "of them"
        assert self._found(cells)

    def test_a_name_under_a_line_without_one_begins_a_row(self):
        cells = [list(row) for row in self._CELLS]
        cells[2][0] = "C"

        assert self._found(cells) == {1, 4, 5, 6}

    @pytest.mark.parametrize(("named", "gone", "is_read"), [
        (True, 0, False), (True, 3, False), (True, 6, False), (False, 0, False), (False, 1, True)])
    def test_rows_of_one_line_fill_the_same_columns(self, named, gone, is_read):
        """Ten rows of one line in two groups, with names in the first column or none; the cells of `gone` of them end before."""
        ended = (4, 9, 3, 8, 2, 7)[:gone]
        cells = [["A" if named or number in (0, 5) else "", "one", "" if number in ended else "two"] for number in range(10)]
        middles = [12 * number + (4 if number > 4 else 0) for number in range(10)]

        assert bool(_lines_that_go_on(cells, middles, [1] * 10, 10)) is is_read

    def test_lines_that_begin_with_capitals_are_rows(self):
        cells = [[text.capitalize() for text in row] for row in self._CELLS]
        assert not self._found(cells)
        cells[1][1:], cells[2][1] = ["of the", "and it"], "in the"
        assert not self._found(cells)  # three of nine
        cells[2][2] = "goes"
        assert self._found(cells) == {1, 2, 4, 5, 6}  # four of them

    def test_too_few_lines_tell_nothing(self):
        cells = [row if index in (0, 1, 3) else [row[0], "", row[2] if index == 2 else ""] for index, row in enumerate(self._CELLS)]

        assert not self._found(cells)
