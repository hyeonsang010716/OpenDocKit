"""Rows of a table found a second time as a table of their own do not make the whole table a box around another one."""

from io import BytesIO
from itertools import pairwise

import pdfplumber
from pdfplumber.table import Table
import pytest

from opendockit import convert
from opendockit.extractors import _pdf_ruled_tables, pdf
from opendockit.extractors._pdf_ruled_tables import _cross, _found_once, _is_crossed_by_text, _lie_on_each_other, _parts_of, _written_cells
from tests.test_pdf_clipped_text import _at, _page


_SIDES = (60, 150, 230, 330, 480)


def _box(grey: float, left: float, bottom: float, right: float, top: float) -> bytes:
    return b"%g g %g %g %g %g re f 0 g " % (grey, left, bottom, right - left, top - bottom)


def _sections(*names: str) -> bytes:
    """A table of sections, each under a shaded row with its name across the table. The rules around the names of the columns
    are twice as thick as the others, so that the ends of the two kinds are not in one place."""
    drawn, top = [], 740
    for name in names:
        drawn += [_box(0.75, _SIDES[0], top - 48, _SIDES[-1], top), _at(200, top - 20, name.encode())]
        top -= 48
        for texts, height, half in ((("Investor", "Place", "Parcel", "Purpose"), 23, 0.9),
                                    ((f"{name} A", "Srbobran", "3064", "New house"), 35, 0.45)):
            drawn += [_at(x + 5, top - 16, text.encode()) for x, text in zip(_SIDES, texts, strict=False)]
            drawn += [_box(0, x - half, top - height, x + half, top) for x in _SIDES]
            if half == 0.9:
                drawn += [_box(0, _SIDES[0] + half, top - half, _SIDES[-1] + half, top + half),
                          *(_box(0, left + half, top - height, right - half, top - height + 1) for left, right in pairwise(_SIDES))]
            else:
                drawn.append(_box(0, _SIDES[0] + half, top - height - half, _SIDES[-1] + half, top - height + half))
            top -= height
    return b"".join([*drawn, _box(0.75, _SIDES[0], top - 24, _SIDES[-1], top)])


class TestPartsOfATable:
    def test_the_sections_of_a_table_stay_under_their_names(self):
        text = convert(_page(_sections("January", "February", "March")), "a.pdf").text

        assert text.count("<table>") == 1
        for name in ("February", "March"):
            assert f'<tr><td colspan="4">{name}</td></tr>\n<tr><td>Investor</td>' in text
            assert f"<tr><td>{name} A</td><td>Srbobran</td><td>3064</td><td>New house</td></tr>" in text
        assert [text.count(f"{name} A") for name in ("January", "February", "March")] == [1, 1, 1]


def _rules(*rules: tuple[float, float, float, float]) -> bytes:
    """Black boxes at (left, bottom) of a width and a height."""
    return b"0 g " + b"".join(b"%g %g %g %g re f " % rule for rule in rules)


