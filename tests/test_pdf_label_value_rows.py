"""PDF 'label value' two columns: rows whose value wraps in a group with long labels (over 15% of the page width)."""

import pytest

from opendockit import ConvertOptions, convert
from tests.test_pdf import _FONT, _korean_pdf


class TestLongLabelsWithWrappedValues:
    """In a two-column table with long labels ('정부지원연구개발비', over 15% of the page width), as in R&D forms, when a value wrapped at the cell
    width the wrapped value line was not accepted, and the label group and the value group were split apart wholesale."""

    _ROWS = [("과제명", ["클라우드 기반 제조 데이터 분석 플랫폼 개발"]), ("주관연구개발기관", ["(주)스마트데이터랩"]),
             ("공동연구개발기관", ["한국과학기술연구원, 부산대학교 산학협력단, (주)미래정밀 등 각 기관은", "세부과제별 책임자를 둔다"]),
             ("총 연구개발기간", ["2026. 4. 1. ~ 2028. 12. 31. (33개월)"]),
             ("정부지원연구개발비", ["1,800,000천원 (1차년도 600,000천원, 2차년도 700,000천원,", "3차년도 500,000천원)"]),
             ("기관부담연구개발비", ["450,000천원"])]

    def test_long_labels_keep_their_wrapped_values(self):
        def draw(pdf, index):
            pdf.setFont(_FONT, 14)
            pdf.drawString(60, 782, "연구개발과제 요약")
            pdf.setFont(_FONT, 10.5)
            y = 752
            for label, lines in self._ROWS:
                pdf.drawString(62, y, label)
                for line in lines:
                    pdf.drawString(200, y, line)
                    y -= 14
                y -= 6
            pdf.setFont(_FONT, 14)
            pdf.drawString(60, y - 20, "1. 연구 목표")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        for label, lines in self._ROWS:
            assert "\n".join([f"{label} {lines[0]}", *lines[1:]]) in result.text
        assert result.text.index("기관부담연구개발비 450,000천원") < result.text.index("1. 연구 목표")


class TestLabelValueRowsBesideAnotherBlock:
    """Invoice head: when a 'label value' block sits beside the company information block on the left with a different line pitch, so that the two
    are staggered, the left lines got mixed into the same rows, breaking the pairs and splitting the label group from the value group. Lines of
    another column that end left of the label column are left out of the decision."""

    _PAIRS = [("청구번호", "INV-2026-0931"), ("청구일", "2026-09-30"), ("납부기한", "2026-10-15"), ("고객번호", "C-10442")]

    def _invoice(self, left_lines):
        def draw(pdf, index):
            pdf.setFont(_FONT, 20)
            pdf.drawString(57, 770, "청구서")
            pdf.setFont(_FONT, 9.5)
            for number, text in enumerate(left_lines):
                pdf.drawString(57, 740 - number * 13, text)
            for number, (label, value) in enumerate(self._PAIRS):
                pdf.drawString(346, 737 - number * 17.4, label)
                pdf.drawRightString(496, 737 - number * 17.4, value)
            pdf.drawString(57, 640, "청구 대상: (주)미래물산 재무팀 귀중")

        return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

    def test_pairs_beside_a_left_address_block_stay_paired(self):
        result = self._invoice(["(주)한빛클라우드", "서울특별시 강남구 테헤란로 123, 7층", "사업자등록번호 123-45-67890",
                                "billing@hanbit.example"])

        for label, value in self._PAIRS:
            assert f"{label} {value}" in result.text
        assert "(주)한빛클라우드\n\n서울특별시 강남구 테헤란로 123, 7층\n사업자등록번호" in result.text

    def test_pairs_without_a_left_block_stay_paired(self):
        result = self._invoice(["(주)한빛클라우드"])

        for label, value in self._PAIRS:
            assert f"{label} {value}" in result.text

    @pytest.mark.parametrize("offset", [0.7, 1.5])
    def test_pairs_whose_first_rows_line_up_with_the_left_block_stay_paired(self, offset):
        """When the first line of the left block is at the same height as the first pair, that row has three pieces and cannot start as a pair, so
        only the lower pairs staggered against the left lines were joined and the upper '등록번호' and '상호' were split into a label group and a
        value group (a quotation printed from a browser). A pair that sits at a height between two lines of the left block must not be grouped as
        'centred cells beside a two-line cell' (`_with_centred_wrapped_cells`) into a three-column table either."""
        pairs = [("등록번호", "123-45-67890"), ("상호", "한빛테크(주)"), ("대표자", "김대표"), ("주소", "서울 강남구 테헤란로 123"),
                 ("연락처", "02-1234-5678")]
        left = ["(주)가나다상사 귀하", "견적일자: 2025. 9. 30.", "유효기간: 견적일로부터 30일", "", "아래와 같이 견적합니다."]

        def draw(pdf, index):
            pdf.setFont(_FONT, 12)
            for number, text in enumerate(left):
                pdf.drawString(35, 710 - number * 14.3, text)
            for number, (label, value) in enumerate(pairs):
                pdf.drawString(308, 710 - offset - number * 15.75, label)
                pdf.drawString(390, 710 - offset - number * 15.75, value)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        for label, value in pairs:
            assert f"{label} {value}" in text
        assert "(주)가나다상사 귀하\n견적일자: 2025. 9. 30." in text

    def test_rows_of_three_short_columns_are_not_split_into_a_pair_and_a_left_line(self):
        """A three-column layout with a left piece on every row is not a left block — the two columns are not joined on their own."""
        rows = [("1분기", "매출", "1,200"), ("2분기", "매출", "1,350")]

        def draw(pdf, index):
            pdf.setFont(_FONT, 10)
            for number, row in enumerate(rows):
                for x, cell in zip((60, 300, 360), row, strict=True):
                    pdf.drawString(x, 700 - number * 15, cell)

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "매출 1,200" not in text

    def test_rows_around_the_group_give_the_same_groups(self):
        """Taking the other column's lines out of only the rows around the group (no line in two rows) gives what taking
        them out of every row of the page gives."""
        import random

        from opendockit.extractors._pdf_label_values import _without_left_block
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        rng = random.Random(4)
        groups = 0
        for _ in range(5_000):
            lines, top = [], 20.0
            for _ in range(rng.randint(1, 40)):
                kind, height = rng.random(), rng.choice([10.0, 10.0, 8.0, 12.0])
                if kind < 0.6:  # a label and its value
                    x0 = rng.choice([100.0, 100.0, rng.uniform(90, 140)])
                    lines.append(_Line(top=top, bottom=top + height, x0=x0, x1=x0 + rng.choice([30.0, 50.0, rng.uniform(5, 200)]),
                                       text="label", size=height))
                    x0 = rng.choice([200.0, 200.0, 260.0, rng.uniform(180, 400)])
                    lines.append(_Line(top=top + rng.choice([0.0, 0.0, 3.0]), bottom=top + height, x0=x0,
                                       x1=x0 + rng.choice([40.0, 80.0, 300.0]), text="value", size=height))
                elif kind < 0.75:  # a wrapped value
                    lines.append(_Line(top=top, bottom=top + height, x0=200.0, x1=rng.uniform(210, 320), text="more", size=height))
                elif kind < 0.9:  # three short pieces
                    lines += [_Line(top=top, bottom=top + height, x0=x, x1=x + rng.uniform(20, 60), text="cell", size=height)
                              for x in (10.0, 100.0, 200.0)]
                else:
                    lines.append(_Line(top=top, bottom=top + height, x0=rng.uniform(10, 100), x1=rng.uniform(300, 560),
                                       text="wide line", size=height))
                top += rng.choice([12.0, 12.0, 14.0, 20.0, rng.uniform(5, 40)])
            left = 20.0 + rng.choice([0.0, 3.0, 6.0])
            while rng.random() < 0.7 and left < top:  # the block on the left, at a pitch of its own
                lines.append(_Line(top=left, bottom=left + 9, x0=10.0, x1=rng.choice([60.0, 80.0, 95.0]), text="left", size=9.0))
                left += rng.choice([12.0, 14.0, 17.0])
            rows = _visual_rows(lines)

            for index in range(len(rows)):
                around = _without_left_block(rows, index, 80, 600, distinct=True)
                assert around == _without_left_block(rows, index, 80, 600)
                groups += around is not None
        assert groups > 1_000

    @pytest.mark.timing
    def test_many_rows_of_three_short_lines_are_read_in_linear_time(self):
        import time

        from opendockit.extractors._pdf_label_values import _label_value_rows
        from opendockit.extractors._pdf_model import _Line
        from tests.timing import allowed

        rows = [[_Line(top=10 + row * 12, bottom=20 + row * 12, x0=x + (row % mod) * step, x1=x + 30 + (row % mod) * step,
                       text=text, size=10) for x, mod, step, text in ((10, 7, 3, "ab"), (200, 5, 7, "cd"), (400, 3, 11, "ef"))]
                for row in range(8_000)]

        started = time.perf_counter()
        found = _label_value_rows(rows, 600)

        assert time.perf_counter() - started < allowed(1)  # 12 seconds before
        assert found == []


def _invoice_with_totals(item_rows: int = 4) -> bytes:
    """A reportlab invoice: a striped item table (no rules, only a bottom border), a totals block at the right below it, and bank account and
    contact lines below that."""
    from io import BytesIO

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    pdfmetrics.registerFont(UnicodeCIDFont(_FONT))
    base = ParagraphStyle("base", fontName=_FONT, fontSize=9.5, leading=13)
    items = [("컴퓨팅 인스턴스", "9/1~9/30", "720시간", "152", "109,440"), ("블록 스토리지", "9/1~9/30", "2,000GB", "120", "240,000"),
             ("데이터 전송", "9/1~9/30", "1,350GB", "110", "148,500"), ("관리형 데이터베이스", "9/1~9/30", "1대", "385,000", "385,000"),
             ("기술 지원", "9월", "1식", "100,000", "100,000"), ("백업 보관", "9/1~9/30", "500GB", "40", "20,000")][:item_rows]
    rows = [["No", "서비스", "기간", "수량", "단가(원)", "금액(원)"], *([str(number), *item] for number, item in enumerate(items, 1))]
    style = [("FONT", (0, 0), (-1, -1), _FONT, 9), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E79")),
             ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
             ("LINEBELOW", (0, -1), (-1, -1), 0.8, colors.black),
             *(("BACKGROUND", (0, row), (-1, row), colors.HexColor("#EEF2F7")) for row in range(2, len(rows), 2))]
    table = Table(rows, colWidths=[10 * mm, 58 * mm, 24 * mm, 22 * mm, 26 * mm, 30 * mm], style=TableStyle(style))
    totals = Table([["공급가액", "1,002,940"], ["부가세 (10%)", "100,294"], ["할인 (약정 5%)", "-50,147"], ["청구 금액", "1,053,087원"]],
                   colWidths=[35 * mm, 35 * mm], hAlign="RIGHT",
                   style=[("FONT", (0, 0), (-1, -1), _FONT, 9.5), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                          ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black), ("FONT", (0, -1), (-1, -1), _FONT, 11)])
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm).build(
        [Paragraph("청구 대상: (주)미래물산 재무팀 귀중", base), Spacer(1, 8), table, Spacer(1, 10), totals, Spacer(1, 14),
         Paragraph("입금 계좌: 한빛은행 123-456-789012", base), Paragraph("문의: 고객센터 1588-0000", base)])
    return buffer.getvalue()


