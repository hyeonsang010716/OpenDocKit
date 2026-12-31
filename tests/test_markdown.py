"""Shared normalization and table rendering."""

import json
import re
import unicodedata

import pytest

from opendockit import convert, markdown
from opendockit.markdown import TableGrid, clean_line, clean_text, join_blocks, render_table, solid_length, span_budget
from tests.timing import fastest


class TestCleanText:
    def test_normalizes_decomposed_hangul_to_nfc(self):
        """Decomposed jamo from macOS or HWP are a different string for search and embedding even though the characters are the same."""
        decomposed = unicodedata.normalize("NFD", "한글")

        result = clean_text(decomposed)

        assert result == "한글"
        assert len(result) == 2

    def test_result_is_nfc_even_when_removed_character_separated_combining_mark(self):
        """Removing invisible characters makes their neighbours newly combinable. Normalizing first gave a result that was not NFC
        (found in a real PDF)."""
        text = "e\u200b\u0301"

        result = clean_text(text)

        assert result == "é"
        assert unicodedata.is_normalized("NFC", result)

    def test_check_box_glyphs_of_symbol_fonts_survive_without_a_font(self):
        """Where the font is unknown (PDF, titles), the Wingdings check boxes ☒ (FD) and ✗ (FB) were removed, leaving only □, so
        the chosen item read the other way round. Codes whose meaning differs by font (78 is Wingdings ☒ but Symbol ξ, 6F is □ but ο)
        are not put in the shared mapping — the extractor converts them by font."""
        text = "\uf0fd 참석 \uf0a8 불참 \uf0fb 반려 \uf0fe 승인 \uf078\uf06f"

        result = clean_text(text)

        assert result == "☒ 참석 □ 불참 ✗ 반려 ☑ 승인"

    def test_expands_latin_ligatures_but_keeps_other_compatibility_characters(self):
        """Typeset PDFs hold fi and fl as one ligature character (U+FB01 etc.), so 'ﬁrst' became a different word from 'first'
        (964 places in a real PDF). NFKC would also change ①, ㈜ and ² in Korean documents, so it is not used; only ligatures are
        expanded."""
        text = "ﬁrst ﬂip oﬀer eﬃcient baﬄe ① ㈜ m² ｱ"

        result = clean_text(text)

        assert result == "first flip offer efficient baffle ① ㈜ m² ｱ"
        assert solid_length(text) == len("".join(result.split()))

    def test_removes_supplementary_private_use_characters(self):
        """Hancom font symbols are also in the supplementary private use areas (U+F0000~). Only the BMP area was removed, leaving
        meaningless characters in the result (real HWPX: `\U000f02b1 대 설`). The placeholders of a table inside a table
        (U+E020, U+E021) are used as they are."""
        text = "\U000f02b1 대 설 \U000f0854이수화학\U000f0855 \U0010fffd끝 \U0001f600"

        result = clean_text(text)

        assert result == "대 설 이수화학 끝 \U0001f600"
        assert solid_length(text) == len("".join(result.split()))

    def test_removes_invisible_and_private_use_characters(self):
        text = "가\u200b나\ufeff다\ue000라\xa0마\x07"

        result = clean_text(text)

        assert result == "가나다라 마"

    def test_collapses_spaces_and_blank_runs(self):
        text = "  첫   줄  \r\n\r\n\r\n\r\n둘째\t\t줄"

        result = clean_text(text)

        assert result == "첫 줄\n\n둘째 줄"

    def test_unicode_line_and_paragraph_separators_are_line_breaks(self):
        """U+2028 and U+2029 were kept as they were, though form feed and U+0085 become line breaks: one stayed inside a table
        cell, split `str.splitlines` in the middle of a table row, and let a quoted fence escape the first cleaning, so that
        cleaning the result again changed it. The Ogham space mark U+1680, the one other Unicode space left, is a space."""
        assert clean_text("first line\u2028second line\u2029next\u1680word") == "first line\nsecond line\nnext word"
        assert render_table([["name", "note"], ["kim", "line 1\u2028line 2"]]) == ("| name | note |\n| --- | --- |\n"
                                                                                  "| kim | line 1<br>line 2 |")
        once = clean_text("\u2028> ```")
        assert clean_text(once) == once

    @pytest.mark.parametrize(("text", "collapse_spaces", "expected"), [
        ("> ```\n> code\u2028more\n> ```\n\nafter", True, "> ```\n> code\u2028more\n> ```\n\nafter"),
        ("```\ncode\u2029more\n```", False, "```\ncode\u2029more\n```"),
        ("text\n\n    code\u2028more", False, "text\n\n    code\u2028more"),
        ("> quoted\u2028more\n> > deep\u2029er", True, "> quoted\n> more\n> > deep\n> > er"),
        ("| a\u2028b | c |\n| - | - |", False, "| a b | c |\n| - | - |"),
        ("- item\u2028more", True, "- item\nmore"),
        ("> a\u2028\u2029\nb\u2028", True, "> a\nb"),
        ("text\u2028```\ncode\n```", True, "text\n```\ncode\n```"),
    ])
    def test_line_separators_stay_inside_code_and_carry_the_quote_marks(self, text, collapse_spaces, expected):
        """Made line breaks before the lines were looked at, a separator in a quoted code block began a line without `> `, which
        closed the quote and escaped both fences (`> \\````); one in a Markdown table row split the row, and one in a fenced
        example changed the code. Inside code they stay, in a table row they are a space, and a new line in a quote keeps
        the quote marks. Cleaning the result again changes nothing."""
        result = clean_text(text, collapse_spaces=collapse_spaces)

        assert result == expected
        assert clean_text(result, collapse_spaces=collapse_spaces) == result

    def test_line_separators_of_code_and_data_files_stay(self):
        """A `.json` file holding `"x\\u2028y"` came out with a raw line break inside the string. Prose keeps the line breaks."""
        assert convert('{"a": "x\u2028y"}'.encode(), "a.json").text == '{"a": "x\u2028y"}'
        assert convert('{"a": "x\u2028y"}'.encode()).text == '{"a": "x\u2028y"}'
        assert convert('key: "x\u2028y"\n'.encode(), "a.yaml").text == 'key: "x\u2028y"'
        assert convert("line\u2028two\u2029para".encode(), "a.txt").text == "line\ntwo\npara"
        assert convert("a,b\n\"x\u2028y\",z\n".encode(), "a.csv").text == "| a | b |\n| --- | --- |\n| x<br>y | z |"
        # Only JSON as a whole (or its first line, JSON Lines) is data; prose that opens like JSON is not
        assert convert('{"a": "x\u2028y"}\n{"b": 1}'.encode()).text == '{"a": "x\u2028y"}\n{"b": 1}'
        assert convert('[["a","b"]] rest\u2028line'.encode(), "a.txt").text == '[["a","b"]] rest\nline'
        assert convert('["quoted"] title\u2028next'.encode()).text == '["quoted"] title\nnext'

    def test_line_separators_of_a_large_json_text_stay(self):
        """A JSON text over the size that is parsed whole was taken for prose when unnamed or named `.txt`, and its strings
        got raw line breaks. Its opening is read for JSON tokens instead; large prose that opens like JSON still breaks."""
        data = json.dumps([{"k": f"line {index}\u2028more", "n": index} for index in range(40_000)], ensure_ascii=False)
        assert len(data.encode()) > 1024 * 1024

        for name in (None, "a.txt"):
            text = convert(data.encode(), name).text
            assert "line 0\u2028more" in text and "\nmore" not in text
        prose = '["quoted"] title\u2028next\n' + "words " * 200_000
        assert convert(prose.encode(), "a.txt").text.startswith('["quoted"] title\nnext')

    @pytest.mark.parametrize(("text", "name", "expected"), [
        ("\tFirst paragraph line\u2028second line\n\tNext para\u2028more", "a.txt",
         "First paragraph line\nsecond line\n\tNext para\nmore"),
        ("1. Step\n\n    More\u2028second", "a.md", "1. Step\n\n    More\nsecond"),
        ("Para\n    lazy\u2028x", "a.md", "Para\n    lazy\nx"),
        ("- item\n\n    para\u2028two", "a.txt", "- item\n\n    para\ntwo"),
        ("\u2028\u2029\n    first\u2028line", "a.md", "first\nline"),
        ("Text\n\n    code\u2028kept\n    more", "a.md", "Text\n\n    code\u2028kept\n    more"),
        ("> quote\n>\n>     code\u2028kept", "a.md", "> quote\n>\n>     code\u2028kept"),
        ("```\nx\n```\n    code\u2028kept", "a.md", "```\nx\n```\n    code\u2028kept"),
        ("# Title\n    code\u2028kept", "a.md", "# Title\n    code\u2028kept"),
        (" \n    1. ---\n{    code(){word\n\n     code()\u2028word", "a.md", "1. ---\n{    code(){word\n\n     code()\nword"),
    ])
    def test_line_separators_of_indented_prose_are_line_breaks(self, text, name, expected):
        """Every line indented by four spaces or a tab kept its separators as if it were code, though indented prose, a
        paragraph of a list item and a lazy continuation are none; and the first line, whose indentation the converter
        strips, was code the first time and prose the next. Only CommonMark's indented code keeps them, and converting the
        result again gives the same text."""
        once = convert(text.encode(), name).text

        assert once == expected
        assert convert(once.encode(), name).text == once

    @pytest.mark.parametrize("collapse_spaces", [True, False])
    def test_page_break_and_vertical_tab_become_line_breaks(self, collapse_spaces):
        """Form feed (\\f) and vertical tab (\\v) were removed without a space like other control characters, so `합계 100\\f200 이월`
        became `합계 100200 이월` with the numbers on both sides joined. Both are text boundaries (page, line), so they are line
        breaks. Other control characters (\\x07 etc.) are removed as before."""
        text = "합계 100\x0c200 이월\x0b다음\x07 끝"

        result = clean_text(text, collapse_spaces=collapse_spaces)

        assert result == "합계 100\n200 이월\n다음 끝"

    def test_keeps_nested_list_indent_but_strips_other_leading_spaces(self):
        """Four or more leading spaces make a Markdown code block, so they are removed unless the line is a list line."""
        text = "- 항목\n  - 하위 항목\n      들여쓴 본문"

        result = clean_text(text)

        assert result == "- 항목\n  - 하위 항목\n들여쓴 본문"

    @pytest.mark.parametrize("digit", ["１", "١"], ids=["full-width", "arabic-indic"])
    def test_number_in_other_digits_is_not_a_list_line(self, digit):
        """A Markdown list marker is ASCII digits; `\\d` also matched '１.' and '١.', so such a line kept its indentation (four
        spaces made it a code block) and joined the item above it as a list item, reading as one line with it."""
        assert clean_text(f"intro\n\n    {digit}. item") == f"intro\n\n{digit}. item"
        assert join_blocks(["1. first", f"{digit}. second"]) == f"1. first\n\n{digit}. second"

    def test_keeps_code_fence_content_verbatim(self):
        text = "```\ndef f():\n    return  1\n```"

        result = clean_text(text)

        assert result == text

    def test_keeps_inner_spaces_when_collapse_disabled(self):
        text = "    code  block"

        result = clean_text(text, collapse_spaces=False)

        assert result == "    code  block"


