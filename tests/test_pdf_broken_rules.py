"""Rows of a ruled table that only the breaks of its vertical rules part (`_pdf_broken_rules`)."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert


_ROW = 14.0
_NAMES = ["Alpha", "Beta", "Gamma", "Delta"]
_SCORES = ["0.81", "0.77", "0.93", "0.64"]
_TIMES = ["12.5", "30.1", "8.4", "19.0"]


def _table(body: list[list[str]], *, header: list[list[str]] | None = None, widths: tuple[float, ...] = (110, 90, 90),
           broken: bool = True, gap: float = 0.0, whole_rule: int | None = None, extra: list[tuple[float, float, str]] = (),
           first_break: float | None = None, row: float = _ROW) -> bytes:
    """A PDF with one table as TeX draws it: rules above and under the `header` rows and at the end, none between the rows of
    the `body`, and vertical rules in one piece per row (`broken`), `gap` apart. The vertical rule `whole_rule` is
    drawn in one piece. `extra` are texts at (x, rows from the top of the body). `first_break` breaks every row's rules that far
    below its top instead of at its end."""
    from reportlab.pdfgen import canvas

    header = [["Name", "Score", "Time"]] if header is None else header
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(400, 500))
    pdf.setFont("Helvetica", 10)
    pdf.setLineWidth(0.4)
    left, top = 40.0, 440.0
    edges = [left + sum(widths[:index]) for index in range(len(widths) + 1)]
    pdf.drawString(left, 470, "Table 1: Results of the four methods on the test set.")
    blocks = [block for block in (header, body) if block]
    y = top
    pdf.line(edges[0], y, edges[-1], y)
    for block in blocks:
        start = y
        for cells in block:
            for x, text in zip(edges, cells, strict=False):
                if text:
                    pdf.drawString(x + 5, y - row + 4, text)
            for index, x in enumerate(edges):
                if index == whole_rule or not broken:
                    continue
                if first_break is not None:
                    pdf.line(x, y, x, y - first_break)
                    pdf.line(x, y - first_break, x, y - row)
                else:
                    pdf.line(x, y - gap, x, y - row)
            y -= row
        for index, x in enumerate(edges):
            if index == whole_rule or not broken:
                pdf.line(x, start, x, y)
        if block is body:
            for x, rows, text in extra:
                pdf.drawString(x, start - rows * row, text)
        pdf.line(edges[0], y, edges[-1], y)
    pdf.drawString(left, y - 60, "The second method is the slowest of the four that were compared here.")
    pdf.save()
    return buffer.getvalue()


def _text(data: bytes) -> str:
    return convert(data, "a.pdf", ConvertOptions(page_markers=False)).text


_BODY = [list(row) for row in zip(_NAMES, _SCORES, _TIMES, strict=True)]
_WORDS = [["Alpha", "small", "free"], ["Beta", "large", "paid"], ["Gamma", "large", "free"], ["Delta", "small", "paid"]]


class TestRowsBetweenBreaks:
    def test_a_row_ends_where_every_vertical_rule_is_broken(self):
        """TeX draws the vertical rules row by row: the four rows were one, with four lines in each cell."""
        text = _text(_table(_BODY))

        assert "| Name | Score | Time |\n| --- | --- | --- |\n| Alpha | 0.81 | 12.5 |\n| Beta | 0.77 | 30.1 |" in text
        assert "| Delta | 0.64 | 19.0 |" in text
        assert "<br>" not in text

    def test_rows_of_words_are_parted_too(self):
        text = _text(_table([["Alpha", "small", "free"], ["Beta", "large", "paid"], ["Gamma", "large", "free"]]))

        assert "| Alpha | small | free |\n| Beta | large | paid |\n| Gamma | large | free |" in text

    def test_rules_in_one_piece_say_nothing_about_rows(self):
        """As many lines in each cell are no rows: forms and tables of text hold such cells everywhere."""
        text = _text(_table(_WORDS, broken=False))

        assert "| Alpha<br>Beta<br>Gamma<br>Delta | small<br>large<br>large<br>small |" in text

    @pytest.mark.parametrize("whole", [0, 1, 3])
    def test_one_rule_that_goes_on_keeps_the_row_whole(self, whole):
        text = _text(_table(_WORDS, whole_rule=whole))

        assert "| Alpha |" not in text
        assert "small<br>large" in text

    def test_the_gaps_of_a_dashed_rule_are_no_breaks(self):
        text = _text(_table(_WORDS, gap=2.0))

        assert "| Alpha | small | free |" not in text

    def test_a_break_too_near_the_edge_for_a_line_parts_nothing(self):
        """Some programs draw the first points of the sides of a cell on their own."""
        body = [["Alpha", "0.81", "12.5"]]
        text = _text(_table(body, first_break=5.0, row=30.0))

        assert "| Alpha | 0.81 | 12.5 |" in text
        assert "|  |" not in text


class TestCellsThatStayWhole:
    def test_a_label_in_the_middle_of_its_rows_is_written_on_each(self):
        body = [["", *row] for row in zip(_NAMES, _SCORES, _TIMES, strict=True)]
        text = _text(_table(body, header=[["Group", "Name", "Score", "Time"]], widths=(80, 80, 70, 70),
                            extra=[(45, 2.25, "Trained")]))

        for name, score, time in zip(_NAMES, _SCORES, _TIMES, strict=True):
            assert f"| Trained | {name} | {score} | {time} |" in text

    def test_a_number_in_the_middle_row_belongs_to_that_row(self):
        body = [["Alpha", "0.81", ""], ["Beta", "0.77", "30.1"], ["Gamma", "0.93", ""]]
        text = _text(_table(body))

        assert "| Alpha | 0.81 | |\n| Beta | 0.77 | 30.1 |\n| Gamma | 0.93 | |" in text

    def test_text_that_goes_on_under_an_empty_first_cell_stays_with_its_row(self):
        body = [["Alpha", "0.81", "first of"], ["", "", "two lines"], ["Beta", "0.77", "one line"]]
        text = _text(_table(body))

        assert "| Alpha | 0.81 | first of<br>two lines |\n| Beta | 0.77 | one line |" in text

    def test_a_sentence_beside_a_number_set_over_the_break_is_not_cut(self):
        """The number stands in the middle of two lines: it is the number of both, and they are one row."""
        body = [["", "Last day on which", "See the site"], ["", "offers are taken", "of the office"]]
        text = _text(_table(body, header=[["No.", "Subject", "Note"]], extra=[(45, 1.25, "4.2.")]))

        assert "| 4.2. | Last day on which offers are taken | See the site<br>of the office |" in text

    def test_lines_out_of_step_with_the_rows_part_nothing(self):
        """One side of a balance sheet has its lines at a pitch of their own."""
        body = [["", score, time] for score, time in zip(_SCORES, _TIMES, strict=True)]
        text = _text(_table(body, extra=[(45, 0.8 + step * 0.85, name) for step, name in enumerate([*_NAMES[:3], "Sum"])]))

        assert "Alpha<br>Beta<br>Gamma<br>Sum" in text
        assert text.count("Beta") == 1

    def test_one_column_of_lines_beside_a_label_stays_a_cell(self):
        body = [["", "Shown at the door"], ["", "or sent by mail"], ["", "within ten days"], ["", "of the request"]]
        text = _text(_table(body, header=[["Paper", "How"]], widths=(100, 180), extra=[(45, 2.25, "Permit")]))

        assert "| Permit | Shown at the door<br>or sent by mail<br>within ten days<br>of the request |" in text


    def test_a_value_under_an_empty_first_cell_is_a_row_of_its_own(self):
        text = _text(_table([["Alpha", "0.81", "12.5"], ["", "0.77", "30.1"], ["Beta", "0.93", "8.4"]]))

        assert "| Alpha | 0.81 | 12.5 |\n| | 0.77 | 30.1 |\n| Beta | 0.93 | 8.4 |" in text

    def test_a_label_turned_on_its_side_is_written_on_each_row(self):
        from opendockit.extractors._pdf_broken_rules import _Cell, _is_label_over_rows

        turned = [{"text": letter, "upright": False, "matrix": (0, 10, -10, 0, 0, 0), "x0": 4, "x1": 12, "top": top, "bottom": top + 6}
                  for letter, top in zip("Model", range(2, 40, 7), strict=False)]
        edges = [0, 14, 28, 42]

        assert _is_label_over_rows(_Cell((0, 0, 20, 42), turned, []), edges, set(), first=False)
        assert not _is_label_over_rows(_Cell((0, 0, 20, 42), [], []), edges, set(), first=True)

    def test_words_in_the_last_rows_are_no_label_over_all(self):
        """A label stands in the middle of its rows; one that starts further down is of the rows there."""
        body = [["", *row] for row in zip([*_NAMES, "Omega"], [*_SCORES, "0.55"], [*_TIMES, "7.7"], strict=True)]
        text = _text(_table(body, header=[["Group", "Name", "Score", "Time"]], widths=(80, 80, 70, 70),
                            extra=[(45, 3.72, "Trained")]))

        assert "| | Alpha | 0.81 | 12.5 |" in text
        assert "| Trained | Delta | 0.64 | 19.0 |" in text

    def test_a_number_set_over_two_rows_is_written_on_both(self):
        """The text of a cell is not cut at a break it stands across."""
        body = [["", "0.81", "12.5"], ["", "0.77", "30.1"]]
        text = _text(_table(body, extra=[(45, 1.25, "128")]))

        assert "| 128 | 0.81 | 12.5 |\n| 128 | 0.77 | 30.1 |" in text

    def test_a_list_of_lines_with_little_beside_it_stays_a_cell(self):
        """Less than half of the rows would have a second cell: the lines of one text with short notes beside it."""
        body = [["Fire wall licences", "State", ""], ["Briefing: none", "Pretoria", ""], ["Bids from: office", "", ""],
                ["Post bids to: office", "", ""], ["Forms from: office", "", ""]]
        text = _text(_table(body, header=[["Text", "Where", "Note"]]))

        assert "| State<br>Pretoria |" in text

    def test_a_text_with_a_wrapped_note_beside_its_first_lines_stays_a_cell(self):
        """Two rows of four with a second cell are no more than half: the note goes on beside the second line of the text."""
        body = [["Supply of steel", "National", ""], ["Briefing: none", "Workshop", ""], ["Bids from: office", "", ""],
                ["Post bids to: office", "", ""]]
        text = _text(_table(body, header=[["Text", "Where", "Note"]]))

        assert "National<br>Workshop" in text or "National Workshop" in text

    def test_pieces_that_nearly_meet_are_one_rule(self):
        assert "| Alpha | 0.81 | 12.5 |\n| Beta | 0.77 | 30.1 |" in _text(_table(_BODY, gap=0.5))

    def test_a_break_above_the_first_line_makes_no_empty_row(self):
        from types import SimpleNamespace

        from opendockit.extractors._pdf_broken_rules import _parted_cells

        cells = [(0, 0, 50, 33), (50, 0, 100, 33)]
        chars = [{"text": "7", "upright": True, "matrix": (1, 0, 0, 1, 0, 0), "x0": x, "x1": x + 5, "top": top, "bottom": top + 10}
                 for x in (5, 55) for top in (7, 21)]
        page = SimpleNamespace(chars=chars, objects={}, images=[])

        assert _parted_cells(page, cells, [0, 5, 19, 33], heads=False, labelled=False) == dict.fromkeys(cells, [0, 19, 33])


def test_a_row_of_labels_alone_is_left_whole():
    from types import SimpleNamespace

    from opendockit.extractors._pdf_broken_rules import _parted_cells

    cells = [(0, 0, 50, 28), (50, 0, 100, 28)]
    chars = [{"text": "A", "upright": True, "matrix": (1, 0, 0, 1, 0, 0), "x0": x, "x1": x + 5, "top": 9, "bottom": 19} for x in (5, 55)]

    assert _parted_cells(SimpleNamespace(chars=chars, objects={}, images=[]), cells, [0, 14, 28], heads=False, labelled=False) == {}
    values = [{**char, "text": "7"} for char in chars]
    assert _parted_cells(SimpleNamespace(chars=values, objects={}, images=[]), cells, [0, 5, 28], heads=False, labelled=False) == {}


class TestNamesOfSomeRows:
    """What a column says of some rows only stays with them."""

    _HEADER = [["Name", "Score", "Time", "Note"]]
    _WIDTHS = (80, 70, 70, 90)
    _WORDS = [["", "apple", "red"], ["Fruit", "pear", "green"], ["", "plum", "blue"],
              ["", "carrot", "orange"], ["Root", "beet", "white"], ["", "leek", "yellow"]]

    def test_a_note_on_the_middle_row_is_of_that_row(self):
        body = [[*row, note] for row, note in zip(_BODY[:3], ["", "ours", ""], strict=True)]
        text = _text(_table(body, header=self._HEADER, widths=self._WIDTHS))

        assert "| Alpha | 0.81 | 12.5 | |\n| Beta | 0.77 | 30.1 | ours |\n| Gamma | 0.93 | 8.4 | |" in text

    def test_notes_on_the_middle_rows_are_not_one_label(self):
        body = [[*row, note] for row, note in zip(_BODY, ["", "ours", "retrained", ""], strict=True)]
        text = _text(_table(body, header=self._HEADER, widths=self._WIDTHS))

        assert "| Beta | 0.77 | 30.1 | ours |\n| Gamma | 0.93 | 8.4 | retrained |\n| Delta | 0.64 | 19.0 | |" in text

    def test_a_name_of_two_lines_in_the_first_column_is_of_all_rows(self):
        body = [["", "0.81", "12.5"], ["Trained", "0.77", "30.1"], ["twice", "0.93", "8.4"], ["", "0.64", "19.0"]]
        text = _text(_table(body))

        assert "| Trained twice | 0.81 | 12.5 |" in text.replace("<br>", " ")
        assert "| Trained twice | 0.64 | 19.0 |" in text.replace("<br>", " ")

    @pytest.mark.parametrize(("middles", "across", "label"), [((14, 42), set(), False), ((21, 35), {28}, True), ((42,), set(), False)])
    def test_the_names_of_two_rows_far_apart_are_not_one(self, middles, across, label):
        """'A' and 'B' in two high rows leave more than half of the column white, as a name of two lines does."""
        from opendockit.extractors._pdf_broken_rules import _Cell, _is_label_over_rows

        chars = [{"text": "A", "upright": True, "matrix": (1, 0, 0, 1, 0, 0), "x0": 5, "x1": 10, "top": y - 4, "bottom": y + 4}
                 for y in middles]

        assert _is_label_over_rows(_Cell((0, 0, 50, 56), chars, []), [0, 28, 56], across, first=True) is label

    def test_two_names_in_the_first_column_are_not_one(self):
        text = _text(_table([[row[0], str(number), "0.5"] for number, row in enumerate(self._WORDS)]))

        assert "| Fruit | 1 | 0.5 |" in text and "| Root | 4 | 0.5 |" in text
        assert "Fruit<br>Root" not in text and "Fruit Root" not in text

    def test_the_first_rows_of_a_group_do_not_join_the_group_above(self):
        """Words alone, the name of each group on its middle row: 'carrot' stood in the row of 'Fruit'."""
        text = _text(_table(self._WORDS, header=[["Kind", "Name", "Colour"]]))

        assert "| Fruit | pear | green |\n| | plum | blue |\n| | carrot | orange |\n| Root | beet | white |" in text

    @pytest.mark.parametrize("more", [["", "the others", "", ""], ["", "the others", "and so on", ""]])
    def test_a_row_that_fills_less_than_the_one_above_goes_on_with_it(self, more):
        text = _text(_table([["One", "Alpha and", "one, two", "red"], more, ["Two", "Beta", "three", "green"],
                             ["Three", "Gamma", "four", "blue"], ["Four", "Delta", "five", "white"]],
                            header=[["No.", "Name", "Kind", "Colour"]], widths=(60, 90, 90, 70)))

        assert "| One | Alpha and" in text and "| | the others" not in text
        assert "| Two | Beta | three | green |" in text

    def test_a_second_line_beside_a_name_of_one_line_is_no_row(self):
        text = _text(_table([["Alpha", "first part"], ["", "second part"], ["Beta", "one part"], ["Gamma", "one part"]],
                            header=[["Name", "Parts"]], widths=(80, 200)))

        assert "| | second part |" not in text and "| Beta | one part |" in text

    def test_a_line_that_goes_on_beside_a_name_over_all_rows_is_no_row(self):
        body = [["", "Alpha and", "small"], ["", "the others", ""], ["", "Beta", "large"], ["", "Gamma", "small"]]
        text = _text(_table(body, extra=[(45, 2.2, "Both")]))

        assert "| Both | the others" not in text and "| Both | Beta | large |\n| Both | Gamma | small |" in text

    def test_one_full_column_does_not_make_wrapped_text(self):
        """'Deliveries' had no room beside 'Services', but the other cells had."""
        text = _text(_table([["Services", "Two", "Three"], ["Deliveries", "Five", "Six"]], header=[["A", "B", "C"]], row=28,
                            widths=(60, 90, 90), extra=[(105, 0.45, "more")]))

        assert "| Deliveries | Five | Six |" in text

    def test_words_that_run_on_under_an_empty_first_cell_are_one_row(self):
        """Every cell goes on, since none had room for the next word."""
        text = _text(_table([["Files", "Data in a new", "Systematic new"], ["", "relocation", "evidence"], ["Others", "None", "None"],
                             ["More", "None", "None"]], header=[["Kind", "First", "Second"]], widths=(80, 72, 78)))

        assert "| | relocation" not in text

    @pytest.mark.parametrize("rows", [1.05, 1.2, 1.35])
    def test_a_name_between_the_lines_of_two_rows_is_of_both(self, rows):
        text = _text(_table([["", "Lines", "0.96"], ["", "Pages", "0.97"]], extra=[(45, rows, "Words")]))

        assert "| Words | Lines | 0.96 |\n| Words | Pages | 0.97 |" in text

    def test_names_over_two_rows_each(self):
        """Two names between the lines of their rows, far apart: the rows are parted and each name keeps to its own."""
        body = [["", name, score] for name, score in zip(_NAMES, _SCORES, strict=True)]
        text = _text(_table(body, extra=[(45, 1.2, "Fruit"), (45, 3.2, "Root")]))

        assert "| Fruit | Alpha | 0.81 |\n| Fruit | Beta | 0.77 |\n| Root | Gamma | 0.93 |\n| Root | Delta | 0.64 |" in text

    def test_a_picture_over_two_rows_stays_in_its_cell(self):
        from opendockit.extractors._pdf_broken_rules import _Cell, _set_over_two_rows

        picture = {"x0": 105, "x1": 145, "top": 3, "bottom": 25}
        text = [{"text": "a", "upright": True, "x0": 5, "x1": 10, "top": top, "bottom": top + 10} for top in (2, 16)]
        cells = [_Cell((0, 0, 50, 28), text, [picture]), _Cell((100, 0, 150, 28), [], [picture]),
                 _Cell((90, 0, 160, 28), text, [picture])]

        assert _set_over_two_rows(cells, [0, 14, 28]) == [set(), {14}, set()]

    @pytest.mark.parametrize(("middle", "both"), [(8, False), (10, False), (12, True), (14, True), (16, True), (18, False), (21, False)])
    def test_a_line_is_of_two_rows_where_it_lies_between_their_lines(self, middle, both):
        """The other cells have their lines at 7 and 21, and the break is not in the middle of them."""
        from opendockit.extractors._pdf_broken_rules import _Cell, _set_over_two_rows

        def cell(*middles: float) -> _Cell:
            return _Cell((0, 0, 50, 28), [{"text": "a", "x0": 5, "x1": 10, "top": y - 1, "bottom": y + 1} for y in middles], [])

        assert _set_over_two_rows([cell(middle), cell(7, 21), cell(7, 21)], [0, 15, 28])[0] == ({15} if both else set())

    def test_a_line_beside_cells_of_several_lines_is_not_placed(self):
        from opendockit.extractors._pdf_broken_rules import _Cell, _set_over_two_rows

        def cell(*middles: float) -> _Cell:
            return _Cell((0, 0, 50, 28), [{"text": "a", "x0": 5, "x1": 10, "top": y - 1, "bottom": y + 1} for y in middles], [])

        assert _set_over_two_rows([cell(12), cell(3, 9, 21)], [0, 15, 28]) == [set(), set()]

    def test_the_lines_of_a_cell_are_read_once(self, monkeypatch):
        """They were read again for each break: a row of 800 lines took ten times as long as before."""
        from opendockit.extractors import _pdf_broken_rules

        read = []
        monkeypatch.setattr(_pdf_broken_rules, "_char_lines", lambda chars, real=_pdf_broken_rules._char_lines: read.append(1) or real(chars))
        _text(_table([["One", "Two", "Three"], ["Four", "Five", "Six"]] * 4, header=[["A", "B", "C"]], row=28, extra=[(45, 0.45, "more")]))

        assert 0 < len(read) <= 6


class TestRowsBesideAMergedCell:
    """`_parted_cells` and `_with_rows_between_breaks` with a cell that rules drawn over some columns make higher."""

    @staticmethod
    def _read(first: list[tuple[float, str]], body: list[list[str]]) -> str:
        """Two groups of as many rows parted by a rule that leaves out the first column, whose lines are `first`."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(400, 500))
        pdf.setFont("Helvetica", 10)
        edges, top = (40, 130, 230, 330), 440
        for y, start in ((top, 40), (top - 14, 40), (top - 14 - 7 * len(body), 130), (top - 14 - 14 * len(body), 40)):
            pdf.line(start, y, 330, y)
        for row, cells in enumerate([["Group", "Name", "Kind"], *body]):
            for x, text in zip(edges if row == 0 else edges[1:], cells, strict=False):
                pdf.drawString(x + 5, top - 14 * (row + 1) + 4, text)
            for x in edges:
                pdf.line(x, top - 14 * row, x, top - 14 * (row + 1))
        for rows, text in first:
            pdf.drawString(45, top - 14 - 14 * rows + 4, text)
        pdf.drawString(40, 300, "The table above lists the groups that took part in the study.")
        pdf.save()
        return _text(buffer.getvalue())

    def test_rows_beside_a_merged_label_are_parted(self):
        text = self._read([(2.5, "Both")], [["Alpha", "small"], ["Beta", "large"], ["Gamma", "small"], ["Delta", "large"]])

        assert "| Both | Alpha | small |\n| Both | Beta | large |\n| Both | Gamma | small |\n| Both | Delta | large |" in text

    def test_a_line_that_goes_on_beside_a_merged_label_is_no_row(self):
        text = self._read([(3.5, "Both")], [["Alpha and", "small"], ["the others", ""], ["Beta", "large"],
                                            ["Gamma", "small"], ["Delta", "large"], ["Omega", "small"]])

        assert "| Both | the others |" not in text
        assert "| Both | Beta | large |\n| Both | Gamma | small |\n| Both | Delta | large |" in text

    def test_a_header_is_as_deep_as_the_cells_of_its_first_row(self):
        """'Distinc-/tion' under 'Passed', beside a name over both rows of the header, is one name."""
        from types import SimpleNamespace

        from opendockit.extractors._pdf_broken_rules import _with_rows_between_breaks

        def chars(text: str, x: float, top: float) -> list[dict]:
            return [{"text": letter, "upright": True, "matrix": (1, 0, 0, 1, 0, 0), "x0": x + 5 * index, "x1": x + 5 * index + 5,
                     "top": top, "bottom": top + 10} for index, letter in enumerate(text)]

        cells = [(0, 0, 60, 42), (60, 0, 180, 14), (60, 14, 120, 42), (120, 14, 180, 42),
                 (0, 42, 60, 56), (60, 42, 120, 56), (120, 42, 180, 56)]
        page = SimpleNamespace(objects={}, images=[], chars=[
            *chars("School", 5, 16), *chars("Passed", 65, 2), *chars("Distinc-", 65, 16), *chars("tion", 65, 30),
            *chars("Grade", 125, 16), *chars("one", 125, 30), *chars("North", 5, 44), *chars("7", 65, 44), *chars("8", 125, 44)])
        table = SimpleNamespace(page=page, cells=cells, rows=[1, 2, 3], columns=[1, 2, 3], bbox=(0, 0, 180, 56))
        pieces = [{"x0": x, "top": 14 * row, "bottom": 14 * (row + 1)} for x in (0, 60, 120, 180) for row in range(4)]

        assert _with_rows_between_breaks(page, table, lambda: pieces) is table

    def test_lines_that_fill_a_merged_cell_keep_the_rows_beside_it_whole(self):
        """The first column has rows of its own, out of step: each row beside it would be given all of them."""
        text = self._read([(0.9 + 0.75 * line, f"Item {line}") for line in range(5)],
                          [["Alpha", "small"], ["Beta", "large"], ["Gamma", "small"], ["Delta", "large"]])

        assert "Alpha<br>Beta" in text and "Gamma<br>Delta" in text