class TestTotalsBelowAnItemTable:
    """The totals block at the right, under the bottom border of an invoice's item table (no rules), was absorbed as rows of the item table, and
    the '청구 금액' line went after the account and contact lines. When a table-wide horizontal rule is the only one among the data rows and the rows
    below it leave the first column empty and fill at most half of the columns, it is the table's bottom border."""

    def test_totals_block_under_the_bottom_rule_is_not_a_table_row(self):
        result = convert(_invoice_with_totals(), "a.pdf", ConvertOptions(page_markers=False))

        text = result.text
        assert "| 4 | 관리형 데이터베이스 | 9/1~9/30 | 1대 | 385,000 | 385,000 |" in text
        assert "| 공급가액" not in text and "| | | | 공급가액" not in text
        assert "공급가액 1,002,940" in text
        assert text.index("공급가액") < text.index("청구 금액") < text.index("입금 계좌")


class TestLeftBlockIsNotAWrappedCell:
    """A quotation printed from a browser (line positions exactly as in the real file): the right-hand '상호' pair sits at a height between two lines
    of the left block ('견적일자', '유효기간'), so it was grouped as vertically centred cells beside a two-line cell and became the three-column table
    '| (주)가나다상사 귀하 | 등록번호 | 123-45-67890 |'. A centred cell must be within 20% of the line height of the middle of the two lines (this
    block is 4pt off)."""

    def test_lines_of_two_blocks_with_different_line_pitches_are_not_a_table(self):
        from opendockit.extractors._pdf_aligned_tables import _split_line_table_runs
        from opendockit.extractors._pdf_model import _Line

        placed = [(70.5, 34.5, 128.9, "(주)가나다상사 귀하"), (84.7, 34.5, 143.8, "견적일자: 2025. 9. 30."),
                  (99.0, 34.5, 172.4, "유효기간: 견적일로부터 30일"), (127.5, 34.5, 147.3, "아래와 같이 견적합니다."),
                  (72.0, 308.2, 349.8, "등록번호"), (87.7, 308.2, 329.0, "상호"), (103.5, 308.2, 339.4, "대표자"),
                  (119.2, 308.2, 329.0, "주소"), (135.0, 308.2, 339.4, "연락처"), (72.0, 378.8, 452.2, "123-45-67890"),
                  (87.7, 378.8, 438.3, "한빛테크(주)"), (103.5, 378.8, 409.9, "김대표"), (119.2, 378.8, 498.8, "서울 강남구 테헤란로 123"),
                  (135.0, 378.8, 450.8, "02-1234-5678")]
        lines = [_Line(top=top, bottom=top + 12, x0=x0, x1=x1, text=text, size=12.0) for top, x0, x1, text in placed]

        runs = _split_line_table_runs(lines, 612 * 0.25)

        assert runs == []


class TestLabelGridWithASpanningRow:
    """When a value row spanning three cells ('참석자 | name list') sits inside the borderless label/value grid of a minutes head (일시 | value | 장소
    | value), the run of table-shaped rows was broken; the bold label column was grouped on its own and '일시·참석자·작성자' all fell behind the
    values."""

    @pytest.mark.parametrize("last", [("작성자", "박과장", "승인", "김부장"), ("안건", "1. 차세대 시스템 구축 일정 검토")])
    def test_labels_stay_on_their_rows(self, last):
        rows = [("일시", "2025. 3. 10.(월) 14:00~16:00", "장소", "본관 3층 대회의실"),
                ("참석자", "김부장, 이차장, 박과장, 최대리, 정주임 (5명)"), last]

        def draw(pdf, index):
            pdf.setFont(_FONT, 16)
            pdf.drawCentredString(297, 790, "회 의 록")
            for number, row in enumerate(rows):
                top = 750 - number * 24
                pdf.setFont(_FONT, 10)
                for x, text in zip((120, 340, 420), row[1:], strict=False):
                    pdf.drawString(x, top, text)
            for number, row in enumerate(rows):  # draw the bold label column separately, as Chrome does
                pdf.setFont(_FONT, 10)
                pdf.drawString(40, 750 - number * 24, row[0])
            pdf.drawString(40, 660, "논의 내용")

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "일시 2025. 3. 10.(월) 14:00~16:00 장소 본관 3층 대회의실\n참석자 김부장, 이차장, 박과장, 최대리, 정주임 (5명)\n" in text
        assert " ".join(last) in text


class TestShortLabelsWithLongerValues:
    """A layout with short labels on the left (history dates, schedule times, side headings) and wide or multi-line values on the right. When wide
    values made up half of the group or more, or the second line of a value was in smaller type (the speaker), the group was discarded and all the
    labels were read before all the values."""

    @staticmethod
    def _draw_rows(rows, label_size=10.0, value_x=160, pitch=14, gap=8, sizes=(10.0, 10.0)):
        def draw(pdf, index):
            pdf.setFont(_FONT, 14)
            pdf.drawString(60, 790, "추진 경과")
            y = 760
            for label, lines in rows:
                pdf.setFont(_FONT, label_size)
                pdf.drawString(62, y, label)
                for number, line in enumerate(lines):
                    pdf.setFont(_FONT, sizes[min(number, 1)])
                    pdf.drawString(value_x, y, line)
                    y -= pitch
                y -= gap
            pdf.setFont(_FONT, 10)
            pdf.drawString(60, y - 20, "이상의 경과를 바탕으로 다음 단계를 준비한다.")

        return _korean_pdf(draw)

    def test_history_timeline_with_wide_values_keeps_each_date_with_its_entry(self):
        rows = [("2023. 3.", ["현장 실사 및 문제점 도출 (외부 컨설팅사 참여)"]),
                ("2023. 9.", ["경영진 보고 및 추진 방향 확정, 전담 TF 구성(팀장 포함 7명). TF 는 생산기술팀과",
                              "정보전략팀 인원으로 구성하며 매주 진행 상황을 점검한다."]),
                ("2024. 2.", ["시범 라인 선정(사출 3라인)"]),
                ("2024. 6.", ["시범 적용 결과 OEE 9%p 개선 확인, 전사 확대 결정. 확대 적용 범위와 예산은",
                              "하반기 이사회에서 의결한다."])]

        result = convert(self._draw_rows(rows, value_x=150, pitch=15, gap=5), "a.pdf", ConvertOptions(page_markers=False))

        for label, lines in rows:
            assert "\n".join([f"{label} {lines[0]}", *lines[1:]]) in result.text

    def test_program_schedule_with_a_smaller_second_line_keeps_each_time_with_its_session(self):
        rows = [("09:30 - 10:00", ["등록 및 네트워킹"]), ("10:00 - 10:20", ["개회사", "한국제조혁신협회 회장 김혁신"]),
                ("10:20 - 11:00", ["기조연설: 제조 AI 의 현재와 미래", "서울대학교 산업공학과 교수 이연구"]),
                ("11:40 - 13:00", ["점심 식사"]), ("13:00 - 14:30", ["패널 토론", "좌장: 최토론 / 패널: 4인"])]

        result = convert(self._draw_rows(rows, label_size=11, value_x=220, pitch=15, gap=12, sizes=(11, 9)), "a.pdf",
                         ConvertOptions(page_markers=False))

        for label, lines in rows:
            assert "\n".join([f"{label} {lines[0]}", *lines[1:]]) in result.text

    def test_side_headings_stay_before_their_paragraphs(self):
        """A side heading in slightly larger type than the body (12/10) is still grouped when it is on the same row. Known accepted gap: a much
        larger side heading (14/10) is off by more than the row tolerance in its top coordinate and becomes a different row, so the headings come
        first as before (docs/decisions/pdf-rows.md)."""
        rows = [("개요", ["본 프로젝트는 물류센터의 재고 관리 시스템을 클라우드 기반으로 전환하여",
                        "실시간 재고 가시성을 확보하는 것을 목표로 한다. 현재 일 1회 배치",
                        "갱신으로 인해 결품률이 4.2%에 이른다."]),
                ("범위", ["입고, 출고, 재고 실사 세 개 업무를 대상으로 하며, 기존 ERP 와의",
                        "연동 인터페이스 12종을 새로 개발한다. 운송 관리 시스템은 이번 범위에서",
                        "제외한다."]),
                ("일정", ["2025년 1월 착수하여 6월 시범 운영, 9월 전면 적용을 목표로 한다.",
                        "시범 운영은 평택 센터에서 진행한다."])]

        result = convert(self._draw_rows(rows, label_size=12, value_x=170, pitch=15, gap=20), "a.pdf",
                         ConvertOptions(page_markers=False))

        for label, lines in rows:
            assert "\n".join([f"{label} {lines[0]}", *lines[1:]]) in result.text

    def test_line_numbers_beside_wide_lines_are_not_label_value_rows(self):
        """The numbers of a line-numbered document (contract, draft legislation) are not labels — a number is not attached in front of the body
        text on each line and stays separate as before."""
        lines = ["제1조(목적) 이 계약은 갑과 을 사이의 소프트웨어 개발 용역에 관한 권리와 의무를 정한다.",
                 "제2조(정의) 이 계약에서 사용하는 용어의 뜻은 다음과 같다. 다만 따로 정한 것은 그에 따른다.",
                 "제3조(계약 기간) 계약 기간은 계약 체결일부터 2025년 12월 31일까지로 한다.",
                 "제4조(대금) 계약 금액은 금 일억 원으로 하며 부가가치세를 포함한다."]

        def draw(pdf, index):
            pdf.setFont(_FONT, 10)
            for number, line in enumerate(lines):
                y = 760 - number * 30
                pdf.drawString(40, y, f"{(number + 1) * 5:02d}")
                pdf.drawString(80, y, line)
                pdf.drawString(80, y - 15, "계속되는 본문 줄이 여기에 이어진다. 줄 번호는 다섯 줄마다 찍는다.")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert not any(line.startswith(("05 제1조", "10 제2조")) for line in result.text.splitlines())