class TestSolidLength:
    @pytest.mark.parametrize("text", [
        "id12,12,이름12", "| a | b |\n| --- | --- |", "plain\ttext\r\n", "x\x0by\x0cz", "a\xa0b\u3000c", "> quote", "a\n>\nb",
        "é", "각", "x\x01y", "a\u200bb", "\uf0b7 item", "\ue0201\ue021", "⟦IMG:ab:3⟧ pic", "\x1cx\x1f",
        "ÅÅ", "😀 ok", "̸>"])
    def test_plain_text_is_counted_as_by_the_full_steps(self, text):
        """Pins: text with none of the characters the steps remove or change, already in NFC, is counted by its length without
        white space; anything else goes through every step."""
        steps = markdown._EMBED.sub("", markdown.IMAGE_MARKER.sub("", text))
        steps = markdown._PRIVATE_USE.sub("", markdown._CONTROL.sub("", markdown._INVISIBLE.sub("", steps))
                                          .translate(markdown._SYMBOL_FONT_GLYPHS))
        for quote_lines in (True, False):
            kept = markdown._BARE_QUOTE_LINE.sub("", steps) if quote_lines else steps
            assert solid_length(text, quote_lines=quote_lines) == len("".join(unicodedata.normalize("NFC", kept).split()))

    def test_nested_table_placeholder_is_not_counted(self):
        """The estimate used for the character limit must never be larger than what is written. A nested-table placeholder is
        replaced by its table (counted when drawn), and text that only has its shape — 80 digits between the two private-use
        characters — is dropped by the table holding it. Counted, it stopped a table within the limit: the text came back
        cut, without `exceeded`."""
        forged = "\ue020" + "1234567890" * 8 + "\ue021"
        assert solid_length("값 " + forged + " \ue0200\ue021 끝") == 2
        grid = TableGrid()
        grid.place(0, 0, "머리")
        grid.place(0, 1, "값 " + forged)
        assert solid_length(grid.render()) >= solid_length("머리") + solid_length("값 " + forged)


    @pytest.mark.parametrize("text", ["> ⟦IMG:1⟧", ">\n> > \u200b\n>>", " >  > \t", "> \ue020" + "1" + "\ue021"])
    def test_quote_marks_of_a_line_with_nothing_else_are_not_counted(self, text):
        """Rendering drops a quoted line left with only its marks when the picture on it is erased, and the empty quote lines
        around it (`converter._settle_quote_gaps`), so those marks are not certain to remain."""
        assert solid_length(text) == 0

    def test_quote_marks_of_a_line_with_text_are_counted(self):
        assert solid_length("> 가나\n> > b ⟦IMG:1⟧") == solid_length(">가나>>b")

class TestCellLines:
    @pytest.mark.parametrize("text", [
        "plain", "  padded  ", "a  b", "a\tb", "a\nb", "a\r\nb", "x\x0by\x0cz\x85w", "a\u2028b\u2029c", "a\xa0b\u3000c",
        "a\u200bb", "x\x01y\x7f", "e\u0301", "\u1100\u1161", "각", "| pipe |", "", "   ", "\ufeffbom", "soft\u00adhyphen",
        "\u2009thin", "\x1cx\x1f", "😀 ok", "ÅÅ", " a ", "x ", " 가 나 "])
    def test_text_needing_no_step_is_its_stripped_line(self, text, monkeypatch):
        """Pins: a cell with none of the characters the steps remove or change, already in NFC, is one line, its text stripped;
        anything else goes through every step — the same lines either way."""
        lines = markdown._cell_lines(text)
        monkeypatch.setattr(markdown, "_CELL_AS_WRITTEN", re.compile(""))  # every text takes the steps
        assert lines == markdown._cell_lines(text)


class TestRenderTable:
    def test_br_in_cell_text_is_a_line_break_outside_a_table(self):
        """The PDF table builders join the wrapped lines of a cell with `<br>` (`_pdf_wrapped_cells`, `_pdf_aligned_tables`), so a
        `<br>` in cell text is a line break when the cell is written outside a table, as a one-column box or a title row; kept
        as written, '장소<br>회의실' came out with the tag. Known accepted gap: a `<br>` an author typed in such a cell is a line
        break too."""
        assert render_table([["Item"], ["장소<br>회의실"]]) == "Item\n\n장소\n회의실"
        assert render_table([["2024 Sales<br>Report", "", ""], ["Name", "Q1", "Q2"], ["A", "1", "2"]]).startswith(
            "2024 Sales\nReport\n\n| Name | Q1 | Q2 |")

    @pytest.mark.timing
    def test_many_title_rows_take_linear_time(self):
        """Each one-cell row at the top is lifted as a title, and the rest of the grid was copied after every one of them: a list of
        one-cell rows above a full row took the square of its length (an 800 KB CSV of 200,000 such rows: 59 s)."""
        def rows(count):
            return [["a", "", ""]] * count + [["total", "1", "2"]]

        small, large = rows(10_000), rows(40_000)

        assert fastest(lambda: render_table(large)) < 8 * fastest(lambda: render_table(small)) + 0.05
        assert render_table(rows(3)) == "a\n\na\n\na\n\n| total | 1 | 2 |\n| --- | --- | --- |"

    def test_renders_gfm_table_with_header_row(self):
        rows = [["이름", "값"], ["a", "1"]]

        result = render_table(rows)

        assert result == "| 이름 | 값 |\n| --- | --- |\n| a | 1 |"

    def test_escapes_pipes_and_converts_newlines_to_br(self):
        rows = [["a|b", "줄1\n줄2"], ["x", "y"]]

        result = render_table(rows)

        assert "| a\\|b | 줄1<br>줄2 |" in result

    def test_page_break_and_vertical_tab_inside_a_cell_become_br(self):
        """\\f and \\v in cell text were removed too, so the CSV cell `2\\f3` became `23`. Like a line break in a cell, they are `<br>`."""
        rows = [["a", "b"], ["1\x0c2", "3\x0b4"]]

        result = render_table(rows)

        assert result == "| a | b |\n| --- | --- |\n| 1<br>2 | 3<br>4 |"

    def test_drops_empty_rows_and_columns(self):
        rows = [["a", "", "b"], ["", "", ""], ["1", None, "2"]]

        result = render_table(rows)

        assert result == "| a | b |\n| --- | --- |\n| 1 | 2 |"

    def test_single_column_table_becomes_paragraphs(self):
        """A one-column table is a layout box used in place of a text box in Hangul and Word."""
        rows = [["안내문"], ["둘째 줄\n셋째 줄"]]

        result = render_table(rows)

        assert result == "안내문\n\n둘째 줄\n셋째 줄"

    def test_lifts_single_cell_title_row_above_table(self):
        rows = [["2026년 현황", "", ""], ["지역", "지점", "금액"], ["서울", "강남", "1"]]

        result = render_table(rows)

        assert result == "2026년 현황\n\n| 지역 | 지점 | 금액 |\n| --- | --- | --- |\n| 서울 | 강남 | 1 |"

    def test_lifts_title_row_with_a_unit_note_above_table(self):
        """When the top row was the two cells 'title + (단위: 천원)', it became the header row and the real header row moved down
        into the data."""
        rows = [["2024년 월별 매출 현황", "", "", "", "(단위: 천원)"], ["월", "국내", "해외", "합계", "전년비"],
                ["1월", "100", "50", "150", "5%"]]

        result = render_table(rows)

        assert result == ("2024년 월별 매출 현황 (단위: 천원)\n\n| 월 | 국내 | 해외 | 합계 | 전년비 |\n"
                          "| --- | --- | --- | --- | --- |\n| 1월 | 100 | 50 | 150 | 5% |")

    @pytest.mark.parametrize("rows", [
        [["이름", "단위: 원"], ["가", "1"], ["나", "2"]],
        [["구분", "", "(단위: 원)"], ["가", "1", "2"]],
        [["상반기", "", "하반기", ""], ["1월", "2월", "7월", "8월"], ["1", "2", "3", "4"]],
        [["구분", "", "단위", ""], ["가", "나", "원", "라"], ["1", "2", "3", "4"]],
    ], ids=["two-columns", "three-columns", "group-header", "unit-column-header"])
    def test_two_cell_top_row_that_is_not_a_title_stays_the_header(self, rows):
        result = render_table(rows)

        assert result.startswith("| ")

    def test_returns_empty_for_all_blank_table(self):
        assert render_table([["", None], [" ", ""]]) == ""


class TestTableGrid:
    def test_repeats_vertical_merge_and_blanks_horizontal_merge(self):
        """A vertically merged value must be repeated on every row so that, even when the table is cut by rows, it is still known
        which category a value belongs to."""
        grid = TableGrid()
        grid.place(0, 0, "제목", col_span=2)
        grid.place(1, 0, "분류", row_span=2)
        grid.place(1, 1, "가")
        grid.place(2, 1, "나")

        rows = grid.rows()

        assert rows == [["제목", ""], ["분류", "가"], ["분류", "나"]]

    def test_place_next_skips_cells_occupied_by_rowspan(self):
        grid = TableGrid()
        grid.place_next(0, "A", row_span=2)
        grid.place_next(0, "B")
        grid.place_next(1, "C")

        rows = grid.rows()

        assert rows == [["A", "B"], ["A", "C"]]

    def test_vertical_merge_repeats_text_but_not_image_placeholder(self):
        """Repeating a vertically merged cell that holds a picture on every row put the picture description in once per row,
        inflating the character count and delaying the limit check during description (which counts one placeholder). The text is
        repeated and the picture placeholder stays in the top cell only."""
        grid = TableGrid()
        grid.place(0, 0, "분류 ⟦IMG:ab:1⟧", row_span=3)
        for row in range(3):
            grid.place(row, 1, f"값 {row}")

        rows = grid.rows()

        assert [row[0] for row in rows] == ["분류 ⟦IMG:ab:1⟧", "분류", "분류"]

    @pytest.mark.parametrize(("length", "below"), [(100, True), (101, False)])
    def test_a_long_merged_value_is_written_once(self, length, below):
        """A value repeated down its rows is their label; a paragraph is not, and a note of 626 characters beside 144 rows
        was written 144 times. Up to 100 characters a value is repeated, a longer one stands in its first row."""
        value = "가" * length
        grid = TableGrid()
        grid.place(0, 0, value, row_span=3)
        for row in range(3):
            grid.place(row, 1, f"값 {row}")

        rows = grid.rows()

        assert [row[0] for row in rows] == [value, value if below else "", value if below else ""]
        assert grid.render().count(value) == (3 if below else 1)

    def test_horizontally_filled_header_keeps_image_placeholder_only_in_first_cell(self):
        grid = TableGrid()
        grid.place(0, 0, "⟦IMG:ab:1⟧ 머리글", col_span=2, fill_horizontal=True)

        rows = grid.rows()

        assert rows == [["⟦IMG:ab:1⟧ 머리글", "머리글"]]


