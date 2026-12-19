"""Struck-through cells and runs of XLSX and XLS: marked `~~text~~` when the sheet is written, and seen without the marks by
everything that decides its layout."""

from datetime import date
from io import BytesIO
import itertools
import re
import struct

import openpyxl
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font
import pytest

from opendockit import convert
from opendockit.extractors import spreadsheet
from opendockit.models import ConvertOptions
from tests import builder
from tests.test_spreadsheet_quick_rows import _STRINGS_TYPE


_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_STRUCK = InlineFont(strike=True)


def _saved(workbook: openpyxl.Workbook) -> bytes:
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _xlsx(rows: list[list[object]], struck: str = "") -> bytes:
    """A sheet of `rows` whose cells named in `struck` ("A2 B2") have a struck font."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    for row in rows:
        sheet.append(row)
    for address in struck.split():
        sheet[address].font = Font(strike=True)
    return _saved(workbook)


def _text(data: bytes, name: str = "a.xlsx", **options: object) -> str:
    return convert(data, name, options=ConvertOptions(**options)).text


class TestXlsx:
    def test_a_struck_row_is_marked_cell_by_cell(self):
        rows = [["No", "機能", "件数", "日付"], [1, "PDF出力", 1200, date(2026, 1, 5)], [2, "CSV出力", 30, date(2026, 1, 6)]]
        text = _text(_xlsx(rows, "A2 B2 C2 D2"))
        assert "| ~~1~~ | ~~PDF出力~~ | ~~1200~~ | ~~2026-01-05~~ |" in text
        assert "| 2 | CSV出力 | 30 | 2026-01-06 |" in text

    def test_a_struck_run_is_marked_inside_the_cell(self):
        value = CellRichText("最大", TextBlock(_STRUCK, "100件"), TextBlock(InlineFont(color="FF0000"), "500件"))
        assert "| 最大~~100件~~500件 | 1 |" in _text(_xlsx([["上限", "n"], [value, 1]]))

    def test_neighbouring_struck_runs_are_one(self):
        value = CellRichText(TextBlock(_STRUCK, "가"), TextBlock(InlineFont(strike=True, b=True), " 나 "), "다")
        assert "| ~~가 나~~ 다 | 1 |" in _text(_xlsx([["a", "n"], [value, 1]]))

    def test_a_run_without_a_font_has_the_font_of_the_cell(self):
        """Excel keeps no font for a run that looks as the cell does, and a run with a font of its own is not struck by the cell."""
        value = CellRichText("旧仕様", TextBlock(InlineFont(b=True), "新仕様"))
        rows = [["a", "n"], [value, 1]]
        assert "| ~~旧仕様~~新仕様 | 1 |" in _text(_xlsx(rows, "A2"))
        assert "| 旧仕様新仕様 | 1 |" in _text(_xlsx(rows))

    def test_a_struck_superscript_keeps_its_script(self):
        raised = InlineFont(strike=True, vertAlign="superscript")
        value = CellRichText(TextBlock(_STRUCK, "10 m"), TextBlock(raised, "2"), " 20 m", TextBlock(InlineFont(vertAlign="superscript"), "2"))
        assert "| ~~10 m^2~~ 20 m^2 | 1 |" in _text(_xlsx([["a", "n"], [value, 1]]))

    def test_number_and_text_formats_stay_inside_the_marks(self):
        workbook = openpyxl.load_workbook(BytesIO(_xlsx([["a", "n"], ["홍길동", 1234567]], "A2 B2")))
        workbook.active["A2"].number_format, workbook.active["B2"].number_format = '@" 님"', '#,##0"원"'
        assert "| ~~홍길동 님~~ | ~~1,234,567원~~ |" in _text(_saved(workbook))

    def test_each_line_of_a_cell_is_marked(self):
        assert "| ~~1차~~<br>~~2차~~ | 1 |" in _text(_xlsx([["a", "n"], ["1차\n2차", 1]], "A2"))

    @pytest.mark.parametrize("value", ["  ", "\u200b", "\ue000", "\xa0"])
    def test_a_struck_cell_that_shows_nothing_leaves_no_marks(self, value):
        assert "~" not in _text(_xlsx([["a", "b", "n"], [value, "x", 1]], "A2"))

    def test_a_vertically_merged_struck_cell_is_marked_on_every_row(self):
        workbook = openpyxl.load_workbook(BytesIO(_xlsx([["a", "n"], ["가", 1], [None, 2]], "A2")))
        workbook.active.merge_cells("A2:A3")
        assert "| ~~가~~ | 1 |\n| ~~가~~ | 2 |" in _text(_saved(workbook))

    def test_the_level_mark_stays_outside(self):
        workbook = openpyxl.load_workbook(BytesIO(_xlsx([["계정", "금액"], ["매출원가", 10], ["재료비", 5]], "A1 A3")))
        workbook.active["A1"].alignment = workbook.active["A3"].alignment = Alignment(indent=1)
        text = _text(_saved(workbook))
        assert "| ~~계정~~ | 금액 |" in text
        assert "| └ ~~재료비~~ | 5 |" in text

    def test_a_note_under_the_table_is_marked(self):
        assert _text(_xlsx([["a", "n"], ["x", 1], [], ["※ 폐지된 항목"]], "A4")).endswith("~~※ 폐지된 항목~~")

    def test_tildes_typed_in_a_cell_are_as_before(self):
        rows = [["a", "n"], ["~~x~~", 1], ["y", 2]]
        assert _text(_xlsx(rows)) == _text(_xlsx(rows, "B3")).replace("~~2~~", "2")

    def test_control_characters_in_a_cell_are_no_marks(self):
        """The temporary marks of the runs are control characters, which a cell may hold as `_x0005_`."""
        plain = CellRichText("가_x0005_나_x0006_", TextBlock(InlineFont(b=True), "다"))
        assert "~" not in _text(_xlsx([["a", "n"], ["가_x0005_나_x0006_다", 1], [plain, 2]]))
        struck = CellRichText("가_x0005_나_x0006_", TextBlock(_STRUCK, "다"))
        assert "| 가나~~다~~ | 1 |" in _text(_xlsx([["a", "n"], [struck, 1]]))

    @pytest.mark.parametrize(("value", "shown"), [("~3/5", r"~~\~3/5~~"), ("10~", r"~~10\~~~"), ("3~5", "~~3~5~~")])
    def test_a_tilde_at_the_edge_is_escaped(self, value, shown):
        assert f"| {shown} | 1 |" in _text(_xlsx([["a", "n"], [value, 1]], "A2"))

    def test_a_level_mark_typed_in_a_struck_header_goes_without_breaking_the_marks(self):
        rows = [["└ 구분", "값"], ["x", 1]]
        assert "| ~~구분~~ | 값 |" in _text(_xlsx(rows, "A1"))
        rows[0][0] = CellRichText(TextBlock(_STRUCK, "└"), TextBlock(InlineFont(b=True), " 구분"))
        assert "| 구분 | 값 |" in _text(_xlsx(rows))

    def test_a_streamed_sheet_is_marked_too(self, monkeypatch):
        """Cells by their font, and the runs of shared strings, which is where Excel keeps the text of every cell."""
        monkeypatch.setattr(spreadsheet, "_FULL_LOAD_MAX_SHEET_BYTES", 0)
        strings = (f'<sst xmlns="{_MAIN}" count="1" uniqueCount="1"><si><r><t>旧</t></r><r><rPr><strike/></rPr><t>100</t></r>'
                   "<r><rPr><b/></rPr><t>500</t></r></si></sst>")
        for struck, shown in (("A3", "| 旧~~100~~500 | 1 |\n| ~~x~~ | 2 |"), ("A2 B2", "| ~~旧100~~500 | ~~1~~ |\n| x | 2 |")):
            data = builder.zip_with(_xlsx([["a", "n"], [7, 1], ["x", 2]], struck), edit={
                "xl/worksheets/sheet1.xml": lambda xml: re.sub(r'<c r="A2"( s="\d+")?[^>]*><v>7</v>', r'<c r="A2"\1 t="s"><v>0</v>', xml),
                "[Content_Types].xml": lambda xml: xml if "sharedStrings" in xml else xml.replace("</Types>", _STRINGS_TYPE)})
            data = builder.zip_with(data, add={"xl/sharedStrings.xml": strings})
            assert shown in _text(data)

    def test_runs_that_are_not_known_are_not_marked(self, monkeypatch):
        """The runs of an inline string are lost in a streamed sheet. A struck cell whose valid run would be marked too is left."""
        rows = [["a", "n"], [CellRichText("旧", TextBlock(InlineFont(b=True), "新")), 1]]
        assert "| ~~旧~~新 | ~~1~~ |" in _text(_xlsx(rows, "A2 B2"))
        monkeypatch.setattr(spreadsheet, "_FULL_LOAD_MAX_SHEET_BYTES", 0)
        assert "| 旧新 | ~~1~~ |" in _text(_xlsx(rows, "A2 B2"))


_SHEETS = {
    "header, summary at its right": [["본부", "팀", "인원", "총원", 26], ["A", "a", 3], ["B", "b", 23]],
    "titles and a unit note": [["2024년 매출", None, None, "(단위: 원)"], ["구분", "1월", "2월", "3월"], ["가", 1, 2, 3], ["나", 4, 5, 6]],
    "title over two columns": [["인원 현황"], ["부서", "인원"], ["가", 10], ["나", 20]],
    "two tables and notes": [["1. 매출"], ["사업부", "1월", "2월"], ["A", 1, 2], [], ["2. 인원"], ["부서", "정원", "현원"], ["B", 3, 4],
                             [], ["※ 비고"]],
    "the same header again": [["a", "n"], ["x", 1], [], ["a", "n"], ["y", 2]],
    "side by side": [["지점", "매출", None, "담당", "전화"], ["서울", 10, None, "김대리", 1234], ["부산", 20, None, "이대리", 5678]],
    "one column": [["가"], ["나"], ["다"]],
}


class TestLayoutIsThatOfTheBareText:
    @pytest.mark.parametrize("name", _SHEETS)
    def test_whatever_is_struck_the_sheet_is_laid_out_the_same(self, name):
        """With every cell struck, every one alone and every two together, taking the marks away gives the sheet with none."""
        rows = _SHEETS[name]
        plain = _text(_xlsx(rows))
        cells = [f"{'ABCDE'[column]}{number}" for number, row in enumerate(rows, 1) for column, value in enumerate(row) if value is not None]
        for struck in [*map(" ".join, itertools.combinations(cells, 2)), *cells, " ".join(cells)]:
            assert _text(_xlsx(rows, struck)).replace("~~", "") == plain, struck

    def test_the_marks_are_written_wherever_the_layout_allows(self):
        text = _text(_xlsx(_SHEETS["two tables and notes"], "A1 B2 B3 A9"))
        assert "~~1. 매출~~" in text
        assert "| 사업부 | ~~1월~~ | 2월 |\n| --- | --- | --- |\n| A | ~~1~~ | 2 |" in text
        assert "~~※ 비고~~" in text
        assert "~~총원~~ ~~26~~" in _text(_xlsx(_SHEETS["header, summary at its right"], "D1 E1"))

    @pytest.mark.parametrize("name", ["titles and a unit note", "title over two columns"])
    def test_a_table_struck_whole_is_marked_whole(self, name):
        """The marks hid the unit note and the numbers by which the title row is known."""
        rows = _SHEETS[name]
        cells = [f"{'ABCDE'[column]}{number}" for number, row in enumerate(rows, 1) for column, value in enumerate(row) if value is not None]
        text = _text(_xlsx(rows, " ".join(cells)))
        assert text.count("~~") == 2 * len(cells)

    def test_the_place_of_a_comment_names_the_bare_text(self):
        workbook = openpyxl.load_workbook(BytesIO(_xlsx([["a", "n"], ["가", 10]], "A2 B2")))
        workbook.active["B2"].comment = Comment("확인", "김")
        assert 'on "가: 10"' in _text(_saved(workbook))

    def test_the_limit_counts_the_text_of_the_cells(self):
        rows = [["a", "n"], *([f"항목{number}", number] for number in range(50))]
        struck = " ".join(f"A{number}" for number in range(2, 52))
        whole, cut = _text(_xlsx(rows, struck)), _text(_xlsx(rows, struck), max_chars=200)
        assert "~~항목0~~" in cut
        assert whole.startswith(cut[:150])


def _xls(strings: list[tuple[str, list[tuple[int, int]], int]]) -> bytes:
    """A sheet with a header and one row per (text, runs, cell format): format 1 and font 5 are struck, font 6 raised and struck."""
    def font(struck: bool, raised: bool = False) -> bytes:
        return builder.xls_record(0x0031, struct.pack("<HHHHHBBBBBB", 200, 8 if struck else 0, 0x7FFF, 400, int(raised), 0, 0, 0, 0, 5, 0)
                                  + b"Arial")

    def shared_string(text: str, runs: list[tuple[int, int]]) -> bytes:
        units = text.encode("utf-16-le")
        head = struct.pack("<HBH", len(units) // 2, 0x09, len(runs)) if runs else struct.pack("<HB", len(units) // 2, 0x01)
        return head + units + b"".join(struct.pack("<HH", *run) for run in runs)

    fonts = b"".join(font(*kind) for kind in ((False,), (False,), (False,), (False,), (True,), (True, True)))
    formats = b"".join(builder.xls_record(0x00E0, struct.pack("<HHH", index, 0, 0) + b"\0" * 14) for index in (0, 5))
    table = builder.xls_record(0x00FC, struct.pack("<II", len(strings), len(strings))
                               + b"".join(shared_string(text, runs) for text, runs, _ in strings))
    cells = b"".join(builder.xls_record(0x00FD, struct.pack("<HHHI", row, 0, form, row - 1))
                     + builder.xls_record(0x0203, struct.pack("<HHHd", row, 1, form, row))
                     for row, (_, _, form) in enumerate(strings, 1))
    return builder.xls_bytes([("S", [["a", "n"]], cells)], globals_extra=fonts + formats + table)


class TestXls:
    def test_struck_cells_and_runs(self):
        text = _text(_xls([("유효", [], 0), ("폐지", [], 1), ("최대 100 500", [(3, 5), (6, 0)], 0), ("旧新", [(1, 0)], 1),
                           ("m2 끝", [(0, 5), (1, 6), (2, 0)], 0)]), "a.xls")
        assert "| 유효 | 1 |" in text
        assert "| ~~폐지~~ | ~~2~~ |" in text
        assert "| 최대 ~~100~~ 500 | 3 |" in text
        assert "| ~~旧~~新 | ~~4~~ |" in text
        assert "| ~~m^2~~ 끝 | 5 |" in text