class TestTablesThatTakeNoPart:
    def test_two_readings_that_cross_are_not_both_written(self):
        """Rules in two thicknesses make a table of the first four rows, one of the last four, and parts in both."""
        rules = _rules((60.9, 669.1, 190, 1.8), (169.55, 635, 0.9, 35), (249.55, 635, 0.9, 35), (169.55, 600, 0.9, 35),
                       (249.55, 600, 0.9, 35), (60, 634.55, 190.45, 0.9), (59.1, 565, 1.8, 35), (169.1, 565, 1.8, 35),
                       (60.9, 599.1, 190, 1.8), (60.9, 564.1, 190, 1.8), (169.1, 542, 1.8, 23), (249.1, 542, 1.8, 23),
                       (169.55, 507, 0.9, 35), (249.55, 507, 0.9, 35), (60.45, 541.55, 190, 0.9), (60.45, 506.55, 190, 0.9))
        text = convert(_page(rules + _at(64, 585, b"First") + _at(174, 585, b"Second") + _at(64, 527, b"Third") + _at(174, 527, b"Fourth")),
                       "a.pdf").text

        assert [text.count(word) for word in ("First", "Second", "Third", "Fourth")] == [1, 1, 1, 1]

    def test_a_note_in_the_frame_is_no_cell(self):
        rules = _rules((59.55, 717, 0.9, 23), (139.55, 717, 0.9, 23), (219.55, 717, 0.9, 23), (299.55, 717, 0.9, 23),
                       (60.45, 739.55, 240, 0.9), (60.45, 716.55, 240, 0.9), (59.55, 694, 0.9, 23), (139.55, 694, 0.9, 23),
                       (219.55, 694, 0.9, 23), (299.55, 694, 0.9, 23), (60.45, 693.55, 240, 0.9), (139.1, 671, 1.8, 23),
                       (219.1, 671, 1.8, 23), (299.1, 671, 1.8, 23), (140.9, 693.1, 160, 1.8), (140.9, 670.1, 160, 1.8))
        words = [(64, 725, b"Fruit"), (144, 725, b"Price"), (224, 725, b"Stock"), (64, 702, b"Apple"), (144, 702, b"120"), (224, 702, b"4"),
                 (64, 679, b"Pear"), (144, 679, b"95"), (224, 679, b"7"), (64, 657, b"Orders placed before noon"),
                 (64, 643, b"are sent the same day")]
        frame = b"0.75 g 60 585 240 24 re f 0 g 59.5 585 1 155 re f 299.5 585 1 155 re f "
        text = convert(_page(rules + b"".join(_at(*word) for word in words) + frame), "a.pdf").text

        assert text.count("95") == 1
        assert "\nOrders placed before noon\nare sent the same day" in text

    @pytest.mark.parametrize(("lines", "crossed"), [(0, False), (1, False), (2, True), (5, True)])
    def test_the_text_of_a_page_runs_over_the_sides_of_no_cell(self, lines, crossed):
        """The frame of a bulletin with a table at its foot: the side of the table goes on up through the text."""
        text = [_at(60, 700 - 12 * line, b"mmmmmmmmmmmmmmmmmmmm" if line < lines else b"mm") for line in range(5)]
        text += [_at(260, 700 - 12 * line, b"mm") for line in range(5)]

        with pdfplumber.open(BytesIO(_page(b"".join(text)))) as document:
            page = document.pages[0]
            height = float(page.height)
            assert _is_crossed_by_text(page, [(50, height - 720, 153, height - 600)]) is crossed  # its right side
            assert _is_crossed_by_text(page, [(153, height - 720, 400, height - 600)]) is crossed  # its left side
            assert not _is_crossed_by_text(page, [(50, height - 600, 153, height - 500)])  # under the text

    def test_a_table_crossed_by_text_takes_no_part(self, monkeypatch):
        page = _page(_sections("January", "February", "March"))
        assert convert(page, "a.pdf").text.count("<table>") == 1

        monkeypatch.setattr(_pdf_ruled_tables, "_is_crossed_by_text", lambda *_: True)

        assert '<td colspan="4">February</td>' not in convert(page, "a.pdf").text

    def test_boxes_that_cross(self):
        box = (0, 0, 100, 100)

        assert _cross(box, (50, 50, 150, 150))
        assert _cross(box, (50, 10, 150, 90))
        for other in ((10, 10, 90, 90), (-10, -10, 200, 200), (98, 0, 200, 100), (0, 98, 100, 200), (200, 0, 300, 100)):
            assert not _cross(box, other)

    def test_cells_that_lie_on_each_other(self):
        assert _lie_on_each_other([(0, 0, 50, 100), (60, 0, 90, 20), (40, 60, 90, 80)])
        assert not _lie_on_each_other([(0, 0, 50, 100), (60, 0, 90, 20), (48, 20, 90, 80), (0, 98, 90, 120)])


def _candidate(*cells: tuple[int, int, int, int]) -> tuple:
    box = (min(cell[0] for cell in cells), min(cell[1] for cell in cells), max(cell[2] for cell in cells), max(cell[3] for cell in cells))
    return box, [], list(cells), None, None


class TestWhichTablesAreParts:
    _WHOLE = [(0, 0, 50, 40), (50, 0, 100, 20), (100, 0, 150, 20), (50, 20, 100, 40), (100, 20, 150, 40)]

    def test_rows_beside_a_merged_cell_are_a_part(self):
        part = _candidate((51.5, 20, 100, 40), (101, 20.5, 149, 41))

        assert _parts_of(self._WHOLE, [part]) == {id(part[0])}

    def test_a_table_in_one_cell_is_none(self):
        assert not _parts_of(self._WHOLE, [_candidate((50, 0, 75, 20), (75, 0, 100, 20))])

    def test_a_table_with_one_cell_of_its_own_is_none(self):
        assert not _parts_of(self._WHOLE, [_candidate((50, 20, 100, 40), (100, 20, 125, 40), (125, 20, 150, 40))])

    def test_a_part_may_have_a_cell_of_its_own_in_four(self):
        """Found a second time from other rules, two cells of the whole came out as one."""
        grid = [(50 * column, 20 * row, 50 * column + 50, 20 * row + 20) for row in range(3) for column in range(4)]
        merged = (0, 0, 100, 20)

        for own, part in ((3, True), (2, False)):
            found = _candidate(merged, *grid[4:4 + own])
            assert bool(_parts_of(grid, [found])) is part

    def test_a_part_may_be_finer_in_a_cell(self):
        """Known and left: the text of its two cells is then in the one cell of the whole."""
        grid = [(50 * column, 20 * row, 50 * column + 50, 20 * row + 20) for row in range(3) for column in range(4)]
        found = _candidate(*grid[4:10], (100, 40, 125, 60), (125, 40, 150, 60))

        assert _parts_of(grid, [found]) == {id(found[0])}

    def test_the_same_table_found_twice_is_none(self):
        assert not _parts_of(self._WHOLE, [_candidate(*self._WHOLE)])

    def test_cells_further_off_are_others(self):
        assert not _parts_of(self._WHOLE, [_candidate((52.5, 20, 100, 40), (100, 20, 150, 40))])


