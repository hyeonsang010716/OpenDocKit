"""Names of groups of rows that stand in one cell, each in the middle of its rows, are given to their rows."""

import pytest

from opendockit import convert
from opendockit.extractors._pdf_centred_names import _ends_of_groups, _names, _sides_within
from tests.test_pdf_clipped_text import _at, _page


def _table(names: list[tuple[float, str]], rows: int = 7) -> str:
    """The text of a table of `rows` rows of 24 points whose first column is one cell, with `names` at their distances from
    its top (the middle of the letters)."""
    top = 700
    drawn = [b"60 %d 390 %d re S 170 %d m 170 %d l S 300 %d m 300 %d l S " % (
        top - 24 * rows, 24 * rows + 24, top - 24 * rows, top + 24, top - 24 * rows, top + 24), b"60 %d m 450 %d l S " % (top, top)]
    drawn += [b"170 %d m 450 %d l S " % (top - 24 * row, top - 24 * row) for row in range(1, rows)]
    drawn += [_at(65, top + 8, b"Group"), _at(175, top + 8, b"Level"), _at(305, top + 8, b"Count")]
    drawn += [_at(175, top - 24 * row - 16, b"L%d" % row) + _at(305, top - 24 * row - 16, b"%d.5" % row) for row in range(rows)]
    drawn += [_at(65, round(top - middle - 4), text.encode()) for middle, text in names]
    return convert(_page(b"".join(drawn)), "a.pdf").text


class TestNamesOfOneCell:
    def test_each_name_goes_to_the_rows_it_is_in_the_middle_of(self):
        text = _table([(24, "Gender"), (72, "University"), (132, "Year")])

        assert [text.count(f"| {name} | L{row} |") for row, name in enumerate(
            ("Gender", "Gender", "University", "University", "Year", "Year", "Year"))] == [1] * 7

    def test_a_name_on_two_lines_is_one_name(self):
        text = _table([(17, "Gender of"), (31, "student"), (108, "Year")])

        assert "| Gender of<br>student | L1 |" in text
        assert "| Year | L2 |" in text

    @pytest.mark.parametrize("names", [
        [(24, "Gender"), (90, "University"), (132, "Year")], [(12, "First line"), (36, "second line")], [(84, "Year")]])
    def test_text_that_is_not_in_the_middle_of_rows_stays_in_one_cell(self, names):
        text = _table(names)

        assert f"| {'<br>'.join(name for _, name in names)} | L0 |" in text
        assert f"| {'<br>'.join(name for _, name in names)} | L6 |" in text

    def test_a_name_of_one_row_beside_a_name_of_three(self):
        text = _table([(12, "Apple"), (60, "Pear")], rows=4)

        assert "| Apple | L0 |" in text and all(f"| Pear | L{row} |" in text for row in (1, 2, 3))

    @pytest.mark.parametrize("lines", [["Apple", "Pear"], ["12 Mill Lane", "Old Town", "Leeds", "England"]])
    def test_a_line_for_each_row_is_one_text(self, lines):
        """An address stands so beside 'Phone', 'Fax', 'E-mail' and 'Web' (docs/decisions/core.md)."""
        text = _table([(12 + 24 * row, line) for row, line in enumerate(lines)], rows=len(lines))

        assert all(f"| {'<br>'.join(lines)} | L{row} |" in text for row in range(len(lines)))

    def test_the_two_lines_of_a_name_beside_two_rows(self):
        text = _table([(17, "Gender of"), (31, "student")], rows=2)

        assert "| Gender of<br>student | L1 |" in text

    @pytest.mark.parametrize("title", [b"", b"60 700 330 24 re S "])
    def test_the_name_of_a_column_over_the_rows_of_the_header(self, title):
        """A table whose first cell reaches over the three rows of its header, with a word beside each of them."""
        drawn = [b"60 580 330 120 re S 170 580 m 170 700 l S 300 580 m 300 700 l S 60 628 m 390 628 l S 60 604 m 390 604 l S ",
                 b"170 676 m 390 676 l S 170 652 m 390 652 l S ", title and title + _at(150, 708, b"Table of sections")]
        drawn += [_at(65, 684 - 24 * row, name) + _at(175, 684 - 24 * row, b"H%d" % row) + _at(305, 684 - 24 * row, b"K%d" % row)
                  for row, name in enumerate((b"Wire", b"Size", b"mm"))]
        drawn += [_at(x, 612 - 24 * row, b"%d.%d" % (row, x)) for row in range(2) for x in (65, 175, 305)]

        text = convert(_page(b"".join(drawn)), "a.pdf").text

        assert "Wire<br>Size<br>mm" in text or "Wire Size mm" in text


class TestEndsOfGroups:
    _SIDES = [0, 20, 40, 60, 80, 100]

    def test_the_groups_follow_from_the_middles_of_their_names(self):
        assert _ends_of_groups([(16, 24), (66, 74)], self._SIDES) == [40]
        assert _ends_of_groups([(6, 14), (36, 44), (76, 84)], self._SIDES) == [20, 60]

    def test_a_little_beside_the_middle_does_not_add_up(self):
        assert _ends_of_groups([(7, 15), (37, 45), (77, 85)], self._SIDES) == [20, 60]

    @pytest.mark.parametrize("names", [
        [(46, 54)], [], [(18, 26), (66, 74)], [(16, 24), (56, 64)], [(16, 24), (86, 94)], [(-14, -6), (56, 64)],
        [(36, 44), (66, 74), (76, 84)]])
    def test_names_that_do_not_fill_the_cell_part_nothing(self, names):
        assert _ends_of_groups(names, self._SIDES) == []


def test_the_lines_of_a_name_are_closer_than_two_names():
    def line(top: float) -> dict:
        return {"top": top, "bottom": top + 10}

    assert _names([line(40), line(0), line(0.5), line(12), line(20)]) == [(0, 30), (40, 50)]


def test_sides_drawn_twice_are_one():
    assert _sides_within([0, 20, 20.4, 40, 60.2, 80], 0.3, 60) == [0, 20, 40, 60.2]
