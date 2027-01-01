"""Tables read from the clipping path Hangul's own PDF export sets around each table cell (`_pdf_clip_tables`)."""

from opendockit import ConvertOptions, convert
from opendockit.extractors import _pdf_clip_tables, _pdf_ruled_tables, pdf
from opendockit.extractors._pdf_clip_tables import _cell_groups
from tests.builder import pdf_of_glyphs


_OPTIONS = ConvertOptions(page_markers=False)
_HANCOM = "Hancom PDF 1.3.0.550"
_BODY = (72, 780, 10, "The cells below are drawn one by one.", False)


def _cells(*cells: tuple[float, float, float, float, str | list[str]]) -> tuple[list[tuple], dict[int, tuple]]:
    """The runs and clips of cells given as (x0, top, x1, bottom, text) with `top` and `bottom` counted from the top of
    the page; a text given as a list is one line under the other. An empty text is an empty cell."""
    runs, clips = [_BODY], {}
    for x0, top, x1, bottom, text in cells:
        lines = text if isinstance(text, list) else [text]
        for index, line in enumerate(lines):
            clips[len(runs)] = (x0, 842 - bottom, x1, 842 - top)
            runs.append((x0 + 4, 842 - top - 12 - 12 * index, 10, line, False))
    return runs, clips


def _read(cells: tuple, producer: str | None = _HANCOM, **how) -> str:
    runs, clips = _cells(*cells)
    return convert(pdf_of_glyphs(runs, producer=producer, clips=clips, **how), "a.pdf", _OPTIONS).text


_GRID = ((72, 100, 172, 120, "Name"), (172, 100, 272, 120, "Role"), (272, 100, 400, 120, "Phone"),
         (72, 120, 172, 140, "Kim"), (172, 120, 272, 140, "Lead"), (272, 120, 400, 140, "1234"),
         (72, 140, 172, 160, "Lee"), (172, 140, 272, 160, ""), (272, 140, 400, 160, "5678"))


class TestTablesFromCellClips:
    def test_the_boxes_are_the_cells_of_a_table_no_rule_shows(self):
        """No border is drawn at all; the cells are where Hangul clipped them."""
        text = _read(_GRID)

        assert "| Name | Role | Phone |" in text
        assert "| Kim | Lead | 1234 |" in text
        assert "| Lee | | 5678 |" in text

    def test_only_a_document_hangul_or_word_wrote_is_read_so(self):
        """Another program clips for other reasons (a browser every block): the same page is read as it is without its
        clips. Word's are read with conditions of their own (`TestWordClips`)."""
        runs, clips = _cells(*_GRID)
        for producer in (None, "Skia/PDF m158", "Microsoft Excel for Microsoft 365"):
            assert (convert(pdf_of_glyphs(runs, producer=producer, clips=clips), "a.pdf", _OPTIONS).text
                    == convert(pdf_of_glyphs(runs, producer=producer), "a.pdf", _OPTIONS).text)

    def test_a_cell_over_two_columns_is_written_with_its_span(self):
        cells = ((72, 100, 272, 120, "Contact"), (272, 100, 400, 120, "Phone"),
                 (72, 120, 172, 140, "Kim"), (172, 120, 272, 140, "Lead"), (272, 120, 400, 140, "1234"))
        text = _read(cells)

        assert '<th colspan="2">Contact</th>' in text
        assert "<td>Kim</td><td>Lead</td><td>1234</td>" in text
        assert "colspan" not in _read(cells, producer=None)  # nothing drawn on the page says so

    def test_a_cell_over_two_rows_is_written_on_both(self):
        text = _read(((72, 100, 172, 140, "Team"), (172, 100, 272, 120, "Kim"), (272, 100, 400, 120, "1234"),
                      (172, 120, 272, 140, "Lee"), (272, 120, 400, 140, "5678")))

        assert "| Team | Kim | 1234 |" in text
        assert "| Team | Lee | 5678 |" in text

    def test_one_row_of_boxes_is_a_line_of_the_document(self):
        """The label and the date of a press release stand in a table of one row: a line, as Hangul's reader writes it."""
        text = _read(((72, 100, 172, 120, "Release"), (172, 100, 400, 120, "at once")))

        assert "|" not in text
        assert "Release" in text and "at once" in text

    def test_one_row_with_a_cell_of_two_lines_stays_a_table(self):
        text = _read(((72, 100, 172, 140, "Release"), (172, 100, 400, 140, ["online at ten", "print the next day"])))

        assert "| Release | online at ten" in text

    def test_boxes_that_frame_text_are_that_text(self):
        """A box with its title in a tab above it: no two boxes hold text side by side."""
        text = _read(((72, 100, 172, 120, ""), (172, 100, 300, 120, "Summary"), (72, 120, 400, 160, "What the release says.")))

        assert "|" not in text and "<table" not in text
        assert "Summary" in text and "What the release says." in text

    def test_a_turned_page_is_read_without_its_clips(self):
        runs, clips = _cells(*_GRID)

        assert (convert(pdf_of_glyphs(runs, producer=_HANCOM, clips=clips, rotate=90), "a.pdf", _OPTIONS).text
                == convert(pdf_of_glyphs(runs, producer=_HANCOM, rotate=90), "a.pdf", _OPTIONS).text)


