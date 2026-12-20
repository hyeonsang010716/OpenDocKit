"""Encoding detection for TXT/MD, and HTML conversion."""

import base64
import codecs
import time
import tracemalloc
import unicodedata

import pytest

from opendockit import ConvertOptions, DocumentFormat, convert
from opendockit.extractors._encoding import _declared_though_damaged, decode_text
from tests.timing import allowed, fastest


class TestDecodeText:
    @pytest.mark.parametrize(
        ("data", "encoding"),
        [
            ("한글 문서".encode(), "utf-8"),
            ("한글 문서".encode("utf-8-sig"), "utf-8-sig"),
            ("한글 문서".encode("utf-16"), "utf-16"),
            ("한글 문서입니다. 인코딩 판별".encode("cp949"), "cp949"),
        ],
    )
    def test_decodes_common_korean_encodings(self, data, encoding):
        text, detected = decode_text(data)

        assert "한글 문서" in text
        assert detected == encoding

    @pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
    def test_decodes_utf16_without_bom(self, encoding):
        """UTF-16 text saved without a BOM by Windows tools was rejected as 'binary' because of its NUL bytes."""
        data = "한글 메모 2026\n둘째 줄".encode(encoding)

        result = convert(data, "memo.txt")

        assert result.format is DocumentFormat.TEXT
        assert result.text == "한글 메모 2026\n둘째 줄"
        assert result.metadata["encoding"] == encoding

    def test_short_cp949_is_not_misread_as_other_cjk_codec(self):
        """A statistical detector easily mistakes short CP949 for another East Asian codec."""
        text, _ = decode_text("가나".encode("cp949"))

        assert text == "가나"


class TestTextAndMarkdown:
    def test_markdown_keeps_code_indentation(self):
        data = "# 제목\n\n```python\ndef f():\n    return 1\n```\n".encode()

        result = convert(data, "readme.md")

        assert result.format is DocumentFormat.MARKDOWN
        assert "    return 1" in result.text

    def test_text_normalizes_newlines_and_blank_runs(self):
        result = convert("첫 줄\r\n\r\n\r\n\r\n둘째 줄  \r\n".encode(), "memo.txt")

        assert result.text == "첫 줄\n\n둘째 줄"


class TestHtml:
    @pytest.fixture(scope="class")
    @classmethod
    def result(cls):
        html = """
        <html><head><title>공지</title><style>p{}</style><script>alert(1)</script></head>
        <body>
          <nav hidden>숨은 메뉴</nav>
          <h1>안내</h1>
          <p>첫   문단<br>둘째 줄</p>
          <div style="display:none">안 보이는 글</div>
          <ul><li>하나<ul><li>하위</li></ul></li><li>둘</li></ul>
          <ol start="3"><li>셋</li></ol>
          <table>
            <tr><th>분류</th><th>항목</th></tr>
            <tr><td rowspan="2">과일</td><td>사과</td></tr>
            <tr><td>배</td></tr>
          </table>
          <pre>code  keep</pre>
          <!-- 주석 -->
        </body></html>
        """
        return convert(html.encode(), "page.html")

    def test_removes_script_style_hidden_and_comments(self, result):
        for noise in ("alert", "p{}", "숨은 메뉴", "안 보이는 글", "주석"):
            assert noise not in result.text

    def test_renders_headings_paragraphs_and_nested_lists(self, result):
        assert "# 안내\n\n첫 문단\n둘째 줄" in result.text
        assert "- 하나\n  - 하위\n- 둘" in result.text
        assert "3. 셋" in result.text

    def test_expands_rowspan_into_grid(self, result):
        assert "| 분류 | 항목 |\n| --- | --- |\n| 과일 | 사과 |\n| 과일 | 배 |" in result.text

    def test_keeps_pre_block_and_title(self, result):
        assert "```\ncode  keep\n```" in result.text
        assert result.metadata["title"] == "공지"


def test_html_list_item_with_paragraphs_and_code_block_keeps_them_as_blocks():
    """Paragraphs and code blocks inside a list item were merged into one line. In a document with a command block per item, such
    as an installation guide, multi-line commands were joined with spaces into one line (a 6,000-character line in a real
    repository README)."""
    html = ("<ol><li><p>설정 마법사 실행</p><p>프로젝트   루트에서 실행한다:</p><pre>make setup\nmake dev</pre>"
            "<p>끝나면 확인한다.</p></li><li>다음 단계</li></ol>")

    result = convert(html.encode(), "a.html")

    assert result.text == ("1. 설정 마법사 실행\n\n프로젝트 루트에서 실행한다:\n\n```\nmake setup\nmake dev\n```\n\n"
                           "끝나면 확인한다.\n\n2. 다음 단계")


class TestDeepNesting:
    """Finding every descendant and walking up the ancestors of each one was quadratic in the depth: tables nested 20,000 deep
    (300KB) took 59 s, and lists nested 14,000 deep (112KB) were rejected with a recursion limit error after 73 s."""

    @pytest.mark.timing
    def test_deeply_nested_tables_are_read_quickly(self):
        import time

        html = "<table><tr><td>" * 20_000 + "가장 안쪽" + "</td></tr></table>" * 20_000

        started = time.perf_counter()
        result = convert(html.encode(), "a.html")

        assert time.perf_counter() - started < 12
        assert "가장 안쪽" in result.text

    @pytest.mark.timing
    def test_deeply_nested_lists_are_read_quickly_and_folded(self):
        import time

        html = "<ul><li>항목" * 14_000 + "가장 안쪽" + "</li></ul>" * 14_000

        started = time.perf_counter()
        result = convert(html.encode(), "a.html")

        assert time.perf_counter() - started < 5
        assert "가장 안쪽" in result.text
        assert max(len(line) - len(line.lstrip()) for line in result.text.split("\n")) <= 2 * 20


class TestDamagedLegacyKorean:
    """When strict CP949 decoding failed on a single byte, statistical detection took over and all the Hangul was garbled into
    Japanese and Thai characters, without a warning."""

    @pytest.mark.parametrize(
        "data",
        [
            ("안녕하십니까 회의록입니다" * 20).encode("cp949")[:-1],
            "안녕하세요. 회의록입니다.\n".encode("cp949") * 5 + b"\xc9\xa1" + "참석자: 홍길동".encode("cp949"),
        ],
        ids=["cut-last-character", "user-defined-character"],
    )
    def test_is_read_as_korean_with_a_warning(self, data):
        result = convert(data, "회의록.txt")

        assert "회의록입니다" in result.text
        assert result.metadata["encoding"] == "cp949(replaced)"
        assert any("were replaced with �" in warning for warning in result.warnings)

    def test_latin_text_is_not_read_as_korean(self):
        text, encoding = decode_text("Déjà vu, café crème. Ça va? Où êtes-vous?".encode("latin-1") * 20)

        assert "café" in text
        assert not encoding.startswith("cp949")

    def test_guess_from_the_head_is_kept_when_a_later_byte_is_invalid(self):
        """Statistical detection chooses from the first 200KB only. If even one later byte could not be decoded with that encoding,
        the guess was dropped for UTF-8 with replacement, garbling everything including the front."""
        data = "Привет, как дела? Это проверка.\n".encode("cp1251") * 8_000 + b"\x98" + "Конец".encode("cp1251")

        text, encoding = decode_text(data)

        assert text.startswith("Привет, как дела?")
        assert text.endswith("Конец")
        assert encoding.endswith("(replaced)")


class TestTolerantTextDetection:
    def test_utf16_without_bom_keeps_form_feed_and_escape(self):
        """UTF-16 without a BOM was rejected as binary if it had even one control character (page break \\f, ESC)."""
        data = "1쪽 내용\f2쪽 내용 \x1b[0m끝\n".encode("utf-16-le")

        result = convert(data, "memo.txt")

        assert "1쪽 내용" in result.text
        assert "2쪽 내용" in result.text

    def test_utf16_without_bom_with_odd_byte_count(self):
        data = "hello world 안녕하세요\n".encode("utf-16-le") + b"\n"

        result = convert(data, "memo.txt")

        assert result.text == "hello world 안녕하세요"

    @pytest.mark.parametrize(("bom", "encoding"), [(codecs.BOM_UTF32_BE, "utf-32-be"), (codecs.BOM_UTF32_LE, "utf-32-le")],
                             ids=["be", "le"])
    def test_utf32_with_bom_is_text(self, bom, encoding):
        """Text with a UTF-32 BE BOM (`00 00 FE FF`) was rejected as 'binary' (LE passed by chance because its BOM starts with the
        UTF-16 LE BOM). UTF-32 with a BOM is text, like UTF-16."""
        data = bom + "한글 메모 2026\n둘째 줄".encode(encoding)

        result = convert(data, "memo.txt")

        assert result.text == "한글 메모 2026\n둘째 줄"
        assert result.metadata["encoding"] == "utf-32"

    def test_utf32_with_bom_is_decided_by_content_when_the_extension_says_nothing(self):
        data = codecs.BOM_UTF32_BE + "<html><body><p>글</p></body></html>".encode("utf-32-be")

        result = convert(data, None)

        assert result.format is DocumentFormat.HTML
        assert result.text == "글"

    def test_utf32_csv_with_bom_is_a_table(self):
        data = codecs.BOM_UTF32_BE + "지역,값\n서울,1\n".encode("utf-32-be")

        result = convert(data, "a.csv")

        assert result.text == "| 지역 | 값 |\n| --- | --- |\n| 서울 | 1 |"

    def test_page_break_and_vertical_tab_in_text_and_csv_separate_their_neighbours(self):
        """`합계 100\\f200` was joined into `합계 100200`, and the CSV cell `2\\f3` into `23` (`markdown.clean_text`, `_cell_lines`)."""
        text = convert("합계 100\x0c200 이월".encode(), "a.txt")
        table = convert(b"a,b\n1,2\x0c3\n", "a.csv")

        assert text.text == "합계 100\n200 이월"
        assert table.text == "| a | b |\n| --- | --- |\n| 1 | 2<br>3 |"

    def test_utf8_text_with_a_stray_nul_is_text(self):
        """A single NUL byte made the whole UTF-8 text rejected as binary."""
        data = b"hello\x00world " + "안녕하세요. 회의록입니다.\n".encode() * 3

        result = convert(data, "memo.txt")

        assert result.format is DocumentFormat.TEXT
        assert "회의록입니다" in result.text


class TestLegacyTextWithNulBytes:
    """Only UTF-8 tolerated NUL bytes. CP949 text was rejected as binary over a single NUL, and a fixed-width export that pads its
    columns with NULs was rejected whatever its encoding."""

    @pytest.mark.parametrize("filename", ["a.csv", "a.txt", None])
    def test_cp949_text_with_a_stray_nul_is_read(self, filename):
        data = ("이름,금액\n" + "홍길동,1000\n" * 200).encode("cp949") + b"\x00"

        result = convert(data, filename)

        assert result.format is (DocumentFormat.CSV if filename == "a.csv" else DocumentFormat.TEXT)
        assert "홍길동" in result.text
        assert "\x00" not in result.text
        assert result.metadata["encoding"] == "cp949"

    def test_short_cp949_text_with_a_nul_is_not_read_as_utf16(self):
        """Taken two bytes at a time it decodes into printable characters, so it was judged to be UTF-16 without a BOM and the whole
        text was garbled."""
        data = "훔힛좼 남,100\n".encode("cp949")

        result = convert(data[:10] + b"\x00" + data[10:], "memo.txt")

        assert result.text == "훔힛좼 남,100"

    @pytest.mark.parametrize("encoding", ["utf-8", "cp949"])
    def test_nul_padded_fixed_width_export_keeps_its_columns(self, encoding):
        """A fixed-width export that pads its columns with NULs. Just deleting the NULs runs the columns together like '홍길동1000' —
        a run of NULs is kept as the same number of spaces."""
        rows = [("이름", "금액"), ("홍길동", "1000"), ("김철수", "25000")]
        data = b"".join(name.encode(encoding).ljust(12, b"\x00") + amount.encode(encoding).ljust(8, b"\x00") + b"\r\n"
                        for name, amount in rows)

        result = convert(data, "export.txt")

        assert result.format is DocumentFormat.TEXT
        assert "홍길동" in result.text and "1000" in result.text
        assert "홍길동1000" not in result.text
        assert "\x00" not in result.text


