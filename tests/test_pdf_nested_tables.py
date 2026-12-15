"""Tables inside PDF tables: an inner table in an outer cell detected as one table with the outer table, or separately."""


import pytest

from opendockit import ConvertOptions, convert
from tests.test_pdf import _FONT, _korean_pdf


_SCHOOLS = [["기간", "학교명", "전공", "구분"], ["2009~2015", "한국대학교", "컴퓨터공학", "졸업"],
            ["2015~2017", "한국대학교 대학원", "인공지능", "석사"]]
_JOBS = [["기간", "회사명", "직위", "담당업무"], ["2017~2020", "(주)가나다", "연구원", "추천 시스템 개발"],
         ["2020~현재", "(주)라마바", "선임", "검색 품질 개선"]]


def _resume_pdf(inset: tuple[float, float, float, float], open_last_row: bool = False, note: str = "") -> bytes:
    """Résumé-style outer table (name and contact rows + inner tables inside the '학력' and '경력' cells). `inset` is how far
    the inner table is set in from the outer cell (left, top, right, bottom). With right 0 the vertical lines of the inner
    table touch the outer border and both are detected as one table. `open_last_row` leaves out the line under the last
    row of the inner table (the inner table is only partly detected). `note` is a line written inside the outer cell,
    below the inner table."""
    def draw(pdf, index):
        xs = [50, 130, 290, 370, 545]
        ys = [780, 758, 736, 666, 596]
        pdf.setLineWidth(0.6)
        for y in ys:
            pdf.line(xs[0], y, xs[-1], y)
        for x in (xs[0], xs[1], xs[-1]):
            pdf.line(x, ys[0], x, ys[-1])
        for x in xs[2:4]:
            pdf.line(x, ys[0], x, ys[2])
        pdf.setFont(_FONT, 10)
        for row, values in enumerate([["성명", "홍길동", "생년월일", "1990. 1. 1."], ["연락처", "010-1234-5678", "이메일", "hong@example.com"]]):
            for column, value in enumerate(values):
                pdf.drawString(xs[column] + 5, ys[row] - 15, value)

        left, top, right, bottom = inset
        for number, (label, rows) in enumerate([("학력", _SCHOOLS), ("경력", _JOBS)]):
            outer_top, outer_bottom = ys[2 + number], ys[3 + number]
            pdf.setFont(_FONT, 10)
            pdf.drawString(xs[0] + 5, (outer_top + outer_bottom) / 2 - 4, label)
            x0, x1, y0, y1 = xs[1] + left, xs[-1] - right, outer_top - top, outer_bottom + bottom
            height = (y0 - y1) / len(rows)
            columns = [x0 + (x1 - x0) * share for share in (0, 0.25, 0.55, 0.75, 1)]
            pdf.setLineWidth(0.4)
            for line in range(len(rows) + (0 if open_last_row else 1)):
                pdf.line(x0, y0 - line * height, x1, y0 - line * height)
            for x in columns:
                pdf.line(x, y0, x, y0 - height * (len(rows) - (1 if open_last_row else 0)))
            pdf.setFont(_FONT, 9)
            if note:
                pdf.drawString(x0, outer_bottom + 4, note)
            for row, values in enumerate(rows):
                for column, value in enumerate(values):
                    pdf.drawString(columns[column] + 3, y0 - (row + 1) * height + 6, value)

    return _korean_pdf(draw)