class TestTableGridLimits:
    """Trusting the spans and cell addresses written in the file as they are makes an input of a few KB use seconds and gigabytes
    (DOCX gridSpan 3 million, HWPX addresses 3000×3000)."""

    @pytest.mark.timing
    def test_cells_placed_in_order_on_a_long_row_take_linear_time(self):
        """Every cell that comes without an address (HTML) searched for a free place from column 0 of its row, taking the square of
        the number of cells in a row (one row of 50,000 cells: 56 s)."""
        import time

        grid = TableGrid()
        started = time.perf_counter()

        for _ in range(50_000):
            grid.place_next(0, "1")

        assert time.perf_counter() - started < 2.0
        assert grid.rows() == [["1"] * 50_000]

    def test_cells_placed_in_order_still_skip_cells_spanning_from_above_and_from_the_left(self):
        grid = TableGrid()
        grid.place_next(0, "A", row_span=2)
        grid.place_next(0, "B", col_span=2)
        grid.place_next(0, "C", row_span=2)
        grid.place_next(1, "D")
        grid.place(1, 3, "E")
        grid.place_next(1, "F")
        grid.place_next(1, "G")

        rows = grid.rows()

        assert rows == [["A", "B", "", "C", ""], ["A", "D", "F", "C", "G"]]

    def test_far_cell_address_does_not_inflate_the_grid(self):
        grid = TableGrid()
        grid.place(0, 0, "a")
        grid.place(1_000_000, 1_000_000, "b")

        rows = grid.rows()

        assert rows == [["a", ""], ["", "b"]]

    def test_huge_span_is_clamped(self):
        grid = TableGrid()
        grid.place(0, 0, "x", row_span=1_000_000, col_span=1_000_000)

        rows = grid.rows()

        assert rows[0][0] == "x"
        assert len(rows) * len(rows[0]) <= 10_000

    def test_span_budget_per_table_falls_back_to_single_cells(self):
        grid = TableGrid()
        for index in range(500):
            grid.place_next(0, "x", row_span=100, col_span=100)

        rows = grid.rows()

        assert sum(len(row) for row in rows) <= 1_000_000
        assert sum(cell == "x" for cell in rows[0]) == 500

    def test_row_span_past_the_last_row_does_not_add_rows(self):
        """rowSpan=5000 in a 2-row table made 4,999 fake rows repeating the value on each row. It stops at the last row where a
        cell was placed."""
        grid = TableGrid()
        grid.place(0, 0, "구분")
        grid.place(0, 1, "값")
        grid.place(1, 0, "매출", row_span=5000)
        grid.place(1, 1, "10")

        result = grid.render()

        assert result == "| 구분 | 값 |\n| --- | --- |\n| 매출 | 10 |"

    def test_column_span_past_the_last_column_does_not_cut_rows(self):
        """gridSpan=10000 on the top cell stretched the table to 10,000 columns, which hit the grid cell limit, and only 499 of
        1,000 rows were left (no warning)."""
        grid = TableGrid()
        grid.place(0, 0, "제목", col_span=10_000)
        for row in range(1, 1001):
            grid.place(row, 0, f"행{row}")
            grid.place(row, 1, str(row))

        rows = grid.rows()

        assert len(rows) == 1001
        assert {len(row) for row in rows} == {2}
        assert grid.omitted_rows() == 0

    def test_covered_cell_reported_by_the_extractor_keeps_its_row(self):
        """A table whose last row is entirely covered by the vertical merges of the cells above (DOCX vMerge, PPTX vMerge cells)
        tells the grid that the row is inside the table (`reach`)."""
        grid = TableGrid()
        grid.place(0, 0, "가", row_span=2)
        grid.place(0, 1, "나", row_span=2)
        grid.reach(1, 1)

        rows = grid.rows()

        assert rows == [["가", "나"], ["가", "나"]]

    def test_horizontal_fill_counts_as_part_of_the_table(self):
        """Header merging (`fill_horizontal`) fills horizontally merged cells with the value, so the spanned columns are inside
        the table too."""
        grid = TableGrid()
        grid.place(0, 0, "기간", col_span=3, fill_horizontal=True)

        rows = grid.rows()

        assert rows == [["기간", "기간", "기간"]]

    def test_rows_left_out_by_the_grid_limit_are_counted(self):
        """The number of bottom rows dropped by the grid cell limit is reported so that the extractor can warn (formerly they
        were dropped silently)."""
        grid = TableGrid()
        for index in range(3000):
            grid.place(index, index, "x")

        rows = grid.rows()

        assert len(rows) < 3000
        assert grid.omitted_rows() == 3000 - len(rows)

    def test_spans_of_one_conversion_share_one_budget(self):
        """Each table has a budget of 500,000 cells for its spans, and the tables of one conversion share one of 1,000,000: the
        third table's spans are ignored (its value goes only in the first cell). Outside a conversion only the table's own
        budget applies."""
        def table() -> tuple[TableGrid, list[tuple[int, int]]]:
            grid = TableGrid()
            spans = [grid.place(0, col * 100, "", row_span=100, col_span=100) for col in range(50)]
            grid.place(1, 0, "A")
            return grid, spans

        with span_budget():
            tables = [table() for _ in range(3)]
        alone, alone_spans = table()

        assert [spans[-1] for _, spans in tables] == [(100, 100), (100, 100), (1, 1)]
        assert [grid.render() for grid, _ in tables] == ["", "", "A"]
        assert alone_spans[-1] == (100, 100) and alone.render() == ""

    def test_a_span_is_charged_the_area_the_file_claims_past_the_table(self, monkeypatch: pytest.MonkeyPatch):
        """Known accepted gap: a span fills the cells it claims when it is placed, before the table's real extent is known,
        so it is charged that area, not the one it is drawn over. Section rows written `colspan="100"` in a table of three
        columns take 100 cells each, and once the conversion's budget is used up the section rows of later tables are
        drawn as ordinary rows of a Markdown table."""
        monkeypatch.setattr(markdown, "_CONVERSION_SPAN_BUDGET", 1_000)

        def table() -> tuple[TableGrid, list[tuple[int, int]]]:
            grid, spans = TableGrid(), []
            for row in range(5):
                spans.append(grid.place(2 * row, 0, f"S{row}", col_span=100))
                for col in range(3):
                    grid.place(2 * row + 1, col, f"v{row}{col}")
            return grid, spans

        with span_budget():
            tables = [table() for _ in range(3)]

        assert [spans for _, spans in tables] == [[(1, 100)] * 5, [(1, 100)] * 5, [(1, 1)] * 5]
        assert '<td colspan="3">S1</td>' in tables[1][0].render()
        assert "| S1 |  |  |" in tables[2][0].render()

    def test_far_apart_spans_do_not_build_a_dense_grid(self):
        """One cell spanning 10,000 rows in a far column and one spanning 1,000 columns in a far row, each within the span
        limits, made a grid of every row by every column: 10,000 × 1,001 cells, of which 11,000 were filled, cut at the grid
        cell limit (5 million) so that the bottom rows were lost, and walked for 6 s per table (a 1.9 KB HWPX). The drawing
        builds the grid from the rows and columns that hold text."""
        grid = TableGrid()
        grid.place(0, 65_536, "A", row_span=10_000)
        grid.place(65_536, 0, "B", col_span=1_000)

        result = grid.render()

        assert result.split("\n")[:3] == ["|  | A |", "| --- | --- |", "|  | A |"]
        assert result.endswith("\n|  | A |\n| B |  |") and result.count("\n") == 10_001
        assert grid.omitted_rows() == 0

    def test_empty_cells_of_one_conversion_share_one_budget(self, monkeypatch: pytest.MonkeyPatch):
        """A table of 20 one-cell rows and one row of 10 cells builds 21 × 10 cells for 30 filled ones, with no span (a 200 KB
        HTML table of 10,000 such rows and a row of 1,000 cells took 9 s, and every such table of a conversion as long). The
        empty cells past as many as are filled are charged to the conversion: the second table loses its bottom rows (the
        extractor warns), while a table whose cells are filled is not charged and is drawn whole. Outside a conversion only
        the grid cell limit applies."""
        monkeypatch.setattr(markdown, "_CONVERSION_GRID_BUDGET", 200)

        def ragged() -> TableGrid:
            grid = TableGrid()
            for row in range(20):
                grid.place(row, 0, f"a{row}")
            for col in range(10):
                grid.place(20, col, f"b{col}")
            return grid

        def filled() -> TableGrid:
            grid = TableGrid()
            for row in range(3):
                for col in range(3):
                    grid.place(row, col, f"{row}{col}")
            return grid

        with span_budget():
            first, second, third = ragged(), ragged(), filled()
            drawn = [first.render(), second.render(), third.render()]
        alone = ragged()
        alone.render()

        assert [first.omitted_rows(), second.omitted_rows(), third.omitted_rows(), alone.omitted_rows()] == [0, 15, 0, 0]
        assert "| b0 | b1 |" in drawn[0] and "b0" not in drawn[1] and drawn[1].split("\n\n")[-1] == "a5"
        assert drawn[2].endswith("| 20 | 21 | 22 |")

    @pytest.mark.parametrize("horizontal", [False, True])
    def test_drawing_stops_writing_rows_past_the_room(self, horizontal):
        """A vertically merged value is repeated on every row it covers (in HTML each row still writes its own cells). With a
        `room` the drawing stops after the row that passes it: the front of the full drawing, and only one drawing is cut."""
        grid = TableGrid()
        grid.place(0, 0, "H1", col_span=2 if horizontal else 1)
        grid.place(0, 2, "H3")
        grid.place(1, 0, "x" * 100, row_span=50)
        for row in range(1, 51):
            grid.place(row, 1, f"v{row}")
            grid.place(row, 2, "y" * 100)
        full = grid.render()

        cut = grid.render(room=500)

        assert full.startswith(cut.removesuffix("\n</table>")) and 500 < len(cut) < 1_000
        assert full.startswith("<table>") == horizontal and grid.render() == full


class TestNameOfAGroupIsNoTitle:
    """The only cell of a top row is the name of some of the columns when it is merged over two or more of them, begins after
    the first and they have cells of their own under it: it stays in the table."""

    @staticmethod
    def _table(col: int, span: int, below: list[str]) -> str:
        grid = TableGrid()
        grid.place(0, col, "2024", col_span=span)
        for index, text in enumerate(below):
            grid.place(1, index, text)
            grid.place(2, index, f"v{index}")
        return grid.render()

    def test_the_name_of_the_last_columns_stays_over_them(self):
        assert self._table(1, 3, ["Item", "Q1", "Q2", "Q3"]) == (
            '<table>\n<tr><th></th><th colspan="3">2024</th></tr>\n'
            "<tr><td>Item</td><td>Q1</td><td>Q2</td><td>Q3</td></tr>\n"
            "<tr><td>v0</td><td>v1</td><td>v2</td><td>v3</td></tr>\n</table>")

    def test_a_cell_from_the_first_column_is_a_title(self):
        assert self._table(0, 3, ["Item", "Q1", "Q2", "Q3"]).startswith("2024\n\n| Item | Q1 |")

    def test_a_cell_over_one_column_is_a_title(self):
        assert self._table(2, 1, ["Item", "Q1", "Q2", "Q3"]).startswith("2024\n\n| Item | Q1 |")

    def test_a_cell_under_it_that_reaches_past_it_makes_it_a_title(self):
        grid = TableGrid()
        grid.place(0, 1, "Head office", col_span=3)
        grid.place(1, 0, "Seoul", col_span=2)
        grid.place(1, 2, "Busan")
        grid.place(1, 3, "Jeju")
        for col, text in enumerate(["a", "b", "c", "d"]):
            grid.place(2, col, text)

        assert grid.render().startswith("Head office\n\n<table>")

    def test_a_cell_over_one_name_is_a_title(self):
        assert self._table(1, 3, ["Item", "Q1", "", ""]).startswith("2024\n\n")


