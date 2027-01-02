"""Tables drawn with horizontal rules only (`_pdf_banded_tables.py`)."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_banded_tables import _with_names_between_their_lines
from opendockit.extractors._pdf_continued_tables import _starts_with_own_header
from opendockit.extractors._pdf_model import _Line, _Table


_PLAIN = ConvertOptions(page_markers=False)
_BODY = ["The samples were prepared as described in the previous section of this report.",
         "Each of them was measured three times on the same day by the same person.",
         "The mean of the three measurements is given in the table for every sample."]


def _pdf(rules: list[float], rows: list[tuple[float, list[tuple[float, str]]]], *, left: float = 72, right: float = 320,
         caption: str | None = None, body: bool = True) -> bytes:
    """A page with horizontal rules at the heights `rules` (from the top) and `rows` of (height, [(x, text), …])."""
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=(595, 842))
    pdf.setFont("Helvetica", 10)
    if body:
        for index, line in enumerate(_BODY):
            pdf.drawString(72, 780 - 14 * index, line)
    if caption:
        pdf.drawString(left, 842 - (rules[0] - 16), caption)
    pdf.setLineWidth(0.5)
    for top in rules:
        pdf.line(left, 842 - top, right, 842 - top)
    for top, cells in rows:
        for x, text in cells:
            pdf.drawString(x, 842 - top, text)
    if body:
        for index, line in enumerate(_BODY):
            pdf.drawString(72, 842 - (rules[-1] + 60 + 14 * index), line)
    pdf.save()
    return buffer.getvalue()


def _rows(texts: list[list[str]], top: float, xs: tuple[float, ...] = (76, 180, 260)) -> list[tuple[float, list[tuple[float, str]]]]:
    return [(top + 16 * index, [(x, text) for x, text in zip(xs, row, strict=False) if text]) for index, row in enumerate(texts)]


class TestRuleBandTables:
    def test_three_rules_make_a_table_with_the_first_band_as_its_header(self):
        rows = _rows([["Sample", "Mass", "Loss"]], 214) + _rows([["kaolinite", "10", "2"], ["illite", "30", "5"], ["humus", "200", "9"]], 236)

        text = convert(_pdf([200, 222, 280], rows), "a.pdf", _PLAIN).text

        assert "| Sample | Mass | Loss |\n| --- | --- | --- |\n| kaolinite | 10 | 2 |\n| illite | 30 | 5 |\n| humus | 200 | 9 |" in text
        assert text.count("kaolinite") == 1 and "previous section" in text and "for every sample." in text

    def test_a_cell_left_empty_keeps_its_column(self):
        rows = _rows([["Added cation", "Settling rate"]], 214, (76, 200)) + _rows([["K+"], ["Na+"], ["Ca2+"]], 236, (76, 200))

        text = convert(_pdf([200, 222, 280], rows), "a.pdf", _PLAIN).text

        assert "| Added cation | Settling rate |\n| --- | --- |\n| K+ | |\n| Na+ | |\n| Ca2+ | |" in text

    def test_two_rules_make_a_table_only_under_a_caption(self):
        rows = _rows([["Sample", "Mass"], ["kaolinite", "10"], ["illite", "30"], ["humus", "200"]], 214, (76, 220))

        with_caption = convert(_pdf([200, 270], rows, caption="Table 13.4. Typical values."), "a.pdf", _PLAIN).text
        without = convert(_pdf([200, 270], rows, caption="Typical values of the samples."), "a.pdf", _PLAIN).text

        assert "| Sample | Mass |\n| --- | --- |\n| kaolinite | 10 |" in with_caption
        assert "| --- |" not in without and "kaolinite" in without

    def test_a_paragraph_between_rules_stays_a_paragraph(self):
        lines = [(214 + 14 * index, [(76, line[:52])]) for index, line in enumerate(["Abstract", *_BODY, *_BODY])]

        text = convert(_pdf([200, 222, 320], lines, body=False), "a.pdf", _PLAIN).text

        assert "|" not in text and "Abstract" in text

    def test_a_list_of_contents_between_rules_is_not_a_table(self):
        rows = _rows([["Contents", "4"]], 214, (76, 300)) + _rows([["Legal Framework", "6"], ["Administration", "11"], ["Media Freedom", "25"]], 236, (76, 300))

        text = convert(_pdf([200, 222, 280], rows), "a.pdf", _PLAIN).text

        assert "| --- |" not in text and "Media Freedom" in text

    def test_the_value_labels_of_a_chart_between_its_grid_lines_are_not_a_table(self):
        rows = [(214, [(80, "81"), (110, "76")]), (236, [(170, "56")]), (258, [(230, "47")]), (280, [(140, "21")]), (302, [(200, "9")])]

        text = convert(_pdf([200, 222, 244, 266, 288, 310], rows), "a.pdf", _PLAIN).text

        assert "| --- |" not in text and "81" in text and "47" in text

    def test_rules_as_wide_as_the_page_frame_are_not_a_table(self):
        rows = _rows([["Report", "2024"]], 60, (76, 400)) + _rows([["Alpha", "one"], ["Beta", "two"]], 400, (76, 400))

        text = convert(_pdf([70, 790], rows, left=60, right=540, caption="Table 1. Frame.", body=False), "a.pdf", _PLAIN).text

        assert "| --- |" not in text

    def test_one_column_between_rules_stays_lines(self):
        rows = _rows([["Filtered Task Name"]], 214, (76,)) + _rows([["task228_arc_easy"], ["hellaswag:1.1.0"], ["cot_gsm8k"]], 236, (76,))

        text = convert(_pdf([200, 222, 280], rows, caption="Table 8: Task names."), "a.pdf", _PLAIN).text

        assert "| --- |" not in text and text.count("hellaswag:1.1.0") == 1

    def test_boxes_of_one_width_under_each_other_are_not_a_table(self):
        """The box around the masthead of a press release and the box under it: three rules of one width, with sides."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        pdf.setLineWidth(0.4)
        for top, bottom in ((75, 110), (170, 300)):
            for x in (60, 536):
                pdf.line(x, 842 - top, x, 842 - bottom)
            pdf.line(60, 842 - top, 536, 842 - top)
        pdf.line(60, 842 - 110, 536, 842 - 110)
        pdf.setFont("Helvetica", 12)
        pdf.drawString(260, 842 - 98, "Press release")
        pdf.drawString(80, 842 - 130, "Release time")
        pdf.drawString(300, 842 - 130, "Friday 11:00")
        pdf.setFont("Helvetica-Bold", 22)
        pdf.drawString(80, 842 - 205, "Smart farming goes abroad")
        pdf.setFont("Helvetica", 12)
        for index in range(6):
            pdf.drawString(80, 842 - 340 - 16 * index, f"Body line {index} of the release, long enough to be a sentence of its text.")
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf", _PLAIN).text

        assert "| --- |" not in text and "# Smart farming goes abroad" in text