def _rules(*boxes: tuple[float, float, float, float]) -> bytes:
    """The boxes (x0, top, x1, bottom from the top of the page) drawn as rectangles."""
    return b"".join(b"%g %g %g %g re S\n" % (x0, 842 - bottom, x1 - x0, bottom - top) for x0, top, x1, bottom in boxes)


class TestClipsAndRules:
    _HEAD = ((72, 100, 272, 120, "Contact"), (272, 100, 400, 120, "Phone"),
             (72, 120, 172, 140, "Kim"), (172, 120, 272, 140, "Lead"), (272, 120, 400, 140, "1234"))

    def test_the_clipped_cells_are_the_table_where_the_rules_show_fewer(self):
        """The border between 'Kim' and 'Lead' is not drawn: by its rules the table has two columns."""
        drawn = _rules((72, 100, 272, 120), (272, 100, 400, 120), (72, 120, 272, 140), (272, 120, 400, 140))
        runs, clips = _cells(*self._HEAD)

        by_rules = convert(pdf_of_glyphs(runs, producer=None, clips=clips, around=(drawn, b"")), "a.pdf", _OPTIONS).text
        by_clips = convert(pdf_of_glyphs(runs, producer=_HANCOM, clips=clips, around=(drawn, b"")), "a.pdf", _OPTIONS).text

        assert "| Kim Lead | 1234 |" in by_rules
        assert "<td>Kim</td><td>Lead</td><td>1234</td>" in by_clips

    def test_a_ruled_box_joined_to_the_table_by_its_rules_does_not_undo_it(self):
        """A title box drawn with rules stands on the table, and by the rules the two are one table with the title in a
        cell of its own. The clipped cells are still the table: the title is a line above it."""
        head = self._HEAD
        drawn = _rules((72, 80, 400, 100), (72, 100, 272, 120), (272, 100, 400, 120), (72, 120, 272, 140), (272, 120, 400, 140))
        runs, clips = _cells(*head)
        runs.append((76, 842 - 92, 10, "Press", False))

        text = convert(pdf_of_glyphs(runs, producer=_HANCOM, clips=clips, around=(drawn, b"")), "a.pdf", _OPTIONS).text

        assert "<td>Kim</td><td>Lead</td><td>1234</td>" in text and "Press" in text

    def test_a_path_that_is_no_rectangle_is_no_cell(self):
        """Two diagonals have the corners of a box and clip nothing like one."""
        crosses = b"".join(b"q %g %g m %g %g l %g %g m %g %g l W n Q\n" % (x0, 842 - bottom, x1, 842 - top, x0, 842 - top, x1, 842 - bottom)
                           for x0, top, x1, bottom, _ in self._HEAD)
        runs, _ = _cells(*self._HEAD)

        assert (convert(pdf_of_glyphs(runs, producer=_HANCOM, around=(crosses, b"")), "a.pdf", _OPTIONS).text
                == convert(pdf_of_glyphs(runs, producer=_HANCOM), "a.pdf", _OPTIONS).text)

    def test_a_page_whose_media_box_starts_off_the_origin(self):
        runs, clips = _cells(*self._HEAD)
        data = pdf_of_glyphs(runs, producer=_HANCOM, clips=clips)
        moved = data.replace(b"/MediaBox [0 0 595 842]", b"/MediaBox [40 60 595 842]")  # by more than a cell

        assert moved != data and '<th colspan="2">Contact</th>' in convert(moved, "a.pdf", _OPTIONS).text

    def test_the_next_document_is_read_without_clips(self):
        from opendockit.extractors._pdf_pdfminer import _CELL_CLIPS

        _read(self._HEAD)

        assert _CELL_CLIPS.get() is False