class TestATableFoundTwice:
    def test_one_of_two_is_left(self):
        """Each was a box around the other, and both were left out."""
        whole = [(50 * column, 20 * row, 50 * column + 50, 20 * row + 20) for row in range(3) for column in range(4)]
        first, second = _candidate(*whole), _candidate(*((x0 + 1, top, x1 + 1, bottom) for x0, top, x1, bottom in whole))
        other = _candidate(*((x0 + 300, top, x1 + 300, bottom) for x0, top, x1, bottom in whole))
        finer = _candidate(*whole[:-1], (150, 40, 175, 60), (175, 40, 200, 60))

        unlike = _candidate((0, 0, 100, 20), *whole[2:-1], (150, 40, 175, 60), (175, 40, 200, 60))  # as many cells, not the same

        kept = _found_once([first, second, other, finer, unlike])

        assert [candidate is one for candidate, one in zip(kept, (first, other, finer, unlike), strict=True)] == [True] * 4

    @pytest.mark.parametrize("again", ["the same", "its last rows, two cells as one"])
    def test_a_ruled_table_is_written_once_and_whole(self, monkeypatch, again):
        drawn = [_box(0, x - 0.5, 560, x + 0.5, 720) for x in _SIDES] + [_box(0, 60, y, 480, y + 1) for y in (560, 600, 640, 680, 720)]
        drawn += [_at(x + 5, 695 - 40 * row, f"Item {row} {column}".encode()) for row in range(4) for column, x in enumerate(_SIDES[:-1])]
        drawn.append(_at(_SIDES[2] + 5, 643, b"and more"))  # a second line in a cell, which only the rules say
        find = _pdf_ruled_tables._striped_tables

        def twice(page, tables, *args):
            (table,) = find(page, tables, *args)
            cells = sorted(table.cells, key=lambda cell: (cell[1], cell[0]))
            if again != "the same":
                cells = [*cells[4:14], (*cells[14][:2], *cells[15][2:])]
            return [table, Table(page, cells)]

        monkeypatch.setattr(_pdf_ruled_tables, "_striped_tables", twice)

        text = convert(_page(b"".join(drawn)), "a.pdf").text

        for row in range(4):
            more = "<br>and more" if row == 1 else ""
            assert f"| Item {row} 0 | Item {row} 1 | Item {row} 2{more} | Item {row} 3 |" in text
            assert text.count(f"Item {row} 2") == 1


class TestCellsWithOneCorner:
    """A row holds one of two cells that begin at one corner: what stands in the other alone is in no row of the table."""

    def test_the_last_one_is_written(self):
        wide, small, beside = (60, 100, 480, 200), (60, 100, 150, 200), (150, 100, 230, 200)

        assert _written_cells([wide, small, beside]) == [small, beside]
        assert _written_cells([small, beside]) == [small, beside]

    def test_the_text_in_no_row_is_left_to_the_body(self, monkeypatch):
        drawn = [_box(0, x - 0.5, 600, x + 0.5, 720) for x in _SIDES] + [_box(0, 60, y, 480, y + 1) for y in (600, 640, 680, 720)]
        drawn += [_at(x + 5, 695 - 40 * row, f"Item {row} {column}".encode()) for row in range(3) for column, x in enumerate(_SIDES[:-1])]
        find = pdf._real_tables

        def without_one(*args, **options):
            """The tables with a cell as wide as the second row before its cells, and the third of those not found."""
            found = []
            for box, rows, cells, header in find(*args, **options):
                second = sorted({cell[1] for cell in cells})[1]
                row = sorted(cell for cell in cells if cell[1] == second)
                assert rows[1][2] == "Item 1 2"
                rows[1][2] = ""
                found.append((box, rows, [(*row[0][:2], row[-1][2], row[0][3]), *(cell for cell in cells if cell != row[2])], header))
            return found

        monkeypatch.setattr(pdf, "_real_tables", without_one)

        text = convert(_page(b"".join(drawn)), "a.pdf").text

        assert text.count("Item 1 2") == 1
        assert text.count("Item 1 1") == 1