class TestLabelsCenteredOnTheirValues:
    """In a borderless two-column table whose labels are centred vertically in the cell (valign=middle), a label is not on the same row as the
    first line of its value, so no 'label value' pair was formed. All the labels were read before all the values (Chrome), or one value was placed
    after the wrong label (LibreOffice)."""

    _ROWS = [("지원 대상", ["중소기업 기본법에 따른 중소기업으로서 공고일 현재 사업을 영위하고",
                         "최근 3년간 수출 실적이 있는 기업"]),
             ("제외 대상", ["휴업 또는 폐업 중인 기업, 금융기관 등으로부터 채무불이행으로",
                         "규제 중인 기업, 동일 사업으로 다른 기관의 지원을 이미 받고 있는",
                         "기업"]),
             ("지원 금액", ["기업당 최대 5천만원 이내에서 총사업비의 70% 까지 지원하며,",
                         "나머지 30% 는 기업이 현금으로 부담하여야 합니다"])]

    def _centered(self, pitch, padding):
        def draw(pdf, index):
            pdf.setFont(_FONT, 14)
            pdf.drawString(60, 790, "신청 자격 안내")
            pdf.setFont(_FONT, 10)
            y = 760
            for label, lines in self._ROWS:
                middle = y - pitch * (len(lines) - 1) / 2
                pdf.drawString(62, middle, label)
                for line in lines:
                    pdf.drawString(140, y, line)
                    y -= pitch
                y -= padding
            pdf.drawString(60, y - 20, "자세한 내용은 공고문을 참고하십시오.")

        return _korean_pdf(draw)

    @pytest.mark.parametrize(("pitch", "padding"), [(12, 3), (12, 16)])
    def test_each_label_comes_before_its_own_value(self, pitch, padding):
        result = convert(self._centered(pitch, padding), "a.pdf", ConvertOptions(page_markers=False))

        text = result.text
        for label, lines in self._ROWS:
            assert text.index(label) < text.index(lines[0])
        for (label, _), (_, previous) in zip(self._ROWS[1:], self._ROWS, strict=False):
            assert text.index(previous[-1]) < text.index(label)

    @pytest.mark.parametrize("single", [0, 1, 3])
    def test_value_of_one_line_at_any_place_keeps_each_label_before_its_value(self, single):
        """The label of a one-line value is on the same row as the value line, which is a normal pair. When that pair was the first item, the group
        was rejected on the grounds that the row right above continues the value column, so all three labels were read before all the values (in
        the middle or at the end the group accepted the row and it was fine)."""
        rows = [("목적", ["고용량 전고체 배터리 셀의 양산 공정을 확립하여", "전기차 주행거리를 현재 대비 30% 이상",
                          "늘리는 것을 목표로 한다"]),
                ("기간", ["2026년 1월부터 2028년 12월까지", "총 36개월"]),
                ("예산", ["총 45억원 규모로 정부 출연금 30억원과", "참여 기업 부담금 15억원으로 구성되며",
                          "민간 15억 중 현물은 5억 이내"])]
        rows.insert(single, ("과제명", ["차세대 전고체 배터리 셀 양산 기술 개발"]))

        def draw(pdf, index):
            pdf.setFont(_FONT, 14)
            pdf.drawString(60, 790, "과제 개요")
            pdf.setFont(_FONT, 10)
            y = 760
            for label, lines in rows:
                pdf.drawString(62, y - 12 * (len(lines) - 1) / 2, label)
                for line in lines:
                    pdf.drawString(140, y, line)
                    y -= 12
                y -= 10
            pdf.drawString(60, y - 20, "세부 내용은 붙임을 참고하십시오.")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        text = result.text
        for label, lines in rows:
            assert text.index(label) < text.index(lines[0])
        for (label, _), (_, previous) in zip(rows[1:], rows, strict=False):
            assert text.index(previous[-1]) < text.index(label)

    def test_short_lines_beside_an_evenly_spaced_paragraph_are_not_paired(self):
        """Short lines (margin notes) beside evenly spaced body text are not taken for labels, because there is no gap between value chunks."""
        body = [f"본문 {number}번째 줄은 같은 간격으로 이어지는 문단의 일부이다." for number in range(1, 7)]

        def draw(pdf, index):
            pdf.setFont(_FONT, 10)
            for number, line in enumerate(body):
                pdf.drawString(140, 760 - number * 12, line)
            pdf.drawString(62, 748, "메모 하나")
            pdf.drawString(62, 712, "메모 둘")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "메모 하나 본문" not in result.text and "메모 둘 본문" not in result.text

    def test_label_wrapped_over_two_lines_is_not_split_into_two_labels(self):
        """A label wrapped over two lines ('정성 / 효과') is not two labels — it is not dealt out one line per value line."""
        def draw(pdf, index):
            pdf.setFont(_FONT, 10.5)
            pdf.drawString(62, 760, "정성")
            pdf.drawString(62, 747.3, "효과")
            pdf.setFont(_FONT, 12)
            pdf.drawString(105, 765, "구매 이력 추적 가능, 감사 대응 용이")
            pdf.drawString(105, 743.5, "현업 만족도 향상")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "정성 구매 이력" not in result.text and "효과 현업" not in result.text

    def test_short_lines_in_the_left_column_of_two_column_text_are_not_labels(self):
        """Short lines in the left column of a two-column layout are not taken for labels, because the right column continues below the group (a
        generated two-column document)."""
        def draw(pdf, index):
            pdf.setFont(_FONT, 10)
            y = 760
            for number in range(1, 11):
                pdf.drawString(300, y, f"오른쪽 단 {number}번째 줄은 문단을 이루는 본문이다.")
                y -= 12 + (8 if number in (2, 4) else 0)
            pdf.drawString(62, 754, "[P012] 제목 12")
            pdf.drawString(62, 722, "[P013] 제목 13")
            pdf.drawString(62, 696, "왼쪽 단의 본문 문단이 여기서 다시 시작하여 이어진다.")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "제목 12 오른쪽" not in result.text and "제목 13 오른쪽" not in result.text


