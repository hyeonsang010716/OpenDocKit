"""Page numbers at the end of the dot leaders of a PDF table of contents, and checkboxes drawn with lines."""

import pytest

from opendockit import ConvertOptions, convert
from tests.test_pdf import _FONT, _korean_pdf


class TestDotLeaderPageNumbers:
    """A one-digit page number in a table of contents is further than twice the character width from the end of the dot leader, so pdfminer grouped
    it separately and the numbers came out in a bunch after the entries."""

    _ENTRIES = [(0, "Ⅰ. 사업 개요", 1), (1, "1. 추진 배경", 2), (1, "2. 사업 목표", 3), (0, "Ⅱ. 추진 계획", 5),
                (1, "1. 단계별 일정", 6), (2, "가. 인건비", 8), (0, "Ⅲ. 기대 효과", 11), (0, "붙임", 13)]

    def test_page_numbers_stay_at_the_end_of_their_dot_leaders(self):
        def draw(pdf, index):
            pdf.setFont(_FONT, 18)
            pdf.drawCentredString(297, 760, "목  차")
            y = 710.0
            for level, title, number in self._ENTRIES:
                pdf.setFont(_FONT, 11)
                x = 60 + level * 20
                pdf.drawString(x, y, title)
                start = x + pdf.stringWidth(title, _FONT, 11) + 5
                dots = int((490 - start) / pdf.stringWidth(".", _FONT, 11))
                pdf.drawString(start, y, "." * dots)
                pdf.drawRightString(515, y, str(number))
                y -= 24

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        lines = [line for line in result.text.splitlines() if line.strip()]
        for _, title, number in self._ENTRIES:
            line = next(line for line in lines if line.startswith(title))
            assert line == f"{title} … {number}", line
        assert not any(line.strip().isdigit() for line in lines)

    def test_dot_leaders_are_shortened_to_one_ellipsis(self):
        """Leaving the dot leaders (tab fill) of a table of contents as they are left more than 1,300 dots on one page, and the character count
        grew more than fivefold (1,696 chars) over the DOCX of the same document (325 chars). A dot leader is shortened to a single ellipsis (' …
        ')."""
        def draw(pdf, index):
            y = 760.0
            for level, title, number in self._ENTRIES:
                pdf.setFont(_FONT, 11)
                x = 60 + level * 20
                pdf.drawString(x, y, title)
                start = x + pdf.stringWidth(title, _FONT, 11) + 5
                pdf.drawString(start, y, "." * int((490 - start) / pdf.stringWidth(".", _FONT, 11)))
                pdf.drawRightString(515, y, str(number))
                y -= 24

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert [line for line in result.text.splitlines() if line] == [f"{title} … {number}" for _, title, number in self._ENTRIES]

    def test_long_dot_leaders_do_not_count_against_the_limit_before_they_are_shortened(self):
        """The running character count (`_countable_chars`) included the dot leaders before they were shortened, so a table-of-contents document
        that converts to 2,741 chars was rejected as exceeded at a limit of 8,223 chars. The running decision must not be larger than the character
        count of the full conversion."""
        def draw(pdf, index):
            pdf.setFont(_FONT, 9)
            for row in range(45):
                pdf.drawString(72, 780 - row * 16, f"제{index * 45 + row + 1}절 세부 추진 과제 " + "." * 110 + f" {row + 3}")

        data = _korean_pdf(draw, pages=3)
        full = convert(data, "a.pdf", ConvertOptions(page_markers=False))

        limited = convert(data, "a.pdf", ConvertOptions(page_markers=False, max_chars=full.char_count))

        assert not full.exceeded and not limited.exceeded
        assert limited.text == full.text

    @pytest.mark.parametrize(("text", "shortened"), [
        ("서론 . . . . . . . . 1", "서론 … 1"), ("서론·········1", "서론 … 1"), ("서론 ………… 1", "서론 … 1"),
        ("| 서론 .......... | 1 |", "| 서론 … | 1 |"), ("..........\n끝", "…\n끝"),
        ("그런데…… 말이다", "그런데…… 말이다"), ("1.2.3.4", "1.2.3.4"), ("다....", "다....")])
    def test_only_runs_of_leader_dots_are_shortened(self, text, shortened):
        """Leaders made of spaced dots, middle dots and ellipsis characters are shortened too, while an ellipsis inside prose ('……'), numbering and
        short runs of dots are left as they are."""
        from opendockit.extractors._pdf_paragraphs import _shortened_leaders

        result = _shortened_leaders(text)

        assert result == shortened

    def test_right_aligned_fees_stay_at_the_end_of_their_dot_leaders(self):
        fees = [("계좌 개설", "무료"), ("타행 이체(창구)", "3,000원"), ("타행 이체(인터넷)", "500원"), ("해외 송금", "10,000원")]

        def draw(pdf, index):
            y = 760.0
            for item, fee in fees:
                pdf.setFont(_FONT, 11)
                pdf.drawString(60, y, item)
                start = 60 + pdf.stringWidth(item, _FONT, 11) + 5
                dots = int((515 - pdf.stringWidth(fee, _FONT, 11) - 16 - start) / pdf.stringWidth(".", _FONT, 11))
                pdf.drawString(start, y, "." * dots)
                pdf.drawRightString(515, y, fee)
                y -= 22

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        lines = result.text.splitlines()
        for item, fee in fees:
            assert next(line for line in lines if line.startswith(item)) == f"{item} … {fee}"