class TestClipsOfSomeCells:
    """Hangul's export clips some tables in their shaded cells alone; the other cells are shown by the rules."""

    _WIDE = ((72, 172), (172, 272), (272, 400))

    def _page(self, rows: int, clipped: int = 1, names_too: bool = False) -> str:
        names = [("Name", "Role", "Phone"), *((f"Kim{n}", f"Lead{n}", f"12{n}") for n in range(rows))]
        cells = [(x0, 90 + 30 * index, x1, 120 + 30 * index, text)
                 for index, row in enumerate(names) for (x0, x1), text in zip(self._WIDE, row, strict=True)]
        # a header cell of two lines: one row of boxes is a table only so
        cells[0] = (*cells[0][:4], ["Na", "me"])
        runs, clips = _cells(*cells)
        drawn = _rules(*(cell[:4] for cell in cells))
        kept = {number: box for number, box in clips.items() if number <= 1 + 3 * clipped or (names_too and box[0] == 72)}
        return convert(pdf_of_glyphs(runs, producer=_HANCOM, clips=kept, around=(drawn, b"")), "a.pdf", _OPTIONS).text

    def test_the_rows_below_a_clipped_header_are_rows_of_its_table(self):
        text = self._page(4)

        assert "Role | Phone |" in text
        for n in range(4):
            assert f"| Kim{n} | Lead{n} | 12{n} |" in text
        assert text.count("| --- | --- | --- |") == 1

    def test_two_clipped_rows_of_a_header_are_no_table_of_their_own(self):
        text = self._page(5, clipped=2)

        assert [line for line in text.splitlines() if "Kim4" in line] == ["| Kim4 | Lead4 | 124 |"]
        assert text.count("| --- | --- | --- |") == 1

    def test_the_figures_beside_clipped_names_are_columns_of_the_table(self):
        """The header and the names of the rows are shaded and clipped: as many rows as the table has, without a figure."""
        text = self._page(4, names_too=True)

        for n in range(4):
            assert f"| Kim{n} | Lead{n} | 12{n} |" in text
        assert text.count("| --- | --- | --- |") == 1

    def test_a_merged_cell_the_rules_cut_in_two_is_whole_as_it_was_clipped(self):
        cells = [(72, 90, 272, 120, ["Con", "tact"]), (272, 90, 400, 120, "Phone"),
                 *((x0, 120 + 30 * n, x1, 150 + 30 * n, text) for n in range(4)
                   for (x0, x1), text in zip(self._WIDE, (f"Kim{n}", f"Lead{n}", f"12{n}"), strict=True))]
        runs, clips = _cells(*cells)
        drawn = _rules((72, 90, 172, 120), (172, 90, 272, 120), (272, 90, 400, 120), *(cell[:4] for cell in cells[2:]))
        kept = {number: box for number, box in clips.items() if box[3] == 842 - 90}

        text = convert(pdf_of_glyphs(runs, producer=_HANCOM, clips=kept, around=(drawn, b"")), "a.pdf", _OPTIONS).text

        assert '<th colspan="2">Con<br>tact</th><th>Phone</th>' in text
        for n in range(4):
            assert f"<td>Kim{n}</td><td>Lead{n}</td><td>12{n}</td>" in text

    def _with(self, more: list[tuple], drawn: bytes = b"", without: tuple = ()) -> str:
        """The page of four ruled rows under a clipped header, with cells more (each ruled) and without those at `without`."""
        names = [(["Na", "me"], "Role", "Phone"), *((f"Kim{n}", f"Lead{n}", f"12{n}") for n in range(4))]
        cells = [(x0, 90 + 30 * index, x1, 120 + 30 * index, text) for index, row in enumerate(names)
                 for column, ((x0, x1), text) in enumerate(zip(self._WIDE, row, strict=True)) if (index, column) not in without]
        runs, clips = _cells(*cells, *more)
        kept = {number: box for number, box in clips.items() if box[3] == 842 - 90}
        drawn += _rules(*(cell[:4] for cell in (*cells, *more) if cell[3] > cell[1] + 15))
        return convert(pdf_of_glyphs(runs, producer=_HANCOM, clips=kept, around=(drawn, b"")), "a.pdf", _OPTIONS).text

    def test_a_last_row_without_a_rule_under_it_stays_in_the_table(self):
        last = [(x0, 240, x1, 254, text) for (x0, x1), text in zip(self._WIDE, ("Zed", "Lex", "550"), strict=True)]
        sides = b"".join(b"%g %g m %g %g l S\n" % (x, 842 - 240, x, 842 - 270) for x in (72, 172, 272, 400))

        text = self._with(last, sides)

        assert "| Kim3 | Lead3 | 123 |\n| Zed | Lex | 550 |" in text

    _INNER = [(f"n{row}{column}", row, column) for row in range(3) for column in range(2)]

    def test_a_ruled_table_inside_one_of_its_cells_is_read_cell_by_cell(self):
        row = [(72, 240, 172, 330, "Kim9"), (172, 240, 272, 330, "Lead9"), (272, 240, 400, 330, "")]
        inner = [(280 + 50 * column, 250 + 20 * n, 330 + 50 * column, 270 + 20 * n, text) for text, n, column in self._INNER]

        text = self._with([*row, *inner])

        assert "| Role | Phone | |" in text
        for n in range(3):
            assert f"| Kim9 | Lead9 | n{n}0 | n{n}1 |" in text

    def test_a_table_in_a_notch_of_the_ruled_one_leaves_both(self):
        """Completed, the table would be a box around the other one, and both would be loose text."""
        inner = [(290 + 50 * column, 160 + 20 * n, 340 + 50 * column, 180 + 20 * n, text) for text, n, column in self._INNER]

        text = self._with(inner, without=((2, 2), (3, 2), (4, 2)))

        assert "| Role | Phone |" in text and "| Kim0 | Lead0 | 120 |" in text
        for n in range(3):
            assert f"| n{n}0 | n{n}1 |" in text

    def test_the_field_of_a_chart_under_clipped_cells_is_no_part_of_their_table(self):
        """Two curves run through the grid: its labels are text, not cells of the table above it."""
        cells = [(72, 90, 172, 120, ["Na", "me"]), (172, 90, 272, 120, "Role"), (272, 90, 400, 120, "Phone"),
                 *((x0, 120 + 30 * n, x1, 150 + 30 * n, f"{9 - n}0" if x0 == 72 else "low" if n % 2 and x0 == 172 else "")
                   for n in range(6) for x0, x1 in self._WIDE)]
        runs, clips = _cells(*cells)
        curves = b"".join(b"80 %g m 150 %g l 230 %g l 310 %g l 390 %g l S\n" % tuple(842 - y - shift for y in (290, 170, 250, 140, 220))
                          for shift in (0, 12))
        kept = {number: box for number, box in clips.items() if box[3] == 842 - 90}

        text = convert(pdf_of_glyphs(runs, producer=_HANCOM, clips=kept, around=(_rules(*(cell[:4] for cell in cells)) + curves, b"")),
                       "a.pdf", _OPTIONS).text

        assert "| Role | Phone |" in text and "| 90 |" not in text and "low" in text

    def test_a_table_with_two_rows_past_its_clips_is_still_read_from_them(self):
        """Two rows joined to the clipped cells by their rules can be a box of their own."""
        text = self._page(2)

        assert text.count("| --- | --- | --- |") == 1
        assert "| Kim0 |" not in text and "Kim0 Lead0 120" in text and "Kim1 Lead1 121" in text