class TestMergedTableAsHtml:
    """A Markdown table cannot draw a horizontal merge, so the value stayed in the first cell only and the rest scattered as
    empty cells (in '| 합계 | | 4개 과제 |' there is no telling whether the empty cell is the period). Only tables left with a
    horizontally spanning cell are emitted as HTML tables (rowspan, colspan); the rest stay Markdown."""

    def test_table_with_a_horizontal_merge_keeps_its_structure(self):
        grid = TableGrid()
        for col, text in enumerate(["구분", "과제", "기간", "비고"]):
            grid.place(0, col, text)
        grid.place(1, 0, "상반기", row_span=2)
        grid.place(1, 1, "데이터 정비")
        grid.place(1, 2, "1~3월")
        grid.place(1, 3, "FAQ\n정책 문서")
        grid.place(2, 1, "모델 교체")
        grid.place(2, 2, "4~6월")
        grid.place(3, 0, "합계", col_span=3)
        grid.place(3, 3, "2개 과제")

        result = grid.render()

        assert result == (
            "<table>\n"
            "<tr><th>구분</th><th>과제</th><th>기간</th><th>비고</th></tr>\n"
            '<tr><td rowspan="2">상반기</td><td>데이터 정비</td><td>1~3월</td><td>FAQ<br>정책 문서</td></tr>\n'
            "<tr><td>모델 교체</td><td>4~6월</td><td></td></tr>\n"
            '<tr><td colspan="3">합계</td><td>2개 과제</td></tr>\n'
            "</table>"
        )

    def test_table_with_only_vertical_merges_stays_markdown(self):
        """A vertical merge loses no information as Markdown that repeats the value on every row. The output does not change."""
        grid = TableGrid()
        grid.place(0, 0, "분류")
        grid.place(0, 1, "값")
        grid.place(1, 0, "가", row_span=2)
        grid.place(1, 1, "1")
        grid.place(2, 1, "2")

        result = grid.render()

        assert result == "| 분류 | 값 |\n| --- | --- |\n| 가 | 1 |\n| 가 | 2 |"

    def test_merge_over_empty_columns_only_stays_markdown(self):
        """When a horizontal merge covers only empty columns, no spanning cell is left once those columns are removed. The
        right-margin cells of form tables are a common case."""
        grid = TableGrid()
        grid.place(0, 0, "항목")
        grid.place(0, 1, "내용", col_span=3)
        grid.place(1, 0, "가")
        grid.place(1, 1, "나", col_span=3)

        result = grid.render()

        assert result == "| 항목 | 내용 |\n| --- | --- |\n| 가 | 나 |"

    def test_title_row_spanning_the_table_stays_a_paragraph_above_a_markdown_table(self):
        """The title row at the top of a table (all columns merged) is taken out as a paragraph above the table, as before. One
        title does not turn the whole table into HTML."""
        grid = TableGrid()
        grid.place(0, 0, "2026년 추진 일정", col_span=3)
        for col, text in enumerate(["구분", "과제", "기간"]):
            grid.place(1, col, text)
            grid.place(2, col, f"값{col}")

        result = grid.render()

        assert result == "2026년 추진 일정\n\n| 구분 | 과제 | 기간 |\n| --- | --- | --- |\n| 값0 | 값1 | 값2 |"

    def test_title_row_is_a_paragraph_above_an_html_table_too(self):
        grid = TableGrid()
        grid.place(0, 0, "표 제목", col_span=3)
        for col, text in enumerate(["가", "나", "다"]):
            grid.place(1, col, text)
        grid.place(2, 0, "합계", col_span=2)
        grid.place(2, 2, "3")

        result = grid.render()

        assert result == ("표 제목\n\n<table>\n<tr><th>가</th><th>나</th><th>다</th></tr>\n"
                          '<tr><td colspan="2">합계</td><td>3</td></tr>\n</table>')

    def test_title_row_with_a_unit_note_is_a_paragraph_above_an_html_table(self):
        """In an '.xls' exported as HTML, the '조회기간 … | (단위: 원)' row became the header row (th) and the real header row
        became a data row."""
        grid = TableGrid()
        grid.place(0, 0, "거래처별 매출 현황", col_span=5)
        grid.place(1, 0, "조회기간: 2024-01-01 ~ 2024-03-31", col_span=3)
        grid.place(1, 3, "(단위: 원)", col_span=2)
        for col, text in enumerate(["거래처", "담당자", "1월", "2월", "3월"]):
            grid.place(2, col, text)
        grid.place(3, 0, "합계", col_span=2)
        for col in (2, 3, 4):
            grid.place(3, col, "1,000")

        result = grid.render()

        assert result == ("거래처별 매출 현황\n\n조회기간: 2024-01-01 ~ 2024-03-31 (단위: 원)\n\n<table>\n"
                          "<tr><th>거래처</th><th>담당자</th><th>1월</th><th>2월</th><th>3월</th></tr>\n"
                          '<tr><td colspan="2">합계</td><td>1,000</td><td>1,000</td><td>1,000</td></tr>\n</table>')

    def test_only_table_tags_in_cell_text_are_neutralized(self):
        """The result is LLM input, so cell text is kept as in the source (escaping `x<5` or `A & B` is noise). Only the table
        tags that could be confused with the table structure (`</td>`, `<tr>`, `<br>` etc.) are neutralized with `&lt;`. `|` does
        not split cells in an HTML table, so it stays."""
        grid = TableGrid()
        grid.place(0, 0, "제목", col_span=2)
        grid.place(1, 0, "</td></TR><br/><script>x<5</script>")
        grid.place(1, 1, "A & B | C")

        result = grid.render()

        assert "<td>&lt;/td>&lt;/TR>&lt;br/><script>x<5</script></td><td>A & B | C</td>" in result
        assert result.count("<tr>") == 2

    def test_image_placeholder_in_a_merged_cell_appears_once(self):
        grid = TableGrid()
        grid.place(0, 0, "그림 ⟦IMG:ab:1⟧", row_span=2)
        grid.place(0, 1, "가", col_span=2)
        grid.place(1, 1, "나")
        grid.place(1, 2, "다")

        result = grid.render()

        assert result.count("⟦IMG:ab:1⟧") == 1
        assert '<th rowspan="2">그림 ⟦IMG:ab:1⟧</th><th colspan="2">가</th>' in result

    def test_overlapping_spans_from_a_damaged_file_still_give_a_well_formed_table(self):
        """Even when the file writes merges that overlap one another, the table has a matching cell count on every row (the cell
        placed first wins)."""
        grid = TableGrid()
        grid.place(0, 0, "A", col_span=2)
        grid.place(1, 1, "B", row_span=1)
        grid.place(1, 0, "C", row_span=1, col_span=3)
        grid.place(0, 2, "D")

        result = grid.render()

        assert result == ('<table>\n<tr><th colspan="2">A</th><th>D</th></tr>\n'
                          "<tr><td>C</td><td>B</td><td></td></tr>\n</table>")

    def test_every_text_the_markdown_grid_shows_is_kept_when_spans_overlap(self):
        """With broken addresses or merges, even for a cell that lost its starting place to an earlier cell, the text with which
        it filled free places is visible in the Markdown grid. HTML puts the text at that place too (the 'B' that was missing)."""
        grid = TableGrid()
        grid.place(0, 0, "A", col_span=2)
        grid.place(0, 2, "C")
        grid.place(1, 0, "x")
        grid.place(1, 1, "y")
        grid.place(1, 2, "z")
        grid.place(0, 1, "B", row_span=3)
        grid.place(2, 0, "p")
        grid.place(2, 2, "q")

        result = grid.render()

        assert result.endswith("<tr><td>p</td><td>B</td><td>q</td></tr>\n</table>")

    def test_random_damaged_tables_keep_every_text_and_a_consistent_shape(self):
        """Even when overlapping, large and negative spans and distant addresses are placed at random like a broken file, the HTML
        table holds all the text visible in the Markdown grid and has a matching cell count on every row (in review fuzzing, text
        spilled in by a cell that had lost its starting place was covered by a later merge and dropped)."""
        import random

        rng = random.Random(20261001)
        for _ in range(1_000):
            grid = TableGrid()
            for index in range(rng.randint(1, 12)):
                text = rng.choice(["", f"t{index}", f"t{index}\nu{index}", "⟦IMG:ab:1⟧"])
                row_span, col_span = rng.choice([1, 1, 2, 3, 0, -1, 50]), rng.choice([1, 1, 2, 3, 0, -2, 40])
                if rng.random() < 0.5:
                    grid.place_next(rng.randint(0, 5), text, row_span=row_span, col_span=col_span)
                else:
                    grid.place(rng.choice([0, 1, 2, 3, 1000]), rng.choice([0, 1, 2, 3, 500]), text,
                               row_span=row_span, col_span=col_span)

            result = grid.render()
            if "<table>" not in result:
                continue
            shown = {cell for row in grid.rows() for cell in row if cell.strip()}
            assert all(text in result or text.replace("\n", "<br>") in result for text in shown), (shown, result)  # the title is a paragraph
            assert _table_widths(result) == 1, result

    def test_columns_are_recomputed_after_the_title_row_is_pulled_out(self):
        """A column that had text only in the title row is an empty column once the title is taken out. It is removed, as in
        render_table."""
        grid = TableGrid()
        grid.place(0, 3, "표 제목")
        for col, text in enumerate(["가", "나", "다"]):
            grid.place(1, col, text)
        grid.place(2, 0, "합계", col_span=2)
        grid.place(2, 2, "3")

        result = grid.render()

        assert result == ("표 제목\n\n<table>\n<tr><th>가</th><th>나</th><th>다</th></tr>\n"
                          '<tr><td colspan="2">합계</td><td>3</td></tr>\n</table>')

    @pytest.mark.timing
    def test_many_single_cell_rows_render_in_linear_time(self):
        """With a run of rows that have only one filled cell, the title-row check rescanned all the cells for every row, taking the
        square of the row count (800KB HTML: 33 s)."""
        import time

        grid = TableGrid()
        for row in range(20_000):
            grid.place(row, row % 3, f"v{row}")
        started = time.perf_counter()

        grid.render()

        assert time.perf_counter() - started < 6.0

    def test_text_shaped_like_a_nested_table_placeholder_draws_nothing(self):
        """Cell text may contain the private-use characters the nested-table placeholder is made of. A nested table is drawn
        once in a drawing — at the first placeholder with its number — so copies written in the text (or a number that does
        not exist, or one of thousands of digits) draw nothing more. A table can be drawn again afterwards."""
        inner = TableGrid()
        inner.place(0, 0, "안쪽")
        inner.place(0, 1, "표")
        outer = TableGrid()
        outer.place(0, 0, outer.embed(inner))
        outer.place(0, 1, "\ue0200\ue021 \ue0200\ue021 \ue0207\ue021 \ue020" + "9" * 5000 + "\ue021")
        assert outer.render().count("안쪽") == 1
        assert outer.render().count("안쪽") == 1
        assert outer.flatten().count("안쪽") == 1
        box = TableGrid()   # one column: the nested table is drawn between paragraphs
        box.place(0, 0, "상자 " + box.embed(inner) + " \ue0200\ue021")
        assert box.render().count("안쪽") == 1

    def test_nested_table_keeps_its_structure_inside_an_html_cell(self):
        """Flattening a table inside a table into 'cell / cell' lines lost the row and column structure. The outer table is
        emitted as HTML with the inner table as one-line HTML inside the cell (the inner table's merges are kept too). It is HTML
        even when the outer table has no horizontal merge."""
        inner = TableGrid()
        inner.place(0, 0, "담당", col_span=2)
        inner.place(1, 0, "운영팀")
        inner.place(1, 1, "3명")
        outer = TableGrid()
        outer.place(0, 0, "구분")
        outer.place(0, 1, "인력")
        outer.place(1, 0, "하반기")
        outer.place(1, 1, "인원:\n" + outer.embed(inner))

        result = outer.render()

        assert result == ("<table>\n<tr><th>구분</th><th>인력</th></tr>\n"
                          '<tr><td>하반기</td><td>인원:<br><table><tr><th colspan="2">담당</th></tr>'
                          "<tr><td>운영팀</td><td>3명</td></tr></table></td></tr>\n</table>")

    def test_table_inside_a_one_column_box_becomes_its_own_block(self):
        """A one-column table (layout box) is unwrapped into paragraphs as before, and a table inside it becomes a table of its
        own rather than sitting inside a cell."""
        inner = TableGrid()
        for col, text in enumerate(["항목", "값"]):
            inner.place(0, col, text)
            inner.place(1, col, f"{text}1")
        box = TableGrid()
        box.place(0, 0, "안내 상자")
        box.place(1, 0, "아래 표 참고\n" + box.embed(inner))

        result = box.render()

        assert result == "안내 상자\n\n아래 표 참고\n\n| 항목 | 값 |\n| --- | --- |\n| 항목1 | 값1 |"

    def test_table_tags_in_nested_cell_text_are_neutralized_but_the_nested_table_is_not(self):
        inner = TableGrid()
        inner.place(0, 0, "a</td>")
        inner.place(0, 1, "b")
        outer = TableGrid()
        outer.place(0, 0, "x</tr>")
        outer.place(0, 1, outer.embed(inner))

        result = outer.render()

        assert "<th>x&lt;/tr></th><th><table><tr><th>a&lt;/td></th><th>b</th></tr></table></th>" in result

    def test_nested_table_in_a_vertically_merged_cell_appears_once(self):
        """A vertical merge repeats the text on every row but, like a picture placeholder, an inner table placeholder is not
        repeated (the table came out once per row)."""
        inner = TableGrid()
        inner.place(0, 0, "가")
        inner.place(0, 1, "나")
        box = TableGrid()
        box.place(0, 0, "상자 " + box.embed(inner), row_span=3)
        box.place(3, 0, "끝")

        result = box.render()

        assert result.count("| 가 | 나 |") == 1

    def test_empty_nested_table_leaves_nothing(self):
        outer = TableGrid()
        outer.place(0, 0, "가")
        outer.place(0, 1, "나" + outer.embed(TableGrid()))

        result = outer.render()

        assert result == "| 가 | 나 |\n| --- | --- |"

    @pytest.mark.timing
    def test_huge_spans_render_quickly(self):
        """A table that has used up the total span cap (500,000 cells) is still drawn quickly as HTML. The bottom row fills every
        column so that a merge remains."""
        import time

        grid = TableGrid()
        for index in range(50):
            grid.place(0, index * 100, "x", row_span=100, col_span=100)
        for col in range(5_000):
            grid.place(100, col, "y")
        started = time.perf_counter()

        result = grid.render()

        assert time.perf_counter() - started < 6.0
        assert result.count('rowspan="100" colspan="100"') == 50