class TestLayoutTables:
    def test_layout_table_with_a_nested_data_table_keeps_the_inner_table(self):
        """A data table inside a layout table was merged into one line in a single cell: "이름 점수 홍 90 김 80"."""
        html = ("<table><tr><td><h1>보고서</h1><p>본문</p><table><tr><th>이름</th><th>점수</th></tr>"
                "<tr><td>홍</td><td>90</td></tr><tr><td>김</td><td>80</td></tr></table></td><td>사이드</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "# 보고서\n\n본문\n\n| 이름 | 점수 |\n| --- | --- |\n| 홍 | 90 |\n| 김 | 80 |\n\n사이드"

    def test_data_table_with_rich_cells_stays_a_table(self):
        html = ("<table><tr><th>항목</th><th>설명</th></tr><tr><td>가</td><td><p>첫 문단</p><p>둘째</p></td></tr>"
                "<tr><td>나</td><td><table><tr><td>안쪽 한 줄</td></tr></table></td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text.startswith("| 항목 | 설명 |\n| --- | --- |\n| 가 |")
        assert "| 나 | 안쪽 한 줄 |" in result.text

    @pytest.mark.timing
    def test_deeply_nested_layout_tables_are_read_quickly(self):
        """Layout tables are unfolded into blocks only down to 20 levels; deeper ones are folded into one line (recursion limit)."""
        import time

        html = "<table><tr><td>바깥</td></tr><tr><td>" * 5_000 + "가장 안쪽" + "</td></tr></table>" * 5_000

        started = time.perf_counter()
        result = convert(html.encode(), "a.html")

        assert time.perf_counter() - started < 12
        assert "가장 안쪽" in result.text

    def test_data_table_with_a_small_nested_table_in_one_cell_stays_a_table(self):
        """Unfolding the whole outer table into blocks just because one cell of an infobox (many name | value rows) holds a small
        table scatters the pairing of names and values."""
        rows = "".join(f"<tr><th>항목 {number}</th><td>값 {number}</td></tr>" for number in range(8))
        html = (f"<table>{rows}<tr><th>온도</th><td><table><tr><th>최저</th><th>최고</th></tr>"
                "<tr><td>100</td><td>390</td></tr></table></td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert "| 항목 7 | 값 7 |" in result.text
        assert "| 온도 | 최저 최고 100 390 |" in result.text

    @pytest.mark.parametrize("outer", [
        "<tr><td colspan=2>로고</td></tr><tr><td>메뉴 1<br>메뉴 2</td><td>{body}</td></tr><tr><td colspan=2>Copyright</td></tr>",
        "<tr><td><h3>제목</h3></td></tr><tr><td>작성일 2025-03-02</td></tr><tr><td>{body}</td></tr><tr><td>Copyright</td></tr>",
    ], ids=["menu-body-footer", "single-column"])
    def test_data_table_inside_the_body_cell_of_a_page_layout_keeps_its_rows(self, outer):
        """Groupware notices and HTML mail lay out logo / body / footer with an outer table. The body text was longer than the inner
        table, so the outer table was judged a data table and the inner table was flattened into the single line
        "구분 변경 전 변경 후 식대 10만원 15만원". When the cell holding the inner table has at least half of the outer table's text,
        the outer table is a layout table."""
        body = ("<p>" + "본 공지는 사내 복지 제도 변경에 관한 내용입니다. " * 6 + "</p><table border=1><tr><td>구분</td>"
                "<td>변경 전</td><td>변경 후</td></tr><tr><td>식대</td><td>10만원</td><td>15만원</td></tr></table><p>이상.</p>")
        html = f"<table>{outer.format(body=body)}</table>"

        result = convert(html.encode(), "a.html")

        assert "| 구분 | 변경 전 | 변경 후 |\n| --- | --- | --- |\n| 식대 | 10만원 | 15만원 |\n\n이상." in result.text
        assert result.text.endswith("Copyright")

    def test_body_cell_of_a_mail_layout_whose_table_is_longer_than_its_paragraphs_keeps_the_table(self):
        """In an HTML mail laid out as head (logo | notice number) / body / footer, when the table text in the body cell was longer
        than that cell's paragraphs (but under half of the whole), every layout condition was false and the inner table was flattened
        into the single line "구분 일정 비고 하계 휴가 …". An outer table with only one row of two or more cells has no column
        structure."""
        html = ("<table width=600><tr><td><img src='logo.png' alt=''></td><td>사내공지 2024-07호</td></tr>"
                "<tr><td colspan=2><p><b>[공지] 하계 휴가 및 사무실 이전 안내</b></p><p>임직원 여러분 안녕하십니까. 아래와 같이 안내드립니다.</p>"
                "<table border=1><tr><td>구분</td><td>일정</td><td>비고</td></tr>"
                "<tr><td>하계 휴가</td><td>7/29(월) ~ 8/2(금)</td><td>필수 근무자 제외</td></tr>"
                "<tr><td>사무실 이전</td><td>8/10(토)</td><td>판교 → 강남 (4층)</td></tr>"
                "<tr><td>비용 정산</td><td>~ 8/16(금)</td><td>1인 최대 300,000원</td></tr></table>"
                "<p>문의: 총무팀 김OO 대리 (☎ 02-123-4567)</p></td></tr>"
                "<tr><td colspan=2>본 메일은 발신 전용입니다.</td></tr></table>")

        result = convert(html.encode(), "mail.html")

        assert result.text == ("사내공지 2024-07호\n\n[공지] 하계 휴가 및 사무실 이전 안내\n\n임직원 여러분 안녕하십니까. 아래와 같이 안내드립니다.\n\n"
                               "| 구분 | 일정 | 비고 |\n| --- | --- | --- |\n| 하계 휴가 | 7/29(월) ~ 8/2(금) | 필수 근무자 제외 |\n"
                               "| 사무실 이전 | 8/10(토) | 판교 → 강남 (4층) |\n| 비용 정산 | ~ 8/16(금) | 1인 최대 300,000원 |\n\n"
                               "문의: 총무팀 김OO 대리 (☎ 02-123-4567)\n\n본 메일은 발신 전용입니다.")

    def test_form_whose_rows_pair_names_with_values_stays_a_table_around_its_body_table(self):
        """A form with several name | value rows, such as an approval request, is a data table even when its body cell has more than
        half of the text and the inner table is longer than that cell's paragraphs. Unfolding it as a layout scatters the pairing of
        '문서번호' and '재무-2024-0312'."""
        html = ("<table><tr><th colspan=2>지 출 품 의 서</th></tr><tr><th>문서번호</th><td>재무-2024-0312</td></tr>"
                "<tr><th>기안일자</th><td>2024-03-12</td></tr><tr><td colspan=2><p>1. 목적: 2분기 사무용품 일괄 구매</p>"
                "<table><tr><th>품목</th><th>수량</th><th>금액</th></tr><tr><td>A4 용지</td><td>50</td><td>1,250,000</td></tr>"
                "<tr><td>토너</td><td>10</td><td>890,000</td></tr></table></td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert "<tr><td>문서번호</td><td>재무-2024-0312</td></tr>" in result.text

    def test_tables_inside_the_cells_of_an_html_form_keep_their_rows_and_columns(self):
        """When the outer form is already an HTML table (horizontal spans), the approval box and item table inside its cells are kept
        as one-line HTML tables. They were flattened into the single line "품목 수량 단가 금액 A4 용지 50 …", so one could not tell
        which column the '합계' value belonged to. The same shape as `TableGrid.embed` of HWP, HWPX and DOCX."""
        html = ("<table border=1><tr><td colspan=2><b>지 출 품 의 서</b></td><td rowspan=3><table><tr><th>담당</th><th>팀장</th>"
                "</tr><tr><td>홍길동</td><td>(전결)</td></tr></table></td></tr><tr><th>문서번호</th><td>재무-2024-0312</td></tr>"
                "<tr><th>기안일자</th><td>2024-03-12</td></tr><tr><td colspan=3><p>1. 목적: 사무용품 구매</p><table border=1>"
                "<tr><th>품목</th><th>수량</th><th>금액</th></tr><tr><td>A4 용지</td><td>50</td><td>1,250,000</td></tr>"
                "<tr><td colspan=2>합계</td><td>1,250,000</td></tr></table><p>2. 지급: 법인카드</p></td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == (
            "<table>\n"
            '<tr><th colspan="2">지 출 품 의 서</th><th rowspan="3"><table><tr><th>담당</th><th>팀장</th></tr>'
            "<tr><td>홍길동</td><td>(전결)</td></tr></table></th></tr>\n"
            "<tr><td>문서번호</td><td>재무-2024-0312</td></tr>\n"
            "<tr><td>기안일자</td><td>2024-03-12</td></tr>\n"
            '<tr><td colspan="3">1. 목적: 사무용품 구매<br><table><tr><th>품목</th><th>수량</th><th>금액</th></tr>'
            '<tr><td>A4 용지</td><td>50</td><td>1,250,000</td></tr><tr><td colspan="2">합계</td><td>1,250,000</td></tr>'
            "</table><br>2. 지급: 법인카드</td></tr>\n"
            "</table>")

    def test_data_table_whose_large_cell_is_mostly_a_nested_table_stays_a_table(self):
        """Unfolding as a layout a data table with a large cell holding one line of description + a table of choices (the Apache
        manual's 'parameter | default | description') scatters the pairing of parameters and defaults. When the cell's text is
        mostly the inner table, the outer table is kept."""
        choices = "".join(f"<tr><td>METHOD{number}</td><td>Send a request to the backend via HTTP/1.{number}</td></tr>"
                          for number in range(8))
        rows = "".join(f"<tr><td>hcparam{number}</td><td>{number}</td><td>Number of successful health check tests {number}</td></tr>"
                       for number in range(8))  # the inner table is under half of the text; the cell holding it is over half
        html = ("<table><tr><th>Parameter</th><th>Default</th><th>Description</th></tr><tr><td>hcmethod</td><td>None</td>"
                f"<td>No dynamic health check performed. Choices are:<table><tr><th>Method</th><th>Description</th></tr>{choices}"
                f"</table></td></tr>{rows}</table>")

        result = convert(html.encode(), "a.html")

        assert result.text.startswith("| Parameter | Default | Description |\n| --- | --- | --- |\n| hcmethod | None | No dynamic")
        assert "| hcparam7 | 7 | Number of successful health check tests 7 |" in result.text

    def test_name_value_table_whose_text_is_mostly_a_nested_table_keeps_both_structures(self):
        """When the '대상자' cell of an '항목 | 내용' table held a 9-row table of names, the inner table had more than half of the
        text, so the outer table was unfolded as a layout and both the pairing of '교육명' with '정보보호 교육' and the header row
        were lost. With three or more rows of two or more cells whose first cell is a short name, it stays a data table, and since
        the inner table is the main content it is not flattened into one line but kept as a table inside an HTML cell."""
        people = "".join(f"<tr><td>사람{number}</td><td>개발{number}팀</td><td>대리</td></tr>" for number in range(1, 10))
        html = ("<table><tr><th>항목</th><th>내용</th></tr><tr><td>교육명</td><td>정보보호 교육</td></tr>"
                "<tr><td>일시</td><td>2026-10-10 14:00</td></tr>"
                f"<tr><td>대상자</td><td><table><tr><th>성명</th><th>부서</th><th>직급</th></tr>{people}</table></td></tr>"
                "<tr><td>비고</td><td>필참</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text.startswith("<table>\n<tr><th>항목</th><th>내용</th></tr>\n<tr><td>교육명</td><td>정보보호 교육</td></tr>")
        assert "<tr><td>대상자</td><td><table><tr><th>성명</th><th>부서</th><th>직급</th></tr>" in result.text
        assert "<tr><td>사람9</td><td>개발9팀</td><td>대리</td></tr></table></td></tr>" in result.text

    def test_data_table_with_a_small_table_in_every_row_keeps_its_header_and_rows(self):
        rows = "".join(f"<tr><td>r{number}</td><td><table><tr><td>a{number}</td><td>b{number}</td></tr>"
                       f"<tr><td>c{number}</td><td>d{number}</td></tr></table></td></tr>" for number in range(4))
        html = f"<table><tr><th>구분</th><th>값</th></tr>{rows}</table>"

        result = convert(html.encode(), "a.html")

        assert result.text.startswith("<table>\n<tr><th>구분</th><th>값</th></tr>\n")
        assert "<tr><td>r3</td><td><table><tr><th>a3</th><th>b3</th></tr><tr><td>c3</td><td>d3</td></tr></table></td></tr>" in result.text

    def test_name_value_table_whose_nested_table_has_a_two_row_header_stays_a_layout(self):
        """A table with a multi-row header cannot be kept inside an HTML cell, so leaving the outer table a data table flattens it
        into the single line '요금 정가 할인가 100 90'."""
        html = ("<table><tr><th>a</th><th>b</th></tr><tr><td>x</td><td><table><thead><tr><th colspan=2>요금</th></tr>"
                "<tr><th>정가</th><th>할인가</th></tr></thead><tr><td>100</td><td>90</td></tr></table></td></tr>"
                "<tr><td>y</td><td>1</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert "| 요금 정가 | 요금 할인가 |\n| --- | --- |\n| 100 | 90 |" in result.text

    def test_page_layout_whose_body_cell_is_a_table_beside_a_menu_stays_a_layout(self):
        """A logo | title / menu | body table / footer layout has only two rows of two or more cells, so it is not a name | value
        table. The body table is kept as a table."""
        body = ("<table border=1><tr><td>구분</td><td>변경 전</td><td>변경 후</td></tr><tr><td>식대</td><td>10만원</td>"
                "<td>15만원</td></tr><tr><td>교통비</td><td>5만원</td><td>7만원</td></tr></table>")
        html = (f"<table><tr><td>로고</td><td>사내 공지</td></tr><tr><td>메뉴</td><td>{body}</td></tr>"
                "<tr><td colspan=2>Copyright</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("로고\n\n사내 공지\n\n메뉴\n\n| 구분 | 변경 전 | 변경 후 |\n| --- | --- | --- |\n| 식대 | 10만원 | 15만원 |\n"
                               "| 교통비 | 5만원 | 7만원 |\n\nCopyright")


def test_bare_table_rows_without_a_table_element_are_rendered_as_a_table():
    """An 'Excel download' served starting from `<tr>` with no `<table>` became the single line "이름금액홍길동1000", because the
    HTML parser drops the row and cell tags."""
    html = "<tr><td>이름</td><td>금액</td></tr><tr><td>홍길동</td><td>1000</td></tr>"

    result = convert(html.encode(), "목록.xls")

    assert result.text == "| 이름 | 금액 |\n| --- | --- |\n| 홍길동 | 1000 |"


class TestListContentOutsideItems:
    """Only the direct `<li>` children of a list were read, so content placed outside an `<li>` vanished without a warning (common
    in old editors and hand-written HTML)."""

    def test_list_nested_directly_inside_a_list_is_kept_as_a_nested_list(self):
        html = "<ul><li>상위 1</li><ul><li>하위 1</li><li>하위 2</li></ul><li>상위 2</li></ul>"

        result = convert(html.encode(), "a.html")

        assert result.text == "- 상위 1\n  - 하위 1\n  - 하위 2\n- 상위 2"

    def test_text_and_wrapped_items_directly_inside_a_list_are_kept(self):
        html = "<ul>머리말 <b>글</b><li>항목</li><p>문단 글</p><div><li>감싼 항목</li></div></ul>"

        result = convert(html.encode(), "a.html")

        assert result.text == "- 머리말 글\n- 항목\n- 문단 글\n- 감싼 항목"

    def test_numbers_of_an_ordered_list_skip_content_outside_items(self):
        html = "<ol><li>첫째</li><ul><li>하위</li></ul><li>둘째</li></ol>"

        result = convert(html.encode(), "a.html")

        assert result.text == "1. 첫째\n   - 하위\n2. 둘째"


def test_html_superscript_and_subscript_are_marked():
    """Superscripts and subscripts were joined as plain text, so `10<sup>6</sup>` read as 106. Footnote marks that start with a
    bracket are left as they are."""
    html = ("<p>인구 5×10<sup>6</sup>명, 면적 605km<sup>2</sup>, CO<sub>2</sub>, 10<sup>-3</sup>, x<sub>ij</sub>, "
            "각주<sup>[1]</sup><sup>: 125</sup>, 주석<sup>†</sup></p>")

    result = convert(html.encode(), "a.html")

    assert result.text == "인구 5×10^6명, 면적 605km^2, CO_2, 10^{-3}, x_{ij}, 각주[1]: 125, 주석†"


def test_html_superscript_with_hangul_or_hanja_is_left_as_plain_text():
    """A script containing Hangul or hanja is not an exponent but a raised unit or footnote mark. They became '1,000^원' and
    '각주^{주1)}' (the same rule as PDF scripts)."""
    html = "<p>가격 1,000<sup>원</sup>, 각주<sup>주1)</sup>, 면적 10<sup>3</sup>m<sup>2</sup>, 비율<sub>年</sub></p>"

    result = convert(html.encode(), "a.html")

    assert result.text == "가격 1,000원, 각주주1), 면적 10^3m^2, 비율年"


def test_html_line_breaks_inside_a_code_block_are_kept():
    """A `<br>` inside `<pre>` was removed without leaving a character, so code lines ran together."""
    result = convert("<pre>줄1<br>줄2<br/>줄3</pre>".encode(), "a.html")

    assert result.text == "```\n줄1\n줄2\n줄3\n```"


def test_html_text_after_a_block_directly_inside_a_list_is_a_separate_line():
    """A paragraph outside the list items and the text after it were joined as '문단뒤 글'. A break is also made where a block ends."""
    result = convert("<ul><p>문단</p>뒤 글<li>항목</li></ul>".encode(), "a.html")

    assert result.text == "- 문단\n- 뒤 글\n- 항목"


class TestLargeHtmlStopsEarly:
    """HTML was parsed whole, spending 34 s and 2.5 GB on a 40MB document that would be rejected anyway for exceeding the character
    limit. A document that clearly exceeds the limit is parsed only at the front, then parsing stops."""

    @staticmethod
    def _parsed_lengths(monkeypatch):
        from opendockit.extractors import _html_base

        lengths = []
        original = _html_base.BeautifulSoup

        def recording(markup, *args, **kwargs):
            lengths.append(len(markup))
            return original(markup, *args, **kwargs)

        monkeypatch.setattr(_html_base, "BeautifulSoup", recording)  # `parse_html` is the one place that calls the parser
        counted_soup = _html_base._counted_soup   # and the other way it builds a tree, where html5lib is the builder

        def recording_too(markup, *args, **kwargs):
            lengths.append(len(markup))
            return counted_soup(markup, *args, **kwargs)

        monkeypatch.setattr(_html_base, "_counted_soup", recording_too)
        return lengths

    def test_document_far_over_the_limit_is_parsed_only_at_the_front(self, monkeypatch):
        lengths = self._parsed_lengths(monkeypatch)
        html = "<html><body>" + "<p>가나다라마바사아자차</p>" * 20_000 + "</body></html>"

        result = convert(html.encode(), "a.html", ConvertOptions(max_chars=1_000))

        assert result.exceeded
        assert result.text.startswith("가나다라마바사아자차")
        assert lengths == [max(lengths)] and lengths[0] < len(html) // 4

    def test_long_markup_with_little_text_is_read_to_the_end_and_not_exceeded(self, monkeypatch):
        lengths = self._parsed_lengths(monkeypatch)
        html = "<html><body><p>처음</p>" + "<!-- 채움 -->" * 20_000 + "<p>끝</p></body></html>"

        result = convert(html.encode(), "a.html", ConvertOptions(max_chars=1_000))

        assert not result.exceeded
        assert result.text == "처음\n\n끝"
        assert lengths[-1] == len(html)

    def test_markup_heavy_document_over_the_limit_is_not_parsed_whole(self, monkeypatch):
        """An 'Excel download' (47MB) with a format attribute on every cell had a front part (limit × 8 characters) within the limit,
        so the whole was parsed again, spending 22 s and 2.6 GB. The front part is grown, by its text density, to just enough to
        exceed the limit and looked at again."""
        lengths = self._parsed_lengths(monkeypatch)
        row = "<tr>" + "".join(f"<td style=\"mso-number-format:'\\@'\">값{column}</td>" for column in range(10)) + "</tr>\n"
        html = "<html><body><table>" + row * 2_000 + "</table></body></html>"

        result = convert(html.encode(), "export.xls", ConvertOptions(max_chars=1_000))

        assert result.exceeded
        assert result.text.startswith("| 값0 | 값1 |")
        assert max(lengths) < len(html) // 4

    def test_dense_table_over_the_limit_parses_little_more_than_it_needs(self, monkeypatch):
        """A text-dense 'Excel download' table exceeds the limit at about limit × 2 characters, but the front part started at
        limit × 8 characters, so four times what was needed was parsed and rendered (100,000 rows, 9MB: 7.6 s). Start small and grow
        by text density."""
        lengths = self._parsed_lengths(monkeypatch)
        rows = "".join(f"<tr><td>{i}</td><td>홍길동{i}</td><td>개발팀</td><td>{i * 1000:,}</td></tr>" for i in range(3_000))
        html = f"<html><body><table><tr><th>번호</th><th>이름</th><th>부서</th><th>금액</th></tr>{rows}</table></body></html>"

        result = convert(html.encode(), "export.html", ConvertOptions(max_chars=2_000))

        assert result.exceeded
        assert result.text.startswith("| 번호 | 이름 | 부서 | 금액 |")
        assert sum(lengths) < 2_000 * 6

    def test_exceeded_is_the_same_as_reading_the_whole_document(self):
        row = "<tr>" + "".join(f"<td style=\"mso-number-format:'\\@'\">값{column}</td>" for column in range(10)) + "</tr>\n"
        html = ("<html><body><table>" + row * 300 + "</table></body></html>").encode()
        whole = convert(html, "a.html").char_count

        results = [convert(html, "a.html", ConvertOptions(max_chars=limit)) for limit in (whole - 1, whole)]

        assert [result.exceeded for result in results] == [True, False]


def test_html_ordinal_suffix_after_a_number_is_not_marked_as_superscript():
    """Even ordinal suffixes were marked as superscripts, so 21st became 21^{st}. An ordinal suffix after a number is correct as
    plain text."""
    html = "<p>21<sup>st</sup>, 2<sup>nd</sup>, 13<sup>TH</sup>, 3<sup>ème</sup>, x<sup>th</sup>, 2<sup>n</sup></p>"

    result = convert(html.encode(), "a.html")

    assert result.text == "21st, 2nd, 13TH, 3ème, x^{th}, 2^n"


class TestLegacyKoreanWithoutHangulAtTheFront:
    """Even when strict CP949 decoding succeeded, text with no Hangul in the first 20,000 characters was handed to statistical
    detection, so the symbols (㎡, ℃, ※, →) of mostly English-and-number CSV/TXT saved by Excel on Korean Windows were garbled
    into Johab, Big5 and CP1250 characters."""

    @pytest.mark.parametrize(
        "text",
        [
            "Model,Area,Temp,Note\nA-100,25㎡,25℃,OK\nB-200,33㎡,30℃,※ check\n",
            "Q1·Q2 Report “Final”\nRevenue: 100 → 120\n",
            "No,Item,Spec\n" + "".join(f"{number},PART-{number},10㎜×20㎜\n" for number in range(30)),
            "ID,NAME\n1,ABC\n" * 50 + "2,㈜ABC\n",
            "山田,李\n",
        ],
        ids=["units", "middle-dot-and-quotes", "many-rows", "one-symbol", "hanja-only"],
    )
    def test_symbols_without_any_hangul_are_read_as_cp949(self, text):
        decoded, encoding = decode_text(text.encode("cp949"))

        assert decoded == text
        assert encoding == "cp949"

    def test_hangul_that_first_appears_after_many_rows_needs_no_replacement_warning(self):
        """A CSV whose first Hangul appears after 3,000 rows of numbers got `cp949(replaced)` and a warning although it had no
        replacement character at all."""
        data = ("".join(f"{number},{number * 37},{number * 91}\n" for number in range(3_000)) + "합계,1,2\n").encode("cp949")

        result = convert(data, "a.csv", ConvertOptions(max_chars=None))

        assert result.text.endswith("| 합계 | 1 | 2 |")
        assert result.metadata["encoding"] == "cp949"
        assert not result.warnings

    @pytest.mark.parametrize("text", ["가나", "회의 메모", "A동 3호", "똠방각하 OK", "abc 햏햏 가 def", "값: 1㎡"])
    def test_short_korean_memo_is_still_cp949(self, text):
        """The other direction: a memo of only two or three Hangul characters, or text mixing in rare syllables (the extended area),
        must not fall through to Windows-1252."""
        decoded, encoding = decode_text(text.encode("cp949"))

        assert decoded == text
        assert encoding == "cp949"



class TestShiftJisReadAsCp949:
    """Shift_JIS writes kana, the Japanese punctuation and most everyday kanji with lead bytes CP949 reads as extended Hangul,
    so Japanese text without a stated charset decoded strictly as CP949 and came out as `걁묉괨됷` without a warning."""

    @pytest.mark.parametrize(
        "text",
        [
            "（1948.12.10 第３回国連総会採択）",
            "請求書をお送りします。ご確認ください。",
            "氏名,年齢,住所\n山田太郎,30,東京都新宿区\n",
            "観測所番号,都道府県,地点\n11001,北海道,宗谷岬\n",
            "東京都,大阪府,京都府",
        ],
        ids=["punctuation-and-full-width", "kana", "kanji-only-csv", "weather-csv", "kanji-only-line"],
    )
    def test_japanese_is_read_as_windows_31j(self, text):
        decoded, encoding = decode_text(text.encode("cp932"))

        assert decoded == text
        assert encoding == "cp932"

    def test_a_japanese_csv_is_converted_as_japanese(self):
        result = convert("品名,数量\nりんご,3\nみかん,5\n".encode("cp932"), "a.csv")

        assert "| りんご | 3 |" in result.text
        assert result.metadata["encoding"] == "cp932"
        assert not result.warnings

    @pytest.mark.parametrize(
        "text",
        ["이름: 똠", "뷁뷁뷁", "뷁뷁뷁뷁뷁", "갂갂", "Re: 걁걁", "똠방각하 OK", "abc 햏햏 가 def", "山田,李\n", "大韓民國 憲法 第一條\n",
         "대한민국 헌법 제1조", "값: 1㎡ 똠똠똠"],
        ids=["one-extended", "one-repeated", "one-repeated-long", "one-repeated-reads-as-signs", "one-repeated-reads-as-brackets",
             "extended-and-everyday", "slang", "hanja-only", "hanja-text", "korean", "symbol-and-extended"],
    )
    def test_korean_stays_cp949(self, text):
        """Korean holds everyday syllables or CP949 symbols; one extended syllable said again is not Japanese either, even one whose
        Shift_JIS reading is a Japanese sign (`갂갂` is `、、`)."""
        decoded, encoding = decode_text(text.encode("cp949"))

        assert decoded == text
        assert encoding == "cp949"

class TestShiftJisTheStatisticsMiss:
    """Shift_JIS that neither UTF-8 nor CP949 decodes strictly was left to charset-normalizer, which gave no guess for a novel
    whose first 200KB end inside a character, nor for many of its lines, and took others for GB18030: they came out
    as `\ufffdV\ufffd\ufffd` or `乽崀傝傛偆丅乿` (Aozora Bunko texts)."""

    @pytest.mark.parametrize(
        "text",
        [
            "x" + "\u3000吾輩は猫である。名前はまだ無い。\r\n" * 6000,
            "「降りよう。」",
            "「湯島のかげま［＃「かげま」に傍点］た何だ」",
            "［＃５字下げ］十［＃「十」は中見出し］",
        ],
        ids=["novel-cut-inside-a-character", "dialogue-taken-as-gb18030", "line-without-a-guess",
             "aozora-annotation"],
    )
    def test_japanese_with_kana_is_read_as_windows_31j(self, text):
        decoded, encoding = decode_text(text.encode("cp932"))

        assert decoded == text
        assert encoding == "cp932"

    def test_a_cut_novel_is_converted_without_a_warning(self):
        result = convert(("x" + "\u3000吾輩は猫である。名前はまだ無い。\r\n" * 6000).encode("cp932"), "a.txt")

        assert "吾輩は猫である。" in result.text
        assert result.metadata["encoding"] == "cp932"
        assert not result.warnings

    @pytest.mark.parametrize(
        ("text", "page"),
        [
            ("ievērojot, ka nepieciešams veicināt draudzīgu attiecību attīstību starp tautām, ", "cp775"),
            ("starptautiskos pasākumus, nodrošinātu", "cp775"),
            ("efectivă, atât în sânul popoarelor statelor", "cp852"),
            ("in circumstances", "cp037"),
        ],
        ids=["latvian-dos-baltic", "latvian-short", "romanian-dos-latin-2", "english-ebcdic"],
    )
    def test_a_single_byte_guess_stands(self, text, page):
        """DOS and Macintosh code pages and EBCDIC put everyday letters on 0x82 and 0x83 (`ā` of DOS Baltic, `b` and `c` of
        EBCDIC), which Windows-31J reads as kana: `pasākumus` read so was `pasヌumus`. Their guess is not overridden."""
        decoded, encoding = decode_text(text.encode(page))

        assert decoded == text
        assert encoding == page

    @pytest.mark.parametrize(
        ("text", "page"),
        [("總評價", "gb18030"), ("花堂探花", "utf_16_be")],
        ids=["gb18030", "utf-16-without-a-bom"],
    )
    def test_a_chinese_guess_stands_against_half_width_katakana(self, text, page):
        """Read as Windows-31J these are `ｿぶuビ` and `こX\\x02c｢こ`: two kana, among half-width ones."""
        assert decode_text(text.encode(page)) == (text, page)

    def test_a_reading_with_private_use_characters_is_not_japanese(self):
        """Windows-31J reads 0xA0 and 0xFD-0xFF, which no Japanese text holds, as private-use characters."""
        from opendockit.extractors._encoding import _japanese_by_its_kana

        assert _japanese_by_its_kana("あいう".encode("cp932") + b"\xa0", None) is None

    @pytest.mark.parametrize(
        ("data", "guess"),
        [
            ("あい".encode("cp932") + "ｱｲｳｴｵｶｷｸｹｺｻｼｽｾ".encode("cp932"), None),   # half-width katakana, as Windows-31J reads Cyrillic
            ("あ".encode("cp932") + b" Zdravo", None),   # one kana
            ("あいう".encode("cp932") + b"\x81 ", None),   # a lead byte without its second byte
            ("あいう".encode("cp932"), "shift_jis_2004"),   # a Japanese guess stands
        ],
        ids=["few-japanese-marks", "one-kana", "undecodable", "japanese-guess"],
    )
    def test_without_enough_kana_the_statistics_decide(self, data, guess):
        from opendockit.extractors._encoding import _japanese_by_its_kana

        class Guess:
            encoding = guess

        assert _japanese_by_its_kana(data, Guess() if guess else None) is None


class TestWesternText:
    """`’` (0x92) + a letter in Windows-1252 English decoded strictly as CP949 extended Hangul, so `Company’s` became `Company뭩`,
    and statistical detection mistook short text with only accents for CP1257, CP437 or CP932."""

    @pytest.mark.parametrize(
        "text",
        [
            "The Company’s obligations under this Agreement shall survive. It’s the Supplier’s duty. Don’t disclose.\n" * 5,
            "name,note\nO’Brien,customer’s order\nD’Angelo,don’t ship\n",
            "Temp 25°C, 50µm\n",
        ],
        ids=["apostrophes", "csv", "degree-and-micro"],
    )
    def test_bytes_that_only_swallow_a_following_letter_are_not_korean(self, text):
        decoded, encoding = decode_text(text.encode("cp1252"))

        assert decoded == text
        assert encoding == "cp1252"

    @pytest.mark.parametrize(
        "text",
        [
            "Descrição;Situação\nPedido de compra;Aprovado\nNota fiscal;Pendente\n",
            "Ações;Observações\nCompra;Nenhuma\n",
            "Größe;Menge\nÄpfel;3\nBirnen;5\n",
            "gemäß Vertrag\n",
        ],
        ids=["portuguese-csv", "portuguese-plural", "german-csv", "german-phrase"],
    )
    def test_accented_letter_pairs_are_not_read_as_hanja(self, text):
        """Two accented letters in a row (`çã`, `öß`, `äß`) decode strictly as one CP949 hanja and an uppercase accent before a
        letter (`Äp`) as extended Hangul, so short Portuguese and German text came out as `Descri豫o`, `Gr秤e`, `훡fel`,
        `gem癌` without a warning."""
        decoded, encoding = decode_text(text.encode("cp1252"))

        assert decoded == text
        assert encoding == "cp1252"
        assert convert(text.encode("cp1252"), "a.csv").metadata["encoding"] == "cp1252"

    @pytest.mark.parametrize("text", ["INFORMAÇÃO", "Situação: ATENÇÃO\n", "OBSERVAÇÕES gerais", "AÇÃO;STATUS\n1;OK\n"])
    def test_uppercase_accent_pairs_are_not_read_as_hangul(self, text):
        """`ÇÃ` and `ÇÕ` are an everyday syllable in CP949 (`플`), so a Portuguese heading came out as `INFORMA플O`."""
        assert decode_text(text.encode("cp1252")) == (text, "cp1252")

    @pytest.mark.parametrize("text", ["LG의 실적", "KIM이", "LG의 ", "SK하", "A인", "IT인력", "KT 하이", "이 문서", "플랜 A"])
    def test_korean_syllable_next_to_capital_letters_stays_cp949(self, text):
        """Only a syllable of two uppercase accents set alone between two capital letters is read as Windows-1252."""
        assert decode_text(text.encode("cp949")) == (text, "cp949")

    @pytest.mark.parametrize("text", ["大韓民國", "李舜臣 將軍", "株式會社 ABC\n", "1,金,2\n", "No.李", "漢字 test"])
    def test_korean_written_in_hanja_alone_stays_cp949(self, text):
        """Hanja run on for whole words or stand apart from Latin letters, which accents in Western words do not."""
        decoded, encoding = decode_text(text.encode("cp949"))

        assert decoded == text
        assert encoding == "cp949"

    @pytest.mark.parametrize(
        "text",
        [
            "naïve façade déjà Señor",
            "Café résumé naïve façade – déjà vu. Señor Müller größe.\n" * 5,
            "Total – 5 items; price €20",
            "Temp 25°C ± 2°C, 50µm, ½ cup\n" * 3,
            "He said “hello” and left — it’s fine. “Quote” again.\n" * 5,
            "The Company’s duty. " * 20 + "“Quoted” text.",
            "Il fait beau aujourd’hui et il pleuvra demain. Je voudrais un café, s’il vous plaît. Où est l’arrêt ?\n" * 3,
            "A informação não está disponível. As condições são boas e as soluções também. Amanhã haverá reunião.\n" * 3,
        ],
        ids=["accents", "accents-long", "dash-and-euro", "symbols", "quotes", "apostrophes-with-one-quote", "french",
             "portuguese"],
    )
    def test_sparse_accents_and_punctuation_are_read_as_windows_1252(self, text):
        decoded, _ = decode_text(text.encode("cp1252"))

        assert decoded == text

    @pytest.mark.parametrize(
        ("text", "encoding"),
        [
            ("Привет, как дела? Это проверка.\n" * 3, "cp1251"),
            ("Zażółć gęślą jaźń. Się będzie są już można też.\n" * 5, "cp1250"),
            ("Příliš žluťoučký kůň úpěl ďábelské ódy. Dobrý den, jak se máte?\n" * 3, "cp1250"),
            ("Proszę się nie martwić, będzie dobrze. Już można też iść do domu. Dziękuję bardzo za pomoc, to było miłe. "
             "Czy możesz mi powiedzieć, gdzie jest najbliższy sklep? Wczoraj byłem w pracy, a dziś mam wolne.\n" * 3, "cp1250"),
        ],
        ids=["russian", "polish", "czech", "polish-with-sparse-accents"],
    )
    def test_other_single_byte_text_keeps_the_statistical_guess(self, text, encoding):
        """Text whose whole words are non-ASCII (Cyrillic), and text whose accents are sparse but which gives statistical detection
        clear language evidence (Polish), follow the guess."""
        decoded, _ = decode_text(text.encode(encoding))

        assert decoded == text


class TestTextOfOneAlphabet:
    """Undeclared text in a Latin code page was read in the code page of another alphabet whenever the language statistics
    found it a cleaner text there: an Italian bulletin as Windows-1258 (`martedì` with a tone mark on its `d`), Spanish as
    CP775 (`reuni¾n`), Finnish as Mac Iceland (`Hyv‰‰`), Polish in ISO 8859-2 as Windows-1252 (`obecno¶æ`). Where the letters
    outside ASCII leave one reading, that is the code page; everywhere else the statistics decide as they did."""

    @pytest.mark.parametrize(
        ("text", "encoding", "read_as"),
        [
            ("Bollettino di martedì e mercoledì: nuvolosità in aumento, poi giovedì e venerdì più sole. Attendibilità alta.",
             "cp1252", "cp1252"),
            ("La reunión será mañana. Atención: el señor Ibáñez llegará después.", "cp1252", "cp1252"),
            ("item;qty\nA;1\nB;2\nC;3\nD;4\nE;5\nA reunião será amanhã às dez, não na sexta.\n", "cp1252", "cp1252"),
            ("Größe und Maße der Tür: bitte prüfen, ob alles stimmt.", "cp1252", "cp1252"),
            ("L'avaluació és pública; el col·legi és a prop de l'estació.", "cp1252", "cp1252"),
            ("Spotkanie odbędzie się w poniedziałek. Proszę potwierdzić obecność do piątku, dziękujemy za pomoc.", "iso8859_2",
             "iso8859_2"),
            ("Schůze se koná v pondělí. Potvrďte prosím účast do pátku, děkujeme. Příliš žluťoučký kůň.", "iso8859_2",
             "iso8859_2"),
            ("Trzeba wysłać ten formularz do urzędu jeszcze dziś, proszę.", "cp1250", "cp1250"),
        ],
        ids=["italian", "spanish", "portuguese-under-ascii-rows", "german", "catalan", "polish-iso-8859-2", "czech-iso-8859-2",
             "polish"],
    )
    def test_letters_that_leave_one_reading_name_the_code_page(self, text, encoding, read_as):
        from opendockit.extractors._encoding import _alphabet_page

        assert _alphabet_page(text.encode(encoding)) == read_as
        assert decode_text(text.encode(encoding)) == (text, read_as)

    def test_html_without_a_charset_is_read_by_its_letters(self):
        body = "Bollettino di martedì e mercoledì: nuvolosità in aumento, poi giovedì più sole."

        result = convert(f"<html><body><p>{body}</p></body></html>".encode("cp1252"), "a.html")

        assert result.text == body
        assert result.metadata["encoding"] == "cp1252"

    def test_mail_part_without_a_charset_is_read_by_its_letters(self):
        body = "Bollettino di martedì e mercoledì: nuvolosità in aumento, poi giovedì più sole."
        mail = ("From: a@example.com\r\nSubject: Meteo\r\nMIME-Version: 1.0\r\nContent-Type: text/html\r\n"
                f"Content-Transfer-Encoding: 8bit\r\n\r\n<html><body><p>{body}</p></body></html>\r\n")

        assert body in convert(mail.encode("cp1252"), "a.eml").text

    @pytest.mark.parametrize(
        ("text", "encoding"),
        [
            ("He said “hello” – it’s fine, 25°C", "cp1252"),
            ("Price £20 for 5 m³, “quoted” – done", "cp1252"),
            ("Un cœur, une œuvre", "cp1252"),
            ("La réunion est reportée", "cp850"),
            ("la liberté et l'égalité", "mac_roman"),
            ("it’s fine, don’t stop", "mac_roman"),
            ("STÍLEANNA GRUAIGE NA BHFEAR", "mac_roman"),
            ("Männer sind emotional", "hp_roman8"),
            ("Besuch in Málaga: Müller und Ibáñez trafen François.", "cp1252"),
            ("Привет", "cp1251"),
            ("Lucia de B: petitie voor een eerlijk proces, één keer", "utf-32-le"),
            ("Il bollettino è pronto", "cp1252"),
            ("Il prezzo è di 10 ¤ per un caffè", "cp1252"),
            ("Proszę bardzo", "cp1250"),
            ("POŁUDNIE i południe, to samo", "cp1250"),
            ("Schůze se koná v pondělí. Potvrďte prosím účast do pátku, děkujeme.", "cp1250"),
            ("Az ülés hétfőn lesz. Kérjük, péntekig erősítse meg a részvételét, köszönjük.", "cp1250"),
            ("Toplantı pazartesi günü yapılacak. Lütfen cumaya kadar katılımınızı bildirin, teşekkürler.", "cp1254"),
            ("Bollettino di martedì, però più tardi", "cp1252"),
            ("Hyvää päivää. Tämä on lyhyt viesti: kokous pidetään tänään kello kymmenen.", "cp1252"),
            ("Tšekki ja Žiguli, šakki", "cp1252"),
            ("La reunión será mañana por la tarde, 10 ¤.", "cp1252"),
            ("Autorizaciones: ubicación. ¿Quieres conectarte? Álbumes y música, añades este ítem.", "mac_roman"),
            ("CERCA ÍTEMS, ARTISTES I ÀLBUMS RÀPIDAMENT.", "mac_roman"),
            ("HAS D'HAVER INICIAT SESSIÓ A L'APPLE MUSIC PER REPRODUIR VÍDEOS", "cp850"),
            ("Forbereder tømming av papirkurv. Du kan frigjøre plass ved å slette filer.", "mac_roman"),
            ("Größe ö ß ä ü", "cp1252"),
            ("Trzeba wysłać to.", "cp1250"),
            ("Trzeba mówić, wysłać to.", "cp1250"),
        ],
        ids=["signs-alone", "signs-that-are-letters-elsewhere", "letters-below-latin-1", "dos-accent-inside-a-word",
             "macintosh-capital-behind-a-small-letter", "macintosh-capital-behind-a-small-letter-in-latin-1",
             "macintosh-small-letter-between-capitals", "capital-between-a-capital-and-a-small-letter",
             "letters-of-several-languages", "no-ascii-letters", "utf-32-without-a-bom", "one-letter-of-two-alphabets",
             "byte-of-iso-8859-15", "one-polish-letter", "one-polish-letter-in-two-cases",
             "czech-that-reads-as-western-letters", "hungarian-that-reads-as-western-letters",
             "turkish-that-reads-as-western-letters", "italian-that-reads-as-czech", "one-letter-of-latin-1",
             "letters-below-latin-1-in-two-kinds", "byte-of-iso-8859-15-in-clear-spanish",
             "macintosh-accents-that-are-signs-and-one-letter", "macintosh-small-letter-before-capitals",
             "dos-small-letter-ending-a-word-of-capitals", "macintosh-norwegian-that-is-two-polish-letters",
             "fewer-than-two-ascii-letters-for-each-accent", "two-letters-of-another-alphabet",
             "three-polish-letters-of-which-windows-1252-reads-one-the-same"],
    )
    def test_text_that_reads_more_than_one_way_is_left_to_the_statistics(self, text, encoding):
        """Nothing is said, and the answer is the one the statistics gave before: of signs, of letters that are another
        alphabet's in another code page, of a reading nobody would write, and of Central European text that Windows-1252
        reads as letters."""
        from opendockit.extractors._encoding import _alphabet_page

        assert _alphabet_page(text.encode(encoding)) is None

    @pytest.mark.parametrize(
        ("text", "encoding"),
        [
            ("Die Stärke beträgt 5 µm bei 25 °C.", "cp1252"),
            ("Lo spessore è di 5 µm, la densità è elevata.", "cp1252"),
            ("Dose: 50 µg, price ¥500.", "cp1252"),
            ("Thickness: 5 µm. «Final» version.", "cp1252"),
            ("Slavoj Žižek a présenté sa thèse à la conférence.", "cp1252"),
            ("Miloš est arrivé à la première réunion.", "cp1252"),
            ("Il signor Hämäläinen è già arrivato, però non parla.", "cp1252"),
            ("Il pittore naïf è arrivato giovedì.", "cp1252"),
            ("Il bollettino è pronto da martedì. Françoise ok.", "cp1252"),
            ("Vi spiser et stykke brød. Žižek ok.", "cp1252"),
            ("La reunión con Søren y Håkon será mañana.", "cp1252"),
            ("Smørrebrød, où?", "cp1252"),
            ("Copyright © 2020 Company™. All rights reserved. £5 ok.", "cp1252"),
            ("Potvrďte prosím účast do pátku, děkujeme. © ok.", "cp1250"),
            ("Dziękujemy za pomoc i życzymy miłego dnia. ±2 ok.", "cp1250"),
        ],
        ids=["german-with-micro", "italian-with-micro", "micro-and-yen", "micro-and-guillemets", "french-with-a-slavic-name",
             "french-with-a-serbian-name", "italian-with-a-finnish-name", "italian-with-a-french-word",
             "italian-with-a-french-name", "danish-with-a-slavic-name", "spanish-with-nordic-names", "danish-and-french",
             "english-with-signs", "czech-with-a-copyright-sign", "polish-with-a-plus-minus-sign"],
    )
    def test_text_the_statistics_read_right_is_still_read_right(self, text, encoding):
        """The first version of the rule let another alphabet win on its letters alone and let the statistics choose among
        the code pages that fit. `µ ¥ © «` are letters in ISO 8859-2, a Slavic name takes a French text out of the French
        alphabet, and each of these came out in the letters of another language: `5 ľm`, `thčse ŕ la conférence`, `Ł5`."""
        assert decode_text(text.encode(encoding)) == (text, encoding)

    def test_text_with_accents_that_run_on_is_not_looked_up(self, monkeypatch):
        """Three bytes outside ASCII in a row is Cyrillic, Greek or a text of two-byte characters: the alphabets are for
        accents that stand one or two at a time."""
        from opendockit.extractors import _encoding

        monkeypatch.setattr(_encoding, "_alphabet_page", lambda sample: pytest.fail("looked up"))

        decode_text("La reunión será mañana. ÀÉÎ".encode("cp1252"))

    def test_byte_that_is_not_windows_1252_far_into_an_ambiguous_text_changes_nothing(self):
        data = ("Il bollettino è pronto. " * 9000).encode("cp1252") + b" abc\x8d end"

        decoded, encoding = decode_text(data)

        assert decoded.startswith("Il bollettino è pronto. ") and encoding == "cp1252(replaced)"

    @pytest.mark.parametrize("text", ["Bollettino di martedì, però più tardi", "Fundurinn verður á morgun, það er rétt"],
                             ids=["italian", "icelandic"])
    def test_vietnamese_needs_its_tone_marks_on_vowels(self, text):
        """In Windows-1258 `ì` and `ò` are tone marks: on the `d` of `martedì` and the `r` of `però`. Icelandic `ð ý` are
        `đ ư` there, with no tone mark in a whole text. Read as Vietnamese they would stand against Windows-1252."""
        from opendockit.extractors._encoding import _alphabet_bytes, _alphabet_page

        data = text.encode("cp1252")
        vietnamese = next(row for row in _alphabet_bytes() if row[0] == "cp1258")

        assert vietnamese[3].search(data) is not None or frozenset(data).isdisjoint(b"\xcc\xd2\xde\xec\xf2")
        assert _alphabet_page("Fundurinn verður á morgun, það er rétt".encode("cp1252")) == "cp1252"

    def test_vietnamese_text_is_still_read_as_windows_1258(self):
        text = "Cuộc họp sẽ diễn ra vào thứ hai. Xin vui lòng xác nhận trước thứ sáu, xin cảm ơn."
        data = bytearray()
        for character in text:  # Windows-1258 writes most tone marks as bytes of their own behind the vowel
            try:
                data += character.encode("cp1258")
            except UnicodeEncodeError:
                parts = unicodedata.normalize("NFD", character)
                tone = next(mark for mark in parts if mark in "\u0300\u0301\u0303\u0309\u0323")
                data += unicodedata.normalize("NFC", parts.replace(tone, "")).encode("cp1258") + tone.encode("cp1258")

        decoded, encoding = decode_text(bytes(data))

        assert unicodedata.normalize("NFC", decoded) == text
        assert encoding == "cp1258"


def _guess(encoding: str):
    """A statistical guess of charset-normalizer, made by hand so that a test does not hang on its ranking."""
    from charset_normalizer import CharsetMatch

    return CharsetMatch(b"", encoding, 0.0, False, [("Unknown", 0.5)])


class TestReadingsNobodyWrites:
    """The language statistics of a short text cannot tell Latin code pages apart, and they ranked readings nobody writes
    first: Czech `Každý má právo` came out as `Ka˛dż mį prįvo`, a Danish name in an Indonesian sentence as `S°ren`, and with
    charset-normalizer 3.5.3 Finnish `Ketään` as `Ket‰‰n` and Spanish `distinción` as `distinciˇn`, which 3.5.2 still read
    right. A reading with a sign between two letters, a capital inside a small word or a stray mark is no candidate, so the
    answer no longer hangs on the version of the library."""

    @pytest.mark.parametrize(
        ("text", "encoding"),
        [
            ("Každý má právo na život, svobodu a osobní bezpečnost.", "cp1250"),
            ("Majelis Umum dengan ini memproklamasikan Søren ok.", "cp1252"),
            ("GIZA ESKUBIDEEN ALDARRIKAPEN Jørgensen ok.", "cp1252"),
            ("ANO Ģenerālā Asambleja pieņēmusi 1948. gada 10. decembrī Søren ok.", "cp1257"),
            ("Ketään ei saa mielivaltaisesti pidättää, vangita tai ajaa maanpakoon.", "cp1252"),
            ("Todos son iguales ante la ley y tienen, sin distinción, derecho a igual protección de la", "cp1252"),
        ],
        ids=["czech", "indonesian-with-a-danish-name", "basque-with-a-danish-name", "latvian-with-a-danish-name", "finnish",
             "spanish"],
    )
    def test_a_text_is_read_in_its_code_page(self, text, encoding):
        assert decode_text(text.encode(encoding)) == (text, encoding)

    @pytest.mark.parametrize(
        "reading",
        ["Ket‰‰n", "pid‰tt‰‰", "distinciˇn", "gef³hrt", "cooperaÓÐo", "Mill\u0080er", " \u0303ór", "₫egns", "xÉcole",
         "Kрbenhavn"],
        ids=["signs-inside-a-word", "a-sign-inside-a-word", "a-modifier-inside-a-word", "a-figure-inside-a-word",
             "capitals-inside-a-small-word", "a-control", "a-mark-after-a-space", "a-currency-sign-against-a-letter",
             "a-capital-behind-a-small-letter", "a-letter-of-another-script-inside-a-word"],
    )
    def test_what_nobody_writes(self, reading):
        from opendockit.extractors._encoding import _unwritten

        assert _unwritten().search(reading) is not None

    @pytest.mark.parametrize(
        "reading",
        ["Ketään", "it’s fine", "naïve", "col·legi", "São Paulo", "5 µm", "€10 and 10€", "«x»", "Ørsted", "École SESSIÓ",
         "well\u2011known", "Hawai\u02bci", "\u00a0 a\u00adb", "x² + y²", "Nº 5, 1.ª",
         " \u064eب ", "ภาษาไทย ผ\u0e39\u0e49"],
        ids=["finnish", "apostrophe", "diaeresis", "catalan-middle-dot", "portuguese", "micro-sign", "euro", "guillemets",
             "capital-at-a-word-start", "capitals", "non-breaking-hyphen", "letter-apostrophes", "no-break-and-soft-hyphen",
             "superscripts-after-letters", "ordinals", "arabic-mark-after-a-space", "thai-marks-stacked"],
    )
    def test_what_people_write(self, reading):
        from opendockit.extractors._encoding import _unwritten

        assert _unwritten().search(reading) is None

    def test_a_reading_nobody_writes_is_left_out_of_the_guesses(self):
        """`Ket‰‰n` goes. A reading in letters of another alphabet stays, a known gap: `Ketððn` in HP Roman-8 and `Ketńńn`
        in DOS Latin 2 are written as far as shapes tell."""
        from charset_normalizer import CharsetMatches

        from opendockit.extractors._encoding import _written_readings

        sample = "Ketään ei saa pidättää.".encode("cp1252")

        assert [match.encoding for match in _written_readings(
            CharsetMatches([_guess("mac_iceland"), _guess("cp1252"), _guess("cp1250")]), sample)] == ["cp1252", "cp1250"]
        assert [match.encoding for match in _written_readings(
            CharsetMatches([_guess("mac_iceland"), _guess("hp_roman8"), _guess("cp852"), _guess("cp1252")]), sample)] == [
            "hp_roman8", "cp852", "cp1252"]

    def test_guesses_are_kept_when_every_reading_is_one_nobody_writes(self):
        from charset_normalizer import CharsetMatches

        from opendockit.extractors._encoding import _written_readings

        sample = "Ket‰‰n".encode("mac_roman")   # nothing reads it as text but the code page that is not offered
        guesses = CharsetMatches([_guess("cp1252"), _guess("cp437")])

        assert [match.encoding for match in _written_readings(guesses, sample)] == ["cp1252", "cp437"]

    @pytest.mark.parametrize("encoding", ["cp932", "gb18030", "big5", "utf_16_le", "cp037", "cp500", "cp424", "no-such-codec"])
    def test_code_pages_of_several_bytes_or_without_ascii_are_not_judged(self, encoding):
        """A Japanese `、` stands between two ideographs, and EBCDIC reads ASCII bytes as other letters or as nothing (EBCDIC
        Hebrew leaves some undefined): no shape of Latin text says anything there."""
        from opendockit.extractors._encoding import _judged

        assert not _judged(encoding)
        assert _judged("cp1252") and _judged("mac_roman") and _judged("cp1251")

    def test_text_in_ebcdic_hebrew_is_still_read(self):
        """Judging whether a guess could be judged decoded the bytes of ASCII strictly, and raised for EBCDIC Hebrew: eight
        files of a public data set were refused as corrupted."""
        text = "Source: haggadah\nשלום עולם, מה נשמע? " * 30

        decoded, encoding = decode_text(text.encode("cp424"))

        assert (decoded, encoding) == (text, "cp424")

    def test_the_first_thousand_places_are_judged(self):
        """A code page that misreads a text misreads the same bytes everywhere, so only the first places outside ASCII are
        looked at: a 200 KB sample took 5 ms more to judge whole."""
        from charset_normalizer import CharsetMatches

        from opendockit.extractors._encoding import _JUDGED_PLACES, _written_readings

        filler = " \xa9 ".encode("cp1252") * _JUDGED_PLACES   # one place each, read alike by both code pages
        spot = "pid\xe4tt ok".encode("cp1252")   # `pid‰tt` in Macintosh Roman
        guesses = CharsetMatches([_guess("mac_roman"), _guess("cp1252")])

        assert [match.encoding for match in _written_readings(guesses, spot + filler)] == ["cp1252"]
        assert [match.encoding for match in _written_readings(guesses, filler + spot)] == ["mac_roman", "cp1252"]

    def test_arabic_with_a_mark_after_a_space_keeps_its_code_page(self):
        """Arabic text holds a vowel mark after a space now and then: that is no Latin shape, and Windows-1256 stays."""
        text = "يولد جميع الناس أحرار\u064bا متساوين في الكرامة والحقوق. " * 20 + " \u064eالحرية"

        assert decode_text(text.encode("cp1256")) == (text, "cp1256")


class TestHtmlDeclaredCharset:
    """HTML did not look at the document's charset declaration, so documents declaring `windows-1252` or `shift_jis` were garbled
    as CP949, without a warning."""

    @pytest.mark.parametrize(
        ("declaration", "text", "codec", "encoding"),
        [
            ('<meta charset="windows-1252">', "Àpropos: «Été» coûte 5 £", "cp1252", "cp1252"),
            ('<meta charset="iso-8859-1">', "Señor Müller – naïve", "cp1252", "cp1252"),
            ("<meta charset=shift_jis>", "これは日本語のテキストです。売上報告書。", "shift_jis", "cp932"),
            ('<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=gb2312">', "这是中文文本。销售报告。", "gb2312", "gbk"),
            ('<meta http-equiv="Content-Type" content="text/html; charset=windows-1251">', "Привет, мир", "cp1251", "cp1251"),
            ('<meta charset="ks_c_5601-1987">', "똠방각하 회의록", "cp949", "cp949"),
        ],
        ids=["windows-1252", "latin-1", "shift_jis", "gb2312", "windows-1251", "ks_c_5601"],
    )
    def test_declared_charset_is_used_when_it_decodes_strictly(self, declaration, text, codec, encoding):
        html = f"<html><head>{declaration}<title>T</title></head><body><p>{text}</p></body></html>"

        result = convert(html.encode(codec), "a.html")

        assert result.text == f"# T\n\n{text}"  # the <title> above a body with no heading element (TestTitleWhenTheBodyHasNoHeading)
        assert result.metadata["encoding"] == encoding
        assert not result.warnings

    def test_encoding_of_the_xml_declaration_is_used(self):
        html = '<?xml version="1.0" encoding="Shift_JIS"?><html><body><p>売上報告書</p></body></html>'

        result = convert(html.encode("shift_jis"), "a.html")

        assert result.text == "売上報告書"

    @pytest.mark.parametrize(
        ("declared", "codec", "encoding"),
        [("euc-kr", "utf-8", "utf-8"), ("iso-8859-1", "cp949", "cp949"), ("utf-8", "cp949", "cp949"), ("no-such-charset", "cp949", "cp949")],
        ids=["euc-kr-but-utf-8", "latin-1-but-cp949", "utf-8-but-cp949", "unknown-name"],
    )
    def test_declaration_that_does_not_match_the_bytes_is_not_trusted(self, declared, codec, encoding):
        """Korean pages with a false declaration (UTF-8 labelled EUC-KR, CP949 carrying the server default ISO-8859-1) are judged by
        their content."""
        html = f'<html><head><meta charset="{declared}"></head><body><p>한글 회의록입니다</p></body></html>'

        result = convert(html.encode(codec), "a.html")

        assert result.text == "한글 회의록입니다"
        assert result.metadata["encoding"] == encoding

    def test_replaced_bytes_are_reported(self):
        """Only HTML did not add the replacement-character warning (TXT and CSV do)."""
        html = "<html><body><p>" + "안녕하십니까 회의록입니다 " * 20 + "</p></body></html>"
        data = html.encode("cp949").replace("회의록".encode("cp949"), "회의록".encode("cp949") + b"\xc9\xa1", 1)

        result = convert(data, "a.html")

        assert "회의록입니다" in result.text
        assert any("were replaced with �" in warning for warning in result.warnings)


def _jis_pair(character: str) -> bytes:
    """The row and cell of a character of JIS X 0208 with the rows Japanese systems add, as two bytes of EUC-JP: from
    Python's codec where it has the character, else from its bytes in Windows-31J."""
    try:
        return character.encode("euc_jp")
    except UnicodeEncodeError:
        lead, trail = character.encode("cp932")
        row = (lead - (0x81 if lead <= 0x9F else 0xC1)) * 2 + (1 if trail < 0x9F else 2)
        cell = trail - 0x3F - (trail >= 0x80) if trail < 0x9F else trail - 0x9E
        return bytes((row + 0xA0, cell + 0xA0))


def _euc_jp(text: str) -> bytes:
    return b"".join(character.encode("ascii") if character.isascii() else _jis_pair(character) for character in text)


def _iso_2022_jp(text: str) -> bytes:
    """ISO-2022-JP as a Japanese mail program writes it: JIS X 0208 between its two designations, ASCII outside."""
    written, wide = b"", False
    for character in text:
        if character.isascii() == wide:
            written, wide = written + (b"\x1b(B" if wide else b"\x1b$B"), not wide
        written += character.encode("ascii") if character.isascii() else bytes(byte & 0x7F for byte in _jis_pair(character))
    return written + (b"\x1b(B" if wide else b"")


# A business mail: a company mark, a circled number, a Roman numeral, and a name of two kanji NEC took from IBM
_JAPANESE = ("\u304a\u4e16\u8a71\u306b\u306a\u3063\u3066\u304a\u308a\u307e\u3059\u3002\u3231\u5c71\u7530\u5546\u4e8b\u306e"
             "\u9ad9\ufa11\u3067\u3059\u3002\u8cc7\u6599\u2460\u3068\u7b2c\u2161\u7ae0\u3092\u9001\u4ed8\u3057\u307e\u3059\u3002")
_PLAIN_JAPANESE = "\u304a\u4e16\u8a71\u306b\u306a\u3063\u3066\u304a\u308a\u307e\u3059\u3002\u5c71\u7530\u5546\u4e8b\u3067\u3059\u3002"


class TestDeclaredCharsetsReadAsBrowsersReadThem:
    """A declared charset is read as browsers read it where the codec of its name reads less.

    EUC-JP and ISO-2022-JP: Japanese systems fill rows of JIS X 0208 the standard leaves empty (the circled numbers and
    Roman numerals of NEC's row 13, kanji of names in rows 89 to 92). One such character failed the strict reading of
    the whole text, which then went to the guess: a mail came out as `$B$*@$OC…`, a page as Chinese characters labelled
    Big5. ISO-8859-9, TIS-620 and ISO-8859-11: the bytes 0x80 to 0x9F are the quotes, dashes and euro sign of the
    Windows page, and were cleaned away as controls."""

    @pytest.mark.parametrize("declared", ["euc-jp", "EUC-JP", "ujis"])
    def test_euc_jp_with_the_characters_japanese_systems_add(self, declared):
        assert decode_text(_euc_jp(_JAPANESE + " ABC"), declared) == (_JAPANESE + " ABC", "euc_jp")

    @pytest.mark.parametrize("declared", ["iso-2022-jp", "ISO-2022-JP", "csISO2022JP"])
    def test_iso_2022_jp_with_the_characters_japanese_systems_add(self, declared):
        text = f"Re: {_JAPANESE} (1/2)\r\n{_PLAIN_JAPANESE}\r\n{_JAPANESE}"

        assert decode_text(_iso_2022_jp(text), declared) == (text, "iso2022_jp")

    def test_text_the_codec_reads_is_read_by_it_as_before(self):
        for data, declared in ((_PLAIN_JAPANESE.encode("euc_jp"), "euc-jp"), (_PLAIN_JAPANESE.encode("iso2022_jp"), "iso-2022-jp"),
                               ("\uff8a\uff9d\uff76\uff78 \u6f22\u5b57".encode("euc_jp"), "euc-jp")):
            assert decode_text(data, declared)[0] == data.decode(declared)

    def test_a_page_and_a_mail_in_those_charsets(self):
        page = b'<html><head><meta charset="euc-jp"></head><body><p>' + _euc_jp(_JAPANESE) + b"</p></body></html>"
        mail = (b"Subject: =?ISO-2022-JP?B?" + base64.b64encode(_iso_2022_jp("\u8cc7\u6599\u2460")) + b"?=\r\nFrom: a@example.com\r\n"
                b"MIME-Version: 1.0\r\nContent-Type: text/plain; charset=iso-2022-jp\r\n\r\n" + _iso_2022_jp(_JAPANESE) + b"\r\n")

        assert convert(page, "a.html").text == _JAPANESE
        result = convert(mail, "a.eml")
        assert result.text == f"Subject: \u8cc7\u6599\u2460\nFrom: a@example.com\n\n{_JAPANESE}"
        assert result.warnings == []

    @pytest.mark.parametrize("data", [
        _euc_jp(_PLAIN_JAPANESE) + b"\xaf\xa1",          # row 15: empty in the standard and in Windows-31J
        _euc_jp(_PLAIN_JAPANESE) + b"\xad\xbf",          # a cell of row 13 Windows-31J leaves empty
        _euc_jp(_PLAIN_JAPANESE) + b"\xad",               # half a pair
        _euc_jp(_PLAIN_JAPANESE) + b"\xad\x41",          # a second byte that is none of a pair
    ])
    def test_bytes_no_japanese_system_writes_are_not_read_as_euc_jp(self, data):
        from opendockit.extractors._encoding import _as_declared

        assert _as_declared(data, "euc_jp") == (None, "euc_jp")

    @pytest.mark.parametrize("data", [
        b"\x1b$B-!-\x1b(B",                               # half a pair before the return to ASCII
        b"\x1b$B/!\x1b(B",                                # row 15
        b"\x1b$(D-!\x1b(B",                               # JIS X 0212, which has no vendor rows
        b"\x1b$B-!\n-!\x1b(B",                           # a line break inside the pairs
        b"abc \x1b$B\xa4\xa2\xa4\xa4\x1b(B def",             # EUC-JP between the designations
        b"\x1b$B\x0e1\x0e2\x1b(B",                        # shift characters, which would be half-width katakana
        b"\x1b$B-! \x1b(B",                               # a space among the pairs
    ])
    def test_bytes_no_japanese_system_writes_are_not_read_as_iso_2022_jp(self, data):
        from opendockit.extractors._encoding import _as_declared

        assert _as_declared(data, "iso2022_jp") == (None, "iso2022_jp")

    @pytest.mark.timing
    def test_many_vendor_characters_are_read_in_linear_time(self):
        data = _euc_jp("\u2460" * 200_000)
        started = time.perf_counter()

        assert decode_text(data, "euc-jp")[0] == "\u2460" * 200_000
        assert decode_text(_iso_2022_jp("\u2460" * 200_000), "iso-2022-jp")[0] == "\u2460" * 200_000
        assert time.perf_counter() - started < allowed(5)  # about a second

    @pytest.mark.parametrize(("declared", "data", "expected"), [
        ("iso-8859-9", b"Fiyat: 100 \x80 \x93indirim\x94 \xfeimdi ba\xfelad\xfd \x96 ka\xe7\xfdrmay\xfdn\x85",
         ("Fiyat: 100 \u20ac \u201cindirim\u201d \u015fimdi ba\u015flad\u0131 \u2013 ka\u00e7\u0131rmay\u0131n\u2026", "cp1254")),
        ("latin5", b"\x80 \xfe", ("\u20ac \u015f", "cp1254")),
        ("tis-620", b"\xc3\xd2\xa4\xd2 \x93100\x94 \xba\xd2\xb7\x85", ("\u0e23\u0e32\u0e04\u0e32 \u201c100\u201d \u0e1a\u0e32\u0e17\u2026", "cp874")),
        ("iso-8859-11", b"\xc3\xd2\xa4\xd2 \x80", ("\u0e23\u0e32\u0e04\u0e32 \u20ac", "cp874")),
    ])
    def test_the_signs_of_the_windows_page_in_an_iso_page(self, declared, data, expected):
        assert decode_text(data, declared) == expected

    @pytest.mark.parametrize(("declared", "data"), [("iso-8859-9", b"\xfeimdi \x81 ba\xfelad\xfd"),   # 0x81: no character of Windows-1254
                                                     ("iso-8859-11", b"\xc3\xd2\xa4\xd2 \x81")])
    def test_a_byte_the_windows_page_does_not_have_leaves_the_iso_page(self, declared, data):
        text, encoding = decode_text(data, declared)

        assert (text, encoding) == (data.decode(declared), codecs.lookup(declared).name)

    def test_a_header_word_in_such_a_charset(self):
        mail = (b"Subject: =?iso-8859-9?Q?100_=80_=FEimdi?=\r\nFrom: a@example.com\r\nMIME-Version: 1.0\r\n"
                b"Content-Type: text/plain; charset=iso-8859-9\r\n\r\n100 \x80 \x93indirim\x94\r\n")

        assert convert(mail, "a.eml").text == "Subject: 100 \u20ac \u015fimdi\nFrom: a@example.com\n\n100 \u20ac \u201cindirim\u201d"


class TestHtmlInlineRendering:
    def test_line_break_inside_a_table_cell_is_kept(self):
        """After a `<br>` inside a cell was turned into a newline character, whitespace cleanup merged it into a space, giving
        `A-100 B-200`."""
        html = "<table><tr><th>모델</th><th>비고</th></tr><tr><td>A-100<br>B-200</td><td>첫 줄<br/>\n  둘째 줄</td></tr></table>"

        result = convert(html.encode(), "a.html")

        assert result.text == "| 모델 | 비고 |\n| --- | --- |\n| A-100<br>B-200 | 첫 줄<br>둘째 줄 |"

    def test_heading_and_caption_use_the_same_inline_rendering_as_paragraphs(self):
        """Headings and table captions had a space inserted at every inline tag, giving `H _2 O` and `인사 발령`."""
        html = ("<h2>H<sub>2</sub>O 농도 10<sup>6</sup> 기준</h2><h3>인사<em>발령</em> <b>공지</b></h3>"
                "<table><caption>표 1. CO<sub>2</sub> <i>배출</i>량</caption><tr><th>연도</th><th>값</th></tr><tr><td>2024</td><td>1</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("## H_2O 농도 10^6 기준\n\n### 인사발령 공지\n\n표 1. CO_2 배출량\n\n"
                               "| 연도 | 값 |\n| --- | --- |\n| 2024 | 1 |")

    def test_heading_with_line_breaks_and_blocks_is_one_line(self):
        html = "<h1>첫 줄<br>둘째 줄<div>셋째</div></h1><h2><ul><li>목록</li><li>제목</li></ul></h2>"

        result = convert(html.encode(), "a.html")

        assert result.text == "# 첫 줄 둘째 줄 셋째\n\n## 목록 제목"

    def test_table_footer_written_before_the_body_goes_last(self):
        """HTML4 had `<tfoot>` written before `<tbody>`. Reading in document order put the total row before the data."""
        html = ("<table><thead><tr><th>항목</th><th>금액</th></tr></thead><tfoot><tr><td>합계</td><td>300</td></tr></tfoot>"
                "<tbody><tr><td>가</td><td>100</td></tr><tr><td>나</td><td>200</td></tr></tbody></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "| 항목 | 금액 |\n| --- | --- |\n| 가 | 100 |\n| 나 | 200 |\n| 합계 | 300 |"


class TestDeepGenericNesting:
    """The parser nests unclosed inline tags one level deeper on every line. Rendering used three recursion levels per DOM level,
    so a recursion limit error occurred at about 330 levels and the document was rejected as a 'corrupted document' (the `<font>`
    and `<center>` of old editors, an unclosed `<b>`)."""

    @pytest.mark.parametrize("depth", [331, 5_000])
    def test_unclosed_inline_tags_on_every_line_keep_every_line(self, depth):
        html = "".join(f"<font color=red>줄 {index}<br>" for index in range(depth))

        result = convert(html.encode(), "a.html")

        assert result.text.split("\n") == [f"줄 {index}" for index in range(depth)]

    @pytest.mark.parametrize(
        "html",
        [
            "<center>가운데 " * 5_000 + "가장 안쪽",
            "<div>" * 5_000 + "가장 안쪽" + "</div>" * 5_000,
            "<p>" + "<b>굵게 " * 5_000 + "가장 안쪽",
            "<blockquote>" * 5_000 + "가장 안쪽",
            "<del>" * 5_000 + "가장 안쪽",
            "<sup>" * 5_000 + "가장 안쪽",
        ],
        ids=["center", "div", "bold", "blockquote", "del", "sup"],
    )
    @pytest.mark.timing
    def test_deep_wrappers_are_read_quickly(self, html):
        import time

        started = time.perf_counter()
        result = convert(html.encode(), "a.html")

        assert time.perf_counter() - started < 5
        assert "가장 안쪽" in result.text


class TestFormValues:
    """The values entered in a saved e-approval or web form live in tag attributes and inside form elements. input, select and
    textarea were removed whole, so the values vanished."""

    def test_filled_in_values_are_kept(self):
        html = ("<table><tr><th>성명</th><td><input type='text' value='홍길동'></td></tr>"
                "<tr><th>종류</th><td><select><option>연차</option><option selected>반차</option></select></td></tr>"
                "<tr><th>사유</th><td><textarea>개인 사정으로 인한 연차\n둘째 줄</textarea></td></tr></table>")

        result = convert(html.encode(), "a.html")

        # a name | value table whose name cells are th has no header row (test_core_html.py::TestNameValueTablesWithRowHeaders)
        assert result.text == ("| | |\n| --- | --- |\n| 성명 | 홍길동 |\n| 종류 | 반차 |\n| 사유 | 개인 사정으로 인한 연차<br>둘째 줄 |")

    def test_check_boxes_and_radio_buttons_use_the_same_marks_as_docx_form_fields(self):
        html = ("<p><input type=checkbox checked> 동의 <input type=checkbox> 거부</p>"
                "<p><input type=radio name=a> 오전<input type=radio name=a checked> 오후</p>")

        result = convert(html.encode(), "a.html")

        assert result.text == "☒ 동의 ☐ 거부\n\n☐ 오전 ☒ 오후"

    def test_suggestions_of_a_datalist_are_left_out(self):
        """A browser never draws a `<datalist>` (the suggestions of an input), nor a fallback `<select>` inside one: its
        options came out glued into one word after the field."""
        countries = ["Afghanistan", "Albania", "Algeria"]
        html = ("<form><label>Country <input list='c' value='Korea'></label><datalist id='c'>"
                + "".join(f"<option value='{name}'>" for name in countries) + "</datalist></form>"
                + "<label>City <input list='d'></label><datalist id='d'>" + "".join(f"<option>{name}</option>" for name in countries)
                + "</datalist><p>Region <input list='e' value='Asia'><datalist id='e'>or pick: <select><option>Europe</option>"
                "</select></datalist></p><p>Submit by Friday.</p>")

        assert convert(html.encode(), "a.html").text == "Country Korea\n\nCity\n\nRegion Asia\n\nSubmit by Friday."

    def test_select_without_a_choice_shows_the_first_option_and_multiple_shows_every_choice(self):
        html = ("<p>지역: <select><option>서울</option><option>부산</option></select></p>"
                "<p>과목: <select multiple><option selected>국어</option><option>영어</option><option selected>수학</option></select></p>"
                "<p>없음: <select multiple><option>가</option></select>끝</p>")

        result = convert(html.encode(), "a.html")

        assert result.text == "지역: 서울\n\n과목: 국어, 수학\n\n없음: 끝"

    def test_inputs_that_carry_no_content_are_dropped(self):
        html = ("<form><input type=hidden value=토큰><input type=password value=비밀><input type=submit value=전송>"
                "<input type=button value=단추><input type=reset value=초기화><input type=file value=파일>"
                "<input type=image value=그림 alt=그림단추><input type=text value='' placeholder='이름을 입력'>"
                "<input type=text placeholder=검색어><button>누르기</button><textarea placeholder=내용></textarea>"
                "<input value=기본종류><input type=NUMBER value=3></form>")

        result = convert(html.encode(), "a.html")

        assert result.text == "기본종류 3"

    def test_check_box_used_as_a_menu_toggle_is_not_a_form_value(self):
        """The check box (`role="button"`) that opens and closes a dropdown menu on every Wikipedia article came out as ☐ in the body."""
        html = "<p>본문<input type=checkbox role=button class=dropdown-checkbox> <input type=checkbox role=switch checked> 알림</p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "본문 ☒ 알림"

    def test_hidden_form_controls_are_dropped(self):
        html = "<p>보임<input type=text value=숨김 style='display:none'><input type=checkbox hidden></p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "보임"

    @pytest.mark.timing
    def test_thousands_of_form_controls_are_replaced_in_linear_time(self):
        """Replacing form elements with bs4 `replace_with` searches the parent's child list linearly for the position, which was
        quadratic in the number of siblings (16,000 controls in one form: 5.6 s). The elements are turned into text in place."""
        unit = ('<input type="text" value="값"><input type="checkbox" checked>'
                "<select><option>a</option><option selected>b</option></select><textarea>t</textarea>")
        html = f"<form>{unit * 4000}</form>"

        started = time.perf_counter()
        result = convert(html.encode(), "a.html")
        elapsed = time.perf_counter() - started

        assert result.text.count("값") == 4000 and result.text.count("☒") == 4000 and result.text.count(" b ") == 4000
        assert elapsed < 4.0

    def test_a_select_left_open_shows_its_own_option_not_one_of_the_select_inside_it(self):
        """lxml puts the next select inside a select left open (in its last option when that is left open too). The outer select
        read the options of the inner one as its own, so it showed the inner select's chosen option, or the text of the inner
        select after its own option's."""
        inside = ("<p>Q1 <select><option>Yes</option><option>No</option><p>Q2 <select><option>Red</option>"
                  "<option selected>Blue</option></select></select></p><p>end</p>")
        in_the_option = ("<p>Q3 <select><option>Up<option selected>Down<select><option>Left</option>"
                         "<option>Right</option></select></select></p><p>end</p>")

        assert convert(inside.encode(), "a.html").text == "Q1 Yes\n\nend"
        assert convert(in_the_option.encode(), "a.html").text == "Q3 Down\n\nend"

    @pytest.mark.timing
    def test_selects_left_open_take_linear_time(self):
        """lxml nests every select left open inside the one before it, and each select read the options and text of all the
        selects inside it, also those the select around it had already replaced: 8,000 questions (607 KB) took 20 seconds."""
        def seconds(count: int) -> float:
            data = "".join(f'<p>Question {index}: <select name="q{index}"><option>Yes</option><option selected>No</option>'
                           for index in range(count)).encode()
            return fastest(lambda: convert(data, "a.html"))

        small, large = seconds(2_000), seconds(8_000)

        assert large < 8 * small + 0.5


class TestRuby:
    """Row of html.md: ruby is `base(annotation)`, the shape of HWP/HWPX dutmal, DOCX and ODF ruby (`_notation.format_dutmal`).
    Without `<rp>` the annotation was glued to the base (`東京とうきょう`)."""

    @pytest.mark.parametrize(("html", "expected"), [
        ("<p><ruby>東京<rt>とうきょう</rt></ruby>に行く</p>", "東京(とうきょう)に行く"),
        ("<p><ruby>大韓民國<rt>대한민국</rt></ruby> 만세</p>", "大韓民國(대한민국) 만세"),
        ("<p><ruby>\n  東京\n  <rt> とうきょう </rt>\n</ruby>に</p>", "東京(とうきょう)に"),
    ])
    def test_annotation_follows_its_base_in_parentheses(self, html, expected):
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.parametrize(("html", "expected"), [
        ("<p><ruby>New <em>York</em><rt>NY</rt></ruby> City</p>", "New York(NY) City"),
        ("<p><ruby><span>United</span> <span>States</span><rt>US</rt></ruby></p>", "United States(US)"),
        ("<p><ruby>ab<br>cd<rt>x</rt></ruby> z</p>", "ab\ncd(x) z"),
        ("<pre><ruby>a  b\nc<rt>x</rt></ruby>\nline2</pre>", "```\na  b\nc(x)\nline2\n```"),
    ])
    def test_whitespace_and_line_breaks_of_a_base_are_kept(self, html, expected):
        """Gathered child by child and stripped, the words of a base ran together (`NewYork(NY)`), a line break in it was lost
        and a code line lost its spacing."""
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.parametrize(("html", "expected"), [
        ("<p><ruby>漢字<rp>(</rp><rt>かんじ</rt><rp>)</rp></ruby></p>", "漢字(かんじ)"),
        ("<p><ruby>漢字<rp>（</rp><rt>かんじ</rt><rp>）</rp></ruby></p>", "漢字(かんじ)"),
        ("<p><ruby>漢字<rt>(かんじ)</rt></ruby></p>", "漢字(かんじ)"),
        ("<p><ruby>漢字<rt>(かん)(じ)</rt></ruby></p>", "漢字((かん)(じ))"),
    ])
    def test_parentheses_are_never_doubled(self, html, expected):
        """The `<rp>` fallback parentheses are left out, and so is a pair around the whole annotation; parentheses that do not
        enclose all of it stay."""
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.parametrize(("html", "expected"), [
        ("<p><ruby>漢<rt>かん</rt>字<rt>じ</rt></ruby></p>", "漢(かん)字(じ)"),
        ("<p><ruby><rb>漢</rb><rb>字</rb><rt>かん</rt><rt>じ</rt></ruby></p>", "漢(かん)字(じ)"),
        ("<p><ruby><rb>漢</rb><rb>字</rb><rt>かんじ</rt></ruby></p>", "漢字(かんじ)"),
        ("<p><ruby><rb>旧</rb><rb>金</rb><rb>山</rb><rt>jiù</rt><rt>jīn</rt><rt>shān</rt><rtc>San Francisco</rtc></ruby></p>",
         "旧(jiù)金(jīn)山(shān)(San Francisco)"),
        ("<p><ruby>漢字<rtc><rp>(</rp><rt>かん</rt><rt>じ</rt><rp>)</rp></rtc></ruby></p>", "漢字(かんじ)"),
        ("<p><ruby><ruby>東<rt>とう</rt></ruby>京<rt>Tokyo</rt></ruby></p>", "東(とう)京(Tokyo)"),
    ])
    def test_several_bases_and_annotations(self, html, expected):
        """Each annotation goes with the base before it; `<rb>` bases and as many `<rt>` after them are paired in order;
        an `<rtc>` annotates its whole segment; a ruby inside a ruby is read first."""
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.parametrize(("html", "expected"), [
        ("<p><ruby>漢字<rt></rt></ruby>です</p>", "漢字です"),
        ("<p><ruby>漢字<rt> </rt><rp>(</rp><rp>)</rp></ruby>です</p>", "漢字です"),
        ("<p>a<ruby><rt>b</rt></ruby>c</p>", "abc"),
    ])
    def test_empty_annotation_or_base_adds_no_parentheses(self, html, expected):
        assert convert(html.encode(), "a.html").text == expected

    def test_ruby_in_a_strikethrough_a_table_and_a_heading(self):
        html = ("<h2><ruby>東京<rt>とうきょう</rt></ruby></h2><p><del><ruby>東京<rt>とうきょう</rt></ruby></del>へ</p>"
                "<table><tr><th>都市</th><th>人口</th></tr><tr><td><ruby>大阪<rt>おおさか</rt></ruby></td><td>270</td></tr></table>")

        assert convert(html.encode(), "a.html").text == ("## 東京(とうきょう)\n\n~~東京(とうきょう)~~へ\n\n"
                                                         "| 都市 | 人口 |\n| --- | --- |\n| 大阪(おおさか) | 270 |")

    def test_rubies_nested_in_each_other_are_read_from_the_inside_out(self):
        # Not wrapped in a `<p>`: `<pre>` is a block, and HTML5 closes an open paragraph — and the ruby inside it — at its
        # start tag, which libxml2's older parser does not. That rule is about paragraphs, not about ruby, so the ruby is
        # pinned here on markup both parsers build the same tree for.
        html = "<ruby><ruby>漢<rt>かん</rt></ruby>字<rt>outer</rt></ruby>と<ruby>a<pre> b  c </pre><rt>x</rt></ruby>"

        assert convert(html.encode(), "a.html").text == "漢(かん)字(outer)とa b c(x)"

    def test_rubies_past_the_nesting_bound_are_plain_text(self):
        """Rubies are read as ruby down to eight levels; a deeper one gives its bases and annotations one after another."""
        html = "<p>" + "<ruby>a<rt>r</rt>" * 10 + "b" + "</ruby>" * 10 + "</p>"

        assert convert(html.encode(), "a.html").text == "a(r)" * 8 + "ararb"

    @pytest.mark.parametrize(("html", "expected"), [
        ("<p><ruby>水<rt>H<sub>2</sub>O</rt></ruby>を飲む</p>", "水(H_2O)を飲む"),
        ("<p><ruby>面積<rt>m<sup>2</sup></rt></ruby></p>", "面積(m^2)"),
        ("<p><ruby>円<rt><math><mi>π</mi><msup><mi>r</mi><mn>2</mn></msup></math></rt></ruby></p>", "円($πr^2$)"),
        ("<p><ruby>名<rt><textarea>な</textarea></rt></ruby> <ruby>名<rt><select><option selected>な</option></select></rt>"
         "</ruby></p>", "名(な) 名(な)"),
        ("<p>a<rt>H<sub>2</sub>O</rt>b</p>", "aH_2Ob"),
    ])
    def test_scripts_controls_and_equations_inside_an_annotation_are_read(self, html, expected):
        """bs4 makes the strings inside an `<rt>` a kind of its own, which the text of any other element leaves out. Scripts,
        equations and form values are read before rubies, so inside an annotation they read as empty and were lost
        (`水(HO)`, `円($^{}$)`), an `<rt>` outside a ruby too."""
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.timing
    def test_nested_rubies_take_linear_time(self):
        """Each ruby walked up to the root, and every inner ruby was replaced in the tree in turn: 20,000 rubies nested in each
        other (280 KB) took 32 seconds. Measured against the same nesting of spans."""
        def elapsed(tag: str) -> float:
            data = ("<p>" + f"<{tag}>a" * 20_000 + "<rt>x</rt>" + f"</{tag}>" * 20_000 + "</p>").encode()
            return fastest(lambda: convert(data, "a.html"))

        spans = elapsed("span")

        assert elapsed("ruby") < 3 * spans + 0.5


class TestHeaderRowsOfThOnlyTables:
    def test_table_made_only_of_th_cells_keeps_its_rows(self):
        """With no thead, every top row made only of th was counted as a header row, so a table whose cells are all th was merged
        into a single header row."""
        html = ("<table><tr><th>이름</th><th>홍길동</th></tr><tr><th>부서</th><th>영업</th></tr>"
                "<tr><th>직급</th><th>과장</th></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "| 이름 | 홍길동 |\n| --- | --- |\n| 부서 | 영업 |\n| 직급 | 과장 |"

    def test_two_header_rows_followed_by_data_rows_are_still_merged(self):
        html = ("<table><tr><th rowspan=2>구분</th><th colspan=2>요금</th></tr><tr><th>정가</th><th>할인가</th></tr>"
                "<tr><td>성인</td><td>100</td><td>80</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "| 구분 | 요금 정가 | 요금 할인가 |\n| --- | --- | --- |\n| 성인 | 100 | 80 |"

    _BODY = "<tbody><tr><td>Kim</td><td>90</td></tr><tr><td>Lee</td><td>80</td></tr></tbody>"

    @pytest.mark.parametrize("header", [
        "<thead><tr><th></th><th>&nbsp;</th></tr></thead>",                                     # kept for the widths
        '<tr><th><i class="icon-user"></i></th><th><i class="icon-star"></i></th></tr>',         # an icon each
        "<thead><tr><th></th><th></th></tr><tr><th> </th><th></th></tr></thead>",
    ])
    def test_a_header_without_text_names_no_column(self, header):
        """The empty rows are left out of the drawing, so the first row of data was written as the names of the columns."""
        text = convert(f"<table>{header}{self._BODY}</table>".encode(), "a.html").text

        assert text == "| | |\n| --- | --- |\n| Kim | 90 |\n| Lee | 80 |"

    @pytest.mark.parametrize(("header", "first"), [
        ("<thead><tr><th></th><th>Score</th></tr></thead>", "| | Score |"),                    # one name is a header
        ('<tr><th><img src="a.png" alt="Name"></th><th></th></tr>', "| [Image: Name] | |"),     # so is a picture with its text
        ("<thead><tr></tr></thead>", "| Kim | 90 |"),                                          # a header group without a cell
        ("<thead><tr><th colspan=2></th></tr></thead>", "| Kim | 90 |"),                        # one empty cell across: a gap
    ])
    def test_a_header_that_says_something_is_read_as_before(self, header, first):
        assert convert(f"<table>{header}{self._BODY}</table>".encode(), "a.html").text.split("\n")[0] == first

    @pytest.mark.parametrize("header", [
        "<tr><th></th><th></th></tr><tr><th>Name</th><th>Score</th></tr>",
        "<thead><tr><th></th><th></th></tr></thead><tr><th>Name</th><th>Score</th></tr>",
        "<thead><tr><th></th><th></th></tr></thead><thead><tr><th>Name</th><th>Score</th></tr></thead>",
        "<tr><th></th><th></th></tr><tr><th> </th><th></th></tr><tr><th>Name</th><th>Score</th></tr>",
        "<tr><th></th><th></th></tr><tr><td><b>Name</b></td><td><strong>Score</strong></td></tr>",
    ])
    def test_the_names_under_an_empty_row_are_the_header(self, header):
        text = convert(f"<table>{header}{self._BODY}</table>".encode(), "a.html").text

        assert text == "| Name | Score |\n| --- | --- |\n| Kim | 90 |\n| Lee | 80 |"

    def test_a_header_group_written_after_the_body_goes_first(self):
        """A browser draws the first thead of a table on top wherever it is written. Its row came out as the last row
        of data, and the first row of data as the names of the columns."""
        header = "<thead><tr><th>Name</th><th>Score</th></tr></thead>"
        footer = "<tfoot><tr><td>Sum</td><td>170</td></tr></tfoot>"
        expected = "| Name | Score |\n| --- | --- |\n| Kim | 90 |\n| Lee | 80 |"

        assert convert(f"<table>{self._BODY}{header}</table>".encode(), "a.html").text == expected
        assert convert(f"<table>{footer}{self._BODY}{header}</table>".encode(), "a.html").text == expected + "\n| Sum | 170 |"

    def test_a_two_row_header_group_written_after_the_body_is_joined_as_one_on_top(self):
        html = ("<table><tbody><tr><td>Kim</td><td>90</td><td>1</td></tr><tr><td>Lee</td><td>80</td><td>2</td></tr></tbody>"
                "<thead><tr><th rowspan=2>Name</th><th colspan=2>Score</th></tr><tr><th>mid</th><th>final</th></tr></thead></table>")

        assert convert(html.encode(), "a.html").text == ("| Name | Score mid | Score final |\n| --- | --- | --- |\n"
                                                         "| Kim | 90 | 1 |\n| Lee | 80 | 2 |")

    def test_only_the_first_header_group_goes_on_top(self):
        """A second thead is a group of rows where it stands, as a browser draws it; so is the thead of a table in a cell."""
        html = ("<table><thead><tr><th>Name</th><th>Score</th></tr></thead><tbody><tr><td>Kim</td><td>90</td></tr></tbody>"
                "<thead><tr><th>Name2</th><th>Score2</th></tr></thead><tbody><tr><td>Lee</td><td>80</td></tr></tbody></table>")

        assert convert(html.encode(), "a.html").text == "| Name | Score |\n| --- | --- |\n| Kim | 90 |\n| Name2 | Score2 |\n| Lee | 80 |"


class TestNestedScriptsAndStrikethrough:
    def test_nested_superscript_marks_the_inner_one_first(self):
        """The text of the outer script was gathered whole, giving `e^{x2}`."""
        html = "<p>e<sup>x<sup>2</sup></sup>, a<sub>n<sub>k</sub></sub>, 10<sup>6</sup>, 21<sup>st</sup></p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "e^{x^2}, a_{n_k}, 10^6, 21st"

    def test_struck_through_text_is_marked(self):
        """Struck-through text came out as plain text, so `정가 10,000원 8,000원` read as two valid values."""
        html = ("<p>정가 <del>10,000원</del> 8,000원, <s> 품절 </s>재입고, <strike>구<b>판</b></strike>, 빈<del> </del>칸<s></s></p>"
                "<table><tr><th>품목</th><th>가격</th></tr><tr><td>가</td><td><del>100</del> 80</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("정가 ~~10,000원~~ 8,000원, ~~품절~~ 재입고, ~~구판~~, 빈 칸\n\n"
                               "| 품목 | 가격 |\n| --- | --- |\n| 가 | ~~100~~ 80 |")

    def test_strikethrough_inside_strikethrough_is_marked_once(self):
        html = "<p><del>바깥 <s>안쪽</s> 끝</del></p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "~~바깥 안쪽 끝~~"

    INNER = "<table><tr><th>대상</th><th>금액</th></tr><tr><td>청년</td><td>50</td></tr><tr><td>노인</td><td>20</td></tr></table>"

    def test_strikethrough_around_a_table_in_an_html_table_cell_closes_outside_the_inner_table(self):
        """When the outer table is an HTML table and the table inside a cell is kept as is, the closing `~~` attached to the last
        cell of the inner table ('20~~'), so the pair crossed the table boundary."""
        html = (f"<table><tr><th colspan=2>제목</th><th>비고</th></tr><tr><td>설명</td><td colspan=2><del>취소된 표 {self.INNER}</del>"
                "</td></tr><tr><td>가</td><td>b</td><td>c</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert ("<td colspan=\"2\">~~취소된 표 <table><tr><th>대상</th><th>금액</th></tr><tr><td>청년</td><td>50</td></tr>"
                "<tr><td>노인</td><td>20</td></tr></table>~~</td>") in result.text

    def test_strikethrough_around_a_table_flattened_into_a_markdown_cell_is_unchanged(self):
        html = (f"<table><tr><th>제목</th><th>비고</th></tr><tr><td>설명</td><td><del>취소된 표 {self.INNER}</del></td></tr>"
                "<tr><td>가</td><td>b</td></tr><tr><td>나</td><td>d</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert "| 설명 | ~~취소된 표 대상 금액 청년 50 노인 20~~ |" in result.text

    @pytest.mark.parametrize("html", [
        "<table><tr><th>품목</th><th>가격</th></tr><tr style='text-decoration: line-through'><td>가</td><td>100</td></tr></table>",
        "<table><tr><th>품목</th><th>가격</th></tr><tr><td><s>가</s></td><td><s>100</s></td></tr></table>",
        "<del><table><tr><th>품목</th><th>가격</th></tr><tr><td><s>가</s></td><td>100</td></tr></table></del>",
    ])
    def test_strikethrough_over_several_cells_is_marked_in_each_cell(self, html):
        """When a strikethrough covered a whole row or table, the opening `~~` attached to the first cell and the closing `~~` to
        the last, crossing cell boundaries (`| ~~가 | 100~~ |`)."""
        result = convert(html.encode(), "a.html")

        assert "| ~~가~~ | ~~100~~ |" in result.text


def _mhtml(part_headers: str, body: bytes, *, preamble: str = "") -> bytes:
    head = (f"{preamble}MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary=\"----=_NextPart_01\"\r\n\r\n"
            f"------=_NextPart_01\r\n{part_headers}\r\n\r\n")
    tail = ("\r\n------=_NextPart_01\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\n"
            "Content-Location: file:///C:/image001.png\r\n\r\niVBORw0KGgo=\r\n------=_NextPart_01--\r\n")
    return head.encode() + body + tail.encode()


class TestMhtml:
    """Groupware and ERP systems serve a 'web page (single file)' (MHTML) as .xls, .doc or .mht. The MIME headers and base64 came out
    as text, and quoted-printable CP949 as `=C7=B0=C0=C7`, in a 'successful' result."""

    HTML = "<html><body><h1>품의서</h1><table><tr><th>기안자</th><td>홍길동</td></tr></table></body></html>"
    EXPECTED = "# 품의서\n\n| 기안자 | 홍길동 |\n| --- | --- |"

    def test_base64_html_part_is_converted_as_html(self):
        import base64

        body = base64.encodebytes(self.HTML.encode()).replace(b"\n", b"\r\n")
        data = _mhtml('Content-Type: text/html; charset="utf-8"\r\nContent-Transfer-Encoding: base64', body)

        result = convert(data, "결재문서.xls")

        assert result.format is DocumentFormat.HTML
        assert result.text == self.EXPECTED

    def test_quoted_printable_part_uses_the_charset_of_the_part(self):
        import quopri

        body = quopri.encodestring(self.HTML.encode("cp949"))
        data = _mhtml('Content-Type: text/html; charset="ks_c_5601-1987"\r\nContent-Transfer-Encoding: quoted-printable', body)

        result = convert(data, "품의서.doc")

        assert result.text == self.EXPECTED
        assert result.metadata["encoding"] == "cp949"

    def test_charset_of_the_part_wins_over_bytes_that_also_decode_as_korean(self):
        import quopri

        body = quopri.encodestring("<html><body><p>日本語の文書です</p></body></html>".encode("shift_jis"))
        data = _mhtml("Content-Type: text/html; charset=shift_jis\r\nContent-Transfer-Encoding: quoted-printable", body)

        result = convert(data, "a.mht")

        assert result.text == "日本語の文書です"

    def test_page_saved_by_a_browser_is_converted(self):
        """An .mhtml saved by a browser starts with `From:` and `Subject:` headers."""
        data = _mhtml("Content-Type: text/html\r\nContent-Transfer-Encoding: 8bit", self.HTML.encode(),
                      preamble="From: <Saved by Blink>\r\nSnapshot-Content-Location: https://example.com/\r\nSubject: =?utf-8?Q?a?=\r\n")

        result = convert(data, None)

        assert result.text == self.EXPECTED

    @pytest.mark.parametrize("source", ["cid:logo.1@example.com", "CID:logo.1@example.com", "Cid:logo%2E1@example.com",
                                        "cid:logo.1%40example.com"])
    def test_cid_address_is_matched_as_rfc_2392_writes_it(self, source):
        """The scheme of a `cid:` address is case-insensitive and its Content-ID is percent-encoded (RFC 2392). Looked up as
        written, the picture was neither extracted nor reported."""
        from tests import builder

        picture = base64.encodebytes(builder.png_bytes(seed=1)).decode()
        data = ('MIME-Version: 1.0\nFrom: a@example.com\nTo: b@example.com\nSubject: s\nContent-Type: multipart/related; boundary="b"\n\n'
                f'--b\nContent-Type: text/html; charset=utf-8\n\n<p>before <img src="{source}" alt="Quarterly sales"> after</p>\n'
                f"--b\nContent-Type: image/png\nContent-ID: <logo.1@example.com>\nContent-Transfer-Encoding: base64\n\n{picture}"
                "--b--\n").encode()

        result = convert(data, "a.eml")

        assert [image.alt for image in result.images] == ["Quarterly sales"]

    def test_picture_sent_as_octet_stream_is_extracted(self):
        """Some mail programs send the pictures of the body as `application/octet-stream`. Only `image/*` parts were looked
        up, so such a picture was neither extracted nor reported (a part with a Content-ID is no attachment)."""
        from tests import builder

        picture = base64.encodebytes(builder.png_bytes(seed=1)).decode()
        data = ('MIME-Version: 1.0\nFrom: a@example.com\nTo: b@example.com\nSubject: s\nContent-Type: multipart/related; boundary="b"\n\n'
                '--b\nContent-Type: text/html; charset=utf-8\n\n<p>before <img src="cid:image001.png@01DA" alt="Quarterly sales"> after</p>\n'
                '--b\nContent-Type: application/octet-stream; name="image001.png"\nContent-ID: <image001.png@01DA>\n'
                f"Content-Transfer-Encoding: base64\n\n{picture}--b--\n").encode()

        result = convert(data, "a.eml")

        assert [image.alt for image in result.images] == ["Quarterly sales"]
        assert not result.warnings

    @pytest.mark.parametrize("source", ["cid:photo%201.png@example.com", "CID:photo%201.png@example.com"])
    def test_cid_address_written_as_its_content_id_is_found(self, source):
        """A Content-ID may hold a `%` itself, and mail programs repeat it in the address as it is. Looked up only percent-decoded,
        such a picture was no longer found."""
        from tests import builder

        picture = base64.encodebytes(builder.png_bytes(seed=1)).decode()
        data = ('MIME-Version: 1.0\nFrom: a@example.com\nTo: b@example.com\nSubject: s\nContent-Type: multipart/related; boundary="b"\n\n'
                f'--b\nContent-Type: text/html; charset=utf-8\n\n<p>before <img src="{source}" alt="Quarterly sales"> after</p>\n'
                f"--b\nContent-Type: image/png\nContent-ID: <photo%201.png@example.com>\nContent-Transfer-Encoding: base64\n\n{picture}"
                "--b--\n").encode()

        result = convert(data, "a.eml")

        assert [image.alt for image in result.images] == ["Quarterly sales"]

    def test_picture_referred_to_many_times_is_decoded_once(self, monkeypatch):
        """Each `<img>` decoded its picture part again into bytes of its own: a 4.7 MB logo referred to 400 times in a 6.6 MB
        mail took 2.9 GB. The part is decoded once and the same bytes go to every reference."""
        import base64

        from opendockit.extractors import _html_mail
        from tests import builder

        decoded = []
        part_content = _html_mail.part_content

        def counting(part):
            if part.get_content_maintype() == "image":
                decoded.append(part)
            return part_content(part)

        monkeypatch.setattr(_html_mail, "part_content", counting)
        picture = base64.encodebytes(builder.png_bytes(seed=1)).decode().replace("\n", "\r\n")
        html = "<html><body><p>본문</p>" + '<p><img src="cid:logo@x"> 행</p>' * 50 + "</body></html>"
        data = (
            'MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary="B"\r\n\r\n'
            f"--B\r\nContent-Type: text/html; charset=\"utf-8\"\r\n\r\n{html}\r\n"
            f"--B\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\nContent-ID: <logo@x>\r\n\r\n{picture}"
            "--B--\r\n"
        ).encode()

        result = convert(data, "page.mht")

        assert len(decoded) == 1
        assert result.text == "본문\n\n" + "\n\n".join(["행"] * 50)  # a picture repeated this often is erased as a logo, as before
        assert result.images == []

    def test_picture_saved_with_the_page_is_extracted(self):
        """The picture parts saved with the page (`cid:`, Content-Location) were not extracted, so only the alt text of MHTML pictures
        remained. External addresses are not fetched."""
        import base64

        from tests import builder

        picture, chart = (base64.encodebytes(builder.png_bytes(seed=seed)).decode().replace("\n", "\r\n") for seed in (1, 2))
        html = ('<html><body><p>본문</p><img src="cid:image001@01D0"><img src="images/chart.png" alt="차트">'
                '<img src="https://example.com/b.png" alt="외부"></body></html>')
        data = (
            'MIME-Version: 1.0\r\nContent-Type: multipart/related; boundary="B"\r\n\r\n'
            "--B\r\nContent-Type: text/html; charset=\"utf-8\"\r\nContent-Location: https://example.com/page/index.html\r\n\r\n"
            f"{html}\r\n"
            f"--B\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\nContent-ID: <image001@01D0>\r\n\r\n{picture}"
            "--B\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\n"
            f"Content-Location: https://example.com/page/images/chart.png\r\n\r\n{chart}"
            "--B--\r\n"
        ).encode()

        result = convert(data, "page.mht")

        assert len(result.images) == 2
        assert [image.alt for image in result.images] == [None, "차트"]
        assert "[Image: 외부]" in result.text


class TestWhiteSpacePreserved:
    """`white-space: pre-wrap` or `pre-line` on an element is how web applications and notification mails show text a person
    typed, and its line breaks were collapsed into spaces like those of ordinary text: the steps of a ticket, an address, the
    lines of a note in a table cell ran into one line."""

    def test_mathml_inside_keeps_its_parts(self):
        """The white space between MathML elements is the indentation of the markup: turned into a `<br>`, it became a part of
        the formula, `$x^{}$` for x squared and `$\\frac{3}{}$` for three quarters. The text around the formula keeps its line
        breaks."""
        html = ('<div style="white-space:pre-wrap">Area <math>\n<msup>\n<mi>x</mi>\n<mn>2</mn>\n</msup>\n</math> here\nnext '
                '<math>\n<mfrac>\n<mn>3</mn>\n<mn>4</mn>\n</mfrac>\n</math></div>')

        assert convert(html.encode(), "a.html").text == "Area $x^2$ here\nnext $\\frac{3}{4}$"

    def test_line_breaks_of_preserved_text_are_kept(self):
        html = ('<h1>Ticket 4812</h1><div style="white-space: pre-wrap">Steps to reproduce:\n1. Open the settings page\n'
                '2. Click Save\n\nExpected: saved\nActual: error 500</div><p style="white-space:pre-line">홍길동\n서울특별시 중구'
                '</p><table><tr><th>항목</th><th>내용</th></tr><tr><td>비고</td><td style="white-space:pre-wrap">1차: 3월 2일\n'
                '2차: 3월 9일</td></tr></table>')

        assert convert(html.encode(), "a.html").text == (
            "# Ticket 4812\n\nSteps to reproduce:\n1. Open the settings page\n2. Click Save\n\nExpected: saved\n"
            "Actual: error 500\n\n홍길동\n서울특별시 중구\n\n| 항목 | 내용 |\n| --- | --- |\n| 비고 | 1차: 3월 2일<br>2차: 3월 9일 |")

    def test_the_nearest_white_space_decides_and_source_indentation_adds_nothing(self):
        html = ('<div style="white-space:pre-wrap">\n  <p>first\nline</p>\n  <p style="color:red; white-space: normal">joined\n'
                'words</p>\n</div><p>plain\ntext</p><pre>code\n  kept</pre>')

        assert convert(html.encode(), "a.html").text == (
            "first\nline\n\njoined words\n\nplain text\n\n```\ncode\n  kept\n```")

    def test_form_controls_keep_their_values(self):
        """The lines of a textarea and of a chosen option were split into `<br>` before the form values were read, and the lines
        of a ticket's textarea ran into one (`Steps:1. Open2. Save`). A textarea keeps its lines and an option is one line,
        whether the style is on the control or on an element around it."""
        ticket = ('<p>Ticket:</p><textarea readonly style="white-space:pre-wrap;width:100%">Steps:\n1. Open\n2. Save'
                  '</textarea>')
        inherited = '<div style="white-space:pre-wrap">Note:\n<textarea>line1\nline2</textarea></div>'
        select = ('<select style="white-space:pre"><option selected>a\nb</option></select>'
                  '<div style="white-space:pre-line"><select><optgroup label="g"><option selected>c\nd</option></optgroup>'
                  '</select></div>')

        assert convert(ticket.encode(), "a.html").text == "Ticket:\n\nSteps:\n1. Open\n2. Save"
        assert convert(inherited.encode(), "a.html").text == "Note:\nline1\nline2"
        assert convert(select.encode(), "a.html").text == "a b\n\nc d"

    @pytest.mark.parametrize("style", [
        "background:url(white-space:pre)", "/* white-space:pre */ color:red", "color:red /* ; white-space:pre-wrap */",
        "x-white-space:pre", "white-space:pre-wrapped", "white-space:pre-wrap; white-space:normal"])
    def test_white_space_must_be_a_declaration_of_the_style(self, style):
        """`white-space` was found anywhere in the style: inside a `url()` or a comment it kept line breaks a browser joins."""
        html = f'<div style="{style}">a\nb</div>'

        assert convert(html.encode(), "a.html").text == "a b"

    @pytest.mark.parametrize("style", [
        "color:red;white-space:pre-wrap", "WHITE-SPACE : PRE-LINE !important", "white-space:pre /* kept */",
        "/* first */ white-space:break-spaces; color:red"])
    def test_a_declaration_after_others_or_comments_is_seen(self, style):
        html = f'<div style="{style}">a\nb</div>'

        assert convert(html.encode(), "a.html").text == "a\nb"


class TestLineNumberedCodeBlocks:
    """Pygments (`linenos="table"`), Hugo and Rouge write a code block shown with line numbers as a table of one row and two
    cells, each holding one `<pre>`: it came out as a Markdown table of `<br>`-joined lines, the pipes of the code escaped."""

    def test_line_numbers_beside_a_code_block_are_left_out(self):
        pygments = ('<table class="highlighttable"><tr><td class="linenos"><div class="linenodiv"><pre><span>1</span>\n'
                    '<span>2</span></pre></div></td><td class="code"><div class="highlight"><pre><span></span>def f(x):\n'
                    '    return x | 1\n</pre></div></td></tr></table>')
        rouge = ('<table class="rouge-table"><tbody><tr><td class="gutter gl"><pre class="lineno">1\n2\n</pre></td>'
                 '<td class="code"><pre>a = 1\nb = 2\n</pre></td></tr></tbody></table>')

        assert convert(f"<p>Example:</p>{pygments}{rouge}".encode(), "a.html").text == (
            "Example:\n\n```\ndef f(x):\n    return x | 1\n```\n\n```\na = 1\nb = 2\n```")

    def test_a_table_of_two_code_cells_without_line_numbers_stays_a_table(self):
        html = "<table><tr><td><pre>before</pre></td><td><pre>after</pre></td></tr></table>"

        assert "| before | after |" in convert(html.encode(), "a.html").text

    @pytest.mark.parametrize(("html", "expected"), [
        ("<table><tr><td><pre>2023\n2024</pre></td><td><pre>Revenue up\nRevenue down</pre></td></tr></table>",
         "| 2023<br>2024 | Revenue up<br>Revenue down |\n| --- | --- |"),
        ("<table><tr><td><pre>a\nb</pre></td><td><pre>1\n2</pre></td></tr></table>", "| a<br>b | 1<br>2 |\n| --- | --- |"),
        ("<table><tr><td><pre>1\n3</pre></td><td><pre>a\nb</pre></td></tr></table>", "| 1<br>3 | a<br>b |\n| --- | --- |"),
        ("<table><tr><td><pre>1</pre></td><td><pre>2023</pre></td></tr></table>", "| 1 | 2023 |\n| --- | --- |"),
        ("<table><tr><td><pre>1\n2\n3\n4</pre></td><td><pre>a\nb</pre></td></tr></table>",
         "| 1<br>2<br>3<br>4 | a<br>b |\n| --- | --- |"),
        ("<table><caption>Listing 1: hello</caption><tr><td><pre>1\n2</pre></td><td><pre>a\nb</pre></td></tr></table>",
         "Listing 1: hello\n\n```\na\nb\n```"),
        ('<table class="highlighttable"><tr><td class="linenos"><div class="linenodiv"><pre>10\n11\n12</pre></div></td>'
         '<td class="code"><div class="highlight"><pre>a\nb\nc\n</pre></div></td></tr></table>', "```\na\nb\nc\n```"),
        ('<table class="highlighttable"><tr><td class="linenos"><div class="linenodiv"><pre> \n2\n \n4</pre></div></td>'
         '<td class="code"><div class="highlight"><pre>a\nb\nc\nd\n</pre></div></td></tr></table>', "```\na\nb\nc\nd\n```"),
        ('<div class="highlight"><table class="highlighttable"><tr><th colspan="2" class="filename"><span class="filename">'
         'bubble_sort.py</span></th></tr><tr><td class="linenos"><div class="linenodiv"><pre><span></span><span class="normal">'
         '<a href="#__codelineno-0-1">1</a></span>\n<span class="normal"><a href="#__codelineno-0-2">2</a></span></pre></div>'
         '</td><td class="code"><div><pre><span></span><code><a id="__codelineno-0-1"></a>def bubble():\n'
         '<a id="__codelineno-0-2"></a>    pass\n</code></pre></div></td></tr></table></div>',
         "bubble_sort.py\n\n```\ndef bubble():\n    pass\n```"),
    ])
    def test_only_numbers_counting_the_lines_of_the_code_are_left_out(self, html, expected):
        """Any table of two `<pre>` cells, one of them only numbers, was taken for a numbered code block: years beside lines
        of text were lost, and so was a caption. The numbers must come first, count the lines of the code up by one, and
        start at 1 unless a class of the generators says what the table is; a caption and the file name MkDocs Material
        writes above the code stay above it."""
        assert convert(html.encode(), "a.html").text == expected


class TestMediaFallbackAndQuotes:
    """What `<video>` and `<audio>` hold is for browsers that cannot play them, and it came out as paragraphs of the page; the
    quotation marks a browser draws around `<q>` were missing, so quoted words read as the writer's own."""

    def test_media_fallback_is_left_out(self):
        html = ('<p>Watch the demo:</p><video controls src="demo.mp4"><track kind="captions" src="demo.vtt">'
                'Your browser does not support the video tag.</video><audio src="a.mp3">Your browser does not support the audio '
                'element.</audio><p>Next paragraph.</p>')

        assert convert(html.encode(), "a.html").text == "Watch the demo:\n\nNext paragraph."

    def test_quotation_marks_of_q_are_drawn(self):
        html = "<p>He said <q>we will <q>not</q> raise the rate</q> on Monday.</p>"

        assert convert(html.encode(), "a.html").text == "He said \u201cwe will \u2018not\u2019 raise the rate\u201d on Monday."

    def test_quotation_marks_of_q_inside_a_script_or_ruby_are_drawn(self):
        """Superscripts, subscripts and rubies are turned into text before the marks were put in, so a `<q>` inside one lost
        them."""
        html = "<p>a<sup><q>x</q></sup>, <q>x<sup>2</sup></q> and <ruby>\u6f22<rt><q>\u304b\u3093</q></rt></ruby></p>"

        assert convert(html.encode(), "a.html").text == "a\u201cx\u201d, \u201cx^2\u201d and \u6f22(\u201c\u304b\u3093\u201d)"


class TestPermalinksOfHeadings:
    """Sphinx (docs.python.org, Read the Docs) and MkDocs put a permalink anchor in every heading and API signature, which a
    browser shows only when the pointer is over it: they came out as `# Introduction¶` and `foo(*x*)¶: Return x.`."""

    def test_permalink_marks_of_headings_and_signatures_are_left_out(self):
        html = ('<div role="main"><h1>Introduction<a class="headerlink" href="#intro" title="Link to this heading">¶</a></h1>'
                '<p>Text.</p><dl><dt id="foo"><span>foo</span>(<em>x</em>)<a class="headerlink" href="#foo">¶</a></dt>'
                '<dd><p>Return x.</p></dd></dl><h2 id="usage">Usage<a href="#usage">&para;</a></h2><p>x</p>'
                '<h3 id="s">Setup <a href="#s">#</a></h3><p>y</p></div>')

        expected = "# Introduction\n\nText.\n\nfoo(*x*): Return x.\n\n## Usage\n\nx\n\n### Setup\n\ny"
        assert convert(html.encode(), "a.html").text == expected
        assert convert(html.encode(), "a.html", ConvertOptions(keep_links=False)).text == expected

    def test_a_link_with_words_in_a_heading_and_a_mark_outside_one_stay(self):
        html = '<h2>See <a href="#notes">the notes</a></h2><p>Section <a href="#s2">§</a> 2.</p>'

        assert convert(html.encode(), "a.html").text == "## See the notes\n\nSection § 2."  # as before

    @pytest.mark.parametrize(("html", "expected"), [
        ('<dl><dt><a href="#a">#</a></dt><dd>number sign</dd></dl>', "#: number sign"),
        ('<dl><dt><a href="#hash"><code>#</code></a></dt><dd>number sign</dd></dl>', "#: number sign"),
        ('<h2>C<a href="#x">#</a> guide</h2>', "## C# guide"),
        ('<h2>Learn C<a href="#x">#</a></h2>', "## Learn C#"),
        ('<h3>See <a href="#s3">§</a> 3</h3>', "### See § 3"),
        ('<h2><a href="#top">#</a></h2><p>x</p>', "## #\n\nx"),
        ('<h2><a href="#s3">§</a> 3 Scope</h2>', "## § 3 Scope"),
    ])
    def test_a_mark_that_is_the_text_of_its_heading_or_term_stays(self, html, expected):
        """Every mark linking to the page inside a heading or term was removed: a term that is the number sign, `C#`, the
        section sign of `See § 3` and a heading of nothing but `#` lost it, or all of their text."""
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.parametrize("heading", [
        '<h2 id="x"><a class="header-anchor" href="#x">#</a> Title</h2>',  # VuePress
        '<h2 id="x">Title <a class="header-anchor" href="#x" aria-label="Permalink to &quot;Title&quot;">#</a></h2>',
        '<h2 id="x">Title <a class="anchor" href="#x">#</a></h2>',  # Hugo
        '<h2 id="x">Title <a href="#x">#</a></h2>',
        '<h2 id="x" class="section-header">Title<a href="#x" class="anchor">§</a></h2>',  # rustdoc
        '<h2 class="anchor" id="x">Title<a href="#x" class="hash-link" aria-label="Direct link to Title">#</a></h2>',
        '<h2 id="x">Title<a class="anchorjs-link " aria-label="Anchor" href="#x">#</a></h2>',  # AnchorJS
        '<h2 id="x"><a class="anchor-link" href="#x">#</a>Title</h2>',
        '<h2 id="x">Title<a class="zola-anchor" href="#x" aria-label="Anchor link for: x">🔗</a></h2>',  # Zola
        '<h2 id="x">Title<a href="#x" title="Permalink to this headline">#</a></h2>',
        '<h2 id="x">Title<br><a href="#x">#</a></h2>',
    ])
    def test_permalinks_of_documentation_generators_are_left_out(self, heading):
        assert convert(f"{heading}<p>x</p>".encode(), "a.html").text == "## Title\n\nx"

    @pytest.mark.parametrize(("html", "expected"), [
        ('<h2 id="a">Title<a class="headerlink" href="#a">¶</a><span class="badge">new</span></h2>', "## Titlenew"),
        ('<dl><dt id="f"><span>f</span>()<a class="headerlink" href="#f" title="Link to this definition">¶</a>'
         '<a class="reference internal" href="_modules/m.html#f"><span class="viewcode-link">[source]</span></a></dt>'
         "<dd>Return.</dd></dl>", "f()[source]: Return."),
        ('<div class="literal-block-wrapper"><div class="code-block-caption"><span class="caption-text">file.py</span>'
         '<a class="headerlink" href="#id1" title="Link to this code">¶</a></div><div class="highlight"><pre>x = 1</pre>'
         "</div></div>", "file.py\n\n```\nx = 1\n```"),
        ('<table><caption><span class="caption-number">Table 1 </span><span class="caption-text">Data</span>'
         '<a class="headerlink" href="#id2">¶</a></caption><tr><th>a</th><th>b</th></tr><tr><td>1</td><td>2</td></tr></table>',
         "Table 1 Data\n\n| a | b |\n| --- | --- |\n| 1 | 2 |"),
        ('<figure><img alt="Plot" src="p.png"><figcaption><p><span class="caption-text">Plot</span>'
         '<a class="headerlink" href="#id3">¶</a></p></figcaption></figure>', "[Image: Plot]\n\nPlot"),
        ('<p class="caption" role="heading"><span class="caption-text">Contents</span><a class="headerlink" href="#c">¶</a></p>',
         "Contents"),
        ('<p>See the <a class="anchor" href="#x">#</a> sign.</p>', "See the # sign."),
    ])
    def test_a_marked_permalink_is_left_out_wherever_it_stands(self, html, expected):
        """A link marked as a permalink by its class or label stayed when something came after it in the heading (a badge,
        Sphinx's `[source]` link), and Sphinx's captions of code blocks, tables and figures kept theirs. Outside headings,
        terms and captions the mark stays."""
        assert convert(html.encode(), "a.html").text == expected


class TestClosedDialogsAndPopovers:
    """A `<dialog>` without `open` and an element with `popover` are not shown until a script opens them (browsers draw them as
    `display: none`), and they were read as body text: the closed feedback and cookie dialogs of a page came after its body,
    a heading of one in front of the title. An open dialog is shown and read; a `role="dialog"` element is an ordinary one."""

    def test_closed_dialog_and_popover_are_not_read(self):
        html = ("<html><head><title>Report</title></head><body><h1>Report</h1><p>Revenue doubled.</p>"
                '<dialog id="feedback"><h2>Provide feedback</h2><p>We read every piece of feedback.</p></dialog>'
                '<dialog aria-modal="true"><p>We use cookies. Accept all?</p></dialog>'
                "<div popover>Tooltip text that is not on screen.</div><div popover=manual>Manual popover.</div></body></html>")

        assert convert(html.encode(), "a.html").text == "# Report\n\nRevenue doubled."

    def test_open_dialog_and_role_dialog_are_read(self):
        html = ('<html><body><p>Body</p><dialog open><p>Session expired.</p></dialog>'
                '<div role="dialog"><p>Sign in to continue.</p></div></body></html>')

        assert convert(html.encode(), "a.html").text == "Body\n\nSession expired.\n\nSign in to continue."


class TestCollapsedQuestionsAndAnswers:
    """Saved FAQ and accordion pages fold the answer away with an inline `display:none` and put the question in a `<button>`. Hidden
    elements and buttons were removed whole, so the questions and answers vanished. Only expander buttons and their targets are
    kept, narrowly."""

    def test_answer_folded_under_its_question_and_accordion_button_are_kept(self):
        html = ('<h1>자주 묻는 질문</h1><ul class="faq">'
                '<li><a href="#" class="q">Q. 환불은 언제 되나요?</a>'
                '<div class="a" style="display: none;">A. 영업일 기준 3일 이내 환불됩니다.</div></li></ul>'
                '<div class="accordion-item"><h2><button class="accordion-button collapsed">교환은 어떻게 하나요?</button></h2>'
                '<div class="accordion-collapse collapse"><div class="accordion-body">고객센터로 접수해 주세요.</div></div></div>')

        result = convert(html.encode(), "faq.html")

        assert result.text == ("# 자주 묻는 질문\n\n- Q. 환불은 언제 되나요?\n\nA. 영업일 기준 3일 이내 환불됩니다.\n\n"
                               "## 교환은 어떻게 하나요?\n\n고객센터로 접수해 주세요.")

    def test_button_that_expands_something_is_kept_but_other_buttons_are_dropped(self):
        html = ('<div><button aria-expanded="false" aria-controls="a1">배송은 얼마나 걸리나요?</button>'
                '<div id="a1" style="display:none">2~3일 걸립니다.</div></div>'
                "<p>본문</p><button>복사</button><button type=submit>검색</button>")

        result = convert(html.encode(), "faq.html")

        assert result.text == "배송은 얼마나 걸리나요?\n\n2~3일 걸립니다.\n\n본문"

    def test_plain_button_whose_answer_is_kept_is_kept(self):
        """A plain `<button>` question (no aria attributes) let its folded answer be kept, but was itself removed with the other
        buttons, leaving answers without their questions."""
        html = ("<div class='faq'><button class='q'>배송은 얼마나 걸리나요?</button>"
                "<div class='a' style='display:none'><p>영업일 기준 3~5일 걸립니다.</p></div>"
                "<div class='q'><button>반품할 수 있나요?</button></div>"
                "<div class='a' style='display:none'>받은 날부터 30일 안에 할 수 있습니다.</div></div>")

        result = convert(html.encode(), "faq.html")

        assert result.text == ("배송은 얼마나 걸리나요?\n\n영업일 기준 3~5일 걸립니다.\n\n"
                               "반품할 수 있나요?\n\n받은 날부터 30일 안에 할 수 있습니다.")

    def test_plain_button_whose_hidden_block_is_removed_is_removed(self):
        html = ('<button>메뉴</button><div style="display:none"><a href="/a">회사 소개</a> <a href="/b">채용</a></div>'
                "<p>본문</p><button>복사</button><div style='display:none' class='modal'>모달 창의 글</div>")

        assert convert(html.encode(), "faq.html").text == "본문"

    def test_definition_folded_under_its_term_is_kept(self):
        html = '<dl><dt>Q1</dt><dd style="display:none">답 하나</dd><dt><a href="javascript:;">Q2</a></dt><dd style="DISPLAY: none">답 둘</dd></dl>'

        result = convert(html.encode(), "faq.html")

        assert result.text == "Q1\n\n답 하나\n\nQ2\n\n답 둘"

    def test_content_hidden_until_found_is_kept(self):
        """`hidden="until-found"` folds content that a browser still searches and opens when it is found or linked to — the
        standard way to fold FAQ answers and accordion sections, like `<details>`. It is read whatever it holds (a list, mostly
        links) and whatever comes before it; hiding inside it or around it still counts."""
        html = ("<h3>Refund policy</h3><div hidden='until-found'>Refunds within 14 days.</div>"
                "<h3>Links</h3><ul hidden='UNTIL-FOUND'><li><a href='/a'>Terms</a></li><li><a href='/b'>Privacy</a></li></ul>"
                "<p>Shipping</p><section hidden=until-found><p>2 days.</p><p hidden>Internal note</p></section>"
                "<div hidden><div hidden='until-found'>Hidden around</div></div>"
                "<p>Other</p><div hidden='until-found' style='display:none'>Hidden by style</div>")

        result = convert(html.encode(), "faq.html")

        assert result.text == ("### Refund policy\n\nRefunds within 14 days.\n\n### Links\n\n- Terms\n- Privacy\n\n"
                               "Shipping\n\n2 days.\n\nOther")

    def test_content_hidden_until_found_and_by_style_under_its_question_is_a_folded_answer(self):
        html = '<dl><dt>Q1</dt><dd hidden="until-found" style="display:none">A1</dd></dl>'

        assert convert(html.encode(), "faq.html").text == "Q1\n\nA1"

    @pytest.mark.parametrize(
        "hidden",
        [
            '<li><a href="#">회사 소개</a><ul style="display:none"><li><a href="/a">연혁</a></li></ul></li>',
            '<li><a href="#">상품</a><div style="display:none"><a href="/a">노트북</a> <a href="/b">모니터</a></div></li>',
            '<a href="#">약관 보기</a><div class="modal" style="display:none">숨긴 모달 창의 글</div>',
            '<a href="#">도움말</a><div role="tooltip" style="display:none">숨긴 풍선 도움말</div>',
            '<a href="/page">다른 쪽으로 가는 링크</a><div style="display:none">숨긴 글</div>',
            '<p>문단</p><div style="display:none">숨긴 글</div>',
            '<a href="#">열기</a><span style="display:none">숨긴 인라인 글</span>',
            '<a href="#">열기</a><div hidden>숨긴 글</div>',
            '<a href="#">열기</a><div hidden="hidden">숨긴 글</div><div hidden="until">숨긴 글</div><div hidden="">숨긴 글</div>',
            '<a href="#">열기</a><div style="visibility:hidden">숨긴 글</div>',
            '<div style="display:none"><a href="#">열기</a><div style="display:none">숨긴 글 안의 숨긴 글</div></div>',
        ],
        ids=["dropdown-menu", "link-panel", "modal", "tooltip", "real-link", "no-opener", "inline", "hidden-attribute",
             "hidden-values", "visibility", "inside-hidden"],
    )
    def test_other_hidden_elements_are_still_removed(self, hidden):
        html = f"<p>본문</p><ul>{hidden}</ul>" if hidden.startswith("<li>") else f"<p>본문</p>{hidden}"

        result = convert(html.encode(), "a.html")

        assert "숨긴" not in result.text
        assert "연혁" not in result.text
        assert "노트북" not in result.text


@pytest.mark.parametrize(("attribute", "value"), [("colspan", "²"), ("rowspan", "⑤"), ("colspan", "½")],
                         ids=["superscript", "circled", "fraction"])
def test_span_attribute_that_is_not_a_plain_number_does_not_reject_the_document(attribute, value):
    """For `colspan="²"`, `isdigit()` is true but `int()` fails, so the whole document was rejected as a 'corrupted document' (the
    `isdecimal()` rule of docs/decisions/extractors.md). A span count that is not a number is 1."""
    html = f'<table><tr><td {attribute}="{value}">a</td><td>b</td></tr><tr><td>c</td><td>d</td></tr></table>'

    result = convert(html.encode(), "a.html")

    assert result.text == "| a | b |\n| --- | --- |\n| c | d |"


def test_html_rowspan_longer_than_the_table_does_not_add_empty_rows():
    """When `rowspan=99` exceeded the number of rows left, 97 ghost rows of `| 식비 | | |` came out. It is cut at the end of the
    table, as a browser does."""
    html = ("<table><tr><th>분류</th><th>항목</th><th>금액</th></tr>"
            "<tr><td rowspan=99>식비</td><td>점심</td><td>100</td></tr><tr><td>저녁</td><td>200</td></tr></table>")

    result = convert(html.encode(), "a.html")

    assert result.text == "| 분류 | 항목 | 금액 |\n| --- | --- | --- |\n| 식비 | 점심 | 100 |\n| 식비 | 저녁 | 200 |"


class TestOrderedListNumbers:
    """`<li value>`, `<ol type>` and `<ol reversed>` were ignored, so the numbers differed from the original (3위, 2위, 1위 — 3rd,
    2nd, 1st place — became 1, 2, 3)."""

    def test_item_value_restarts_the_numbering(self):
        html = '<ol start="3"><li>셋</li><li value="10">열</li><li>열하나</li><li value="x">열둘</li></ol>'

        result = convert(html.encode(), "a.html")

        assert result.text == "3. 셋\n10. 열\n11. 열하나\n12. 열둘"

    def test_reversed_list_counts_down(self):
        html = "<ol reversed><li>3위</li><li>2위</li><li>1위</li></ol><ol reversed start=10><li>십</li><li>구</li></ol>"

        result = convert(html.encode(), "a.html")

        assert result.text == "3. 3위\n2. 2위\n1. 1위\n\n10. 십\n9. 구"

    def test_letter_and_roman_numbering_is_written_after_a_bullet(self):
        """Markdown numbered lists use digits only. Letter numbers are written after a bullet so that the indentation (nesting) is
        kept."""
        html = ('<ol type="a"><li>가</li><li>나<ol type="I" start="4"><li>안</li></ol></li></ol>'
                '<ol type="A"><li>다</li></ol><ol type="i"><li>라</li><li>마</li></ol><ol type="1"><li>바</li></ol>')

        result = convert(html.encode(), "a.html")

        assert result.text == "- a. 가\n- b. 나\n  - IV. 안\n\n- A. 다\n\n- i. 라\n- ii. 마\n\n1. 바"


def test_html_css_line_through_is_marked_like_the_strike_tags():
    html = ('<p>정가 <span style="text-decoration: line-through">10,000원</span> 8,000원, '
            '<span style="color:red; TEXT-DECORATION-LINE: underline line-through;">품절</span>, '
            '<del><span style="text-decoration:line-through">겹침</span></del>, '
            '<span style="text-decoration: underline">밑줄</span></p>')

    result = convert(html.encode(), "a.html")

    assert result.text == "정가 ~~10,000원~~ 8,000원, ~~품절~~, ~~겹침~~, 밑줄"


class TestAlmostUtf8:
    """Short UTF-8 text with its last character cut off was read by statistical detection as an unrelated encoding such as ptcp154
    and garbled as a whole."""

    @pytest.mark.parametrize(
        "data",
        [
            "회의록 요약: 다음 주 화요일".encode()[:-1],
            "회의록 요약: 다음 주 화요일".encode()[:-2],
            "안녕하세요".encode()[:-1],
            ("회의록 요약입니다. " * 30).encode() + b"\xff" + "다음 주 화요일".encode(),
        ],
        ids=["cut-1-byte", "cut-2-bytes", "very-short", "one-bad-byte-in-the-middle"],
    )
    def test_is_read_as_utf8_with_a_warning(self, data):
        result = convert(data, "a.txt")

        assert result.text.startswith(("회의록 요약", "안녕하세"))
        assert result.metadata["encoding"] == "utf-8(replaced)"
        assert result.warnings

    @pytest.mark.parametrize(
        ("text", "encoding", "expected"),
        [
            ("회의", "cp949", "cp949"),
            ("회의록 요약: 다음 주 화요일", "cp949", "cp949"),
            ("abc 西", "cp949", "cp949"),
            ("日本語の文書です。確認してください。", "shift_jis", None),
            ("naïve café", "latin-1", "cp1252"),
        ],
        ids=["two-hangul", "short-korean", "ascii-then-one-hanja", "japanese", "western"],
    )
    def test_legacy_encodings_are_not_mistaken_for_cut_utf8(self, text, encoding, expected):
        decoded, name = decode_text(text.encode(encoding))

        assert not name.startswith("utf-8")
        if expected is not None:
            assert (decoded, name) == (text, expected)


class TestDeclaredUtf8WithABrokenByte:
    """A page or mail part declaring UTF-8 with one broken byte and only a few accented letters fell short of the 'almost UTF-8'
    rule and was read as Windows-1252 or Windows-1250 without a warning (`café` → `cafÃ©`)."""

    @pytest.mark.parametrize(("data", "expected"), [
        (b"caf\xc3\xa9 \xe2\x82", "café �"),
        (b"Price 5\xe2\x82\xac, caf\xc3\xa9 and \xff end", "Price 5€, café and � end"),
    ])
    def test_declared_utf8_is_read_with_replacement(self, data, expected):
        assert decode_text(data, "UTF-8") == (expected, "utf-8(replaced)")

    def test_page_declaring_utf8_warns(self):
        data = b'<html><head><meta charset="utf-8"></head><body><p>caf\xc3\xa9 \xff</p></body></html>'

        result = convert(data, "a.html")

        assert result.text == "café �"
        assert result.warnings

    @pytest.mark.parametrize(("data", "expected"), [
        ("naïve café".encode("cp1252"), ("naïve café", "cp1252")),
        ("회의록 요약입니다".encode("cp949"), ("회의록 요약입니다", "cp949")),
        # `B1 E2 B0 A3`: the last three bytes are a complete UTF-8 character (`Ⱓ`) for one broken byte. CP949 reads it whole.
        ("기간".encode("cp949"), ("기간", "cp949")),
        ("계약 기간".encode("cp949"), ("계약 기간", "cp949")),
    ])
    def test_another_encoding_labelled_utf8_is_still_recognised(self, data, expected):
        assert decode_text(data, "utf-8") == expected

    def test_undeclared_text_keeps_the_threshold(self):
        assert decode_text(b"caf\xc3\xa9 \xe2\x82")[1] != "utf-8(replaced)"


class TestDeclaredCharsetWithABrokenByte:
    """A declared charset was used only when it decoded strictly: one broken byte in a page or mail declaring Shift_JIS, EUC-JP,
    GBK or Big5 garbled the whole of it."""

    _JAPANESE = "政府は今年の上半期中に地域の医療格差を縮小するための対策をまとめ、予算を編成することにした。"
    _SIMPLIFIED = "政府决定在今年上半年内制定缩小地区医疗差距的对策，并与有关部门一起编制预算，以便尽快实施。"
    _TRADITIONAL = "政府決定在今年上半年內制定縮小地區醫療差距的對策，並與有關部門一起編制預算，以便儘快實施。"
    _KOREAN = "정부는 올해 안에 지역 의료 격차를 줄이기 위한 대책을 마련하고 예산을 편성하기로 했다. "
    # A lead byte before a space: broken in every one of these charsets, and the text goes on behind it
    _BROKEN = b"\x81 "

    @pytest.mark.parametrize(("declared", "codec", "text"), [
        ("Shift_JIS", "cp932", _JAPANESE), ("EUC-JP", "euc_jp", _JAPANESE), ("gb2312", "gbk", _SIMPLIFIED),
        ("gb18030", "gb18030", _SIMPLIFIED), ("big5", "big5", _TRADITIONAL), ("big5-hkscs", "big5hkscs", _TRADITIONAL),
    ])
    def test_only_the_broken_spot_is_lost(self, declared, codec, text):
        data = text.encode(codec) + self._BROKEN + text.encode(codec)

        assert decode_text(data, declared) == (f"{text}� {text}", f"{codec}(replaced)")

    def test_korean_with_too_many_broken_spots_for_the_korean_step(self):
        piece = "촛불 이벤트를 생각해 보셨나요"
        data = self._BROKEN.join([piece.encode("cp949")] * 4)

        assert decode_text(data, "ks_c_5601-1987") == ("� ".join([piece] * 4), "cp949(replaced)")

    def test_characters_japanese_systems_add_to_euc_jp_are_no_broken_spots(self):
        """`AD A1` is a circled one, which the codec of Python does not read (`_vendor_character`)."""
        text = self._JAPANESE.encode("euc_jp")

        decoded, encoding = decode_text(text + b"\xad\xa1" + self._BROKEN + text, "euc-jp")

        assert (decoded, encoding) == (f"{self._JAPANESE}①� {self._JAPANESE}", "euc_jp(replaced)")

    def test_page_and_mail(self):
        body = b"<p>" + (self._JAPANESE.encode("cp932") + self._BROKEN) * 2 + b"</p>"
        page = convert(b'<html><head><meta charset="Shift_JIS"></head><body>' + body + b"</body></html>", "a.html")
        mail = convert(b"From: a@example.com\r\nSubject: x\r\nMIME-Version: 1.0\r\nContent-Type: text/html; charset=Shift_JIS\r\n"
                       b"Content-Transfer-Encoding: base64\r\n\r\n" + base64.encodebytes(b"<html><body>" + body + b"</body></html>"), "a.eml")

        for result in (page, mail):
            assert result.text.count(self._JAPANESE) == 2
            assert result.warnings == ["The text was read as CP932, but some bytes could not be decoded and were replaced with �."]

    @pytest.mark.parametrize("declared", ["gb2312", "gb18030", "euc-jp", "big5", "shift_jis"])
    def test_damaged_korean_with_a_false_declaration_stays_korean(self, declared):
        """Its bytes are pairs of GBK and EUC-JP too, and one of the two broken spots is none there: `C9 A1` is a character."""
        text = self._KOREAN * 5
        data = text.encode("cp949") + b"\xc9\xa1 \xff " + text.encode("cp949")

        assert decode_text(data, declared) == (f"{text}� � {text}", "cp949(replaced)")

    @pytest.mark.parametrize("declared", ["gb2312", "shift_jis", "euc-jp", "big5", "euc-kr"])
    @pytest.mark.parametrize("text", ["Le café est fermé à midi. Réservé à la clientèle.", "Olá, já está lá, até já."])
    def test_text_another_reading_takes_whole_is_left_alone(self, declared, text):
        """Western text under the label a server adds does not decode as declared; it is read whole as Windows-1252."""
        assert decode_text(text.encode("cp1252"), declared) == (text, "cp1252")

    @pytest.mark.parametrize("declared", ["shift_jis", "gb2312", "gb18030", "euc-kr", "euc-jp", "big5"])
    def test_utf8_with_a_false_declaration_loses_only_its_broken_spots(self, declared):
        """A list of titles cut inside a character, in a page of UTF-8 that says something else: nearly all pairs of its bytes
        are characters of these charsets too, and the whole page was read as them."""
        data = b"".join(b"<li>" + self._JAPANESE[start:].encode()[:29] + b"</li>\n" for start in (0, 3, 7, 9))

        decoded, _ = decode_text(data, declared)

        assert decoded == "".join(f"<li>{self._JAPANESE[start:start + 9]}�</li>\n" for start in (0, 3, 7, 9))

    def test_guess_with_fewer_broken_spots_is_kept(self):
        """Hebrew under a false `gb18030`, of which the guess reads all but one byte (the guess is handed over here: it moves
        with the version of charset-normalizer)."""
        data = ("הממשלה החליטה לגבש השנה צעדים לצמצום הפערים הרפואיים בין האזורים " * 3).encode("cp1255") + b"\xff"
        guess = (data.decode("cp1255", errors="replace"), "cp1255(replaced)")

        assert guess[0].count("�") == 1 and data.decode("gb18030", errors="replace").count("�") > 1
        assert _declared_though_damaged(data, "gb18030", guess) == guess

    def test_letter_behind_a_broken_byte_of_euc_jp_is_kept(self):
        """The second byte of a pair is 0xA1 or above there: a picture text in Shift_JIS within the page took a letter each."""
        text = self._JAPANESE.encode("euc_jp")

        assert decode_text(text + b"\xb4A\xff \xb4B" + text, "euc-jp")[0] == f"{self._JAPANESE}�A� �B{self._JAPANESE}"

    @pytest.mark.parametrize("codec", ["gbk", "cp932"])
    def test_latin_text_with_a_false_declaration_keeps_its_letters(self, codec):
        """Each accent took the ASCII letter behind it into a Chinese character, or became half-width kana (the guess is handed
        over here)."""
        text = "Rząd zdecydował, że w pierwszej połowie roku przygotuje środki zmniejszające różnice między regionami. "
        data = (text * 2).encode("cp1250") + self._BROKEN
        guess = (data.decode("utf-8", errors="replace"), "utf-8(replaced)")

        assert _declared_though_damaged(data, codec, guess) == guess

    def test_text_behind_a_missing_byte_is_found_again(self):
        data = self._SIMPLIFIED.encode("gbk")
        missing = data[:20] + data[21:]

        assert decode_text(missing * 3, "gb2312")[0].count(self._SIMPLIFIED[-20:]) == 3

    @pytest.mark.parametrize(("codec", "pair"), [("gbk", b"\xaa\xa1"), ("euc_jp", b"\xa9\xa1")])
    def test_pair_of_no_character_is_one_broken_spot(self, codec, pair):
        text = self._JAPANESE if codec == "euc_jp" else self._SIMPLIFIED

        data = text.encode(codec) + pair + text.encode(codec)
        guess = (data.decode("utf-8", errors="replace"), "utf-8(replaced)")   # handed over: some guesses know the pair

        assert _declared_though_damaged(data, codec, guess) == (f"{text}�{text}", f"{codec}(replaced)")

    def test_declaration_needs_five_whole_characters_for_each_broken_spot(self):
        """Bytes of no text in particular hold pairs of every one of these charsets."""
        few, enough = (b"\x81 ".join([self._TRADITIONAL[:count].encode("big5")] * 12) for count in (4, 6))

        assert decode_text(few, "big5")[1] != "big5(replaced)"
        assert decode_text(enough, "big5")[1] == "big5(replaced)"

    def test_many_broken_spots_of_euc_jp_take_no_memory(self):
        """The decoder hands one error object to the handler for all the broken spots: raised there again for each, its
        traceback grew with every one, and 20 MB took 5 GB."""
        data = (self._JAPANESE.encode("euc_jp") + self._BROKEN) * 2000
        tracemalloc.start()
        try:
            decoded, encoding = decode_text(data, "euc-jp")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

        assert encoding == "euc_jp(replaced)" and decoded.count("�") == 2000
        assert peak < 20 * len(data)


class TestAsciiUtf16WithoutBom:
    """UTF-16 without a BOM whose text is all ASCII decoded strictly as UTF-8 with a NUL after every letter: detection said HTML,
    and the page came out as `<\\x00h\\x00t\\x00m\\x00l\\x00…`."""

    _PAGE = "<!DOCTYPE html><html><head><title>Report</title></head><body><h1>Quarterly report</h1><p>Revenue grew 5%.</p></body></html>"

    @pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
    @pytest.mark.parametrize("filename", ["r.html", None])
    def test_page_is_read(self, codec, filename):
        result = convert(self._PAGE.encode(codec), filename)

        assert result.format is DocumentFormat.HTML
        assert result.text == "# Quarterly report\n\nRevenue grew 5%."
        assert result.metadata["encoding"] == codec

    @pytest.mark.parametrize("charset", ["utf-16le", "utf-16be"])
    def test_mail_part_declaring_utf16_is_read(self, charset):
        body = base64.encodebytes("<p>Hello there, meeting at 3pm.</p>".encode(charset.replace("16", "-16"))).decode()
        data = (f"From: a@example.com\r\nTo: b@example.com\r\nSubject: S\r\nMIME-Version: 1.0\r\n"
                f"Content-Type: text/html; charset={charset}\r\nContent-Transfer-Encoding: base64\r\n\r\n{body}").encode()

        result = convert(data, "a.eml")

        assert result.text.endswith("\n\nHello there, meeting at 3pm.")

    def test_utf8_with_nul_padded_fields_stays_utf8(self):
        data = "이름\x00\x00\x00\x00나이\x00\x00\x00\x00주소".encode()

        assert decode_text(data) == ("이름\x00\x00\x00\x00나이\x00\x00\x00\x00주소", "utf-8")

    def test_nul_terminated_names_stay_utf8(self):
        """A quarter of the bytes are NULs, all at one parity: fewer than every third byte. As UTF-16 it is `楋m敌e慈n`."""
        data = b"Kim\x00Lee\x00Han\x00"

        assert decode_text(data) == ("Kim\x00Lee\x00Han\x00", "utf-8")

    def test_nuls_at_both_parities_stay_utf8(self):
        """Fields separated by two NULs: nearly half of the bytes are NULs, half of them at each parity. Read as UTF-16 the
        letters next to them became ideographs (`A䈀C䐀…`)."""
        data = b"A\x00\x00BC\x00\x00DE\x00\x00FG\x00\x00H"

        assert decode_text(data) == (data.decode(), "utf-8")

    def test_last_letter_cut_after_its_first_byte_is_kept(self):
        assert decode_text("OK thanks".encode("utf-16-le")[:-1]) == ("OK thanks", "utf-16-le")
        assert convert("OK thanks".encode("utf-16-le")[:-1], "a.txt").text == "OK thanks"

    def test_cut_byte_after_a_character_outside_ascii_is_dropped(self):
        """The first byte of `한` (U+D55C) is `\\`; after another syllable it is not taken for a letter."""
        assert decode_text("Thanks a lot 감한".encode("utf-16-le")[:-1]) == ("Thanks a lot 감", "utf-16-le")

    def test_only_the_byte_order_of_the_nuls_is_tried_first(self):
        """Big-endian text with two broken bytes does not decode as such; in the other byte order it is `伀䯾 琀栀…`. With a
        declared charset it is read as before."""
        data = bytearray("OK thanks".encode("utf-16-be"))
        data[2] = data[12] = 0xFE

        text, encoding = decode_text(bytes(data), "windows-1251")

        assert encoding == "cp1251"
        assert text.replace("\x00", "") == "OюK thaюnks"


class TestSmallScriptUtf16WithoutBom:
    """UTF-16 without a BOM of Cyrillic, Arabic, Devanagari or Thai text has every byte below 0x80 and NULs only after its
    spaces and punctuation, so strict UTF-8 took it: the text came out as `@825B, :0: 45;0?`, an HTML page showed its tags as
    text, and a paragraph without a line break was rejected as binary."""

    _TEXTS = {
        "ru": "Привет, как дела? Это тестовый документ для проверки кодировки.\r\nОтчёт о продажах за третий квартал 2024 года.",
        "uk": "Звіт про продаж за третій квартал. Дякую за увагу, Євгене.",
        "ar": "هذا تقرير المبيعات للربع الثالث. شكرا لاهتمامكم.",
        "hi": "यह एक परीक्षण दस्तावेज़ है। धन्यवाद, नमस्ते।",
        "th": "นี่คือ เอกสาร ทดสอบ ขอบคุณ ครับ",
    }

    @pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
    @pytest.mark.parametrize("language", list(_TEXTS))
    def test_text_is_read(self, language, codec):
        text = self._TEXTS[language]

        assert decode_text(text.encode(codec)) == (text, codec)
        assert convert(text.encode(codec), "a.txt").text == text.replace("\r\n", "\n")

    @pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
    def test_paragraph_without_a_line_break_is_text(self, codec):
        text = "Привет, как дела? Это тестовый документ для проверки кодировки. Спасибо за внимание."

        result = convert(text.encode(codec), None)

        assert result.format is DocumentFormat.TEXT
        assert result.text == text

    @pytest.mark.parametrize("codec", ["utf-16-le", "utf-16-be"])
    def test_page_is_read_as_html(self, codec):
        page = "<html><body><h1>Отчёт</h1><p>Продажи выросли на 5%, спасибо.</p></body></html>"

        result = convert(page.encode(codec), "r.html")

        assert result.text == "# Отчёт\n\nПродажи выросли на 5%, спасибо."
        assert result.metadata["encoding"] == codec

    @pytest.mark.parametrize("data", [
        b"35=D\x0149=SENDER\x0156=TARGET\x0134=12\x0152=20240105-01:00:00\x00\n",  # a FIX log line with a NUL
        b"rep\x04o\x00\x00r\x00\x05t \x03\x03o\x00f,",  # UTF-8 with stray NULs and control bytes
        "über, the ü\x1fbe\x0er \x00\x02your\nt\x07he,\x00".encode(),
        b"\x00\x02\x04\x02a\x01\x04\x02",
    ])
    def test_byte_text_with_nuls_and_control_bytes_keeps_its_reading(self, data):
        assert decode_text(data) == (data.decode(), "utf-8")


class TestDeclaredUtf16WithoutBom:
    """A declared `utf-16le` / `utf-16be` is taken only when the bytes bear it out. Taken whenever the bytes decoded into
    printable characters, ASCII and UTF-8 text carrying that label came out as ideographs without a warning."""

    @pytest.mark.parametrize("charset", ["utf-16le", "UTF-16BE"])
    def test_ascii_page_with_the_wrong_label(self, charset):
        data = f'<html><head><meta charset="{charset}"><title>Invoice</title></head><body><p>Total: 1,250 USD.</p></body></html>'.encode()
        assert len(data) % 2 == 0

        result = convert(data, "a.html")

        assert result.text == "# Invoice\n\nTotal: 1,250 USD."
        assert result.warnings == []

    @pytest.mark.parametrize("body", [b"Total: 1,250 USD", b"See you at 10:30", b"OK thanks "])
    def test_ascii_mail_part_with_the_wrong_label(self, body):
        data = (b"From: a@example.com\r\nTo: b@example.com\r\nSubject: S\r\nMIME-Version: 1.0\r\n"
                b'Content-Type: text/plain; charset="utf-16le"\r\nContent-Transfer-Encoding: base64\r\n\r\n'
                + base64.encodebytes(body))

        result = convert(data, "a.eml")

        assert result.text.endswith("\n\n" + body.decode().strip())
        assert result.warnings == []

    @pytest.mark.parametrize("charset", ["utf-16le", "utf-16be"])
    @pytest.mark.parametrize("text", ["매출 보고서 2024년", "회의록 요약입니다.", "café déjà vu!", "Привет"])
    def test_utf8_with_the_wrong_label(self, charset, text):
        data = text.encode()
        assert len(data) % 2 == 0

        assert decode_text(data, charset) == (text, "utf-8")

    @pytest.mark.parametrize(("data", "charset"), [(b"Thanks", "utf-16be"), (b"Report", "utf-16be"), (b"Mail", "utf-16le")])
    def test_ascii_word_whose_byte_pairs_are_everyday_ideographs(self, data, charset):
        """`Thanks` is `周慮歳` and `Mail` is `慍汩`: everyday characters, but valid UTF-8 first."""
        assert decode_text(data, charset) == (data.decode(), "utf-8")

    def test_korean_utf8_page_with_the_wrong_label(self):
        data = '<html><head><meta charset="utf-16le"></head><body><p>매출 보고서 2024</p></body></html>'.encode()
        assert len(data) % 2 == 0

        assert convert(data, "a.html").text == "매출 보고서 2024"

    @pytest.mark.parametrize("text", [
        "매출 보고서입니다", "확인했습니다", "これは日本語です", "这是简体中文文本",   # CJK: no NUL at all without a space
        "Это русский текст", "Привет", "مرحبا", "नमस्ते दुनिया", "Γειά σου", "OK thanks",    # below U+2000: a control byte in every pair
    ])
    @pytest.mark.parametrize("order", ["le", "be"])
    def test_real_utf16_as_declared(self, text, order):
        assert decode_text(text.encode(f"utf-16-{order}"), f"utf-16{order}") == (text, f"utf-16-{order}")

    @pytest.mark.parametrize("charset", ["utf-16le", "utf-16be"])
    @pytest.mark.parametrize("body", [b"Yes\n", b"5\n", b"OK\r\n\r\n", b"30\r\n", b"K\r", b"1\t2\t3\n4\t5\t6\n", b"4\t5\t6\n7\t8\t9\n",
                                      b"id\tqt\n1\t3\n2\t5\n", b"a\nb\nc\n", b"x\ty\t"])
    def test_plain_ascii_bytes_are_ascii_whatever_the_label(self, body, charset):
        """A tab or a line break in every other byte is the high byte of an Indic letter: `Yes\\n` read `教ੳ`, `5\\n` read `ਵ`
        and a table of one-digit numbers between tabs read as Devanagari."""
        assert len(body) % 2 == 0
        assert decode_text(body, charset) == (body.decode(), "utf-8")

        data = (b"From: a@example.com\r\nTo: b@example.com\r\nSubject: S\r\nMIME-Version: 1.0\r\n"
                + f'Content-Type: text/plain; charset="{charset}"\r\nContent-Transfer-Encoding: base64\r\n\r\n'.encode()
                + base64.encodebytes(body))
        result = convert(data, "a.eml")

        assert result.text.split("\n\n", 1)[1] == body.decode().strip()
        assert result.warnings == []

    @pytest.mark.parametrize(("text", "order"), [("नमस्ते", "le"), ("नमस्ते", "be"), ("ਸਤਿ", "le"), ("你好", "le")])
    def test_known_gap_utf16_made_of_plain_ascii_bytes_reads_as_ascii(self, text, order):
        """A word without a space or a line break whose every character has two printable (or tab / line break) bytes."""
        data = text.encode(f"utf-16-{order}")

        assert decode_text(data, f"utf-16{order}") == (data.decode("ascii"), "utf-8")

    def test_word_without_a_space_is_valid_utf8_too(self):
        """Why 'valid UTF-8 without a NUL' is not the test for a wrong label: every Cyrillic letter is `xx 04`."""
        data = "Привет".encode("utf-16-le")

        assert b"\x00" not in data
        assert data.decode() == "\x1f\x04@\x048\x042\x045\x04B\x04"
        assert decode_text(data, "utf-16le")[0] == "Привет"

    @pytest.mark.parametrize(("declared", "actual"), [("utf-16be", "utf-16-le"), ("utf-16le", "utf-16-be")])
    def test_ascii_utf16_declared_in_the_other_byte_order(self, declared, actual):
        """`OK thank` little-endian read as big-endian is `伀䬀 琀栀…`, all printable."""
        assert decode_text("OK thank".encode(actual), declared) == ("OK thank", actual)

    @pytest.mark.parametrize("data", [
        b"OK t\x80hanks", b"name,age,city\nKim,30,Seoul\xffLee,25,Busan\n",   # a broken byte
        "naïve café!".encode("cp1252") + b" ",
    ])
    def test_other_byte_text_with_the_wrong_label(self, data):
        assert len(data) % 2 == 0

        assert not decode_text(data, "utf-16be")[1].startswith("utf-16")
        assert not decode_text(data, "utf-16le")[1].startswith("utf-16")


class TestMalformedNesting:
    """The parser nests unclosed tags and tag typos one level deeper each time, so input the size of a normal document took tens
    of seconds or was rejected as a 'corrupted document'."""

    @pytest.mark.timing
    def test_unclosed_nested_blockquotes_stay_small_and_fast(self):
        """Unclosed `<blockquote>`s prefixed `> ` again to all the inner text at every level, so 4,500 levels (58KB) took 48 s and
        2.9 GB. Quote marks are stacked only up to 20 levels."""
        import time

        html = "".join(f"<blockquote>인용 {index}" for index in range(4_500))

        started = time.perf_counter()
        result = convert(html.encode(), "a.html", ConvertOptions(max_chars=None))

        assert time.perf_counter() - started < 5
        assert "인용 0" in result.text
        assert "인용 4499" in result.text
        assert max(line.count(">") for line in result.text.split("\n")) == 20

    def test_nested_quotes_within_the_limit_keep_every_level(self):
        html = "<blockquote>바깥<blockquote>안쪽</blockquote></blockquote>"

        result = convert(html.encode(), "a.html")

        assert result.text == "> 바깥\n>\n> > 안쪽"

    def test_heading_tags_left_open_by_a_typo_become_separate_headings(self):
        """With the typo `<h3>` for `</h3>` made 400 times, headings nested 400 deep and the whole document was rejected with a
        recursion limit error. As a browser does, a heading inside a heading is moved out to after the outer heading."""
        html = "<html><body>" + "".join(f"<h3>{index}. 항목 제목<h3>\n본문 내용 {index}<br>\n" for index in range(400))

        result = convert(html.encode(), "a.html", ConvertOptions(max_chars=None))

        assert result.text.startswith("### 0. 항목 제목\n\n### 본문 내용 0\n\n### 1. 항목 제목\n\n")
        assert "### 399. 항목 제목\n\n### 본문 내용 399" in result.text

    def test_heading_inside_a_heading_follows_it(self):
        result = convert("<h2>개요<h3>세부</h3></h2><p>본문</p>".encode(), "a.html")

        assert result.text == "## 개요\n\n### 세부\n\n본문"

    @pytest.mark.timing
    def test_many_heading_tags_left_open_take_linear_time(self):
        """Each time a heading inside a heading was moved out, bs4 walked the whole remaining chain under the heading being moved, so
        156KB of repeated `<h3>제목` took 9.9 s (quadratic)."""
        def seconds(count: int) -> float:
            data = ("<html><body>" + "<h3>제목" * count + "</body></html>").encode()
            return fastest(lambda: convert(data, "a.html", ConvertOptions(max_chars=None)))

        small, large = seconds(2_000), seconds(8_000)

        assert large < 8 * small + 0.5


class TestContentOutsideTableCells:
    """Text placed inside a table but outside any cell (`</tr>소계: 300<tr>`, `<table>안내</table>`), and the next table that ended
    up inside a table (outside any cell) because `</table>` was left out, vanished without a warning. As a browser does, text
    outside the cells goes before the table and a table outside the cells goes after it."""

    def test_text_between_rows_comes_before_the_table(self):
        html = "<table><tr><td>가</td><td>1</td></tr>소계: 300<tr><td>나</td><td>2</td></tr></table>"

        result = convert(html.encode(), "a.html")

        assert result.text == "소계: 300\n\n| 가 | 1 |\n| --- | --- |\n| 나 | 2 |"

    def test_inline_element_between_rows_comes_before_the_table(self):
        html = "<table><tr><td>가</td><td>1</td></tr><b>소계: 300</b><tr><td>나</td><td>2</td></tr></table>"

        result = convert(html.encode(), "a.html")

        assert result.text.startswith("소계: 300\n\n| 가 | 1 |")

    def test_table_with_only_text_keeps_the_text(self):
        result = convert("<table>안내 문구</table>".encode(), "a.html")

        assert result.text == "안내 문구"

    def test_table_left_open_before_the_next_table_keeps_both(self):
        html = ("<table><tr><td>가</td><td>1</td></tr><table><tr><td>나</td><td>2</td></tr><tr><td>다</td><td>3</td></tr>"
                "</table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "| 가 | 1 |\n| --- | --- |\n\n| 나 | 2 |\n| --- | --- |\n| 다 | 3 |"

    def test_text_after_a_table_inside_a_table_left_open_stays_after_it(self):
        # A browser closes the first table at the second one's start tag: the heading between them goes before the first,
        # what follows the second stays after it
        html = ("<h2>1. 매출</h2><table><tr><td>사과</td><td>3</td></tr><h2>2. 비용</h2>"
                "<table><tr><td>임대료</td><td>100</td></tr></table><h2>3. 요약</h2><p>이익이 늘었다.</p>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("## 1. 매출\n\n## 2. 비용\n\n| 사과 | 3 |\n| --- | --- |\n\n| 임대료 | 100 |\n| --- | --- |\n\n"
                               "## 3. 요약\n\n이익이 늘었다.")

    def test_whitespace_and_hidden_inputs_between_rows_add_nothing(self):
        html = ("<table>\n  <input type=hidden name=id value=7>\n<tr><td>가</td><td>1</td></tr>\n&nbsp;\n"
                "<tr><td>나</td><td>2</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "| 가 | 1 |\n| --- | --- |\n| 나 | 2 |"

    def test_rows_wrapped_in_a_form_stay_in_the_table(self):
        html = "<table><form action=x><tr><td>이름</td><td>값</td></tr><tr><td>홍</td><td>1</td></tr></form></table>"

        result = convert(html.encode(), "a.html")

        assert result.text == "| 이름 | 값 |\n| --- | --- |\n| 홍 | 1 |"

    @pytest.mark.parametrize("wrapper", ['form method="post" action="/edit"', "div", "center", "label", "strong"])
    def test_cells_wrapped_inside_a_row_are_read(self, wrapper):
        name = wrapper.split()[0]
        html = (f"<table><tr><th>Name</th><th>Qty</th></tr>"
                f"<tr><{wrapper}><input type=hidden name=id value=7><td>Apple</td><td>3</td></{name}></tr>"
                f"<tr><{wrapper}><td>Pear</td><td>5</td></{name}></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "| Name | Qty |\n| --- | --- |\n| Apple | 3 |\n| Pear | 5 |"

    def test_text_beside_wrapped_cells_comes_before_the_table(self):
        html = "<table><tr><div>Note<td>a</td><td>b</td></div></tr><tr><td>c</td><td>d</td></tr></table>"

        result = convert(html.encode(), "a.html")

        assert result.text == "Note\n\n| a | b |\n| --- | --- |\n| c | d |"

    def test_a_table_inside_a_wrapped_cell_is_read(self):
        html = ("<table><tr><td>Layout</td><form><td><table><tr><td>a</td><td>b</td></tr><tr><td>c</td><td>d</td></tr>"
                "</table></td></form></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "Layout\n\n| a | b |\n| --- | --- |\n| c | d |"

    @pytest.mark.parametrize(("html", "expected"), [
        ("<table><td>Name</td><td>Kim</td></table>", "| Name | Kim |\n| --- | --- |"),
        ("<table><tr><th>Item</th><th>Price</th></tr><td>Apple</td><td>100</td></table>",
         "| Item | Price |\n| --- | --- |\n| Apple | 100 |"),
        ("<table><tbody><tr><td>a</td><td>b</td></tr><td>c</td>note<td>d</td><tr><td>e</td><td>f</td></tr></tbody></table>",
         "note\n\n| a | b |\n| --- | --- |\n| c | d |\n| e | f |"),
        ("<table><caption>Prices</caption><td>a</td><td>b</td></table>", "Prices\n\n| a | b |\n| --- | --- |"),
    ], ids=["no-row", "row-left-out", "between-rows", "after-a-caption"])
    def test_cells_outside_any_row_are_read(self, html, expected):
        result = convert(html.encode(), "a.html")

        assert result.text == expected

    @pytest.mark.parametrize(("html", "expected"), [
        ('<table><tr><td>Name</td><td>Value</td><form action="/save"><tr><td>City</td><td>Seoul</td></tr><tr><td>Zip</td>'
         "<td>04524</td></tr></form></table>", "| Name | Value |\n| --- | --- |\n| City | Seoul |\n| Zip | 04524 |"),
        ("<table><tr><td>Name</td><td>Value</td><font><tr><td>City</td><td>Seoul</td></tr></font></table>",
         "| Name | Value |\n| --- | --- |\n| City | Seoul |"),
        ("<table><tr><td>Name</td><td>Value</td><div><tr><td>City</td><td>Seoul</td></tr></div></table>",
         "| Name | Value |\n| --- | --- |\n| City | Seoul |"),
        ("<table><tr><form><td>A</td><td>B</td><tr><td>C</td><td>D</td></tr></form></table>",
         "| A | B |\n| --- | --- |\n| C | D |"),
        ("<table><tr><td>a</td><td>1</td><span><tr><td>b</td><td>2</td><span><tr><td>c</td><td>3</td></tr></span></tr>"
         "</span></table>", "| a | 1 |\n| --- | --- |\n| b | 2 |\n| c | 3 |"),
        ("<table><tr><td>A</td><td>B</td><form><tr><td>C</td><td>D</td></tr><td>E</td><td>F</td></form></table>",
         "| A | B |\n| --- | --- |\n| C | D |\n| E | F |"),
        ("<table><tr><thead><td>T</td></thead></tr><tr><td>x</td></tr></table>", "T\n\nx"),
    ], ids=["form", "font", "div", "form-around-cells", "nested", "cells-after-a-row", "row-group"])
    def test_rows_inside_an_element_left_in_an_open_row_are_read(self, html, expected):
        """lxml keeps a row that opens inside an element left in an open row inside it, and once the element was unwrapped
        the row lay inside the other: every row of the form was lost without a warning (`| Name | Value |` alone), and so
        was the text of a row group inside a row. A browser closes the open row at the next row."""
        assert convert(html.encode(), "a.html").text == expected

    @pytest.mark.timing
    @pytest.mark.parametrize("build", [
        lambda count: "<table><tr><td>a</td><td>b</td><form>" + "<tr><td>v</td><td>w</td></tr>" * count + "</form></table>",
        lambda count: ("<table><tr><td>a</td><td>b</td><form>" + "<tr><td>v</td><td>w</td></tr><td>c</td><td>d</td>" * count
                       + "</form></table>"),
    ], ids=["rows", "rows-and-cells"])
    def test_thousands_of_rows_inside_an_open_row_are_read_quickly(self, build):
        def seconds(count):
            data = build(count).encode()
            return fastest(lambda: convert(data, "a.html", ConvertOptions(max_chars=None)))

        small, large = seconds(1_000), seconds(8_000)

        assert large < 8 * small * 2 + 0.5

    @pytest.mark.timing
    @pytest.mark.parametrize("build", [
        lambda count: "<table><tr><th>a</th><th>b</th></tr><tr><form>" + "<td>v</td>" * count + "</form></tr></table>",
        lambda count: "<table>" + "<tr><td>a</td><td>b</td></tr><td>c</td><td>d</td>" * count + "</table>",
        # each cell behind one more wrapper: unwrapped level by level, every level put back all the cells below it
        lambda count: "<table><tr>" + "<label><td>v</td>" * count + "</label>" * count + "</tr></table>",
    ], ids=["wrapped", "outside-rows", "nested-wrappers"])
    def test_thousands_of_wrapped_cells_and_cells_outside_rows_are_read_quickly(self, build):
        def seconds(count):
            data = build(count).encode()
            return fastest(lambda: convert(data, "a.html", ConvertOptions(max_chars=None)))

        small, large = seconds(2_000), seconds(16_000)

        assert large < 8 * small * 2 + 0.5

    @pytest.mark.timing
    def test_deeply_chained_open_tables_are_read_quickly(self):
        import time

        html = "<table><tr><td>칸</td><td>값</td></tr>" * 5_000 + "가장 안쪽"

        started = time.perf_counter()
        result = convert(html.encode(), "a.html", ConvertOptions(max_chars=None))

        assert time.perf_counter() - started < 12
        assert "가장 안쪽" in result.text
        assert result.text.count("| 칸 | 값 |") == 5_000


class TestShortDamagedLegacyKorean:
    """Short CP949 text with one byte cut off failed the '10 Hangul characters per replacement character' condition, fell through
    to statistical detection and was garbled as a whole into cp874/utf-16 characters, without a warning."""

    @pytest.mark.parametrize("text", ["결재 완료", "확인", "회의록 요약: 다음 주 화요일"])
    def test_short_korean_with_a_cut_last_byte_is_read_as_korean(self, text):
        data = text.encode("cp949") + b"\xb0"

        decoded, encoding = decode_text(data)

        assert decoded == f"{text}�"
        assert encoding == "cp949(replaced)"

    @pytest.mark.parametrize(
        ("text", "encoding"),
        [("Приветствую", "cp1251"), ("Ελληνικά", "cp1253"), ("Grüße aus Köln", "cp1252"), ("日本語です", "shift_jis")],
        ids=["russian", "greek", "german", "japanese"],
    )
    def test_other_encodings_with_an_odd_last_byte_are_not_read_as_korean(self, text, encoding):
        decoded, name = decode_text(text.encode(encoding) + b"\xb0")

        assert not name.startswith("cp949")


class TestCodeBlockWithFenceInside:
    """When a `<pre>` contained a ``` line (code showing a Markdown example), that line closed the code block, so the code after it
    became text outside the block, and the neutralizing of unpaired fences broke the outer closing fence."""

    @pytest.mark.parametrize("inner", ["```\nb   c", "```python\nb   c\n```", "  ```\nb   c"],
                             ids=["unpaired", "paired", "indented"])
    def test_fence_lines_inside_pre_stay_inside_the_code_block(self, inner):
        html = f"<pre>a\n{inner}</pre><p>뒤 문단</p>"

        result = convert(html.encode(), "a.html")

        lines = result.text.split("\n")
        fences = [line for line in lines if line.lstrip().startswith("```")]
        assert fences == ["```", "```"]
        assert "b   c" in lines
        assert result.text.endswith("```\n\n뒤 문단")

    @pytest.mark.parametrize("before", ["\n&#x200b;", "\n&#xe000;", "\n``&shy;", "\n&#x3000;", "\n&#xfeff; ", "&#x0c;"],
                             ids=["zero-width-space", "private-use", "soft-hyphen-inside", "wide-space", "bom", "form-feed"])
    def test_fence_line_behind_a_character_that_cleaning_removes(self, before):
        """The line was no fence line when the code was written and one once `clean_text` had removed the character (or
        made the form feed a line break): it closed the block and the code after it lost its whitespace."""
        fence = "`" if "``" in before else "```"
        html = f"<pre>a   1{before}{fence}\n\n\nb   2</pre><p>뒤   문단</p>"

        result = convert(html.encode(), "a.html")

        indent = " " if before.endswith((" ", "&#x3000;")) else ""
        expected = [f"```\na   1\n{indent}\\```\n\n\nb   2\n```\n\n뒤 문단"]
        if before == "&#x0c;":
            # libxml2 before 2.14 drops the reference to a form feed: the backticks then stand in the line of the code
            expected.append("```\na   1```\n\n\nb   2\n```\n\n뒤 문단")
        assert result.text in expected


class TestTextThatLooksLikeAFence:
    """A paragraph that is "```" or "~~~" is text, and `clean_text` cannot tell it from the fence of a `<pre>`: it was paired
    with the opening fence of the code block after it, so the code lost its whitespace and the block's closing fence was
    neutralized as the unpaired one. The renderer settles the fence lines of its text before the text is cleaned
    (`_html_render._settle_fences`); only the fences of real code blocks are left to pair with each other."""

    def test_tilde_paragraph_before_a_code_block_that_holds_a_tilde_line(self):
        html = "<p>~~~</p><pre>x = 1\n~~~\ny   =   2</pre><p>after   text</p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "\\~~~\n\n```\nx = 1\n~~~\ny   =   2\n```\n\nafter text"

    @pytest.mark.parametrize("paragraph", ["```", "```js", "````"])
    def test_backtick_paragraph_before_a_code_block(self, paragraph):
        html = f"<p>{paragraph}</p><pre>x = 1\n\n\ny   =   2</pre><p>after   text</p>"

        result = convert(html.encode(), "a.html")

        assert result.text == f"\\{paragraph}\n\n```\nx = 1\n\n\ny   =   2\n```\n\nafter text"

    def test_backtick_paragraphs_around_a_code_block_are_not_paired_across_it(self):
        html = "<p>```</p><p>a   b</p><pre>x   =   1</pre><p>c   d</p><p>```</p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "\\```\n\na b\n\n```\nx   =   1\n```\n\nc d\n\n\\```"

    def test_fence_paragraph_in_a_quote_before_a_code_block(self):
        html = "<blockquote><p>```js</p><pre>x = 1\ny   =   2</pre><p>after   text</p></blockquote>"

        result = convert(html.encode(), "a.html")

        assert result.text == "> \\```js\n>\n> ```\n> x = 1\n> y   =   2\n> ```\n>\n> after text"

    def test_fence_paragraph_in_a_quote_does_not_reach_into_the_code_block(self):
        """The blank lines of a quote are collapsed outside its code blocks; the paragraph switched that off for the text
        after it and on inside the code block."""
        html = "<blockquote><p>```</p><div>a<br><br><br><br>b</div><pre>x\n\n\n\ny</pre></blockquote>"

        result = convert(html.encode(), "a.html")

        assert result.text == "> \\```\n>\n> a\n>\n> b\n>\n> ```\n> x\n>\n>\n>\n> y\n> ```"

    def test_fence_text_in_a_list_item_next_to_a_code_block(self):
        html = "<ul><li>```<br>open<pre>code   here</pre>```<br>x</li></ul>"

        result = convert(html.encode(), "a.html")

        assert result.text == "- \\``` open\n\n```\ncode   here\n```\n\n\\``` x"

    @pytest.mark.parametrize(("between", "expected"), [("<br>가운데   글<br>", "가운데 글"), ("<pre>x   y</pre>", "```\nx   y\n```")],
                             ids=["text", "code-block"])
    def test_every_fenced_text_of_a_list_item_is_cut_out(self, between, expected):
        """After a block is cut out of an item, the next line of text that may open one is looked for again from there."""
        html = f"<ul><li>a<br>```<br>code one<br>```{between}```<br>code two<br>```<br>끝</li></ul>"

        result = convert(html.encode(), "a.html")

        assert result.text == f"- a\n\n```\ncode one\n```\n\n{expected}\n\n```\ncode two\n```\n\n끝"

    def test_fence_paragraphs_that_pair_with_each_other_stay_a_code_block(self):
        """As in every other format (`test_markdown.py::TestUnclosedCodeFence`): only the unpaired one is neutralized."""
        html = "<pre>x</pre><p>```</p><p>code</p><p>```</p><p>```</p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "```\nx\n```\n\n```\n\n\n\ncode\n\n\n\n```\n\n\\```"

    def test_tilde_paragraphs_used_as_separators_leave_the_content_between_them_as_it_is(self):
        html = "<h2>공지</h2><p>~~~~~~~~</p><ul><li>a<ul><li>b</li></ul></li></ul><h2>제목</h2><p>~~~~~~~~</p><p>끝   글</p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "## 공지\n\n\\~~~~~~~~\n\n- a\n  - b\n\n## 제목\n\n\\~~~~~~~~\n\n끝 글"

    def test_fence_line_left_without_its_pair_is_text(self):
        from opendockit.extractors._html_render import _CODE_FENCE, _settle_fences

        rendered = (f"앞\n\n{_CODE_FENCE}\ncode\n{_CODE_FENCE}\n\n가운데 {_CODE_FENCE}\n\n> {_CODE_FENCE}\n> 뒤\n\n"
                    f"{_CODE_FENCE}\nx  y\n{_CODE_FENCE}\n\n{_CODE_FENCE}\n끝")

        assert _settle_fences(rendered) == ("앞\n\n```\ncode\n```\n\n가운데 ```\n\n> \\```\n> 뒤\n\n"
                                            "```\nx  y\n```\n\n\\```\n끝")

    def test_line_that_only_ends_with_the_key_of_a_fence_is_text(self):
        from opendockit.extractors._html_render import _CODE_FENCE, _settle_fences

        rendered = f"가 {_CODE_FENCE}\n```\n가 {_CODE_FENCE}"

        assert _settle_fences(rendered) == "가 ```\n\\```\n가 ```"

    def test_code_block_in_a_quote_in_a_list_item_before_another_code_block(self):
        html = ("<ol><li>항목<blockquote><pre>quoted  code</pre><p>인용 글</p></blockquote><pre>x = 1\n\n\ny  =  2</pre></li></ol>"
                "<ol><li>다음<pre>a\n\n\nb</pre></li></ol>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("1. 항목\n\n> ```\n> quoted  code\n> ```\n>\n> 인용 글\n\n```\nx = 1\n\n\ny  =  2\n```\n\n"
                               "1. 다음\n\n```\na\n\n\nb\n```")

    def test_text_that_holds_the_private_use_characters_of_a_fence_key_is_text(self):
        html = "<p>```&#xe026;</p><pre>a  b</pre>"

        result = convert(html.encode(), "a.html")

        assert result.text == "\\```\n\n```\na  b\n```"

    _CODE = "<pre>a   1\n\n\nb   2</pre>"
    _REMOVED = ["&#x200b;", "&shy;", "&#xfeff;", "&lrm;", "&#x2060;", "&#x1;", "&#xe000;", "&#xf0a0;"]
    _REMOVED_IDS = ["zero-width-space", "soft-hyphen", "bom", "lrm", "word-joiner", "control", "private-use", "symbol-font-space"]

    @pytest.mark.parametrize("removed", _REMOVED, ids=_REMOVED_IDS)
    def test_backtick_paragraph_behind_a_character_that_cleaning_removes(self, removed):
        """The paragraph was no fence line while the fences were settled and one once `clean_text` had removed the
        character: it was paired with the opening fence of the code block."""
        html = f"<p>{removed}```</p>{self._CODE}<p>after   text</p><p>``{removed}`</p>"

        result = convert(html.encode(), "a.html")

        last = "`` `" if removed == "&#xf0a0;" else "\\```"  # the glyph of a symbol font that stands for a space
        assert result.text == f"\\```\n\n```\na   1\n\n\nb   2\n```\n\nafter text\n\n{last}"

    @pytest.mark.parametrize("removed", _REMOVED[:-1], ids=_REMOVED_IDS[:-1])
    def test_fence_paragraph_whose_info_string_is_a_character_that_cleaning_removes_closes_as_it_will_be_read(self, removed):
        """"```" + the character closes the "```js" paragraph for `clean_text`; taken for an opening fence, the pair was
        "```js" and the last paragraph, and the last paragraph was then left to pair with the code block."""
        html = f"<p>```js</p><p>```{removed}</p><p>&#x3000;```</p>{self._CODE}"

        result = convert(html.encode(), "a.html")

        assert result.text == "```js\n\n\n\n```\n\n\\```\n\n```\na   1\n\n\nb   2\n```"

    def test_backticks_that_only_normalizing_makes_are_a_fence_paragraph(self):
        """NFC turns the Greek varia U+1FEF into a backtick."""
        html = f"<p>&#x1fef;&#x1fef;&#x1fef;</p>{self._CODE}"

        assert convert(html.encode(), "a.html").text == "\\```\n\n```\na   1\n\n\nb   2\n```"

    def test_item_text_that_starts_with_a_fence_behind_a_character_that_cleaning_removes(self):
        html = "<ul><li>&#x200b;```<br>open<pre>code   here</pre>&#x200b;```<br>x</li></ul>"

        result = convert(html.encode(), "a.html")

        assert result.text == "- \\``` open\n\n```\ncode   here\n```\n\n\\``` x"

    @pytest.mark.parametrize("paragraph", ["```", "&#x200b;```"])
    def test_fence_paragraph_of_one_mail_part_before_the_code_block_of_the_next(self, paragraph):
        """Each body part is rendered on its own and the parts are cleaned together: the fence paragraph of a part without
        a code block has to be settled in that part."""
        parts = "".join(f"--B\r\nContent-Type: text/html; charset=utf-8\r\n\r\n{body}\r\n" for body in (f"<p>{paragraph}</p>", self._CODE))
        data = ("Subject: s\r\nFrom: a@b.c\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=B\r\n\r\n"
                f"{parts}--B--\r\n").encode()

        assert convert(data, "m.eml").text == "Subject: s\nFrom: a@b.c\n\n\\```\n\n```\na   1\n\n\nb   2\n```"


def _mail(*parts: tuple[str, str, str, str | None], subtype: str = "alternative", attachment: bool = False) -> bytes:
    """A MIME mail holding transfer-encoded body parts (`(subtype, text, charset, encoding)`; 7bit when the encoding is None). With
    `attachment` it is wrapped in multipart/mixed and an Excel attachment is added. The subject is encoded per RFC 2047 (the
    shape mail programs write)."""
    from email.header import Header
    from email.mime.application import MIMEApplication
    from email.mime.multipart import MIMEMultipart
    from email.mime.nonmultipart import MIMENonMultipart

    body = MIMEMultipart(subtype)
    for kind, text, charset, encoding in parts:
        part = MIMENonMultipart("text", kind, charset=charset)
        payload = text.encode(charset)
        if encoding == "base64":
            import base64

            part.set_payload(base64.encodebytes(payload).decode("ascii"))
        elif encoding == "quoted-printable":
            import quopri

            part.set_payload(quopri.encodestring(payload).decode("ascii"))
        else:
            part.set_payload(text)
        part["Content-Transfer-Encoding"] = encoding or "7bit"
        body.attach(part)
    message = body
    if attachment:
        message = MIMEMultipart("mixed")
        message.attach(body)
        sheet = MIMEApplication(b"PK\x03\x04fake", "octet-stream")
        sheet.add_header("Content-Disposition", "attachment", filename="estimate.xlsx")
        message.attach(sheet)
    message["Subject"] = Header("견적서 송부 (3월)", "euc-kr").encode()
    message["From"] = "kim@example.com"
    message["To"] = "lee@example.com"
    return message.as_bytes()


class TestEncodedMail:
    """Mail whose body parts are base64 or quoted-printable (.eml, and .mht of the same structure) was detected as plain-text mail,
    so the MIME headers and base64 came out as they were in a 'successful' result. If there is an HTML part it is read, as with
    MHTML; if there are only plain-text parts they are decoded and read as text; the subject, sender and so on are decoded and
    placed at the very front."""

    HTML = "<html><body><p>안녕하세요.</p><table><tr><th>품목</th><th>단가</th></tr><tr><td>볼트</td><td>12,500</td></tr></table></body></html>"
    PLAIN = "안녕하세요. 단가는 12,500원입니다."

    @pytest.mark.parametrize("filename", ["mail.eml", "mail.mht", None])
    def test_html_part_of_an_encoded_mail_is_read_as_html(self, filename):
        data = _mail(("plain", self.PLAIN, "euc-kr", "base64"), ("html", self.HTML, "euc-kr", "base64"), attachment=True)

        result = convert(data, filename)

        assert result.format is DocumentFormat.HTML
        assert result.text == ("Subject: 견적서 송부 (3월)\nFrom: kim@example.com\nTo: lee@example.com\n\n안녕하세요.\n\n"
                               "| 품목 | 단가 |\n| --- | --- |\n| 볼트 | 12,500 |")
        assert "1 mail attachment(s) (estimate.xlsx) were not read. Convert attachments separately." in result.warnings

    @pytest.mark.parametrize("encoding", ["base64", "quoted-printable"])
    @pytest.mark.parametrize("filename", ["mail.eml", "mail.txt"])
    def test_plain_parts_of_an_encoded_mail_are_decoded(self, encoding, filename):
        data = _mail(("plain", self.PLAIN, "utf-8", encoding), subtype="mixed")

        result = convert(data, filename)

        assert result.format is DocumentFormat.TEXT
        assert result.text == f"Subject: 견적서 송부 (3월)\nFrom: kim@example.com\nTo: lee@example.com\n\n{self.PLAIN}"
        assert not result.warnings

    def test_mail_whose_parts_are_not_transfer_encoded_is_read_the_same_way(self):
        """Mail with only 7bit parts is also read with its headers decoded and without the MIME boundaries and part headers
        (previously it was text including the headers — test_core_mail_and_detect.py::TestMailWithoutTransferEncoding)."""
        data = _mail(("plain", "meeting notes", "us-ascii", None), subtype="mixed")

        result = convert(data, "mail.eml")

        assert result.format is DocumentFormat.TEXT
        assert result.text == "Subject: 견적서 송부 (3월)\nFrom: kim@example.com\nTo: lee@example.com\n\nmeeting notes"


class TestTitleRowInsideMultiRowHeader:
    """When the first row of the thead (or of the top th rows) is a title spanning the whole table width
    ('2024년 지점별 실적 (단위: 백만원)'), merging the multi-row header prefixed that title to every column name. The title is
    lifted out as a paragraph above the table (the same test as `markdown._title_of`), and a real parent header is still merged."""

    @pytest.mark.parametrize("head", [
        '<thead><tr><th colspan="4">2024년 지점별 실적 (단위: 백만원)</th></tr>'
        "<tr><th>지점</th><th>매출</th><th>비용</th><th>이익</th></tr></thead>",
        '<tr><th colspan="4">2024년 지점별 실적 (단위: 백만원)</th></tr><tr><th>지점</th><th>매출</th><th>비용</th><th>이익</th></tr>',
    ], ids=["thead", "th-only-rows"])
    def test_full_width_title_row_becomes_a_paragraph_above_the_table(self, head):
        html = f"<table>{head}<tr><td>서울</td><td>100</td><td>60</td><td>40</td></tr></table>"

        result = convert(html.encode(), "a.html")

        assert result.text == ("2024년 지점별 실적 (단위: 백만원)\n\n| 지점 | 매출 | 비용 | 이익 |\n| --- | --- | --- | --- |\n"
                               "| 서울 | 100 | 60 | 40 |")

    def test_title_above_a_grouped_header_is_lifted_and_the_group_is_still_merged(self):
        html = ('<table><thead><tr><th colspan="3">요금표</th></tr><tr><th rowspan="2">구분</th><th colspan="2">요금</th></tr>'
                "<tr><th>정가</th><th>할인가</th></tr></thead><tr><td>성인</td><td>100</td><td>80</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "요금표\n\n| 구분 | 요금 정가 | 요금 할인가 |\n| --- | --- | --- |\n| 성인 | 100 | 80 |"

    def test_two_column_table_with_a_spanning_title_row(self):
        html = ('<table><tr><th colspan="2">부서별 인원 현황</th></tr><tr><th>부서</th><th>인원</th></tr>'
                "<tr><td>영업</td><td>10</td></tr><tr><td>개발</td><td>20</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "부서별 인원 현황\n\n| 부서 | 인원 |\n| --- | --- |\n| 영업 | 10 |\n| 개발 | 20 |"


class TestIndentedLabelsInTables:
    """In a table that shows sub-accounts by indentation (`&nbsp;`, padding), like a financial statement, the indentation was lost
    and '매출원가' and its sub-account '재료비' read as the same level. The same mark as list levels inside a table cell
    (`└ `, `_lists.cell_level_mark`) is added."""

    def test_label_indented_with_non_breaking_spaces_is_marked(self):
        html = ("<table><tr><td>과목</td><td>금액</td></tr><tr><td>매출원가</td><td>600</td></tr>"
                "<tr><td>&nbsp;&nbsp;&nbsp;재료비</td><td>400</td></tr>"
                "<tr><td>&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;원재료</td><td>300</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == ("| 과목 | 금액 |\n| --- | --- |\n| 매출원가 | 600 |\n| └ 재료비 | 400 |\n"
                               "| └─ 원재료 | 300 |")

    def test_label_indented_with_padding_is_marked_relative_to_the_other_labels(self):
        html = ('<table><tr><th>과목</th><th>금액</th></tr><tr><td style="padding-left:4px">매출액</td><td>1,000</td></tr>'
                '<tr><td style="padding-left: 20px">상품매출</td><td>900</td></tr></table>')

        result = convert(html.encode(), "a.html")

        assert "| 매출액 | 1,000 |\n| └ 상품매출 | 900 |" in result.text

    def test_every_label_starting_with_the_same_spaces_is_not_marked(self):
        html = ("<table><tr><td>지점</td><td>매출</td></tr><tr><td>&nbsp;서울</td><td>100</td></tr>"
                "<tr><td>&nbsp;부산</td><td>80</td></tr></table>")

        result = convert(html.encode(), "a.html")

        assert result.text == "| 지점 | 매출 |\n| --- | --- |\n| 서울 | 100 |\n| 부산 | 80 |"


class TestDefinitionLists:
    """The terms and definitions of a `<dl>` became separate paragraphs, blurring the pairing of '시행일' and '2024-07-01'. A short
    definition goes on one line as `term: definition`."""

    def test_short_definitions_are_joined_to_their_terms(self):
        html = "<dl><dt>시행일</dt><dd>2024-07-01</dd><dt>대상</dt><dd>전 직원</dd><dd>파견 직원</dd></dl><p>끝</p>"

        result = convert(html.encode(), "a.html")

        assert result.text == "시행일: 2024-07-01\n\n대상: 전 직원; 파견 직원\n\n끝"

    def test_definition_with_blocks_keeps_the_term_on_its_own_line(self):
        html = "<dl><dt>절차</dt><dd><p>신청서를 낸다.</p><ul><li>온라인</li><li>방문</li></ul></dd></dl>"

        result = convert(html.encode(), "a.html")

        assert result.text == "절차\n\n신청서를 낸다.\n\n- 온라인\n- 방문"

    def test_deeply_nested_definition_lists_do_not_hit_the_recursion_limit(self):
        html = "<dl><dt>a</dt><dd>" * 3000 + "끝" + "</dd></dl>" * 3000

        result = convert(html.encode(), "a.html")

        assert result.text.endswith("끝")


class TestWesternHtmlWithoutAUsefulCharset:
    """Short Windows-1252 HTML was read as CP775 by statistical detection because of the markup characters, so `10€ café` became
    `10Ć cafķ` (a .txt of the same text is read correctly). It is judged by the text without the markup."""

    @pytest.mark.parametrize("head", ["", '<head><meta charset="euc-kr"></head>'], ids=["no-charset", "wrong-charset"])
    def test_short_cp1252_html_reads_like_the_same_text_file(self, head):
        data = f"<html>{head}<body><p>Price 10€ café — naïve</p></body></html>".encode("cp1252")

        result = convert(data, "a.html")

        assert result.text == "Price 10€ café — naïve"


class TestHeadingHoldingOnlyAPicture:
    """A heading holding nothing but a picture (a logo in an `<h1>`) was a heading, the picture placeholder counting as its text:
    the picture became a block of its own under a bare '#'."""

    @staticmethod
    def _uri() -> str:
        from tests import builder

        return "data:image/png;base64," + base64.b64encode(builder.png_bytes(200, 120, seed=2)).decode()

    @pytest.mark.parametrize(("picture", "placeholder"), [
        ("<img src='{uri}'>", "[Image]"),
        ("<img src='{uri}' alt='Logo'>", "[Image: Logo]"),
        ("<a href='https://example.com/'><img src='{uri}'></a>", "[Image]"),
    ], ids=["bare", "alt", "linked"])
    def test_picture_alone_in_a_heading_is_not_a_heading(self, picture, placeholder):
        html = f"<p>Intro</p><h1>{picture.format(uri=self._uri())}</h1><h2>Scope</h2><p>Body</p>"

        assert convert(html.encode(), "a.html").text == f"Intro\n\n{placeholder}\n\n## Scope\n\nBody"

    def test_heading_with_text_beside_the_picture_stays_a_heading(self):
        html = f"<h1><img src='{self._uri()}'> Annual report</h1><p>Body</p>"

        assert convert(html.encode(), "a.html").text == "# Annual report\n\n[Image]\n\nBody"



class TestNoteReferences:
    """A raised link into the page, or a link that says it is a note reference, whose text is a number is a note reference: it
    is written `[n]`, the footnote mark left alone everywhere else. Raised it read as an exponent (`GDP 2.5^4`, beside
    `100 m^2`), unraised its digits ran into the figure before it (`1,2001`)."""

    @staticmethod
    def _text(body: str) -> str:
        return convert(f"<html><body>{body}</body></html>".encode(), "a.html").text

    def test_raised_link_into_the_page_is_a_note_reference(self):
        text = self._text("<p>Population 8,000<sup>3</sup>, GDP 2.5<sup><a href='#fn4'>4</a></sup> over 100 m<sup>2</sup>; "
                          "see Smith<a class='fnref' href='#n3'><sup>3</sup></a> and Lee<sup> <a id='r5' href='#fn5'>5</a> </sup>.</p>")

        assert text == "Population 8,000^3, GDP 2.5[4] over 100 m^2; see Smith[3] and Lee[5]."

    def test_link_that_says_it_is_a_note_reference(self):
        text = self._text("<p>Revenue was 1,200<a role='doc-noteref' href='#fn1'>1</a> in 2019<a epub:type='noteref' href='#fn2'>2</a>.</p>")

        assert text == "Revenue was 1,200[1] in 2019[2]."

    def test_reference_in_a_heading_and_in_a_table_cell(self):
        text = self._text("<h2>Results<sup><a href='#fn9'>9</a></sup></h2><table><tr><th>k</th><th>v</th></tr>"
                          "<tr><td>GDP</td><td>2.5<sup><a href='#fn4'>4</a></sup></td></tr></table>")

        assert text == "## Results[9]\n\n| k | v |\n| --- | --- |\n| GDP | 2.5[4] |"

    def test_what_is_no_note_reference_stays(self):
        """A link to another page, a link into the page that is not raised (a page number of a table of contents), a raised
        link whose text is no number or is longer than four digits, a mark already in brackets, and code."""
        text = self._text("<p>cite<sup><a href='https://example.org/x'>5</a></sup> page <a href='#p12'>12</a> "
                          "x<sup><a href='#a'>a</a></sup> y<sup><a href='#b'>12345</a></sup> z<sup><a href='#c'>[7]</a></sup> "
                          "w<sup>2 <a href='#d'>3</a></sup></p><pre>a<sup><a href='#f'>1</a></sup></pre>")

        assert text == "cite^5 page 12 x^a y^{12345} z[7] w^{2 3}\n\n```\na1\n```"