def _char(x: float, top: float, text: str = "a") -> dict:
    return {"x0": x, "x1": x + 5, "top": top, "bottom": top + 10, "text": text}


class TestGroupsOfBoxes:
    def test_a_box_set_into_the_row_above_starts_another_table(self):
        """The row of dates of a press release is set a fraction of a point into the title box above it."""
        title = [(60, 80, 190, 117.35), (190, 80, 380, 117.35), (380, 80, 536, 117.35)]
        dates = [(250, 117.0, 300, 145), (300, 117.0, 380, 145), (380, 117.0, 420, 145), (420, 117.0, 536, 145),
                 (250, 145, 300, 170), (300, 145, 380, 170), (380, 145, 420, 170), (420, 145, 536, 170)]
        chars = [_char(box[0] + 2, box[1] + 2) for box in (*title, *dates)]

        groups = _cell_groups(title + dates, chars, [])

        assert [len(group) for group in groups] == [8]  # the title row alone is one row of boxes: a line
        assert set(groups[0]) == set(dates)

    def test_the_clip_of_a_picture_is_no_cell(self):
        grid = [(72, 100, 172, 120), (172, 100, 272, 120), (72, 120, 172, 140), (172, 120, 272, 140)]
        picture = (272, 100, 372, 140)  # beside the table, edge to edge
        chars = [_char(box[0] + 2, box[1] + 2) for box in grid]

        assert _cell_groups([*grid, picture], chars, [(272.4, 100.2, 371.8, 139.9)]) == [sorted(grid, key=lambda box: (box[1], box[0]))]
        assert len(_cell_groups([*grid, picture], chars, [])[0]) == 5

    def test_the_cells_of_a_table_inside_a_cell_are_a_table_of_their_own(self):
        outer = [(72, 100, 172, 200), (172, 100, 400, 200), (72, 200, 172, 240), (172, 200, 400, 240)]
        inner = [(180, 110, 280, 150), (280, 110, 390, 150), (180, 150, 280, 190), (280, 150, 390, 190)]
        chars = [_char(box[0] + 2, box[1] + 2) for box in (outer[0], outer[2], outer[3], *inner)]

        groups = _cell_groups(outer + inner, chars, [])

        assert sorted(len(group) for group in groups) == [4, 4]
        assert set(groups[0]) == set(outer) and set(groups[1]) == set(inner)

    def test_cells_beside_the_cell_that_holds_a_table_are_not_its_cells(self):
        """The inner table starts at the left edge of the cell that holds it, where the cell beside that one ends."""
        outer = [(72, 100, 172, 200), (172, 100, 400, 200), (72, 200, 172, 240), (172, 200, 400, 240)]
        inner = [(172, 110, 280, 150), (280, 110, 390, 150), (172, 150, 280, 190), (280, 150, 390, 190)]
        chars = [_char(box[0] + 2, box[1] + 2) for box in (outer[0], outer[2], outer[3], *inner)]

        groups = _cell_groups(outer + inner, chars, [])

        assert [set(group) for group in groups] == [set(outer), set(inner)]

    def test_edges_a_hair_apart_are_one_edge(self):
        grid = [(72, 100, 172, 120), (172.05, 100.04, 272, 120), (72, 120.03, 172.02, 140), (172, 120, 272, 140.01)]
        chars = [_char(box[0] + 2, box[1] + 2) for box in grid]

        (group,) = _cell_groups(grid, chars, [])

        assert len({box[1] for box in group}) == 2 and len({box[0] for box in group}) == 2

    def test_two_tables_do_not_share_a_strip(self):
        """A table whose first row is set into the last row of a table above it starts where that one ends: a
        character in the strip was a character of both."""
        upper = [(72, 100, 172, 120), (172, 100, 272, 120), (72, 120, 172, 140), (172, 120, 272, 140)]
        lower = [(100, 137, 200, 160), (200, 137, 300, 160), (100, 160, 200, 180), (200, 160, 300, 180)]
        chars = [_char(box[0] + 2, box[1] + 5) for box in (*upper, *lower)]

        first, second = _cell_groups(upper + lower, chars, [])

        assert set(first) == set(upper) and min(box[1] for box in second) == 140

    def test_a_table_in_the_notch_of_another_lies_over_none_of_its_cells(self):
        """The boxes around the two tables cover a common area; no cell of one lies over a cell of the other."""
        corner = [(72, 100, 172, 120), (172, 100, 272, 120), (72, 120, 172, 140), (172, 120, 272, 140),
                  (72, 140, 172, 160), (72, 160, 172, 180)]
        notch = [(200, 150, 260, 165), (260, 150, 320, 165), (200, 165, 260, 180), (260, 165, 320, 180)]
        chars = [_char(box[0] + 2, box[1] + 2) for box in (*corner, *notch)]

        groups = _cell_groups(corner + notch, chars, [])

        assert sorted(len(group) for group in groups) == [4, 6]

    def test_the_text_of_a_page_is_looked_at_within_a_bound(self, monkeypatch):
        grid = [(72 + 20 * column, 100 + 12 * row, 92 + 20 * column, 112 + 12 * row) for row in range(6) for column in range(6)]
        chars = [_char(box[0] + 2, box[1] + 1) for box in grid]
        monkeypatch.setattr(_pdf_clip_tables, "_MAX_LOOKS", 30)

        assert _cell_groups(grid, chars, []) == []

    def test_a_page_of_too_many_boxes_is_left_to_its_rules(self, monkeypatch):
        grid = [(72 + 20 * column, 100 + 12 * row, 92 + 20 * column, 112 + 12 * row) for row in range(6) for column in range(6)]
        chars = [_char(box[0] + 2, box[1] + 1) for box in grid]
        assert len(_cell_groups(grid, chars, [])) == 1

        monkeypatch.setattr(_pdf_clip_tables, "_MAX_COMPARISONS", 50)

        assert _cell_groups(grid, chars, []) == []

    def test_one_box_or_more_than_the_bound_is_no_table(self, monkeypatch):
        runs, clips = _cells(*_GRID)
        with_clips, without = pdf_of_glyphs(runs, producer=_HANCOM, clips=clips), pdf_of_glyphs(runs, producer=_HANCOM)
        one = pdf_of_glyphs(runs, producer=_HANCOM, clips={1: clips[1]})
        assert convert(one, "a.pdf", _OPTIONS).text == convert(without, "a.pdf", _OPTIONS).text
        spanned = _cells((72, 100, 272, 120, "Contact"), (272, 100, 400, 120, "Phone"),
                         (72, 120, 172, 140, "Kim"), (172, 120, 272, 140, "Lead"), (272, 120, 400, 140, "1234"))
        assert "colspan" in convert(pdf_of_glyphs(spanned[0], producer=_HANCOM, clips=spanned[1]), "a.pdf", _OPTIONS).text

        monkeypatch.setattr(_pdf_clip_tables, "_MAX_BOXES", 4)  # the table has five

        assert "colspan" not in convert(pdf_of_glyphs(spanned[0], producer=_HANCOM, clips=spanned[1]), "a.pdf", _OPTIONS).text
        assert with_clips != without