class TestNestedTables:
    def test_inner_table_caught_as_cells_of_the_outer_table_is_not_repeated(self):
        """When the inner table touches the outer border, pdfplumber returns the outer cell (the cell holding the whole inner
        table) and the inner cells as one table. The outer cell was taken for a vertical merge, so the whole text of the
        inner table was repeated on every inner row (LibreOffice résumé, 430 → 1,196 characters)."""
        result = convert(_resume_pdf((5, 14, 0, 0)), "a.pdf", ConvertOptions(page_markers=False))

        assert result.text.count("한국대학교 대학원") == 1
        assert result.text.count("검색 품질 개선") == 1
        rows = [line for line in result.text.splitlines() if line.startswith("|")]
        assert any(row.startswith("| 학력 |") and "2009~2015" in row and "컴퓨터공학" in row for row in rows)
        assert any(row.startswith("| 경력 |") and "2020~현재" in row and "검색 품질 개선" in row for row in rows)

    def test_inner_table_found_apart_keeps_the_outer_label_on_its_rows(self):
        """When the inner table was detected separately, the outer table was discarded as 'a box holding another table', so
        '성명' and '홍길동' were scattered as paragraphs and '학력' came apart from its table. The outer table is kept and the
        rows of the inner table are spread out in place of the outer cell."""
        result = convert(_resume_pdf((6, 6, 6, 6)), "a.pdf", ConvertOptions(page_markers=False))

        assert "| 성명 | 홍길동 | 생년월일 | 1990. 1. 1. |" in result.text
        assert "| 학력 | 2015~2017 | 한국대학교 대학원 | 인공지능 | 석사 |" in result.text
        assert "| 경력 | 기간 | 회사명 | 직위 | 담당업무 |" in result.text
        assert result.text.count("검색 품질 개선") == 1

    def test_inner_table_found_only_in_part_is_kept_as_the_outer_cell_text(self):
        """When only some rows of the inner table are detected as a table, the inner table is not used and the content stays
        as the text of the outer cell — the undetected rows used to be scattered as paragraphs."""
        result = convert(_resume_pdf((6, 6, 6, 6), open_last_row=True), "a.pdf", ConvertOptions(page_markers=False))

        assert result.text.count("2015~2017") == 1
        row = next(line for line in result.text.splitlines() if line.startswith("<tr><td>학력</td>"))
        assert "2009~2015" in row and "2015~2017 한국대학교 대학원 인공지능 석사" in row

    def test_unit_line_under_the_inner_table_becomes_a_row_after_it(self):
        """A '(단위: 천원)' line below the inner table inside the outer cell means the inner table does not hold all of the
        cell's text; the table structure must not be lost because of it."""
        result = convert(_resume_pdf((6, 6, 6, 16), note="(단위: 천원)"), "a.pdf", ConvertOptions(page_markers=False))

        assert ("| 학력 | 2015~2017 | 한국대학교 대학원 | 인공지능 | 석사 |\n| 학력 | (단위: 천원) | | | |\n"
                "| 경력 | 기간 | 회사명 | 직위 | 담당업무 |") in result.text

    def test_columns_right_of_the_inner_table_stay_aligned(self):
        """When the cell holding the inner table is in the middle of the row, the rows of the outer table were only padded at
        their ends, so the remarks column ('비고1', '비고3') went under the inner table's second column while '비고2' stood
        at the far right. Every other row gets empty cells where the inner table is wider than its cell."""
        def draw(pdf, index):
            xs, ys = [50, 130, 400, 545], [780, 758, 736, 666, 644]
            pdf.setLineWidth(0.6)
            for y in ys:
                pdf.line(xs[0], y, xs[-1], y)
            for x in xs:
                pdf.line(x, ys[0], x, ys[-1])
            pdf.setFont(_FONT, 10)
            for row, values in {0: ["구분", "내용", "비고"], 1: ["성명", "홍길동", "비고1"], 3: ["연락처", "010-1234", "비고3"]}.items():
                for column, value in enumerate(values):
                    pdf.drawString(xs[column] + 5, ys[row] - 15, value)
            pdf.drawString(xs[0] + 5, 697, "학력")
            pdf.drawString(xs[2] + 5, 697, "비고2")
            x0, x1, y0, y1 = xs[1] + 6, xs[2] - 6, ys[2] - 6, ys[3] + 6
            height, columns = (y0 - y1) / 3, [x0, x0 + 80, x0 + 170, x1]
            pdf.setLineWidth(0.4)
            for line in range(4):
                pdf.line(x0, y0 - line * height, x1, y0 - line * height)
            for x in columns:
                pdf.line(x, y0, x, y1)
            pdf.setFont(_FONT, 9)
            for row, values in enumerate([["기간", "학교명", "전공"], ["2009", "한국대", "컴공"], ["2015", "대학원", "AI"]]):
                for column, value in enumerate(values):
                    pdf.drawString(columns[column] + 3, y0 - (row + 1) * height + 6, value)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == ("| 구분 | 내용 | | | 비고 |\n| --- | --- | --- | --- | --- |\n| 성명 | 홍길동 | | | 비고1 |\n"
                        "| 학력 | 기간 | 학교명 | 전공 | 비고2 |\n| 학력 | 2009 | 한국대 | 컴공 | 비고2 |\n"
                        "| 학력 | 2015 | 대학원 | AI | 비고2 |\n| 연락처 | 010-1234 | | | 비고3 |")

    def test_holders_of_different_widths_keep_the_columns_aligned(self):
        """A cell over column 1 holding a 3-column table and, below it, a cell over columns 1–2 holding a 4-column table: the
        columns right of both stay under their header, and the table has 6 columns (columns left empty in every row by the
        widening are dropped by `render_table`)."""
        def inner(pdf, x0, x1, y0, y1, rows):
            height, step = (y0 - y1) / len(rows), (x1 - x0) / len(rows[0])
            pdf.setLineWidth(0.4)
            for line in range(len(rows) + 1):
                pdf.line(x0, y0 - line * height, x1, y0 - line * height)
            for column in range(len(rows[0]) + 1):
                pdf.line(x0 + column * step, y0, x0 + column * step, y1)
            pdf.setFont(_FONT, 8)
            for row, values in enumerate(rows):
                for column, value in enumerate(values):
                    pdf.drawString(x0 + column * step + 2, y0 - (row + 1) * height + 4, value)

        def draw(pdf, index):
            xs, ys = [40, 100, 300, 420, 550], [780, 758, 690, 622, 600]
            pdf.setLineWidth(0.6)
            for y in ys:
                pdf.line(xs[0], y, xs[-1], y)
            for x in (xs[0], xs[1], xs[3], xs[4]):
                pdf.line(x, ys[0], x, ys[-1])
            pdf.line(xs[2], ys[0], xs[2], ys[2])  # the third row merges columns 1 and 2
            pdf.line(xs[2], ys[3], xs[2], ys[4])
            pdf.setFont(_FONT, 10)
            for row, values in {0: ["구분", "내용", "기간", "비고"], 3: ["연락처", "010-1234", "상시", "비고4"]}.items():
                for column, value in enumerate(values):
                    pdf.drawString(xs[column] + 4, ys[row] - 15, value)
            pdf.drawString(xs[0] + 4, 720, "학력")
            pdf.drawString(xs[2] + 4, 720, "4년")
            pdf.drawString(xs[3] + 4, 720, "비고2")
            pdf.drawString(xs[0] + 4, 652, "경력")
            pdf.drawString(xs[3] + 4, 652, "비고3")
            inner(pdf, xs[1] + 5, xs[2] - 5, ys[1] - 6, ys[2] + 6, [["학교", "전공", "학위"], ["한국대", "컴공", "학사"]])
            inner(pdf, xs[1] + 5, xs[3] - 5, ys[2] - 6, ys[3] + 6,
                  [["회사", "직위", "업무", "연도"], ["가나다", "선임", "검색", "2020"]])

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == ("| 구분 | 내용 | | | 기간 | 비고 |\n| --- | --- | --- | --- | --- | --- |\n"
                        "| 학력 | 학교 | 전공 | 학위 | 4년 | 비고2 |\n| 학력 | 한국대 | 컴공 | 학사 | 4년 | 비고2 |\n"
                        "| 경력 | 회사 | 직위 | 업무 | 연도 | 비고3 |\n| 경력 | 가나다 | 선임 | 검색 | 2020 | 비고3 |\n"
                        "| 연락처 | 010-1234 | | | 상시 | 비고4 |")