class TestTableInParts:
    """Groups of rows set apart by a rule or some space inside one table came out as tables of their own."""

    HEADER = [["Model", "Clean", "Noisy", "Mean"]]
    FIRST = [["alpha", "10.1", "20.1", "15.1"], ["beta", "10.2", "20.2", "15.2"], ["gamma", "10.3", "20.3", "15.3"]]
    SECOND = [["delta", "11.1", "21.1", "16.1"], ["epsilon", "11.2", "21.2", "16.2"], ["zeta", "11.3", "21.3", "16.3"]]
    XS = (76, 160, 220, 280)
    SHIFTED = (76, 166, 226, 286)  # the values of the second group line up with none of the first: the search ends there
    WHOLE = ("| Model | Clean | Noisy | Mean |\n| --- | --- | --- | --- |\n| alpha | 10.1 | 20.1 | 15.1 |\n| beta | 10.2 | 20.2 | 15.2 |\n"
             "| gamma | 10.3 | 20.3 | 15.3 |\n| delta | 11.1 | 21.1 | 16.1 |\n| epsilon | 11.2 | 21.2 | 16.2 |\n| zeta | 11.3 | 21.3 | 16.3 |")

    @staticmethod
    def _parts(monkeypatch) -> list[int]:
        """How many tables each page had before its parts were joined: a test in which the search found one tests nothing."""
        from opendockit.extractors import pdf

        seen, join = [], pdf._join_parts_between_rules

        def counted(page):
            seen.append(len(page.tables))
            join(page)

        monkeypatch.setattr(pdf, "_join_parts_between_rules", counted)
        monkeypatch.setattr(pdf, "_named_tables", lambda page, named: [])  # which reads what stands between the rules as one
        return seen

    def _page(self, *, second: list[list[str]] | None = None, start: float = 286, rules: tuple[float, ...] = (200, 222, 274, 328),
              xs: tuple[float, ...] = SHIFTED, first_xs: tuple[float, ...] = XS, extra: tuple = (), shade: tuple[float, float] | None = None,
              upright: tuple[float, float, float] | None = None) -> bytes:
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        for index, line in enumerate(_BODY):
            pdf.setFont("Helvetica", 10)
            pdf.drawString(72, 780 - 14 * index, line)
        if shade:  # each cell of the shaded rows is filled, as LaTeX's colortbl does
            edges = (72, 150, 210, 270, 320)
            for row in range(3):
                for x0, x1 in zip(edges, edges[1:], strict=False):
                    pdf.setFillGray(0.9)
                    pdf.rect(x0, 842 - (shade[0] + 16 * (row + 1)), x1 - x0, 16, stroke=0, fill=1)
            pdf.setFillGray(0)
        pdf.setLineWidth(0.5)
        for top in rules:
            pdf.line(72, 842 - top, 320, 842 - top)
        if upright:
            pdf.line(upright[0], 842 - upright[1], upright[0], 842 - upright[2])
        rows = _rows(self.HEADER, 214, first_xs) + _rows(self.FIRST, 236, first_xs) + _rows(second or self.SECOND, start, xs)
        pdf.setFont("Helvetica", 10)
        for top, cells in [*rows, *extra]:
            for x, text in cells:
                pdf.drawString(x, 842 - top, text)
        pdf.save()
        return buffer.getvalue()

    def test_groups_of_rows_with_one_rule_between_them_are_one_table(self, monkeypatch):
        parts = self._parts(monkeypatch)
        text = convert(self._page(), "a.pdf", _PLAIN).text
        assert parts == [2] and self.WHOLE in text and text.count("\n| --- |") == 1

    def test_groups_set_apart_by_space_between_the_same_two_rules_are_one_table(self, monkeypatch):
        parts = self._parts(monkeypatch)
        assert self.WHOLE in convert(self._page(rules=(200, 222, 328)), "a.pdf", _PLAIN).text and parts == [2]

    def test_three_groups_are_one_table(self, monkeypatch):
        parts = self._parts(monkeypatch)
        third = tuple(_rows([["eta", "12.1", "22.1", "17.1"], ["theta", "12.2", "22.2", "17.2"], ["iota", "12.3", "22.3", "17.3"]], 336, self.XS))
        text = convert(self._page(rules=(200, 222, 274, 324, 378), extra=third), "a.pdf", _PLAIN).text
        assert parts == [3] and f"{self.WHOLE}\n| eta | 12.1 | 22.1 | 17.1 |" in text

    def test_shaded_rows_at_the_end_belong_to_the_table(self, monkeypatch):
        parts = self._parts(monkeypatch)
        text = convert(self._page(shade=(280, 328), start=290, rules=(200, 222, 275, 330), xs=self.XS), "a.pdf", _PLAIN).text
        assert parts == [2] and self.WHOLE in text

    def test_two_tables_with_rules_of_their_own_stay_two(self, monkeypatch):
        parts = self._parts(monkeypatch)
        text = convert(self._page(rules=(200, 222, 272, 277, 328)), "a.pdf", _PLAIN).text
        assert parts == [2] and "| delta | 11.1 | 21.1 | 16.1 |\n| --- |" in text

    def test_parts_without_a_rule_above_or_below_stay_apart(self, monkeypatch):
        parts = self._parts(monkeypatch)
        for rules in ((200, 222, 274), (274, 328), (222.0,)):
            assert "| delta | 11.1 | 21.1 | 16.1 |\n| --- |" in convert(self._page(rules=rules), "a.pdf", _PLAIN).text, rules
        assert parts == [2, 2, 2]

    def test_a_table_further_below_or_after_a_line_of_text_stays_its_own(self, monkeypatch):
        parts = self._parts(monkeypatch)
        far = self._page(start=292, rules=(200, 222, 277, 334))
        titled = self._page(start=290, rules=(200, 222, 332), extra=((279, [(76, "Results of the second run of all the samples")]),))
        assert "| delta | 11.1 | 21.1 | 16.1 |\n| --- |" in convert(far, "a.pdf", _PLAIN).text
        text = convert(titled, "a.pdf", _PLAIN).text
        assert "| gamma | 10.3 | 20.3 | 15.3 |\n| delta" not in text and "Results of the second run" in text and parts[0] == 2

    def test_a_header_written_again_begins_a_table(self, monkeypatch):
        parts = self._parts(monkeypatch)
        text = convert(self._page(second=[*self.HEADER, *self.SECOND], rules=(200, 222, 274, 344)), "a.pdf", _PLAIN).text
        assert parts == [2] and text.count("| Model | Clean | Noisy | Mean |\n| --- |") == 2

    def test_a_part_with_a_header_of_its_own_stays_a_table(self, monkeypatch):
        parts = self._parts(monkeypatch)
        years = [["Product", "Clean", "Noisy", "Mean"], *self.SECOND]
        names = [["Panel", "Low", "Middle", "High"], *self.SECOND]
        for second in (years, names):
            text = convert(self._page(second=second, rules=(200, 222, 274, 344)), "a.pdf", _PLAIN).text
            assert " | ".join(second[0]) + " |\n| --- |" in text, second[0]
        assert parts == [2, 2]

    def test_the_day_beside_each_group_of_a_schedule_keeps_its_place(self, monkeypatch):
        parts = self._parts(monkeypatch)
        dated = self._page(rules=(200, 222, 328), xs=(166, 246, 306, 366), first_xs=(160, 240, 300, 360),
                           extra=((278, [(76, "26 May")]),))
        text = convert(dated, "a.pdf", _PLAIN).text
        assert parts == [2] and text.index("gamma") < text.index("26 May") < text.index("delta")

    def test_other_columns_or_a_vertical_line_keep_two_tables(self, monkeypatch):
        parts = self._parts(monkeypatch)
        more = [[*row, "9.5"] for row in self.SECOND]
        text = convert(self._page(second=more, xs=(76, 130, 190, 240, 290)), "a.pdf", _PLAIN).text
        assert "| delta | 11.1 | 21.1 | 16.1 | 9.5 |\n| --- |" in text
        text = convert(self._page(upright=(320, 200, 328)), "a.pdf", _PLAIN).text
        assert "| delta | 11.1 | 21.1 | 16.1 |\n| --- |" in text and parts == [2, 2]

    def test_boxes_of_a_form_under_one_another_stay_tables_of_their_own(self):
        """The courses of a list, the months of a calendar: grids with the same columns, one rule between them."""
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        for box, names in enumerate((["Course", "Algebra"], ["Course", "Geometry"])):
            pdf.grid([72, 180, 320], [742 - 48 * box - 16 * line - 4 * box for line in range(4)])
            for row, cells in enumerate([names, ["Hours", str(30 + box)], ["Room", f"B{box}"]]):
                for x, cell in zip((76, 184), cells, strict=True):
                    pdf.drawString(x, 731 - 52 * box - 16 * row, cell)
        pdf.save()
        assert convert(buffer.getvalue(), "a.pdf", _PLAIN).text.count("| Course |") == 2

    @staticmethod
    def _joined(change=None, of=None, **page_fields) -> int:
        """The tables left of two parts that are one, after `change` was made to them."""
        from opendockit.extractors._pdf_banded_tables import _join_parts_between_rules
        from opendockit.extractors._pdf_model import _Line, _Page, _Table

        def part(top: float, names: str) -> _Table:
            lines = [[_Line(top + 12 * row, top + 12 * row + 10, x, x + 40, text, 10) for x, text in ((80, name), (180, f"1{name}"), (280, "2"))]
                     for row, name in enumerate(names)]
            return _Table(top=top, text="", bottom=top + 34, x0=80, x1=320, rows=[[line.text for line in row] for row in lines],
                          spans=((80, 120), (180, 220), (280, 320)), lines=lines)

        upper, lower = part(110, "abc"), part(150, "def")
        page = _Page(number=1, width=600, height=800, lines=[], tables=[upper, lower], has_images=False, view=(0, 0, 600, 800))
        page.rules = [(100, 75, 325), (147, 75, 325), (190, 75, 325)]
        for name, value in page_fields.items():
            setattr(page, name, value)
        if change is not None:
            change(upper, lower)
        _join_parts_between_rules(page, of and {id(table) for name, table in (("upper", upper), ("lower", lower)) if name in of})
        if len(page.tables) == 1:
            assert [row[0] for row in upper.rows] == list("abcdef") and upper.text.count("\n") == 6 and upper.bottom == 184
            assert len(upper.lines) in (0, 6) and not upper.cells
        return len(page.tables)

    def test_what_makes_two_parts_one_table(self):
        from opendockit.extractors._pdf_model import _Line

        def ruled(table) -> None:
            table.lines, table.cells = [], ((80, 150, 120, 160),)

        assert self._joined() == 1
        assert self._joined(lambda upper, lower: ruled(lower)) == 1 and self._joined(lambda upper, lower: ruled(upper)) == 1
        assert self._joined(lambda upper, lower: (ruled(upper), ruled(lower))) == 2
        assert self._joined(lambda upper, lower: setattr(lower, "spans", ((80, 120), (130, 170), (180, 220)))) == 2
        assert self._joined(lambda upper, lower: setattr(lower, "formula", True)) == 2
        assert self._joined(lambda upper, lower: setattr(upper, "merges", ((0, 0, 1, 2),))) == 2
        # the names of groups over the columns of a table without a grid stay over them when rows follow
        assert self._joined(lambda upper, lower: (setattr(upper, "merges", ((0, 1, 1, 2),)),
                                                  setattr(upper, "unmerged_header", (("", "g x", "g y"), ("", "g", ""), ("", "x", "y"))))) == 1
        assert self._joined(lines=[_Line(144, 150, 80, 120, "between", 6)]) == 2
        assert self._joined(lines=[_Line(144, 150, 400, 440, "beside", 6)]) == 1
        assert self._joined(lambda upper, lower: lower.rows[0].__setitem__(slice(1, 3), upper.rows[0][1:])) == 2   # '2024 | 2023' again
        assert self._joined(lambda upper, lower: setattr(lower, "cell_lines", {0: ()})) == 2   # a picture in a cell
        assert self._joined(lines=[_Line(140, 150, 60, 74, "25 May", 10)], rules=[(100, 50, 325), (190, 50, 325)]) == 2
        assert self._joined(rules=[(100, 50, 400), (145, 75, 325), (148, 75, 325), (190, 50, 400)]) == 2   # rules of their own
        assert self._joined(rules=[(100, 75, 325), (145, 180, 220), (148, 75, 325), (190, 75, 325)]) == 1   # a value underlined
        assert self._joined(rules=[(100, 75, 200), (147, 75, 200), (190, 75, 200)]) == 2   # rules of a narrower table
        assert self._joined(rules=[(60, 75, 325), (147, 75, 325), (790, 75, 325)]) == 2   # those of the page itself

    def test_only_the_parts_of_the_tables_asked_for(self):
        """After the tables a document names were read (`pdf._find_tables_around_named_ones`), no other parts are joined."""
        assert self._joined(of=("upper",)) == 1 and self._joined(of=("lower",)) == 1
        assert self._joined(of=("neither",)) == 2

    def test_a_thousand_parts_take_no_long_time(self):
        """The text of the table is written once, not at every part."""
        from opendockit.extractors import _pdf_banded_tables as banded
        from opendockit.extractors._pdf_model import _Line, _Page, _Table

        tables = [_Table(top=10 + 0.5 * index, text="", bottom=10.4 + 0.5 * index, x0=80, x1=220, rows=[[str(index), str(index)]],
                         spans=((80, 120), (180, 220)), lines=[[_Line(10 + 0.5 * index, 10.4 + 0.5 * index, 80, 120, str(index), 1)]])
                  for index in range(1000)]
        page = _Page(number=1, width=600, height=800, lines=[], tables=tables, has_images=False, view=(0, 0, 600, 800))
        page.rules = [(5, 75, 325), (560, 75, 325)]
        written = []
        real = banded.render_table
        banded.render_table = lambda rows: written.append(len(rows)) or real(rows)
        try:
            banded._join_parts_between_rules(page)
        finally:
            banded.render_table = real
        assert written == [1000] and len(page.tables) == 1