_WORD = "Microsoft Word for Microsoft 365"
_PAIRS = ((72, 100, 172, 120, "Datum"), (172, 100, 400, 120, "21-6-2021"),
          (72, 120, 172, 140, "Betreft"), (172, 120, 400, 140, "Voortgang subsidieregeling"))
_AS_LINES = "Datum 21-6-2021\n\nBetreft Voortgang subsidieregeling"


def _word(cells: tuple, *, without: tuple[int, ...] = (), **how) -> str:
    """The cells as Word draws them; the clips of the cells numbered in `without` (from 0) are not set, as Word sets
    none for a cell it draws nothing in."""
    runs, clips = _cells(*cells)
    for number in without:
        clips.pop(number + 1)
    return convert(pdf_of_glyphs(runs, producer=_WORD, clips=clips, **how), "a.pdf", _OPTIONS).text


class TestWordClips:
    """Word sets a clip around a table cell where it draws something in it. A group of its clip boxes is read as a
    table when it covers its grid with no hole, stands alone, and is not in the header or footer; a tagged document is
    read from its tags and a ruled table from its rules, as before."""

    def test_a_table_without_borders_is_read_from_its_clips(self):
        assert "| Datum | 21-6-2021 |\n| --- | --- |\n| Betreft | Voortgang subsidieregeling |" in _word(_PAIRS)

    def test_word_through_acrobats_add_in_and_hangul_are_told_apart(self):
        class Document:
            def __init__(self, **information):
                self.metadata = information

        assert pdf._clips_its_cells(Document(Producer="Hancom PDF 1.3.0.550")) == "hancom"
        assert pdf._clips_its_cells(Document(Producer="Microsoft\u00ae Word 2016")) == "word"
        assert pdf._clips_its_cells(Document(Producer="Adobe PDF Library 11.0", Creator="Acrobat PDFMaker 11 for Word")) == "word"
        assert pdf._clips_its_cells(Document(Producer="Adobe PDF Library 11.0", Creator="Acrobat PDFMaker 11 for Excel")) is False
        assert pdf._clips_its_cells(Document(Producer="Microsoft: Print To PDF")) is False

    def test_one_row_is_a_table_where_a_cell_holds_several_lines(self):
        """As the DOCX reader writes Word's table of one row (a letterhead beside its date); one line of each is a line."""
        assert "|" not in _word(_PAIRS[:2])
        assert "| Athens | 18-03-2021<br>Ref. 1555 |" in _word(((72, 100, 172, 140, "Athens"), (172, 100, 400, 140, ["18-03-2021", "Ref. 1555"])))

    def test_a_grid_with_a_hole_is_a_piece_of_a_table_and_not_read_so(self):
        """An empty cell of Word has no clip: the boxes beside it are a piece of a table whose size is not known."""
        cells = (*_PAIRS, (72, 140, 172, 160, "Kenmerk"), (172, 140, 400, 160, ""))

        assert "|" not in _word(cells, without=(5,))
        assert "| Kenmerk | |" in _word(cells)

    def test_boxes_over_the_columns_just_below_make_it_a_piece(self):
        """An empty row between them: the rest of the same table."""
        assert "|" not in _word((*_PAIRS, (72, 155, 172, 175, "Bijlage")))
        assert "| Datum |" in _word((*_PAIRS, (72, 175, 172, 195, "Bijlage")))   # more than a row away
        # clipped twice a hair apart, as Word clips a cell's runs one by one: still a box below, not a box inside its twin
        assert "|" not in _word((*_PAIRS, (72, 155, 172, 175, "Bijlage"), (72.1, 155.1, 172, 175, "")))

    def test_boxes_over_the_columns_just_above_make_it_a_piece(self):
        assert "|" not in _word(((72, 65, 172, 85, "Onderwerp"), *_PAIRS))
        assert "| Datum |" in _word(((72, 45, 172, 65, "Onderwerp"), *_PAIRS))   # more than a row away

    def test_a_table_inside_a_cell_is_alone_among_its_own(self):
        """The cells of the table around it, beside and above, are of another table: its label and value stay apart."""
        outer = ((72, 100, 172, 120, "Name"), (172, 100, 400, 120, "Detail"),
                 (72, 120, 172, 170, "Kim"), (172, 120, 400, 170, ""))
        inner = ((180, 124, 280, 144, "Phone"), (280, 124, 390, 144, "1234"),
                 (180, 144, 280, 164, "Mail"), (280, 144, 390, 164, "k@x"))
        text = _word((*outer, *inner))

        assert "| Kim | Phone | 1234 |" in text and "| Kim | Mail | k@x |" in text

    def test_a_table_in_the_header_or_the_footer_is_left_to_the_running_lines(self):
        def moved(by: float) -> tuple:
            return tuple((x0, top + by, x1, bottom + by, text) for x0, top, x1, bottom, text in _PAIRS)

        assert "|" not in _word(moved(-60))    # 40pt to 80pt from the top of a page of 842
        assert "|" not in _word(moved(660))    # 760pt to 800pt
        assert "| Datum |" in _word(moved(0))

    def test_a_tagged_document_is_read_from_its_tags(self, monkeypatch):
        """Word tags every table it writes: one that states tables is left to them, its clips to nothing."""
        monkeypatch.setattr(pdf, "_tagged_tables", lambda document: {999: []})

        assert _AS_LINES in _word(_PAIRS)

    def test_a_ruled_table_there_is_read_from_its_rules(self):
        """Its header row drawn without clips: the clip boxes are its lower rows only, and the rules the whole."""
        runs, clips = _cells(*_PAIRS)
        runs += [(76, 842 - 92, 10, "Veld", False), (176, 842 - 92, 10, "Waarde", False)]   # a row above, unclipped
        rules = b"".join(b"%d %d m %d %d l S\n" % line for line in (
            (72, 762, 400, 762), (72, 742, 400, 742), (72, 722, 400, 722), (72, 702, 400, 702),
            (72, 762, 72, 702), (172, 762, 172, 702), (400, 762, 400, 702)))
        text = convert(pdf_of_glyphs(runs, producer=_WORD, clips=clips, around=(b"", b"0.5 w " + rules)), "a.pdf", _OPTIONS).text

        assert "| Veld | Waarde |\n| --- | --- |\n| Datum | 21-6-2021 |" in text

    def test_a_ruled_column_the_clips_leave_out_is_read_from_the_rules(self):
        runs, clips = _cells(*_PAIRS)
        runs += [(404, 842 - 112, 10, "open", False), (404, 842 - 132, 10, "closed", False)]   # a column, unclipped
        rules = b"".join(b"%d %d m %d %d l S\n" % line for line in (
            (72, 742, 500, 742), (72, 722, 500, 722), (72, 702, 500, 702),
            (72, 742, 72, 702), (172, 742, 172, 702), (400, 742, 400, 702), (500, 742, 500, 702)))
        text = convert(pdf_of_glyphs(runs, producer=_WORD, clips=clips, around=(b"", b"0.5 w " + rules)), "a.pdf", _OPTIONS).text

        assert "| Datum | 21-6-2021 | open |" in text

    def test_an_open_sided_ruled_table_there_is_read_from_its_rules(self):
        """Word's plain table styles draw the rules across only."""
        runs, clips = _cells(*_PAIRS)
        runs += [(76, 842 - 92, 10, "Veld", False), (176, 842 - 92, 10, "Waarde", False)]
        rules = b"".join(b"%d %d m %d %d l S\n" % line for line in ((72, 762, 400, 762), (72, 742, 400, 742), (72, 702, 400, 702)))
        text = convert(pdf_of_glyphs(runs, producer=_WORD, clips=clips, around=(b"", b"0.5 w " + rules)), "a.pdf", _OPTIONS).text

        assert "| Veld | Waarde |\n| --- | --- |\n| Datum | 21-6-2021 |" in text

    def test_borders_and_rules_that_show_no_row_leave_the_table(self):
        """A heading's bottom border, a heavy or a double border of the table, a shaded paragraph under it: no row of
        the table lies between them and it."""
        heading = [(76, 842 - 84, 12, "Projectgegevens", True)]
        for drawn, extra in ((b"72 748 m 523 748 l S\n", heading),                       # under the heading, 6pt above
                             (b"72 747.5 451 0.75 re f\n", heading),                     # the same, as Word fills it
                             (b"72 699 328 3 re f\n", []),                                # a 3pt bottom border
                             (b"72 699.5 328 0.5 re f 72 697.5 328 0.5 re f\n", []),      # a double one
                             (b"72 742 328 2.25 re f\n", []),                             # a heavy top border
                             (b"0.9 g 60 680 480 20 re f 0 g\n", [(76, 842 - 158, 10, "Toelichting volgt.", False)])):
            runs, clips = _cells(*_PAIRS)
            text = convert(pdf_of_glyphs(runs + extra, producer=_WORD, clips=clips, around=(b"", b"0.5 w " + drawn)),
                           "a.pdf", _OPTIONS).text

            assert "| Datum | 21-6-2021 |" in text, drawn

    def test_rules_across_only_show_a_header_of_any_shape(self):
        """With the rules across only: a header in both columns, in one, across both; the rules set a little in."""
        def read(header: list, left: float = 72, right: float = 400) -> str:
            runs, clips = _cells(*_PAIRS)
            rules = b"".join(b"%g %d m %g %d l S\n" % (left, y, right, y) for y in (762, 742, 702))
            return convert(pdf_of_glyphs(runs + header, producer=_WORD, clips=clips, around=(b"", b"0.5 w " + rules)),
                           "a.pdf", _OPTIONS).text

        both = [(76, 842 - 92, 10, "Veld", False), (176, 842 - 92, 10, "Waarde", False)]
        assert "| Veld | Waarde |\n| --- | --- |\n| Datum | 21-6-2021 |" in read(both)
        assert "| Veld | Waarde |\n| --- | --- |\n| Datum | 21-6-2021 |" in read(both, 72.9, 399.1)
        assert "| Veld | |\n| --- | --- |\n| Datum | 21-6-2021 |" in read(both[:1])
        assert "Gegevens |\n| --- | --- |\n| Datum | 21-6-2021 |" in read([(190, 842 - 92, 10, "Gegevens", False)])

    def test_a_ruled_table_with_a_caption_in_a_shaded_band_under_it(self):
        """Its own rules along its top and bottom, and a source line in a band as wide as the text column under it: the
        band's edge is no rule of the table."""
        runs, clips = _cells(*_PAIRS)
        runs += [(76, 842 - 153, 9, "Bron: CBS", False)]
        drawn = b"0.5 w 72 742 m 400 742 l S 72 702 m 400 702 l S 0.9 g 72 686 451 14 re f 0 g\n"
        text = convert(pdf_of_glyphs(runs, producer=_WORD, clips=clips, around=(b"", drawn)), "a.pdf", _OPTIONS).text

        assert "| Datum | 21-6-2021 |" in text

    def test_a_merged_cell_is_no_column_of_its_own_beside_a_shaded_paragraph(self):
        """A merged bottom row and a shaded paragraph under it: the paragraph's text lies in one column of the table,
        not in the merged one too."""
        cells = ((72, 100, 172, 120, "Datum"), (172, 100, 400, 120, "21-6-2021"), (72, 120, 400, 140, "Opmerking volgt"))
        runs, clips = _cells(*cells)
        runs += [(200, 842 - 156, 10, "Toelichting", False)]
        text = convert(pdf_of_glyphs(runs, producer=_WORD, clips=clips, around=(b"", b"0.9 g 60 684 480 16 re f 0 g\n")),
                       "a.pdf", _OPTIONS).text

        assert "<th>Datum</th><th>21-6-2021</th>" in text

    def test_a_rule_above_one_line_of_one_column_shows_no_row(self):
        runs, clips = _cells(*_PAIRS)
        runs += [(76, 842 - 92, 10, "Veld", False)]   # one cell of text only: a caption, not a row
        text = convert(pdf_of_glyphs(runs, producer=_WORD, clips=clips, around=(b"", b"0.5 w 72 762 m 400 762 l S\n")),
                       "a.pdf", _OPTIONS).text

        assert "| Datum | 21-6-2021 |" in text

    def test_past_the_bound_of_rules_in_a_band_the_rules_are_read(self):
        """Fifty rules or fewer above the table are each looked at; more, and the page is read from its rules."""
        def read(count: int) -> str:
            runs, clips = _cells(*_PAIRS)
            rules = b"".join(b"72 %.2f m 400 %.2f l S\n" % (743 + 0.3 * index, 743 + 0.3 * index) for index in range(count))
            return convert(pdf_of_glyphs(runs, producer=_WORD, clips=clips, around=(b"", b"0.1 w " + rules)), "a.pdf", _OPTIONS).text

        assert "| Datum | 21-6-2021 |" in read(_pdf_ruled_tables._CLIP_RULES_MAX)
        assert "| Datum |" not in read(_pdf_ruled_tables._CLIP_RULES_MAX + 1)

    def test_a_frame_of_the_page_is_no_ruled_table_over_it(self):
        """A page border split under a header band: a box of the layout, read as no table, leaves the clips their table."""
        frame = b"0.5 w 36 36 523 770 re S 36 790 m 559 790 l S\n"

        assert "| Datum | 21-6-2021 |" in _word(_PAIRS, around=(b"", frame))

    def test_the_margin_is_measured_on_the_page_where_it_starts_elsewhere(self):
        """A media box that does not start at 0: the header band is the top tenth of the page, wherever it lies."""
        moved = tuple((x0, top - 60, x1, bottom - 60, text) for x0, top, x1, bottom, text in _PAIRS)
        runs, clips = _cells(*moved)
        shifted = pdf_of_glyphs(runs, producer=_WORD, clips=clips).replace(b"/MediaBox [0 0 595 842]", b"/MediaBox [50 -100 645 742]")
        assert b"/MediaBox [50 -100 645 742]" in shifted
        runs = [(x + 50, y - 100, *rest) for x, y, *rest in runs]
        clips = {number: (x0 + 50, y0 - 100, x1 + 50, y1 - 100) for number, (x0, y0, x1, y1) in clips.items()}
        shifted = pdf_of_glyphs(runs, producer=_WORD, clips=clips).replace(b"/MediaBox [0 0 595 842]", b"/MediaBox [50 -100 645 742]")

        assert "|" not in convert(shifted, "a.pdf", _OPTIONS).text
        assert "Datum" in convert(shifted, "a.pdf", _OPTIONS).text

    def test_hangul_tables_are_read_without_words_conditions(self):
        """A hole, a box just below, the top tenth of the page: Hangul clips every cell, and its table is read."""
        assert "| Datum | 21-6-2021 |" in _read((*_PAIRS, (72, 140, 172, 160, "Kenmerk")))
        assert "| Datum | 21-6-2021 |" in _read(tuple((x0, top + 660, x1, bottom + 660, text) for x0, top, x1, bottom, text in _PAIRS))
