"""The header of a PDF table without a grid that stands between the table's top rule and the rule under the header."""

from io import BytesIO
from types import SimpleNamespace

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_chars import _word_places
from opendockit.extractors._pdf_header_bands import _join_headers_between_rules, _may_be_a_header
from opendockit.extractors._pdf_model import _Line, _Table


_BODY = [["Alpha", "0.81", "12.5", "3.1"], ["Beta", "0.77", "30.1", "2.8"], ["Gamma", "0.93", "8.4", "4.6"],
         ["Delta", "0.64", "19.0", "1.9"]]
_EDGES = (60, 200, 270, 340)


def _table(header: list[list[tuple[float, str]]], body: list[list[str]] = _BODY, *, rules: tuple[float, ...] = (0, 1, -1),
           short: tuple[tuple[float, float, float], ...] = (), above: str = "", width: float = 330) -> str:
    """A table with the lines `header` ((x, text) pairs) over the rows `body`, 14pt each. `rules` are drawn over the whole width:
    0 above the header, 1 under it, 2 under the first row, -1 at the end; `short` are (line of the header, left, right)."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(450, 600))
    pdf.setFont("Helvetica", 10)
    pdf.drawString(55, 560, "The results of the four methods are compared in the table that follows.")
    if above:
        pdf.drawString(55, 520, above)
    top = 500
    for number, line in enumerate(header):
        for x, text in line:
            pdf.drawString(x, top - 14 * (number + 1) + 4, text)
    start = top - 14 * len(header) - 2
    for number, row in enumerate(body):
        for x, text in zip(_EDGES, row, strict=False):
            pdf.drawString(x, start - 14 * (number + 1) + 4, text)
    places = {0: top, 1: start, 2: start - 14, -1: start - 14 * len(body)}
    for rule in rules:
        pdf.line(55, places[rule], 55 + width, places[rule])
    for number, left, right in short:
        pdf.line(left, top - 14 * number, right, top - 14 * number)
    pdf.drawString(55, 300, "The third method is the best of the four that were compared here.")
    pdf.save()
    return convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text


class TestHeaderBetweenRules:
    def test_names_read_as_one_line_become_the_header(self):
        """'Accuracy Seconds Memory' stand too close together to be cells; each goes over the column it stands over."""
        text = _table([[(60, "Method"), (192, "Accuracy   Seconds of run   Memory used")]])

        assert "| Method | Accuracy | Seconds of run | Memory used |\n| --- | --- | --- | --- |\n| Alpha | 0.81 | 12.5 | 3.1 |" in text

    def test_a_name_over_a_group_of_columns_is_written_over_them(self):
        text = _table([[(230, "Validation split")], [(60, "Method"), (200, "Score"), (270, "Time"), (340, "Size")]],
                      short=((1, 195, 300),))

        assert ('<tr><th rowspan="2">Method</th><th colspan="2">Validation split</th><th rowspan="2">Size</th></tr>\n'
                "<tr><td>Score</td><td>Time</td></tr>\n<tr><td>Alpha</td><td>0.81</td><td>12.5</td><td>3.1</td></tr>") in text

    def test_text_that_is_no_header_stays_a_paragraph(self):
        sentence = "These numbers were taken from the runs that are described in the section before"
        text = _table([[(60, sentence)]])

        assert sentence in text
        assert f"| {sentence[:10]}" not in text

    def test_the_end_of_the_table_above_is_no_header(self):
        """Rules over and under the first row: it is the header, and what stands over the rules is not of this table."""
        text = _table([[(60, "Total"), (200, "all four"), (270, "methods")]], [["Method", "Score", "Time", "Size"], *_BODY],
                      rules=(0, 1, 2, -1))

        assert "| Method | Score | Time | Size |\n| --- | --- | --- | --- |\n| Alpha |" in text
        assert "Total Method" not in text

    def test_a_row_of_values_is_no_header(self):
        text = _table([[(60, "Omega"), (192, "0.55   14.2   5.5   0.1   7.1   3.4")]])

        assert "| Omega" not in text.split("| ---")[0]

    def test_a_formula_is_no_header(self):
        text = _table([[(60, "Rate"), (192, "= 2.7(V + 35)   and the one of the second")]])

        assert "| Rate" not in text

    def test_names_of_more_columns_than_were_found_are_no_header(self):
        """'Level', 'Kind' and 'Group' stand over one column: two of the table's were not found."""
        text = _table([[(60, "Level"), (105, "Kind"), (150, "Group"), (200, "Score"), (262, "Seconds of the run it took")]])

        assert "| Level" not in text and "Level" in text

    def test_a_caption_between_the_rules_is_no_header(self):
        text = _table([[(60, "Table 2"), (192, "Accuracy   Seconds of run   Memory used")]])

        assert "| Table 2" not in text

    def test_names_for_less_than_half_of_the_columns_are_no_header(self):
        text = _table([[(60, "Methods of the first group")]])

        assert "| Methods of the first group" not in text and "Methods of the first group" in text

    def test_a_table_further_up_keeps_its_rules(self):
        """The two rules over the first row lie far apart: the upper one is no rule of this table."""
        text = _table([[(60, "Method"), (192, "Accuracy   Seconds of run   Memory used")], *[[(60, "and so on")]] * 7])

        assert "| Method | Accuracy" not in text

    def test_no_rule_over_the_names_no_header(self):
        text = _table([[(60, "Method"), (192, "Accuracy   Seconds of run   Memory used")]], rules=(1, -1))

        assert "| Method | Accuracy" not in text