class TestNamesBetweenTheLinesOfTheirValues:
    """A table of regressions: each name at the middle of its coefficients and of the errors in brackets under them. The first
    line of values, without a name, was more of the row above: every name had the coefficients of the next one."""

    _XS = (76, 180, 260)

    def _row(self, top: float, name: str, *lines: tuple[str, str], apart: float = 10, off: float = 0) -> list[tuple[float, list[tuple[float, str]]]]:
        values = [(top + apart * index, [(x, text) for x, text in zip(self._XS[1:], line, strict=True) if text]) for index, line in enumerate(lines)]
        return [*values, (top + apart / 2 + off, [(self._XS[0], name)])]

    def _text(self, *rows: list) -> str:
        header = [(214, [(180, "Model 1"), (260, "Model 2")])]
        return convert(_pdf([200, 222, 320], header + [line for row in rows for line in row], caption="Table 1. Regressions"), "a.pdf", _PLAIN).text

    def test_each_name_has_its_own_values(self):
        text = self._text(self._row(236, "income", ("0.81", "0.35"), ("(0.62)", "(0.20)")), self._row(264, "age", ("0.10", "0.01"), ("(0.13)", "(0.03)")),
                          self._row(292, "health", ("0.17", "0.18"), ("(0.36)", "(0.12)")))

        assert ("| income | 0.81<br>(0.62) | 0.35<br>(0.20) |\n| age | 0.10<br>(0.13) | 0.01<br>(0.03) |\n"
                "| health | 0.17<br>(0.36) | 0.18<br>(0.12) |") in text

    def test_a_variable_of_one_model_alone(self):
        text = self._text(self._row(236, "income", ("0.81", "0.35"), ("(0.62)", "(0.20)")), self._row(264, "income * age", ("", "0.01"), ("", "(0.03)")),
                          self._row(292, "health", ("0.17", "0.18"), ("(0.36)", "(0.12)")))

        assert "| income * age | | 0.01<br>(0.03) |\n| health | 0.17<br>(0.36) |" in text

    def test_a_name_on_a_line_of_its_own_is_not_asked(self):
        """Lines a full height apart may be rows of their own, whatever stands at their middle."""
        text = self._text(self._row(236, "income", ("0.81", "0.35"), ("(0.62)", "(0.20)"), apart=26), self._row(290, "age", ("0.10", "0.01"), ("(0.13)", "(0.03)"), apart=26))

        assert "0.81<br>(0.62)" not in text and "0.10<br>(0.13)" not in text

    @pytest.mark.parametrize("down, joined", [(6.0, True), (1.0, False)])
    def test_the_errors_of_the_row_above_stay_with_it(self, down, joined):
        """A line of values as near to the row above as to the line under the name may be the errors of that row."""
        def line(top: float, *texts: tuple[float, str]) -> list[_Line]:
            return [_Line(top=top, bottom=top + 9, x0=x, x1=x + 30, text=text, size=10) for x, text in texts]

        band = [line(100, (76, "income"), (180, "0.81")), line(109 + down, (180, "(0.62)")), line(114 + down, (76, "Controls")), line(119 + down, (180, "Yes"))]
        rows = [["income", "0.81"], ["", "(0.62)"], ["Controls", ""], ["", "Yes"]]

        assert (_with_names_between_their_lines(band, rows) == [["income", "0.81"], ["Controls", "(0.62)<br>Yes"]]) is joined

    def test_a_name_off_the_middle_is_not_asked(self):
        text = self._text(self._row(236, "income", ("0.81", "0.35"), ("(0.62)", "(0.20)"), off=3), self._row(264, "age", ("0.10", "0.01"), ("(0.13)", "(0.03)"), off=3))

        assert "0.81<br>(0.62)" not in text