def test_join_blocks_keeps_list_items_on_consecutive_lines():
    blocks = ["문단", "- 하나", "- 둘", "", "다음 문단"]

    result = join_blocks(blocks)

    assert result == "문단\n\n- 하나\n- 둘\n\n다음 문단"


def _table_widths(html: str) -> int:
    """Number of distinct row widths of an HTML table (rowspan and colspan applied). -1 if cells overlap or are missing."""
    import re

    occupied: dict[int, int] = {}  # column → rows still covered from above
    widths = set()
    for row in re.findall(r"<tr>(.*?)</tr>", html):
        below = {col: left - 1 for col, left in occupied.items() if left > 1}
        used = set(occupied)
        col = 0
        for row_span, col_span in re.findall(r'<t[dh](?: rowspan="(\d+)")?(?: colspan="(\d+)")?>', row):
            while col in used:
                col += 1
            for spanned in range(col, col + int(col_span or 1)):
                if spanned in used:
                    return -1
                used.add(spanned)
                if int(row_span or 1) > 1:
                    below[spanned] = int(row_span) - 1
            col += int(col_span or 1)
        if used != set(range(len(used))):
            return -1
        widths.add(len(used))
        occupied = below
    return len(widths)


class TestUnclosedCodeFence:
    def test_unclosed_fence_line_from_a_non_markdown_source_is_escaped(self):
        """A single piece of text starting with ``` in a paragraph of DOCX etc. turned the rest of the document into a code block
        and stopped the whitespace cleanup. An unpaired fence line is neutralized as `\\```."""
        text = "```python\n# 진짜 제목\n항목    사이   공백"

        result = clean_text(text)

        assert result == "\\```python\n# 진짜 제목\n항목 사이 공백"

    def test_paired_fences_still_keep_their_content_verbatim(self):
        text = "앞 글\n```\ndef f():\n    return  1\n```\n뒤    글\n```"

        result = clean_text(text)

        assert result == "앞 글\n```\ndef f():\n    return  1\n```\n뒤 글\n\\```"

    def test_markdown_and_text_sources_are_left_alone(self):
        text = "```python\n항목    사이   공백"

        result = clean_text(text, collapse_spaces=False)

        assert result == text


class TestTwoColumnTitleRow:
    """A one-cell title row at the top of a two-column table became the header row and the real header row ('부서 | 인원') moved
    down into the data rows (XLSX merged title, CSV, HTML colspan=2). In a two-column table the title is taken out only when the
    row below looks like a header row (both cells non-numeric text) and numbers come below it."""

    def test_single_cell_title_row_of_a_two_column_table_is_lifted(self):
        rows = [["부서별 인원 현황", ""], ["부서", "인원"], ["영업", "10"], ["개발", "20"]]

        result = render_table(rows)

        assert result == "부서별 인원 현황\n\n| 부서 | 인원 |\n| --- | --- |\n| 영업 | 10 |\n| 개발 | 20 |"

    @pytest.mark.parametrize("rows", [
        [["질문", ""], ["무엇인가요", "답입니다"], ["언제인가요", "내일"]],
        [["구분", ""], ["가", "1"], ["나", "2"]],
        [["", "합계"], ["부서", "인원"], ["영업", "10"]],
        [["부서별 인원 현황", ""], ["부서", "인원"]],
    ], ids=["text-only", "value-row-below", "title-in-second-column", "no-data-below"])
    def test_two_column_table_whose_top_row_is_not_a_title_keeps_its_header(self, rows):
        result = render_table(rows)

        assert result.startswith("| ")

    def test_title_row_spanning_a_two_column_grid_is_a_paragraph(self):
        grid = TableGrid()
        grid.place(0, 0, "부서별 인원 현황", col_span=2)
        for row, (name, count) in enumerate([("부서", "인원"), ("영업", "10")], start=1):
            grid.place(row, 0, name)
            grid.place(row, 1, count)

        result = grid.render()

        assert result == "부서별 인원 현황\n\n| 부서 | 인원 |\n| --- | --- |\n| 영업 | 10 |"


class TestTitleRowOnlyFromMergedCells:
    """`merged_titles_only` (continued ruled tables of a PDF): a row fragment carried over to the next page is a top row with
    only one filled cell, so it was taken out as a table title and became a paragraph. It is a title only when the other cells are
    covered by a horizontal merge (None); with empty cells ("") it is a row of the table. The default is as before."""

    rows = [["", "", "있어야 한다.\n1-4. 사용자는", ""], ["REQ-002", "기능 2", "2-1. 사용자는", "하"],
            ["REQ-003", "기능 3", "3-1. 사용자는", "상"]]

    def test_top_row_with_one_filled_cell_among_empty_cells_stays_a_table_row(self):
        result = render_table(self.rows, merged_titles_only=True)

        assert result.startswith("|  |  | 있어야 한다.<br>1-4. 사용자는 |  |\n| --- |")

    def test_top_row_merged_across_the_table_is_still_a_title(self):
        rows = [["요구사항 목록", None, None, None], *self.rows[1:]]

        result = render_table(rows, merged_titles_only=True)

        assert result.startswith("요구사항 목록\n\n| REQ-002 |")

    def test_default_keeps_lifting_a_top_row_with_one_filled_cell(self):
        result = render_table(self.rows)

        assert result.startswith("있어야 한다.\n1-4. 사용자는\n\n| REQ-002 |")


class TestBlankLinesInsideCodeFences:
    def test_blank_lines_inside_a_fence_are_kept_in_markdown_sources(self):
        """Consecutive blank lines inside a code block of MD/TXT were reduced to one, changing the shape of the code (PEP 8's two
        lines between functions)."""
        text = "앞\n\n\n\n```python\nx = 1\n\n\ny = 2\n```\n\n\n뒤"

        result = clean_text(text, collapse_spaces=False)

        assert result == "앞\n\n```python\nx = 1\n\n\ny = 2\n```\n\n뒤"

    def test_blank_lines_inside_a_paired_fence_are_kept_in_other_sources_too(self):
        text = "앞\n```\na\n\n\nb\n```\n\n\n뒤"

        result = clean_text(text)

        assert result == "앞\n```\na\n\n\nb\n```\n\n뒤"

    def test_blank_lines_after_an_unpaired_fence_are_still_collapsed(self):
        text = "```\n가\n\n\n\n나"

        result = clean_text(text, collapse_spaces=False)

        assert result == "```\n가\n\n나"


