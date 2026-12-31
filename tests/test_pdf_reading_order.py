"""Reading order of one-column PDF pages: a short centred caption and the paragraph below it, and the positions of tables and pictures."""

from io import BytesIO

import pytest

from opendockit import ConvertOptions, convert
from opendockit.extractors._pdf_chars import _drop_cap, _initial_is_a_word
from tests import builder
from tests.test_pdf import _FONT, _korean_pdf


def _story_pdf(make_story) -> bytes:
    """Build a one-column document with reportlab platypus. `make_story(styles)` returns the list of flowables. `styles` holds the paragraph styles
    for body text (body), headings (heading) and centred captions (caption)."""
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import SimpleDocTemplate

    pdfmetrics.registerFont(UnicodeCIDFont(_FONT))
    body = ParagraphStyle("body", fontName=_FONT, fontSize=10, leading=15, wordWrap="CJK")
    styles = {"body": body, "heading": ParagraphStyle("heading", fontName=_FONT, fontSize=14, leading=20),
              "caption": ParagraphStyle("caption", parent=body, alignment=1), "colors": colors}
    buffer = BytesIO()
    SimpleDocTemplate(buffer).build(make_story(styles))
    return buffer.getvalue()


def _figure_report(styles, paragraph_repeats: int) -> list:
    """Heading → paragraph → picture → centred caption → paragraph → heading → table → '끝.'"""
    from reportlab.platypus import Image, Paragraph, Table, TableStyle

    table = Table([["연도", "매출", "증가율"]] + [[str(2019 + i), f"{(i + 1) * 1000:,}", f"{10 + i}%"] for i in range(6)])
    table.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), _FONT, 9), ("GRID", (0, 0), (-1, -1), 0.5, styles["colors"].black)]))
    return [Paragraph("1. 개요", styles["heading"]),
            Paragraph("아래 그림은 연도별 매출 추이를 보여준다. " * 4, styles["body"]),
            Image(BytesIO(builder.png_bytes(600, 300, seed=3)), width=300, height=150),
            Paragraph("그림 1. 연도별 매출 추이", styles["caption"]),
            Paragraph("그림에서 보듯이 매출은 꾸준히 증가하였다. " * paragraph_repeats, styles["body"]),
            Paragraph("2. 세부 내역", styles["heading"]),
            table,
            Paragraph("끝.", styles["body"])]


class TestCentredCaptionOnOneColumnPage:
    """pdfminer's text box flow (boxes_flow) sent a short centred caption behind the left-aligned paragraph below it, and the positions of tables
    and pictures were pushed back along with it."""

    @pytest.mark.parametrize("paragraph_repeats", [1, 3])
    def test_caption_under_a_figure_comes_before_the_paragraph_below_it(self, paragraph_repeats):
        text = convert(_story_pdf(lambda styles: _figure_report(styles, paragraph_repeats)), "a.pdf").sections[0].text

        order = [text.index(part) for part in ("아래 그림은", "그림 1. 연도별", "그림에서 보듯이", "# 2. 세부 내역", "| 연도 |", "끝.")]
        assert order == sorted(order)
        assert "그림에서 보듯이 매출은 꾸준히 증가하였다." in text

    def test_caption_above_a_table_comes_before_the_table_and_the_closing_line(self):
        """As in a LibreOffice document, the centred caption above a table was pushed behind the '끝.' below the table."""
        from reportlab.platypus import Paragraph, Table, TableStyle

        def story(styles):
            table = Table([["연도", "매출", "증가율"]] + [[str(2019 + i), f"{(i + 1) * 1000:,}", f"{10 + i}%"] for i in range(3)],
                          colWidths=[140, 140, 140])
            table.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), _FONT, 9),
                                       ("GRID", (0, 0), (-1, -1), 0.5, styles["colors"].black)]))
            return [Paragraph("1. 사업 실적", styles["heading"]),
                    Paragraph("올해 사업 실적을 아래와 같이 정리하였다. " * 3, styles["body"]),
                    Paragraph("2. 세부 내역", styles["heading"]),
                    Paragraph("표 1. 연도별 매출", styles["caption"]),
                    table,
                    Paragraph("끝.", styles["body"])]

        text = convert(_story_pdf(story), "a.pdf").sections[0].text

        order = [text.index(part) for part in ("# 2. 세부 내역", "표 1. 연도별 매출", "| 연도 |", "끝.")]
        assert order == sorted(order)

    def test_centred_lines_with_nothing_linking_them_to_the_left_aligned_text_stay_in_place(self):
        """A centred table title below a list → a picture frame drawn as a border only → a centred caption → a left-aligned subheading. With no
        line or picture linking the centred lines to the text on the left, the page looked like two columns and the subheading came out before the
        centred lines."""
        def draw(pdf, index):
            for row, item in enumerate(["합계 운영 계획 집행 예산", "계획 결과 일정 현황 부서", "지표 집행 결과 집행 지표"]):
                pdf.drawString(70, 475 - row * 16, f"{row + 1}.")
                pdf.drawString(88, 475 - row * 16, item)
            pdf.drawCentredString(297.6, 401, "<내용 대상>")
            pdf.rect(176.6, 278, 242, 98)
            pdf.setFont(_FONT, 9)
            pdf.drawCentredString(297.6, 262, "그림 1. 기간 기간 대상")
            pdf.setFont(_FONT, 14)
            pdf.drawString(60, 164, "3. 성과 담당")

        text = convert(_korean_pdf(draw), "a.pdf").sections[0].text

        order = [text.index(part) for part in ("1. 합계 운영", "<내용 대상>", "그림 1. 기간", "3. 성과 담당")]
        assert order == sorted(order)

    def test_caption_of_a_figure_in_the_right_column_is_not_put_into_the_left_column(self):
        """When the right column of a two-column page holds only a picture and its caption, the space beside the left-column lines below the
        caption is empty, but the picture is beside the left column, so this is a column gap."""
        from reportlab.lib.utils import ImageReader

        def draw(pdf, index):
            for line in range(24):
                pdf.drawString(57, 760 - line * 14, f"왼쪽 단의 {line + 1}번째 줄 본문이 이어집니다.")
            pdf.drawImage(ImageReader(BytesIO(builder.png_bytes(440, 300, seed=5))), 330, 600, width=200, height=150)
            pdf.drawCentredString(430, 585, "그림 1. 오른쪽 단 그림")

        text = convert(_korean_pdf(draw), "a.pdf").sections[0].text

        body = "\n".join(f"왼쪽 단의 {line + 1}번째 줄 본문이 이어집니다." for line in range(24))
        assert body in text


def _captioned_table_pairs(ruled_second: bool = True) -> bytes:
    """A page on which two groups of captioned side-by-side tables follow one below the other (two flex cells of a printed web page). There is a
    subheading above the second group."""
    from tests.test_pdf_table_columns import _grid

    pairs = [(750, "상반기", "하반기", [["월", "매출", "이익"], ["1월", "120", "11"], ["2월", "131", "13"], ["3월", "125", "10"]],
              [["월", "매출", "이익"], ["7월", "142", "15"], ["8월", "150", "17"], ["9월", "147", "14"]]),
             (620, "국내", "해외", [["지역", "매출", "비중"], ["서울", "520", "41%"], ["부산", "210", "17%"], ["대전", "95", "8%"]],
              [["국가", "매출", "비중"], ["미국", "230", "18%"], ["일본", "120", "10%"], ["베트남", "80", "6%"]])]

    def draw(pdf, index):
        pdf.setFont(_FONT, 15)
        pdf.drawString(60, 780, "반기별 실적 비교")
        pdf.drawString(60, 660, "지역별 비교")
        pdf.setFont(_FONT, 10)
        for top, left_caption, right_caption, left_rows, right_rows in pairs:
            pdf.drawString(60, top + 6, left_caption)
            pdf.drawString(300, top + 6, right_caption)
            _grid(pdf, top, 18, [60, 130, 200, 270], left_rows)
            _grid(pdf, top, 18, [300, 370, 440, 510], right_rows)

    return _korean_pdf(draw)


class TestCaptionsOverSideBySideTables:
    """When two groups of captioned side-by-side tables follow one below the other, pdfminer read the left captions and the right captions
    separately like columns, so a right caption went behind the next section's subheading and tables were placed after the wrong caption."""

    def test_caption_rows_stay_right_above_their_tables(self):
        result = convert(_captioned_table_pairs(), "a.pdf")

        text = result.text
        order = ["상반기", "하반기", "| 1월 |", "| 7월 |", "지역별 비교", "국내", "해외", "| 서울 |", "| 미국 |"]
        assert [text.index(word) for word in order] == sorted(text.index(word) for word in order)

    def test_label_value_block_right_above_a_table_is_not_a_caption_row(self):
        """The lower row of a 2×2 label/value block right above a table is not a caption row — the block's column-by-column reading order is left
        as it is."""
        from tests.test_pdf_table_columns import _grid

        def draw(pdf, index):
            pdf.setFont(_FONT, 10)
            for top, (label, value, other_label, other_value) in ((760, ("작성 부서", "인재개발팀", "작성일", "2026-09-15")),
                                                                  (745, ("승인자", "박본부장", "예산 총액", "48,500,000원"))):
                pdf.drawString(60, top, label)
                pdf.drawString(126, top, value)
                pdf.drawString(290, top, other_label)
                pdf.drawString(356, top, other_value)
            _grid(pdf, 732, 18, [60, 160, 260, 360, 460], [["구분", "과정명", "인원", "예산"], ["직무", "데이터 분석", "60", "9,000"],
                                                          ["공통", "법정 교육", "320", "5,600"]])

        result = convert(_korean_pdf(draw), "a.pdf")

        text = result.text
        assert text.index("인재개발팀") < text.index("승인자") < text.index("박본부장") < text.index("작성일") < text.index("예산 총액")

    @pytest.mark.parametrize("paragraphs", [3, 6])
    def test_first_line_of_a_paragraph_above_a_table_is_not_a_caption(self, paragraphs):
        """Two columns: a heading over a table at the top of the left column, a two-line paragraph over a table at the top of
        the right column. The first line of that paragraph, beside the heading and within a caption's gap of the right table
        (its second line in between), made a caption row with the heading and was pulled into the left column."""
        from reportlab.lib import colors
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import FrameBreak, Paragraph, Spacer, Table, TableStyle

        words = ("alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike november oscar papa quebec "
                 "romeo sierra tango uniform victor whiskey xray yankee zulu").split()

        def paragraph(tag, count):
            return " ".join([tag] + [words[index % len(words)] for index in range(count - 1)])

        def story(font):
            styles = getSampleStyleSheet()
            grid = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)])
            return [Paragraph("LEFTHEAD Introduction", styles["Heading2"]),
                    Table([["LTABLE Item", "Qty"], ["Pencil", "3"], ["Notebook", "2"]], style=grid), Spacer(1, 8),
                    *(Paragraph(paragraph(f"LEFTP{number}", 60), styles["BodyText"]) for number in range(paragraphs)),
                    FrameBreak(), Paragraph(paragraph("RIGHTFIRST", 8), styles["BodyText"]),
                    Table([["RTABLE Item", "Qty", "Price"], ["Pencil", "3", "500"], ["Notebook", "2", "1200"]], style=grid),
                    Paragraph(paragraph("RIGHTP", 60), styles["BodyText"])]

        text = convert(builder.pdf_two_column_story(story), "a.pdf", ConvertOptions(page_markers=False)).text

        marks = ["LEFTHEAD", "LTABLE", *(f"LEFTP{number}" for number in range(paragraphs)), "RIGHTFIRST", "RTABLE", "RIGHTP"]
        order = [text.index(mark) for mark in marks]
        assert order == sorted(order)


class TestCentredLinesOverTwoColumns:
    """On a two-column paper page whose right column is short and which has centred title and affiliation lines at the top, those lines were
    counted as right-column lines, so the column decision narrowed to only the height where the two columns run side by side and the section order
    became 1 → 4 → 2 → 3."""

    def test_short_right_column_under_centred_lines_comes_after_the_left_column(self):
        def draw(pdf, index):
            def at(x, top, size, text, centre=False):
                pdf.setFont(_FONT, size)
                (pdf.drawCentredString if centre else pdf.drawString)(x, 842 - top - size * 0.86, text)

            at(300, 76, 16, "물류 수요 예측 모델의 성능 비교", centre=True)
            at(300, 105, 9.5, "김연구, 이교수", centre=True)
            at(300, 131, 9.5, "한빛대학교 산업공학과, 미래대학교 경영학과", centre=True)
            at(88, 156, 9.5, "요약: 본 연구는 세 모델의 일별 물동량 예측 성능을 비교하였다. 실험 결과 변환기 모델의")
            at(88, 170, 9.5, "실험한 결과 변환기 모델의 오차가 가장 낮았다.")
            for title, top, count in (("1. 서론", 201, 7), ("2. 실험 방법", 343, 4), ("3. 결과 및 논의", 440, 8)):
                at(88, top, 13, title)
                for number in range(count):
                    at(88, top + 22 + number * 14, 9.5, f"{title[0]}절 본문: 물류 수요 예측은 인력 배치와 재고")
            at(308, 201, 13, "4. 결론")
            for number in range(3):
                at(308, 223 + number * 14, 9.5, "세 모델 모두 실무 적용이 가능한 수준이며")
            at(308, 265, 9.5, "권한다.")

        result = convert(_korean_pdf(draw), "a.pdf")

        headings = [line for line in result.text.splitlines() if line.startswith("## ")]
        assert headings == ["## 1. 서론", "## 2. 실험 방법", "## 3. 결과 및 논의", "## 4. 결론"]