class TestHeaderOfSeveralLines:
    def test_a_header_of_two_lines_stays_one_row(self):
        text = _text(_table(_BODY, header=[["Method", "Highest", "Average"], ["name", "score", "time"]]))

        assert "Method<br>name | Highest<br>score | Average<br>time |" in text
        assert "| Alpha | 0.81 | 12.5 |" in text

    def test_years_in_its_second_line_part_no_header(self):
        text = _text(_table(_BODY, header=[["Method", "August", "August"], ["name", "2012", "2013"]]))

        assert "Method<br>name | August<br>2012 | August<br>2013 |" in text

    def test_a_table_without_a_rule_under_its_header_is_parted(self):
        text = _text(_table([["Name", "Score", "Time"], *_BODY], header=[]))

        assert "| Name | Score | Time |\n| --- | --- | --- |\n| Alpha | 0.81 | 12.5 |" in text


class TestTextThatRunsOn:
    _LINES = [["Meets the needs of", "Works within the", "Seeks to satisfy"],
              ["clients as they are", "rules that apply", "every client that"],
              ["stated in writing", "to this function", "comes to him"]]

    def test_text_wrapped_in_its_cells_is_one_row(self):
        """A break in the sides of a cell of wrapped text ends no row: the next word had no room on the line above."""
        text = _text(_table(self._LINES[1:], header=[["First", "Second", "Third"]], widths=(95, 85, 90), row=28,
                            extra=[(45 + left, 0.45, line) for left, line in zip((0, 95, 180), self._LINES[0], strict=True)]))

        assert "| Meets the needs of clients as they are stated in writing | Works within the" in text.replace("<br>", " ")

    def test_lines_that_leave_room_for_the_next_word_are_rows(self):
        """Cells of several lines are no wrapped text by themselves."""
        text = _text(_table([["One", "Two", "Three"], ["Four", "Five", "Six"]], header=[["A", "B", "C"]], row=28,
                            extra=[(45, 0.45, "more")]))

        assert "| Two | Three |" in text and "| Four | Five | Six |" in text

    def test_rows_as_wide_as_their_column_are_rows(self):
        """The longest text of a column leaves no room either, in a table made as wide as its texts."""
        text = _text(_table([["Alpha method", "small"], ["Beta methods", "large"], ["Gamma method", "large"]],
                            header=[["Name", "Size"]], widths=(76, 60)))

        assert "| Alpha method | small |\n| Beta methods | large |\n| Gamma method | large |" in text


def test_a_page_of_many_broken_tables_reads_each_from_its_own_rules():
    """Two tables one under another whose rules stand at the same places are parted each by its own breaks."""
    from opendockit.extractors._pdf_broken_rules import _broken_columns, _stretches_within

    edges = [{"x0": 10.0, "top": top, "bottom": top + 12} for top in (0, 12, 24, 100, 112)]
    (column,) = _broken_columns(edges)

    assert column == (10.0, [(0, 36, [12.0, 24.0]), (100, 124, [112.0])])
    assert _stretches_within(column, 100, 124) == [(100, 124, [112.0])]
    assert _stretches_within(column, 40, 90) == [(0, 36, [])]


def test_a_piece_drawn_over_the_whole_height_leaves_no_break():
    from opendockit.extractors._pdf_broken_rules import _broken_columns

    pieces = [{"x0": 10.0, "top": 0, "bottom": 36}, *({"x0": 10.2, "top": top, "bottom": top + 12} for top in (0, 12, 24))]

    assert _broken_columns(pieces) == [(10.0, [(0, 36, [])])]