class TestLongRunsOfLinesForCentredLabels:
    """Looking for labels centred on value blocks walked from every row of a long paragraph (one value column) to its end,
    and a group of thousands of wrapped value lines gathered its pairs again for every line: both took time with the
    square of the lines (a paragraph of 6,000 lines: 29 seconds)."""

    @staticmethod
    def _rows(shape: str, count: int):
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        lines = []
        for number in range(count):
            top = 20.0 + number * 12
            if shape == "paragraph":
                lines.append(_Line(top=top, bottom=top + 10, x0=100.0, x1=160.0, text=f"line {number}", size=10.0))
            else:  # two labels, and the second value wrapped over all the other lines
                if number < 2:
                    lines.append(_Line(top=top, bottom=top + 10, x0=60.0, x1=90.0, text=f"항목 {number}", size=10.0))
                lines.append(_Line(top=top, bottom=top + 10, x0=200.0, x1=260.0, text=f"내용 {number}", size=10.0))
        return _visual_rows(lines)

    @pytest.mark.timing
    @pytest.mark.parametrize("shape", ["paragraph", "wrapped"])
    def test_label_value_rows_of_thousands_of_lines_take_linear_time(self, shape):
        import time

        from opendockit.extractors._pdf_label_values import _label_value_rows

        count = {"paragraph": 4000, "wrapped": 8000}[shape]
        rows = self._rows(shape, count)

        started = time.perf_counter()
        found = _label_value_rows(rows, 600.0)
        elapsed = time.perf_counter() - started

        assert elapsed < 1.5  # 5.4 and 4.4 seconds before
        if shape == "wrapped":
            assert [len(row) for row in found] == [2, count - 1 + 1]

    @pytest.mark.parametrize("seed", range(6))
    def test_the_kept_walks_give_the_groups_of_the_full_walk(self, seed):
        """`_centered_label_rows` with what it learned kept (`reach`) against the full walk on random rows: labels beside
        value blocks, with offsets, sizes and gaps that make the walk stop at many places."""
        import random

        from opendockit.extractors._pdf_label_values import _centered_label_rows
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        rng = random.Random(seed)
        for _ in range(200):
            lines, top = [], 0.0
            for block in range(rng.randint(1, 8)):
                size, tops = rng.choice([1, 2, 3, 4]), []
                for line in range(size):
                    top += rng.choice([12.0, 12.0, 11.5]) if line else rng.choice([20.0, 24.0, 12.0, 30.0])
                    tops.append(top)
                    x0 = rng.choice([200.0, 200.0, 200.0, 201.0, 205.0])
                    lines.append(_Line(top=top, bottom=top + 10, x0=x0, x1=x0 + rng.choice([60.0, 200.0]),
                                       text=f"값 {block} {line}", size=10.0))
                if rng.random() < 0.9:
                    middle = (tops[0] + tops[-1]) / 2 + rng.choice([0.0, 0.0, 6.0, -6.0, 1.0])
                    x0 = rng.choice([60.0, 60.0, 61.0, 70.0, 210.0])
                    lines.append(_Line(top=middle, bottom=middle + 10, x0=x0, x1=x0 + rng.choice([20.0, 30.0, 160.0]),
                                       text=rng.choice(["성명", "주소", "1", "연락 처"]), size=rng.choice([10.0, 10.0, 12.0])))
            rows = _visual_rows(lines)
            reach: dict = {}
            for index in range(len(rows)):
                assert _centered_label_rows(rows, index, 150.0, reach) == _centered_label_rows(rows, index, 150.0)

    @pytest.mark.timing
    @pytest.mark.parametrize("top_not_a_number", [False, True])
    def test_a_long_table_of_labels_set_on_their_own_rows_takes_linear_time(self, top_not_a_number):
        """A table of entries each a pair and a label over four values set between the second and the third, so the
        label stands on a row of its own: the walk from each row under such a label went to the table's end, and each
        pair of labels looked for its split in every value under it (1,000 entries: 70 seconds). One top that is not a
        number near the end turned the halving off for every start above it. Here 6,000 entries take 0.3 seconds; 3.5
        without the halving (or without the tops that are not numbers put on it), 33 without the tests ending at the
        first that fails, and longer still without the walk kept."""
        import math
        import time

        from opendockit.extractors._pdf_label_values import _label_value_rows
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        count = 6000
        lines, top = [], 100.0
        for number in range(count):
            lines += [_Line(top=top, bottom=top + 10, x0=58.0, x1=100.0, text=f"Label {number}", size=10.0),
                      _Line(top=top, bottom=top + 10, x0=213.0, x1=260.0, text=f"Value {number}", size=10.0)]
            for line in range(4):
                part = top + 16.8 * (line + 1)
                odd = top_not_a_number and number == count - 3 and line == 1
                lines.append(_Line(top=math.nan if odd else part, bottom=part + 10, x0=213.0, x1=260.0, text=f"Part {number} {line}",
                                   size=10.0))
            lines.append(_Line(top=top + 42.0, bottom=top + 52.0, x0=58.0, x1=100.0, text=f"Merged {number}", size=10.0))
            top += 84.0
        rows = _visual_rows(lines)

        started = time.perf_counter()
        _label_value_rows(rows, 612.0)
        elapsed = time.perf_counter() - started

        assert elapsed < 1.5

    @staticmethod
    def _blocks_as_before(values, labels, size):
        """The value blocks as `_centered_label_rows` split them before the splits were looked for by halving and the
        tests ended at the first that fails: each pair of labels tried every value after the last split."""
        from opendockit.extractors._pdf_model import _TABLE_ROW_TOLERANCE as tolerance

        blocks, gaps, start = [], [], 0
        for upper, lower in zip(labels, labels[1:], strict=False):
            middle, below = (upper.top + upper.bottom) / 2, (lower.top + lower.bottom) / 2
            splits = [at for at in range(start + 1, len(values))
                      if values[at - 1].bottom >= middle - tolerance and values[at].top <= below + tolerance]
            if not splits:
                return None
            at = max(splits, key=lambda at: values[at].top - values[at - 1].bottom)
            gaps.append(values[at].top - values[at - 1].bottom)
            blocks.append(values[start:at])
            start = at
        blocks.append(values[start:])
        inner = max((lower.top - upper.bottom for block in blocks for upper, lower in zip(block, block[1:], strict=False)),
                    default=0.0)
        if min(gaps) < inner + size * 0.2:
            return None
        for label, block in zip(labels, blocks, strict=True):
            middle = (block[0].top + block[-1].bottom) / 2
            if abs((label.top + label.bottom) / 2 - middle) > label.height * 0.6 and abs(label.top - block[0].top) > tolerance:
                return None
        return blocks

    @pytest.mark.parametrize("seed", range(4))
    def test_the_blocks_are_those_of_trying_every_value(self, seed):
        """`_centred_blocks` against the split that tried every value, on random runs whose tops may fall back up the
        page (the splits are then not looked for by halving), whose lines may overlap, and whose blocks may be of one
        line until a late one (the gap inside a block is then first known late), from every start in the run."""
        import random

        from opendockit.extractors._pdf_label_values import _centred_blocks, _CentredRun
        from opendockit.extractors._pdf_model import _Line

        rng = random.Random(seed)
        found = 0
        for _ in range(3000):
            rows, top = [], 0.0
            for _ in range(rng.randint(4, 9)):
                top += rng.choice([-20.0, -8.0, 2.0, 4.0, 12.0, 12.0, 14.0, 20.0])
                if rng.random() < 0.6:
                    rows.append([_Line(top=top, bottom=top + rng.choice([10.0, 10.0, 40.0, 2.0]), x0=200.0, x1=260.0,
                                       text="value", size=10.0)])
                else:
                    rows.append([_Line(top=top, bottom=top + 10, x0=60.0, x1=95.0, text="Label", size=10.0)])
            run = _CentredRun(rows, 0, 200.0, 10.0, 150.0)
            for first_label in range(len(run.labels) - 1):
                first_value = next((at for at, row in enumerate(run.value_rows) if row >= run.label_rows[first_label]), None)
                if first_value is None:
                    continue
                want = self._blocks_as_before(run.values[first_value:], run.labels[first_label:], 10.0)
                assert _centred_blocks(run, first_value, first_label, 10.0) == want
                found += want is not None
        assert found > 20

    @pytest.mark.parametrize(("lines", "first_value", "first_label", "sizes"), [
        # tops falling back up the page: halving them for the split stopped before the value it was at
        ([("v", 4, 44), ("v", 8, 48), ("l", 20, 30), ("l", 12, 22), ("v", 24, 34), ("v", 16, 26)], 0, 0, [3, 1]),
        # tops rising from the first value on, not before it: the halving starts at the first value
        ([("v", 20, 22), ("v", 34, 44), ("v", 36, 38), ("l", 16, 26), ("l", 18, 28), ("v", 10, 20), ("v", 22, 24)], 3, 0, [1, 1]),
        # a top that is not a number is not under the one above it: the tops do not rise
        ([("v", 2, 12), ("l", 22, 32), ("v", "nan", 74), ("v", 46, 86), ("v", 58, 68), ("v", "nan", 64), ("l", 42, 52),
          ("v", 44, 54)], 1, 0, [4, 1]),
    ])
    def test_blocks_of_tops_that_do_not_rise_are_split_as_before(self, lines, first_value, first_label, sizes):
        """Where the value tops do not rise down the page, every value after the last split is tried, as before."""
        from opendockit.extractors._pdf_label_values import _centred_blocks, _CentredRun
        from opendockit.extractors._pdf_model import _Line

        rows = [[_Line(top=float(top), bottom=float(bottom), x0=200.0 if kind == "v" else 60.0, x1=260.0 if kind == "v" else 95.0,
                       text="value" if kind == "v" else "Label", size=10.0)] for kind, top, bottom in lines]
        run = _CentredRun(rows, 0, 200.0, 10.0, 150.0)

        blocks = _centred_blocks(run, first_value, first_label, 10.0)

        assert blocks is not None and [len(block) for block in blocks] == sizes
        assert blocks == self._blocks_as_before(run.values[first_value:], run.labels[first_label:], 10.0)

    def test_a_table_under_another_is_found_with_what_was_kept_of_the_first(self):
        """The run kept from the walk of the first table is not that of the second, under a line of other text."""
        from opendockit.extractors._pdf_label_values import _centered_label_rows
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        lines = []
        for table, start in enumerate((100.0, 300.0)):
            for block in range(3):
                top = start + block * 50
                lines += [_Line(top=top + 12 * line, bottom=top + 12 * line + 10, x0=200.0, x1=260.0, text=f"값 {table} {block} {line}",
                                size=10.0) for line in range(3)]
                lines.append(_Line(top=top + 12, bottom=top + 22, x0=60.0, x1=90.0, text=f"항목 {table} {block}", size=10.0))
        lines.append(_Line(top=250.0, bottom=260.0, x0=60.0, x1=400.0, text="A line of other text between the tables", size=10.0))
        rows = _visual_rows(lines)
        second = next(index for index, row in enumerate(rows) if row[0].text == "값 1 0 0")
        reach: dict = {}

        assert _centered_label_rows(rows, 0, 150.0, reach)[0]
        assert _centered_label_rows(rows, second, 150.0, reach) == _centered_label_rows(rows, second, 150.0)
        assert _centered_label_rows(rows, second, 150.0)[0]

    @staticmethod
    def _centred_table(line_above: bool = False):
        """Three blocks of three values, each label centred on its block, and a line at the value column right above the
        table when `line_above`."""
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        lines = [_Line(top=88.0, bottom=98.0, x0=200.0, x1=400.0, text="오른쪽 단의 본문", size=10.0)] if line_above else []
        for block in range(3):
            top = 100.0 + block * 50
            lines += [_Line(top=top + 12 * line, bottom=top + 12 * line + 10, x0=200.0, x1=260.0, text=f"값 {block} {line}",
                            size=10.0) for line in range(3)]
            lines.append(_Line(top=top + 12, bottom=top + 22, x0=60.0, x1=90.0, text=f"항목 {block} 0", size=10.0))
        return _visual_rows(lines)

    def test_a_table_of_centred_labels_is_found(self):
        from opendockit.extractors._pdf_label_values import _centered_label_rows

        found, taken = _centered_label_rows(self._centred_table(), 0, 150.0, {})

        assert [[line.text for line in row] for row in found] == [
            [f"항목 {block} 0", f"값 {block} 0", f"값 {block} 1", f"값 {block} 2"] for block in range(3)]
        assert taken == 9

    def test_a_label_wrapped_onto_two_lines_is_not_two_labels(self):
        """The two lines of a label wrapped beside a value of two lines touch at line spacing ('정성 / 효과'), each a
        little under a line of the value: they are one label, not two each centred on a value of one line."""
        from opendockit.extractors._pdf_label_values import _centered_label_rows
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        def line(top: float, value: bool, text: str) -> _Line:
            return _Line(top=top, bottom=top + 10, x0=200.0 if value else 60.0, x1=260.0 if value else 90.0, text=text, size=10.0)

        rows = _visual_rows([line(100.0, True, "값 하나"), line(112.0, True, "값 둘"), line(150.0, True, "값 셋"),
                             line(103.0, False, "정성"), line(115.0, False, "효과"), line(153.0, False, "비용")])
        apart = _visual_rows([line(100.0, True, "값 하나"), line(124.0, True, "값 둘"), line(150.0, True, "값 셋"),
                              line(103.0, False, "정성"), line(127.0, False, "효과"), line(153.0, False, "비용")])

        assert _centered_label_rows(rows, 0, 150.0, {}) == ([], 0)
        assert _centered_label_rows(rows, 0, 150.0) == ([], 0)  # without the walk ahead of `_may_hold_labels`
        assert _centered_label_rows(apart, 0, 150.0, {})[0]  # the same lines a row apart are three labels

    def test_a_value_column_going_on_above_is_not_a_table(self):
        """A line at the value column right above (the right column of a two-column layout) goes on with it."""
        from opendockit.extractors._pdf_label_values import _centered_label_rows

        rows = self._centred_table(line_above=True)

        assert _centered_label_rows(rows, 1, 150.0, {}) == ([], 0)
        assert _centered_label_rows(rows, 1, 150.0) == ([], 0)

    @pytest.mark.parametrize("seed", range(3))
    def test_labels_are_aligned_as_when_each_is_measured(self, seed):
        """`_CentredRun.aligned_from` against measuring each label from the first, with left edges that are not numbers
        or are infinite, and `touching_from` against looking at each two labels, some at line spacing."""
        import math
        import random

        from opendockit.extractors._pdf_label_values import _CentredRun
        from opendockit.extractors._pdf_model import _TABLE_ROW_TOLERANCE, _Line

        rng = random.Random(seed)
        for _ in range(2000):
            rows = []
            top = 0.0
            for _ in range(rng.randint(2, 6)):
                x0 = rng.choice([60.0, 60.0, 61.0, 57.0, 63.0, 62.5, 57.5, math.nan, math.inf, -math.inf])
                rows.append([_Line(top=top, bottom=top + 10, x0=x0, x1=95.0, text="Label", size=10.0)])
                if rng.random() < 0.7:
                    rows.append([_Line(top=top + 12, bottom=top + 22, x0=200.0, x1=260.0, text="value", size=10.0)])
                top += rng.choice([24.0, 24.0, 12.0, 19.0, 21.0])
            run = _CentredRun(rows, 0, 200.0, 10.0, 150.0)
            for at in range(len(run.labels)):
                edge = run.labels[at].x0
                assert run.aligned_from(at) == (not any(abs(label.x0 - edge) > _TABLE_ROW_TOLERANCE for label in run.labels[at:]))
                after = run.labels[at:]
                assert run.touching_from[at] == any(lower.top - upper.bottom < upper.height
                                                    for upper, lower in zip(after, after[1:], strict=False))


class TestLabelWithAnEdgeThatIsNotANumber:
    """A label whose right edge is NaN is dropped from its own row when the lines of another column are taken out, so the search
    for where its row starts found nothing and `next` raised StopIteration."""

    def test_no_group_instead_of_an_error(self):
        from opendockit.extractors._pdf_label_values import _without_left_block
        from opendockit.extractors._pdf_model import _Line

        row = [_Line(top=0, bottom=10, x0=10, x1=200, text="wide", size=10),
               _Line(top=0, bottom=10, x0=100, x1=float("nan"), text="label", size=10),
               _Line(top=0, bottom=10, x0=300, x1=360, text="value", size=10)]
        below = [_Line(top=12, bottom=22, x0=100, x1=140, text="label 2", size=10),
                 _Line(top=12, bottom=22, x0=300, x1=360, text="value 2", size=10)]

        assert _without_left_block([row, below], 0, 80, 600) is None


