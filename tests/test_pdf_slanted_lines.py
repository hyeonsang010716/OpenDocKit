"""A line that runs neither level nor upright is no rule of a table."""

from types import SimpleNamespace

import pytest

from opendockit import convert
from opendockit.extractors._pdf_table_filters import _without_slanted_lines
from tests.test_pdf_clipped_text import _at, _page


def _grid(left: int, name: str) -> bytes:
    """A ruled table of two columns and five rows with its lower left corner at (`left`, 500)."""
    rows = b"".join(b"%d %d 100 20 re S %d %d 100 20 re S " % (left, y, left + 100, y) for y in range(500, 600, 20))
    return rows + b"".join(_at(left + 5, y + 6, f"{name} {y}".encode()) + _at(left + 105, y + 6, b"%d.5" % y) for y in range(500, 600, 20))


def _line(x0: float, top: float, x1: float, bottom: float) -> dict:
    return {"x0": min(x0, x1), "x1": max(x0, x1), "top": min(top, bottom), "bottom": max(top, bottom), "pts": [(x0, top), (x1, bottom)]}


def _tables(drawn: bytes) -> list[str]:
    text = convert(_page(_grid(50, "North") + _grid(320, "South") + drawn), "a.pdf").text
    return [line for line in text.splitlines() if "580" in line]


_APART = ["| North 580 | 580.5 |", "| South 580 | 580.5 |"]


class TestCreasesOfAFoldedSheet:
    @pytest.mark.parametrize("crease", [b"20 530 m 580 560 l S ", b"20 560 m 580 530 l S ", b"150 20 m 180 820 l S 440 820 m 470 20 l S ",
                                        b"20 560 m 580 530 l S 285 480 m 300 620 l S "])
    def test_tables_side_by_side_stay_two(self, crease):
        assert _tables(crease) == _tables(b"") == _APART

    def test_rules_between_heads_written_at_an_angle_stay(self):
        """They begin where the uprights of the table end; without them the heads of the table were one cell."""
        page = SimpleNamespace(lines=[_line(130, 580, 170, 640), _line(210, 580, 250, 640), _line(20, 530, 580, 560),
                                      *(_line(x, 500, x, 580) for x in (50, 130, 210, 290))], rects=[])
        kept = []
        page.filter = lambda keep: kept.extend(line for line in page.lines if keep(line))
        _without_slanted_lines(page)

        assert [line["x0"] for line in kept] == [130, 210, 50, 130, 210, 290]

    def test_an_empty_cell_struck_through_changes_nothing(self):
        assert _tables(b"150 500 m 250 520 l S 50 500 m 150 520 l S ") == _APART


class TestRulesDrawnAskew:
    def test_uprights_a_degree_off_still_make_the_table(self):
        levels = b"".join(b"50 %d m 350 %d l S " % (y, y) for y in range(500, 620, 20))
        uprights = b"".join(b"%d 500 m %d 600 l S " % (x, x + 2) for x in (50, 200, 350))
        words = b"".join(_at(60, y + 7, b"Name %d" % y) + _at(210, y + 8, b"%d.5" % y) for y in range(500, 600, 20))

        assert "| Name 560 | 560.5 |" in convert(_page(levels + uprights + words), "a.pdf").text
