"""The ground of a heading that stands clear of the table under it is no row of that table."""

from types import SimpleNamespace

import pytest

from opendockit import convert
from opendockit.extractors._pdf_table_filters import _without_standing_bands
from tests.test_pdf_clipped_text import _at, _page
from tests.timing import fastest


def _table(top: int, widths: list[int], name: str) -> bytes:
    """A table of three rows of 15pt under `top`, its rules drawn as thin fills."""
    out, sides = b"0.6 g ", [75]
    for width in widths:
        sides.append(sides[-1] + width)
    for row in range(4):
        out += b"75 %.2f %d 0.75 re f " % (top - 15 * row - 0.75, sides[-1] - 75)
    for side in sides:
        out += b"%d %d 0.75 45 re f " % (side, top - 45)
    out += b"0 g "
    for row in range(3):
        for column, side in enumerate(sides[:-1]):
            out += _at(side + 5, top - 15 * row - 11, f"{name}{row}{column}".encode())
    return out


def _report(*, gap: float, bar: bool = True) -> str:
    """Three tables of unlike columns, each `gap` under the ground of its title; 3pt from the foot of a table to the next ground."""
    out, top = b"", 700.0
    for number, widths in enumerate(([150, 300], [90, 90, 270], [200, 100, 150])):
        out += b"0.9 0.8 0.85 rg 75 %.2f 450 13 re f " % (top - 13)
        if bar:
            out += b"0.7 0.1 0.1 rg 75 %.2f 2.25 13 re f " % (top - 13)
        out += b"0 g " + _at(82, int(top) - 10, b"%d. Section" % (number + 1))
        out += _table(int(top - 13 - gap), widths, "abc"[number])
        top = int(top - 13 - gap) - 45 - 3
    return convert(_page(out), "a.pdf").text


class TestTitlesOnAGroundBetweenTables:
    @pytest.mark.parametrize("bar", [True, False])
    def test_each_table_is_read_by_itself(self, bar):
        text = _report(gap=2, bar=bar)

        for row in ("| a10 | a11 |", "| b10 | b11 | b12 |", "| c10 | c11 | c12 |"):
            assert row in text.splitlines()
        assert not any("Section" in line for line in text.splitlines() if line.startswith(("|", "<t")))

    def test_a_title_row_that_touches_its_table_stays_in_it(self):
        rules = b"0.9 g 75 685 450 15 re f 0.6 g 75 699.25 450 0.75 re f 75 684.25 0.75 15.75 re f 525 684.25 0.75 15.75 re f "

        text = convert(_page(rules + b"0 g " + _at(82, 689, b"Title of the table") + _table(685, [150, 300], "a")), "a.pdf").text

        assert any("Title of the table" in line for line in text.splitlines() if line.startswith(("|", "<t")))


def _grid(top: float, rows: list[list[bytes]], sides: list[int], rule: float = 0.75) -> bytes:
    """A table of rows of 15pt under `top`, its rules drawn as thin fills."""
    out, foot = b"0.6 g ", top - 15 * len(rows)
    for row in range(len(rows) + 1):
        out += b"%d %.2f %d %.2f re f " % (sides[0], top - 15 * row - rule, sides[-1] - sides[0], rule)
    for side in sides:
        out += b"%d %.2f %.2f %.2f re f " % (side, foot, rule, top - foot)
    out += b"0 g "
    for row, cells in enumerate(rows):
        for side, cell in zip(sides, cells, strict=False):
            out += _at(side + 5, int(top) - 15 * row - 11, cell)
    return out


class TestGroundsThatBelongToTheTable:
    """Found by drawing other documents than the report: each of these left the table."""

    @pytest.mark.parametrize("gap", [1.5, 2, 3])
    def test_group_rows_between_rows_of_the_same_columns(self, gap):
        sides, out, top = [75, 225, 375, 525], b"", 700.0
        for group in range(3):
            out += _grid(top, [[b"n%d%d" % (group, row), b"%d" % (row + 11), b"%d" % (row + 31)] for row in range(2)], sides)
            top -= 30 + gap
            out += b"0.9 g 75 %.2f 450 13 re f 0 g " % (top - 13) + _at(82, int(top) - 10, b"Group %d" % group)
            top -= 13 + gap
        out += _grid(top, [[b"z0", b"1", b"2"]], sides)

        text = convert(_page(out), "a.pdf").text

        assert text.count("| ---") <= 1 and not any(line.startswith("Group") for line in text.splitlines())

    @pytest.mark.parametrize("gap", [1.5, 2, 3])
    def test_the_names_of_close_columns(self, gap):
        days = [b"Su", b"Mo", b"Tu", b"We", b"Th", b"Fr", b"Sa"]
        sides, top = [60 + 24 * at for at in range(8)], 734 - gap
        out = b"0.9 g 60 734 168 16 re f 0 g " + b"".join(_at(side + 4, 739, day) for side, day in zip(sides, days, strict=False))
        out += b"0.5 w " + b"".join(b"60 %.2f m 228 %.2f l S " % (top - 18 * row, top - 18 * row) for row in range(5))
        out += b"".join(b"%d %.2f m %d %.2f l S " % (side, top, side, top - 72) for side in sides)
        out += b"".join(_at(sides[day] + 4, int(top) - 18 * week - 13, b"%d" % (7 * week + day + 1)) for week in range(4) for day in range(7))
        out += b"".join(_at(60, 300 - 14 * at, b"The words of this line stand under the calendar of the month and say nothing of it") for at in range(3))

        assert "| Su | Mo | Tu | We | Th | Fr | Sa |" in convert(_page(out), "a.pdf").text

    @pytest.mark.timing
    def test_many_grounds_over_many_rules(self):
        """Each ground asked every rule near it, three times."""
        lines = [{"x0": 50.0 + at % 7, "x1": 450.0, "top": 117 + at * 0.0001, "bottom": 117 + at * 0.0001, "stroke": True} for at in range(6000)]
        page = SimpleNamespace(rects=[{"x0": 50.0, "x1": 450.0, "top": 100.0, "bottom": 115.0, "fill": True}] * 6000, lines=lines, chars=[])

        assert fastest(lambda: _without_standing_bands(page)) < 1