def _hebrew_pdf() -> bytes:
    """A page with the Hebrew 'שלום' drawn in logical order (starting from the rightmost letter). The characters are defined by the ToUnicode of an
    Identity-H font."""
    import zlib

    from tests.test_pdf import _raw_pdf

    def stream(body: bytes) -> bytes:
        packed = zlib.compress(body)
        return b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(packed) + packed + b"\nendstream"

    glyphs = b"".join(b"BT /F1 12 Tf %d 700 Td <%04X> Tj ET\n" % (200 - index * 7, index + 1) for index in range(4))
    cmap = (b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /T def "
            b"1 begincodespacerange <0000> <FFFF> endcodespacerange "
            b"4 beginbfchar <0001> <05E9> <0002> <05DC> <0003> <05D5> <0004> <05DD> endbfchar "
            b"endcmap CMapName currentdict /CMap defineresource pop end end")
    return _raw_pdf({1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                     3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
                        b"/Resources << /Font << /F1 6 0 R >> >> >>",
                     4: stream(glyphs), 5: stream(cmap),
                     6: b"<< /Type /Font /Subtype /Type0 /BaseFont /T /Encoding /Identity-H /ToUnicode 5 0 R "
                        b"/DescendantFonts [<< /Type /Font /Subtype /CIDFontType2 /BaseFont /T "
                        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> /DW 580 >>] >>"})


class TestSymbolsDrawnAfterTheirLine:
    """LibreOffice draws bullet symbols and Roman numerals in a fallback font, later than the rest of the line. pdfminer joins characters in
    drawing order, so '○ 5개 기관 선정' became '5○ 개 기관 선정' and 'Ⅰ. 사업 개요' became '. Ⅰ 사업 개요'."""

    @pytest.mark.parametrize(("symbol", "rest"), [("○", " 5개 기관 선정"), ("※", " 1인당 최대 500만원"), ("Ⅰ", ". 사업 개요")])
    def test_symbol_drawn_after_the_rest_of_its_line_is_read_first(self, symbol, rest):
        def draw(pdf, index):
            pdf.setFont(_FONT, 11)
            width = pdf.stringWidth(symbol, _FONT, 11)
            head = rest[:2]
            pdf.drawString(90 + width, 700, head)  # drawn in the order: start of the line → symbol → the rest
            pdf.drawString(90, 700, symbol)
            pdf.drawString(90 + width + pdf.stringWidth(head, _FONT, 11), 700, rest[2:])

        result = convert(_korean_pdf(draw), "a.pdf")

        assert f"{symbol}{rest}" in result.text

    _LINES = ["The quick brown fox jumps over the lazy dog", "and then it runs away into the deep dark forest",
              "where nobody will ever be able to find it again", "until the morning comes with a bright sun"]

    @pytest.mark.parametrize("letters_backwards", [False, True])
    def test_words_drawn_from_right_to_left_without_spaces_are_read_in_place(self, letters_backwards):
        """Words of a line drawn last to first with no space glyph: pdfminer took a short word and the word drawn after it,
        to its left, for one piece and joined them in drawing order ('comes awith bright'). The same for the letters of a
        word drawn last to first."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 11)
            for number, line in enumerate(self._LINES):
                x, placed = 72.0, []
                for word in line.split():
                    if letters_backwards:
                        placed.extend((x + pdf.stringWidth(word[:at], "Helvetica", 11), word[at]) for at in range(len(word)))
                    else:
                        placed.append((x, word))
                    x += pdf.stringWidth(word + " ", "Helvetica", 11)
                for left, text in reversed(placed):
                    pdf.drawString(left, 700 - 14 * number, text)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert result.text == "\n".join(self._LINES)

    def test_right_to_left_text_drawn_in_logical_order_is_not_reversed(self):
        """For right-to-left text drawn in logical order it is correct that the characters' x decreases. Re-placing them in x order would reverse
        the text."""
        result = convert(_hebrew_pdf(), "a.pdf")

        assert "שלום" in result.text

    @pytest.mark.parametrize(("state", "matrix", "expected"), [
        (b"/F1 -11 Tf", b"1 0 0 1 400 700 Tm", "Totalamountduetoday"),   # a negative font size: turned by 180° without a matrix
        (b"/F1 11 Tf -100 Tz", b"1 0 0 1 400 700 Tm", "Totalamountduetoday"),  # negative horizontal scaling: mirrored
        (b"/F1 11 Tf", b"-1 0 0 -1 400 700 Tm", "Total amount due today"),  # the same turn in the matrix: the page is turned over
        (b"/F1 -11 Tf", b"-1 0 0 -1 72 700 Tm", "Total amount due today"),  # both at once: ordinary text running rightwards
    ])
    def test_text_running_leftwards_without_a_turned_matrix_is_not_reversed(self, state, matrix, expected):
        """Text turned upside down by a negative font size, or mirrored by negative horizontal scaling, runs right to left
        on the page under an upright text matrix. With its words set apart by kerning instead of space glyphs it was taken
        for words drawn last to first and laid in x order: 'yadot eud tnuoma latoT'. Text turned twice (a negative size in
        a turned matrix) runs rightwards and keeps its word gaps."""
        from tests.test_pdf import _raw_pdf

        content = b"BT " + state + b" " + matrix + b" [(Total) -278 (amount) -278 (due) -278 (today)] TJ ET"
        data = _raw_pdf({1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                         3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 "
                            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >> >> >> >>",
                         4: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content)})

        result = convert(data, "a.pdf", ConvertOptions(page_markers=False))

        assert result.text == expected

    # A font whose '~' has no width, as a zero-width mark has in an embedded font.
    _NO_WIDTH_FONT = (b"<< /Type /Font /Subtype /TrueType /BaseFont /Custom /Encoding /WinAnsiEncoding /FirstChar 32 /LastChar 255"
                      b" /Widths [%s] /FontDescriptor << /Type /FontDescriptor /FontName /Custom /Flags 32 /Ascent 900"
                      b" /Descent -200 /FontBBox [0 -200 1000 900] >> >>"
                      % b" ".join(b"0" if code == 0x7E else b"556" for code in range(32, 256)))

    def _letters_drawn_backwards(self, mark: bytes, as_pdf: bool = False) -> str | bytes:
        """Text of a page (or the page itself) whose line 'Total amount due today' is drawn letter by letter, last to first,
        followed by `mark` (operators drawing one more glyph before the line)."""
        from reportlab.pdfbase.pdfmetrics import stringWidth

        from tests.test_pdf import _raw_pdf

        x, placed = 72.0, []
        for word in "Total amount due today".split():
            placed.extend((x + stringWidth(word[:at], "Helvetica", 11), word[at]) for at in range(len(word)))
            x += stringWidth(word + " ", "Helvetica", 11)
        content = b"BT /F1 11 Tf " + b" ".join(b"1 0 0 1 %.2f 700 Tm (%s) Tj" % (left, letter.encode()) for left, letter in reversed(placed))
        content += b" " + mark + b" ET"
        data = _raw_pdf({1: b"<< /Type /Catalog /Pages 2 0 R >>", 2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                         3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 "
                            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >> /F2 "
                            + self._NO_WIDTH_FONT + b" >> >> >>",
                         4: b"<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content)})
        return data if as_pdf else convert(data, "a.pdf", ConvertOptions(page_markers=False)).text

    @pytest.mark.parametrize(("mark", "expected"), [
        (b"1 0 0 1 66 700 Tm (\\177) Tj", "• Total amount due today"),  # the list bullet of reportlab: no width in pdfminer
        (b"/F2 11 Tf 1 0 0 1 66 700 Tm (~) Tj", "~ Total amount due today"),  # a glyph whose font gives it the width 0
    ])
    def test_a_glyph_without_advance_does_not_keep_its_line_in_drawing_order(self, mark, expected):
        """A glyph of no width moves the pen nowhere, so it tells no direction. It was taken for text running leftwards,
        and the line it stood on — ordinary text whose letters were drawn last to first — stayed in drawing order:
        'yadoteudtnuomalatoT•'."""
        assert self._letters_drawn_backwards(mark) == expected

    @pytest.mark.parametrize(("mark", "laid_in_x_order"), [(b"1 0 0 1 60 700 Tm (*) Tj", True), (b"0 1 -1 0 66 700 Tm (*) Tj", False)])
    def test_a_piece_holding_a_glyph_turned_by_a_quarter_is_left_in_drawing_order(self, mark, laid_in_x_order):
        """A glyph turned by 90° does not run along x: a piece holding one is not laid in x order, as it was not before
        the direction was told by the advance. pdfminer puts such a glyph on a line of its own on the pages tried, so the
        piece is put together here from the characters of the page."""
        from pdfminer.high_level import extract_pages
        from pdfminer.layout import LTChar, LTTextLineHorizontal

        from opendockit.extractors._pdf_pieces import _late_symbols_in_place

        def chars(node):
            return [node] if isinstance(node, LTChar) else [char for child in getattr(node, "_objs", []) for char in chars(child)]

        page = next(iter(extract_pages(BytesIO(self._letters_drawn_backwards(mark, as_pdf=True)))))
        drawn = sorted(chars(page), key=lambda char: -char.x0)  # last letter first, the mark at the end
        assert len(drawn) == 20
        piece = LTTextLineHorizontal(0.1)
        for char in drawn:
            piece.add(char)

        relaid = _late_symbols_in_place(piece, 0.1)

        assert (relaid is not None) == laid_in_x_order
        if relaid is not None:
            assert relaid.get_text().strip() == "* Total amount due today"


class TestEquationNumbers:
    """A centred equation and its equation number '(1)' at the right edge are lines beside each other, so an equation that had been read behind the
    paragraph below could not come back to its place, and the numbers were grouped separately and bunched at the end of the page."""

    def test_equations_and_their_numbers_stay_where_they_are_drawn(self):
        def draw(pdf, index):
            pdf.setFont(_FONT, 11)
            y = 760
            for text in ("본 절에서는 제안하는 손실 함수를 정의한다. 학습 데이터의 각 표본에 대하여 예측값과",
                         "정답 사이의 차이를 다음과 같이 계산한다."):
                pdf.drawString(60, y, text)
                y -= 16
            y -= 10
            pdf.drawString(250, y, "L = - Σ y log p")
            pdf.drawString(500, y, "(1)")
            y -= 26
            for text in ("여기서 y는 정답 분포, p는 모델의 예측 분포이다. 정규화 항을 더한 최종 목적 함수는", "다음과 같다."):
                pdf.drawString(60, y, text)
                y -= 16
            y -= 10
            pdf.drawString(240, y, "J = L + λ w²")
            pdf.drawString(500, y, "(2)")
            pdf.drawString(60, y - 26, "λ는 0.01로 설정하였다. 식 (2)를 최소화하도록 학습한다.")

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.index("L = - Σ y log p (1)") < text.index("여기서 y는") < text.index("J = L + λ w² (2)") < text.index("λ는 0.01")


class TestEquationNumbersBesideAColumn:
    """The number of an equation stands at the right edge of its column, close to the start of the next one. On the height of a
    line of that column it was taken for the number of a list item and written in front of the line ('(1) right line 4'), and
    the joined line, crossing the gap between the columns, hid the two columns."""

    _LEFT, _RIGHT, _WIDTH = 54, 315, 244  # a page of two columns 17pt apart, as a conference paper sets them

    def _page(self, number: str, numbered_line: int = 4, x: float | None = None) -> bytes:
        from reportlab.pdfbase.pdfmetrics import stringWidth

        def line(side: str, index: int) -> str:
            text = f"{side} line {index} of the running text"
            while stringWidth(f"{text} on", "Helvetica", 10) <= self._WIDTH:
                text += " on"
            return text

        def draw(pdf):
            pdf.setFont("Helvetica", 10)
            for index in range(12):
                y = 740 - 12 * index
                if index == numbered_line:
                    pdf.drawString(120, y, "a = b + c")
                    if x is None:
                        pdf.drawRightString(self._LEFT + self._WIDTH, y, number)
                else:
                    self._justified(pdf, self._LEFT, y, line("left", index))
                if index == numbered_line and x is not None:
                    pdf.drawString(x, y, number)
                    pdf.drawString(x + 20, y, "an item of a list")
                else:
                    self._justified(pdf, self._RIGHT, y, line("right", index))

        return _drawn_page(draw)

    def _justified(self, pdf, x: float, y: float, text: str, width: float = _WIDTH) -> None:
        from reportlab.pdfbase.pdfmetrics import stringWidth

        space = (width - stringWidth(text, "Helvetica", 10)) / text.count(" ")
        line = pdf.beginText(x, y)
        line.setFont("Helvetica", 10)
        line.setWordSpace(space)
        line.textOut(text)
        line.setWordSpace(0)
        pdf.drawText(line)

    def test_the_number_is_not_written_before_the_line_of_the_next_column(self):
        text = convert(self._page("(1)"), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "(1) right line 4" not in text
        assert "(1)" in text
        assert text.index("left line 11") < text.index("right line 0")

    def test_the_number_of_a_list_item_in_the_second_column_still_leads_its_item(self):
        text = convert(self._page("(1)", x=self._RIGHT), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "(1) an item of a list" in text

    def test_only_a_number_in_brackets_is_an_equation_number(self):
        """'1.' at the same place is the number of the item beside it, as it was."""
        text = convert(self._page("1."), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "1. right line 4" in text

    def _numbered_item(self, *above: str) -> str:
        """The text of a page with '(1)' and its item under lines that end where the number ends."""
        from reportlab.pdfbase.pdfmetrics import stringWidth

        def draw(pdf):
            pdf.setFont("Helvetica", 10)
            for index, text in enumerate(above):
                pdf.drawString(298 - stringWidth(text, "Helvetica", 10), 740 - 24 * index, text)
            pdf.drawRightString(298, 600, "(1)")
            pdf.drawString(315, 600, "an item of a list")

        return convert(_drawn_page(draw), "a.pdf", ConvertOptions(page_markers=False)).text

    def test_three_full_lines_make_the_edge_of_a_column(self):
        lines = [f"a line of text number {name} that ends at the edge" for name in ("one", "two", "three")]

        assert "(1) an item of a list" in self._numbered_item(*lines[:2])
        assert "(1) an item of a list" not in self._numbered_item(*lines)

    def test_short_pieces_that_end_there_are_not_the_lines_of_a_column(self):
        """The figures of a table or the labels of a form set flush right."""
        assert "(1) an item of a list" in self._numbered_item("Name:", "Street:", "Town:", "Country:", "Phone:")


class TestShortColumnsUnderOneHeading:
    """Last page of a two-column paper: the left column has a few lines of a paragraph carried over from the previous page and the right column
    only the '참고문헌' subheading and its list, which falls short of the column decision, so the subheading was wedged in after the first line of the
    left column."""

    _LEFT = ["평균 3.2%p 향상되었으며, 특히 긴 문맥에서 성능 저", "하가 적었다. 실험은 NVIDIA A100 GPU 8장에서",
             "수행하였고 학습률은 2e-5, 배치 크기는 32로 설정", "하였다."]
    _RIGHT = ['[1] A. Vaswani et al., "Attention is all you need," NeurIPS,', "2017.",
              '[2] 박철수, "한국어 형태소 분석기 비교," 정보과학회논문지,', "45(3), pp. 123-130, 2018."]

    def _pdf(self) -> bytes:
        def draw(pdf, index):
            pdf.setFont(_FONT, 9.5)
            for number, text in enumerate(self._LEFT):
                pdf.drawString(57, 780 - number * 14.25, text)
            pdf.setFont(_FONT, 11)
            pdf.drawString(309, 782, "참고문헌")
            pdf.setFont(_FONT, 8)
            for number, text in enumerate(self._RIGHT):
                pdf.drawString(309, 757 - number * 12, text)

        return _korean_pdf(draw)

    def test_heading_of_the_right_column_comes_after_the_left_column(self):
        text = convert(self._pdf(), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.index("하였다.") < text.index("참고문헌") < text.index("[1] A. Vaswani")
        assert "\n".join(self._LEFT) in text


class TestShortRightColumn:
    """Last page of a two-column article set ragged right: the left column runs down the page and the right column holds
    only the closing lines at its top, ending level with the end of the first left paragraph. The first line of the next
    left paragraph, short of the column width, was taken for text below both columns, so the rest of the left column came
    out after the right column."""

    _WIDTHS = [42, 44, 52, 46, 51, 49, 50, 30]  # characters per line: ragged right

    @classmethod
    def _line(cls, label: str, number: int) -> str:
        return (f"{label} line {number} " + "lorem ipsum dolor sit amet " * 3)[:cls._WIDTHS[number]]

    def _pdf(self, paragraphs: int, heading_before: int | None = None) -> bytes:
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        y = 780.0
        for paragraph in range(paragraphs):
            if paragraph == heading_before:
                pdf.setFont("Times-Bold", 13)
                pdf.drawString(56, y - 18, f"Heading{paragraph}")
                y -= 38
            pdf.setFont("Times-Roman", 10)
            for number in range(8):
                pdf.drawString(56, y, self._line(f"Left{paragraph}", number))
                y -= 12.5
            y -= 6
        for number in range(8):
            pdf.drawString(314, 780 - number * 12.5, self._line("Right", number))
        pdf.showPage()
        pdf.save()
        return buffer.getvalue()

    @pytest.mark.parametrize("paragraphs", [3, 5])
    def test_left_column_running_on_below_the_right_column_comes_before_it(self, paragraphs):
        text = convert(self._pdf(paragraphs), "a.pdf", ConvertOptions(page_markers=False)).text

        marks = [f"Left{paragraph} line {number}" for paragraph in range(paragraphs) for number in range(8)]
        marks += [f"Right line {number}" for number in range(8)]
        order = [text.index(mark) for mark in marks]
        assert order == sorted(order)

    @pytest.mark.parametrize("paragraphs", [4, 6])
    def test_left_column_running_on_past_a_subheading_comes_before_it(self, paragraphs):
        """A subheading two paragraphs down, with the usual space above it, ended the run of the left column after one
        paragraph, short of the right column's height: everything below the first paragraph came after the right column."""
        text = convert(self._pdf(paragraphs, heading_before=2), "a.pdf", ConvertOptions(page_markers=False)).text

        marks = [f"Left{paragraph} line {number}" for paragraph in range(2) for number in range(8)]
        marks += ["Heading2"] + [f"Left{paragraph} line {number}" for paragraph in range(2, paragraphs) for number in range(8)]
        marks += [f"Right line {number}" for number in range(8)]
        order = [text.index(mark) for mark in marks]
        assert order == sorted(order)


class TestSidebarBesideTheBody:
    """The left 30% sidebar of a résumé (name, contact details) has narrow lines and does not qualify for the two-column decision, and pdfminer
    read the sidebar after reading all of the body on the right, so the name came out at the end of the page."""

    _SIDE = [(20, "김민준"), (9.5, "백엔드 개발자"), (13, "연락처"), (9.5, "010-9876-5432"), (9.5, "minjun@example.com"),
             (13, "기술"), (9.5, "Python, Go, Kotlin"), (9.5, "PostgreSQL, Redis")]
    _MAIN = [(13, "경력"), (9.5, "(주)네오페이 — 시니어 백엔드 엔지니어 (2021.03 ~ 현재)"),
             (9.5, "결제 승인 시스템을 마이크로서비스로 전환하여 평균 응답 시간을 320ms에서 85ms로"),
             (9.5, "단축하였다. 일 거래 1,200만 건을 처리하는 정산 배치를 설계하고 운영하였다."), (13, "프로젝트"),
             (9.5, "실시간 이상거래 탐지 (2023)"), (9.5, "Kafka 스트림 기반 규칙 엔진을 구축하여 이상거래 탐지율을 18%p 높였다.")]

    # Top coordinates of the lines in the Chrome printout (from the top of the page). The body column starts a little above the sidebar
    _MAIN_TOPS = (59.8, 82.0, 97.8, 112.0, 127.8, 143.5, 157.8)
    _SIDE_TOPS = (67.0, 108.3, 130.3, 152.5, 168.3, 184.0, 206.0, 228.3)

    def _pdf(self, side) -> bytes:
        def draw(pdf, index):
            for (size, text), top in zip(self._MAIN, self._MAIN_TOPS, strict=True):
                pdf.setFont(_FONT, size)
                pdf.drawString(216, 842 - top - size * 0.85, text)
            for (size, text), top in zip(side, self._SIDE_TOPS, strict=True):
                pdf.setFont(_FONT, size)
                pdf.drawString(50, 842 - top - size * 0.85, text)

        return _korean_pdf(draw)

    def test_sidebar_with_the_name_is_read_before_the_body(self):
        text = convert(self._pdf(self._SIDE), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.index("김민준") < text.index("PostgreSQL, Redis") < text.index("경력") < text.index("이상거래 탐지율")

    def test_side_notes_without_the_page_title_stay_after_the_body(self):
        """When the sidebar does not hold the largest text on the page (margin notes), the order is the same as before."""
        notes = [(9.5, text) for _, text in self._SIDE]

        before = convert(self._pdf(notes), "a.pdf", ConvertOptions(page_markers=False)).text

        assert before.index("경력") < before.index("김민준")


# Sentence openers set as drop caps, by what the initial is: the first letter of the first word, or a word of its own
# (TestDropCaps.test_how_often_the_letters_alone_misjudge_a_sentence_opener).
_WORDS_BEGINNING_WITH_A = """
    After a long day|Although the weather|All the children|As the sun rose|At the end of|An old man|And then there|
    Among the many|About a year ago|Another way of|Any attempt to|Are we alone|Around the world|Again and again|Also known as|
    Always the first|Across the river|According to the|Above the town|Almost every day|Already the leaves|Along the coast|
    Alone in the house|Anyone who has|Anything can happen|Ancient maps show|Art has always|Air travel was|Age is only|
    Animals of every|Autumn came early|August was hot|April showers bring|America was changing|Americans love their|
    Alice was beginning|Arthur had never|Adam looked up|Anna opened the|Actually it was|Additionally the report|
    Admittedly the plan|Apparently no one|Afterwards they went|Amid the chaos|Against all odds|Ahead of the|Apart from the|
    Aside from that|Asked about the|Asking for help|Away from home|Able to walk|Advances in medicine|Agriculture remains the|
    Architecture is frozen|Attention to detail|Authors often say|Average incomes rose|Awareness of the|Access to water|
    Adults and children|Africa is a|Australia has long|Algorithms now decide|Apples were cheap|Armed with a|Army units moved|
    Aunt Mary came|Awards were given|Afternoon light fell|Ask anyone who|Anger is a|Angels we have|Answers to these|
    Anybody can learn|Applications are due|Areas of the|Artists have long|Aspects of this""".replace("\n    ", "").strip().split("|")
_A_AND_A_WORD = """
    A long time ago|A few years ago|A man walked into|A new study shows|A small village lay|A great deal of|A good friend once|
    A year ago I|A single candle|A century ago the|A young woman|A little girl|A woman stood|A boy and his|A day in the|
    A week before the|A month later|A decade of|A number of|A lot has changed|A couple of|A group of|A recent report|
    A growing number|A common mistake|A simple question|A typical day|A large crowd|A big part of|A strange thing|A dark cloud|
    A cold wind|A quiet morning|A light rain|A soft knock|A loud bang|A sudden noise|A sharp turn|A deep breath|A low hum|
    A high wall|A thin line|A thick fog|A tall man|A short walk|A hundred years|A thousand miles|A million people|
    A friend of mine|A letter arrived|A dog barked|A child is|A story is|A book can|A house stood|A river runs|A person who|
    A family of|A storm was|A fire broke|A door opened|A voice called|A bird sang|A train passed|A few miles|A good book|
    A team of|A survey of|A majority of|A key question|A second look|A third of|A quarter of|A half century|A brief history|
    A closer look|A funny thing|A wise man|A rich merchant|A poor farmer|A king once|A unique feature|A useful rule|
    A university town|A one in a|A round table|A cross word|A lone wolf|A part of me|A way out|A head of state|A while ago|
    A piece of|A rose is|A gain of ten|A bout of flu|A like mind|A live wire|A broad smile|A far cry|A field of|A foot of snow|
    A top official|A side effect|A sleep study|A wake was held|A go at it|A mid sized firm""".replace("\n    ", "").strip().split("|")
_WORDS_BEGINNING_WITH_I = """
    In the beginning|It was a|If you have|Is there a|Indeed it was|Imagine a world|Instead of going|Its walls were|
    Into the woods|Inside the house|India is a|Italy has long|Ireland was then|Iron was first|Ice covered the|Ideas are cheap|
    Images of the|Important as it|Increasingly the public|Initially the plan|Interestingly the same|Immediately after the|
    Ironically it was|Israel and its|Island life is|Innovation is the|Industry leaders say|Investors were nervous|
    Information is power|Illness kept him|Inflation has been|Interest rates rose|Insects are the|International trade has|
    Individuals who have|Improvements in the|Issues of this|Items on the|Isolated from the|Ignoring the advice|
    Illustrated by the|Impressed by the|Infants learn to|Injuries are common|Ink was made|Inspired by the|Intelligence is not|
    Introduced in the|Invented in the|Irrigation made the|Identity is a|Idle hands are""".replace("\n    ", "").strip().split("|")
_I_AND_A_WORD = """
    I was born in|I am writing to|I have always|I had a dream|I will never|I remember the day|I think that|I never thought|
    I know a|I would like|I could not|I should have|I can still|I do not|I did not|I love the|I want to|I met him|I first saw|
    I still recall|I always wanted|I often wonder|I once knew|I used to|I grew up|I got up|I came to|I went to|I saw the|
    I heard a|I felt the|I found myself|I believe that|I suppose it|I wonder if|I wish to|I hope you|I mean to|I must admit|
    I may be|I might have|I shall never|I said nothing|I told him|I took the|I made a|I like to|I need to|I see no|I feel that|
    I live in|I lived there|I work in|I write this|I wrote the|I read the|I learned to|I spent the|I decided to|I started to|
    I began to|I woke up|I walked home|I stood there|I sat down|I looked up|I turned to|I tried to|I thought of|I knew then|
    I asked him|I enjoy the|I owe a|I understand that|I expected to|I ate the|I opened the|I arrived late|I entered the|
    I also remember|I only wish|I too have|I just wanted|I recently read|I confess that|I doubt that|I guess it""".replace("\n    ", "").strip().split("|")
_WORDS_BEGINNING_WITH_O = """
    On the first|Of all the|One day a|Once upon a|Our story begins|Only a few|Over the years|Often the best|Other people say|
    Out of the|Old houses have|Open the door|Originally built as|October was cold|Obviously this is|Ordinary people do""".replace("\n    ", "").strip().split("|")
_O_AND_A_WORD = """
    O come all ye|O my soul|O for a muse""".replace("\n    ", "").strip().split("|")


class TestDropCaps:
    """A paragraph that opens with a drop cap: a large initial hanging beside its first lines. pdfminer put the initial in the
    first line with a space after it ('T he quick'), and its height kept the first line apart from the rest of the
    paragraph."""

    _LINES = ["he quick brown fox jumps over the", "lazy dog and keeps running far", "away from the hunters in the woods"]
    _NEXT = ["Next paragraph starts here and continues", "on another line for a while."]

    def _pdf(self, initial: str, lines: list[str], size: float | None = None, baseline: float | None = None, *, rows: int = 2,
             gap: float = 2, space: str | None = None, spaces: bool = True, leading: float = 13, last: bool = False) -> bytes:
        """A large `initial` and the 11pt `lines` beside it, `leading` apart, the first on the baseline 700. By default the
        initial is a drop cap over `rows` lines: it stands on the baseline of the last of them and its top is level with the
        capitals of the first. `space` writes a space glyph after the initial ('big') or before the text ('small');
        without `spaces` every word is placed by itself and the page has no space glyph at all. With `last` the initial is
        drawn after all the text, as LibreOffice writes it."""
        def draw(pdf, index):
            height = (0.718 * 11 + leading * (rows - 1)) / 0.718 if size is None else size

            def draw_initial():
                pdf.setFont("Helvetica", height)
                pdf.drawString(72, 700 - leading * (rows - 1) if baseline is None else baseline,
                               initial + (" " if space == "big" else ""))

            if not last:
                draw_initial()
            left = 72 + pdf.stringWidth(initial, "Helvetica", height) + gap
            pdf.setFont("Helvetica", 11)
            for number, text in enumerate([*lines, *self._NEXT]):
                x, y = (left, 700 - leading * number) if number < len(lines) else (72, 640 - 13 * (number - len(lines)))
                text = " " + text if space == "small" and number == 0 else text
                for word in [text] if spaces else text.split():
                    pdf.drawString(x, y, word)
                    x += pdf.stringWidth(word + " ", "Helvetica", 11)
            if last:
                draw_initial()

        return _korean_pdf(draw)

    @pytest.mark.parametrize("rows", [2, 3])
    def test_a_drop_cap_is_joined_to_its_word_and_paragraph(self, rows):
        text = convert(self._pdf("T", self._LINES, rows=rows), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == "\n".join(["The quick brown fox jumps over the", *self._LINES[1:]]) + "\n\n" + "\n".join(self._NEXT)

    @pytest.mark.parametrize("rows", [2, 3])
    def test_a_drop_cap_drawn_after_its_lines_is_joined_to_its_word(self, rows):
        """LibreOffice writes a drop cap after the text of its paragraph, so pdfminer kept the initial a line of its own: it
        came out as a paragraph of its own and the word lost its first letter ('T' / 'he quick brown'). The next paragraph
        stays apart."""
        text = convert(self._pdf("T", self._LINES, rows=rows, last=True), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == "\n".join(["The quick brown fox jumps over the", *self._LINES[1:]]) + "\n\n" + "\n".join(self._NEXT)

    def test_an_initial_drawn_after_its_lines_with_a_space_glyph_is_a_word(self):
        """The space glyph written after a one-letter word drawn last widens the initial's line over the text beside it; the
        initial still opens that line, as a word ('A round table')."""
        text = convert(self._pdf("A", self._TABLE, space="big", last=True), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.startswith("A round table was set for the\nguests who came from far away")

    def test_a_lone_capital_joined_beside_an_initial_is_not_joined_again(self, monkeypatch):
        """A lone capital taken as the line beside an initial is not looked at as an initial afterwards: joined again to the line
        beside it, the line it already held (the first initial with it) was dropped."""
        from opendockit.extractors import _pdf_chars

        monkeypatch.setattr(_pdf_chars, "_drop_cap", lambda chars, text: (text, 0.0, 0.0))  # every join is taken
        def line(text, x0, top, bottom):
            return ({"x0": x0, "x1": x0 + 8 * len(text), "top": top, "bottom": bottom, "text": text}, None, text, [])
        prepared = [line("I", 0, 0, 30), line("A", 12, 5, 15), line("rest of the first line", 22, 5, 15)]

        joined = _pdf_chars._joined_late_initials(prepared, lambda _: [])

        assert [text for _, _, text, _ in joined] == ["I A", "rest of the first line"]

    _OPTION = ["the second option, which costs less", "but takes two more weeks to deliver", "and has no warranty at all"]

    @pytest.mark.parametrize(("initial", "lines", "options"), [
        ("A", ["General terms of the agreement apply", "to every order placed by the buyer"], {}),  # a capital follows
        ("2", ["overview of the results we found", "in the survey of the last two years"], {}),  # a number
        ("Q", ["how do I reset my password?"], {"size": 28, "baseline": 700 + 0.718 * (11 - 28)}),  # beside one line only
        ("B", _OPTION, {"size": 40, "baseline": 678.3}),  # centred beside three lines: it stands on none of them
        ("B", _OPTION, {"size": 14, "baseline": 698}),  # a little larger, on the first line: not dropped
        ("B", _OPTION, {"size": 60, "baseline": 687}),  # on the second line, but rising far above the first
        ("B", _OPTION, {"gap": 24})])  # in the margin, away from the text
    def test_a_large_label_that_is_no_drop_cap_keeps_its_space(self, initial, lines, options):
        text = convert(self._pdf(initial, lines, **options), "a.pdf", ConvertOptions(page_markers=False)).text

        assert f"{initial} {lines[0]}" in text
        drawn_last = convert(self._pdf(initial, lines, **options, last=True), "a.pdf", ConvertOptions(page_markers=False)).text
        assert f"{initial}{lines[0]}" not in drawn_last and lines[0] in drawn_last

    _STEP = ["ress and hold the button until", "the light goes out and then", "let go of it and wait for", "the unit to start again"]

    @pytest.mark.parametrize(("options", "joined"), [
        ({"size": 19.8, "baseline": 689, "leading": 11}, False),  # 1.8 times the text, on the second line of text set solid
        ({"size": 22.6, "baseline": 689, "leading": 11}, True),  # the same place at 2.05 times
        ({"rows": 4, "leading": 13}, True),  # beside four lines: 5.9 times
        ({"rows": 4, "leading": 15}, False),  # beside four lines set wider apart: 6.7 times
    ])
    def test_a_letter_under_twice_or_over_six_times_the_text_is_no_drop_cap(self, options, joined):
        """A letter that stands on a line beside it like a drop cap, but is less than twice or more than six times the size
        of the text: an option or step letter ('D' + 'press and hold the button' was read 'Dpress and hold the button').
        Without a bound on the size, the baselines alone joined 21 of 2,000 such labels that had kept their space before."""
        text = convert(self._pdf("P", self._STEP, **options), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.startswith("Press and hold the button until\n" if joined else "P ress and hold the button until\n")

    def test_a_space_glyph_at_the_start_of_a_later_line_does_not_part_the_initial_from_its_word(self):
        """Only a space between the initial and the first line is the space after a one-letter word."""
        lines = [self._LINES[0], " " + self._LINES[1], self._LINES[2]]
        text = convert(self._pdf("T", lines), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.startswith("The quick brown fox jumps over the\nlazy dog")

    _TABLE = ["round table was set for the", "guests who came from far away", "to see the old king once more"]

    @pytest.mark.parametrize("space", ["big", "small"])
    def test_an_initial_followed_by_a_space_glyph_is_a_word(self, space):
        """'A' + ' round table': the space of a one-letter word is in the content stream, after the large letter or before
        the small text. The letters alone read 'Around'."""
        text = convert(self._pdf("A", self._TABLE, space=space), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == "\n".join(["A round table was set for the", *self._TABLE[1:]]) + "\n\n" + "\n".join(self._NEXT)

    @pytest.mark.parametrize(("initial", "first"), [("A", "long time ago in a small village"), ("I", "was born in the year 1632"),
                                                    ("I", "am the youngest of three"), ("A", "unique feature of the town")])
    def test_an_initial_that_is_a_word_keeps_its_space(self, initial, first):
        """Joined like any drop cap they were 'Along time ago' and 'Iwas born'. The page has no space glyph to tell: the
        letters decide. The first line still belongs to its paragraph."""
        lines = [first, *self._LINES[1:]]
        text = convert(self._pdf(initial, lines, spaces=False), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == "\n".join([f"{initial} {first}", *lines[1:]]) + "\n\n" + "\n".join(self._NEXT)

    @pytest.mark.parametrize(("initial", "first"), [
        ("A", "fter the rain had stopped"), ("A", "s the sun rose over"), ("I", "n the beginning there was"), ("I", "t was a dark"),
        ("A", "unt Mary came to stay"),  # 'A' is not written before a vowel
        ("A", "bout a year ago we"), ("I", "magine a world without"),  # the rest of a common word, although it could be a word
        ("O", "nce upon a time"), ("O", "ur story begins in")])
    def test_an_initial_of_a_word_beginning_with_a_or_i_is_joined(self, initial, first):
        text = convert(self._pdf(initial, [first, *self._LINES[1:]], spaces=False), "a.pdf", ConvertOptions(page_markers=False)).text

        assert text.startswith(f"{initial}{first}\n")

    def test_how_often_the_letters_alone_misjudge_a_sentence_opener(self):
        """The figures recorded for the rule that decides without a space glyph on the page (`_initial_is_a_word`)."""
        openers = {"A": (_WORDS_BEGINNING_WITH_A, _A_AND_A_WORD), "I": (_WORDS_BEGINNING_WITH_I, _I_AND_A_WORD),
                   "O": (_WORDS_BEGINNING_WITH_O, _O_AND_A_WORD)}
        split = {letter: [opener for opener in joined if _initial_is_a_word(letter, opener[1:])] for letter, (joined, _) in openers.items()}
        glued = {letter: [opener for opener in words if not _initial_is_a_word(letter, opener[2:])] for letter, (_, words) in openers.items()}

        assert sum(len(joined) + len(words) for joined, words in openers.values()) == 346
        assert [opener.split()[0] for opener in split["A"]] == ["Along", "Alone", "Alice", "Adam", "Ahead", "Apart", "Aside", "Asking",
                                                                "Away", "Agriculture", "Awareness", "Awards", "Aspects"]
        assert glued["A"] == ["A round table", "A cross word", "A gain of ten", "A bout of flu", "A mid sized firm"]
        assert [opener.split()[0] for opener in split["I"]] == ["Italy", "Ireland", "Isolated"]
        assert glued["I"] == [] and split["O"] == [] and glued["O"] == _O_AND_A_WORD

    @pytest.mark.parametrize("bad", [float("nan"), -float("inf")])
    def test_characters_without_a_finite_position_are_no_line_beside_an_initial(self, bad):
        """A character at a position that is not a number stands nowhere: it is neither the initial nor the first line, and
        the drop cap beside real lines is still read."""
        initial = {"text": "T", "size": 29.1, "x0": 72.0, "x1": 90.0, "top": 131.0, "bottom": 160.1}
        beside = [{"text": text, "size": 11.0, "x0": 92.0 + 6 * index, "x1": 98.0 + 6 * index, "top": 133.0 + 13 * row, "bottom": 144.0 + 13 * row}
                  for row in range(2) for index, text in enumerate("he quick")]
        nowhere = {"text": "x", "size": 11.0, "x0": bad, "x1": bad, "top": bad, "bottom": bad}

        assert _drop_cap([nowhere, initial, *beside], "T he quick") == ("The quick", 133.0, 144.0)


def _helvetica_story(paragraphs: list[str]) -> bytes:
    """A reportlab platypus document of `paragraphs` in 11pt Helvetica (inline markup such as `<sub>` allowed)."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    style = ParagraphStyle("body", fontName="Helvetica", fontSize=11, leading=14)
    buffer = BytesIO()
    SimpleDocTemplate(buffer).build([Paragraph(text, style) for text in paragraphs])
    return buffer.getvalue()


def _drawn_page(draw) -> bytes:
    """A page of Letter size on which `draw(canvas)` drew."""
    from reportlab.pdfgen.canvas import Canvas

    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(612, 792))
    draw(pdf)
    pdf.save()
    return buffer.getvalue()


def _drawn_line(runs: list[tuple[str, float, float]]) -> bytes:
    """A page with one line drawn run by run in Helvetica: (text, size, how far its baseline is lowered in pt), each run
    starting where the previous one ends (an empty text leaves `size` pt blank), between a line above and a line below."""
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas

    buffer = BytesIO()
    pdf = canvas.Canvas(buffer)
    pdf.setFont("Helvetica", 11)
    pdf.drawString(72, 714, "The line above the formula is ordinary text.")
    x = 72.0
    for text, size, drop in runs:
        if not text:
            x += size
            continue
        pdf.setFont("Helvetica", size)
        pdf.drawString(x, 700 - drop, text)
        x += stringWidth(text, "Helvetica", size)
    pdf.setFont("Helvetica", 11)
    pdf.drawString(72, 686, "The line below the formula is ordinary text.")
    pdf.showPage()
    pdf.save()
    return buffer.getvalue()


class TestSubscriptsOnALineOfTheirOwn:
    """pdfminer keeps two characters on one line only when their boxes overlap by half the smaller height, so a subscript
    lowered by about 0.42 em or more (reportlab's `<sub>`) became a line of its own: the sentence was split in three around
    it and the subscript was put out of order ('Water is H', 'O in chemistry.', '2')."""

    def test_subscript_set_into_its_line_is_read_in_place(self):
        data = _helvetica_story(["First paragraph line is here.", "Water is H<sub>2</sub>O in chemistry.", "Third line."])

        text = convert(data, "a.pdf", ConvertOptions(page_markers=False)).text

        assert text == "First paragraph line is here.\nWater is H_2O in chemistry.\nThird line."

    def test_subscripts_followed_by_a_space_are_read_in_place(self):
        data = _helvetica_story(["Carbon dioxide CO<sub>2</sub> and methane CH<sub>4</sub> are gases.",
                                 "Index x<sub>i</sub> runs from one to n."])

        text = convert(data, "a.pdf", ConvertOptions(page_markers=False)).text

        assert "Carbon dioxide CO_2 and methane CH_4 are gases." in text
        assert "Index x_i runs from one to n." in text

    def test_subscript_under_a_superscript_is_left_alone(self):
        """A subscript with a superscript stacked over it is a formula's: joining the subscript alone would split the
        formula's pieces up differently."""
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer)
        pdf.setFont("Helvetica", 11)
        pdf.drawString(72, 700, "Sum of x")
        x = 72 + stringWidth("Sum of x", "Helvetica", 11)
        pdf.setFont("Helvetica", 8)
        pdf.drawString(x, 695, "j")
        pdf.drawString(x, 709, "j")  # the superscript as wide as the subscript, so the next piece touches both
        pdf.setFont("Helvetica", 11)
        pdf.drawString(x + stringWidth("j", "Helvetica", 8), 700, " over all rows.")
        pdf.showPage()
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "x_j" not in text
        assert "Sum of x over all rows." in text  # as before subscripts were joined

    def test_short_lower_piece_fitting_the_gap_is_a_subscript(self):
        text = convert(_drawn_line([("Total", 11, 0), ("note", 8, 5), ("100", 11, 0)]), "a.pdf",
                       ConvertOptions(page_markers=False)).text

        assert "\nTotal_{note}100\n" in text

    @pytest.mark.parametrize(("runs", "kept"), [
        ([("Total", 11, 0), ("note", 8, 5), ("", 6, 0), ("100", 11, 0)], "note"),  # a blank after the small text: not one gap
        ([("Total", 11, 0), ("note", 8, 9), ("100", 11, 0)], "note"),         # lowered almost a line: the line below
        ([("Total", 11, 0), ("note", 9.5, 5.5), ("100", 11, 0)], "note"),     # nearly as large as the line: not a script
        ([("Total", 11, 0), ("ab-cd", 8, 5), ("100", 11, 0)], "ab-cd"),       # not a short word: not a script
    ])
    def test_lower_piece_that_does_not_fit_the_gap_is_not_joined(self, runs, kept):
        """Each run differs from the subscript of `test_short_lower_piece_fitting_the_gap_is_a_subscript` in one way."""
        text = convert(_drawn_line(runs), "a.pdf", ConvertOptions(page_markers=False)).text

        assert f"_{kept}" not in text and f"_{{{kept}}}" not in text
        assert kept in text


def _plain_below_both_columns(lines, left_end, right_start, blocks):
    """`_below_both_columns` as it was written before, going through all the lines above every candidate."""
    import statistics

    from opendockit.extractors._pdf_model import _TABLE_ROW_TOLERANCE
    from opendockit.extractors._pdf_reading_order import _COLUMN_CONTINUE_RATIO, _WRAP_LINE_GAP_RATIO

    def fills_column_below(line, lower):
        if len(lower) < 2 or lower[0].x1 <= left_end - lower[0].height:
            return False
        wrap_gap = lower[1].top - lower[0].bottom
        if abs(lower[1].x0 - lower[0].x0) > _TABLE_ROW_TOLERANCE or not 0 <= wrap_gap <= lower[0].height * _WRAP_LINE_GAP_RATIO:
            return False
        return not any(line.top < other.top < lower[0].top and other.x1 > left_end for other in lines)

    def run_from(lefts, index):
        end, wraps = index, False
        while end + 1 < len(lefts):
            upper, lower = lefts[end], lefts[end + 1]
            if not (abs(lower.x0 - upper.x0) <= _TABLE_ROW_TOLERANCE
                    and 0 <= lower.top - upper.bottom <= upper.height * _WRAP_LINE_GAP_RATIO):
                break
            wraps = wraps or upper.x1 > left_end - upper.height
            end += 1
        return end, wraps

    def flows_past(lefts, index, height):
        end, _ = run_from(lefts, index)
        wraps = end > index + 1 and run_from(lefts, index + 1)[1]
        reach = end
        while reach + 1 < len(lefts):  # on past a subheading to a run at the same left edge that wraps again
            upper, lower = lefts[reach], lefts[reach + 1]
            following, wraps_again = run_from(lefts, reach + 1)
            if not (abs(lower.x0 - upper.x0) <= _TABLE_ROW_TOLERANCE and wraps_again
                    and 0 <= lower.top - upper.bottom <= max(upper.height, lower.height) * _COLUMN_CONTINUE_RATIO):
                break
            reach = following
        top, last = lefts[index].top, lefts[reach]
        return (end > index + 1 and wraps and last.bottom - top > height
                and not any(top < other.top < last.top and other.x1 > left_end for other in lines))

    rights = [line for line in lines if line.x0 >= left_end]
    if not rights:
        return float("inf")
    right_bottom = max(line.bottom for line in rights)
    right_height = right_bottom - min(line.top for line in rights)
    lefts = sorted((line for line in lines if line.x1 <= right_start), key=lambda line: line.top)
    for index, line in enumerate(lefts):
        above = lefts[:index]
        if not above or line.top < right_bottom - 1 or line.x1 > left_end - line.height:
            continue
        gaps = [lower.top - upper.bottom for upper, lower in zip(above, above[1:], strict=False) if lower.top > upper.bottom]
        gap = line.top - max(other.bottom for other in above)
        left_bottom = max([other.bottom for other in above]
                          + [bottom for x1, bottom in blocks if x1 <= right_start and bottom <= line.top])
        if (line.x0 <= min(other.x0 for other in above) + _TABLE_ROW_TOLERANCE
                and gap >= max(line.height * 0.5, statistics.median(gaps) * 2 if gaps else 0.0)
                and right_bottom >= left_bottom - line.height and not fills_column_below(line, lefts[index + 1:])
                and not flows_past(lefts, index, right_height)):
            return line.top
    return float("inf")


class TestManyLinesBesideColumns:
    """Two reading-order steps went through the page's lines again for every line: `_below_both_columns` the lines above
    each candidate, and `_alternating_window` all the lines of a page alternating between two sides at every turn-back.
    20,000 such lines on one page (56 KB) took 20 seconds there, of 21 for the page; 8,000 left lines of two widths under a
    right-column line took 1.2 seconds below both columns."""

    @staticmethod
    def _alternating(count: int):
        from opendockit.extractors._pdf_model import _Line

        lines = []
        for index in range(count):
            bottom = 20 + index * 0.6
            lines.append(_Line(top=bottom - 0.5, bottom=bottom, x0=50, x1=200, text="a", size=0.5) if index % 2 == 0
                         else _Line(top=bottom - 10, bottom=bottom, x0=300, x1=500, text="b", size=10))
        return lines

    def test_below_both_columns_matches_the_plain_computation(self):
        import math
        import random

        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_reading_order import _below_both_columns

        rng = random.Random(5)
        found = 0
        for _ in range(20_000):
            lines, top = [], rng.uniform(0, 20)
            for _ in range(rng.randint(0, 14)):
                top += rng.choice([12.0, 12.0, 14.0, 20.0, 30.0, 6.0, rng.uniform(-5, 40)])
                height = rng.choice([10.0, 10.0, 8.0, rng.uniform(4, 14)])
                kind = rng.random()
                if kind < 0.55:
                    x0 = rng.choice([50.0, 50.0, 51.0, 56.0, rng.uniform(40, 120)])
                    x1 = rng.choice([250.0, 248.0, 200.0, 230.0, rng.uniform(x0, 300)])
                elif kind < 0.85:
                    x0, x1 = rng.choice([320.0, 330.0, rng.uniform(250, 400)]), rng.choice([500.0, 520.0, rng.uniform(400, 560)])
                else:
                    x0, x1 = rng.uniform(40, 200), rng.uniform(260, 560)
                start = top if rng.random() > 0.15 else rng.uniform(0, top + 20)
                line = _Line(top=start, bottom=start + height, x0=x0, x1=x1, text="t", size=height)
                if rng.random() < 0.02:
                    setattr(line, rng.choice(["top", "bottom", "x0", "x1"]), rng.choice([math.nan, math.inf, -math.inf]))
                lines.append(line)
            blocks = [(rng.choice([200.0, 260.0, 400.0]), rng.uniform(0, top + 30)) for _ in range(rng.choice([0, 0, 1, 2]))]
            if blocks and rng.random() < 0.02:
                blocks[0] = (blocks[0][0], math.nan)
            left_end, right_start = rng.choice([(250.0, 320.0), (255.0, 300.0), (260.0, 330.0)])

            expected = _plain_below_both_columns(lines, left_end, right_start, blocks)
            got = _below_both_columns(lines, left_end, right_start, blocks)

            assert got == expected or (math.isnan(got) and math.isnan(expected))
            found += math.isfinite(got)
        assert found > 1_000

    @pytest.mark.timing
    def test_below_both_columns_is_found_in_linear_time(self):
        import time

        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_reading_order import _below_both_columns
        from tests.timing import allowed

        lines = [_Line(top=0, bottom=10, x0=320, x1=500, text="r", size=10)]
        lines += [_Line(top=20 + index * 12, bottom=30 + index * 12, x0=50, x1=250 if index % 2 else 200, text="l", size=10)
                  for index in range(8_000)]

        started = time.perf_counter()
        below = _below_both_columns(lines, 250, 320, [])

        assert time.perf_counter() - started < allowed(0.4)  # 1.2 seconds before
        assert below == float("inf")

    def test_alternating_lines_are_still_put_in_order(self):
        from opendockit.extractors._pdf_model import _Line, _Page
        from opendockit.extractors._pdf_reading_order import _read_alternating_sides_in_turn

        lefts = [_Line(top=top, bottom=top + 10, x0=72, x1=250, text=f"L{top}", size=10) for top in (100, 140, 180)]
        rights = [_Line(top=top, bottom=top + 10, x0=x0, x1=523, text=f"R{top}", size=10)
                  for top, x0 in ((120, 300), (160, 350), (200, 400))]
        page = _Page(number=1, width=595, height=842, lines=[*lefts, *rights], tables=[], has_images=False,
                     view=(0, 0, 595, 842))

        _read_alternating_sides_in_turn(page)

        assert [line.top for line in page.lines] == [100, 120, 140, 160, 180, 200]

    def test_turn_backs_after_the_work_of_the_page_stay_as_read(self, monkeypatch):
        from opendockit.extractors import _pdf_reading_order
        from opendockit.extractors._pdf_model import _Line, _Page

        monkeypatch.setattr(_pdf_reading_order, "_ALTERNATING_WORK", 5)  # the window holds all six lines
        lefts = [_Line(top=top, bottom=top + 10, x0=72, x1=250, text=f"L{top}", size=10) for top in (100, 140, 180)]
        rights = [_Line(top=top, bottom=top + 10, x0=x0, x1=523, text=f"R{top}", size=10)
                  for top, x0 in ((120, 300), (160, 350), (200, 400))]
        page = _Page(number=1, width=595, height=842, lines=[*lefts, *rights], tables=[], has_images=False,
                     view=(0, 0, 595, 842))

        _pdf_reading_order._read_alternating_sides_in_turn(page)

        assert [line.top for line in page.lines] == [100, 140, 180, 120, 160, 200]

    @pytest.mark.timing
    def test_a_page_of_lines_alternating_between_two_sides_is_read_in_bounded_time(self):
        import time

        from opendockit.extractors._pdf_model import _Page
        from opendockit.extractors._pdf_reading_order import _read_alternating_sides_in_turn
        from tests.timing import allowed

        lines = self._alternating(20_000)
        page = _Page(number=1, width=600, height=14_000, lines=list(lines), tables=[], has_images=False,
                     view=(0, 0, 600, 14_000))

        started = time.perf_counter()
        _read_alternating_sides_in_turn(page)

        assert time.perf_counter() - started < allowed(2)  # 20 seconds before
        assert page.lines == lines


class TestManyLinesLiftedInPlace:
    """Lifting a line read after the lines below it (`_read_lone_lines_in_place`) checked, for every line it tried to move,
    every line of the page against every other (`_one_flow`, `_interleaved`): cubic in the lines of a page, and outside the
    page time budget. 240 pairs of a left line and a right line set slightly higher (pdfminer reads them left, right, left, …)
    took 7 seconds a page, 22 seconds for an 11KB file of three such pages."""

    @staticmethod
    def _pairs(count: int):
        from opendockit.extractors._pdf_model import _Line, _Page

        lines = []
        for index in range(count):
            top = 60 + index * 40
            lines.append(_Line(top=top, bottom=top + 5, x0=40, x1=70, text=f"left{index}", size=5))
            lines.append(_Line(top=top - 5.5, bottom=top - 0.5, x0=80, x1=112, text=f"right{index}", size=5))
        return _Page(number=1, width=595, height=count * 40 + 100, lines=lines, tables=[], has_images=False,
                     view=(0, 0, 595, count * 40 + 100))

    def test_the_checks_answer_as_comparing_every_pair(self):
        import math
        import random

        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_reading_order import _any_overlap, _interleaved, _interleaved_at, _is_beside

        rng = random.Random(11)
        found = [0, 0]
        for _ in range(3_000):
            def value(low, high):
                if rng.random() < 0.01:
                    return rng.choice([math.nan, math.inf, -math.inf])
                return rng.choice([float(rng.randrange(int(low), int(high), 5)), rng.uniform(low, high)])

            spans = [(start, start + rng.choice([0.0, 2.0, 5.0, 30.0])) for start in (value(0, 100) for _ in range(rng.randint(0, 8)))]
            others = [(start, start + rng.choice([0.0, 2.0, 5.0, 30.0])) for start in (value(0, 100) for _ in range(rng.randint(0, 8)))]
            expected = any(low < other_high and other_low < high for low, high in spans for other_low, other_high in others)
            assert _any_overlap(spans, others) == expected
            found[0] += expected

            def line():
                top, x0 = value(0, 120), value(0, 300)
                return _Line(top=top, bottom=top + rng.choice([5.0, 10.0, 12.0]), x0=x0, x1=x0 + rng.choice([20.0, 80.0, 150.0]),
                             text="t", size=10)

            lines, others = [line() for _ in range(rng.randint(0, 8))], [line() for _ in range(rng.randint(0, 12))]
            expected = any(_interleaved_at(line, [other for other in others if _is_beside(other, line)]) for line in lines)
            assert _interleaved(lines, others) == expected
            found[1] += expected
        assert min(found) > 40

    @pytest.mark.timing
    def test_lifting_lines_grows_less_than_cubically_with_the_lines_of_a_page(self):
        from opendockit.extractors._pdf_reading_order import _read_lone_lines_in_place
        from tests.timing import Fastest

        def run(count: int) -> float:
            timer = Fastest()
            for _ in timer:
                page = self._pairs(count)
                with timer:
                    _read_lone_lines_in_place(page)
            return timer.seconds

        small, large = run(60), run(240)  # 120 and 480 lines: 16 times the work when quadratic, 64 when cubic

        assert large < small * 40  # 0.11 s and 7 s before; 0.01 s and 0.23 s now


class TestRightColumnReadFirst:
    """A two-column page that pdfminer read right column first is reordered even when a line of a column is drawn in pieces
    side by side (a justified reference line split at a wide space). One such row is no table in the column, and the
    pieces of one line are no row read across the gutter."""

    @staticmethod
    def _draw(pieces: int):
        from tests.test_pdf import TestWidelySpacedColumns

        def draw(pdf, index):
            TestWidelySpacedColumns._paragraph_columns(pdf)
            words = ["왼쪽 단 끝", "조각 둘", "조각 셋", "조각 넷"][:pieces]
            for number, word in enumerate(words):
                pdf.drawString(57 + number * (150 if pieces == 2 else 58), 520, word)

        return draw

    @pytest.mark.parametrize("pieces", [2, 4])
    def test_a_line_in_pieces_does_not_keep_the_columns_as_read(self, monkeypatch, pieces):
        from tests.test_pdf import TestWidelySpacedColumns, _korean_pdf

        TestWidelySpacedColumns._read_in_order(monkeypatch, lambda line: (line.x0 < 300, line.top, line.x0))  # right column first

        text = convert(_korean_pdf(self._draw(pieces)), "a.pdf").text

        marks = ["왼쪽 단 1번 문단 1번째", "왼쪽 단 3번 문단 5번째", "오른쪽 단 1번 문단 1번째", "오른쪽 단 3번 문단 5번째"]
        order = [text.index(mark) for mark in marks]
        assert order == sorted(order)


class TestColumnsOfRunningTextWithPiecesInThem:
    """Lines side by side in a column kept a page that was read column by turns as it was read: they may be the cells of a
    table. In two columns of running text they are the pieces of a formula or the marks of a chart, and the columns are read
    in turn. A page that is not proven to be two columns of running text stays as read."""

    _WORDS = "the order of the lines in a column is the one in which they were set and no line of it is a cell".split()

    def _text(self, monkeypatch, draw, key) -> str:
        from tests.test_pdf import TestWidelySpacedColumns

        TestWidelySpacedColumns._read_in_order(monkeypatch, key)
        return convert(_drawn_page(draw), "a.pdf", ConvertOptions(page_markers=False)).text

    def _column(self, pdf, name: str, x: float, width: float, rows, top: float = 740) -> None:
        """Lines of `width` (justified) at 10pt, 12pt apart, named '<name> <row>', each with words of its own."""
        from reportlab.pdfbase.pdfmetrics import stringWidth

        for row in rows:
            text, number = f"{name} {row:02d}", row * 5 + len(name)
            while stringWidth(f"{text} {self._WORDS[number % len(self._WORDS)]}", "Helvetica", 10) <= width:
                text += f" {self._WORDS[number % len(self._WORDS)]}"
                number += 1
            TestEquationNumbersBesideAColumn._justified(self, pdf, x, top - 12 * row, text, width)

    @staticmethod
    def _pieces(pdf, x: float, rows, top: float = 740) -> None:
        """Three short pieces side by side on each of `rows`, as the parts of a formula or the cells of a small table."""
        for row in rows:
            for number, piece in enumerate(("k = 1", "x + y", "n")):
                pdf.drawString(x + 70 * number, top - 12 * row, f"{piece} {row}")

    @staticmethod
    def _left_column_in_two(line) -> tuple:
        """The order of the layout analysis that mixes the columns: the top of the left one, the right one, the rest of the left."""
        return (line.x0 < 300 and line.top > 300, line.x0 >= 300, line.top, line.x0)

    @staticmethod
    def _in_order(text: str, *marks: str) -> bool:
        places = [text.index(mark) for mark in marks]
        return places == sorted(places)

    def test_columns_with_the_pieces_of_formulas_are_read_in_turn(self, monkeypatch):
        def draw(pdf):
            self._column(pdf, "left", 54, 244, [*range(12), *range(16, 40)])
            self._pieces(pdf, 80, (13, 14))
            self._column(pdf, "right", 315, 244, range(40))

        text = self._text(monkeypatch, draw, self._left_column_in_two)

        assert self._in_order(text, "left 00", "left 11", "k = 1 13", "left 16", "left 39", "right 00", "right 39")

    @pytest.mark.parametrize("few", ["left", "right", "both"])
    def test_a_column_of_few_lines_is_no_running_text(self, monkeypatch, few):
        """A form has its fields beside each other and few lines that run on: it stays where the layout analysis read it."""
        rows = {side: range(10 if few in (side, "both") else 30) for side in ("left", "right")}

        def draw(pdf):
            self._column(pdf, "left", 54, 244, rows["left"])
            self._column(pdf, "right", 315, 244, rows["right"])
            self._pieces(pdf, 80, (len(rows["left"]) + 1, len(rows["left"]) + 2))

        text = self._text(monkeypatch, draw, lambda line: (line.x0 < 300 and line.top > 100, line.x0 >= 300, line.top, line.x0))

        assert self._in_order(text, "left 04", "right 00", f"right {rows['right'][-1]:02d}", "left 05")

    def test_lines_set_apart_from_each_other_are_no_running_text(self, monkeypatch):
        """The days of a calendar, each a line as wide as its column, a blank line between them."""
        def draw(pdf):
            self._column(pdf, "left", 54, 244, range(0, 40, 3))
            self._pieces(pdf, 80, (13, 22))
            self._column(pdf, "right", 315, 244, range(0, 40, 3))

        text = self._text(monkeypatch, draw, self._left_column_in_two)

        assert self._in_order(text, "left 00", "right 00", "right 39", "left 39")

    @pytest.mark.parametrize("columns", [
        (("one", 36, 155), ("two", 206, 155), ("three", 410, 155)),   # two columns on the left of the gap
        (("one", 36, 155), ("two", 240, 155), ("three", 410, 155)),   # and two on the right of it
        (("one", 36, 170), ("two", 221, 170), ("three", 406, 170)),   # the middle one at the centre of the page
    ])
    def test_three_columns_are_not_read_as_two(self, monkeypatch, columns):
        """Two articles of three columns under each other, the last column of the upper one a little longer: it is read before
        the lower article begins, and not after the first column of it."""
        def draw(pdf):
            for number, (name, x, width) in enumerate(columns):
                above = range(18 if name == "three" else 14)
                self._column(pdf, name, x, width, [*above, *range(len(above) + 2, 44 if name == "two" else 40)], top=740 - 3 * number)
            self._pieces(pdf, 40, (46, 47))

        def key(line):
            number = sum(line.x0 >= x - 5 for _, x, _ in columns[1:])
            return (line.top > 52 + 12 * (18.5 if number == 2 else 14.5), number, line.top, line.x0)

        text = self._text(monkeypatch, draw, key)

        assert self._in_order(text, "one 00", "one 13", "two 00", "two 13", "three 00", "three 17", "one 16", "one 39", "two 16",
                              "two 39", "three 20", "three 39")

    def test_a_middle_column_under_titles_that_reach_over_it_is_seen(self, monkeypatch):
        """A title over the first two columns and one over the last two leave a gap of a few points between them at the middle of the
        page, and the middle column is on neither side of it."""
        columns = (("one", 36, 170), ("two", 221, 170), ("three", 406, 170))

        def draw(pdf):
            self._column(pdf, "title", 36, 262, [-2])
            self._column(pdf, "box", 303, 273, [-4])
            for number, (name, x, width) in enumerate(columns):
                above = range(18 if name == "three" else 14)
                self._column(pdf, name, x, width, [*above, *range(len(above) + 2, 40)], top=700 - 3 * number)
            self._pieces(pdf, 40, (41, 42), top=700)

        def key(line):
            number = sum(line.x0 >= x - 5 for _, x, _ in columns[1:])
            return (line.top > 80, line.top > 92 + 12 * (18.5 if number == 2 else 14.5), number, line.top, line.x0)

        text = self._text(monkeypatch, draw, key)

        assert self._in_order(text, "one 00", "one 13", "two 00", "two 13", "three 00", "three 17", "one 16", "one 39", "two 16")

    def _clauses(self, monkeypatch, clauses: int, short: int | None = None, lower: float = 0) -> str:
        """A contract in two languages: each clause of four lines beside its translation, read clause by clause; clause `short`
        is a single line, and the translations stand `lower` points lower."""
        def lines(clause):
            return range(clause * 5, clause * 5 + (1 if clause == short else 4))

        def draw(pdf):
            for name, x, top in (("left", 54, 740), ("right", 315, 740 - lower)):
                self._column(pdf, name, x, 244, [row for clause in range(clauses) for row in lines(clause)], top=top)
            self._pieces(pdf, 80, (clauses * 5 + 1, clauses * 5 + 2))

        return self._text(monkeypatch, draw, lambda line: ((line.top - 42) // 60, line.x0 >= 300, line.top, line.x0))

    def test_clauses_in_two_languages_stay_side_by_side(self, monkeypatch):
        assert self._in_order(self._clauses(monkeypatch, 6), "left 00", "right 00", "left 05", "right 05", "left 25", "right 25")

    @pytest.mark.parametrize(("clauses", "short", "lower"), [(4, None, 0), (6, 2, 0), (6, None, 7)])
    def test_paragraphs_that_start_level_by_chance_do_not_belong_together(self, monkeypatch, clauses, short, lower):
        text = self._clauses(monkeypatch, clauses, short, lower)

        assert self._in_order(text, "left 00", "left 05", "right 00", "right 05")

    @staticmethod
    def _lines(x: float, rows: int = 20, *, width: float = 244, pitch: float = 12, text: str = "running text", indented: int | None = None):
        from opendockit.extractors._pdf_model import _Line

        return [_Line(top=pitch * row, bottom=pitch * row + 10, x0=x + 10 * (row == indented), x1=x + width, text=text, size=10)
                for row in range(rows)]

    @pytest.mark.parametrize(("left", "right", "running"), [
        ({}, {}, True),
        ({"rows": 10}, {}, False),
        ({"rows": 11}, {"rows": 11, "indented": 5}, True),     # the first line of a paragraph
        ({}, {"pitch": 19}, True),
        ({}, {"pitch": 24}, False),                            # a blank line after every line
        ({}, {"x": 340}, True),                                # 42pt apart on a page of 612pt
        ({}, {"x": 380}, False),
        ({"text": "\u05d8\u05e7\u05e1\u05d8"}, {"text": "\u05d8\u05e7\u05e1\u05d8"}, False),   # Hebrew is not read from the left
    ])
    def test_what_running_text_is(self, left, right, running):
        from opendockit.extractors._pdf_reading_order import _are_running_text

        assert _are_running_text(self._lines(**{"x": 54, **left}), self._lines(**{"x": 315, **right}), 612) is running

    @pytest.mark.parametrize(("rows", "width", "two"), [(5, 100, True), (4, 100, False), (9, 60, False)])
    def test_what_two_columns_on_one_side_are(self, rows, width, two):
        """Pieces as narrow as the parts of a formula or the marks of a chart are no columns, however many rows they have."""
        from opendockit.extractors._pdf_reading_order import _holds_two_columns

        assert _holds_two_columns([*self._lines(54, rows, width=width), *self._lines(180, rows, width=width)], 612) is two


class TestRowsAcrossTwoColumns:
    """Fields, a small table or signatures across a page of two columns of running text. Their own cells are lines side by side,
    so that the page had been left as read; read in turn, the left half of the fields came out before the whole left column and
    the right half after it."""

    _column, _WORDS = TestColumnsOfRunningTextWithPiecesInThem._column, TestColumnsOfRunningTextWithPiecesInThem._WORDS
    _in_order = staticmethod(TestColumnsOfRunningTextWithPiecesInThem._in_order)
    _FIELDS = (("Customer no.", "Order no.", "Delivery date", "Our reference"), ("40021", "A-7731", "12 March 2026", "KL/mm"),
               ("40022", "A-7732", "13 March 2026", "KL/nn"))

    def _text(self, monkeypatch, draw, key) -> str:
        return TestColumnsOfRunningTextWithPiecesInThem._text(self, monkeypatch, draw, key)

    def _fields(self, pdf, top: float, rows: int) -> None:
        for number, row in enumerate(self._FIELDS[:rows]):
            for x, cell in zip((54, 144, 315, 434), row, strict=True):
                pdf.drawString(x, top - 17 * number, cell)

    @pytest.mark.parametrize(("place", "rows"), [("over", 2), ("under", 2), ("between", 2), ("between", 3)])
    def test_fields_across_the_page_are_not_cut_in_two(self, monkeypatch, place, rows):
        first, second = {"over": (None, 700), "under": (740, None), "between": (740, 480)}[place]
        strip = {"over": 740, "under": 480, "between": 540}[place]

        def draw(pdf):
            for name, x in (("left", 54), ("right", 315)):
                if first:
                    self._column(pdf, name, x, 244, range(14 if second else 20), top=first)
                if second:
                    self._column(pdf, name, x, 244, range(20, 40), top=second + 240)
            self._fields(pdf, strip, rows)

        def key(line):
            y = 792 - line.top
            part = 1 if strip - 30 < y < strip + 12 else 0 if y > strip else 2
            # Each part column by column, the strip row by row, as the layout analysis gives them
            return (part, line.x0 >= 300 if part != 1 else 0, line.top, line.x0)

        text = self._text(monkeypatch, draw, key)
        fields = [cell for row in self._FIELDS[:rows] for cell in row]
        above = ("left 00", "left 13", "right 00", "right 13") if first else ()
        below = ("left 20", "left 39", "right 20", "right 39") if second else ()

        assert self._in_order(text, *above, *fields, *below)

    @pytest.mark.parametrize(("places", "rows", "shift", "size", "across"), [
        ((54, 315), 3, 0, 10, True), ((54, 315), 3, 0.3, 10, True),
        ((54, 315), 2, 0, 10, False),                    # headings of two lines beside each other in the two columns
        ((54, 144, 315, 434), 2, 0, 10, True),           # a table of two rows
        ((54, 144, 315), 2, 0, 10, False),
        ((54, 144, 315, 434), 1, 0, 10, False),          # two formulas beside each other
        ((54, 315), 3, 2, 10, False), ((54, 315), 3, 0, 8, False),   # the letterings of two charts: not on one baseline, not of one size
    ])
    def test_what_a_row_across_the_columns_is(self, places, rows, shift, size, across):
        from opendockit.extractors._pdf_model import _Line, _Page
        from opendockit.extractors._pdf_reading_order import _crossings

        lines = [_Line(top=top, bottom=top + 10, x0=x, x1=x + 244, text="running text", size=10)
                 for x in (54, 315) for top in (*range(0, 240, 12), *range(400, 640, 12))]
        pieces = [_Line(top=290 + 17 * row + (x > 300) * shift + 10 - height, bottom=300 + 17 * row + (x > 300) * shift, x0=x, x1=x + 40,
                        text="cell", size=height)
                  for row in range(rows) for x in places for height in (size if x > 300 else 10,)]
        cells = [_Line(top=700 + 17 * row, bottom=710 + 17 * row, x0=x, x1=x + 40, text="n", size=10) for row in range(2) for x in (54, 144, 230)]
        page = _Page(number=1, width=612, height=792, lines=[*lines, *pieces, *cells], tables=[], has_images=False, view=(0, 0, 612, 792))

        assert _crossings(page, 298, 315)[0] == ({id(piece) for piece in pieces} if across else set())

    @pytest.mark.parametrize(("size", "gap", "x1", "across"), [
        (10, 8, 120, False),      # '2 Background' beside '2.3 Problem statement': each heads its column
        (10, 8, 298, False),
        (8, 8, 120, True),        # the running head of the page, set smaller than the text
        (10, 30, 120, True),      # far from the text
    ])
    def test_headings_at_the_top_of_both_columns_are_no_row(self, size, gap, x1, across):
        from opendockit.extractors._pdf_model import _Line, _Page
        from opendockit.extractors._pdf_reading_order import _crossings

        lines = [_Line(top=top, bottom=top + 10, x0=x, x1=x + 244, text="running text", size=10)
                 for x in (54, 315) for top in range(100, 400, 12)]
        heads = [_Line(top=100 - gap - size, bottom=100 - gap, x0=x, x1=x + x1 - 54, text="Heading", size=size) for x in (54, 315)]
        cells = [_Line(top=500 + 17 * row, bottom=510 + 17 * row, x0=x, x1=x + 40, text="n", size=10) for row in range(2) for x in (54, 144)]
        page = _Page(number=1, width=612, height=792, lines=[*heads, *lines, *cells], tables=[], has_images=False, view=(0, 0, 612, 792))

        assert _crossings(page, 298, 315)[0] == ({id(line) for line in heads} if across else set())

    def test_the_entries_of_a_bibliography_are_text(self):
        """Each starts to the left of its other lines, and the last of those is short: none of them stands off the text."""
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_reading_order import _running_lines

        lines = [_Line(top=12 * row, bottom=12 * row + 10, x0=54 if row % 4 == 0 else 80, x1=160 if row % 4 == 3 else 298, text="entry", size=10)
                 for row in range(24)]

        assert _running_lines(lines, 612) == lines

    @pytest.mark.parametrize(("starts", "ends", "text"), [
        ((54, 80), (298, 298), True),      # one right edge
        ((54, 54), (270, 298), True),      # one left edge, ragged right
        ((54, 80), (270, 298), False),     # neither: pieces that stand under each other
    ])
    def test_lines_of_a_text_share_an_edge(self, starts, ends, text):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_reading_order import _running_lines

        lines = [_Line(top=12 * row, bottom=12 * row + 10, x0=starts[row % 2], x1=ends[row % 2], text="line", size=10) for row in range(12)]

        assert _running_lines(lines, 612) == (lines if text else [])

    @staticmethod
    def _page(*parts):
        """A page of two columns of 25 lines each (a 10pt line every 12pt from 100 on), with the cells of a table in the left one,
        read in the order of `parts`: 'L0-9' the lines 0 to 9 of the left column, a tuple a line (x0, x1, top, bold or size). The
        text of each line is the number of its part."""
        from opendockit.extractors._pdf_model import _Line, _Page

        lines = []
        for number, part in enumerate(parts):
            if isinstance(part, tuple):
                x0, x1, top, weight = part
                size = 10 if isinstance(weight, bool) else weight
                lines.append(_Line(top=top, bottom=top + 10, x0=x0, x1=x1, text=str(number), size=size, bold=weight is True))
                continue
            x = 54 if part[0] == "L" else 315
            first, last = map(int, part[1:].split("-"))
            lines += [_Line(top=100 + 12 * row, bottom=110 + 12 * row, x0=x, x1=x + 244, text=str(number), size=10) for row in range(first, last + 1)]
        lines += [_Line(top=600 + 17 * row, bottom=610 + 17 * row, x0=x, x1=x + 40, text="", size=10) for row in range(2) for x in (54, 144)]
        return _Page(number=1, width=612, height=792, lines=lines, tables=[], has_images=False, view=(0, 0, 612, 792))

    def _read(self, *parts) -> tuple:
        """The numbers of the parts (`_page`) in the order the page is read in."""
        from opendockit.extractors._pdf_reading_order import _read_paragraph_columns_in_turn

        page = self._page(*parts)
        _read_paragraph_columns_in_turn(page)
        order = [int(line.text) for line in page.lines if line.text]
        return tuple(number for index, number in enumerate(order) if not index or order[index - 1] != number)

    def test_a_line_over_the_gap_ends_the_columns_only_where_it_parts_the_text(self):
        """A formula of the right column that reaches over the gap, on a page read right column first: the column was cut there, and
        the whole left one came in between."""
        formula = (290, 420, 220, False)

        assert self._read("R0-9", formula, "R11-24", "L0-24") == (3, 0, 1, 2)
        assert self._read("R0-24", "L0-9", formula, "L11-24") == (1, 2, 3, 0)
        assert self._read("L0-9", "R0-9", formula, "L11-24", "R11-24") == (0, 1, 2, 3, 4)

    def test_a_page_with_many_lines_joined_over_the_gap_stays_as_read(self):
        def parts(joined):
            return ("L0-9", "R0-9", *((54, 559, 100 + 12 * row, False) for row in range(20, 20 + joined)), "L10-18", "R10-18")

        assert self._read(*parts(3)) != (0, 1, 2, 3, 4, 5, 6)
        assert self._read(*parts(4)) == (0, 1, 2, 3, 4, 5, 6, 7)

    def test_a_heading_between_two_sections_ends_the_columns(self):
        """'2. Terms' at the left edge under two columns, and two more under it, with no more space than under a paragraph."""
        def heading(bold):
            return (54, 120, 220, bold)

        assert self._read("L0-9", "R0-9", heading(True), "L11-24", "R11-24") == (0, 1, 2, 3, 4)
        assert self._read("L0-9", "R0-9", heading(13), "L11-24", "R11-24") == (0, 1, 2, 3, 4)
        assert self._read("L0-9", "R0-9", heading(False), "L11-24", "R11-24") == (0, 2, 3, 1, 4)
        assert self._read("L0-9", "R0-14", heading(True), "L11-24", "R15-24") == (0, 2, 3, 1, 4)   # in the left column beside the right
        assert self._read("R0-11", "L0-11", (54, 120, 244, True), "L13-24") == (1, 2, 3, 0)   # the left column runs on under the right one

    def test_a_row_over_the_text_is_one_however_it_was_read(self):
        """The two halves of a running head, each read with its column, not in one piece as a row between paragraphs must be."""
        from opendockit.extractors._pdf_reading_order import _crossings

        def crossings(top):
            page = self._page("L0-24", (54, 120, top, False), "R0-24", (315, 380, top, False))
            return {line.text for line in page.lines if id(line) in _crossings(page, 298, 315)[0]} - {""}

        assert crossings(40) == {"1", "3"}
        page = self._page("L0-9", "R0-9", (54, 120, 235, False), "L14-15", (315, 380, 235, False), "R16-24", "L16-24")
        assert not {line.text for line in page.lines if id(line) in _crossings(page, 298, 315)[0]} - {""}

    def test_a_low_row_read_in_one_piece_is_one_row(self):
        """The two sides of a formula as wide as the page; two headings that stand level are not. (Right above the text, within
        one and a half lines, it is taken for two headings whatever its weight.)"""
        def row(bold=False):
            return (100, 250, 225, bold), (330, 480, 225, bold)

        assert self._read("L0-9", "R0-9", *row(), "L13-24", "R13-24") == (0, 1, 2, 3, 4, 5)
        assert self._read("L0-9", "R0-9", *row(True), "L13-24", "R13-24") == (0, 2, 1, 3, 4, 5)
        left, right = row()
        assert self._read("L0-9", left, "R0-9", right, "L13-24", "R13-24") == (0, 1, 4, 2, 3, 5)
        assert self._read("L0-9", "R0-9", *row(), "L12-24", "R12-24") == (0, 2, 1, 3, 4, 5)

    def test_a_page_of_very_many_lines_stays_as_read(self, monkeypatch):
        from opendockit.extractors import _pdf_reading_order

        parts = ("L0-9", "R0-9", "L10-24", "R10-24")
        assert self._read(*parts) == (0, 2, 1, 3)
        monkeypatch.setattr(_pdf_reading_order, "_RUNNING_PAGE_LINES_MAX", 50)
        assert self._read(*parts) == (0, 1, 2, 3)

    def test_lines_without_a_finite_place_are_no_row(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_reading_order import _rows_on_one_baseline

        endless = _Line(top=0, bottom=float("inf"), x0=54, x1=94, text="", size=10)
        _rows_on_one_baseline([endless], [_Line(top=0, bottom=10, x0=315, x1=355, text="", size=10)])  # no error

    def test_one_row_under_the_columns_is_read_where_it_stands(self, monkeypatch):
        """Two signatures under columns that are read in turn because of the pieces of a formula in one of them."""
        def draw(pdf):
            self._column(pdf, "left", 54, 244, [*range(12), *range(16, 40)])
            TestColumnsOfRunningTextWithPiecesInThem._pieces(pdf, 80, (13, 14))
            self._column(pdf, "right", 315, 244, range(40))
            pdf.drawString(54, 240, "Seller:")
            pdf.drawString(315, 240, "Buyer:")

        def key(line):
            if line.top > 540:  # the last row, from left to right
                return (True, line.x0)
            return (False, *TestColumnsOfRunningTextWithPiecesInThem._left_column_in_two(line))

        text = self._text(monkeypatch, draw, key)

        assert self._in_order(text, "left 00", "left 39", "right 00", "right 39", "Seller:", "Buyer:")


class TestTwoPagesOnASheet:
    """A press release printed two pages to a sheet: A4 on its side, each half a page with its own margins (40pt outside,
    a band of 79pt at the middle). The layout analysis pairs the boxes nearest to each other across the band, and where
    three such pairs stood side by side the column rules took the sheet for a list read row by row and left it: a heading
    of the right page came out in the middle of a sentence of the left one. Two pages are read one after the other."""

    @staticmethod
    def _line(side: str, row: int, *, x0: float | None = None, x1: float | None = None):
        from opendockit.extractors._pdf_model import _Line

        left, right = (40.0, 382.0) if side == "L" else (461.0, 803.0)
        top = 60.0 + row * 22
        return _Line(top=top, bottom=top + 11, x0=left if x0 is None else x0, x1=right if x1 is None else x1, text=f"{side}{row}",
                     size=11)

    # The second sheet of the release as the layout analysis gave it: (page, top, right end) of each line, all 10pt high
    # and starting at the left edge of their page. Runs of each page, and three times a line of the left page next to a
    # short line at its height on the right one - which made it a list of rows for the rules for columns
    _SECOND_SHEET = [
        ("L", 40.0, 382.3), ("R", 40.0, 638.0), ("L", 56.0, 385.6), ("L", 71.8, 385.6), ("L", 87.8, 353.1), ("L", 119.6, 382.3),
        ("L", 135.6, 382.3), ("L", 151.4, 385.6), ("L", 167.4, 203.4), ("L", 199.2, 382.3), ("L", 215.0, 382.3), ("L", 231.0, 385.6),
        ("L", 246.8, 261.0), ("L", 278.6, 246.8), ("L", 310.4, 382.3), ("L", 326.4, 385.6), ("L", 342.3, 82.8), ("R", 65.6, 806.6),
        ("R", 80.6, 698.1), ("R", 106.2, 803.3), ("R", 121.0, 806.6), ("R", 135.9, 803.3), ("R", 150.8, 803.3), ("R", 165.8, 806.6),
        ("R", 180.7, 803.3), ("R", 195.6, 806.6), ("R", 210.4, 798.3), ("R", 240.3, 724.8), ("R", 260.6, 803.3), ("R", 275.5, 806.6),
        ("R", 290.4, 803.3), ("R", 305.2, 803.3), ("R", 320.2, 806.6), ("R", 335.1, 570.6), ("L", 363.8, 385.6), ("R", 364.8, 664.2),
        ("L", 379.8, 385.6), ("L", 395.6, 382.3), ("L", 411.6, 382.3), ("L", 427.5, 385.6), ("L", 443.4, 380.4), ("L", 465.0, 385.6),
        ("L", 480.8, 385.6), ("L", 496.8, 385.6), ("L", 512.7, 385.6), ("L", 528.6, 334.2), ("R", 392.6, 806.6), ("R", 407.5, 806.6),
        ("R", 422.5, 806.6), ("R", 437.4, 806.6), ("R", 452.2, 559.5)]

    @classmethod
    def _second_sheet(cls):
        """The 51 lines, the number of each page under it (7pt, centred in its half) and the table of contacts that closes
        the right page."""
        from opendockit.extractors._pdf_model import _Line, _Table

        count = {"L": 0, "R": 0}
        lines = []
        for side, top, right in cls._SECOND_SHEET:
            lines.append(_Line(top=top, bottom=top + 10, x0=40.2 if side == "L" else 461.2, x1=right, text=f"{side}{count[side]}", size=10))
            count[side] += 1
        lines += [_Line(top=570.0, bottom=577.1, x0=202.4, x1=220.1, text="L27", size=7.1),
                  _Line(top=570.0, bottom=577.1, x0=623.4, x1=641.1, text="R24", size=7.1)]
        page = cls._page(lines)
        page.tables.append(_Table(top=483.0, text="| a | b |", bottom=505.0, x0=462.0, x1=800.0))
        return page

    @classmethod
    def _page(cls, lines, *, size=(841.0, 595.0), view=None, turned=False, **fields):
        """A page as the reader builds it: `view` is its visible area, known where the page is not turned."""
        from opendockit.extractors._pdf_model import _Page

        view = view or (0.0, 0.0, size[0], size[1])
        return _Page(number=1, width=size[0], height=size[1], lines=list(lines), tables=[], has_images=False, view=view,
                     text_view=None if turned else view, **fields)

    @staticmethod
    def _read(page) -> str:
        from opendockit.extractors._pdf_reading_order import _read_columns_in_turn

        _read_columns_in_turn(page)
        return " ".join(line.text for line in page.lines)

    _IN_TURN = " ".join([*(f"L{row}" for row in range(28)), *(f"R{row}" for row in range(25))])

    def test_left_page_is_read_to_its_end_before_the_right_one(self):
        page = self._second_sheet()
        mixed = " ".join(line.text for line in page.lines)

        assert mixed.startswith("L0 R0 L1") and " L15 R1 " in mixed and self._read(page) == self._IN_TURN
        assert page.two_pages

    def test_right_aligned_lines_are_not_looked_for_across_a_sheet(self):
        """Right-aligned lines between left ones are put back by height (`_read_alternating_sides_in_turn`): on a sheet whose
        right page starts lower and indented, that mixed the two pages again line by line. The other steps go on: a centred
        caption pushed behind the table under it is still put back in its page."""
        from opendockit.extractors import _pdf_reading_order as order

        lines = [*(self._line("L", row) for row in range(6)),
                 *(self._line("R", row, x0=461.0 + (30.0 if row % 2 else 0.0)) for row in range(6))]
        for line in lines[6:]:
            line.top, line.bottom = line.top + 11, line.bottom + 11
        page = self._page(lines)
        order._read_columns_in_turn(page)
        in_turn = [line.text for line in page.lines]
        order._read_alternating_sides_in_turn(page)

        assert page.two_pages and [line.text for line in page.lines] == in_turn
        page.two_pages = False
        order._read_alternating_sides_in_turn(page)
        assert [line.text for line in page.lines] != in_turn  # what the mark keeps from happening

    def test_order_inside_each_page_stays_as_it_was_read(self):
        """The lines of a page are not sorted by height: the layout analysis knows their order."""
        lines = [self._line("L", 2), self._line("R", 1), self._line("L", 0), self._line("R", 0), self._line("L", 1), self._line("R", 2)]

        assert self._read(self._page(lines)) == "L2 L0 L1 R1 R0 R2"

    def test_sheet_placed_away_from_the_origin_is_measured_in_its_visible_area(self):
        lines = [self._line(side, row, x0=x0 + 300, x1=x1 + 300)
                 for side, x0, x1 in (("L", 40.0, 382.0), ("R", 461.0, 803.0)) for row in range(4)]
        lines = [lines[index] for index in (0, 4, 1, 5, 2, 6, 3, 7)]

        page = self._page(lines, size=(1141.0, 595.0), view=(300.0, 0.0, 1141.0, 595.0))

        assert self._is_a_sheet(page) and self._read(page) == "L0 L1 L2 L3 R0 R1 R2 R3"

    def test_margins_and_the_middle_are_those_of_the_visible_area(self):
        """A sheet cropped out of a larger one: 300 to 1141 of 1,441. Measured on the whole width, the middle is in the
        left page, and the outer margins are too wide for the band."""
        from opendockit.extractors._pdf_reading_order import _two_pages_on_a_sheet

        lines = [self._line(side, row, x0=x0 + 300, x1=x1 + 300)
                 for side, x0, x1 in (("L", 40.0, 382.0), ("R", 461.0, 803.0)) for row in range(4)]

        assert _two_pages_on_a_sheet(self._page(lines, size=(1441.0, 595.0), view=(300.0, 0.0, 1141.0, 595.0))) == 720.5

    def test_page_that_is_turned_has_no_visible_area_to_measure_in(self):
        """The visible area of a page with /Rotate is not in the coordinates of its lines."""
        assert not self._is_a_sheet(self._page(self._halves(), turned=True))

    def _is_a_sheet(self, page) -> bool:
        from opendockit.extractors._pdf_reading_order import _two_pages_on_a_sheet

        return _two_pages_on_a_sheet(page) is not None

    def _halves(self, rows: int = 4, **right) -> list:
        return [*(self._line("L", row) for row in range(rows)), *(self._line("R", row, **right) for row in range(rows))]

    @pytest.mark.parametrize(("height", "sheet"), [(595.0, True), (596.0, True), (600.0, True), (589.5, True), (602.0, False),
                                                   (588.0, False), (582.2, False), (630.75, False), (473.0, False), (650.0, False),
                                                   (842.0, False), (0.0, False)],
                             ids=["a4", "a4-rounded", "one-in-a-hundred-higher", "one-in-a-hundred-lower", "a-little-higher",
                                  "a-little-lower", "slide-set-to-a4-paper", "slide-4-to-3", "slide-16-to-9", "letter",
                                  "higher-than-wide", "no-height"])
    def test_sheet_has_the_proportions_of_the_a_series(self, height, sheet):
        """Two pages of a series printed to a sheet of it: 841 wide, 595 high. A slide is no such sheet, also the one a
        presentation program calls A4 paper (780 by 540)."""
        assert self._is_a_sheet(self._page(self._halves(), size=(841.0, height))) is sheet

    @pytest.mark.parametrize("crossing", ["line", "line-touching", "table", "figure", "rule", "band"])
    def test_anything_across_the_middle_makes_one_page_of_it(self, crossing):
        from opendockit.extractors._pdf_model import _Table

        lines = self._halves()
        fields = {}
        if crossing == "line":
            lines.append(self._line("L", 6, x0=300.0, x1=560.0))
        elif crossing == "line-touching":
            lines.append(self._line("L", 6, x0=300.0, x1=421.0))
        elif crossing == "figure":
            fields["figures"] = [(300.0, 400.0, 560.0, 500.0, 1.0)]
        elif crossing == "rule":
            fields["rules"] = [(300.0, 40.0, 803.0)]
        elif crossing == "band":
            fields["bands"] = [(300.0, 320.0, 300.0, 560.0)]
        page = self._page(lines, **fields)
        if crossing == "table":
            page.tables.append(_Table(top=400.0, text="| a | b |", bottom=500.0, x0=300.0, x1=560.0))

        assert not self._is_a_sheet(page)

    def test_table_picture_rule_and_band_inside_a_half_leave_it_a_sheet(self):
        from opendockit.extractors._pdf_model import _Table

        page = self._page(self._halves(), figures=[(60.0, 400.0, 300.0, 500.0, 1.0)], rules=[(300.0, 461.0, 803.0)],
                          bands=[(300.0, 320.0, 40.0, 382.0)])
        page.tables.append(_Table(top=400.0, text="| a | b |", bottom=500.0, x0=470.0, x1=800.0))

        assert self._is_a_sheet(page)

    @pytest.mark.parametrize("reaching", ["table-left", "table-right", "figure-left", "figure-right", "rule-left", "rule-right",
                                          "band-left", "band-right"])
    def test_table_picture_rule_or_band_that_reaches_into_the_band_narrows_it(self, reaching):
        """The band is what nothing stands in: a picture of the left page that ends 15pt before the middle leaves less than
        the margins of two pages."""
        from opendockit.extractors._pdf_model import _Table

        kind, side = reaching.split("-")
        x0, x1 = (300.0, 405.0) if side == "left" else (436.0, 560.0)
        fields = {"figure": {"figures": [(x0, 400.0, x1, 500.0, 1.0)]}, "rule": {"rules": [(300.0, x0, x1)]},
                  "band": {"bands": [(300.0, 320.0, x0, x1)]}, "table": {}}[kind]
        page = self._page(self._halves(), **fields)
        if kind == "table":
            page.tables.append(_Table(top=400.0, text="| a | b |", bottom=500.0, x0=x0, x1=x1))

        assert not self._is_a_sheet(page)

    def test_line_that_ends_at_the_very_middle_belongs_to_the_left_page(self):
        from opendockit.extractors._pdf_model import _Table

        lines = [*(self._line("L", row, x0=20.0, x1=420.5) for row in range(3)), *(self._line("R", row, x0=420.5, x1=821.0) for row in range(3))]
        page = self._page([*self._halves(), self._line("L", 6, x1=420.5)])
        page.tables.append(_Table(top=400.0, text="| a | b |", bottom=500.0, x0=300.0, x1=420.5))

        assert not self._is_a_sheet(self._page(lines))  # two halves that meet leave no band
        assert not self._is_a_sheet(page)

    @pytest.mark.parametrize(("left_rows", "right_rows", "sheet"), [(3, 3, True), (2, 5, False), (5, 2, False), (0, 5, False)])
    def test_each_half_holds_three_lines_or_more(self, left_rows, right_rows, sheet):
        lines = [*(self._line("L", row) for row in range(left_rows)), *(self._line("R", row) for row in range(right_rows))]

        assert self._is_a_sheet(self._page(lines)) is sheet

    @pytest.mark.parametrize(("left_end", "right_start", "sheet"), [
        (382.0, 461.0, True), (391.5, 450.0, True), (392.0, 450.0, False), (410.0, 431.0, False), (300.0, 461.0, False),
        (382.0, 541.0, False),
    ], ids=["as-printed", "three-quarters-of-the-outer-margins", "a-little-less", "columns-of-one-page", "band-left-of-the-middle",
            "band-right-of-the-middle"])
    def test_band_at_the_middle_is_as_wide_as_the_margins_of_two_pages_and_centred(self, left_end, right_start, sheet):
        """Outer margins of 40 and 38: two pages leave 58.5 or more between them; two columns of one page stand 21 apart."""
        lines = [*(self._line("L", row, x1=left_end) for row in range(4)), *(self._line("R", row, x0=right_start) for row in range(4))]

        assert self._is_a_sheet(self._page(lines)) is sheet

    def test_last_line_of_the_left_page_is_not_text_below_two_columns(self):
        """The rules for columns take a short line set apart under the left column, lower than the right one ends, for text
        below both columns and write it last. On a sheet it is the last line of the left page."""
        lines = [*(self._line("L", row) for row in range(6)), self._line("L", 9, x1=200.0), *(self._line("R", row) for row in range(6))]

        assert self._read(self._page(lines)) == "L0 L1 L2 L3 L4 L5 L9 R0 R1 R2 R3 R4 R5"

    @pytest.mark.parametrize(("shift", "sheet"), [(0.0, True), (20.0, True), (30.0, False)],
                             ids=["centred", "within-three-in-a-hundred-of-the-width", "further-off"])
    def test_band_is_centred_within_a_share_of_the_width_of_the_visible_area(self, shift, sheet):
        """A band of 79 moved to the right by `shift`: 3% of 841 is 25. Of a sheet cropped out of one of 1,441 it is still 25."""
        def lines(offset: float) -> list:
            return [*(self._line("L", row, x0=40.0 + offset, x1=382.0 + shift + offset) for row in range(4)),
                    *(self._line("R", row, x0=461.0 + shift + offset, x1=803.0 + offset) for row in range(4))]

        assert self._is_a_sheet(self._page(lines(0.0))) is sheet
        assert self._is_a_sheet(self._page(lines(300.0), size=(1441.0, 595.0), view=(300.0, 0.0, 1141.0, 595.0))) is sheet

    def test_text_that_starts_at_the_edge_of_the_sheet_has_no_margins_to_compare(self):
        lines = [*(self._line("L", row, x0=0.0) for row in range(4)), *(self._line("R", row, x1=841.0) for row in range(4))]

        assert not self._is_a_sheet(self._page(lines))

    def test_line_whose_place_is_no_number_makes_one_page_of_it(self):
        lines = self._halves()
        lines[2].x1 = float("nan")

        assert not self._is_a_sheet(self._page(lines))

    def test_columns_of_one_page_are_still_read_by_the_rules_for_columns(self):
        """A page wider than high with two columns close together: the lines across the gutter that pair up are put in turn
        by the rule for columns, as before."""
        lines = [self._line(side, row, **({"x1": 410.0} if side == "L" else {"x0": 431.0})) for row in range(6) for side in "LR"]

        assert not self._is_a_sheet(self._page(lines))
        assert self._read(self._page(lines)) == " ".join([*(f"L{row}" for row in range(6)), *(f"R{row}" for row in range(6))])

    def test_page_read_without_places_is_left_alone(self):
        page = self._second_sheet()
        page.simple = True
        mixed = " ".join(line.text for line in page.lines)

        assert self._read(page) == mixed and not page.two_pages

    def test_sheet_built_as_a_document_is_read_page_by_page(self):
        """The same through the whole reader: two frames with their own margins on a sheet of A4 on its side."""
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen import canvas
        from reportlab.platypus import Frame, Paragraph

        pdfmetrics.registerFont(UnicodeCIDFont(_FONT))
        body = ParagraphStyle("body", fontName=_FONT, fontSize=11, leading=17, wordWrap="CJK", spaceAfter=14)
        head = ParagraphStyle("head", fontName=_FONT, fontSize=13, leading=19, spaceBefore=6, spaceAfter=10)
        left = [("왼쪽 첫째 문단은 순경이 수색대대에서 작전을 경험하고 국민의 안전을 지키는 일의 무게와 책임을 배웠다고 말한 내용이다.", body),
                ("왼쪽 소제목", head), ("왼쪽 둘째 문단은 여러 종목의 운동선수 출신 졸업생들이 경찰관으로 거듭났다는 내용이다.", body)]
        right = [("오른쪽 소제목", head), ("오른쪽 첫째 문단은 가족의 뒤를 이어 경찰의 길을 선택한 졸업생들도 눈길을 끌었다는 내용이다.", body),
                 ("오른쪽 둘째 문단은 신임 경찰관들이 전국 각지의 치안 최일선에 배치된다는 내용이다.", body)]
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(841.89, 595.28))
        for x, story in ((40.0, left), (461.0, right)):
            Frame(x, 40, 341.5, 515, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0).addFromList(
                [Paragraph(text, style) for text, style in story], pdf)
        pdf.showPage()
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf").text

        order = [text.index(part) for part in ("왼쪽 첫째", "왼쪽 소제목", "왼쪽 둘째", "오른쪽 소제목", "오른쪽 첫째", "오른쪽 둘째")]
        assert order == sorted(order)

    def test_caption_over_a_table_of_the_left_page_stays_over_it(self):
        """The left page holds a heading, a centred caption, a table and a closing line; the right page is short. The
        layout analysis reads the caption behind the lines under it, and the step that puts such a lone line back
        (`_read_lone_lines_in_place`) has to go on working on a sheet: kept off, the caption came out after the closing line."""
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen import canvas
        from reportlab.platypus import Frame, Paragraph, Table, TableStyle

        pdfmetrics.registerFont(UnicodeCIDFont(_FONT))
        body = ParagraphStyle("body", fontName=_FONT, fontSize=11, leading=15, wordWrap="CJK", spaceAfter=12)
        head = ParagraphStyle("head", fontName=_FONT, fontSize=14, leading=20, spaceBefore=6, spaceAfter=8)
        caption = ParagraphStyle("caption", fontName=_FONT, fontSize=10, leading=14, alignment=1, spaceAfter=4)
        table = Table([["연도", "매출", "증가율"]] + [[str(2019 + i), f"{(i + 1) * 1000:,}", f"{10 + i}%"] for i in range(3)],
                      colWidths=[110, 110, 110])
        table.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), _FONT, 9), ("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))

        def prose(page: str, count: int) -> list:
            return [Paragraph(f"{page} {number}번 문단은 올해 사업 실적을 아래와 같이 정리하였다는 내용을 길게 적어 둔 것이다. " * 2, body)
                    for number in range(1, count + 1)]

        left = [*prose("왼쪽", 3), Paragraph("왼쪽 2. 세부 내역", head), Paragraph("왼쪽 표 1. 연도별 매출", caption), table,
                Paragraph("왼쪽 끝.", body)]
        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(841.89, 595.28))
        for x, story in ((40, left), (461, prose("오른쪽", 2))):
            Frame(x, 40, 342, 515, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0).addFromList(story, pdf)
        pdf.showPage()
        pdf.save()

        text = convert(buffer.getvalue(), "a.pdf").text

        order = [text.index(part) for part in ("왼쪽 3번 문단", "왼쪽 2. 세부 내역", "왼쪽 표 1. 연도별 매출", "| 연도 |", "왼쪽 끝.",
                                                "오른쪽 1번 문단", "오른쪽 2번 문단")]
        assert order == sorted(order)


class TestPiecesOnOneBaseline:
    """Pieces that share a baseline are one group, joined into one line unless their characters collide."""

    @staticmethod
    def _tilted_labels(count: int) -> bytes:
        from reportlab.pdfgen import canvas

        buffer = BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(count * 12 + 300, 800))
        pdf.setFont("Helvetica", 9)
        for label in range(count):
            pdf.saveState()
            pdf.translate(50 + label * 12, 100)
            pdf.rotate(45)
            pdf.drawString(0, 0, f"Tilted label {label} text")
            pdf.restoreState()
        pdf.drawString(50, 700, "Body line.")
        pdf.save()
        return buffer.getvalue()

    def test_the_characters_of_a_group_are_put_in_order_once(self, monkeypatch):
        """Labels drawn at an angle over each other are one group whose characters collide. They were put in order and
        looked at for every piece of the group: 1,900 labels took 31 s for one page."""
        from opendockit.extractors import _pdf_pieces

        looked, collide = [], _pdf_pieces._glyphs_collide
        monkeypatch.setattr(_pdf_pieces, "_glyphs_collide", lambda chars: looked.append(len(chars)) or collide(chars))

        text = convert(self._tilted_labels(120), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "Body line." in text
        assert 1 <= len(looked) <= 4   # a look for each group, not for each of its 120 pieces