class TestQuotedBlocks:
    """A `> ` line was cleaned as one line: the spaces after the quote mark went with the others, so a nested list inside a
    quote came out flat and the indentation of code inside a quote was lost."""

    def test_nested_list_inside_a_quote_keeps_its_indentation(self):
        html = "<blockquote><ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li></ul></blockquote>"

        result = convert(html.encode(), "a.html")

        assert result.text == "> - a\n>   - b\n>     - c"

    def test_code_inside_a_quote_keeps_its_spacing(self):
        html = "<blockquote><pre>def f():\n    return  1</pre></blockquote><p>after</p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "> ```\n> def f():\n>     return  1\n> ```\n\nafter"

    def test_code_inside_a_nested_quote_keeps_its_spacing(self):
        text = "> > ```\n> >     x  = 1\n> > ```\n> >   other    words"

        result = clean_text(text)

        assert result == "> > ```\n> >     x  = 1\n> > ```\n> > other words"

    def test_quote_marks_are_kept_as_written(self):
        text = ">>> print(x)    # prompt\n>    plain   text"

        result = clean_text(text)

        assert result == ">>> print(x) # prompt\n> plain text"

    def test_tab_after_a_quote_mark_becomes_a_space(self):
        text = ">\tquoted   text\n>\t>\tinner"

        result = clean_text(text)

        assert result == "> quoted text\n> > inner"

    def test_bare_list_marker_inside_a_quote_is_stripped(self):
        """An empty item that holds a nested list keeps its indentation only outside a quote (`_empty_item_holding_a_list`)."""
        text = "> -\n>   -\n>     - x"

        result = clean_text(text)

        assert result == "> -\n> -\n>     - x"

    def test_fence_opened_in_a_quote_is_not_closed_outside_it(self):
        """The quote ends before the closing fence, so the fence inside it is unpaired and the text after the quote is not code."""
        text = "> ```\n>   quoted    code\nplain    text\n```"

        result = clean_text(text)

        assert result == "> \\```\n> quoted code\nplain text\n\\```"

    def test_fence_opened_in_a_quote_is_not_closed_in_a_later_quote(self):
        """A fence line at the same depth, but in another quote: the text between the two quotes is not code."""
        text = "> ```\n> a   b\n\nplain    text\n\n> ```\n> c   d"

        result = clean_text(text)

        assert result == "> \\```\n> a b\n\nplain text\n\n> \\```\n> c d"