class TestNumbersUnderAHeader:
    """A two-column table of names and numbers under a header whose second cell has a unit line beneath it ('CEC of pure
    colloid' over 'cmolc/kg'): the unit line stands in the value column right above the first pair, which was taken for
    a column of text going on, so all the names were read before all the numbers."""

    _PAIRS = [("kaolinite", "10"), ("illite", "30"), ("montmorillonite/smectite", "100"), ("vermiculite", "150"), ("humus", "200")]

    def _page(self, unit: str, values: list[str] | None = None, *, labels: list[str] | None = None, at: float = 270.0) -> str:
        def draw(pdf, index):
            pdf.setFont("Helvetica", 11)
            pdf.drawString(72, 760, "Table 13.4. Typical CEC of various soil colloids.")
            pdf.drawString(72, 735, "Mineral or colloid type")
            pdf.drawString(at, 735, "CEC of pure colloid")
            pdf.drawString(at, 718, unit)
            names = labels or [name for name, _ in self._PAIRS]
            for number, (name, value) in enumerate(zip(names, values or [v for _, v in self._PAIRS], strict=True)):
                pdf.drawString(72, 701 - number * 17, name)
                pdf.drawString(at, 701 - number * 17, value)
            pdf.drawString(72, 590, "As an example of the mineralogy method, consider a soil with 30% clay.")

        return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

    def test_each_name_keeps_its_number(self):
        text = self._page("cmolc/kg")

        for name, value in self._PAIRS:
            assert f"{name} {value}" in text

    def test_the_tick_labels_of_two_axes_are_not_paired(self):
        """Numbers beside numbers are the labels of a chart's two axes, not items and their values. The axes are close
        enough for the distance test to let them pass: only the word test keeps them apart."""
        left = ["10", "20", "30", "40", "50"]
        text = self._page("Percent", None, labels=left, at=150.0)

        assert not any(f"{label} {value}" in text for label, (_, value) in zip(left, self._PAIRS, strict=True))

    def test_a_column_of_words_under_the_header_stays_as_it_was(self):
        """Values that are not numbers prove no table: the line above in their column may be a column of text going on."""
        words = ["low", "medium", "high", "higher", "highest"]
        text = self._page("cmolc/kg", words)

        assert not any(f"{name} {word}" in text for (name, _), word in zip(self._PAIRS, words, strict=True))


class TestIndentedItemsOfAStatement:
    """A profit and loss statement: items indented by level ('Income' over 'Event Registration' over 'Total Income') and
    one column of right-aligned amounts. Only page numbers were allowed an indented item, so the pairs broke at every
    level and the amounts came out away from their items."""

    _ROWS = [(201, "Ordinary Income/Expense", None), (218, "Income", None), (235, "Event Registration", "$3,724.00"),
             (218, "Total Income", "$3,724.00"), (218, "Expense", None), (235, "Banking Fees", None),
             (252, "Paypal Fees", "$79.04"), (235, "Total Banking Fees", "$79.04"), (235, "Travel", "$163.20"),
             (218, "Total Expense", "$242.24")]

    def _page(self, rows) -> str:
        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            pdf.drawString(200, 770, "Profit and Loss, 2015")
            for number, (left, item, amount) in enumerate(rows):
                y = 740 - number * 14.5
                pdf.drawString(left, y, item)
                if amount:
                    pdf.drawRightString(416, y, amount)
            pdf.drawString(72, 560, "Prepared by the treasurer from the bank statements of the year.")

        return convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

    def test_each_item_keeps_its_amount(self):
        text = self._page(self._ROWS)

        for _, item, amount in self._ROWS:
            if amount:
                assert f"{item} {amount}" in text

    def test_an_indented_number_beside_an_amount_is_not_an_item(self):
        """Indented items are paired with an amount only when they hold a word: a number there ('2019') is a value."""
        rows = [(left, "2019" if item == "Total Income" else item, amount) for left, item, amount in self._ROWS]
        text = self._page(rows)

        assert "2019 $3,724.00" not in text

    @pytest.mark.timing
    def test_indented_items_among_wide_values_take_linear_time(self):
        """Items at two levels with amounts, then rows with wide values of words: the indented items carried a group to
        the end of the page, it was refused for its wide values and searched again from every row (8,000 rows: 12.7
        seconds)."""
        import time

        from opendockit.extractors._pdf_label_values import _label_value_rows
        from opendockit.extractors._pdf_model import _Line

        rows, top = [], 0.0
        for number in range(8000):
            level = number % 5
            if level < 2:
                rows.append([_Line(top=top, bottom=top + 10, x0=72.0 + 20 * level, x1=130.0, text=f"Item {number}", size=10.0),
                             _Line(top=top, bottom=top + 10, x0=480.0, x1=520.0, text=f"{level + 1},000.00", size=10.0)])
            else:
                rows.append([_Line(top=top, bottom=top + 10, x0=72.0, x1=130.0, text=f"Note {number}", size=10.0),
                             _Line(top=top, bottom=top + 10, x0=180.0, x1=520.0, text="a long value of words that fills the cell",
                                   size=10.0)])
            top += 14

        started = time.perf_counter()
        _label_value_rows(rows, 595.0)

        assert time.perf_counter() - started < 1.5

    def test_words_at_the_right_edge_are_not_paired_across_levels(self):
        """Values that are words prove nothing: indented items do not join them as before."""
        rows = [(left, item, "see note" if amount else None) for left, item, amount in self._ROWS]
        text = self._page(rows)

        assert "Total Income see note" not in text