def _line(top: float, x0: float, x1: float, text: str, **more: object) -> _Line:
    return _Line(top=top, bottom=top + 10, x0=x0, x1=x1, text=text, size=10, **more)


_SPANS = ((60, 100), (150, 180), (230, 260), (310, 340))
_NAMES = [(60, 100, "Method"), (145, 185, "Score"), (225, 265, "Time"), (305, 345, "Size")]


def _read(band: list[_Line], *, first: list[str] | None = None, rules: list[tuple[float, float, float]] | None = None,
          other: tuple[float, float, float, float] | None = None, uprights: tuple[tuple[float, float, float], ...] = (), **more: object) -> list[list[str]]:
    """The rows of a table at 120pt once the header is looked for: `band` are the lines over it, `first` its first row, `rules`
    (height, left, right), by default at 100, 117 and 180pt, and `other` the box of another table."""
    rows = [first or ["Alpha", "0.81", "12.5", "3.1"], ["Beta", "0.77", "30.1", "2.8"], ["Gamma", "0.93", "8.4", "4.6"]]
    lines = [[_line(120 + 16 * index, low, high, text) for (low, high), text in zip(_SPANS, row, strict=True) if text]
             for index, row in enumerate(rows)]
    table = _Table(top=120, bottom=162, x0=60, x1=340, text="", rows=rows, spans=_SPANS, lines=lines, **more)
    tables = [table]
    if other is not None:
        tables.append(_Table(top=other[0], bottom=other[1], x0=other[2], x1=other[3], text="", rows=[["a"]]))
    page = SimpleNamespace(simple=False, uprights=list(uprights), rules=rules or [(y, 58, 342) for y in (100, 117, 180)], tables=tables, lines=band)
    _join_headers_between_rules(page)
    return table.rows


def _worded(top: float, *words: tuple[float, float, str], **more: object) -> _Line:
    """A line that keeps where its words stand."""
    return _line(top, words[0][0], words[-1][1], " ".join(word for _, _, word in words), words=words, **more)


def _names(top: float = 103, **more: object) -> list[_Line]:
    return [_line(top, x0, x1, text, **more) for x0, x1, text in _NAMES]