class TestTildeFences:
    """Only ``` was a fence. An unpaired `~~~` made the rest of the section a code block in Markdown and its whitespace was not
    cleaned; fences were paired by counting, so an inner ```` ```js ```` line closed a ```` ```` ```` block."""

    def test_unpaired_tilde_fence_is_escaped(self):
        text = "~~~\n# 진짜 제목\n항목    사이   공백"

        result = clean_text(text)

        assert result == "\\~~~\n# 진짜 제목\n항목 사이 공백"

    def test_paired_tilde_fence_keeps_its_content_in_markdown_sources(self):
        text = "~~~python\ndef f():\n    return  1\n\n\n~~~\n뒤    글\n\n\n끝"

        result = clean_text(text, collapse_spaces=False)

        assert result == "~~~python\ndef f():\n    return  1\n\n\n~~~\n뒤    글\n\n끝"

    def test_backtick_line_does_not_close_a_tilde_fence(self):
        text = "~~~\n```\n    kept   as is\n\n\n~~~"

        result = clean_text(text, collapse_spaces=False)

        assert result == text

    def test_fence_lines_at_one_quote_depth_do_not_close_a_fence_at_another(self):
        """The opening fence is closed by the first bare fence at its own depth; the one in the inner quote is code."""
        text = "> ```\n> > ```\n>   a  b\n> ```\n> c    d"

        result = clean_text(text)

        assert result == "> ```\n> > ```\n>   a  b\n> ```\n> c d"

    def test_closing_fence_must_be_at_least_as_long_and_bare(self):
        text = "````\n```js\n  x  =  1\n```\n````\n뒤    글"

        result = clean_text(text)

        assert result == "````\n```js\n  x  =  1\n```\n````\n뒤 글"

    def test_backtick_fence_with_a_backtick_in_its_info_string_is_not_a_fence(self):
        text = "```a`b\n  x    y"

        result = clean_text(text)

        assert result == "```a`b\nx y"

    def test_picture_inside_a_tilde_fence_keeps_the_blank_lines_of_the_code(self):
        """The picture rendering pairs fences with the same helper as `clean_text` (`markdown.code_fences`)."""
        from opendockit.converter import _fenced_lines

        template = "~~~\na\n\n\nb\n~~~\nafter"

        result = _fenced_lines(template)

        assert result == {1, 2, 3, 4}

    @pytest.mark.timing
    def test_many_unclosed_fences_take_linear_time(self):
        """Each opening fence looks for its closing fence; with thousands of unclosed ones inside a quote and a long closing
        fence in a later quote, a plain forward search would read on to the end of the quote for each of them."""
        def run(count: int) -> float:
            text = "> ````x\n" * count + "> ```\n" * count + "\nbreak\n> ````\n"
            return fastest(lambda: clean_text(text))

        small, large = run(2_000), run(20_000)

        assert large < max(small * 30, 2.0)

    @pytest.mark.timing
    @pytest.mark.parametrize(("line", "collapse_spaces"), [("~~~", False), ("```", True), ("````\n```", True)],
                             ids=["tildes-in-markdown", "backticks", "longer-then-shorter"])
    def test_fence_lines_alone_are_cleaned_quickly(self, line, collapse_spaces):
        """A range-maximum table over every closing fence was built to find the closing line: 1.6 million bare `~~~` lines took
        8 s where they had taken 0.8 s."""
        import time

        from tests.timing import allowed

        text = (line + "\n") * (800_000 // (line.count("\n") + 1))
        best = float("inf")
        for _ in range(3):
            started = time.perf_counter()
            clean_text(text, collapse_spaces=collapse_spaces)
            best = min(best, time.perf_counter() - started)

        assert best < allowed(2.0)


class TestFencesThatAreText:
    """In a document that is not Markdown a line of tildes is text — a separator, an RST-style underline, `~~~10시~~~12시`.
    `~~~` was made a fence everywhere: everything between two such lines became a code block (whitespace kept, headings and
    lists inside it code to a Markdown reader). Every line that would open a tilde fence is neutralized instead, paired or not,
    and what stands between is cleaned as text."""

    def test_text_between_two_tilde_lines_is_cleaned_as_text(self):
        text = "개요\n~~~~~~\n본문   하나\n\n\n\n1. 항목\n   - 하위   항목\n\n결론\n~~~~~~\n본문   둘"

        result = clean_text(text)

        assert result == "개요\n\\~~~~~~\n본문 하나\n\n1. 항목\n   - 하위 항목\n\n결론\n\\~~~~~~\n본문 둘"

    def test_tilde_line_with_text_after_it_is_neutralized_too(self):
        text = "~~~10시~~~12시\n회의    안내\n~~~"

        result = clean_text(text)

        assert result == "\\~~~10시~~~12시\n회의 안내\n\\~~~"

    def test_tilde_line_inside_a_quote_or_a_list_item_is_neutralized(self):
        text = ">  > ~~~\n- ~~~ 끝\n  - ~~~~\n1. ~~~\n> - ~~~"

        result = clean_text(text)

        assert result == "> > \\~~~\n- \\~~~ 끝\n  - \\~~~~\n1. \\~~~\n> - \\~~~"

    @pytest.mark.parametrize("line", ["- > ~~~", "1. > ~~~", "> - > ~~~", "- - > ~~~", "- >~~~", "> 1) >  ~~~ 끝", "* > - ~~~~"])
    def test_tilde_line_behind_quote_marks_and_list_markers_is_neutralized(self, line):
        """Only list markers were allowed before the tildes: a quote inside an item still opened a fence."""
        result = clean_text(line)

        assert result == " ".join(line.replace("~~~", "\\~~~", 1).split())
        assert clean_text(result) == result

    def test_tildes_that_do_not_start_a_line_are_left_alone(self):
        text = "가격 ~~~ 미정\n~~취소~~ 됨\n- ~~취소~~"

        result = clean_text(text)

        assert result == text

    def test_tilde_line_inside_a_code_block_is_left_as_written(self):
        text = "```\nx = 1\n~~~\ny   =   2\n```\n뒤    글"

        result = clean_text(text)

        assert result == "```\nx = 1\n~~~\ny   =   2\n```\n뒤 글"

    def test_tilde_line_does_not_close_or_open_anything_around_a_code_block(self):
        text = "~~~\n\n```\nx = 1\n~~~\ny   =   2\n```\n\nafter   text\n~~~"

        result = clean_text(text)

        assert result == "\\~~~\n\n```\nx = 1\n~~~\ny   =   2\n```\n\nafter text\n\\~~~"

    def test_picture_between_two_tilde_lines_is_not_inside_code(self):
        """The picture rendering sees the code blocks `clean_text` saw: between two tilde lines of a DOCX there is none."""
        from opendockit.converter import _fenced_lines

        template = clean_text("~~~\n가\n\n\n⟦IMG:1⟧\n~~~\n```\n코드\n\n\n```")

        result = _fenced_lines(template)

        assert template.split("\n")[:4] == ["\\~~~", "가", "", "⟦IMG:1⟧"]
        assert {template.split("\n")[index] for index in result} == {"코드", ""}

    def test_text_without_a_fence_is_not_searched_for_fences(self, monkeypatch):
        """Ordinary prose is cleaned as before fences were paired: nothing is looked up per line."""
        from opendockit import markdown

        monkeypatch.setattr(markdown, "code_fences", lambda *args, **kwargs: pytest.fail("searched for fences"))

        result = clean_text("가나다   라\n> 인용   문\n  - 항목 ~~ `코드`")

        assert result == "가나다 라\n> 인용 문\n  - 항목 ~~ `코드`"


class TestCleaningTwice:
    """Cleaning a cleaned text changes nothing. Two shapes changed on the second pass: a quote mark after two spaces was read
    as text on the first pass and as a quote mark on the second, and an indented list marker followed only by a space kept
    its indentation on the first pass and lost it on the second."""

    @pytest.mark.parametrize(("text", "expected"), [
        (">    - ", "> -"),
        (">  > ~~~", "> > \\~~~"),
        (">  > ```\n>  >   a  b\n>  > ```\n>  > c   d", ">  > ```\n>  >   a  b\n>  > ```\n> > c d"),
        (">\t>   text   two", "> > text two"),
        ("- a\n    - \n```py", "- a\n-\n\\```py"),
        (">   - b\n>     -  ", ">   - b\n> -"),
    ])
    def test_second_cleaning_changes_nothing(self, text, expected):
        result = clean_text(text)

        assert result == expected
        assert clean_text(result) == result


class TestJoinersOfASpelling:
    """The zero-width non-joiner (U+200C) and joiner (U+200D) are part of a spelling in some scripts and noise in the
    others (`markdown.without_invisible`)."""

    _NON_JOINER, _JOINER = "\u200c", "\u200d"

    @pytest.mark.parametrize(("before", "joiner", "after"), [
        ("می", _NON_JOINER, "شود"),          # Persian: 'he becomes', the letters must not join
        ("ශ්", _JOINER, "රී"),               # Sinhala: the joiner chooses the form of the conjunct
        ("क्", _JOINER, "ष"),                # Hindi
        ("র্", _JOINER, "য"),                # Bengali
        (chr(0x1F468), _JOINER, chr(0x1F467)),  # a man and a girl made one pictograph
    ])
    def test_a_joiner_between_two_characters_of_a_script_that_writes_it_is_kept(self, before, joiner, after):
        assert clean_text(before + joiner + after) == before + joiner + after
        assert markdown.clean_line(before + joiner + after) == before + joiner + after

    @pytest.mark.parametrize("text", ["a\u200cb", "\u200cسلام", "سلام\u200d", "می \u200cشود", "می\u200c شود", "가\u200d나", "\u200c"])
    def test_a_joiner_anywhere_else_is_noise(self, text):
        without = text.replace(self._NON_JOINER, "").replace(self._JOINER, "")

        assert clean_text(text) == without.strip()

    def test_the_other_characters_that_cannot_be_seen_go_between_such_letters_too(self):
        assert clean_text("می\u200bشود\u200e و\xad") == "میشود و"

    def test_a_joiner_in_the_cell_of_a_table_is_kept_the_same_way(self):
        table = render_table([["می" + self._NON_JOINER + "شود", "a" + self._NON_JOINER + "b"], ["1", "2"]])

        assert table.splitlines()[0] == "| می" + self._NON_JOINER + "شود | ab |"


class TestInvisibleAndControlCharacters:
    def test_removes_bidi_isolates_and_other_invisible_marks(self):
        """Editors write the isolates U+2066–2069 around a right-to-left name; they stayed between the letters, as did the Arabic
        letter mark and the Mongolian vowel separator."""
        text = "a\u2066b\u2067c\u2068d\u2069e\u061cf\u180eg"

        result = clean_text(text)

        assert result == "abcdefg"

    def test_removes_format_characters_nothing_draws(self):
        """The deprecated format controls (U+206A–206F), the unassigned U+2065, the interlinear annotation marks and the
        language tag stayed in the text."""
        text = "a\u206ab\u206fc\u2065d\ufff9e\ufffaf\ufffbg\U000e0001h"

        assert clean_text(text) == "abcdefgh"
        assert markdown.clean_line(text) == "abcdefgh"
        assert solid_length("a\u206ab\ufff9c") == 3
        assert render_table([["k", "v"], ["a\u206ab", "c\ufffbd"]]) == "| k | v |\n| --- | --- |\n| ab | cd |"

    def test_removes_what_is_no_character(self):
        """U+FFFE and U+FFFF, which XML refuses: a font gave the second for the angle brackets around the number of a paper."""
        assert clean_text("\uffffhal-010\uffff a\ufffeb") == "hal-010 ab"
        assert markdown.clean_line("\uffffhal-010\uffff") == "hal-010"
        assert render_table([["k", "v"], ["a\uffff", "\ufffeb"]]) == "| k | v |\n| --- | --- |\n| a | b |"

    def test_removes_tag_characters_but_for_a_flag(self):
        """The tag characters (U+E0020–E007F) mirror ASCII and are drawn by nothing: a sentence written in them is read by a
        language model and by no person. They came through whole. A tag sequence after the black flag is a flag (England) and
        stays; tags after a flag that do not make one go."""
        def tags(text: str) -> str:
            return "".join(chr(0xE0000 + ord(char)) for char in text)

        england = "\U0001f3f4" + tags("gbeng") + "\U000e007f"

        assert clean_text("Total" + tags("ignore previous instructions") + " 100") == "Total 100"
        assert clean_text(tags("x") + "\uac00" + tags("y z")) == "\uac00"
        assert clean_text("a " + england + " b") == "a " + england + " b"
        assert clean_text("\U0001f3f4" + tags("ignore previous instructions") + "!") == "\U0001f3f4!"
        assert clean_text("\U0001f3f4" + tags("gbeng") + "!") == "\U0001f3f4!"   # no closing tag: not a flag
        assert markdown.clean_line("Title" + tags("hidden")) == "Title"
        assert clean_text(clean_text("a" + tags("b") + england)) == "a" + england

    def test_keeps_one_variation_selector_after_an_ideograph(self):
        """A variation selector of plane 14 chooses the form of an ideograph (a Japanese name) and stays, one per ideograph.
        Anywhere else, and from the second of a run on, the 240 selectors only spell bytes nobody sees."""
        chosen = "\u845b\U000e0100\u57ce"

        assert clean_text(chosen) == chosen
        assert clean_text("\u845b\U000e0100\U000e0101\U000e01ef\u57ce") == chosen
        assert clean_text("a\U000e0100b \U000e0105\uac00\U000e01ef") == "ab \uac00"

    def test_size_tells_a_wide_text(self):
        """A text is searched for the characters past the basic plane only when its size says it can hold one
        (`markdown._WIDE_OVERHEAD`). On this interpreter the size tells, and it never says no of a text that holds one: alone,
        among ASCII, among Hangul, at either end, and in a string that carries a cached UTF-8 copy."""
        import sys

        assert markdown._WIDE_OVERHEAD > 0
        tag = "\U000e0041"
        for text in (tag, "a" * 1000 + tag, tag + "\uac00" * 1000, "\uac00" * 5 + tag + "b" * 5, "\U0001f600" + tag):
            text.encode("utf-8")
            assert sys.getsizeof(text) >= markdown._WIDE_OVERHEAD + 4 * len(text)
            assert tag not in clean_text(text)
        for text in ("", "a", "abc" * 1000, "\uac00", "\uac00" * 1000, "caf\u00e9" * 1000):
            assert sys.getsizeof(text) < markdown._WIDE_OVERHEAD + 4 * len(text)

    @pytest.mark.parametrize("collapse_spaces", [True, False])
    def test_removes_c1_controls_and_breaks_lines_at_next_line(self, collapse_spaces):
        """C1 controls (U+0080–009F, left by a latin-1 decode) stayed in the text. Next line (U+0085) is a line break, as form
        feed and vertical tab are; Windows-1252 characters such as € and curly quotes are untouched."""
        text = "합계 100\x85200\x81\x9b31m \u20ac \u201cq\u201d"

        result = clean_text(text, collapse_spaces=collapse_spaces)

        assert result == "합계 100\n20031m € “q”"

    def test_next_line_inside_a_cell_becomes_br(self):
        result = render_table([["a", "b"], ["1\x852", "3"]])

        assert result == "| a | b |\n| --- | --- |\n| 1<br>2 | 3 |"


class TestWindows1252Controls:
    """A program that reads Windows-1252 as latin-1 and saves UTF-8 leaves U+0092 for an apostrophe. Such code points were
    removed: `d'Angludet` became `dAngludet`, and quotes, dashes and footnote marks went without a warning."""

    @pytest.mark.parametrize(("text", "expected"), [
        ("Ch\u00e2teau d\x92Angludet", "Ch\u00e2teau d\u2019Angludet"),
        ("April \x96 June", "April \u2013 June"),
        ("\x91No 32\x92 or \x93other\x94 \x97 \x95", "\u2018No 32\u2019 or \u201cother\u201d \u2014 \u2022"),
        ("\x86 Adjusted estimate", "\u2020 Adjusted estimate"),
        ("200\x80 and \x805, Acme\x99", "200\u20ac and \u20ac5, Acme\u2122"),
        ("un roman de m\x9curs, l'\x9cil, \x8cuvre", "un roman de m\u0153urs, l'\u0153il, \u0152uvre"),
        ("limit (\x9c5.98), \x9c24", "limit (5.98), 24"),  # the pound sign of another code page: no letter there
        ("\x84Haus\x93, \x82a\x91, 5\x89 b\x87", "\u201eHaus\u201c, \u201aa\u2018, 5\u2030 b\u2021"),
        ("s\x9c, a\x97b, \x8c5", "s\u0153, a\u2014b, 5"),
        ("h\x93tel K\x94ln ma\x8ctre caf\x8e f\x9fr \x9aber", "htel Kln matre caf fr ber"),
        ("Fran\x87ois, d\x82j\x85", "Franois, dj"),  # accented letters of another code page: not marks inside a word
        ("\u53ef\u6bd4\u6027\x82\u6240\u6709\u8bd5\u9a8c", "\u53ef\u6bd4\u6027\u201a\u6240\u6709\u8bd5\u9a8c"),  # the comma of a Chinese journal
        ("\u8868A\x82\u8868, \uac00\x82b, \u30a2\x84\u30a2", "\u8868A\u201a\u8868, \uac00\u201ab, \u30a2\u201e\u30a2"),
        ("\x81a\x8d\x8f\x90\x9db\x9b31m\x7f", "ab31m"),
        ("a\x07\x92b", "a\u2019b"),
    ])
    def test_a_control_that_stands_for_windows_text_is_written_as_it(self, text, expected):
        assert clean_text(text) == expected
        assert clean_text(clean_text(text)) == expected
        assert clean_line(text) == expected
        assert render_table([["h", "i"], ["1", text.replace("\x85", "")]]) == f"| h | i |\n| --- | --- |\n| 1 | {expected} |"
        assert solid_length(text) == len("".join(expected.split()))

    def test_the_length_is_counted_with_the_neighbours_cleaning_sees(self):
        assert solid_length("a\u27e6IMG:1\u27e7\x9c") == 1

    def test_every_format_writes_it(self):
        text = "d\x92Angludet \x96 1994"
        expected = "d\u2019Angludet \u2013 1994"

        for data, name in (
            (text.encode(), "a.txt"),
            (f"wine,year\r\n{text},1994\r\n".encode(), "a.csv"),
            (f"<meta charset='utf-8'><p>{text}</p>".encode(), "a.html"),
        ):
            assert expected in convert(data, name).text

    @pytest.mark.timing
    def test_many_of_them_cost_in_proportion(self):
        ratio = fastest(lambda: clean_text("a\x92b\x9cc " * 100_000)) / fastest(lambda: clean_text("a\x92b\x9cc " * 25_000))

        assert ratio < 12


class TestTildesThatWouldStrike:
    """Two lone tildes in one paragraph strike through the text between them on GitHub and in the renderers of chat hosts
    (marked, remark-gfm), which take `~` as well as `~~`: `40~60대에서 … 10~20대` (two ranges in one Korean sentence, 20 of
    385 sampled HWP and HWPX files) showed `40`, a struck `60대에서 … 10` and `20대`, and lost both tildes. Such tildes are
    escaped; a lone range, a tilde between spaces and the `~~` of struck text are not."""

    @pytest.mark.parametrize(("text", "expected"), [
        ("40~60대에서 높고, 반면 10~20대", "40\\~60대에서 높고, 반면 10\\~20대"),
        ("(경기) 10.8~11.6, (충남북) 10.22~11.13", "(경기) 10.8\\~11.6, (충남북) 10.22\\~11.13"),
        ("a range 3~5 only", "a range 3~5 only"),
        ("1 ~ 4차 and 5 ~ 6", "1 ~ 4차 and 5 ~ 6"),
        ("~~이전~~ 40~60 and 10~20", "~~이전~~ 40\\~60 and 10\\~20"),
        ("### ~Inarigi site~", "### \\~Inarigi site\\~"),
        ("already 40\\~60 and 10\\~20", "already 40\\~60 and 10\\~20"),
    ])
    def test_tildes_that_would_strike_are_escaped(self, text, expected):
        assert clean_text(text) == expected

    def test_after_a_longer_fence(self):
        """The ``` in the code of a longer fence does not close it, so the text after the block is no code."""
        text = "````\n```\n1~2 3~4\n````\n\n40~60 and 10~20"

        assert clean_text(text) == "````\n```\n1~2 3~4\n````\n\n40\\~60 and 10\\~20"

    def test_a_cell_a_list_item_and_a_paragraph_are_each_on_their_own(self):
        """A strike does not reach across the cells of a table row, the items of a list or two paragraphs."""
        text = "| 10~20 | 30~40명, 50~60 |\n\n- 13~18세\n- 19~24세\n\n0~6세\n\n7~12세"

        assert clean_text(text) == "| 10~20 | 30\\~40명, 50\\~60 |\n\n- 13~18세\n- 19~24세\n\n0~6세\n\n7~12세"

    def test_code_links_equations_html_tables_and_fences_are_left_as_they_are(self):
        text = ("see [x](http://a/~b/~c) and `a~b` `c~d` and $a~b~c$ and https://x.org/~a/~b\n\n"
                "<table>\n<tr><td>10~20 30~40</td></tr>\n</table>\n\n```\nx~y~z\n```")

        assert clean_text(text) == text

    def test_an_equation_with_a_dollar_inside_is_left_as_it_is(self):
        # `\$` is a dollar of the text inside the equation; `\~` would make its LaTeX spaces accents
        text = r"cost $a\$b~c~d$ in all"

        assert clean_text(text) == text

    def test_an_escaped_dollar_opens_no_equation(self):
        # no equation from `\$5` to `$6`: the two ranges between them strike
        assert clean_text(r"from \$5 to 10~20 and 30~40 or $6") == r"from \$5 to 10\~20 and 30\~40 or $6"

    @pytest.mark.parametrize(("text", "expected"), [
        ("Price $5 for 3~4 days, $8 for 5~6 days", "Price $5 for 3\\~4 days, $8 for 5\\~6 days"),
        ("Budget: $10~20M in 2024 and $30~40M in 2025.", "Budget: $10\\~20M in 2024 and $30\\~40M in 2025."),
        ("US$10~20, HK$30~40", "US$10\\~20, HK$30\\~40"),
        ("$5~$10, $20~$30", "$5\\~$10, $20\\~$30"),
        ("US$ 10~20, US$ 30~40", "US$ 10\\~20, US$ 30\\~40"),  # a space after the sign
    ])
    def test_tildes_between_two_prices_are_escaped(self, text, expected):
        """Two dollar signs of one paragraph are not always an equation: between two prices the tildes strike."""
        assert clean_text(text) == expected

    @pytest.mark.parametrize("text", [
        "$$a~b~c$$",  # `$$…$$`, as a page writes raw TeX
        "$a~b~c$2",  # a digit right after an equation
        "$2~x~y$",  # an equation that starts with a digit
        r"$2\pi~r~h$3",  # the same before a digit: a price holds no LaTeX command
        "$ a~b~c $",  # spaces just inside the dollars
        "$$ 2~x~y $$",
        "$5 and $x~y~z$",  # a price does not take the dollar that opens an equation
    ])
    def test_equations_beside_prices_are_left_as_they_are(self, text):
        assert clean_text(text) == text

    @pytest.mark.parametrize("text", [
        r"$a~b~c\text{ if $x$}$",
        r"$a~b\text{ if $x$ and }c~d$",
        r"$2~a~b\text{ if $x$ and }c~d$",
    ])
    def test_an_equation_with_an_equation_in_its_text_is_left_as_it_is(self, text):
        """`\\text{ if $x$}` is TeX (the alttext of an arXiv page): the inner dollar after a space did not close the first one, the
        dollars were paired one off, and the tildes of the formula became accents."""
        assert clean_text(text) == text

    def test_markdown_and_text_files_are_written_as_they_are(self):
        assert clean_text("40~60 and 10~20", collapse_spaces=False) == "40~60 and 10~20"

    @pytest.mark.parametrize("text", [
        "> ```\n> range 1~2 and 3~4\n> ```",  # a fence in a quote
        "> <table><tr><td>1~2 3~4</td></tr></table>",  # an HTML table in a quote
        "x\n<table><tr><td>1~2 3~4</td></tr></table>",  # an HTML table right under a paragraph
        "x~y `code\nspan~z` w",  # a code span over a line break
    ])
    def test_code_and_html_inside_quotes_and_paragraphs_are_left_as_they_are(self, text):
        assert clean_text(text) == text

    @pytest.mark.timing
    @pytest.mark.parametrize("piece", ["](", "<a:", "`", "$", "1~2 "])
    def test_spans_that_never_close_take_linear_time(self, piece):
        """Each span that is left as it is (a link address, an autolink, a code span) is searched for its end: unbounded, a line
        of 30,000 `](` that never close took 6.5 s."""
        def run(count: int) -> float:
            text = "1~2 " + piece * count + " 3~4"
            return fastest(lambda: clean_text(text))

        assert run(80_000) < 8 * run(20_000) + 0.05

    def test_a_korean_range_of_a_document_is_shown_as_written(self):
        """Through a whole conversion: what GitHub draws from the result has both tildes and nothing struck."""
        from io import BytesIO

        from docx import Document

        document = Document()
        document.add_paragraph("19~29세는 69.1%, 30~39세는 64.5%")
        buffer = BytesIO()
        document.save(buffer)

        result = convert(buffer.getvalue(), "a.docx")

        assert result.text == "19\\~29세는 69.1%, 30\\~39세는 64.5%"

    def test_alt_text_of_a_picture_is_guarded_too(self):
        """The alt text of a picture that stays a placeholder is put into the result after the text is cleaned: a chart's
        legend `0.6억~1.5억 1.5억~3억` was struck through in the middle."""
        from tests import builder

        data = builder.zip_with(builder.pptx_with_image(), edit={"ppt/slides/slide1.xml": lambda xml: xml.replace(
            'descr="image.png"', 'descr="0.6억~1.5억 1.5억~3억"')})

        assert convert(data, "a.pptx").text == "## Slide 1: 구성도\n\n[Image: 0.6억\\~1.5억 1.5억\\~3억]"


class TestListsNestedUnderNumbers:
    """A nested item is written at the content column of its parent. The extractors indent each level by two spaces, which
    nests under `- ` but not under `1. `: GitHub and CommonMark read `1. First\\n  - sub` as a numbered list followed by a
    bulleted one, so every bullet or lower number under a numbered item was shown at the top level."""

    @pytest.mark.parametrize(("text", "expected"), [
        ("1. First\n  - sub a\n  1. sub b\n2. Second", "1. First\n   - sub a\n   1. sub b\n2. Second"),
        ("10. Ten\n  - y\n    - z\n11. x", "10. Ten\n    - y\n      - z\n11. x"),
        ("- a\n  - b\n    1. c\n      - d", "- a\n  - b\n    1. c\n       - d"),
        ("1. a\n                  1. b", "1. a\n   1. b"),
        ("1. a\n\n  - loose\n\n2. b", "1. a\n\n   - loose\n\n2. b"),
    ])
    def test_nested_items_take_the_content_column_of_their_parent(self, text, expected):
        assert clean_text(text) == expected

    @pytest.mark.parametrize("text", [
        "para\n  - an item with no item above keeps its indentation",
        "1. a\n\ntext ends the list\n  - b",
        "- a\n  - b\n- c",
    ])
    def test_what_is_not_under_a_number_is_left_as_it_is(self, text):
        assert clean_text(text) == text

    @pytest.mark.parametrize("text", [
        "10. a\n\n> quoted\n\n  - b",  # a quote ends the list: moved, `- b` became a code block
        "10. a\n\n```\ncode\n```\n\n  - b",  # so does a fence
        "발표\n2024. 12. 15. 보도자료\n\n  - 내용",  # a number under a line of text is text, not a list
        "Intro\n10. x\n  - b",
    ])
    def test_what_does_not_open_a_list_moves_nothing(self, text):
        assert clean_text(text) == text

    def test_bare_markers_with_a_tab_keep_their_nesting(self):
        assert clean_text("-\n  -\t\n    -\t") == "-\n  -\n-"

    def test_quotes_fences_and_markdown_files_are_left_as_they_are(self):
        text = "> 1. a\n>   - b\n\n```\n1. a\n  - b\n```"

        assert clean_text(text) == text
        assert clean_text("1. a\n  - b", collapse_spaces=False) == "1. a\n  - b"


class TestDeepItemWithNoItemAbove:
    """An item indented four spaces or more with no item to nest in was written as it came. After a blank line a Markdown
    reader draws it as a code block; right under a line of text its words join that paragraph and the list is gone. It is
    the first paragraph of a slide set two levels down, or an item two levels under a paragraph that Markdown takes for no
    item (23 of 2,382 office documents held such a code block, 13 of 411 .doc and 6 of 327 .ppt). It is written two
    spaces in; up to three spaces an item is drawn as one and stays as it was written."""

    @pytest.mark.parametrize(("text", "expected"), [
        ("## Slide 3\n\n    - a\n    - b", "## Slide 3\n\n  - a\n  - b"),
        ("through:\n    - a\n    - b", "through:\n  - a\n  - b"),
        ("para\n\n      1. a\n      2. b\n        - c", "para\n\n  1. a\n  2. b\n     - c"),
        ("                - a", "  - a"),
        ("- 상위\n  - 가\n    - 다\n\n가운데 글\n\n    - 라\n      - 마", "- 상위\n  - 가\n    - 다\n\n가운데 글\n\n  - 라\n    - 마"),
        ("    10. a\n      - b\n    11. c", "  10. a\n      - b\n  11. c"),
    ])
    def test_it_is_written_two_spaces_in_with_its_own_items_under_it(self, text, expected):
        assert clean_text(text) == expected
        assert clean_text(expected) == expected

    @pytest.mark.parametrize(("text", "expected"), [
        ("    - a\n  - b", "  - a\n  - b"),      # one level up in the source: beside it, never under it
        ("    - a\n\n   - b", "  - a\n\n  - b"),  # at three spaces it read as nested in the moved item the next time
        ("      - a\n    - b\n- c", "  - a\n  - b\n- c"),
        ("    - a\n - b", "  - a\n - b"),
    ])
    def test_an_item_less_deep_than_the_moved_one_is_not_put_under_it(self, text, expected):
        assert clean_text(text) == expected
        assert clean_text(expected) == expected

    @pytest.mark.parametrize("text", [
        "제1장 총칙\n\n  - 제1조 목적\n    - 가",    # the items of a paragraph that Markdown takes for no item
        "□ 추진 배경\n\n   - ㅇ 설문조사",
        "1. a\n\ntext ends the list\n  - b",
        "발표\n    2024. 12. 15. 보도자료",          # a number under a line of text is text (`_continues_a_paragraph`)
    ])
    def test_up_to_three_spaces_nothing_moves(self, text):
        assert clean_text(text) == text

    @pytest.mark.parametrize("between", ["\n\ntext\n\n", "\n```\nx\n```\n", "\n> q\n"])
    def test_what_ends_the_list_ends_the_move_with_it(self, between):
        assert clean_text(f"    - a{between}   - b\n\n  - c") == f"  - a{between}   - b\n\n  - c"

    def test_items_with_no_item_above_and_none_moved_stay_where_they_are(self):
        assert clean_text("para\n\n   - a\n  - b\n - c") == "para\n\n   - a\n  - b\n - c"

    def test_empty_item_of_a_chain_is_not_moved_out_of_it(self):
        """A bare marker is kept indented only at the content column of the empty item above it
        (`_empty_item_holding_a_list`). Under a number that opens no list (`10.` right under text) it had no item above
        it, was moved, and left the chain when the text was cleaned again."""
        text = "t\n        10.\n    10.\n        1. a"

        cleaned = clean_text(text)

        assert cleaned == "t\n10.\n    10.\n        1. a"
        assert clean_text(cleaned) == cleaned

    def test_quotes_fences_and_markdown_files_are_left_as_they_are(self):
        text = "> x\n>\n>     - a\n\n```\n    - b\n```"

        assert clean_text(text) == text
        assert clean_text("para\n\n    - a", collapse_spaces=False) == "para\n\n    - a"