class TestOverlappingCells:
    """Two ruled cells that overlap (a box drawn inside a cell, sharing two of its edges) both took every character in their
    overlap, so the text in the box was written twice (a block of 1,355 characters in a web PDF; 26 of 1,780 sampled PDFs
    repeated text so). The smaller cell keeps it."""

    def test_text_of_a_box_inside_a_cell_is_written_once(self):
        def draw(pdf, index):
            pdf.setLineWidth(0.6)
            pdf.rect(50, 500, 200, 200)
            pdf.rect(250, 500, 300, 200)
            pdf.rect(280, 500, 270, 180)
            pdf.setFont(_FONT, 10)
            pdf.drawString(60, 600, "Label")
            pdf.drawString(290, 600, "Did you know the department helps")
            pdf.drawString(290, 585, "every family in the county?")

        text = convert(_korean_pdf(draw), "a.pdf").text

        assert text.count("Did you know the department helps") == 1
        assert "every family in the county?" in text and "Label" in text

    def test_a_sliver_over_a_word_takes_none_of_it(self):
        """A thin box drawn over the end of a line, inside a larger cell, holds the last letter of a word: taken from the larger
        cell, `cultural` was written `cultura` (a Brazilian report)."""
        line = "identidade cultural e a diversidade"

        def draw(pdf, index):
            end = 60 + pdf.stringWidth("identidade cultural", _FONT, 10)
            pdf.setLineWidth(0.6)
            pdf.rect(50, 500, 200, 200)
            pdf.rect(250, 500, 300, 200)
            pdf.rect(end - 3, 590, 250 - (end - 3), 110)
            pdf.setFont(_FONT, 10)
            pdf.drawString(60, 600, line)
            pdf.drawString(260, 600, "Other")

        text = convert(_korean_pdf(draw), "a.pdf").text

        assert "cultural" in text

    @pytest.mark.parametrize(("boxes", "expected"), [
        ([(0, 0, 10, 10), (10, 0, 20, 10), (0, 10, 10, 20), (10, 10, 20, 20)], False),  # a grid: the cells touch
        ([(0, 0, 30, 30), (5, 5, 30, 30), (30, 0, 40, 30)], True),  # a box inside a cell, sharing two edges
        ([(0, 0, 10, 100), (5, 40, 15, 50), (0, 100, 10, 110)], True),  # across a column, under the cell above it
        ([(0, 0, 10, 10), (9.5, 0, 20, 10)], False),  # half a point: rules that do not quite meet
    ])
    def test_cells_that_overlap_are_found(self, boxes, expected):
        from opendockit.extractors._pdf_cell_text import _any_overlap

        assert _any_overlap(boxes) is expected
        assert _any_overlap(list(reversed(boxes))) is expected