class TestModelsOfTheNextPage:
    """A table of regressions goes on over the page with other models. Its values have stars and errors under them, so its first
    row was not seen to be a header, and the names of the page before were written over it."""

    def _pages(self, names: list[tuple[str, str]], corners: tuple[str, str] = ("", "")) -> list[str]:
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(595, 842))
        for (first, second), corner in zip(names, corners, strict=True):
            pdf.setFont("Helvetica", 10)
            for top in (60, 82, 200):
                pdf.line(72, 842 - top, 320, 842 - top)
            pdf.drawString(76, 842 - 74, corner)
            pdf.drawString(180, 842 - 74, first)
            pdf.drawString(260, 842 - 74, second)
            for index, name in enumerate(["income", "age", "health", "urban"]):
                top = 96 + 28 * index
                pdf.drawString(76, 842 - top - 5, name)
                for x in (180, 260):
                    pdf.drawString(x, 842 - top, f"0.{index + 1}{x % 7}2***")
                    pdf.drawString(x, 842 - top - 10, f"(0.0{index + 1})")
            pdf.showPage()
        pdf.save()
        return [section.text for section in convert(buffer.getvalue(), "a.pdf", _PLAIN).sections]

    def test_other_models_keep_their_own_names(self):
        first, second = self._pages([("Model A", "Model B"), ("Model C", "Model D")])

        assert first.startswith("| | Model A | Model B |\n| --- |") and second.startswith("| | Model C | Model D |\n| --- |")
        assert "Model A" not in second and "| income | 0.152***<br>(0.01) |" in second

    def test_a_row_with_a_name_goes_on_in_the_table(self):
        """Which of the two it is cannot be told where the first cell has text, so the names of the page before are written, as they were."""
        _, second = self._pages([("Model A", "Model B"), ("Yes", "No")], corners=("Variable", "Region"))

        assert second.startswith("| Variable | Model A | Model B |\n| --- |") and "| Region | Yes | No |" in second

    @pytest.mark.parametrize("rows, own", [
        ([["", "(5) OLS", "(6) OLS"], ["income", "0.41***<br>(0.04)", "0.51<br>(0.05)"]], True),
        ([["", "Model C", "Model D"], ["income", "0.41<br>(0.04)", "n.s."]], True),
        ([["", "0.40***<br>(0.04)", "0.50"], ["income", "0.41***<br>(0.04)", "0.51<br>(0.05)"]], False),
        ([["married", "0.40***<br>(0.04)", "0.50**"], ["child", "0.41***<br>(0.04)", "0.51**"]], False),
        ([["Region effects", "Yes", "No"], ["child", "0.41***<br>(0.04)", "0.51**"]], False),
        ([["", "design", "review"], ["Kim", "9<br>days", "3<br>days"]], False),
        ([["", "North", "South"], ["women", "420<br>(44%)", "310<br>(41%)"]], False)])
    def test_what_is_a_header_of_its_own(self, rows, own):
        spans = ((72.0, 150.0), (180.0, 220.0), (260.0, 300.0))
        last, first = (_Table(top=0.0, text="", bottom=1.0, x0=72.0, x1=300.0, rows=grid, spans=spans) for grid in ([["", "Model A", "Model B"]], rows))

        assert _starts_with_own_header(last, first) is own