class TestWhichLinesAreTheHeader:
    """The conditions one at a time, with the same table each time."""

    _HEADER = ["Method", "Score", "Time", "Size"]

    def test_the_names_between_the_rules_are(self):
        rows = _read(_names())

        assert rows[0] == self._HEADER and len(rows) == 4

    @pytest.mark.parametrize("more", [{"formula": True}, {"merges": ((0, 0, 0, 1),)}])
    def test_not_of_a_formula_or_a_table_with_merged_cells(self, more):
        assert len(_read(_names(), **more)) == 3

    @pytest.mark.parametrize(("ends", "names"), [((90, 342), slice(1, 4)), ((58, 300), slice(0, 3))])
    def test_not_between_rules_shorter_than_the_table(self, ends, names):
        assert len(_read(_names()[names], rules=[(y, *ends) for y in (100, 117, 180)])) == 3

    def test_not_further_up_than_a_header_is_high(self):
        assert len(_read(_names(), rules=[(y, 58, 342) for y in (40, 117, 180)])) == 3

    def test_not_in_a_table_with_a_rule_between_all_its_rows(self):
        assert len(_read(_names(), rules=[(y, 58, 342) for y in (83, 100, 117, 134, 180)])) == 3
        assert len(_read(_names(), rules=[(y, 58, 342) for y in (83, 100, 117, 180)])) == 3

    def test_not_over_a_first_row_of_values_with_a_rule_under_it(self):
        assert _read(_names(), rules=[(y, 58, 342) for y in (100, 134, 180)])[0] == ["Alpha", "0.81", "12.5", "3.1"]

    def test_not_without_a_rule_under_the_header(self):
        assert len(_read(_names(), rules=[(y, 58, 342) for y in (100, 180)], first=["Kind", "a", "b", "c"])) == 3

    def test_not_where_another_table_stands(self):
        assert len(_read(_names(), other=(101, 115, 60, 340))) == 3

    def test_not_with_text_that_runs_past_the_rules(self):
        assert len(_read([*_names()[:3], _line(103, 305, 420, "Size")])) == 3

    @pytest.mark.parametrize("more", [{"code": (1, "Method")}, {"gone": True}])
    def test_not_with_code_or_a_running_line(self, more):
        assert len(_read(_names(**more))) == 3

    def test_not_a_row_of_values(self):
        assert len(_read([_line(103, 60, 100, "Omega"), _line(103, 150, 180, "0.55"), _line(103, 230, 260, "14.2")])) == 3

    def test_not_names_for_one_column_of_four(self):
        assert len(_read([_line(103, 60, 100, "Method")])) == 3

    def test_not_a_long_text(self):
        assert len(_read([*_names()[:3], _line(103, 305, 342, "a long text " * 6)])) == 3

    def test_a_name_in_two_pieces_beside_its_column(self):
        """'Function' / 'ID' over the column of 'ID': one name over no column is no sign of a missing column."""
        rows = _read([_line(103, 105, 135, "Overall"), *_names()[1:], _line(103, 60, 100, "Method")])

        assert rows[0][1:] == self._HEADER[1:]

    def test_names_read_as_one_over_two_levels_stay_together(self):
        """The first row is the lower level: what stands over it names groups, a group of two words too."""
        first = ["Name", "Dev", "Test", "Size"]
        rows = _read([_line(103, 145, 265, "Validation split")], rules=[(y, 58, 342) for y in (100, 134, 180)], first=first)

        assert rows[0] == first or rows[0] == ["Name", "Validation split Dev", "Validation split Test", "Size"]

    def test_only_the_last_line_names_each_column(self):
        rows = _read([_line(96, 145, 265, "Validation split"), *_names(107)], rules=[(y, 58, 342) for y in (94, 118, 180)])

        assert rows[0] == ["Method", "Validation split Score", "Validation split Time", "Size"]

    def test_fewer_words_than_columns_are_written_over_each(self):
        rows = _read([_line(103, 60, 100, "Method"), _line(103, 145, 345, "Results")])

        assert rows[0] == ["Method", "Results", "Results", "Results"]

    @pytest.mark.parametrize(("x1", "over"), [(236, ["Method", "Score", "", "Size"]), (250, ["Method", "Score", "Score", "Size"])])
    def test_a_name_that_only_touches_a_column_is_not_over_it(self, x1, over):
        rows = _read([_names()[0], _line(103, 145, x1, "Score"), _names()[3]])

        assert rows[0] == over

    def test_not_rows_with_one_word_twice_in_a_column(self):
        """Rows of words set apart by a rule: 'up' and 'down', each 'Left'."""
        rows = [[_line(top, 60, 100, name), _line(top, 145, 185, "Left"), _line(top, 225, 265, name * 2)]
                for top, name in ((92, "up"), (104, "down"))]

        assert len(_read([*rows[0], *rows[1]], rules=[(y, 58, 342) for y in (90, 117, 180)])) == 3

    def test_a_name_beside_a_column_a_merged_cell_makes_wide(self, monkeypatch):
        """'Ours (twice) 52.00' over two columns: the first reaches over the second, whose name was written in both."""
        monkeypatch.setitem(globals(), "_SPANS", ((60, 180), (150, 180), (230, 260), (310, 340)))

        assert _read(_names())[0] == self._HEADER

    def test_not_with_a_line_between_the_rule_and_the_first_row(self):
        """A first row of the table that was not found with the others ('L1 | F1') is no part of the header."""
        rows = _read([*_names(93), _line(108, 60, 100, "countries of the north")], rules=[(y, 58, 342) for y in (90, 107, 180)])

        assert len(rows) == 3

    @pytest.mark.parametrize("text", ["Table 3", "Table A", "<표 3> 결과", "[표 3-1] 결과", "Tableau 3", "Panel B. Costs", "Source: OECD",
                                      "자료: 통계청", "表 3 结果"])
    def test_not_with_what_stands_over_a_table(self, text):
        assert len(_read([_line(91, 60, 200, text), *_names(103)], rules=[(y, 58, 342) for y in (90, 117, 180)])) == 3

    @pytest.mark.parametrize("name", ["Table size", "Panel Data", "Notes", "Source"])
    def test_a_name_that_begins_like_a_caption_is_a_name(self, name):
        assert _read([_line(103, 60, 100, name), *_names()[1:]])[0] == [name, *self._HEADER[1:]]

    def test_not_with_a_title_larger_than_the_table(self):
        """'4.2 Costs of the regions' over the names, a rule above it: the title is a heading of the document."""
        title = _line(91, 145, 265, "Costs of the regions")
        title.size = 13
        rules = [(y, 58, 342) for y in (90, 117, 180)]

        assert len(_read([title, *_names(103)], rules=rules)) == 3
        title.size = 10
        assert _read([title, *_names(103)], rules=rules)[0][1] == "Costs of the regions Score"

    def test_names_larger_than_the_table_are_names(self):
        band = _names()
        for line in band:
            line.size = 12

        assert _read(band)[0] == self._HEADER

    def test_not_in_a_box(self):
        """A form with sides; the lines between the columns of a table are no sides."""
        assert len(_read(_names(), uprights=((57, 100, 180), (343, 100, 180)))) == 3
        assert _read(_names(), uprights=((57, 20, 90), (125, 100, 180), (205, 100, 180)))[0] == self._HEADER

    def test_a_first_row_between_two_rules_is_the_header(self):
        """The years over the columns, a rule above and one under them: what stands further up is not of this table."""
        first = ["Item", "0.81", "12.5", "3.1"]

        assert len(_read(_names(), rules=[(y, 58, 342) for y in (100, 117, 134, 180)], first=first)) == 3

    def test_a_first_row_that_alone_holds_no_value_is_the_header(self):
        """A title between two rules, and the names under it without a rule of their own."""
        assert len(_read(_names(), first=["Method", "Mean", "Runs", "Hours"])) == 3

    def test_not_text_read_from_the_right(self):
        assert len(_read([*_names()[:3], _line(103, 305, 345, "\u05d2\u05d5\u05d3\u05dc")])) == 3