def _box(pdf, x, y, mark=None):
    """A 9pt checkbox beside the text baseline y. `mark` is None (empty box), 'check' (a bent line), 'cross' (the two lines of an X) or 'fill' (a
    filled rectangle inside)."""
    pdf.rect(x, y - 1, 9, 9)
    if mark == "check":
        path = pdf.beginPath()
        path.moveTo(x + 1.5, y + 3.5)
        path.lineTo(x + 4, y + 1)
        path.lineTo(x + 8, y + 7)
        pdf.drawPath(path, stroke=1, fill=0)
    elif mark == "cross":
        pdf.line(x + 1.5, y + 0.5, x + 7.5, y + 6.5)
        pdf.line(x + 1.5, y + 6.5, x + 7.5, y + 0.5)
    elif mark == "fill":
        pdf.rect(x + 2, y + 1, 5, 5, stroke=0, fill=1)


class TestCheckboxesDrawnAsShapes:
    """When the checkboxes of a consent form are drawn with rectangles and lines there are no characters, so which option was chosen was lost. Only
    small square boxes right at the left of text are considered: ☑ is put before that text when there is a line or a filled rectangle inside, ☐
    when the box is empty."""

    @pytest.mark.parametrize("mark", ["check", "cross", "fill"])
    def test_ticked_and_empty_boxes_before_their_labels_are_marked(self, mark):
        def draw(pdf, index):
            pdf.drawString(60, 700, "위 개인정보 수집·이용에 동의하십니까?")
            _box(pdf, 330, 700, mark)
            pdf.drawString(343, 700, "동의함")
            _box(pdf, 400, 700)
            pdf.drawString(413, 700, "동의하지 않음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 동의함" in result.text
        assert "☐ 동의하지 않음" in result.text
        assert result.text.count("☑") == 1

    def test_squares_that_are_not_checkboxes_are_left_alone(self):
        """A row of character-cell boxes (abutting squares), a filled square bullet, a box far away from text and a large rectangle are not
        checkboxes."""
        def draw(pdf, index):
            pdf.drawString(60, 700, "주민등록번호")
            for column in range(6):
                pdf.rect(140 + column * 12, 699, 12, 12)
            pdf.drawString(220, 700, "앞자리")
            pdf.rect(60, 671, 6, 6, stroke=0, fill=1)
            pdf.drawString(72, 670, "칠한 글머리 항목")
            pdf.rect(60, 639, 9, 9)
            pdf.drawString(200, 640, "멀리 떨어진 글")
            pdf.rect(60, 560, 60, 60)
            pdf.drawString(130, 600, "큰 상자 옆 글")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☐" not in result.text
        assert "☑" not in result.text

    def test_boxes_inside_a_frame_around_the_question_are_still_marked(self):
        def draw(pdf, index):
            pdf.rect(50, 680, 480, 40)
            pdf.drawString(60, 700, "마케팅 정보 수신에 동의하십니까?")
            _box(pdf, 330, 700)
            pdf.drawString(343, 700, "동의함")
            _box(pdf, 400, 700, "check")
            pdf.drawString(413, 700, "동의하지 않음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☐ 동의함" in result.text
        assert "☑ 동의하지 않음" in result.text


def test_dot_leaders_drawn_apart_from_the_titles_stay_on_one_line():
    """A table of contents drawn in the order entry text, page number, dot leader is grouped as three separate pieces. They must be joined into one
    line (not just the leader and the number)."""
    entries = [("제1장 서론", 3), ("1. 연구 배경", 3), ("2. 연구 목적", 5), ("제2장 현황 분석", 8)]

    def draw(pdf, index):
        y = 750.0
        for title, number in entries:
            pdf.setFont(_FONT, 11)
            pdf.drawString(80, y, title)
            pdf.drawRightString(500, y, str(number))
            start = 80 + pdf.stringWidth(title, _FONT, 11) + 5  # drawing the leader after the number makes pdfminer leave three pieces
            pdf.drawString(start, y, "." * int((481 - start) / pdf.stringWidth(".", _FONT, 11)))
            y -= 22

    result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

    lines = result.text.splitlines()
    for title, number in entries:
        line = next(line for line in lines if line.startswith(title))
        assert line == f"{title} … {number}", line


class TestCheckboxesBesideTheirLabels:
    """Boxes placed after their labels, forms with a slightly wide gap between box and label, and marks that overflow the box a little."""

    def test_boxes_after_their_labels_belong_to_the_label_on_their_left(self):
        """The boxes of '동의함 ☑ 동의하지 않음 ☐' were attached to the label on their right, which swapped the chosen option."""
        def draw(pdf, index):
            pdf.drawString(60, 740, "개인정보 수집·이용에 동의하십니까?")
            pdf.drawString(300, 712, "동의함")
            _box(pdf, 333, 712, "check")
            pdf.drawString(355, 712, "동의하지 않음")
            _box(pdf, 420, 712)
            pdf.drawString(60, 680, "마케팅 정보 수신에 동의하십니까?")
            pdf.drawString(300, 652, "동의함")
            _box(pdf, 333, 652)
            pdf.drawString(355, 652, "동의하지 않음")
            _box(pdf, 420, 652, "cross")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        text = result.text
        assert text.index("동의함 ☑") < text.index("동의하지 않음 ☐") < text.index("동의함 ☐") < text.index("동의하지 않음 ☑")
        assert text.count("☑") == 2
        assert text.count("☐") == 2

    def test_label_a_little_further_than_one_and_a_half_box_widths_still_gets_the_mark(self):
        """With 14pt between an 8pt box and its label (1.75x the box width) the choice silently disappeared."""
        def draw(pdf, index):
            pdf.drawString(60, 780, "희망 교육 과정을 선택하십시오.")
            for row, (label, ticked) in enumerate([("기초 과정", True), ("심화 과정", False), ("실무 과정", True)]):
                y = 750 - row * 20
                pdf.rect(70, y, 8, 8)
                if ticked:
                    pdf.rect(72, y + 2, 4, 4, stroke=0, fill=1)
                pdf.drawString(92, y + 0.5, label)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 기초 과정" in result.text
        assert "☐ 심화 과정" in result.text
        assert "☑ 실무 과정" in result.text

    def test_mark_that_overflows_the_box_a_little_is_still_a_tick(self):
        """A hand-drawn X that goes 1.5pt beyond the corners of the box (outside the 1pt tolerance) made it an empty box."""
        def draw(pdf, index):
            pdf.drawString(60, 780, "개인정보 수집·이용에 동의하십니까?")
            pdf.rect(60, 710, 10, 10)
            pdf.line(58.5, 708.5, 71.5, 721.5)
            pdf.line(58.5, 721.5, 71.5, 708.5)
            pdf.drawString(75, 711, "동의함")
            pdf.rect(60, 690, 10, 10)
            pdf.drawString(75, 691, "동의하지 않음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 동의함" in result.text
        assert "☐ 동의하지 않음" in result.text

    def test_rule_running_through_a_box_is_not_a_tick(self):
        """A long line running across a box (underline, separator rule) is not a mark inside the box."""
        def draw(pdf, index):
            pdf.drawString(60, 780, "다음 중 해당하는 곳에 표시하십시오.")
            pdf.rect(60, 740, 10, 10)
            pdf.line(40, 745, 400, 745)
            pdf.drawString(75, 741, "해당 있음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☐ 해당 있음" in result.text


class TestCheckboxesDrawnAsCurves:
    """Choice marks drawn as rounded boxes and circles (radio buttons). Only rectangles were considered, so which option was chosen was lost in
    PDFs printed from web and Word form controls."""

    @staticmethod
    def _tick(pdf, x, y):
        path = pdf.beginPath()
        path.moveTo(x + 2, y + 4)
        path.lineTo(x + 4.5, y + 1.5)
        path.lineTo(x + 8.5, y + 7.5)
        pdf.drawPath(path, stroke=1, fill=0)

    def test_rounded_boxes_and_radio_circles_are_marked(self):
        def draw(pdf, index):
            pdf.drawString(60, 780, "개인정보 수집·이용에 동의하십니까?")
            for x, label, ticked in [(60, "동의함", True), (160, "동의하지 않음", False)]:
                pdf.roundRect(x, 749, 10, 10, 2, stroke=1, fill=0)
                if ticked:
                    self._tick(pdf, x, 750)
                pdf.drawString(x + 14, 750, label)
            pdf.drawString(60, 720, "마케팅 정보 수신:")
            for x, label, chosen in [(170, "예", False), (220, "아니오", True)]:
                pdf.circle(x + 5, 724, 5, stroke=1, fill=0)
                if chosen:
                    pdf.circle(x + 5, 724, 2.5, stroke=0, fill=1)
                pdf.drawString(x + 14, 720, label)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 동의함" in result.text
        assert "☐ 동의하지 않음" in result.text
        assert "☐ 예" in result.text
        assert "☑ 아니오" in result.text

    def test_browser_controls_drawn_over_a_white_backing_are_marked(self):
        """Chrome first paints a white backing for every control, then draws a ticked box as a white check inside a colour-filled rounded box and
        an unticked box as a grey outline only. Taking the white backing for a mark would turn empty boxes into ☑ too."""
        def control(pdf, x, y, ticked):
            pdf.setFillColorRGB(1, 1, 1)
            pdf.roundRect(x, y, 9.5, 9.5, 2, stroke=0, fill=1)
            if ticked:
                pdf.setFillColorRGB(0, 0.46, 1)
                pdf.roundRect(x - 0.1, y - 0.1, 9.7, 9.7, 2, stroke=0, fill=1)
                pdf.setStrokeColorRGB(1, 1, 1)
                self._tick(pdf, x - 0.5, y)
            else:
                pdf.setStrokeColorRGB(0.46, 0.46, 0.46)
                pdf.roundRect(x + 0.25, y + 0.25, 9, 9, 2, stroke=1, fill=0)
            pdf.setFillColorRGB(0, 0, 0)
            pdf.setStrokeColorRGB(0, 0, 0)

        def draw(pdf, index):
            pdf.drawString(60, 780, "개인정보 수집·이용 동의")
            control(pdf, 60, 749, True)
            pdf.drawString(74, 750, "동의함")
            control(pdf, 130, 749, False)
            pdf.drawString(144, 750, "동의하지 않음")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☑ 동의함" in result.text
        assert "☐ 동의하지 않음" in result.text

    def test_round_bullets_down_a_list_are_not_checkboxes(self):
        """Round bullets placed one per line (outlined or filled circles) are not choice marks. A curved box is considered only when it has a mark
        or there is another curved box on the same row."""
        def draw(pdf, index):
            for row, label in enumerate(["첫째 항목입니다", "둘째 항목입니다", "셋째 항목입니다"]):
                y = 760 - row * 20
                pdf.circle(65, y + 4, 3, stroke=1, fill=0)
                pdf.circle(65, y - 56, 3, stroke=0, fill=1)
                pdf.roundRect(60, y - 121, 8, 8, 2, stroke=1, fill=0)
                pdf.drawString(74, y, label)
                pdf.drawString(74, y - 60, label)
                pdf.drawString(74, y - 120, label)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "☐" not in result.text
        assert "☑" not in result.text


def test_section_numbers_set_apart_from_the_titles_of_a_table_of_contents_stay_on_their_lines():
    """In a table of contents whose chapter/section number column ('제1장', '1.1') is more than 3x the font size away from the entry text, the
    numbers were bunched separately and became '1.1\\n1.2'."""
    entries = [(0, "제1장", "서론", "1"), (1, "1.1", "연구 배경", "2"), (1, "1.2", "연구 목적", "5"), (0, "제2장", "이론적 배경", "9"),
               (1, "2.1", "선행 연구 검토", "10"), (0, "제3장", "결론", "103")]

    def draw(pdf, index):
        y = 740.0
        for level, number, title, page in entries:
            x = 60 + level * 20
            pdf.drawString(x, y, number)
            start = x + 50
            pdf.drawString(start, y, title)
            dots_start = start + pdf.stringWidth(title, _FONT, 10) + 6
            right = 535 - pdf.stringWidth(page, _FONT, 10)
            pdf.drawString(dots_start, y, "." * int((right - 8 - dots_start) / pdf.stringWidth(".", _FONT, 10)))
            pdf.drawString(right, y, page)
            y -= 22

    result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

    lines = [line for line in result.text.splitlines() if line.strip()]
    for _, number, title, page in entries:
        line = next(line for line in lines if title in line)
        assert line == f"{number} {title} … {page}", line


class TestBulletsDrawnAsCircles:
    """Chrome draws `<ul>` bullets not as characters but as 3pt curves (a filled circle at level 1, an outlined circle at level 2), so the bullets
    disappeared and the list hierarchy was flattened."""

    def test_filled_and_hollow_circle_bullets_become_bullet_characters(self):
        items = [(0, "CI 파이프라인이 모두 통과했는지 확인한다."), (1, "단위 테스트 커버리지 80% 이상"), (1, "보안 스캔 경고 0건"),
                 (0, "배포 공지를 채널에 올린다.")]

        def draw(pdf, index):
            pdf.setFont(_FONT, 10.5)
            pdf.drawString(72, 780, "1. 사전 점검")
            for number, (level, text) in enumerate(items):
                y = 760 - number * 16
                x = 92 + level * 30
                pdf.circle(x + 1.5, y + 3.5, 1.5, stroke=level, fill=1 - level)
                pdf.drawString(x + 11.5, y, text)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert ("• CI 파이프라인이 모두 통과했는지 확인한다.\n\n◦ 단위 테스트 커버리지 80% 이상\n\n◦ 보안 스캔 경고 0건\n\n"
                "• 배포 공지를 채널에 올린다.") in result.text

    def test_third_level_square_bullets_are_kept(self):
        """Chrome draws level-3 bullets as filled squares of the same size, so they disappeared in a check that looked at circles only."""
        items = [(0, "1단계: 현황 분석"), (1, "이해관계자 인터뷰"), (2, "내부 부서 12곳"), (2, "외부 협력사 5곳")]

        def draw(pdf, index):
            pdf.setFont(_FONT, 10.5)
            for number, (level, text) in enumerate(items):
                y = 760 - number * 16
                x = 92 + level * 30
                if level == 2:
                    pdf.rect(x, y + 2, 3.75, 3.75, stroke=0, fill=1)
                else:
                    pdf.circle(x + 1.5, y + 3.5, 1.5, stroke=level, fill=1 - level)
                pdf.drawString(x + 11.5, y, text)

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "◦ 이해관계자 인터뷰\n\n▪ 내부 부서 12곳\n\n▪ 외부 협력사 5곳" in result.text

    def test_large_circle_next_to_a_label_is_not_a_bullet(self):
        """A circle as large as the line height (a radio button, for example) is not a bullet."""
        def draw(pdf, index):
            pdf.setFont(_FONT, 10.5)
            pdf.circle(96, 763.5, 4.5, stroke=1, fill=0)
            pdf.drawString(104, 760, "예")

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        assert "◦" not in result.text and "•" not in result.text


class TestTableOfContentsWithoutLeaders:
    """In a table of contents without leaders, with only the page numbers aligned at the right edge, the entries indented by level have different
    left edges, so the 'label value' group was broken and the page numbers came out in a bunch after all the entries had been read."""

    _ENTRIES = [(0, "Ⅰ. 사업 개요", 1), (1, "1. 추진 배경", 2), (1, "2. 사업 목표", 4), (0, "Ⅱ. 현황 분석", 7),
                (1, "1. 시장 동향", 8), (1, "2. 경쟁사 분석", 11), (0, "Ⅲ. 추진 전략", 18), (0, "Ⅳ. 기대 효과", 27)]

    def test_indented_entries_keep_their_right_aligned_page_numbers(self):
        def draw(pdf, index):
            pdf.setFont(_FONT, 18)
            pdf.drawString(72, 770, "목 차")
            y = 720.0
            for level, title, number in self._ENTRIES:
                pdf.setFont(_FONT, 12 if level == 0 else 11)
                pdf.drawString(72 + level * 20, y, title)
                pdf.drawRightString(523, y, str(number))
                y -= 26

        result = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False))

        lines = result.text.splitlines()
        for _, title, number in self._ENTRIES:
            assert f"{title} {number}" in lines


class TestPageNumbersWithoutLeaders:
    """A table of contents set without leaders: the number of a page stands far to the right of its entry, pdfminer reads
    the numbers as a column of their own, and they came out bunched after the entries ('Introduction', 'Section 1.1: …'
    and then 'v', 'vi', '1', '3', '5'): nobody could tell which page an entry is on."""

    _FRONT = [("Acknowledgment of Country", "v"), ("Accessibility Information", "vi"), ("About the Authors", "viii"),
              ("Introduction", "1")]
    _BODY = [("Section 1.1: Data and Types of Statistical Variables", "3"), ("Section 1.2: Descriptive Statistics", "5"),
             ("Section 1.3: Missing Data", "6"), ("Section 1.4: A Rather Longer Title of a Section of the Book", "10")]

    @staticmethod
    def _lines(entries: list[tuple[str, str]], *, part: str | None = None, right: float = 520, size: float = 10,
               number_size: float | None = None, body: bool = False) -> list[str]:
        def draw(pdf, index):
            pdf.setFont("Helvetica", 22)
            pdf.drawString(60, 780, "Contents")
            y = 720.0
            if body:
                pdf.setFont("Helvetica", size)
                for line in range(4):
                    pdf.drawString(60, y, f"A paragraph of the page says something on line {line + 1} of it here.")
                    y -= 15
                y -= 15
            for place, (title, number) in enumerate(entries):
                if part and place == len(entries) // 2:
                    pdf.setFont("Helvetica", size * 1.2)
                    pdf.drawString(60, y - 6, part)
                    y -= 30
                pdf.setFont("Helvetica", size)
                pdf.drawString(60, y, title)
                pdf.setFont("Helvetica", number_size or size)
                pdf.drawRightString(right, y, number)
                y -= 17

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text
        return [line for line in text.splitlines() if line.strip()]

    def test_each_number_stays_on_the_line_of_its_entry(self):
        lines = self._lines([*self._FRONT, *self._BODY])

        for title, number in [*self._FRONT, *self._BODY]:
            assert f"{title} {number}" in lines
        assert not any(line in {number for _, number in [*self._FRONT, *self._BODY]} for line in lines)

    def test_a_line_between_the_groups_of_entries_is_no_hindrance(self):
        lines = self._lines([*self._FRONT, *self._BODY], part="Part I. Chapter One - Exploring Your Data")

        assert "Introduction 1" in lines and "Section 1.1: Data and Types of Statistical Variables 3" in lines

    def test_two_rows_are_too_few(self):
        """Three rows and more: two numbers at one edge are what any two lines may have."""
        assert "Introduction 1" not in self._lines([("Acknowledgments", "v"), ("Introduction", "1")], body=True)
        assert "Introduction 1" in self._lines([("Acknowledgments", "v"), ("Preface", "ix"), ("Introduction", "1")], body=True)

    def test_numbers_that_fall_are_no_page_numbers(self):
        """A column of values beside their labels: the pages of a book do not go back."""
        values = [("Apples of the season sold in the first week", "40"), ("Pears from the south", "12"), ("Plums", "30"),
                  ("Cherries of the valley", "7")]
        lines = self._lines(values, body=True)

        # joined by the rule of labels and values or left apart: every number is there once
        assert sorted(number for _, number in values) == sorted(n for line in lines for n in [line.rsplit(" ", 1)[-1]] if n.isdigit())

    def test_line_numbers_in_the_margin_of_a_text_are_not_written_into_its_sentences(self):
        """A statute or a poem numbered every third line: most of its lines have no number."""
        prose = ["This agreement is made between the seller and the buyer named below,", "who agree to the sale of the house at the sum named in the same, now",
                 "and for ever, free of every charge and claim that any other may hold,", "and the seller shall give up the keys of it on the day first written",
                 "above, when the whole of the sum has been paid into the account named", "by the seller for that end and the deed has been signed by them both,",
                 "and neither shall afterwards ask anything more of the other for it at", "any time or in any place, whatever may be found in or about the house",
                 "once the keys are given, save what the law of the land gives to each."]

        def draw(pdf, index):
            pdf.setFont("Helvetica", 10)
            for row, line in enumerate(prose):
                pdf.drawString(60, 720 - row * 15, line)
                if row % 3 == 2:
                    pdf.drawRightString(540, 720 - row * 15, str(row + 1))

        text = convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text

        assert "named in the same, now\nand for ever" in text and "now 3" not in text and "hold, 6" not in text

    def test_numbers_set_to_the_left_of_their_column_are_joined_too(self):
        def draw(pdf, index):
            pdf.setFont("Helvetica", 22)
            pdf.drawString(60, 780, "Contents")
            pdf.setFont("Helvetica", 10)
            for row, (title, number) in enumerate([*self._FRONT, *self._BODY]):
                pdf.drawString(60, 720 - row * 17, title)
                pdf.drawString(500, 720 - row * 17, number)

        lines = [line for line in convert(_korean_pdf(draw), "a.pdf", ConvertOptions(page_markers=False)).text.splitlines() if line.strip()]

        for title, number in [*self._FRONT, *self._BODY]:
            assert f"{title} {number}" in lines

    def test_two_entries_on_one_page_and_capital_numerals(self):
        lines = self._lines([("Foreword", "IV"), ("Thanks", "IV"), ("Introduction", "1"), ("A first look", "1"), ("A second look", "2")], body=True)

        assert "Foreword IV" in lines and "Thanks IV" in lines and "A first look 1" in lines

    def test_roman_numerals_come_before_digits_and_in_their_order(self):
        from opendockit.extractors._pdf_row_joins import _page_of

        labels = ["i", "iv", "v", "ix", "xiv", "XL", "xc", "1", "2", "10", "311"]

        assert [_page_of(label) for label in labels] == sorted(_page_of(label) for label in labels)
        assert _page_of("xiv") == (0, 14) and _page_of("XL") == (0, 40) and _page_of("7") == (1, 7)
        assert _page_of("12\u201313") == (1, 12) and _page_of("12-13") == (1, 12)   # of a range of pages, the first

    def test_rows_of_one_edge_in_turn_are_found_and_others_are_not(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _page_number_rows

        def row(top: float, title: str, number: str, edge: float = 520.0, size: float = 10.0, number_size: float | None = None) -> list:
            return [_Line(top=top, bottom=top + size, x0=60.0, x1=60.0 + len(title) * 5, text=title, size=size),
                    _Line(top=top, bottom=top + size, x0=edge - len(number) * 5, x1=edge, text=number, size=number_size or size)]

        rows = [row(100, "Preface", "v"), row(120, "Introduction", "1"), row(140, "Methods", "12"), row(160, "Results", "30")]

        assert _page_number_rows(rows, set()) == rows
        assert _page_number_rows(rows[:2], set()) == []                                               # too few
        assert _page_number_rows([*rows[:3], row(160, "Results", "9")], set()) == []                  # the pages go back
        assert _page_number_rows([*rows[:2], row(140, "Methods", "12", edge=480.0)], set()) == []     # another edge
        assert _page_number_rows([*rows[:2], row(140, "Methods", "12", number_size=14.0)], set()) == []   # another size
        assert _page_number_rows([*rows[:2], row(140, "Methods", "about 12")], set()) == []           # no page number
        assert _page_number_rows([*rows[:2], row(140, "7", "12")], set()) == []                       # two numbers are no entry
        assert _page_number_rows(rows, {id(rows[1][0])}) == [rows[0], rows[2], rows[3]]               # a line taken before
        assert _page_number_rows([[*rows[0], rows[1][1]], *rows[1:]], set()) == rows[1:]              # three pieces are no pair
        swapped = [row(100, "v", "Preface"), row(120, "1", "Introduction"), row(140, "12", "Methods")]
        assert _page_number_rows(swapped, set()) == []                                                # the number stands to the right
        assert _page_number_rows([*rows[:2], row(140, "Methods", "12345")], set()) == []              # five digits are no page
        drifting = [row(100 + 20 * step, f"Entry {step}", str(step + 1), edge=520.0 + step * 2.0) for step in range(6)]
        assert _page_number_rows(drifting, set()) != drifting                                         # one edge, not a slope
        ranged = [*rows[:3], row(160, "Results", "30\u201334")]
        assert _page_number_rows(ranged, set()) == ranged                                             # a range of pages is a page
        dated = [rows[0], row(110, "The transfers are not yet done", "17-04-2020", edge=530.0), rows[1], rows[2], rows[3]]
        assert _page_number_rows(dated, set()) == []                                                  # a date among the numbers
        spread = [rows[0], *([[_Line(top=105.0 + 2 * n, bottom=112.0, x0=60.0, x1=300.0, text="prose", size=10.0)] for n in range(5)]),
                  rows[1], rows[2]]
        spread.sort(key=lambda found: found[0].top)
        assert _page_number_rows(spread, set()) == []                                                 # most rows have no number

    def test_a_column_is_joined_whole_or_not_at_all(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _page_number_rows

        def row(top: float, title: str, number: str, edge: float = 520.0, left: float | None = None, number_size: float = 10.0) -> list:
            x0 = edge - len(number) * 5 if left is None else left
            return [_Line(top=top, bottom=top + 10, x0=60.0, x1=60.0 + len(title) * 5, text=title, size=10.0),
                    _Line(top=top, bottom=top + 10, x0=x0, x1=x0 + len(number) * 5, text=number, size=number_size)]

        def column(numbers: list[str], **how) -> list:
            return [row(100 + 20 * index, f"Entry {index} of the list", number, **how) for index, number in enumerate(numbers)]

        # numbers of one and of two digits are one column, whichever edge they share: none of them is joined without the others
        assert _page_number_rows(column(["8", "9", "10", "11", "12", "3"]), set()) == []              # the last falls: none
        assert _page_number_rows(column(["3", "5", "9", "12", "15", "2", "4"]), set()) == []
        left = [row(100 + 20 * index, f"Entry {index}", number, left=500.0) for index, number in enumerate(["7", "9", "10", "11", "100"])]
        assert _page_number_rows(left, set()) == left                                                 # set to the left: all
        middle = [row(100 + 20 * index, f"Entry {index}", number, left=500.0 - len(number) * 2.5)
                  for index, number in enumerate(["7", "9", "10", "1100", "1101"])]   # left and right edges 7.5pt apart
        assert _page_number_rows(middle, set()) == middle                                             # about one middle
        # of eight rows one may fall, or stand off the edge: an entry out of its order, the running foot of the page
        long = column(["3", "10", "17", "24", "31", "38", "45", "52", "7"])
        assert _page_number_rows(long, set()) == long
        assert _page_number_rows(column(["3", "10", "17", "24", "31", "38", "45", "9", "7"]), set()) == []   # two falls of nine
        astray = column(["3", "10", "17", "24", "31", "38", "45", "52"])
        astray[3] = row(160, "Entry 3 of the list", "24", edge=512.0)
        assert _page_number_rows(astray, set()) == astray
        astray[5] = row(200, "Entry 5 of the list", "38", edge=512.0)
        assert _page_number_rows(astray, set()) == []
        # a number smaller than its entry belongs to the column; a larger one is no number of it
        small = column(["3", "10", "17"])
        small[1] = row(120, "Entry 1 of the list", "10", number_size=8.0)
        assert _page_number_rows(small, set()) == small
        small[1] = row(120, "Entry 1 of the list", "10", number_size=5.0)
        assert _page_number_rows(small, set()) == []

    def test_rows_among_the_numbered_ones(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _page_number_rows

        def line(top: float, text: str, x0: float = 60.0, x1: float | None = None) -> _Line:
            return _Line(top=top, bottom=top + 10, x0=x0, x1=x0 + len(text) * 5 if x1 is None else x1, text=text, size=10.0)

        def row(top: float, title: str, number: str) -> list:
            return [line(top, title), line(top, number, x0=520.0 - len(number) * 5)]

        entries = [row(100, "Preface", "v"), row(200, "Introduction", "1"), row(300, "Methods", "12")]
        plain = [[line(110 + 10 * index, "A line of the description of it")] for index in range(18) if index % 10 != 9]
        # 3 rows of 19 are too few ...
        assert _page_number_rows(sorted([*entries, *plain], key=lambda found: found[0].top), set()) == []
        some = sorted([*entries, *plain[:5]], key=lambda found: found[0].top)       # 3 of 8 rows are too few, 3 of 7 enough
        assert _page_number_rows(some, set()) == [] and _page_number_rows(some[:-4] + some[-3:], set()) == entries
        # ... but not when the rows between are entries read whole, each with its page number at the end in the column,
        whole = [[line(110 + 10 * index, f"1.{index} A part . . . . . . {index + 1}", x1=520.0)] for index in range(18) if index % 10 != 9]
        assert _page_number_rows(sorted([*entries, *whole], key=lambda found: found[0].top), set()) == entries
        # or entries in three pieces; those are left as they are
        three = [[line(110 + 10 * index, f"1.{index}"), line(110 + 10 * index, "A part", x0=90.0), line(110 + 10 * index, "7", x0=515.0)]
                 for index in range(18) if index % 10 != 9]
        assert _page_number_rows(sorted([*entries, *three], key=lambda found: found[0].top), set()) == entries
        # rows another rule has joined are not counted among the rows
        taken = {id(found[0]) for found in plain}
        assert _page_number_rows(sorted([*entries, *plain], key=lambda found: found[0].top), taken) == entries
        # a date or a sum in the column: a column of another kind
        for value in ("17-04-2020", "1,250.00"):
            dated = [*entries, [line(150, "The transfers are not yet done"), line(150, value, x0=480.0)]]
            assert _page_number_rows(sorted(dated, key=lambda found: found[0].top), set()) == []
        worded = [*entries, [line(150, "The transfers are"), line(150, "not yet done", x0=480.0)]]
        assert _page_number_rows(sorted(worded, key=lambda found: found[0].top), set()) == entries

    def test_the_lines_of_running_text_are_no_entries(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _page_number_rows, _running_text

        def row(top: float, text: str, number: str, width: float | None = None) -> list:
            return [_Line(top=top, bottom=top + 10, x0=60.0, x1=60.0 + (len(text) * 5 if width is None else width), text=text, size=10.0),
                    _Line(top=top, bottom=top + 10, x0=520.0 - len(number) * 5, x1=520.0, text=number, size=10.0)]

        # a third of the lines start with a small letter
        sentence = [row(100, "This agreement is made between the", "1"), row(120, "seller and the buyer named below", "2"),
                    row(140, "Who agree to the sale of the house", "3")]
        assert _running_text(sentence, sentence) and _page_number_rows(sentence, set()) == []
        capitals = [row(100, "This agreement is made between the", "1"), row(120, "Seller and the buyer named below", "2"),
                    row(140, "Who agree to the sale of the house", "3"), row(160, "At the sum named in it", "4")]
        assert not _running_text(capitals, capitals) and _page_number_rows(capitals, set()) == capitals
        # long lines of one measure
        measure = [row(100 + 20 * index, f"Line {index} of the deed says what the party of the first part must do.", str(index + 1), width=340.0 + index)
                   for index in range(4)]
        assert _running_text(measure, measure)
        ragged = [row(100 + 20 * index, f"Line {index} of the deed says what the party of the first part must do.", str(index + 1), width=340.0 - 40 * index)
                  for index in range(4)]
        assert not _running_text(ragged, ragged)
        short = [row(100 + 20 * index, f"Line {index} of the deed", str(index + 1), width=190.0) for index in range(4)]
        assert not _running_text(short, short)
        # the length is counted in sizes: a full line of Korean holds few characters
        korean = [row(100 + 20 * index, "\uc774 \ubc95\uc740 \uad6d\ubbfc\uc758 \uad8c\ub9ac\ub97c \uaddc\uc815\ud568\uc73c\ub85c", str(index + 1), width=400.0)
                  for index in range(4)]
        assert _running_text(korean, korean) and _page_number_rows(korean, set()) == []
        # never entries with their leaders: the second line of a long entry starts with a small letter too
        leaders = [row(100, "35A Further information or documents to support an application …", "12", width=340.0),
                   row(120, "licence in certain cases) …", "13", width=340.0), row(140, "under this part . . . .", "14", width=340.0),
                   row(160, "36 Renewal of a licence that has ended … ..", "15", width=340.0)]
        assert not _running_text(leaders, leaders) and _page_number_rows(leaders, set()) == leaders
        stops = [row(100 + 20 * index, f"Line {index} of the deed says what the party of the first part must do.", str(index + 1), width=340.0)
                 for index in range(4)]
        assert _running_text(stops, stops)                                                            # a full stop is no leader


class TestLinesAmongEntriesAreNoHeadings:
    """A contents page sets the titles of its parts in bold and often its entries larger than the body of the document,
    and each became a heading ('## Part I. Chapter One', '### Introduction 1'): every title of the document twice, the
    first time over nothing but page numbers."""

    _PARTS = [("Part I. Exploring Your Data", [("Section 1.1: Data and Types of Statistical Variables in a Study", "3"),
                                               ("Section 1.2: Descriptive Statistics and what they say of a Sample", "5"),
                                               ("Section 1.3: Missing Data", "6")]),
              ("Part II. Test Statistics", [("Section 2.1: Values of p", "12"), ("Section 2.2: Significance and what it does not mean at all", "13"),
                                            ("Section 2.3: Confidence Intervals and the Sizes of Effects", "14")])]

    @staticmethod
    def _text(parts, *, entry_size: float = 10, part_font: str = "Helvetica-Bold", part_size: float = 10, part_x: float = 60,
              restart: bool = False, with_body: bool = True) -> str:
        def draw(pdf, index):
            if index == 1:
                pdf.setFont("Helvetica-Bold", 10)
                pdf.drawString(60, 760, "Part I. Exploring Your Data")
                pdf.setFont("Helvetica", 10)
                for row in range(30):
                    pdf.drawString(60, 740 - row * 14, f"The body of the document says something on line {row + 1} of this page of it.")
                return
            pdf.setFont("Helvetica", 22)
            pdf.drawString(60, 780, "Contents")
            y = 730.0
            for place, (part, entries) in enumerate(parts):
                pdf.setFont(part_font, part_size)
                pdf.drawString(part_x, y, part)
                y -= 20
                for title, number in entries:
                    pdf.setFont("Helvetica", entry_size)
                    pdf.drawString(75, y, title)
                    pdf.drawRightString(520, y, str(int(number) - (11 if restart and place else 0)))
                    y -= 17
                y -= 8

        return convert(_korean_pdf(draw, pages=2 if with_body else 1), "a.pdf", ConvertOptions(page_markers=False)).text

    def test_the_bold_title_of_a_part_among_the_entries_is_no_heading(self):
        lines = self._text(self._PARTS).splitlines()

        assert "# Contents" in lines and "Part II. Test Statistics" in lines
        assert not any(line.startswith("#") and "Part II" in line for line in lines)
        assert "Section 2.1: Values of p 12" in lines
        # the same title over the body of the document is a heading
        assert any(line.startswith("#") and "Part I. Exploring Your Data" in line for line in lines)

    def test_a_larger_title_of_a_part_and_one_set_to_the_left_are_none_either(self):
        larger = self._text(self._PARTS, part_font="Helvetica", part_size=13).splitlines()
        outdent = self._text(self._PARTS, part_x=40).splitlines()

        for lines in (larger, outdent):
            assert "Part II. Test Statistics" in lines

    def test_entries_set_larger_than_the_body_are_no_headings(self):
        lines = self._text(self._PARTS, entry_size=13).splitlines()

        assert "Section 1.3: Missing Data 6" in lines and "Section 2.1: Values of p 12" in lines
        assert [line for line in lines if line.startswith("#") and "Section" in line] == []

    def test_the_head_of_a_list_whose_numbers_start_again_stays_a_heading(self):
        lists = [("Contents of the Book", [(f"Chapter {index} of the Book and its Title", str(index * 9)) for index in range(1, 9)]),
                 ("List of Figures", [("Figure 1: The first of them", "12"), ("Figure 2: The second", "13"), ("Figure 3: The third", "14")])]

        lines = self._text(lists, restart=True, part_size=13).splitlines()

        assert "Figure 2: The second 2" in lines
        assert any(line.startswith("#") and "List of Figures" in line for line in lines)

    def test_the_heads_of_a_list_of_labels_and_values_stay_headings(self):
        """A menu, a data sheet, a ranking: rows of labels and rising numbers, none joined by the rule of page numbers."""
        menu = [("STARTERS", [("Soup of the day", "5"), ("Bread and olives", "6"), ("Smoked fish", "7")]),
                ("MAINS", [("Roast chicken", "12"), ("Grilled trout", "14"), ("Steak and chips", "18")]),
                ("AFTERS", [("Apple tart", "19"), ("Cheese", "20"), ("Ice cream", "21")])]

        lines = self._text(menu, with_body=False).splitlines()

        assert "Roast chicken 12" in lines
        assert [line.lstrip("# ") for line in lines if line.startswith("#")][-3:] == ["STARTERS", "MAINS", "AFTERS"]

    def test_a_line_outside_the_column_is_judged_as_before(self):
        from opendockit.extractors._pdf_model import _Line
        from opendockit.extractors._pdf_row_joins import _mark_the_entries

        def line(top: float, text: str, x0: float = 75.0, x1: float | None = None) -> _Line:
            return _Line(top=top, bottom=top + 10, x0=x0, x1=x0 + len(text) * 5 if x1 is None else x1, text=text, size=10.0)

        column = [[line(100 + 20 * index, f"Entry {index}"), line(100 + 20 * index, str(index + 1), x0=510.0)] for index in range(4)]
        among, before, after = line(110, "Part One"), line(80, "Contents"), line(175, "Notes")
        left, far_left, right = line(130, "Part Two", x0=40.0), line(130, "A column beside", x0=10.0, x1=28.0), line(150, "Beside", x0=530.0)
        lines = [among, before, after, left, far_left, right]

        _mark_the_entries(column, lines)

        assert [found.among_entries for found in lines] == [True, False, False, True, False, False]