class TestRowsOutOfStep:
    """A borderless two-column table from Word or LibreOffice whose rows are out of step: a label vertically centred beside
    a value of two lines, a label of two lines beside a value of one, and a label cell over two rows beside two values
    (txtai's document.pdf). The pairs at one height broke into pieces between those rows, each piece was turned down
    because the value column went on above or below it, and every label was read before every value; the two heads
    of the table became headings."""

    # (label lines, value lines, where the shorter side sits: "top" or "middle", space under the row); no label is the
    # second row of a label cell over two rows
    _MODELS = [(["Embeddings"], ["all-MiniLM-L6-v2"], "top"), ([], ["E5-base-v2"], "top"),
               (["Image Captions"], ["BLIP"], "top"), (["Labels - Zero Shot"], ["BART-Large-MNLI"], "top"),
               (["Labels - Fixed"], ["Fine-tune with training", "pipeline"], "middle"),
               (["Large Language Model", "(LLM)"], ["Flan T5 XL"], "middle"), ([], ["Mistral 7B OpenOrca"], "top"),
               (["Summarization"], ["DistilBART"], "top"), (["Text-to-Speech"], ["ESPnet JETS"], "top"),
               (["Transcription"], ["Whisper"], "top"), (["Translation"], ["OPUS Model Series"], "top")]
    _NOTEBOOKS = [(["Notebook"], ["Description"], "top"),
                  (["Introducing txtai"], ["Overview of the functionality provided by txtai"], "top"),
                  (["Similarity search with", "images"], ["Embed images and text into the same space for search"], "middle"),
                  (["Build a QA database"], ["Question matching with semantic search"], "top"),
                  (["Semantic Graphs"], ["Explore topics, data connectivity and run network analysis"], "top")]
    _PITCH = 14.1  # 12pt lines inside a cell; rows are 2.7pt further apart (`_PADDING`)
    _PADDING = 2.7

    @classmethod
    def _draw(cls, rows, heads=None, under=None):
        """A page with a heading, a line, the table (12pt, label column at 58pt, value column at 213pt) and a line under
        it; `under(pdf, y)` draws more right under the table."""
        def draw(pdf, index):
            pdf.setFont("Helvetica-Bold", 16)
            pdf.drawString(57, 780, "Model guide")
            pdf.setFont("Helvetica", 12)
            pdf.drawString(57, 755, "The following shows a list of suggested models.")
            y = 725.0
            if heads:
                pdf.setFont("Helvetica-Bold", 12)
                pdf.drawCentredString(110, y, heads[0])
                pdf.drawCentredString(290, y, heads[1])
                pdf.setFont("Helvetica", 12)
                y -= cls._PITCH + cls._PADDING
            for labels, values, place, *space in rows:
                height = max(len(labels), len(values))
                for left, lines in ((58, labels), (213, values)):
                    shift = (height - len(lines)) * cls._PITCH / 2 if place == "middle" else 0
                    for number, line in enumerate(lines):
                        pdf.drawString(left, y - shift - number * cls._PITCH, line)
                y -= height * cls._PITCH + (space[0] if space else cls._PADDING)
            if under:
                under(pdf, y)
            pdf.drawString(57, y - 60, "See the documentation for more models.")

        return _korean_pdf(draw)

    @staticmethod
    def _text(data):
        return convert(data, "a.pdf", ConvertOptions(page_markers=False)).text

    @classmethod
    def _without_bands(cls, monkeypatch, data):
        """The text of `data` as it is read with no bands looked for."""
        import opendockit.extractors._pdf_label_values as module

        with monkeypatch.context() as patch:
            patch.setattr(module, "_banded_label_rows", lambda rows, index, *rest: ([], 0, index + 1))
            return cls._text(data)

    @staticmethod
    def _assert_in_order(text, rows):
        """Each label before its first value, and every value before the next label."""
        place = 0
        for labels, values, *_ in rows:
            for line in [*labels, *values]:
                place = text.index(line, place)

    def test_each_label_comes_before_its_values(self):
        text = self._text(self._draw(self._MODELS, heads=("Component", "Model(s)")))

        self._assert_in_order(text, self._MODELS)
        assert "Embeddings all-MiniLM-L6-v2" in text and "Labels - Fixed Fine-tune with training" in text

    def test_the_heads_of_the_table_are_a_row_and_not_headings(self):
        text = self._text(self._draw(self._MODELS, heads=("Component", "Model(s)")))

        assert "Component Model(s)" in text
        assert "# Component" not in text and "# Model(s)" not in text

    def test_a_label_of_two_lines_beside_a_value_of_one(self):
        text = self._text(self._draw(self._NOTEBOOKS))

        self._assert_in_order(text, self._NOTEBOOKS)
        assert "Build a QA database Question matching" in text

    def test_rows_all_at_one_height_are_left_to_the_ordinary_pairs(self, monkeypatch):
        """Labels of three words do not take a wrapped value (`_short_label`, a recorded decision against two columns of
        short lines): with no row out of step the bands do not join them either."""
        rows = [(["Primary contact name"], ["Jane Doe, head of the research office", "and the data team"], "top"),
                (["Secondary contact name"], ["John Roe"], "top"),
                (["Office street address"], ["12 Harbour Road, Northfield", "Building C, second floor"], "top"),
                (["Main telephone number"], ["+1 555 0100"], "top")]
        data = self._draw(rows)

        assert self._text(data) == self._without_bands(monkeypatch, data)

    def test_a_long_label_at_the_top_of_two_rows_comes_before_both_values(self):
        """Word and LibreOffice set a cell at the top unless told otherwise. A label of three words at the top of a cell
        over two rows, every row in step: the ordinary pairs did not give it its second value (`_short_label`), the bands
        left the table to them as no row was out of step, and every label came before every value. It is read as the
        same table with a short label."""
        rows = [(["Embeddings"], ["all-MiniLM-L6-v2"], "top"), (["Labels - Fixed"], ["Fine-tune with training", "pipeline"], "top"),
                (["Image Captions"], ["BLIP"], "top"), (["Large Language Model"], ["Flan T5 XL"], "top"),
                ([], ["Mistral 7B OpenOrca"], "top"), (["Summarization"], ["DistilBART"], "top"),
                (["Translation"], ["OPUS Model Series"], "top")]
        short = [(["LLM"] if labels == ["Large Language Model"] else labels, values, place) for labels, values, place in rows]
        text = self._text(self._draw(rows))

        self._assert_in_order(text, rows)
        assert "Large Language Model Flan T5 XL\nMistral 7B OpenOrca" in text
        assert text == self._text(self._draw(short)).replace("LLM", "Large Language Model")

    @pytest.mark.parametrize("shape", ["list at its own spacing", "margin notes"])
    def test_evenly_spaced_lines_beside_lines_between_them_are_not_a_table(self, monkeypatch, shape):
        """A list at one and a half times the spacing of the text beside it, or notes in the margin of a body of evenly
        spaced lines, one of them between two lines: every other line of the left stands between two of the right as a
        label centred over two rows would, but with no value of two lines nothing measures the spacing inside a cell,
        and the lines are read as two columns (`_band_cells`)."""
        body = ["The committee met on the", "first day of the month and", "agreed the budget for the", "year ahead, with a reserve",
                "for the roof repairs that", "were put off last winter.", "The minutes were read out", "and the members signed them."]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 12)
            if shape == "margin notes":
                for number, line in enumerate(body):
                    pdf.drawString(213, 740 - number * 14.4, line)
                for note, row in (("Budget", 0), ("Reserve", 1), ("Roof repairs", 3.5), ("Minutes", 5), ("Members", 6), ("Sent", 7)):
                    pdf.drawString(58, 740 - row * 14.4, note)
            else:
                for number in range(12):
                    pdf.drawString(213, 740 - number * 14.4, f"Line {number} of the column on the right")
                for number in range(8):
                    pdf.drawString(58, 740 - number * 21.6, f"Point {number} here")
            pdf.drawString(57, 500, "End of the page.")

        data = _korean_pdf(draw)

        assert self._text(data) == self._without_bands(monkeypatch, data)
    def test_a_label_of_two_lines_at_the_top_comes_whole_before_its_value(self):
        """Every row in step, one label of two lines beside a value of one: the ordinary pairs took its second line for a
        label with no value, and the label was cut by its value ('Large Language Flan T5 XL' over 'Model')."""
        rows = [(["Embeddings"], ["all-MiniLM-L6-v2"], "top"), (["Image Captions"], ["BLIP"], "top"),
                (["Large Language", "Model"], ["Flan T5 XL"], "top"), (["Summarization"], ["DistilBART"], "top"),
                (["Translation"], ["OPUS Model Series"], "top")]
        text = self._text(self._draw(rows))

        self._assert_in_order(text, rows)
        assert "Large Language\nModel Flan T5 XL" in text

    def test_lines_without_space_between_rows_are_not_cells(self, monkeypatch):
        """Two rows with no space between them look like one cell holding two pairs: the lines are left as they are."""
        rows = [(["Alpha"], ["one"], "top", 0.0), (["Bravo"], ["two"], "top"), (["Charlie"], ["three", "and a half"], "middle"),
                (["Delta"], ["four"], "top"), (["Echo"], ["five"], "top")]
        data = self._draw(rows)

        assert self._text(data) == self._without_bands(monkeypatch, data)

    def test_a_value_line_set_a_little_apart_is_not_the_next_rows_value(self, monkeypatch):
        """Labels at the top of their rows, an empty line between rows but two, and the last line of the upper of those
        two a point lower than the line spacing: that line and the value of the next row looked like one cell beside the
        next label, which was then out of step, and the line went to it (a safety data sheet)."""
        rows = [("Full text:", ["R11 Highly flammable", "R36 Irritating to eyes", "R38 Irritating to skin"]),
                ("EC Directives:", ["Framework Waste Directive", "Waste Oil Directive"]),
                ("Statutory Instruments:", ["Consumer Protection Act 1987", "Environmental Protection Act 1990",
                                            "The Hazardous Waste Regulations 2005"]),
                ("Approved Codes of Practice:", ["Waste Management. The Duty of Care."]),
                ("Guidance Notes:", ["Prevention of dermatitis at work", "Workplace exposure limits"])]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 9)
            y = 700.0
            for label, values in rows:
                pdf.drawString(72, y, label)
                for number, line in enumerate(values):
                    late = 1.0 if line.startswith("The Hazardous") else 0.0
                    pdf.drawString(216, y - number * 10.35 - late, line)
                # an empty line under each row but the third, whose last line is a point low
                y -= (len(values) + (0 if label.startswith("Statutory") else 1)) * 10.35 + (1.0 if label.startswith("Statutory") else 0.0)

        data = _korean_pdf(draw)
        text = self._text(data)

        assert "Approved Codes of Practice: The Hazardous" not in text
        assert text == self._without_bands(monkeypatch, data)

    def test_a_value_beside_two_labels_is_not_split_between_them(self, monkeypatch):
        """A value of three lines with a label at its first line and another beside its last two: not a table of bands."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 12)
            y = 725.0
            for label, value in (("Alpha", "one"), ("Bravo", "two")):
                pdf.drawString(58, y, label)
                pdf.drawString(213, y, value)
                y -= self._PITCH + self._PADDING
            pdf.drawString(58, y, "Charlie")
            pdf.drawString(58, y - 1.5 * self._PITCH, "Delta")
            for number in range(3):
                pdf.drawString(213, y - number * self._PITCH, f"line {number + 1} of one value")
            y -= 3 * self._PITCH + self._PADDING
            pdf.drawString(58, y - self._PITCH / 2, "Echo")
            pdf.drawString(213, y, "five")
            pdf.drawString(213, y - self._PITCH, "and a half")
            y -= 2 * self._PITCH + self._PADDING
            pdf.drawString(58, y, "Foxtrot")
            pdf.drawString(213, y, "six")

        data = _korean_pdf(draw)

        assert self._text(data) == self._without_bands(monkeypatch, data)

    def test_a_value_column_going_on_under_the_table_is_two_columns_of_text(self, monkeypatch):
        """A line of another size in the value column right under the group: the right column goes on."""
        def under(pdf, y):
            pdf.setFont("Helvetica-Bold", 14)
            pdf.drawString(213, y - 12, "Right column heading")
            pdf.setFont("Helvetica", 12)

        data = self._draw(self._NOTEBOOKS, under=under)

        assert self._text(data) == self._without_bands(monkeypatch, data)

    def test_a_column_of_text_beside_a_list_of_points_is_not_a_table(self, monkeypatch):
        """A flyer: points of one or two lines on the left, and on the right a heading over text at an even spacing of
        its own, some of whose lines stand level with a point. The first line level with a point is the second line of
        the first point, so the row above the group holds only that point's first line, and the heading over the right
        column stood above it, out of reach of a look at the one row above. With the second point 2pt higher, no point is
        in the middle of the text lines from one of its own (`_centred_from`), and only that look keeps them apart."""
        for second in (683.1, 681.1):
            self._assert_list_beside_text_is_not_a_table(monkeypatch, second)

    def _assert_list_beside_text_is_not_a_table(self, monkeypatch, second):
        points = [(636.7, ["Instant report after", "completed measurement"]), (second, ["System scalable for all", "ranges of monopiles"]),
                  (729.4, ["GPS Location registration"]), (760.3, ["Reliable in all weather", "conditions"])]
        text = ["A camera system on top of the Flange", "Measurement Tool assists the operator during",
                "positioning of the Flange Measurement Tool on", "top of the monopile. It will also allow the user",
                "to determine the north line of the monopile. The", "camera system will save the video of the work",
                "to evaluate potential deviations or failures."]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 11)
            for top, lines in points:
                for number, line in enumerate(lines):
                    pdf.drawString(80.5, 1400 - top - number * 15.5, line)
            pdf.setFont("Helvetica-Bold", 14)
            pdf.drawString(313.2, 1400 - 632.7, "Handling tools for placing")
            pdf.setFont("Helvetica", 11.5)
            for number, line in enumerate(text):
                pdf.drawString(313.2, 1400 - 652.6 - number * 18.0, line)

        data = _korean_pdf(draw)
        read = self._text(data)

        assert "completed measurement A camera" not in read
        assert read == self._without_bands(monkeypatch, data)

    def test_values_mostly_wider_than_half_the_page_are_not_bands(self, monkeypatch):
        rows = [(labels, [f"{line}, written out at length so that it runs past the middle"], place)
                for labels, (line, *_), place in self._NOTEBOOKS]
        data = self._draw(rows)

        assert self._text(data) == self._without_bands(monkeypatch, data)

    def test_a_long_run_of_pairs_is_walked_once(self, monkeypatch):
        """A walk that gives no group is not started again from each of its rows, which the ordinary pairs pass one by
        one when their values are wide (time with the square of the rows)."""
        import opendockit.extractors._pdf_label_values as module
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        lines = []
        for number in range(3000):
            top = 20.0 + number * 14
            lines += [_Line(top=top, bottom=top + 10, x0=60.0, x1=110.0, text=f"Label {number}", size=10.0),
                      _Line(top=top, bottom=top + 10, x0=200.0, x1=560.0, text=f"A wide value {number}", size=10.0)]
        walks = []
        walk = module._band_walk
        monkeypatch.setattr(module, "_band_walk", lambda *arguments: walks.append(1) or walk(*arguments))

        module._label_value_rows(_visual_rows(lines), 600.0)

        assert len(walks) == 1

    def test_a_pair_of_lines_without_width_at_one_place_is_not_two_columns(self):
        """Text drawn hidden, a label and its value both of no width at one place (a TeX paper and a PowerPoint export):
        both lines are at the value column, so no line is a label, and the cells of the labels were looked up in an empty
        list; the whole document was refused as corrupted. The pair is turned down before any walk."""
        from opendockit.extractors._pdf_label_values import _banded_label_rows, _label_value_rows
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        hidden = [_Line(top=541.0, bottom=550.0, x0=375.9, x1=375.9, text="(cid:79)", size=9.0),
                  _Line(top=541.0, bottom=550.0, x0=375.9, x1=375.9, text="(cid:79)", size=9.0)]
        code = [_Line(top=71.2, bottom=81.2, x0=45.4, x1=45.4, text="Copyrightcode", size=10.0),
                _Line(top=71.2, bottom=81.2, x0=45.4, x1=45.4, text=":", size=10.0),
                _Line(top=86.2, bottom=96.2, x0=45.4, x1=45.4, text="5c174badef38260", size=10.0)]

        for lines in (hidden, code):
            rows = _visual_rows(lines)
            assert _banded_label_rows(rows, 0, 153.0, 612.0, []) == ([], 0, 1)
            assert _label_value_rows(rows, 612.0) == []

    # Four rows, the third a label centred beside a value of two lines, as lines (12pt, columns at 58pt and 213pt)
    _GROUP = [(["Alpha label"], ["one"], "top"), (["Beta label"], ["two"], "top"),
              (["Gamma label"], ["three", "four"], "middle"), (["Delta label"], ["five"], "top")]

    @classmethod
    def _rows(cls, spec):
        """The rows of `spec` (as `_draw` takes them) built from lines, 6pt a character."""
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        lines, top = [], 100.0
        for labels, values, place, *space in spec:
            height = max(len(labels), len(values))
            for left, side in ((58.0, labels), (213.0, values)):
                shift = (height - len(side)) * cls._PITCH / 2 if place == "middle" else 0
                for number, text in enumerate(side):
                    line_top = top + shift + number * cls._PITCH
                    lines.append(_Line(top=line_top, bottom=line_top + 12, x0=left, x1=left + 6 * len(text), text=text, size=12.0))
            top += height * cls._PITCH + (space[0] if space else cls._PADDING)
        return _visual_rows(lines)

    @staticmethod
    def _banded(rows, page_width=612.0):
        """The rows of the group `_banded_label_rows` finds from the first row, as text."""
        from opendockit.extractors._pdf_label_values import _banded_label_rows

        found, _, _ = _banded_label_rows(rows, 0, page_width * 0.25, page_width, [])
        return [" / ".join(line.text for line in row) for row in found]

    def test_the_rows_of_lines_out_of_step_are_found(self):
        assert self._banded(self._rows(self._GROUP)) == ["Alpha label / one", "Beta label / two",
                                                         "Gamma label / three / four", "Delta label / five"]

    def test_columns_more_than_a_fifth_of_the_page_apart_are_not_a_table(self):
        """89pt between the columns: close on a page 612pt wide, not on one 400pt wide (`_LABEL_GAP_RATIO`)."""
        assert self._banded(self._rows(self._GROUP), page_width=400.0) == []

    def test_a_first_label_without_a_word_does_not_start_a_table(self):
        """A column of numbers beside text numbers its lines."""
        spec = [(["1.1.1.1.1"], ["one"], "top"), *self._GROUP[1:]]

        assert self._banded(self._rows(spec)) == []

    def test_one_pair_at_one_height_is_not_enough(self):
        spec = [self._GROUP[0], *((labels, ["first line", "second line"], "middle") for labels, *_ in self._GROUP[1:])]

        assert self._banded(self._rows(spec)) == []

    def test_a_walk_ends_at_a_space_of_more_than_two_and_a_half_lines(self):
        from opendockit.extractors._pdf_label_values import _band_walk

        rows = self._rows([*self._GROUP[:-1], (*self._GROUP[-1], 40.0), *self._GROUP])
        label, value = rows[0]

        assert _band_walk(rows, 0, label, value, 153.0) == 6

    def test_a_label_wider_than_a_cell_ends_the_walk(self):
        from opendockit.extractors._pdf_label_values import _band_walk

        rows = self._rows(self._GROUP)
        label, value = rows[0]

        assert _band_walk(rows, 0, label, value, 153.0) == 6
        assert _band_walk(rows, 0, label, value, 60.0) == 0

    def test_a_line_of_another_size_ends_the_walk(self):
        import dataclasses

        from opendockit.extractors._pdf_label_values import _band_walk

        rows = self._rows(self._GROUP)
        rows[2][0] = dataclasses.replace(rows[2][0], size=9.0)
        label, value = rows[0]

        assert _band_walk(rows, 0, label, value, 153.0) == 2

    def test_a_line_whose_bottom_is_above_its_top_ends_the_walk(self):
        """The bottoms of the label cells then rise down the page, as the halving in `_band_cells` needs."""
        import dataclasses

        from opendockit.extractors._pdf_label_values import _band_walk

        rows = self._rows(self._GROUP)
        rows[1][1] = dataclasses.replace(rows[1][1], bottom=rows[1][1].top - 50)  # a value: the space above is not measured by it
        label, value = rows[0]

        assert _band_walk(rows, 0, label, value, 153.0) == 1

    def test_labels_after_the_last_value_are_left_out(self):
        rows = self._rows([*self._GROUP, (["Epsilon label"], [], "top")])

        assert self._banded(rows)[-1] == "Delta label / five"

    def test_a_label_takes_one_value_with_no_label_beside_it(self):
        """A label over two rows takes the value under its own; a third value under it is not a row of a table."""
        second = [*self._GROUP[:2], ([], ["two more"], "top"), *self._GROUP[2:]]
        third = [*self._GROUP[:2], ([], ["two more"], "top"), ([], ["and more"], "top"), *self._GROUP[2:]]

        assert self._banded(self._rows(second))[1] == "Beta label / two / two more"
        assert self._banded(self._rows(third)) == []

    def test_a_label_over_two_rows_is_taken_with_every_row_in_step(self):
        """Every label at the top of its cell: with one over two rows the bands take the table (the ordinary pairs give the
        second value to a short label only), with none they leave it to the pairs. (A value of two lines right under the
        label over two rows would stand its label in the middle of the run from the second value, `_centred_from`.)"""
        step = [(["Alpha label"], ["one", "and a half"], "top"), (["Beta label"], ["two"], "top"),
                (["Gamma label"], ["three"], "top"), (["Delta label"], ["five"], "top")]
        over = [*step[:2], ([], ["two more"], "top"), *step[2:]]

        assert self._banded(self._rows(over)) == ["Alpha label / one / and a half", "Beta label / two / two more",
                                                  "Gamma label / three", "Delta label / five"]
        assert self._banded(self._rows(step)) == []

    @classmethod
    def _spaced(cls, labels, values=("one", "two", "three", "four", "five")):
        """Rows of value lines one row apart (no cell of two lines) and `labels` (text, row number where it stands:
        x.5 is centred between two rows), as lines."""
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        step = cls._PITCH + cls._PADDING
        lines = [_Line(top=100 + row * step, bottom=112 + row * step, x0=213.0, x1=213.0 + 6 * len(text), text=text, size=12.0)
                 for row, text in enumerate(values)]
        lines += [_Line(top=100 + row * step, bottom=112 + row * step, x0=58.0, x1=58.0 + 6 * len(text), text=text, size=12.0)
                  for text, row in labels]
        return _visual_rows(lines)

    def test_a_centred_label_over_two_rows_of_a_table_with_no_wrapped_cell_is_not_taken(self):
        """Every value one line and one row apart: the line spacing inside a cell cannot be measured, the values are taken
        as one cell holding every pair, and the group is not taken. Taking each line as a cell of its own read this
        table, but it read as well a list at one and a half times the spacing of the text beside it, or notes in a margin,
        whose lines are these (decision row)."""
        rows = self._spaced([("Alpha label", 0), ("Beta label", 1), ("Gamma label", 2.5), ("Delta label", 4)])

        assert self._banded(rows) == []

    def test_a_label_of_two_lines_centred_over_two_rows_is_one_cell(self):
        """The two lines of the label are nearer than the values are: they measure the spacing inside a cell, and the
        label is one cell, not two labels of a row each ('Gamma label / three', 'continued / four'). (Its second line is
        level with a value, and the group is not taken: a pair at one height starts its cells.)"""
        step = self._PITCH + self._PADDING
        top = 2.5 + (6 - (self._PITCH + 12) / 2) / step  # the label's two lines centred on rows 2 and 3
        rows = self._spaced([("Alpha label", 0), ("Beta label", 1), ("Gamma label", top), ("continued", top + self._PITCH / step),
                             ("Delta label", 4.5)], values=("one", "two", "three", "four", "five", "six"))

        assert not any(row.startswith(("Gamma label / three", "continued")) for row in self._banded(rows))
    def test_a_label_of_two_lines_is_taken_with_every_row_in_step(self):
        """Every label at the top of its cell, one of two lines: the bands take the table; with every label of one line
        they leave it to the pairs."""
        step = [(["Alpha label"], ["one"], "top"), (["Beta label", "goes on"], ["two"], "top"), (["Gamma label"], ["three"], "top"),
                (["Delta label"], ["four"], "top")]
        single = [(labels[:1], values, place) for labels, values, place in step]

        assert self._banded(self._rows(step)) == ["Alpha label / one", "Beta label / goes on / two", "Gamma label / three",
                                                  "Delta label / four"]
        assert self._banded(self._rows(single)) == []

    def test_a_note_under_the_last_label_is_not_its_second_line(self):
        """A note at line spacing under the last label is the same lines as a label of two lines there: with no other label
        of two lines the table is left to the pairs, and the value is not put after the note."""
        rows = self._rows([(["Name"], ["John Smith"], "top"), (["Company"], ["Acme Ltd."], "top"),
                           (["Phone", "* Required fields"], ["555 0101"], "top")])

        assert self._banded(rows) == []

    def test_a_label_beside_more_than_two_values_does_not_make_a_table_in_step(self):
        """A left line set tight over three right lines: a paragraph of a column of short lines whose start stands level
        with a line on the right, not a label of a table."""
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        def line(top, x, text):
            return _Line(top=top, bottom=top + 12, x0=x, x1=x + 6 * len(text), text=text, size=12.0)

        step = self._PITCH + self._PADDING
        lines = [line(100, 58, "Alpha label"), line(100, 213, "one"), line(100 + step, 58, "Beta label"),
                 line(100 + step + self._PITCH, 58, "goes on"), line(100 + step, 213, "two")]
        top = 100 + step + 2 * self._PITCH + self._PADDING
        lines += [line(top + number * self._PITCH, 58, f"left line {number}") for number in range(4)]
        lines += [line(top + number * step, 213, f"right line {number}") for number in range(3)]

        assert self._banded(_visual_rows(lines)) == []

    def test_a_value_under_the_last_label_is_not_of_the_table(self):
        """A note at the value column under a form: the value column goes on, and the note was the last label's."""
        rows = self._rows([*self._GROUP[:-1], (*self._GROUP[-1], 10.0), ([], ["A note under the form"], "top")])

        assert self._banded(rows) == []

    def test_a_header_row_taken_already_is_not_taken_again(self):
        from opendockit.extractors._pdf_label_values import _band_header

        rows = self._rows([(["Head"], ["Heads"], "top"), *self._GROUP])
        label, value = rows[1]

        assert _band_header(rows, 1, label, value, []) == rows[0]
        assert _band_header(rows, 1, label, value, list(rows[0])) == []

    def test_paragraphs_beside_a_list_going_on_under_it_are_not_a_table(self, monkeypatch):
        """Three points on the left, and paragraphs on the right going on past the last: the last point took every
        paragraph under it."""
        def draw(pdf, index):
            pdf.setFont("Helvetica", 11)
            for text, top in (("Fast setup", 100), ("Low cost", 160), ("Open source", 250)):
                pdf.drawString(72, 742 - top, text)
            tops = [100, 160, 196, 243, 290, 330, 370, 410]
            for number, top in enumerate(tops):
                count = 3 if number % 2 == 0 else 2
                if number < len(tops) - 1:
                    count = min(count, int((tops[number + 1] - top - 10) // 14) + 1)
                for line in range(count):
                    pdf.drawString(200, 742 - top - 14 * line, f"Paragraph {number} line {line} explains a thing.")

        data = _korean_pdf(draw)

        assert self._text(data) == self._without_bands(monkeypatch, data)

    def test_lines_of_any_shape_are_read_without_an_error(self):
        """Lines of no width, no height, at one place or overlapping, in and out of two columns: the walk takes them or
        turns them down, and never fails (5,744 of 40,000 such pages failed before the case above)."""
        import random

        from opendockit.extractors._pdf_label_values import _label_value_rows
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        rng = random.Random(1)
        for _ in range(4_000):
            lines, top = [], 20.0
            places = [rng.choice([45.0, 58.0, 100.0, 213.0, 375.9]) for _ in range(3)]
            for _ in range(rng.randint(1, 30)):
                height = rng.choice([9.0, 10.0, 12.0])
                for _ in range(rng.choice([1, 2, 2, 2, 3])):
                    x0 = rng.choice([*places, rng.uniform(0, 500)])
                    line_top = top + rng.choice([0.0, 0.0, 0.0, 1.0, -3.0, 6.0])
                    lines.append(_Line(top=line_top, bottom=line_top + rng.choice([height, height, 0.0, height * 2]), x0=x0,
                                       x1=x0 + rng.choice([0.0, 0.0, 5.0, 40.0, 120.0, rng.uniform(0, 400)]),
                                       text=rng.choice(["Label", "value text", "(cid:79)", ":", "1", "Ab cd"]),
                                       size=rng.choice([height, height, height, height + 2])))
                top += rng.choice([0.0, 2.0, 10.0, 12.0, 14.0, 24.0, rng.uniform(-5, 40)])

            _label_value_rows(_visual_rows(lines), rng.choice([300.0, 600.0]))

    @pytest.mark.timing
    def test_a_table_of_thousands_of_bands_takes_linear_time(self):
        """Trying every value cell against every label cell, as first written, took 6 seconds for 12,000 rows."""
        import time

        from opendockit.extractors._pdf_label_values import _label_value_rows
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        lines, top = [], 20.0
        for number in range(12000):
            if number % 3 == 2:  # a label centred beside a value of two lines
                lines += [_Line(top=top + 7, bottom=top + 19, x0=58.0, x1=120.0, text=f"Label {number}", size=12.0),
                          _Line(top=top, bottom=top + 12, x0=213.0, x1=300.0, text=f"Value {number}", size=12.0),
                          _Line(top=top + 14.1, bottom=top + 26.1, x0=213.0, x1=260.0, text=f"and more {number}", size=12.0)]
                top += 2 * 14.1 + 2.7
            else:
                lines += [_Line(top=top, bottom=top + 12, x0=58.0, x1=120.0, text=f"Label {number}", size=12.0),
                          _Line(top=top, bottom=top + 12, x0=213.0, x1=300.0, text=f"Value {number}", size=12.0)]
                top += 14.1 + 2.7
        rows = _visual_rows(lines)

        started = time.perf_counter()
        found = _label_value_rows(rows, 612.0)
        elapsed = time.perf_counter() - started

        assert len(found) == 12000
        assert elapsed < 1.5

    @pytest.mark.timing
    def test_groups_whose_last_label_reaches_far_down_are_read_in_linear_time(self):
        """A glyph box a million points tall under each group: measured by bottoms, every row under it was near, and the
        look for the value column going on scanned the page to its end from each group (8 seconds for 12,000 rows)."""
        import time

        from opendockit.extractors._pdf_label_values import _label_value_rows
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        lines, top = [], 20.0
        for group in range(2000):
            value = 1000.0 + 6 * group  # each group a value column of its own
            for name, height, tall in (("a", 16.8, False), ("b", 16.8, False), ("c", 30.9, False), ("d", 16.8, True)):
                lines.append(_Line(top=top + (7 if name == "c" else 0), bottom=top + (1e6 if tall else 12.0), x0=value - 99,
                                   x1=value - 39, text=f"Label {group}{name}", size=12.0))
                lines.append(_Line(top=top, bottom=top + 12, x0=value, x1=value + 80, text=f"Value {name}", size=12.0))
                if name == "c":
                    lines.append(_Line(top=top + 14.1, bottom=top + 26.1, x0=value, x1=value + 80, text="Value c2", size=12.0))
                top += height
            top += 2
        rows = _visual_rows(lines)

        started = time.perf_counter()
        _label_value_rows(rows, 14400.0)
        elapsed = time.perf_counter() - started

        assert elapsed < 1.5


class TestCentredLabelsOverManyRows:
    """A borderless two-column table whose label cell is merged over three rows or more and centred vertically. The
    label stands level with its middle value, or between two, and its first value was read as the second row of the
    label above ('Summarization DistilBART / Flan T5 XL'), a row that is not in the document. The same lines are those
    of a label over fewer rows under a row whose label cell is empty, so such a table is left as it is."""

    _TOP = [(["Embeddings"], ["all-MiniLM-L6-v2"], 0), (["Labels - Fixed"], ["Fine-tune with training\npipeline"], "centre"),
            (["Image Captions"], ["BLIP"], 0), (["Summarization"], ["DistilBART"], 0)]
    _TAIL = [(["Transcription"], ["Whisper"], 0), (["Translation"], ["OPUS Model Series"], 0)]
    _LLM = ["Large Language Model"]

    @staticmethod
    def _lines(spec, size=12.0, pitch=14.1, padding=2.7):
        """The lines of a table from `spec`: (label lines, value cells (a cell of several lines joined by newlines), where
        the label stands: 0 for level with the first value, "centre" for the middle of the values, or a number of rows
        down from the first value), as (left, top, text) from the top of the page."""
        lines, top = [], 100.0
        for labels, cells, place in spec:
            value_top = top
            for cell in cells:
                for number, text in enumerate(cell.split("\n")):
                    lines.append((213.0, value_top + number * pitch, text))
                value_top += (cell.count("\n") + 1) * pitch + padding
            span = value_top - padding - (pitch - size) - top  # from the first value line's top to the last one's bottom
            height = (len(labels) - 1) * pitch + size
            label_top = top + ((span - height) / 2 if place == "centre" else place * (pitch + padding))
            lines += [(58.0, label_top + number * pitch, text) for number, text in enumerate(labels)]
            top = value_top
        return lines

    @classmethod
    def _pdf(cls, spec, **geometry):
        size = geometry.get("size", 12.0)

        def draw(pdf, index):
            pdf.setFont("Helvetica", size)
            pdf.drawString(57, 755, "The following shows a list of suggested models.")
            last = 0.0
            for left, top, text in cls._lines(spec, **geometry):
                pdf.drawString(left, 842 - top - size, text)
                last = max(last, top)
            pdf.drawString(57, 842 - last - 80, "See the documentation for more models.")

        return _korean_pdf(draw)

    @classmethod
    def _rows(cls, spec, **geometry):
        from opendockit.extractors._pdf_model import _Line, _visual_rows

        size = geometry.get("size", 12.0)
        return _visual_rows([_Line(top=top, bottom=top + size, x0=left, x1=left + 6 * len(text), text=text, size=size)
                             for left, top, text in cls._lines(spec, **geometry)])

    _text = staticmethod(TestRowsOutOfStep._text)
    _without_bands = TestRowsOutOfStep._without_bands  # bound to TestRowsOutOfStep
    _banded = staticmethod(TestRowsOutOfStep._banded)

    def test_a_centred_label_over_three_rows_gives_no_value_to_the_label_above(self, monkeypatch):
        spec = [*self._TOP, (self._LLM, ["Flan T5 XL", "Mistral 7B", "Llama 3 8B"], "centre"), *self._TAIL]
        data = self._pdf(spec)
        text = self._text(data)

        assert "Summarization DistilBART" not in text
        assert text == self._without_bands(monkeypatch, data)

    def test_a_centred_label_over_four_rows_gives_no_value_to_the_label_above(self):
        """The label stands between its second and third values, beside both."""
        spec = [*self._TOP, (self._LLM, ["Flan T5 XL", "Mistral 7B", "Llama 3 8B", "Qwen 7B"], "centre"), *self._TAIL]

        assert self._banded(self._rows(spec)) == []

    def test_a_label_beside_none_of_its_values_gives_none_to_the_label_above(self):
        """LibreOffice's geometry (11pt, lines 14.8pt apart in a cell, rows 24.75pt apart): a label over four rows stands
        between the second and third values, level with neither."""
        spec = [*self._TOP, (["Speech"], ["ESPnet", "Tacotron", "VITS", "Bark"], "centre"), *self._TAIL]

        assert self._banded(self._rows(spec, size=11.0, pitch=14.8, padding=9.95)) == []

    def test_rows_under_empty_label_cells_beside_a_centred_label_are_left_as_they_are(self):
        """An empty label cell above and below a centred label over two rows: the lines are those of a centred label over
        four rows, and either may be the document's."""
        spec = [*self._TOP, ([], ["E5 base"], 0), (self._LLM, ["Flan T5 XL", "Mistral 7B"], "centre"), ([], ["Llama 3 8B"], 0),
                *self._TAIL]

        assert self._banded(self._rows(spec)) == []

    def test_a_label_over_two_rows_set_at_the_top_keeps_its_second_value(self):
        """The next label is in the middle of the second value and the two under it, but the last of those is beside the
        label after it: no centred label reaches beside another."""
        spec = [*self._TOP, (self._LLM, ["Flan T5 XL", "Mistral 7B"], 0), *self._TAIL]

        assert self._banded(self._rows(spec))[4:] == ["Large Language Model / Flan T5 XL / Mistral 7B", "Transcription / Whisper",
                                                      "Translation / OPUS Model Series"]

    def test_a_centred_label_over_two_rows_at_the_end_keeps_its_second_value(self):
        spec = [*self._TOP, *self._TAIL, (self._LLM, ["Flan T5 XL", "Mistral 7B"], "centre")]

        assert self._banded(self._rows(spec))[-1] == "Large Language Model / Flan T5 XL / Mistral 7B"

    @staticmethod
    def _cells(*spans):
        from opendockit.extractors._pdf_model import _Line

        return [[_Line(top=top, bottom=bottom, x0=0.0, x1=10.0, text="x", size=12.0)] for top, bottom in spans]

    def test_a_label_a_little_off_the_middle_of_a_run_is_in_its_middle(self):
        """Labels set in a bolder face than their values have glyph boxes of another height: up to 2.5pt off."""
        from opendockit.extractors._pdf_label_values import _centred_from

        ends = [12.0, 28.8]
        assert _centred_from(self._cells((10.4, 22.4)), 0, ends, 0, 0.0)
        assert _centred_from(self._cells((6.4, 18.4)), 0, ends, 0, 0.0)
        assert not _centred_from(self._cells((11.4, 23.4)), 0, ends, 0, 0.0)
        assert not _centred_from(self._cells((5.4, 17.4)), 0, ends, 0, 0.0)

    def test_a_run_may_end_a_little_inside_the_glyph_box_of_the_label_after(self):
        from opendockit.extractors._pdf_label_values import _centred_from

        ends = [12.0, 28.8]
        assert _centred_from(self._cells((8.4, 20.4), (26.8, 38.8)), 0, ends, 0, 0.0)
        assert not _centred_from(self._cells((8.4, 20.4), (25.8, 37.8)), 0, ends, 0, 0.0)

    def test_a_run_starts_at_the_value_given(self):
        from opendockit.extractors._pdf_label_values import _centred_from

        assert not _centred_from(self._cells((0, 20)), 0, [20.0, 60.0], 1, 0.0)
        assert not _centred_from(self._cells((0, 20)), 1, [20.0], 0, 0.0)  # no label under the one above

    @pytest.mark.timing
    def test_a_table_of_thousands_of_labels_over_two_rows_takes_linear_time(self):
        """Each value with no label beside it looks for a run of centred values by halving, not by trying each."""
        import time

        from opendockit.extractors._pdf_label_values import _label_value_rows

        spec = [*self._TOP]
        for number in range(3000):
            spec += [([f"Label {number}"], [f"Value {number}"], 0), ([f"Merged {number}"], [f"First {number}", f"Second {number}"], 0)]
        rows = self._rows([*spec, *self._TAIL])

        started = time.perf_counter()
        found = _label_value_rows(rows, 612.0)
        elapsed = time.perf_counter() - started

        assert len(found) == 4 + 6000 + 2
        assert elapsed < 1.5