class TestWhereTheWordsStand:
    """Names read as one line are told apart by where their words stand, not by how many letters they have."""

    def test_a_word_goes_to_the_column_it_stands_over(self):
        """By its letters 'W' would stand far to the left of the last column."""
        rows = _read([_line(103, 60, 100, "Method"), _worded(103, (145, 185, "Improvements"), (226, 234, "Run"), (236.5, 262, "time"),
                                                             (266, 345, "W"))])

        assert rows[0] == ["Method", "Improvements", "Run time", "W"]

    def test_words_far_apart_are_names_of_their_own(self):
        """Six points between the words of 10pt text; of the two names over one short rule each has its own columns."""
        band = [_worded(91, (150, 180, "Dev"), (300, 330, "Test")), *_names(103)]
        page_rules = [(90, 58, 342), (102, 145, 345), (117, 58, 342), (180, 58, 342)]

        assert _read(band, rules=page_rules)[0] == ["Method", "Dev Score", "Test Time", "Test Size"]

    def test_text_over_columns_without_places_of_its_words_is_not_dealt_out(self):
        assert len(_read([_line(103, 60, 100, "Method"), _line(103, 145, 345, "Accuracy Seconds Memory used")])) == 3

    def test_one_name_over_a_group_is_not_cut(self):
        """The space between the words over two columns is as wide as the others: one name."""
        rows = _read([_line(103, 60, 100, "Method"), _worded(103, (150, 172, "Mean"), (175, 200, "score"), (203, 214, "of"), (217, 240, "runs"),
                                                             (243, 262, "here")), _line(103, 305, 345, "Size")])

        assert rows[0] == ["Method", "Mean score of runs here", "Mean score of runs here", "Size"]

    def test_a_group_of_as_many_words_as_columns_is_one_name(self):
        """'Validation split' over 'Score' and 'Time' names both, whether these are lines of the band or the first row found."""
        group = (150, 195, "Validation"), (198, 262, "split")
        rows = _read([_worded(91, *group), *_names(103)], rules=[(y, 58, 342) for y in (90, 117, 180)])

        assert rows[0] == ["Method", "Validation split Score", "Validation split Time", "Size"]
        rows = _read([_worded(103, *group), _line(103, 60, 100, "The")], rules=[(y, 58, 342) for y in (100, 134, 180)],
                     first=["name", "Dev", "Test", "Size"])
        assert rows[0] == ["The name", "Validation split Dev", "Validation split Test", "Size"]

    def test_text_from_the_first_column_over_others_is_a_sentence(self):
        words = [(60 + 22 * number, 80 + 22 * number, f"w{number}") for number in range(12)]

        assert len(_read([_worded(103, *words)])) == 3

    def test_a_word_divided_at_the_end_of_a_line(self):
        rows = _read([_line(91, 145, 185, "Contami-"), *[_line(103, *name) for name in (_NAMES[0], (145, 185, "nation"), *_NAMES[2:])]],
                     rules=[(y, 58, 342) for y in (90, 117, 180)])

        assert rows[0] == ["Method", "Contami-nation", "Time", "Size"]

    def test_the_places_of_words(self):
        chars = [{"text": text, "x0": x, "x1": x + 5.0} for x, text in ((0, "a"), (5, "b"), (10, " "), (15, "\ufb01"), (20, "2"))]

        assert _word_places(chars, "ab fi^2") == ((0, 10.0, "ab"), (15, 25.0, "fi^2"))
        assert _word_places(chars, "fi2 ab") == ()
        assert _word_places(chars, "ab fi") == ()

    def test_a_word_of_marks_alone_is_said_with_the_word_beside_it(self):
        """A full-width '^' or '_' is a mark of a script to the comparison, and has no place: it is not lost for that."""
        chars = [{"text": text, "x0": x, "x1": x + 5.0} for x, text in ((0, "\uff3e"), (10, "\uff3f"), (20, "a"), (30, "\uff3e"), (40, "b"))]

        assert _word_places(chars, "\uff3e \uff3f a \uff3e b") == ((20, 25.0, "\uff3e \uff3f a \uff3e"), (40, 45.0, "b"))
        assert _word_places(chars[:2], "\uff3e \uff3f") == ()

    def test_only_lines_right_under_a_rule_keep_them(self):
        tops = [100.0, 200.0, 500.0]

        assert [_may_be_a_header(tops, top) for top in (90.0, 110.0, 190.0, 210.0, 510.0)] == [False, True, False, True, False]
        assert not _may_be_a_header([100.0], 110.0)
