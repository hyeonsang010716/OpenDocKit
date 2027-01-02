"""The ground of a heading that stands clear of the table under it is no row of that table."""

import pytest

from opendockit import convert
from tests.test_pdf_clipped_text import _at, _page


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
